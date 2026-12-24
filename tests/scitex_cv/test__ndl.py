"""read_lines with the models of NDLOCR-Lite; the parts around them need no model."""

import hashlib
import os
from pathlib import Path

import numpy as np
import pytest

import scitex_cv as cv
from scitex_cv import _ndl

MODELS = os.environ.get("SCITEX_CV_NDL_MODELS")
needs_models = pytest.mark.skipif(not MODELS, reason="SCITEX_CV_NDL_MODELS names no folder with the models")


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
def test_only_letters_the_other_reading_does_not_confirm_are_named(text, other, doubtful):
    assert cv.doubtful_letters(text, other) == doubtful


def test_the_letters_ended_by_the_model_with_a_confidence_each():
    scores = np.full((4, len(_ndl._letters()) + 1), -10.0, np.float32)
    first, second = (_ndl._letters().index(letter) + 1 for letter in "本日")
    scores[0, first], scores[1, second], scores[2, 0], scores[3, first] = 10, 10, 10, 10
    text, sure = _ndl._decode(scores)
    assert text == "本日" and len(sure) == 2 and all(0.9 < value <= 1 for value in sure)


def test_a_line_found_twice_is_one_and_neighbours_stay():
    found = [((0, 0, 100, 20), 1), ((2, 1, 90, 19), 1), ((0, 22, 100, 40), 2)]
    assert sorted(_ndl._without_repeats(found)) == [((0, 0, 100, 20), 1), ((0, 22, 100, 40), 2)]


def test_without_models_it_says_how_to_get_them_and_downloads_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(_ndl.urllib.request, "urlretrieve", lambda *a: pytest.fail("downloaded"))
    with pytest.raises(FileNotFoundError, match="fetch_ndl_models"):
        cv.read_lines(np.full((50, 200, 3), 255, np.uint8), models=tmp_path)


def test_only_the_published_files_are_kept(tmp_path, monkeypatch):
    good = b"the published file"
    monkeypatch.setattr(_ndl, "MODELS", {"lines": ("a.onnx", hashlib.sha256(good).hexdigest())})
    asked = []

    def give(content):
        def retrieve(url, path):
            asked.append(url)
            Path(path).write_bytes(content)

        monkeypatch.setattr(_ndl.urllib.request, "urlretrieve", retrieve)

    give(b"something else")
    with pytest.raises(ValueError, match="checksum"):
        cv.fetch_ndl_models(tmp_path)
    assert list(tmp_path.iterdir()) == []
    give(good)
    assert cv.fetch_ndl_models(tmp_path) == tmp_path and (tmp_path / "a.onnx").read_bytes() == good
    cv.fetch_ndl_models(tmp_path)  # there already
    assert len(asked) == 2 and all(url.startswith("https://lab.ndl.go.jp/") for url in asked)


def test_the_list_of_letters_is_part_of_the_package():
    import sys

    if sys.version_info < (3, 11):
        pytest.skip("tomllib")
    import tomllib

    project = tomllib.loads((Path(__file__).parents[2] / "pyproject.toml").read_text(encoding="utf-8"))
    assert _ndl.LETTERS.name in project["tool"]["setuptools"]["package-data"]["scitex_cv"]
    assert len(_ndl._letters()) == 7141


def test_a_picture_without_pixels_is_refused():
    with pytest.raises(ValueError):
        cv.read_lines(np.zeros((0, 10, 3), np.uint8))


def _written(lines, size=40):
    from PIL import Image, ImageDraw, ImageFont

    font = next(
        (p for p in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",) if Path(p).is_file()),
        None,
    )
    if font is None:
        pytest.skip("no Japanese font")
    page = Image.new("RGB", (900, 120 * len(lines) + 40), "white")
    draw, font = ImageDraw.Draw(page), ImageFont.truetype(font, size)
    for number, line in enumerate(lines):
        draw.text((60, 40 + 120 * number), line, font=font, fill="black")
    return np.asarray(page)[..., ::-1]


@needs_models
@pytest.mark.parametrize("grey", [False, True])
def test_printed_lines_are_read_with_their_places(grey):
    image = _written(["静岡県の有効求人倍率", "来年も賃上げを続ける予定です。"])
    read = cv.read_lines(image[..., 0] if grey else image, models=MODELS)
    assert [line.text for line in read] == ["静岡県の有効求人倍率", "来年も賃上げを続ける予定です。"]
    for number, line in enumerate(read):
        left, top, right, bottom = line.box
        assert abs(left - 60) < 12 and 30 + 120 * number < top < bottom < 110 + 120 * number
        assert len(line.confidence) == len(line.text) and min(line.confidence) > 0.5


@needs_models
def test_an_empty_sheet_has_no_lines():
    assert cv.read_lines(np.full((300, 600, 3), 255, np.uint8), models=MODELS) == []
