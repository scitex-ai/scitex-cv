#!/usr/bin/env python3
# File: src/scitex_cv/benchmark/__init__.py
"""OCR benchmark for business paperwork: synthetic set, engines, scoring.

Generate a seeded set of FAX-degraded survey answer sheets with exact ground
truth, run any engine that implements :class:`Engine`, and score text (CER),
fields (exact / normalised match), circled options (OMR), confidence flags
and latency/cost.

>>> from scitex_cv import benchmark as bm
>>> bm.generate_set("jbiz-test", n_forms=50, split="test")   # doctest: +SKIP
>>> run = bm.run_engine("jbiz-test", bm.TesseractEngine(), "runs/tess")  # doctest: +SKIP
>>> scores = bm.score_run("jbiz-test", run)  # writes runs/tess/scores.json  # doctest: +SKIP
>>> table = bm.format_scores(scores)  # plain-text summary  # doctest: +SKIP

See ``examples/ocr_benchmark_baseline.py`` for an end-to-end script.
"""

from __future__ import annotations

from ._engine import Engine, GroundTruthEngine, PageInput, PageResult
from ._fax import LEVELS, FaxParams, degrade, sample_params
from ._fonts import FontSpec, default_font, find_japanese_font
from ._form import LAYOUTS, Layout, render_sheet
from ._generate import SPLIT_SEEDS, generate_set, load_set
from ._metrics import (
    cer,
    char_bag_f1,
    field_scores,
    flag_calibration,
    levenshtein,
    normalize_field,
    normalize_text,
    omr_scores,
    wer,
)
from ._run import format_scores, run_engine, score_run
from ._tesseract import TesseractEngine, register, run_tesseract, tesseract_version

__all__ = [
    "Engine",
    "FaxParams",
    "FontSpec",
    "GroundTruthEngine",
    "LAYOUTS",
    "LEVELS",
    "Layout",
    "PageInput",
    "PageResult",
    "SPLIT_SEEDS",
    "TesseractEngine",
    "cer",
    "char_bag_f1",
    "default_font",
    "degrade",
    "field_scores",
    "find_japanese_font",
    "flag_calibration",
    "format_scores",
    "generate_set",
    "levenshtein",
    "load_set",
    "normalize_field",
    "normalize_text",
    "omr_scores",
    "register",
    "render_sheet",
    "run_engine",
    "run_tesseract",
    "sample_params",
    "score_run",
    "tesseract_version",
    "wer",
]

# EOF
