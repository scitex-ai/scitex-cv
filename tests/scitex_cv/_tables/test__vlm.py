#!/usr/bin/env python3
"""Cross-checking two readings: disagreements are flagged, never chosen."""

from __future__ import annotations

import pytest

from scitex_cv._tables._types import Cell, Table
from scitex_cv._tables._vlm import _TABLE_RE, cross_check


def _table(rows, method, warnings=(), geometry=True):
    cells = [
        Cell(
            r, c, t,
            bbox=(10.0 * c, 10.0 * r, 10.0 * c + 9, 10.0 * r + 9) if geometry else None,
        )
        for r, row in enumerate(rows)
        for c, t in enumerate(row)
        if t
    ]
    return Table(rows=[list(r) for r in rows], bbox=(0, 0, 100, 40), cells=cells,
                 method=method, warnings=list(warnings), n_header_rows=1)


@pytest.fixture
def disputed():
    rapid = _table([["", "R6", "R7"], ["全国", "1.25", "1.20"]], "rapid",
                   warnings=["something failed"])
    vlm = _table([["", "R6", "R7"], ["全国", "1.25", "1.28"]], "vlm", geometry=False)
    return cross_check(rapid, vlm)


def test_cross_check_records_both_readings_of_a_disputed_cell(disputed):
    # Arrange
    table = disputed
    # Act
    cell = next(c for c in table.cells if c.candidates)
    # Assert
    assert (cell.row, cell.col, cell.text, cell.candidates, cell.bbox) == (
        1, 2, "", {"rapid": "1.20", "vlm": "1.28"}, (20.0, 10.0, 29.0, 19.0)
    )


def test_cross_check_does_not_choose_a_value(disputed):
    # Arrange
    table = disputed
    # Act
    value = table.rows[1][2]
    # Assert
    assert value == ""


def test_cross_check_warns_about_the_disputed_cell(disputed):
    # Arrange
    table = disputed
    # Act
    hits = [w for w in table.warnings if "disagree at row 1, column 2" in w]
    # Assert
    assert len(hits) == 1


def test_cross_check_keeps_agreed_cells_with_geometry(disputed):
    # Arrange
    table = disputed
    # Act
    cell = next(c for c in table.cells if (c.row, c.col) == (1, 1))
    # Assert
    assert (table.method, cell.text, cell.bbox) == ("rapid+vlm", "1.25", (10.0, 10.0, 19.0, 19.0))


def test_df_shows_disputed_cells_as_missing():
    # Arrange
    pd = pytest.importorskip("pandas")
    rapid = _table([["", "R6"], ["全国", "1.25"], ["県", "1.10"]], "rapid", warnings=["x"])
    vlm = _table([["", "R6"], ["全国", "1.26"], ["県", "1.10"]], "vlm")
    # Act
    df = cross_check(rapid, vlm).df
    # Assert
    assert (pd.isna(df.iloc[0, 1]), df.iloc[1, 1]) == (True, "1.10")


def test_rows_with_different_value_counts_are_not_cross_checked():
    # Arrange — rapid merged two header cells and lost a body column too
    rapid = _table([["", "9月 10月", ""], ["全国", "1.19", "1.19"]], "rapid",
                   warnings=["header count 1 != value count 2"])
    vlm = _table([["", "8月", "9月", "10月"], ["全国", "1.18", "1.19", "1.19"]], "vlm")
    # Act
    t = cross_check(rapid, vlm)
    # Assert
    assert (t.method, any("not cross-checked" in w for w in t.warnings)) == ("vlm", True)


def test_vlm_answer_extraction_ignores_fences():
    # Arrange
    answer = "Here you go:\n```html\n<table><tr><td>1</td></tr></table>\n```"
    # Act
    m = _TABLE_RE.search(answer)
    # Assert
    assert m.group(0) == "<table><tr><td>1</td></tr></table>"
