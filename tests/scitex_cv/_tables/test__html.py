#!/usr/bin/env python3
"""HTML table <-> grid conversion, including spans."""

from __future__ import annotations

from scitex_cv._tables._html import cells_to_grid, grid_to_html, parse_html_table

SPANNED = (
    "<table><tr><td rowspan='2'>地域</td><td colspan='2'>年度</td></tr>"
    "<tr><td>R6</td><td>R7</td></tr>"
    "<tr><td>全国</td><td>1.25</td><td>1.20</td></tr></table>"
)


def test_parse_resolves_colspan_and_rowspan_positions():
    # Arrange
    html = SPANNED
    # Act
    cells, _ = parse_html_table(html)
    # Assert
    assert cells[:3] == [(0, 0, 2, 1, "地域"), (0, 1, 1, 2, "年度"), (1, 1, 1, 1, "R6")]


def test_spanned_cells_make_a_rectangular_grid():
    # Arrange
    cells, _ = parse_html_table(SPANNED)
    # Act
    grid = cells_to_grid(cells)
    # Assert
    assert grid == [["地域", "年度", ""], ["", "R6", "R7"], ["全国", "1.25", "1.20"]]


def test_parse_reports_ragged_rows():
    # Arrange
    html = "<table><tr><td>a</td><td>b</td></tr><tr><td>c</td></tr></table>"
    # Act
    _, widths = parse_html_table(html)
    # Assert
    assert widths == [2, 1]


def test_parse_ignores_text_around_the_table_and_br():
    # Arrange
    html = "```html\n<table><tr><td>a<br>b</td></tr></table>\n```"
    # Act
    cells, _ = parse_html_table(html)
    # Assert
    assert cells == [(0, 0, 1, 1, "a b")]


def test_grid_to_html_escapes_and_marks_header_rows():
    # Arrange
    grid = [["<h>", "x"], ["1", "2"]]
    # Act
    html = grid_to_html(grid, n_header_rows=1)
    # Assert
    assert html == (
        "<table><tr><th>&lt;h&gt;</th><th>x</th></tr>"
        "<tr><td>1</td><td>2</td></tr></table>"
    )
