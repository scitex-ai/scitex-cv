"""Sidecar storage for time-coded film notes."""

from __future__ import annotations

import hashlib
import json
import math
import os
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

_lock = Lock()
MAX_NOTE_BYTES = 64 * 1024


def notes_path(film: str | Path) -> Path:
    """Return the sidecar beside the film with its video suffix replaced."""
    return Path(film).with_suffix(".notes.json")


def film_version(film: str | Path) -> str:
    """Identify the video contents independently of its name and path."""
    path = Path(film).resolve(strict=True)
    stat = path.stat()
    return _digest(path, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


@lru_cache(maxsize=32)
def _digest(path, _inode, _size, _mtime, _ctime):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_records(path: Path) -> list[dict]:
    """Read saved records from the film's JSON sidecar."""
    try:
        if path.is_symlink():
            raise ValueError("A film notes sidecar cannot be a symbolic link.")
        with path.open(encoding="utf-8") as source:
            records = json.load(source)
    except FileNotFoundError:
        return []
    if not isinstance(records, list) or any(
        not isinstance(record, dict) for record in records
    ):
        raise ValueError(f"Expected a list of film note records in {path}.")
    return records


def _number(value, lo, hi):
    return type(value) in (float, int) and lo <= value <= hi and math.isfinite(value)


def validate_note(note):
    """Check a note and return its public fields in a consistent shape."""
    if not isinstance(note, dict):
        raise ValueError("A film note must be an object.")
    start, end = note.get("t_start"), note.get("t_end")
    box = note.get("box")
    text, by, state = note.get("text"), note.get("by"), note.get("state")
    if not _number(start, 0, 86400 * 365) or not _number(end, start, 86400 * 365):
        raise ValueError("Use finite, ordered times in seconds.")
    if box is not None:
        if (
            not isinstance(box, list)
            or len(box) != 4
            or not all(_number(coordinate, 0, 1) for coordinate in box)
        ):
            raise ValueError("Use a normalized box [left, top, right, bottom].")
        if not (box[0] < box[2] and box[1] < box[3]):
            raise ValueError("A box must have a positive width and height.")
    if (
        not isinstance(text, str)
        or len(text) > 8000
        or (not text.strip() and box is None)
    ):
        raise ValueError("Enter a note of up to 8000 characters or place a pin.")
    if not isinstance(by, str) or not by.strip() or len(by) > 200:
        raise ValueError("A note needs an author of up to 200 characters.")
    if state not in ("open", "done"):
        raise ValueError("Note state must be open or done.")
    return {
        "t_start": start,
        "t_end": end,
        **({"box": box} if box is not None else {}),
        "text": text.strip(),
        "by": by.strip(),
        "state": state,
    }


@contextmanager
def _locked_directory(path):
    # The directory stays stable across atomic replacement of the sidecar.
    with _lock:
        if os.name != "posix":
            yield
            return
        import fcntl

        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


class NoteConflict(ValueError):
    """An edit no longer matches the stored note or video version."""


def current_records(film, version):
    """Return the editable notes for this version and a count of older notes."""
    records = read_records(notes_path(film))
    current = [record for record in records if record.get("version") == version]
    current.sort(key=lambda record: (record["t_start"], record["id"]))
    return {"notes": current, "older": len(records) - len(current), "version": version}


def change_record(film, change, *, by=None, before_write=None):
    """Apply a versioned edit to one note without overwriting other edits."""
    if not isinstance(change, dict):
        raise ValueError("A film note change must be an object.")
    key, revision = change.get("id"), change.get("rev")
    if not isinstance(key, str) or not key or len(key) > 80:
        raise ValueError("Invalid note id.")
    if type(revision) is not int or revision < 0:
        raise ValueError("Invalid note revision.")
    if change.get("note") is not None:
        note = change["note"]
        if by is not None and isinstance(note, dict):
            note = {**note, "by": by}
        note = validate_note(note)
    else:
        note = None

    path = notes_path(film)
    with _locked_directory(path.parent):
        version = film_version(film)
        if change.get("version") != version:
            raise NoteConflict("The film changed. Reopen it before editing notes.")
        records = read_records(path)
        old = next(
            (
                item
                for item in records
                if item.get("id") == key and item.get("version") == version
            ),
            None,
        )
        if note is not None and old is not None:
            note["by"] = old["by"]
        updated = (
            {**note, "id": key, "rev": revision + 1, "version": version}
            if note is not None
            else None
        )
        if updated is not None and updated == old:
            return current_records(film, version)
        if (old["rev"] if old is not None else 0) != revision:
            raise NoteConflict(
                "Someone edited this note. Reload it before editing again."
            )
        if old is not None:
            records.remove(old)
        if updated is not None:
            records.append(updated)
        if before_write is not None:
            size = len(_encode(records).encode("utf-8"))
            before_write(size)
        write_records(path, records)
        return current_records(film, version)


def _encode(records):
    return json.dumps(records, ensure_ascii=False, allow_nan=False, indent=2) + "\n"


def write_records(path: Path, records: list[dict]) -> None:
    """Replace the sidecar after the complete JSON has been written."""
    with NamedTemporaryFile(
        dir=path.parent, encoding="utf-8", mode="w", delete=False
    ) as temporary:
        temporary_path = Path(temporary.name)
        try:
            temporary.write(_encode(records))
            temporary.close()
            os.replace(temporary_path, path)
        finally:
            temporary_path.unlink(missing_ok=True)
