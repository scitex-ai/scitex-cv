#!/usr/bin/env python3
"""Tests for set generation, form rendering and the run/score harness.

Uses a Japanese font when one is installed and Pillow's built-in font
otherwise (glyphs then render as boxes, which is enough to test structure).
The harness is exercised with the ground-truth engine, a real engine that
returns the truth, so a perfect score is the expected result.
"""

import json

import numpy as np
import pytest

from scitex_cv.benchmark import (
    GroundTruthEngine,
    default_font,
    find_japanese_font,
    generate_set,
    load_set,
    render_sheet,
    run_engine,
    score_run,
)
from scitex_cv.benchmark._content import sample_answers
from scitex_cv.benchmark._handwriting import DIGITS, WriterStyle, glyph_strokes

FONT = find_japanese_font() or default_font()
LEVELS = ["scan", "fax_poor"]


@pytest.fixture(scope="module")
def small_set(tmp_path_factory):
    out = tmp_path_factory.mktemp("set")
    generate_set(out, n_forms=2, split="dev", levels=LEVELS, font=FONT)
    return out


@pytest.fixture(scope="module")
def gt_scores(small_set, tmp_path_factory):
    run = run_engine(
        small_set, GroundTruthEngine(small_set), tmp_path_factory.mktemp("run")
    )
    return score_run(small_set, run)


def test_generate_set_writes_one_page_per_form_and_level(small_set):
    # Arrange
    manifest = json.loads((small_set / "manifest.json").read_text())
    # Act
    n = len(manifest["pages"])
    # Assert
    assert n == 2 * len(LEVELS)


def test_load_set_verifies_page_hashes(small_set):
    # Arrange
    root = small_set
    # Act
    manifest = load_set(root)
    # Assert
    assert manifest["root"] == str(root)


def test_load_set_rejects_a_modified_page(small_set, tmp_path):
    # Arrange
    import shutil

    copy = tmp_path / "copy"
    shutil.copytree(small_set, copy)
    page = json.loads((copy / "manifest.json").read_text())["pages"][0]["image"]
    (copy / page).write_bytes((copy / page).read_bytes() + b"\0")
    # Act
    call = lambda: load_set(copy)  # noqa: E731
    # Assert
    with pytest.raises(ValueError):
        call()


def test_generate_set_is_reproducible_for_a_seed(small_set, tmp_path):
    # Arrange
    generate_set(tmp_path, n_forms=2, split="dev", levels=LEVELS, font=FONT)
    first = json.loads((small_set / "manifest.json").read_text())["pages"]
    # Act
    second = json.loads((tmp_path / "manifest.json").read_text())["pages"]
    # Assert
    assert [p["sha256"] for p in first] == [p["sha256"] for p in second]


def test_generate_set_rejects_unknown_split(tmp_path):
    # Arrange
    out = tmp_path
    # Act
    call = lambda: generate_set(out, n_forms=1, split="train", font=FONT)  # noqa: E731
    # Assert
    with pytest.raises(ValueError):
        call()


def test_truth_records_degradation_parameters(small_set):
    # Arrange
    truth = json.loads((small_set / "truth" / "f000_fax_poor.json").read_text())
    # Act
    level = truth["degradation"]["level"]
    # Assert
    assert level == "fax_poor"


@pytest.mark.parametrize("layout", ["A", "B"])
def test_blank_sheet_has_no_answers(layout):
    # Arrange
    font = FONT
    # Act
    _, _, truth = render_sheet(layout, font, None)
    # Assert
    assert truth["fields"] == {} and truth["omr"] == {}


def test_render_sheet_rejects_unknown_layout():
    # Arrange
    font = FONT
    # Act
    call = lambda: render_sheet("Z", font)  # noqa: E731
    # Assert
    with pytest.raises(ValueError):
        call()


def test_filled_sheet_truth_matches_sampled_answers():
    # Arrange
    rng = np.random.default_rng(5)
    answers = sample_answers(rng)
    # Act
    _, _, truth = render_sheet("A", FONT, answers, rng)
    # Assert
    assert truth["fields"]["employees"]["value"] == answers.employees


def test_filled_sheet_differs_from_blank_form():
    # Arrange
    rng = np.random.default_rng(6)
    blank, _, _ = render_sheet("B", FONT, None)
    # Act
    filled, _, _ = render_sheet("B", FONT, sample_answers(rng), rng)
    # Assert
    assert (filled != blank).any()


@pytest.mark.parametrize("digit", DIGITS)
def test_glyph_strokes_stay_near_their_box(digit):
    # Arrange
    rng = np.random.default_rng(0)
    style = WriterStyle.sample(rng)
    # Act
    pts = np.vstack(glyph_strokes(digit, (100, 100, 60, 80), style, rng))
    # Assert
    assert pts.min() > 60 and pts.max() < 220


@pytest.mark.parametrize(
    "key", ["field_match", "field_exact", "omr_accuracy", "page_all_correct"]
)
def test_ground_truth_engine_scores_perfectly(gt_scores, key):
    # Arrange
    overall = gt_scores["overall"]
    # Act
    value = overall[key]
    # Assert
    assert value == 1.0


def test_ground_truth_engine_has_zero_cer(gt_scores):
    # Arrange
    overall = gt_scores["overall"]
    # Act
    value = overall["cer"]["mean"]
    # Assert
    assert value == 0.0


def test_score_run_reports_every_level(gt_scores):
    # Arrange
    by_level = gt_scores["by_level"]
    # Act
    levels = sorted(by_level)
    # Assert
    assert levels == sorted(LEVELS)


def test_run_records_engine_identity(gt_scores):
    # Arrange
    run = gt_scores["run"]
    # Act
    name = run["engine"]["name"]
    # Assert
    assert name == "ground-truth"
