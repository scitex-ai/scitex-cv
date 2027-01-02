#!/usr/bin/env python3
# Timestamp: 2026-12-21
# File: src/scitex_cv/_tables/__init__.py
"""Table structure from an image — for scanned / image-only PDF pages.

* :mod:`._read`   — :func:`read_tables`, the entry point
* :mod:`._rapid`  — CPU engine: img2table detection, RapidTable + RapidOCR
* :mod:`._vlm`    — injected vision-language-model fallback and cross-check
* :mod:`._checks` — consistency checks (ragged rows, header vs value count,
  numeric columns, low OCR confidence)
* :mod:`._models` — the local model store; downloads only on explicit fetch
* :mod:`._types`  — :class:`Table` / :class:`Cell`

Heavy dependencies (onnxruntime, rapidocr, rapid-table, img2table) are
imported only when a table is actually read.
"""

from .._opencv import warn_opencv_conflict
from ._checks import check_grid, count_header_rows, is_numeric, parse_number
from ._models import (
    ENV_MODELS_DIR,
    MODEL_FILES,
    ModelsMissingError,
    fetch_models,
    list_models,
    models_dir,
)
from ._read import ENGINES, read_tables
from ._types import Cell, Table
from ._vlm import VLM_TABLE_PROMPT

warn_opencv_conflict()

TableCell = Cell  # public name at the package top level

__all__ = [
    "ENGINES",
    "ENV_MODELS_DIR",
    "MODEL_FILES",
    "VLM_TABLE_PROMPT",
    "Cell",
    "ModelsMissingError",
    "Table",
    "TableCell",
    "check_grid",
    "count_header_rows",
    "fetch_models",
    "is_numeric",
    "list_models",
    "models_dir",
    "parse_number",
    "read_tables",
]

# EOF
