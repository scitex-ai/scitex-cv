#!/usr/bin/env python3
"""read_form on a synthetic Japanese FAX order form (real Tesseract, no mocks).

The form (``_synthetic_fax.py``) is drawn at FAX resolution and saved as a
G4 TIFF, like a received FAX. Recognition tests need tesseract with jpn+eng
data and a Japanese font; template and page-loading tests need neither.
"""

import hashlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import _synthetic_fax as synthetic  # noqa: E402

from scitex_cv import load_form_template, read_form  # noqa: E402
from scitex_cv._reading._form import load_pages  # noqa: E402
from scitex_cv._reading._tesseract import tesseract_languages  # noqa: E402

needs_ocr = pytest.mark.skipif(
    not {"jpn", "eng"} <= set(tesseract_languages()) or synthetic.find_font() is None,
    reason="needs tesseract jpn+eng data and a Japanese font",
)


@pytest.fixture(scope="module")
def form(tmp_path_factory):
    if synthetic.find_font() is None:
        pytest.skip("no Japanese font installed")
    path = tmp_path_factory.mktemp("fax") / "order.tif"
    return synthetic.make_form(path, synthetic.find_font())


@pytest.fixture(scope="module")
def reading(form):
    if not {"jpn", "eng"} <= set(tesseract_languages()):
        pytest.skip("needs tesseract jpn+eng data")
    return read_form(form, template=synthetic.template())


def _field(reading, name):
    return next(f for f in reading["fields"] if f["name"] == name)


@needs_ocr
@pytest.mark.parametrize("name", ["会社名", "電話番号", "品名", "数量"])
def test_printed_field_is_read_exactly(reading, name):
    # Arrange
    expected = synthetic.EXPECTED[name]
    # Act
    value = _field(reading, name)["value"]
    # Assert
    assert value == expected


@needs_ocr
def test_page_text_character_error_rate_is_below_five_percent(reading):
    # Arrange
    expected = synthetic.expected_page_text()
    got = "\n".join(
        line.replace(" ", "") for line in reading["pages"][0]["text"].splitlines()
        if line.strip()
    )  # fmt: skip
    # Act
    rate = synthetic.char_error_rate(expected, got)
    # Assert
    assert rate < 0.05


@needs_ocr
def test_empty_field_is_flagged_not_guessed(reading):
    # Arrange
    name = "備考"
    # Act
    field = _field(reading, name)
    # Assert
    assert (field["value"], field["needs_review"]) == (None, True)


@needs_ocr
def test_review_list_holds_exactly_the_flagged_fields(reading):
    # Arrange
    flagged = [f["name"] for f in reading["fields"] if f["needs_review"]]
    # Act
    review = [f["name"] for f in reading["review"]]
    # Assert
    assert review == flagged


@needs_ocr
def test_field_below_its_threshold_keeps_raw_text_but_no_value(form):
    # Arrange
    template = synthetic.template()
    template["fields"][0]["min_confidence"] = 101  # unreachable on purpose
    # Act
    field = read_form(form, template=template)["fields"][0]
    # Assert
    assert (field["value"], field["raw_text"], field["needs_review"]) == (
        None, synthetic.EXPECTED["会社名"], True)  # fmt: skip


@needs_ocr
def test_source_hash_names_the_original_bytes(reading, form):
    # Arrange
    digest = hashlib.sha256(form.read_bytes()).hexdigest()
    # Act
    recorded = reading["source"]["sha256"]
    # Assert
    assert recorded == digest


@needs_ocr
def test_each_field_records_the_deterministic_engine(reading):
    # Arrange
    fields = reading["fields"]
    # Act
    engines = {(f["engine"]["name"], f["engine"]["kind"]) for f in fields}
    # Assert
    assert engines == {("tesseract", "ocr")}


@needs_ocr
def test_character_error_rate_over_fields_is_zero(reading):
    # Arrange
    pairs = [
        (synthetic.EXPECTED[f["name"]], f["value"] or "") for f in reading["fields"]
    ]
    # Act
    rates = [synthetic.char_error_rate(want, got) for want, got in pairs]
    # Assert
    assert max(rates) == 0.0


def test_fax_tiff_pages_load_at_square_pixels(tmp_path):
    # Arrange
    from PIL import Image

    page = Image.new("1", (1728, 1145), 1)  # stx-allow: STX-NL001
    path = tmp_path / "standard.tif"
    page.save(path, compression="group4", dpi=(204, 98))  # stx-allow: STX-IO012
    # Act
    (loaded,) = load_pages(path.read_bytes())
    # Assert
    assert loaded.size == (1728, round(1145 * 204 / 98))  # stx-allow: STX-NL001


def test_template_box_must_be_ordered():
    # Arrange
    template = {"fields": [{"name": "a", "box": [50, 10, 20, 30]}]}
    # Act
    ctx = pytest.raises(ValueError, match="box")
    # Assert
    with ctx:
        load_form_template(template)


def test_template_names_must_be_unique():
    # Arrange
    template = {"fields": [{"name": "a", "box": [1, 1, 2, 2]},
                           {"name": "a", "box": [1, 1, 2, 2]}]}  # fmt: skip
    # Act
    ctx = pytest.raises(ValueError, match="unique")
    # Assert
    with ctx:
        load_form_template(template)


def test_non_document_bytes_are_refused():
    # Arrange
    data = b"hello"
    # Act
    ctx = pytest.raises(ValueError, match="not a PDF, TIFF")
    # Assert
    with ctx:
        load_pages(data)


if __name__ == "__main__":
    import os

    pytest.main([os.path.abspath(__file__), "-v"])

# EOF
