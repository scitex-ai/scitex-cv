"""Where a detected box is cut into side-by-side tables (no models needed)."""

import numpy as np
import pytest

from scitex_cv._tables._rapid import split_side_by_side

BOX = (20.0, 20.0, 620.0, 420.0)


def ruled(columns, grey):
    """A page with a ruled table per ``(x1, x2)``, a word at the left of each of its 3 columns."""
    page = np.full((440, 640, 3), 255, np.uint8)
    for x1, x2 in columns:
        for y in range(20, 421, 40):
            page[y : y + 2, x1:x2] = grey
        for x in np.linspace(x1, x2 - 2, 4).astype(int):
            page[20:422, x : x + 2] = grey
            if x < x2 - 2:
                for y in range(30, 420, 40):
                    page[y : y + 20, x + 8 : x + 50] = 0
    return page


@pytest.mark.parametrize("grey", [0, 136, 200])
def test_the_white_space_between_two_columns_is_no_gap(grey):
    # Arrange
    page = ruled([(20, 620)], grey)
    # Act
    parts = split_side_by_side(page, BOX)
    # Assert
    assert parts == [BOX]


@pytest.mark.parametrize("grey", [0, 136, 200])
def test_two_tables_are_cut_only_at_the_space_between_them(grey):
    # Arrange
    page = ruled([(20, 300), (340, 620)], grey)
    # Act
    parts = split_side_by_side(page, BOX)
    # Assert
    assert [(p[0], p[2]) for p in parts] == [(20.0, 300.0), (340.0, 620.0)]
