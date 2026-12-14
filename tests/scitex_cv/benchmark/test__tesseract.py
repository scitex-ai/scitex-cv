#!/usr/bin/env python3
"""Tests for the deterministic Tesseract baseline.

Registration runs everywhere (OpenCV only). Anything that calls the
``tesseract`` binary is skipped when it is not installed — no mocks.
"""

import shutil

import cv2
import numpy as np
import pytest

from scitex_cv.benchmark import (
    TesseractEngine,
    default_font,
    find_japanese_font,
    generate_set,
    register,
    run_engine,
    score_run,
)

FONT = find_japanese_font() or default_font()
_HAS_TESS = shutil.which("tesseract") is not None
needs_tesseract = pytest.mark.skipif(not _HAS_TESS, reason="tesseract not installed")


@pytest.fixture(scope="module")
def form_and_page():
    from scitex_cv.benchmark import render_sheet

    blank, _, _ = render_sheet("A", FONT, None)
    gray = cv2.cvtColor(blank, cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), 1.2, 1.0)
    m[:, 2] += (14, -9)
    page = cv2.warpAffine(gray, m, (w, h), borderValue=255)
    return gray, page, m


def test_register_recovers_a_known_affine(form_and_page):
    # Arrange
    form, page, truth = form_and_page
    # Act
    warp = register(page, form)
    # Assert
    assert np.abs(warp[:, 2] - truth[:, 2]).max() < 3.0


def test_engine_info_names_engine_and_thresholds():
    # Arrange
    engine = TesseractEngine()
    # Act
    info = engine.info()
    # Assert
    assert {"name", "version", "omr_threshold", "blank_ink"} <= set(info)


@needs_tesseract
def test_tesseract_baseline_reads_a_clean_set(tmp_path):
    # Arrange
    set_dir = tmp_path / "set"
    generate_set(set_dir, n_forms=1, split="dev", levels=["scan"], font=FONT)
    # Act
    run = run_engine(set_dir, TesseractEngine(), tmp_path / "run")
    scores = score_run(set_dir, run)
    # Assert
    assert scores["overall"]["omr_accuracy"] >= 0.8
