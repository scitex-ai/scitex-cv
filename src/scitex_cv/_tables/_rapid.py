#!/usr/bin/env python3
# Timestamp: 2026-12-21
# File: src/scitex_cv/_tables/_rapid.py
"""The CPU engine: img2table finds tables, RapidTable + RapidOCR read them.

Measured on a scanned government statistics page (300 dpi, CPU):
img2table's OpenCV line detection finds the table band, SLANet-plus returns
the row/column structure with a box per cell, and PP-OCRv6 reads the text.
The numbers came out right; the weak spot was RapidTable's *matching* of OCR
text to cells in the header row (three column labels pasted into one spanning
cell; two labels into one cell next to an empty one). So this module keeps
SLANet's structure but places each OCR box into the grid itself, by the
column and row intervals the body cells define. Every such re-placement is
recorded in ``Table.notes`` so it can be audited.
"""

from __future__ import annotations

import unicodedata
from functools import lru_cache
from importlib import metadata
from statistics import median
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from ._checks import check_grid, count_header_rows
from ._html import cells_to_grid, parse_html_table
from ._install import import_rapid_table
from ._models import model_paths
from ._types import METHOD_RAPID, BBox, Cell, Table

_EXTRA_HINT = (
    "scitex_cv.read_tables needs the 'tables' extra: "
    "pip install 'scitex-cv[tables]'"
)

_OPENCV_WHEELS = (
    "opencv-python",
    "opencv-python-headless",
    "opencv-contrib-python",
    "opencv-contrib-python-headless",
)
_OPENCV_FIX = (
    "In a dedicated table-reading environment, keep only the contrib-headless "
    "wheel. The wheels share the same cv2 files:\n"
    "  python -m pip uninstall -y opencv-python opencv-python-headless opencv-contrib-python\n"
    "  python -m pip install --force-reinstall --no-deps opencv-contrib-python-headless"
)


#: How much darker than the paper (0-255) a pixel must be to count as ink.
_INK_CONTRAST = 40.0


def check_opencv() -> None:
    """Require working contrib support and reject overlapping pip wheels."""
    installed = []
    for wheel in _OPENCV_WHEELS:
        try:
            metadata.version(wheel)
        except metadata.PackageNotFoundError:
            continue
        installed.append(wheel)
    if len(installed) > 1:
        packages = ", ".join(installed)
        raise ImportError(
            f"Multiple OpenCV wheels are installed: {packages}. {_OPENCV_FIX}"
        )

    try:
        import cv2

        cv2.ximgproc.niBlackThreshold
    except (ImportError, AttributeError) as error:
        raise ImportError(
            f"Table detection needs cv2.ximgproc.niBlackThreshold. {_OPENCV_FIX}"
        ) from error


@lru_cache(maxsize=4)
def _engines(models_dir: Optional[str]):
    """Build (and cache) the OCR and table-structure engines from local files."""
    paths = model_paths(models_dir)
    try:
        rapid_table = import_rapid_table()
        from rapidocr import RapidOCR
    except ImportError as e:  # pragma: no cover - depends on the environment
        raise ImportError(_EXTRA_HINT) from e
    ocr_params = {
        "Det.model_path": str(paths["det"]),
        "Rec.model_path": str(paths["rec"]),
        "Cls.model_path": str(paths["cls"]),
        "Global.log_level": "warning",
    }
    ocr = RapidOCR(params=ocr_params)
    table = rapid_table.RapidTable(
        rapid_table.RapidTableInput(
            model_type=rapid_table.ModelType.SLANETPLUS,
            model_dir_or_path=str(paths["table"]),
            use_ocr=True,
            ocr_params=ocr_params,  # explicit paths: RapidTable must not fetch
        )
    )
    return ocr, table


def detect_table_boxes(rgb: np.ndarray) -> List[BBox]:
    """Table boxes found by img2table's ruling-line detection (no OCR)."""
    check_opencv()
    import cv2

    try:
        from img2table.document import Image as I2TImage
    except ImportError as e:  # pragma: no cover
        raise ImportError(_EXTRA_HINT) from e
    ok, buf = cv2.imencode(".png", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    if not ok:
        raise ValueError("could not encode the image for table detection")
    found = I2TImage(src=buf.tobytes()).extract_tables(
        ocr=None, implicit_rows=False, borderless_tables=False
    )
    return [
        (float(t.bbox.x1), float(t.bbox.y1), float(t.bbox.x2), float(t.bbox.y2))
        for t in found
    ]


def crop(rgb: np.ndarray, bbox: BBox, pad: int) -> Tuple[np.ndarray, Tuple[int, int]]:
    h, w = rgb.shape[:2]
    x1 = max(0, int(bbox[0]) - pad)
    y1 = max(0, int(bbox[1]) - pad)
    x2 = min(w, int(bbox[2]) + pad)
    y2 = min(h, int(bbox[3]) + pad)
    return np.ascontiguousarray(rgb[y1:y2, x1:x2]), (x1, y1)


def _intervals(spans: Sequence[Tuple[int, int, float, float]], n: int):
    """Median (lo, hi) per index from single-slot cells; None if any is missing."""
    by: Dict[int, List[Tuple[float, float]]] = {}
    for s, e, lo, hi in spans:
        if s == e:
            by.setdefault(s, []).append((lo, hi))
    if any(i not in by for i in range(n)):
        return None
    return [
        (median(a for a, _ in by[i]), median(b for _, b in by[i])) for i in range(n)
    ]


def _nearest(v: float, intervals) -> int:
    best, dist = 0, float("inf")
    for i, (lo, hi) in enumerate(intervals):
        d = 0.0 if lo <= v <= hi else min(abs(v - lo), abs(v - hi))
        if d < dist:
            best, dist = i, d
    return best


def _join_lines(items: List[Tuple[float, float, float, str]]) -> str:
    """Join boxes (cy, cx, height, text) into reading order: lines, then x."""
    items = sorted(items)
    lines: List[List[Tuple[float, float, float, str]]] = []
    for it in items:
        if lines and abs(it[0] - lines[-1][0][0]) < 0.5 * max(it[2], 1.0):
            lines[-1].append(it)
        else:
            lines.append([it])
    return " ".join(" ".join(t for _, _, _, t in sorted(ln, key=lambda x: x[1])) for ln in lines)


def read_table_rapid(
    rgb: np.ndarray,
    bbox: BBox,
    models_dir: Optional[str] = None,
    pad: int = 8,
) -> Optional[Table]:
    """Read one table whose box in ``rgb`` is ``bbox``; ``None`` if no text."""
    ocr, engine = _engines(models_dir)
    img, (ox, oy) = crop(rgb, bbox, pad)
    bgr = img[:, :, ::-1].copy()
    o = ocr(bgr)
    if o.boxes is None or len(o.boxes) == 0:
        return None
    boxes = np.asarray(o.boxes, dtype=float)
    txts = list(o.txts)
    scores = [float(s) for s in o.scores]
    res = engine(bgr, ocr_results=[(boxes, tuple(txts), tuple(scores))])
    engine_html = res.pred_htmls[0] if res.pred_htmls else ""
    html_cells, raw_widths = parse_html_table(engine_html)
    engine_grid = cells_to_grid(html_cells)

    lp = np.asarray(res.logic_points[0]) if res.logic_points else np.zeros((0, 4))
    cb = np.asarray(res.cell_bboxes[0], dtype=float) if res.cell_bboxes else None
    notes: List[str] = []
    if lp.size and cb is not None and len(cb) == len(lp):
        xs, ys = cb[:, 0::2], cb[:, 1::2]
        nrows, ncols = int(lp[:, 1].max()) + 1, int(lp[:, 3].max()) + 1
        col_iv = _intervals(
            [(int(a[2]), int(a[3]), float(x.min()), float(x.max())) for a, x in zip(lp, xs)],
            ncols,
        )
        row_iv = _intervals(
            [(int(a[0]), int(a[1]), float(y.min()), float(y.max())) for a, y in zip(lp, ys)],
            nrows,
        )
    else:
        nrows = ncols = 0
        col_iv = row_iv = None

    cells: List[Cell] = []
    if col_iv and row_iv:
        # Place every OCR box by geometry.
        slots: Dict[Tuple[int, int], List] = {}
        spans: Dict[Tuple[int, int], int] = {}
        for b, t, s in zip(boxes, txts, scores):
            x1, y1 = b[:, 0].min(), b[:, 1].min()
            x2, y2 = b[:, 0].max(), b[:, 1].max()
            cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
            r, c = _nearest(cy, row_iv), _nearest(cx, col_iv)
            covered = [
                i
                for i, (lo, hi) in enumerate(col_iv)
                if min(x2, hi) - max(x1, lo) > 0.5 * (hi - lo)
            ]
            if len(covered) > 1:
                c = covered[0]
                spans[(r, c)] = max(spans.get((r, c), 1), covered[-1] - covered[0] + 1)
            slots.setdefault((r, c), []).append((cy, cx, y2 - y1, t, s, (x1, y1, x2, y2)))
        rows = [["" for _ in range(ncols)] for _ in range(nrows)]
        confid: Dict[Tuple[int, int], float] = {}
        for (r, c), items in slots.items():
            rows[r][c] = _join_lines([(i[0], i[1], i[2], i[3]) for i in items])
            confid[(r, c)] = min(i[4] for i in items)
            x1 = min(i[5][0] for i in items) + ox
            y1 = min(i[5][1] for i in items) + oy
            x2 = max(i[5][2] for i in items) + ox
            y2 = max(i[5][3] for i in items) + oy
            cells.append(
                Cell(
                    row=r,
                    col=c,
                    text=rows[r][c],
                    bbox=(float(x1), float(y1), float(x2), float(y2)),
                    colspan=spans.get((r, c), 1),
                    confidence=confid[(r, c)],
                )
            )
        changed = [
            (r, c)
            for r in range(nrows)
            for c in range(ncols)
            if r < len(engine_grid)
            and c < len(engine_grid[r])
            and _norm(engine_grid[r][c]) != _norm(rows[r][c])
        ]
        if changed or (engine_grid and len(engine_grid[0]) != ncols):
            notes.append(
                f"placed OCR text by cell geometry; {len(changed)} cell(s) differ "
                f"from the engine's own text matching: {changed[:12]}"
            )
    else:
        # Not every column/row has a single-slot cell: trust the engine matcher.
        rows = engine_grid
        confid = {}
        for i, (r, c, rs, cs, text) in enumerate(html_cells):
            if not text:
                continue
            bb = None
            if cb is not None and i < len(cb):
                bb = (
                    float(cb[i, 0::2].min() + ox),
                    float(cb[i, 1::2].min() + oy),
                    float(cb[i, 0::2].max() + ox),
                    float(cb[i, 1::2].max() + oy),
                )
            cells.append(Cell(r, c, text, bb, rs, cs))
        notes.append("used the engine's own text-to-cell matching (geometry incomplete)")

    if not rows:
        return None
    nh = count_header_rows(rows)
    geometric = bool(col_iv and row_iv)
    warns = check_grid(
        rows, nh, raw_row_widths=None if geometric else raw_widths, confidences=confid
    )
    t = Table(
        rows=rows,
        bbox=bbox,
        cells=sorted(cells, key=lambda c: (c.row, c.col)),
        method=METHOD_RAPID,
        warnings=warns,
        n_header_rows=nh,
        engine_html=engine_html,
        notes=notes,
    )
    return t


def _rules_across(ink: np.ndarray) -> int:
    """How many horizontal lines run across the whole width of an ink mask."""
    ruled = ink.mean(axis=1) >= 0.95
    return int(np.count_nonzero(ruled & ~np.concatenate(([False], ruled[:-1]))))


def split_side_by_side(rgb: np.ndarray, bbox: BBox, min_gap: int = 12) -> List[BBox]:
    """Split a detected box at blank vertical gaps between ruled tables.

    img2table reports two bordered tables that share rows as one box. The
    structure model then sees one very wide table and, measured on a real
    page, mis-places whole columns depending on a 1-pixel shift of the crop.
    Reading each part separately and joining them back (:func:`join_side_by_side`)
    is stable. A gap is a run of at least ``min_gap`` columns with (almost)
    no ink, strictly inside the box, that no ruling lines cross: the
    white space between two columns of one table has its row rules, however
    light, running through it.
    """
    x1, y1, x2, y2 = (int(round(v)) for v in bbox)
    region = rgb[max(0, y1) : y2, max(0, x1) : x2]
    if region.size == 0:
        return [bbox]
    gray = region.mean(axis=2) if region.ndim == 3 else region
    # Darker than the paper, not dark: many tables have light grey rules.
    ink = gray < float(np.median(gray)) - _INK_CONTRAST
    blank = ink.sum(axis=0) <= max(1, int(0.02 * region.shape[0]))
    # blank runs [a, b) that do not touch either edge of the box
    gaps = []
    x, w = 0, len(blank)
    while x < w:
        if blank[x]:
            a = x
            while x < w and blank[x]:
                x += 1
            if a > 0 and x < w and x - a >= min_gap and _rules_across(ink[:, a:x]) < 2:
                gaps.append((a, x))
        else:
            x += 1
    if not gaps:
        return [bbox]
    parts: List[BBox] = []
    start = 0
    for a, b in gaps:
        parts.append((float(x1 + start), bbox[1], float(x1 + a), bbox[3]))
        start = b
    parts.append((float(x1 + start), bbox[1], bbox[2], bbox[3]))
    # drop slivers that cannot be a table (e.g. a stray rule)
    return [p for p in parts if p[2] - p[0] > 3 * min_gap] or [bbox]


def _row_centres(t: Table) -> List[float]:
    out = []
    for r in range(len(t.rows)):
        ys = [(c.bbox[1] + c.bbox[3]) / 2 for c in t.cells if c.row == r and c.bbox]
        out.append(median(ys) if ys else float("nan"))
    return out


def join_side_by_side(parts: List[Table], bbox: BBox) -> Optional[Table]:
    """Join tables that share rows into one; ``None`` if their rows differ."""
    n = len(parts[0].rows)
    if any(len(p.rows) != n for p in parts):
        return None
    ref = _row_centres(parts[0])
    heights = [
        c.bbox[3] - c.bbox[1] for p in parts for c in p.cells if c.bbox is not None
    ]
    tol = 0.6 * median(heights) if heights else 0.0
    for p in parts[1:]:
        for a, b in zip(ref, _row_centres(p)):
            if a == a and b == b and abs(a - b) > tol:  # skip NaN rows
                return None
    rows = [sum((p.rows[i] for p in parts), []) for i in range(n)]
    cells: List[Cell] = []
    confid: Dict[Tuple[int, int], float] = {}
    offset = 0
    for p in parts:
        for c in p.cells:
            cc = Cell(
                c.row, c.col + offset, c.text, c.bbox, c.rowspan, c.colspan,
                c.confidence, c.candidates,
            )
            cells.append(cc)
            if cc.confidence is not None:
                confid[(cc.row, cc.col)] = cc.confidence
        offset += len(p.rows[0]) if p.rows else 0
    nh = count_header_rows(rows)
    notes = [
        f"joined {len(parts)} side-by-side tables that share their rows "
        f"(read separately: {[tuple(round(v) for v in p.bbox) for p in parts]})"
    ]
    for i, p in enumerate(parts):
        notes += [f"part {i}: {m}" for m in p.notes]
    return Table(
        rows=rows,
        bbox=bbox,
        cells=sorted(cells, key=lambda c: (c.row, c.col)),
        method=METHOD_RAPID,
        warnings=check_grid(rows, nh, confidences=confid),
        n_header_rows=nh,
        engine_html="\n".join(p.engine_html for p in parts),
        notes=notes,
    )


def read_region_rapid(
    rgb: np.ndarray, bbox: BBox, models_dir: Optional[str] = None, pad: int = 8
) -> List[Table]:
    """Read one detected box, splitting side-by-side tables first."""
    boxes = split_side_by_side(rgb, bbox)
    if len(boxes) == 1:
        t = read_table_rapid(rgb, bbox, models_dir=models_dir, pad=pad)
        return [t] if t is not None else []
    parts = [read_table_rapid(rgb, b, models_dir=models_dir, pad=pad) for b in boxes]
    parts = [p for p in parts if p is not None]
    if len(parts) > 1:
        joined = join_side_by_side(parts, bbox)
        if joined is not None:
            return [joined]
    return parts


def _norm(s: str) -> str:
    return "".join(unicodedata.normalize("NFKC", s or "").split())


# EOF
