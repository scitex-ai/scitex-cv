#!/usr/bin/env python3
# File: src/scitex_cv/_ndl.py
"""Japanese text lines with their rectangles: ``read_lines``.

Runs the models of NDLOCR-Lite 2.0.0 by the National Diet Library, Japan (NDL
Lab, https://github.com/ndl-lab/ndlocr-lite, CC BY 4.0) with ONNX Runtime on the
CPU: one finds the lines, three read them (short, medium, long). The steps
before and after the models follow that program; its package is not used, as it
pins its own versions of common libraries. The line finder's backbone was
distilled from DINOv3: the DINOv3 License applies to that model as well.

The models (about 157 MB) are not part of this package. Name the folder that
holds them, or let :func:`fetch_ndl_models` download them once. Nothing is
downloaded by reading.
"""

from __future__ import annotations

import difflib
import hashlib
import os
import urllib.request
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

__all__ = ["TextLine", "doubtful_letters", "fetch_ndl_models", "read_lines"]

MODELS_FROM = "https://lab.ndl.go.jp/dataset/ndlocr-lite/onnx/v2/"
#: Role -> file name and SHA-256, as published with NDLOCR-Lite 2.0.0.
MODELS = {
    "lines": (
        "deim-s-1024x1024-261124.onnx",
        "f9a41c8453dd687f370bee199fd6d47ecf583cc14f1d839a0b416db39b356e8c",
    ),
    "short": (
        "parseq-ndl-24x256-30-tiny-499epoch-261124.onnx",
        "063ec5b3201bce79d56c3ad73b5726cf76ec6a82f42e11a89466ae683755296c",
    ),
    "medium": (
        "parseq-ndl-24x384-50-tiny-278epoch-261124.onnx",
        "d3dd9e7733aeff5c9f50687c7da6e8d01915a0bf07cfbefe1d9ac58241c61471",
    ),
    "long": (
        "parseq-ndl-24x768-100-tiny-153epoch-261124.onnx",
        "06462b0dbd5b0b8508545c8c3d485cf20dbf4ffa652fe145e69c9e7457080602",
    ),
}
#: The letters the readers know, in their order (from NDLOCR-Lite's NDLmoji.yaml).
LETTERS = Path(__file__).with_name("_ndl_letters.txt")
#: Classes of the line finder that are lines of text.
_LINES = {1, 2, 3, 4, 5, 16}
_MEAN = np.array([0.485, 0.456, 0.406], np.float32)
_STD = np.array([0.229, 0.224, 0.225], np.float32)


@dataclass(frozen=True)
class TextLine:
    """One line as read.

    ``box`` is ``(left, top, right, bottom)`` in pixels of the picture.
    ``confidence`` has one value from 0 to 1 per letter of ``text``. A high value
    is no proof: a wrong letter can have one too.
    """

    text: str
    box: tuple[int, int, int, int]
    confidence: tuple[float, ...]


def _folder(models: str | os.PathLike | None) -> Path:
    given = models or os.environ.get("SCITEX_CV_NDL_MODELS")
    if given:
        return Path(given)
    cache = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(cache) / "scitex-cv" / "ndlocr-lite-2.0.0"


def fetch_ndl_models(folder: str | os.PathLike | None = None) -> Path:
    """Download the models from the National Diet Library, once, and check each.

    Returns the folder: *folder*, else ``SCITEX_CV_NDL_MODELS``, else the user's
    cache. A file whose checksum is not the published one is never kept.
    """
    return _fetch(_folder(folder), MODELS_FROM, MODELS.values())


def _fetch(place: Path, base: str, files) -> Path:
    place.mkdir(parents=True, exist_ok=True)
    for name, digest in files:
        path = place / name
        if path.is_file() and _digest(path) == digest:
            continue
        unfinished = path.with_suffix(".unfinished")
        try:
            urllib.request.urlretrieve(base + name, unfinished)  # noqa: S310 - checked below
            if _digest(unfinished) != digest:
                raise ValueError(f"{name}: not the file the library published (checksum)")
            unfinished.replace(path)
        finally:
            unfinished.unlink(missing_ok=True)
    return place


def _digest(path: Path) -> str:
    whole = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1 << 20):
            whole.update(block)
    return whole.hexdigest()


@lru_cache(maxsize=8)
def _session(path: str, threads: int):
    try:
        import onnxruntime
    except ImportError as error:
        raise ImportError("read_lines needs ONNX Runtime: pip install 'scitex-cv[ndl]'") from error
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = threads
    return onnxruntime.InferenceSession(path, options, providers=["CPUExecutionProvider"])


def _model(folder: Path, role: str, threads: int):
    path = folder / MODELS[role][0]
    if not path.is_file():
        raise FileNotFoundError(
            f"{path} is missing. Download the models once with "
            "scitex_cv.fetch_ndl_models(), or name their folder."
        )
    return _session(str(path), threads)


@lru_cache(maxsize=1)
def _letters() -> str:
    return LETTERS.read_text(encoding="utf-8").rstrip("\n")


def read_lines(
    image: np.ndarray,
    *,
    models: str | os.PathLike | None = None,
    threads: int = 2,
    least: float = 0.25,
) -> list[TextLine]:
    """The lines of Japanese text on a picture (BGR or grey), from top to bottom.

    Printed text and, less surely, handwriting; vertical lines too. *models* is
    the folder with the models (else ``SCITEX_CV_NDL_MODELS``, else the user's
    cache). *least* is the confidence below which a line is no line; 0.25 is
    what NDLOCR-Lite itself uses.
    """
    if image.ndim not in (2, 3) or image.size == 0:
        raise ValueError("expected a grey or colour image with pixels")
    if image.ndim == 2:
        image = np.repeat(image[..., None], 3, axis=2)
    folder = _folder(models)
    lines = []
    for box, kind in _find(image[..., ::-1], _model(folder, "lines", threads), least):
        left, top, right, bottom = box
        text, sure = _read(image[top:bottom, left:right, ::-1], folder, kind, threads)
        if text:
            lines.append(TextLine(text, box, sure))
    return sorted(lines, key=lambda line: (line.box[1], line.box[0]))


def _find(rgb: np.ndarray, model, least: float):
    from PIL import Image

    side = max(rgb.shape[:2])
    square = np.zeros((side, side, 3), np.uint8)
    square[: rgb.shape[0], : rgb.shape[1]] = rgb
    height, width = model.get_inputs()[0].shape[2:]
    small = np.asarray(Image.fromarray(square).resize((width, height)), np.float32)
    tensor = ((small / 255 - _MEAN) / _STD).transpose(2, 0, 1)[None]
    names = [entry.name for entry in model.get_inputs()]
    given = {names[0]: tensor, names[1]: np.array([[height, width]], np.int64)}
    kinds, boxes, scores, counts = (np.asarray(out) for out in model.run(None, given)[:4])
    scale = side / np.array([width, height, width, height], np.float32)
    limit = np.array([rgb.shape[1], rgb.shape[0]] * 2)
    found = []
    for kind, box, score, count in zip(
        kinds.reshape(-1), boxes.reshape(-1, 4), scores.reshape(-1), counts.reshape(-1)
    ):
        if score <= least or int(kind) - 1 not in _LINES:
            continue
        place = tuple(int(v) for v in np.clip(box * scale, 0, limit))
        if place[2] - place[0] > 1 and place[3] - place[1] > 1:
            found.append((place, int(count)))
    return _without_repeats(found)


def _area(box) -> int:
    return max(0, box[2] - box[0]) * max(0, box[3] - box[1])


def _without_repeats(found):
    """A box that lies almost whole within a larger one is the same line again."""
    kept = []
    for box, kind in sorted(found, key=lambda entry: -_area(entry[0])):
        inside = (
            (max(box[0], b[0]), max(box[1], b[1]), min(box[2], b[2]), min(box[3], b[3]))
            for b, _ in kept
        )
        if all(_area(common) < 0.9 * _area(box) for common in inside):
            kept.append((box, kind))
    return kept


def _read(rgb: np.ndarray, folder: Path, kind: int, threads: int):
    """The text of one line: with the reader for its length, a longer one when it is full."""
    import cv2

    if rgb.shape[0] > 0.8 * rgb.shape[1]:  # vertical writing lies down for the reader
        rgb = cv2.rotate(np.ascontiguousarray(rgb), cv2.ROTATE_90_COUNTERCLOCKWISE)
    text, sure = "", ()
    for role, full in {3: (("short", 25), ("medium", 45), ("long", 0)), 2: (("medium", 45), ("long", 0))}.get(
        kind, (("long", 0),)
    ):
        model = _model(folder, role, threads)
        height, width = model.get_inputs()[0].shape[2:]
        line = cv2.resize(np.ascontiguousarray(rgb), (width, height), interpolation=cv2.INTER_LINEAR)
        tensor = (line[..., ::-1].astype(np.float32) / 127.5 - 1).transpose(2, 0, 1)[None]
        text, sure = _decode(model.run(None, {model.get_inputs()[0].name: tensor})[0][0])
        if not full or len(text) < full:
            break
    return text, sure


def _decode(scores: np.ndarray):
    """Letters and their confidence; the class 0 ends the line."""
    best = scores.argmax(axis=1)
    end = int(np.argmax(best == 0)) if (best == 0).any() else len(best)
    odds = np.exp(scores[:end] - scores[:end].max(axis=1, keepdims=True))
    sure = 1 / odds.sum(axis=1)
    letters = _letters()
    text = "".join(letters[i - 1] for i in best[:end])
    return text, tuple(round(float(value), 3) for value in sure)


#: Marks two readers write differently without meaning anything by it.
_MARKS = "。．.、，, \u3000\n"


def doubtful_letters(text: str, other: str, *, ignore: str = _MARKS) -> list[int]:
    """Positions in *text* that a second, independent reading does not confirm.

    For showing a person where to look. What both readings get wrong in the same
    way is not among them. Where *other* has letters that *text* lacks, the
    letters on both sides of the gap are named. The marks in *ignore* are left
    out on both sides: full stops, commas and spaces, unless you say otherwise.
    """
    where = [i for i, letter in enumerate(text) if letter not in ignore]
    text = "".join(text[i] for i in where)
    other = "".join(letter for letter in other if letter not in ignore)
    doubt: set[int] = set()
    matcher = difflib.SequenceMatcher(None, text, other, autojunk=False)
    for what, start, end, _, _ in matcher.get_opcodes():
        if what in ("replace", "delete"):
            doubt.update(range(start, end))
        elif what == "insert":
            doubt.update(i for i in (start - 1, start) if 0 <= i < len(text))
    return [where[i] for i in sorted(doubt)]


# EOF
