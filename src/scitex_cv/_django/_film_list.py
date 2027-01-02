"""Read just the MP4 headers and group language editions for the film picker."""

import os
import re
import struct
from itertools import zip_longest
from pathlib import PurePosixPath

_EDITION = re.compile(
    r"(?P<base>.+?)(?:[_-]v(?P<version>\d+))?(?:[_-](?P<language>ja|en))?$",
    re.IGNORECASE,
)
_MAX_BOXES = 64


def film_name_parts(name):
    path = PurePosixPath(name)
    edition = _EDITION.fullmatch(path.stem)
    base, version, language = edition.groups() if edition else (path.stem, None, None)
    return (path.parent, base, version), language.lower() if language else ""


def group_films(films):
    """Pair Japanese and English files from the same folder and version."""
    groups = {}
    for film in films:
        key, language = film_name_parts(film["name"])
        groups.setdefault(key, {}).setdefault(language, []).append(film)

    for editions in groups.values():
        for film in editions.get("", ()):
            yield {"": film}
        for japanese, english in zip_longest(
            editions.get("ja", ()), editions.get("en", ())
        ):
            group = {}
            if japanese is not None:
                group["ja"] = japanese
            if english is not None:
                group["en"] = english
            yield group


def _boxes(source, start, end):
    """Read bounded box headers, seeking past all payloads."""
    for _ in range(_MAX_BOXES):
        if start + 8 > end:
            break
        source.seek(start)
        header = source.read(8)
        if len(header) != 8:
            break
        size, kind = struct.unpack(">I4s", header)
        payload = start + 8
        if size == 1:
            extended = source.read(8)
            if len(extended) != 8:
                break
            size = int.from_bytes(extended, "big")
            payload += 8
        elif size == 0:
            size = end - start
        stop = start + size
        if stop < payload or stop > end:
            break
        yield kind, payload, stop
        start = stop


def film_duration(source):
    """Read the movie-header duration without decoding or reading media data."""
    end = os.fstat(source.fileno()).st_size
    movie = next((box for box in _boxes(source, 0, end) if box[0] == b"moov"), None)
    if movie is None:
        return None
    _, start, stop = movie
    header = next(
        (box for box in _boxes(source, start, stop) if box[0] == b"mvhd"), None
    )
    if header is None:
        return None
    _, start, stop = header
    source.seek(start)
    data = source.read(min(stop - start, 32))
    if len(data) >= 20 and data[0] == 0:
        timescale, ticks = struct.unpack_from(">II", data, 12)
        unknown = (1 << 32) - 1
    elif len(data) >= 32 and data[0] == 1:
        timescale, ticks = struct.unpack_from(">IQ", data, 20)
        unknown = (1 << 64) - 1
    else:
        return None
    return ticks / timescale if timescale and 0 < ticks < unknown else None
