"""Shared HTTP content for the local and hosted film reviewers."""

import re
from html import escape
from pathlib import Path
from string import Template

_DJANGO = Path(__file__).resolve().parents[1] / "_django"
TEMPLATE = _DJANGO / "templates" / "scitex_cv" / "film_notes.html"
ASSETS = _DJANGO / "static" / "scitex_cv"
_RANGE = re.compile(r"bytes=([0-9]*)-([0-9]*)", re.ASCII)


def page(
    *,
    css,
    script,
    strings,
    viewport_script,
    markers_script,
    video="",
    notes="",
    title="",
    author="",
    csrf="",
    writable=True,
    language="en",
    project="",
    films=(),
    scan_truncated=False,
    picker_url="",
):
    """Render shared HTML with escaped application configuration."""
    values = {
        "css": css,
        "script": script,
        "strings": strings,
        "viewport_script": viewport_script,
        "markers_script": markers_script,
        "video": video,
        "notes": notes,
        "title": title,
        "author": author,
        "csrf": csrf,
        "writable": "yes" if writable else "no",
        "language": language,
        "project": project,
        "picker_url": picker_url,
        "scan_truncated": "yes" if scan_truncated else "no",
    }
    markup = {key: escape(value, quote=True) for key, value in values.items()}
    markup["film_options"] = "".join(
        f'<option value="{name}">{name}</option>'
        for name in (escape(film) for film in films)
    )
    return Template(TEMPLATE.read_text(encoding="utf-8")).substitute(markup)


def video_range(header, total):
    """Parse the single byte range used by browser video seeking."""
    if not header:
        return 200, 0, total
    match = _RANGE.fullmatch(header)
    if not match or not any(match.groups()) or len(header) > 48:
        raise ValueError("Invalid video range.")
    first, last = match.groups()
    if first:
        start = int(first)
        end = min(int(last) + 1, total) if last else total
    else:
        start, end = max(0, total - int(last)), total
    if start >= end:
        raise ValueError("Video range is outside the file.")
    return 206, start, end


def video_chunks(path, start, end):
    """Stream the requested part of a film in bounded chunks."""
    with path.open("rb") as source:
        yield from stream_chunks(source, start, end)


def stream_chunks(source, start, end):
    """Stream a byte range from an already opened film."""
    source.seek(start)
    while start < end:
        block = source.read(min(end - start, 256 * 1024))
        if not block:
            break
        start += len(block)
        yield block
