"""Prepare a film review with one marked frame per note."""

from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw

from ._media import run
from ._notes import current_records, film_version, validate_note


def _still(film, seconds, box):
    data = run(
        "-v",
        "error",
        "-ss",
        str(seconds),
        "-i",
        film,
        "-map",
        "0:v:0",
        "-frames:v",
        "1",
        "-threads",
        "1",
        "-f",
        "image2pipe",
        "-vcodec",
        "png",
        "-",
    ).stdout
    if not data:
        raise ValueError(f"The film has no frame at {seconds:g} seconds.")
    with Image.open(BytesIO(data)) as source:
        image = source.convert("RGB")
    if box is not None:
        width, height = image.size
        left, top, right, bottom = [
            round(value * (size - 1))
            for value, size in zip(box, (width, height, width, height))
        ]
        draw = ImageDraw.Draw(image)
        stroke = max(2, min(width, height) // 200)
        draw.ellipse((left, top, right, bottom), outline="white", width=stroke * 2)
        draw.ellipse((left, top, right, bottom), outline="#e0592a", width=stroke)
    return image


def export_film_notes(
    film: str | Path, output_dir: str | Path, *, allow_empty_dir: bool = False
) -> list[dict]:
    """Export notes for the current film version and save annotated PNG stills.

    Each returned note has the original fields plus a still filename
    relative to output_dir. The same list is written to notes.json.
    Existing directories require allow_empty_dir and must be empty.

    Example
    -------
    >>> from scitex_cv import export_film_notes
    >>> notes = export_film_notes("review.mp4", "review-notes")
    """
    film = Path(film).resolve(strict=True)
    output = Path(output_dir)
    _check_output(output, allow_empty_dir)
    records = exportable_records(film)
    result = []
    with TemporaryDirectory(dir=output.parent) as folder:
        staging = Path(folder) / "export"
        staging.mkdir()
        for index, record in enumerate(records["notes"], start=1):
            note = validate_note(record)
            name = f"note-{index:03d}.png"
            _still(film, note["t_start"], note.get("box")).save(staging / name)
            result.append({**note, "version": records["version"], "still": name})
        if film_version(film) != records["version"]:
            raise ValueError("The film changed while exporting notes.")
        (staging / "notes.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        _check_output(output, allow_empty_dir)
        if allow_empty_dir and output.is_dir():
            output.rmdir()
        staging.rename(output)
    return result


def _check_output(output, allow_empty_dir):
    if output.is_symlink() or (
        output.exists()
        and not (allow_empty_dir and output.is_dir() and not any(output.iterdir()))
    ):
        raise FileExistsError(f"Choose a new or empty export directory: {output}")


def exportable_records(film):
    """Validate and list the notes belonging to the current film."""
    records = current_records(film, film_version(film))
    if not records["notes"] and records["older"]:
        raise ValueError("All notes belong to an earlier version of the film.")
    for note in records["notes"]:
        validate_note(note)
    return records
