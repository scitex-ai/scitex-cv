"""Where a detected box is cut into side-by-side tables (no models needed)."""

import os
import subprocess
import sys
from pathlib import Path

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

def test_check_opencv_rejects_overlapping_distributions(tmp_path):
    # Arrange
    for name in ("opencv_python", "opencv_contrib_python_headless"):
        dist_info = tmp_path / f"{name}-4.13.0.dist-info"
        dist_info.mkdir()
        (dist_info / "METADATA").write_text(
            f"Name: {name.replace('_', '-')}\nVersion: 4.13.0\n", encoding="utf-8"
        )
    source = Path(__file__).resolve().parents[3] / "src"
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(map(str, (tmp_path, source)))}

    # Act
    result = subprocess.run(
        [sys.executable, "-c", "from scitex_cv._tables._rapid import check_opencv; check_opencv()"],
        env=env, capture_output=True, text=True, check=False,
    )

    # Assert
    assert "Multiple OpenCV wheels are installed" in result.stderr


@pytest.mark.parametrize(
    ("statement", "wheels", "expected"),
    [
        ("import scitex_cv", ("opencv-python", "opencv-python-headless"), []),
        ("from scitex_cv import read_tables", ("opencv-python-headless",), []),
        (
            "from scitex_cv import read_tables",
            ("opencv-python", "opencv-python-headless"),
            [
                "Multiple OpenCV wheels are installed: opencv-python, "
                "opencv-python-headless. In a dedicated table-reading virtual "
                "environment, run: scitex-cv tables repair-opencv"
            ],
        ),
    ],
)
def test_table_import_warns_about_overlapping_opencv(statement, wheels, expected):
    # Arrange
    probe = f"""
from importlib import metadata
from unittest.mock import patch
import warnings

wheels = {wheels!r}

def find_wheel(name):
    if name in wheels:
        return object()
    raise metadata.PackageNotFoundError(name)

with patch.object(metadata, "distribution", side_effect=find_wheel):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", RuntimeWarning)
        {statement}
    for warning in caught:
        print(warning.message)
"""

    # Act
    result = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, check=True
    )

    # Assert
    assert result.stdout.splitlines() == expected
