#!/usr/bin/env python3
"""Consistency checks on table grids — pure functions, no optional deps."""

from __future__ import annotations

import pytest

from scitex_cv._tables._checks import (
    check_grid,
    count_header_rows,
    is_numeric,
    parse_number,
)

GOOD = [
    ["", "令和6年度", "令和7年度"],
    ["全国", "1.25", "1.20"],
    ["静岡県", "1.11", "1.07"],
]


@pytest.mark.parametrize(
    "text", ["1.16", "1,234", "-0.5", "△1.2", "▲3", "12%", "１．２", "(3)", ".5"]
)
def test_is_numeric_accepts_printed_numbers(text):
    # Arrange
    printed = text
    # Act
    result = is_numeric(printed)
    # Assert
    assert result


@pytest.mark.parametrize("text", ["", "令和3年度", "1.2.3", "abc", "1.19 1.19x"])
def test_is_numeric_rejects_labels(text):
    # Arrange
    printed = text
    # Act
    result = is_numeric(printed)
    # Assert
    assert not result


def test_count_header_rows_finds_the_label_row():
    # Arrange
    rows = GOOD
    # Act
    n = count_header_rows(rows)
    # Assert
    assert n == 1


def test_count_header_rows_is_zero_for_text_only_tables():
    # Arrange
    rows = [["a", "b"], ["c", "d"]]
    # Act
    n = count_header_rows(rows)
    # Assert
    assert n == 0


def test_check_grid_passes_a_consistent_table():
    # Arrange
    rows = GOOD
    # Act
    warns = check_grid(rows, 1)
    # Assert
    assert warns == []


def test_check_grid_flags_a_value_column_without_header():
    # Arrange — the measured failure: two header labels merged into one
    # cell, so the last value column has no header of its own.
    rows = [["", "9月 10月", ""], ["全国", "1.19", "1.19"], ["静岡県", "1.11", "1.10"]]
    # Act
    warns = check_grid(rows, 1)
    # Assert
    assert any("header count 1 != value count 2" in w for w in warns)


def test_check_grid_flags_repeated_header_cells():
    # Arrange
    rows = [
        ["", "令和3年度 令和4年度", "令和3年度 令和4年度"],
        ["全国", "1.16", "1.31"],
        ["静岡県", "1.15", "1.29"],
    ]
    # Act
    warns = check_grid(rows, 1)
    # Assert
    assert any("repeat" in w for w in warns)


def test_check_grid_flags_an_empty_column():
    # Arrange
    rows = [["", "a", ""], ["x", "1.0", ""], ["y", "2.0", ""]]
    # Act
    warns = check_grid(rows, 1)
    # Assert
    assert any("column 2 is empty" in w for w in warns)


def test_check_grid_flags_ragged_rows():
    # Arrange
    rows = [["", "a"], ["x", "1.0"], ["y", "2.0"]]
    # Act
    warns = check_grid(rows, 1, raw_row_widths=[2, 1, 2])
    # Assert
    assert any("ragged rows" in w for w in warns)


def test_check_grid_flags_a_letter_in_a_numeric_column():
    # Arrange
    rows = [["", "v"], ["a", "1.0"], ["b", "2.0"], ["c", "1o9"]]
    # Act
    warns = check_grid(rows, 1)
    # Assert
    assert any("non-numeric value '1o9'" in w for w in warns)


def test_check_grid_flags_two_values_in_one_cell():
    # Arrange
    rows = [["", "v", "w"], ["a", "1.19 1.19", "1.20"], ["b", "1.07 1.07", "1.09"]]
    # Act
    warns = check_grid(rows, 1)
    # Assert
    assert any("holds 2 values" in w for w in warns)


def test_check_grid_flags_low_ocr_confidence():
    # Arrange
    confidences = {(1, 1): 0.42}
    # Act
    warns = check_grid(GOOD, 1, confidences=confidences)
    # Assert
    assert any("low OCR confidence 0.42" in w for w in warns)


@pytest.mark.parametrize(
    "text, value",
    [
        ("1.16", 1.16),
        ("1,234", 1234.0),
        ("△1.2", -1.2),
        ("▲3", -3.0),
        ("−0.5", -0.5),
        ("１２．５", 12.5),
        ("12%", 12.0),
        ("(3)", 3.0),
        ("+2", 2.0),
    ],
)
def test_parse_number_reads_printed_notation(text, value):
    # Arrange
    printed = text
    # Act
    got = parse_number(printed)
    # Assert
    assert got == value


@pytest.mark.parametrize("text", ["", "令和3年度", "1.19 1.19", "n/a"])
def test_parse_number_returns_none_for_non_numbers(text):
    # Arrange
    printed = text
    # Act
    got = parse_number(printed)
    # Assert
    assert got is None


@pytest.mark.parametrize(
    "glued",
    [
        "2026-0942,731",
        "321,789456,123",
        "1.191.19",
        "2026-107,431",
        "2026/1242,731",
        "２０２６-０９４２，７３１",
    ],
)
def test_check_grid_flags_glued_values_when_the_whole_column_is_glued(glued):
    # Arrange
    rows = [["A", glued], ["B", glued], ["C", glued]]
    # Act
    warns = check_grid(rows, 0)
    # Assert
    assert sum("glued" in w for w in warns) == 3


@pytest.mark.parametrize(
    "printed",
    [
        "1,234,567",
        "38,260",
        "△1,234.5",
        "2026-10",
        "2026.10.01",
        "1.19",
        "0.12345",
        "第3,000回",
        "1,234円",
        "10,000人以上",
        "2026年9月",
        "03-1234-5678",
        "2026-10 5件",
        "2026-10-05",
        "2,026-10",
    ],
)
def test_check_grid_keeps_quiet_about_a_text_column_with_one_value(printed):
    # Arrange
    rows = [["A", printed], ["B", printed], ["C", printed]]
    # Act
    warns = check_grid(rows, 0)
    # Assert
    assert warns == []


def test_check_grid_names_the_cell_of_a_glued_value_once():
    # Arrange
    rows = [["", "x"], ["A", "1,234"], ["B", "2,345"], ["C", "3,4564,567"]]
    # Act
    warns = [w for w in check_grid(rows, 1) if "glued" in w]
    # Assert
    assert warns == [
        "cell at row 3, column 1 '3,4564,567' looks like two values glued together"
    ]
