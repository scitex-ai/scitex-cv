#!/usr/bin/env python3
# Timestamp: 2026-12-21
# File: src/scitex_cv/_tables/_read.py
"""``read_tables`` — the one public entry point of the table reader."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Union

import numpy as np

from ._rapid import crop, detect_table_boxes, read_region_rapid
from ._types import Table
from ._vlm import VlmCallable, cross_check, read_table_vlm

ENGINES = ("auto", "rapid", "vlm")

ImageLike = Union[str, Path, np.ndarray, "PIL.Image.Image"]  # noqa: F821


def _to_rgb(image: ImageLike) -> np.ndarray:
    """Path / PIL image / array -> HxWx3 uint8 RGB.

    A 3-channel ndarray is taken as **RGB** (PIL and pdf renderers produce
    RGB). Arrays from ``scitex_cv.load`` are BGR: pass them through
    ``scitex_cv.to_rgb`` first.
    """
    if isinstance(image, (str, Path)):
        from PIL import Image

        with Image.open(image) as im:
            return np.asarray(im.convert("RGB"))
    if hasattr(image, "convert") and hasattr(image, "size"):  # PIL image
        return np.asarray(image.convert("RGB"))
    arr = np.asarray(image)
    if arr.ndim == 2:
        arr = np.stack([arr] * 3, axis=-1)
    if arr.ndim != 3 or arr.shape[2] not in (3, 4):
        raise ValueError(f"expected an HxW or HxWx3/4 image, got shape {arr.shape}")
    if arr.dtype != np.uint8:
        raise ValueError(f"expected a uint8 image, got {arr.dtype}")
    return np.ascontiguousarray(arr[:, :, :3])


def read_tables(
    image: ImageLike,
    engine: str = "auto",
    vlm: Optional[VlmCallable] = None,
    *,
    models_dir: Union[str, Path, None] = None,
    detect: bool = True,
    pad: int = 8,
) -> List[Table]:
    """Read every table in an image (e.g. a rendered scanned PDF page).

    Parameters
    ----------
    image
        Path, PIL image, or uint8 RGB/grayscale array. Render PDF pages at
        about 300 dpi; small text below ~20 px high reads poorly.
    engine
        ``"rapid"``: CPU only (img2table detection, RapidTable SLANet-plus
        structure, RapidOCR PP-OCRv6 text; ONNX, no GPU).
        ``"vlm"``: ask ``vlm`` for each detected table.
        ``"auto"`` (default): ``"rapid"``; for a table that fails a
        consistency check, and only when ``vlm`` is given, also ask ``vlm``
        and cross-check the two — disagreeing cells are flagged, not chosen.
    vlm
        Callable ``png_bytes -> html_str``; see :data:`VLM_TABLE_PROMPT`.
    models_dir
        Local ONNX model directory (default ``$SCITEX_CV_MODELS_DIR`` or
        ``~/.scitex/cv/models``). Nothing is downloaded here; run
        ``scitex-cv models fetch`` once.
    detect
        ``False`` treats the whole image as one table (for an image that is
        already a table crop).
    pad
        Pixels of margin added around each detected table before reading.

    Returns
    -------
    list of Table
        In detection order (top to bottom). Inspect ``Table.warnings`` (empty
        = all checks passed) and ``Table.method`` before trusting a value.
    """
    if engine not in ENGINES:
        raise ValueError(f"engine must be one of {ENGINES}, got {engine!r}")
    if engine == "vlm" and vlm is None:
        raise ValueError("engine='vlm' needs a vlm callable")
    rgb = _to_rgb(image)
    h, w = rgb.shape[:2]
    md = str(models_dir) if models_dir is not None else None

    if detect:
        boxes = detect_table_boxes(rgb)
        boxes.sort(key=lambda b: (b[1], b[0]))
    else:
        boxes = [(0.0, 0.0, float(w), float(h))]

    tables: List[Table] = []
    for bbox in boxes:
        if engine == "vlm":
            img, _ = crop(rgb, bbox, pad)
            tables.append(read_table_vlm(vlm, img, bbox))
            continue
        for t in read_region_rapid(rgb, bbox, models_dir=md, pad=pad if detect else 0):
            if engine == "auto" and t.warnings and vlm is not None:
                img, _ = crop(rgb, t.bbox, pad)
                v = read_table_vlm(vlm, img, t.bbox)
                t = cross_check(t, v) if v.rows else _with_warning(t, v.warnings)
            tables.append(t)
    return tables


def _with_warning(t: Table, extra: List[str]) -> Table:
    t.warnings = list(t.warnings) + [f"vlm fallback failed: {w}" for w in extra]
    return t


# EOF
