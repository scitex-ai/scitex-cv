#!/usr/bin/env python3
# Timestamp: 2026-12-21
# File: src/scitex_cv/_tables/_vlm.py
"""Second opinion from a vision-language model, injected as a callable.

scitex-cv does not talk to any model server. The caller passes ``vlm``, a
callable that takes the table crop as PNG bytes and returns an HTML
``<table>`` string (anything around the table — prose, a Markdown fence —
is ignored). :data:`VLM_TABLE_PROMPT` is the instruction that callable should
send with the image.

When both engines read a table, the two grids are compared cell by cell.
A cell they read differently is not resolved: its text is cleared, both
readings go into ``Cell.candidates`` and a warning names it. Picking one
would hide the very disagreement the cross-check exists to show.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Callable, Dict, List, Tuple

import numpy as np

from ._checks import check_grid, count_header_rows, is_numeric
from ._html import cells_to_grid, parse_html_table
from ._types import METHOD_RAPID, METHOD_RAPID_VLM, METHOD_VLM, BBox, Cell, Table

VlmCallable = Callable[[bytes], str]

VLM_TABLE_PROMPT = (
    "Transcribe the table in this image. Return ONLY one HTML <table> with "
    "<tr> and <td> elements, using rowspan/colspan where cells are merged. "
    "Copy every number and label exactly as printed; do not compute, round, "
    "translate or add anything. Leave a cell empty if it is empty."
)

_TABLE_RE = re.compile(r"<table\b.*?</table>", re.IGNORECASE | re.DOTALL)


def _png_bytes(rgb: np.ndarray) -> bytes:
    import cv2

    ok, buf = cv2.imencode(".png", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    if not ok:
        raise ValueError("could not encode the table crop")
    return buf.tobytes()


def read_table_vlm(vlm: VlmCallable, crop_rgb: np.ndarray, bbox: BBox) -> Table:
    """Ask ``vlm`` for the crop and check its answer like any other grid."""
    answer = vlm(_png_bytes(crop_rgb)) or ""
    m = _TABLE_RE.search(answer)
    if not m:
        return Table(
            rows=[],
            bbox=bbox,
            cells=[],
            method=METHOD_VLM,
            warnings=["the VLM answer contained no <table>"],
            engine_html=answer,
        )
    html_cells, widths = parse_html_table(m.group(0))
    rows = cells_to_grid(html_cells)
    nh = count_header_rows(rows)
    cells = [Cell(r, c, t, None, rs, cs) for r, c, rs, cs, t in html_cells if t]
    return Table(
        rows=rows,
        bbox=bbox,
        cells=cells,
        method=METHOD_VLM,
        warnings=check_grid(rows, nh, raw_row_widths=widths),
        n_header_rows=nh,
        engine_html=m.group(0),
    )


def _norm(s: str) -> str:
    return "".join(unicodedata.normalize("NFKC", s or "").split())


def _row_values(row: List[str]) -> List[Tuple[int, str]]:
    return [(c, t) for c, t in enumerate(row) if c > 0 and is_numeric(t)]


def cross_check(rapid: Table, vlm: Table) -> Table:
    """Merge the two readings onto the VLM grid; flag every disagreement.

    Same shape: compare every cell. Different shape (a typical case: the CPU
    engine merged two header cells): align body rows by their label in
    column 0 and compare the numeric values in order. Rows that cannot be
    aligned are reported as not cross-checked.
    """
    rows = [list(r) for r in vlm.rows]
    geo: Dict[Tuple[int, int], Cell] = {(c.row, c.col): c for c in rapid.cells}
    vcells: Dict[Tuple[int, int], Cell] = {(c.row, c.col): c for c in vlm.cells}
    pairs: List[Tuple[Tuple[int, int], Tuple[int, int]]] = []  # (vlm rc, rapid rc)
    warns: List[str] = []
    notes = list(rapid.notes)

    same_shape = (
        rows
        and rapid.rows
        and len(rows) == len(rapid.rows)
        and len(rows[0]) == len(rapid.rows[0])
    )
    if same_shape:
        pairs = [
            ((r, c), (r, c)) for r in range(len(rows)) for c in range(len(rows[0]))
        ]
    else:
        notes.append(
            f"grids differ in shape (rapid {len(rapid.rows)}x"
            f"{len(rapid.rows[0]) if rapid.rows else 0}, vlm {len(rows)}x"
            f"{len(rows[0]) if rows else 0}); aligned body rows by label"
        )
        by_label = {}
        for r, row in enumerate(rapid.rows):
            if row and row[0]:
                by_label.setdefault(_norm(row[0]), r)
        for r, row in enumerate(rows):
            if r < vlm.n_header_rows or not row or not row[0]:
                continue
            rr = by_label.get(_norm(row[0]))
            va = _row_values(row)
            if rr is None:
                warns.append(f"row {r} ({row[0]!r}) not found by the CPU engine; not cross-checked")
                continue
            ra = _row_values(rapid.rows[rr])
            if len(va) != len(ra):
                warns.append(
                    f"row {r} ({row[0]!r}): {len(va)} values (vlm) vs {len(ra)} (rapid); "
                    "not cross-checked"
                )
                continue
            pairs += [((r, vc), (rr, rc)) for (vc, _), (rc, _) in zip(va, ra)]

    disputed = 0
    for (vr, vc), (rr, rc) in pairs:
        a = rapid.rows[rr][rc]
        b = rows[vr][vc]
        if _norm(a) == _norm(b):
            continue
        disputed += 1
        rows[vr][vc] = ""
        bb = geo[(rr, rc)].bbox if (rr, rc) in geo else None
        vcells[(vr, vc)] = Cell(vr, vc, "", bb, candidates={"rapid": a, "vlm": b})
        warns.append(f"rapid and vlm disagree at row {vr}, column {vc}: {a!r} vs {b!r}")

    # Carry the CPU engine's geometry onto agreeing cells.
    for (vr, vc), (rr, rc) in pairs:
        cell = vcells.get((vr, vc))
        if cell is not None and cell.bbox is None and (rr, rc) in geo:
            cell.bbox = geo[(rr, rc)].bbox
            cell.confidence = geo[(rr, rc)].confidence

    nh = vlm.n_header_rows
    warns = check_grid(rows, nh) + warns
    if not pairs:
        warns.append("no cell could be cross-checked between rapid and vlm")
    return Table(
        rows=rows,
        bbox=rapid.bbox,
        cells=sorted(vcells.values(), key=lambda c: (c.row, c.col)),
        method=METHOD_RAPID_VLM if pairs else METHOD_VLM,
        warnings=warns,
        n_header_rows=nh,
        engine_html=vlm.engine_html,
        notes=notes
        + [
            f"CPU engine failed checks ({len(rapid.warnings)}); "
            f"cross-checked {len(pairs)} cell(s) with the VLM, {disputed} disputed"
        ]
        + [f"rapid: {w}" for w in rapid.warnings],
    )


__all__ = ["VLM_TABLE_PROMPT", "VlmCallable", "cross_check", "read_table_vlm", "METHOD_RAPID"]

# EOF
