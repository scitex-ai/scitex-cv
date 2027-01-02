"""Shared HTTP content for the local and hosted film reviewers."""

import re
from html import escape
from pathlib import Path
from string import Template

from ._notes import MAX_NOTE_LENGTH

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
    can_delete=False,
    language="en",
    films=(),
    scan_truncated=False,
    picker_url="",
):
    """Render shared HTML with escaped application configuration."""
    values = {
        "css": css,
        "note_limit": str(MAX_NOTE_LENGTH),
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
        "can_delete": "yes" if can_delete else "no",
        "language": language,
        "picker_url": picker_url,
    }
    markup = {key: escape(value, quote=True) for key, value in values.items()}
    markup["film_rows"] = "".join(_film_row(group, language) for group in films)
    markup["picker_hidden"] = "hidden" if video else ""
    status = ""
    if not video:
        if scan_truncated:
            status = "scanTruncated"
        elif not films:
            status = "noFilms" if picker_url else "chooseProject"
    markup["picker_status"] = (
        f'<p id="pickerStatus" data-word="{status}"></p>' if status else ""
    )
    return Template(TEMPLATE.read_text(encoding="utf-8")).substitute(markup)


def _film_row(editions, language):
    active = language if language in editions else next(iter(editions))
    links = []
    buttons = []
    for code, film in editions.items():
        url = escape(film["url"])
        title = escape(film["title"])
        duration = film["duration"]
        if duration is None:
            length = '<span data-word="unknownLength"></span>'
        else:
            minutes, seconds = divmod(round(duration), 60)
            length = f"{minutes}:{seconds:02d}"
        count = film["open_count"]
        count_label = (
            'data-word="unknownCount"'
            if count is None
            else f'data-open-count="{count}"'
        )
        hidden = " hidden" if code != active else ""
        links.append(
            f'<a class="film-link" data-edition="{code}" href="{url}"{hidden}>'
            f"<strong>{title}</strong>"
            f'<span class="film-summary"><span>{length}</span>'
            f"<span {count_label}></span></span></a>"
        )
        if len(editions) > 1:
            text = {"ja": "日本語", "en": "English"}[code]
            buttons.append(f'<a href="{url}" lang="{code}">{text}</a>')
    variants = (
        '<div class="film-editions">' + "".join(buttons) + "</div>" if buttons else ""
    )
    return '<li class="film-choice">' + "".join(links) + variants + "</li>"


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
