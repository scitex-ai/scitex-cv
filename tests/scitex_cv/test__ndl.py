"""read_lines with the models of NDLOCR-Lite; the parts around them need no model."""

import hashlib
import os
from pathlib import Path

import numpy as np
import pytest

import scitex_cv as cv
from scitex_cv import _ndl

MODELS = os.environ.get("SCITEX_CV_NDL_MODELS")
FONT = Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")
LINES = ["静岡県の有効求人倍率", "来年も賃上げを続ける予定です。"]
needs_models = pytest.mark.skipif(
    not (MODELS and FONT.is_file()),
    reason="SCITEX_CV_NDL_MODELS names no folder with the models, or no Japanese font",
)


@pytest.mark.parametrize(
    "text, other, doubtful",
    [
        ("青ペンです", "青ペンです", []),
        ("赤ペンです．", "ホペンです", [0]),
        ("テストです。", "テストです", []),  # a full stop is no letter to look at
        ("特にならない", "好にないです", [0, 3, 4, 5]),
        ("バスない", "バスがない", [1, 2]),  # something is missing between these two
        ("", "あ", []),
        ("あ", "", [0]),
    ],
)
def test_doubtful_letters_are_those_the_other_reading_lacks(text, other, doubtful):
    # Arrange
    readings = (text, other)
    # Act
    named = cv.doubtful_letters(*readings)
    # Assert
    assert named == doubtful


@pytest.fixture
def decoded():
    """本日, then the end, then a letter that no longer counts."""
    letters = _ndl._letters()
    scores = np.full((4, len(letters) + 1), -10.0, np.float32)
    for row, column in enumerate([letters.index("本") + 1, letters.index("日") + 1, 0, 1]):
        scores[row, column] = 10
    return _ndl._decode(scores)


def test_the_end_mark_ends_the_text(decoded):
    # Arrange
    text, _ = decoded
    # Act
    read = text
    # Assert
    assert read == "本日"


def test_every_letter_has_a_confidence_from_zero_to_one(decoded):
    # Arrange
    text, sure = decoded
    # Act
    fitting = [value for value in sure if 0.9 < value <= 1]
    # Assert
    assert len(fitting) == len(text)


def test_a_line_found_twice_is_one_and_neighbours_stay():
    # Arrange
    found = [((0, 0, 100, 20), 1), ((2, 1, 90, 19), 1), ((0, 22, 100, 40), 2)]
    # Act
    kept = sorted(_ndl._without_repeats(found))
    # Assert
    assert kept == [((0, 0, 100, 20), 1), ((0, 22, 100, 40), 2)]


def test_without_models_it_says_how_to_get_them(tmp_path):
    # Arrange
    image = np.full((50, 200, 3), 255, np.uint8)
    # Act
    reading = pytest.raises(FileNotFoundError, match="fetch_ndl_models")
    # Assert
    with reading:
        cv.read_lines(image, models=tmp_path)


@pytest.fixture
def published(tmp_path):
    """A place with one file to download, and the list that names it."""
    source = tmp_path / "published"
    source.mkdir()
    (source / "a.onnx").write_bytes(b"the published file")
    digest = hashlib.sha256(b"the published file").hexdigest()
    return source, f"{source.as_uri()}/", [("a.onnx", digest)], tmp_path / "models"


def test_a_published_file_is_downloaded(published):
    # Arrange
    _, base, files, place = published
    # Act
    _ndl._fetch(place, base, files)
    # Assert
    assert (place / "a.onnx").read_bytes() == b"the published file"


def test_a_file_that_is_there_is_not_downloaded_again(published):
    # Arrange
    source, base, files, place = published
    _ndl._fetch(place, base, files)
    (source / "a.onnx").unlink()
    # Act
    again = _ndl._fetch(place, base, files)
    # Assert
    assert (again / "a.onnx").is_file()


def test_a_file_with_another_checksum_is_refused(published):
    # Arrange
    source, base, files, place = published
    (source / "a.onnx").write_bytes(b"something else")
    # Act
    fetching = pytest.raises(ValueError, match="checksum")
    # Assert
    with fetching:
        _ndl._fetch(place, base, files)


def test_nothing_is_left_of_a_refused_file(published):
    # Arrange
    source, base, files, place = published
    (source / "a.onnx").write_bytes(b"something else")
    # Act
    try:
        _ndl._fetch(place, base, files)
    except ValueError:
        pass
    # Assert
    assert list(place.iterdir()) == []


def test_the_models_come_from_the_library_itself():
    # Arrange
    base = _ndl.MODELS_FROM
    # Act
    host = base.split("/")[:3]
    # Assert
    assert host == ["https:", "", "lab.ndl.go.jp"]


def test_the_list_of_letters_is_complete():
    # Arrange
    letters = _ndl._letters()
    # Act
    count = len(letters)
    # Assert
    assert count == 7141


def test_a_picture_without_pixels_is_refused():
    # Arrange
    image = np.zeros((0, 10, 3), np.uint8)
    # Act
    reading = pytest.raises(ValueError)
    # Assert
    with reading:
        cv.read_lines(image)


@pytest.fixture(scope="module")
def page():
    from PIL import Image, ImageDraw, ImageFont

    sheet = Image.new("RGB", (900, 280), "white")
    draw, font = ImageDraw.Draw(sheet), ImageFont.truetype(str(FONT), 40)
    for number, line in enumerate(LINES):
        draw.text((60, 40 + 120 * number), line, font=font, fill="black")
    return np.asarray(sheet)[..., ::-1]


@needs_models
@pytest.mark.parametrize("grey", [False, True])
def test_printed_lines_are_read_from_the_top(page, grey):
    # Arrange
    image = page[..., 0] if grey else page
    # Act
    read = cv.read_lines(image, models=MODELS)
    # Assert
    assert [line.text for line in read] == LINES


@needs_models
@pytest.mark.parametrize("number", [0, 1])
def test_the_box_is_where_the_line_stands(page, number):
    # Arrange
    top_left = np.array([60, 48 + 120 * number])
    # Act
    box = cv.read_lines(page, models=MODELS)[number].box
    # Assert
    assert np.abs(np.array(box[:2]) - top_left).max() < 14


@needs_models
def test_every_letter_read_has_its_confidence(page):
    # Arrange
    read = cv.read_lines(page, models=MODELS)
    # Act
    counts = [len(line.confidence) for line in read]
    # Assert
    assert counts == [len(line) for line in LINES]


@needs_models
def test_an_empty_sheet_has_no_lines():
    # Arrange
    sheet = np.full((300, 600, 3), 255, np.uint8)
    # Act
    read = cv.read_lines(sheet, models=MODELS)
    # Assert
    assert read == []
