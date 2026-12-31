#!/usr/bin/env python3
# File: src/scitex_cv/_text.py
"""Where the lines of text are on a picture, asked of a vision-language model: ``locate_text``.

scitex-cv does not talk to any model server. The caller passes ``vlm``, a
callable that takes PNG bytes and returns the model's answer, as for
:func:`scitex_cv.read_tables`. :data:`VLM_TEXT_PROMPT` is the instruction it
should send, :data:`VLM_TEXT_SCHEMA` the JSON schema for servers that can hold
an answer to one.

Use it for the places. Each line comes with the words the model gave, but asked
for both at once a model reads worse than asked for the words alone: for a text
to rely on, ask a second time, for the text only.

A model that thinks before it answers needs room (16,384 tokens, not 2,048). A
callable that sees its answer cut off at the limit should raise and say so;
here such an answer is only "not JSON".

The answer is checked, never repaired: what is not a list of lines with a
rectangle inside the picture raises :class:`UnreadableAnswer`. The check says
nothing about the words. A model can return a fluent sentence nobody wrote.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Callable

import numpy as np

__all__ = ["TextLine", "UnreadableAnswer", "VLM_TEXT_PROMPT", "VLM_TEXT_SCHEMA", "locate_text"]

#: The rectangles are asked for in thousandths of the picture's width and height.
SCALE = 1000

VLM_TEXT_PROMPT = (
    "Transcribe the text in this image, line by line. Copy it exactly as written; "
    "do not correct, complete, shorten or translate anything. Write 〓 for a letter "
    "you cannot read. Return ONLY a JSON array with one object per line: "
    '{"text": "...", "bbox_2d": [left, top, right, bottom]}. The coordinates are '
    f"integers from 0 to {SCALE}, relative to the width and height of the image. "
    "If there is no text, return []."
)

VLM_TEXT_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "text": {"type": "string"},
            "bbox_2d": {
                "type": "array",
                "items": {"type": "integer", "minimum": 0, "maximum": SCALE},
                "minItems": 4,
                "maxItems": 4,
            },
        },
        "required": ["text", "bbox_2d"],
        "additionalProperties": False,
    },
}

_FENCED = re.compile(r"\A```(?:json)?\s*(.*?)\s*```\Z", re.DOTALL)


class UnreadableAnswer(ValueError):
    """The model's answer is not a list of lines with rectangles; ``answer`` holds it."""

    def __init__(self, reason: str, answer: str):
        super().__init__(reason)
        self.answer = answer


@dataclass(frozen=True)
class TextLine:
    """One line as read; ``box`` is ``(left, top, right, bottom)`` in pixels of the picture."""

    text: str
    box: tuple[int, int, int, int]


def locate_text(image: np.ndarray, vlm: Callable[[bytes], str]) -> list[TextLine]:
    """The lines of text on a picture (BGR or grey) with their rectangles, as *vlm* reads them.

    Raises :class:`UnreadableAnswer` when the answer has another form. What
    *vlm* itself raises is passed on.

    An empty list means that the model reported no text, not that there is
    none: models do overlook writing. Where you know of ink on the picture,
    show it to a person instead of taking it for blank.
    """
    import cv2

    if image.ndim not in (2, 3) or image.size == 0:
        raise ValueError("expected a grey or colour image with pixels")
    done, png = cv2.imencode(".png", image)
    if not done:
        raise ValueError("could not encode the image")
    height, width = image.shape[:2]
    answer = vlm(png.tobytes()) or ""
    return [_line(entry, width, height, answer) for entry in _entries(answer)]


def _entries(answer: str) -> list:
    fenced = _FENCED.match(answer.strip())
    try:
        entries = json.loads(fenced[1] if fenced else answer)
    except ValueError as error:
        raise UnreadableAnswer(f"the answer is not JSON: {error}", answer) from error
    if not isinstance(entries, list):
        raise UnreadableAnswer("the answer is not a list of lines", answer)
    return entries


def _line(entry, width: int, height: int, answer: str) -> TextLine:
    text = entry.get("text") if isinstance(entry, dict) else None
    box = entry.get("bbox_2d") if isinstance(entry, dict) else None
    if not isinstance(text, str) or not isinstance(box, list) or len(box) != 4:
        raise UnreadableAnswer("a line has no text or no rectangle", answer)
    if not all(type(v) in (int, float) and 0 <= v <= SCALE for v in box):
        raise UnreadableAnswer(f"a rectangle lies outside the picture: {box}", answer)
    left, top, right, bottom = box
    if left >= right or top >= bottom:
        raise UnreadableAnswer(f"a rectangle is empty: {box}", answer)
    sides = (width, height, width, height)
    return TextLine(text, tuple(round(v * side / SCALE) for v, side in zip(box, sides)))


# EOF
