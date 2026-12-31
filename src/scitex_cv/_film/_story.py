"""Load and validate a film manifest before rendering."""

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PIL import Image

MODES = ("image", "video", "steps", "card")


@dataclass
class Scene:
    """One visual source and its optional narration."""

    kind: str
    sources: list[Path]
    caption: str
    note: str
    card: str
    start: float
    stop: Optional[float]
    speed: float
    seconds: float
    audio: Optional[Path]


@dataclass
class Chapter:
    """Named group of scenes."""

    title: str
    ref: str
    scenes: list[Scene]


@dataclass
class Story:
    """Validated film settings and chapters."""

    chapters: list[Chapter]
    logo: Optional[Path]
    font: Optional[Path]
    credits: str


def _asset(base, value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("An asset path must be a nonempty string")
    path = (base / value).resolve()
    if not path.is_file():
        raise ValueError(f"Asset does not exist: {value}")
    return path


def _text(data, key, default="", *, required=False):
    value = data.get(key, default)
    if not isinstance(value, str) or (required and not value.strip()):
        raise ValueError(f"{key} must be {'a nonempty string' if required else 'text'}")
    return value


def _number(data, key, default, minimum):
    value = data.get(key, default)
    if value is None and default is None and key not in data:
        return value
    if (
        isinstance(value, bool)
        or not isinstance(value, (float, int))
        or not math.isfinite(value)
        or value < minimum
    ):
        raise ValueError(f"{key} must be a finite number >= {minimum}")
    return value


def _scene(data, base, note):
    if not isinstance(data, dict):
        raise ValueError("Each scene must be an object")
    modes = [mode for mode in MODES if mode in data]
    if len(modes) != 1:
        raise ValueError("Specify exactly one of image, video, steps or card")
    if {"crop", "zoom", "scale", "area"}.intersection(data):
        raise ValueError("Scenes show the full source frame")
    kind = modes[0]
    if kind != "video" and {"from", "to", "speed"}.intersection(data):
        raise ValueError("from, to and speed apply to video scenes")
    start = _number(data, "from", 0, 0)
    stop = _number(data, "to", None, 0)
    speed = _number(data, "speed", 1, 1)
    if (stop is not None and stop <= start) or speed > 8:
        raise ValueError("Video needs from < to and speed between 1 and 8")
    sources = []
    card = ""
    if kind == "card":
        card = _text(data, "card", required=True)
    elif kind == "steps":
        steps = data[kind]
        if not isinstance(steps, list) or not 2 <= len(steps) <= 6:
            raise ValueError("steps must contain two to six images")
        sources = [_asset(base, path) for path in steps]
        sizes = set()
        for source in sources:
            with Image.open(source) as image:
                sizes.add(image.size)
        if len(sizes) > 1:
            raise ValueError("Step images must have identical dimensions")
    else:
        sources = [_asset(base, data[kind])]
    if "source" in data:
        path, sep, line = _text(data, "source", required=True).rpartition(":")
        _asset(base, path if sep and line.isdecimal() else data["source"])
    return Scene(
        kind,
        sources,
        _text(data, "say", required=True),
        _text(data, "note", note),
        card,
        start,
        stop,
        speed,
        _number(data, "seconds", 2.5, 0.04),
        _asset(base, data["audio"]) if "audio" in data else None,
    )


def read_story(manifest):
    """Read a JSON storyboard and resolve assets relative to the manifest."""
    path = Path(manifest).resolve()
    base = path.parent
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("The film manifest must be an object")
    entries = data.get("chapters")
    if not isinstance(entries, list) or not entries:
        raise ValueError("chapters must be a nonempty list")
    chapters = []
    previous_row = 0
    for i, chapter in enumerate(entries, 1):
        if not isinstance(chapter, dict):
            raise ValueError(f"Chapter {i} must be an object")
        title = _text(chapter, "title", required=True)
        if "\n" in title or "\r" in title:
            raise ValueError(f"Chapter {i} title must fit on one line")
        if "row" in chapter:
            row = chapter["row"]
            if type(row) is not int or row <= previous_row:
                raise ValueError(
                    f"Chapter {i} row must be a strictly increasing integer"
                )
            previous_row = row
        entries = chapter.get("scenes")
        if not isinstance(entries, list) or not entries:
            raise ValueError(f"Chapter {i} scenes must be a nonempty list")
        scenes = []
        for j, scene in enumerate(entries, 1):
            try:
                scenes.append(_scene(scene, base, _text(data, "note")))
            except (ValueError, OSError) as exc:
                raise ValueError(f"Chapter {i}, scene {j}: {exc}") from exc
        chapters.append(Chapter(title, _text(chapter, "ref"), scenes))
    return Story(
        chapters,
        _asset(base, data["logo"]) if "logo" in data else None,
        _asset(base, data["font"]) if "font" in data else None,
        _text(data, "credits"),
    )
