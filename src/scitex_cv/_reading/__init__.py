#!/usr/bin/env python3
# File: src/scitex_cv/_reading/__init__.py
"""Reading scanned and FAX documents: engines, the Tesseract default, forms."""

from ._engines import (
    ENTRY_POINT_GROUP,
    EngineSelection,
    OcrEngine,
    TextReading,
    list_ocr_engines,
    select_ocr_engine,
)
from ._form import load_form_template, load_pages, read_form
from ._tesseract import TesseractEngine, tesseract_languages

__all__ = [
    "ENTRY_POINT_GROUP",
    "EngineSelection",
    "OcrEngine",
    "TesseractEngine",
    "TextReading",
    "list_ocr_engines",
    "load_form_template",
    "load_pages",
    "read_form",
    "select_ocr_engine",
    "tesseract_languages",
]

# EOF
