"""locate_text: what a vision-language model answers becomes lines in pixels, or an error that says why not."""

import json

import cv2
import numpy as np
import pytest

import scitex_cv as cv

PAGE = np.full((200, 400, 3), 255, np.uint8)
LINE = {"text": "青ペンです", "bbox_2d": [100, 250, 500, 750]}


def test_the_rectangle_is_given_in_pixels():
    # Arrange
    answer = json.dumps([LINE])
    # Act
    lines = cv.locate_text(PAGE, lambda png: answer)
    # Assert
    assert lines == [cv.TextLine("青ペンです", (40, 50, 200, 150))]


def test_the_model_gets_the_whole_picture():
    # Arrange
    seen = []
    # Act
    cv.locate_text(PAGE, lambda png: seen.append(png) or "[]")
    # Assert
    assert cv2.imdecode(np.frombuffer(seen[0], np.uint8), 1).shape == PAGE.shape


@pytest.mark.parametrize("image", [PAGE, PAGE[..., 0]])
def test_a_picture_without_text_has_no_lines(image):
    # Arrange
    answer = "[]"
    # Act
    lines = cv.locate_text(image, lambda png: answer)
    # Assert
    assert lines == []


def test_a_fence_around_the_answer_is_accepted():
    # Arrange
    answer = "```json\n" + json.dumps([LINE]) + "\n```"
    # Act
    lines = cv.locate_text(PAGE, lambda png: answer)
    # Assert
    assert lines[0].text == "青ペンです"


@pytest.mark.parametrize(
    "answer, reason",
    [
        ("", "not JSON"),
        ('[{"text": "青", "bbox_2d": [1, 2, 3', "not JSON"),
        ('{"text": "青"}', "not a list"),
        ('["青"]', "no text or no rectangle"),
        ('[{"text": "青"}]', "no text or no rectangle"),
        ('[{"text": "青", "bbox_2d": [1, 2, 3]}]', "no text or no rectangle"),
        ('[{"text": "青", "bbox_2d": [0, 0, 1347, 328]}]', "outside the picture"),
        ('[{"text": "青", "bbox_2d": [0, 0, true, 10]}]', "outside the picture"),
        ('[{"text": "青", "bbox_2d": [500, 0, 100, 10]}]', "empty"),
    ],
)
def test_an_answer_of_another_form_is_refused_with_the_reason(answer, reason):
    # Arrange
    vlm = lambda png: answer  # noqa: E731
    # Act
    reading = pytest.raises(cv.UnreadableAnswer, match=reason)
    # Assert
    with reading:
        cv.locate_text(PAGE, vlm)


def test_the_refused_answer_can_be_looked_at():
    # Arrange
    answer = "I see blue handwriting."
    # Act
    try:
        cv.locate_text(PAGE, lambda png: answer)
        kept = None
    except cv.UnreadableAnswer as error:
        kept = error.answer
    # Assert
    assert kept == answer


def test_an_unreachable_model_is_not_an_empty_page():
    # Arrange
    def vlm(png):
        raise ConnectionError("no answer")

    # Act
    reading = pytest.raises(ConnectionError)
    # Assert
    with reading:
        cv.locate_text(PAGE, vlm)


def test_a_picture_without_pixels_is_refused():
    # Arrange
    image = np.zeros((0, 10, 3), np.uint8)
    # Act
    reading = pytest.raises(ValueError, match="with pixels")
    # Assert
    with reading:
        cv.locate_text(image, lambda png: "[]")
