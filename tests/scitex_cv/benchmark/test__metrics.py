#!/usr/bin/env python3
"""Tests for scitex_cv.benchmark._metrics (pure functions, no engine)."""

import pytest

from scitex_cv.benchmark._metrics import (
    cer,
    char_bag_f1,
    field_scores,
    flag_calibration,
    levenshtein,
    normalize_field,
    normalize_text,
    omr_scores,
    summarize,
    wer,
)


@pytest.mark.parametrize(
    "a,b,d",
    [
        ("", "", 0),
        ("abc", "", 3),
        ("", "ab", 2),
        ("kitten", "sitting", 3),
        ("flaw", "lawn", 2),
        ("株式会社", "株式会杜", 1),
        ("abcdef", "azced", 3),
        ("sitting", "kitten", 3),
    ],
)
def test_levenshtein_returns_known_edit_distance(a, b, d):
    # Arrange
    expected = d
    # Act
    got = levenshtein(a, b)
    # Assert
    assert got == expected


def test_levenshtein_accepts_token_lists_for_word_distance():
    # Arrange
    ref, hyp = ["a", "b", "c"], ["a", "c"]
    # Act
    got = levenshtein(ref, hyp)
    # Assert
    assert got == 1


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("０７７－９５４ ー0348", "077-954-0348"),
        (" 株 式\n会社 ", "株式会社"),
        (None, ""),
    ],
)
def test_normalize_text_folds_width_dashes_and_whitespace(raw, expected):
    # Arrange
    value = raw
    # Act
    got = normalize_text(value)
    # Assert
    assert got == expected


@pytest.mark.parametrize(
    "raw,ftype,expected",
    [
        ("１,２３４人", "digits", "1234"),
        ("−5", "digits", "-5"),
        ("-", "digits", ""),
        ("株式会社 駿河", "text", "株式会社駿河"),
        ("0 7", "digit_boxes", "07"),
    ],
)
def test_normalize_field_applies_type_specific_rules(raw, ftype, expected):
    # Arrange
    value = raw
    # Act
    got = normalize_field(value, ftype)
    # Assert
    assert got == expected


@pytest.mark.parametrize(
    "ref,hyp,expected",
    [
        ("株式会社駿河", "株 式 会 社 駿 河", 0.0),
        ("abcd", "abxd", 0.25),
        ("", "", 0.0),
        ("", "x", 1.0),
    ],
)
def test_cer_ignores_whitespace_and_counts_edits_per_reference_char(ref, hyp, expected):
    # Arrange
    tolerance = 1e-9
    # Act
    got = cer(ref, hyp)
    # Assert
    assert abs(got - expected) < tolerance


def test_wer_counts_substituted_words_on_space_delimited_text():
    # Arrange
    ref, hyp = "the cat sat", "the dog sat"
    # Act
    got = wer(ref, hyp)
    # Assert
    assert got == pytest.approx(1 / 3)


@pytest.mark.parametrize(
    "ref,hyp,expected",
    [("ab\ncd", "cd\nab", 1.0), ("abcd", "wxyz", 0.0), ("", "", 1.0)],
)
def test_char_bag_f1_ignores_reading_order(ref, hyp, expected):
    # Arrange
    tolerance = 1e-9
    # Act
    got = char_bag_f1(ref, hyp)
    # Assert
    assert abs(got - expected) < tolerance


@pytest.fixture
def field_rows():
    truth = {
        "phone": {"value": "077-954-0348", "kind": "typed"},
        "n": {"value": "25", "kind": "handwritten"},
        "blank": {"value": "", "kind": "handwritten"},
    }
    pred = {
        "phone": {"value": "０７７－９５４－０３４８", "confidence": 0.8},
        "n": {"value": "25", "confidence": 0.4},
    }
    return {r["field"]: r for r in field_scores(truth, pred, {"n": "digits"})}


@pytest.mark.parametrize(
    "name,key,expected",
    [
        ("phone", "match", True),
        ("phone", "exact", False),
        ("n", "exact", True),
        ("blank", "match", True),
        ("blank", "confidence", None),
    ],
)
def test_field_scores_report_exact_normalised_and_missing_fields(
    field_rows, name, key, expected
):
    # Arrange
    row = field_rows[name]
    # Act
    got = row[key]
    # Assert
    assert got == expected


def test_omr_scores_compare_circled_option_sets():
    # Arrange
    truth = {"q1": {"answer": [1]}, "q2": {"answer": []}, "q3": {"answer": [0, 2]}}
    pred = {"q1": {"answer": [1]}, "q2": {"answer": [0]}, "q3": {"answer": [2, 0]}}
    # Act
    rows = {r["question"]: r["match"] for r in omr_scores(truth, pred)}
    # Assert
    assert rows == {"q1": True, "q2": False, "q3": True}


@pytest.fixture
def calibration():
    rows = [
        {"match": False, "confidence": 0.1},  # flagged, wrong
        {"match": True, "confidence": 0.2},  # flagged, right
        {"match": False, "confidence": 0.9},  # missed error
        {"match": True, "confidence": 0.95},
        {"match": True, "confidence": None},  # no confidence: unflagged
    ]
    return flag_calibration(rows, 0.5)


@pytest.mark.parametrize(
    "key,expected",
    [
        ("n_flagged", 2),
        ("n_errors", 2),
        ("precision", 0.5),
        ("recall", 0.5),
        ("residual_error_rate", 1 / 3),
    ],
)
def test_flag_calibration_reports_flag_quality(calibration, key, expected):
    # Arrange
    tolerance = 1e-9
    # Act
    got = calibration[key]
    # Assert
    assert abs(got - expected) < tolerance


def test_flag_calibration_without_flags_has_undefined_precision():
    # Arrange
    rows = [{"match": True, "confidence": 1.0}]
    # Act
    out = flag_calibration(rows, 0.5)
    # Assert
    assert out["precision"] is None


def test_summarize_skips_none_values_in_mean():
    # Arrange
    values = [1.0, None, 3.0]
    # Act
    out = summarize(values)
    # Assert
    assert (out["n"], out["mean"]) == (2, 2.0)


def test_summarize_of_empty_input_has_no_mean():
    # Arrange
    values = []
    # Act
    out = summarize(values)
    # Assert
    assert out["mean"] is None
