#!/usr/bin/env python3
"""read_tables on a real scanned page — no mocks.

Fixture: ``fixtures/shizuoka-labour-2026-10-p1-ratio-table.png`` is a crop of
page 1 of 静岡労働局「最近の雇用失業情勢」(令和7年10月分, file 002903802.pdf),
an image-only PDF (0 characters in its text layer), rendered at 300 dpi,
grayscale, 16 colours, cropped to the 有効求人倍率 table band (2250x490 px).
Public statistics of the Shizuoka Labour Bureau, used here as a test input.

Expected values were checked against the page image by eye and against an
independent vision-LLM transcript of the same page.

Requires the ``tables`` extra and the local models (``scitex-cv models
fetch``); otherwise each test is skipped with the reason.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scitex_cv._tables import ModelsMissingError, list_models
from scitex_cv._tables._rapid import check_opencv

FIXTURE = Path(__file__).parent / "fixtures" / "shizuoka-labour-2026-10-p1-ratio-table.png"

_EXTRA = "'tables' extra not installed: pip install 'scitex-cv[tables]'"
pytest.importorskip("rapid_table", reason=_EXTRA)
pytest.importorskip("rapidocr", reason=_EXTRA)
pytest.importorskip("onnxruntime", reason=_EXTRA)
pytest.importorskip("img2table", reason=_EXTRA)
_MODELS_PRESENT = all(m["present"] for m in list_models())


def _opencv_is_usable() -> bool:
    """The program's own check: an overwritten wheel leaves an empty ``cv2.ximgproc``."""
    try:
        check_opencv()
    except ImportError:
        return False
    return True


pytestmark = [
    pytest.mark.skipif(
        not _MODELS_PRESENT,
        reason="table models not in the local model dir: run `scitex-cv models fetch`",
    ),
    pytest.mark.skipif(
        not _opencv_is_usable(),
        reason="cv2.ximgproc missing: keep only opencv-contrib-python-headless "
        "(see the 'tables' extra in pyproject.toml)",
    ),
]

HEADER = ["", "令和3年度", "令和4年度", "令和5年度", "令和6年度", "令和7年度",
          "令和7年10月", "11月", "12月", "令和8年1月", "2月", "3月", "4月", "5月",
          "6月", "7月", "8月", "9月", "10月"]
ZENKOKU = ["1.16", "1.31", "1.29", "1.25", "1.20", "1.19", "1.19", "1.20", "1.18",
           "1.19", "1.18", "1.18", "1.17", "1.18", "1.18", "1.18", "1.19", "1.19"]
JURI = ["1.15", "1.29", "1.21", "1.11", "1.07", "1.07", "1.07", "1.09", "1.06",
        "1.06", "1.08", "1.06", "1.09", "1.08", "1.10", "1.08", "1.11", "1.10"]
SHUGYO = ["1.22", "1.39", "1.33", "1.26", "1.20", "1.19", "1.19", "1.20", "1.19",
          "1.19", "1.20", "1.19", "1.20", "1.22", "1.23", "1.20", "1.24", "1.23"]


@pytest.fixture(scope="module")
def tables():
    from scitex_cv import read_tables

    return read_tables(FIXTURE, engine="rapid")


def test_one_table_is_found(tables):
    # Arrange
    found = tables
    # Act
    n = len(found)
    # Assert
    assert n == 1


def test_header_row_is_read_and_split_per_column(tables):
    # Arrange
    t = tables[0]
    # Act
    header = (t.n_header_rows, t.rows[0])
    # Assert
    assert header == (1, HEADER)


def test_zenkoku_row_values(tables):
    # Arrange
    t = tables[0]
    # Act
    row = t.rows[1]
    # Assert
    assert row == ["全国"] + ZENKOKU


def test_shizuoka_juri_row_values(tables):
    # Arrange
    t = tables[0]
    # Act
    row = t.rows[2]
    # Assert
    assert row == ["静岡県(受理地別)"] + JURI


def test_shizuoka_shugyo_row_values(tables):
    # Arrange — the label OCR may read 別 as the CN variant 别; values only
    t = tables[0]
    # Act
    values = t.rows[3][1:]
    # Assert
    assert values == SHUGYO


def test_all_checks_pass(tables):
    # Arrange
    t = tables[0]
    # Act
    warnings = t.warnings
    # Assert
    assert (t.ok, warnings, t.method) == (True, [], "rapid")


def test_side_by_side_tables_are_joined(tables):
    # Arrange
    t = tables[0]
    # Act
    joined = [n for n in t.notes if "joined 2 side-by-side tables" in n]
    # Assert
    assert len(joined) == 1


def test_cells_carry_page_geometry_and_confidence(tables):
    # Arrange
    t = tables[0]
    x1, y1, x2, y2 = t.bbox
    # Act
    cell = next(c for c in t.cells if (c.row, c.col) == (1, 1))
    cx1, cy1, cx2, cy2 = cell.bbox
    # Assert
    assert (cell.text, x1 <= cx1 < cx2 <= x2 and y1 <= cy1 < cy2 <= y2,
            cell.confidence > 0.9) == ("1.16", True, True)


def test_dataframe_uses_the_header_as_columns(tables):
    # Arrange
    df = tables[0].df
    # Act
    value = df.loc[df[""] == "全国", "10月"].item()
    # Assert
    assert (list(df.columns), value, df.attrs["method"]) == (HEADER, "1.19", "rapid")


def test_html_marks_the_header_row(tables):
    # Arrange
    t = tables[0]
    # Act
    html = t.html
    # Assert
    assert html.startswith("<table><tr><th></th><th>令和3年度</th>")


def test_to_dict_carries_rows_and_cells(tables):
    # Arrange
    t = tables[0]
    # Act
    d = t.to_dict()
    # Assert
    assert (d["ok"], d["rows"], len(d["cells"])) == (True, t.rows, len(t.cells))


def test_vlm_engine_receives_a_png_crop():
    # Arrange
    from scitex_cv import read_tables

    seen = []

    def vlm(png: bytes) -> str:  # a real callable honouring the contract
        seen.append(png)
        return "<table><tr><td></td><td>R7</td></tr><tr><td>全国</td><td>1.20</td></tr></table>"

    # Act
    out = read_tables(FIXTURE, engine="vlm", vlm=vlm)
    # Assert
    assert (len(seen), seen[0][:8], out[0].method, out[0].rows) == (
        1, b"\x89PNG\r\n\x1a\n", "vlm", [["", "R7"], ["全国", "1.20"]]
    )


def _raised(fn):
    try:
        fn()
    except Exception as e:  # the exception IS the result under test
        return e
    return None


def test_missing_models_fail_loud_without_downloading(tmp_path):
    # Arrange
    from scitex_cv import read_tables

    # Act
    err = _raised(lambda: read_tables(FIXTURE, engine="rapid", models_dir=tmp_path))
    # Assert
    assert (
        isinstance(err, ModelsMissingError),
        "scitex-cv models fetch" in str(err),
        list(tmp_path.iterdir()),
    ) == (True, True, [])


def test_unknown_engine_is_rejected():
    # Arrange
    from scitex_cv import read_tables

    # Act
    err = _raised(lambda: read_tables(FIXTURE, engine="paddle"))
    # Assert
    assert isinstance(err, ValueError) and "engine must be one of" in str(err)


def test_vlm_engine_needs_a_callable():
    # Arrange
    from scitex_cv import read_tables

    # Act
    err = _raised(lambda: read_tables(FIXTURE, engine="vlm"))
    # Assert
    assert isinstance(err, ValueError) and "needs a vlm callable" in str(err)


def test_to_numeric_df_parses_values_and_keeps_labels(tables):
    # Arrange
    t = tables[0]
    # Act
    df = t.to_numeric_df()
    # Assert
    assert (df.iloc[0, 0], df.iloc[0, 1], df.iloc[0, 18]) == ("全国", 1.16, 1.19)
