"""Sidecar storage for time-coded film notes."""

from __future__ import annotations

import hashlib
import json
import math
import os
from collections import OrderedDict
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from time import time_ns

_lock = Lock()
_digest_lock = Lock()
_digests = OrderedDict()
MAX_NOTE_BYTES = 64 * 1024
MAX_NOTE_LENGTH = 8000


def notes_path(film: str | Path) -> Path:
    """Return the sidecar beside the film with its video suffix replaced."""
    return Path(film).with_suffix(".notes.json")


def film_version(film: str | Path) -> str:
    """Identify the video contents independently of its name and path."""
    with Path(film).open("rb") as source:
        return stream_version(source)


def stream_version(source):
    """Hash an already open film and cache by the identity of its handle."""
    info = os.fstat(source.fileno())
    key = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    # Rapid rewrites can share a timestamp on filesystems with a coarse clock.
    stable = time_ns() - max(info.st_mtime_ns, info.st_ctime_ns) > 2_000_000_000
    if stable:
        with _digest_lock:
            if key in _digests:
                _digests.move_to_end(key)
                return _digests[key]
    digest = hashlib.sha256()
    source.seek(0)
    for chunk in iter(lambda: source.read(1024 * 1024), b""):
        digest.update(chunk)
    version = digest.hexdigest()
    if stable:
        with _digest_lock:
            _digests[key] = version
            if len(_digests) > 32:
                _digests.popitem(last=False)
    return version


def read_records(path: Path) -> list[dict]:
    """Read saved records from the film's JSON sidecar."""
    try:
        if path.is_symlink():
            raise ValueError("A film notes sidecar cannot be a symbolic link.")
        with path.open(encoding="utf-8") as source:
            return decode_records(source, path)
    except FileNotFoundError:
        return []


def decode_records(source, path):
    """Validate and parse an already open notes sidecar."""
    records = json.load(source)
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
    if not isinstance(text, str) or (not text.strip() and box is None):
        raise ValueError("Enter a memo or place a pin.")
    if len(text) > MAX_NOTE_LENGTH:
        raise ValueError(
            f"Memo not saved: {len(text)} of {MAX_NOTE_LENGTH} allowed characters. "
            f"Shorten it to {MAX_NOTE_LENGTH} characters "
            "or split it into separate memos."
        )
    if not isinstance(by, str) or not by.strip() or len(by) > 200:
        raise ValueError("A note needs an author of up to 200 characters.")
    if state not in ("open", "done"):
        raise ValueError("Note state must be open or done.")
    return {
        "t_start": start,
        "t_end": end,
        **({"box": box} if box is not None else {}),
        "text": text,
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

        fd = (
            os.dup(path)
            if isinstance(path, int)
            else os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        )
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


class NoteConflict(ValueError):
    """An edit no longer matches the stored note or video version."""


class NoteEditDenied(ValueError):
    """The current reviewer cannot change another reviewer’s memo content."""


class NoteDeleteDenied(ValueError):
    """The current reviewer cannot delete the saved note."""


def current_records(film, version):
    """Return the editable notes for this version and a count of older notes."""
    return records_for_version(read_records(notes_path(film)), version)


def records_for_version(records, version):
    """Select and sort the notes for the current film contents."""
    current = [record for record in records if record.get("version") == version]
    current.sort(key=lambda record: (record["t_start"], record["id"]))
    return {"notes": current, "older": len(records) - len(current), "version": version}


def change_record(film, change, *, by=None, before_write=None):
    """Apply a versioned edit to one note without overwriting other edits."""
    path = notes_path(film)
    with _locked_directory(path.parent):
        return apply_change(
            change,
            film_version(film),
            lambda: read_records(path),
            lambda records: write_records(path, records),
            by=by,
            before_write=before_write,
        )


def apply_change(
    change, version, read, write, *, by=None, before_write=None, allow_delete=False
):
    """Update notes while the storage directory is locked."""
    if not isinstance(change, dict):
        raise ValueError("A film note change must be an object.")
    key, revision = change.get("id"), change.get("rev")
    if not isinstance(key, str) or not key or len(key) > 80:
        raise ValueError("Invalid note id.")
    if type(revision) is not int or revision < 0:
        raise ValueError("Invalid note revision.")
    if "note" not in change:
        raise ValueError("A film note change needs a note or an explicit deletion.")
    note = change["note"]
    if note is None and (not allow_delete or not by):
        raise NoteDeleteDenied("Only the memo's author can delete it.")

    if change.get("version") != version:
        raise NoteConflict("The film changed. Reopen it before editing notes.")
    records = read()
    old = next(
        (
            item
            for item in records
            if item.get("id") == key and item.get("version") == version
        ),
        None,
    )
    if note is None and old is not None and old.get("by") != by:
        raise NoteDeleteDenied("Only the memo's author can delete it.")
    if note is not None:
        note = _editable_note(note, old, by)
    updated = (
        {**note, "id": key, "rev": revision + 1, "version": version}
        if note is not None
        else None
    )
    if updated is not None and updated == old:
        return records_for_version(records, version)
    if (old["rev"] if old is not None else 0) != revision:
        raise NoteConflict("Someone edited this note. Reload it before editing again.")
    if note is None and old is None:
        return records_for_version(records, version)
    if old is not None:
        records.remove(old)
    if updated is not None:
        records.append(updated)
    if before_write is not None:
        size = len(encode_records(records).encode("utf-8"))
        before_write(size)
    write(records)
    return records_for_version(records, version)


def _editable_note(note, old, by):
    if not isinstance(note, dict):
        raise ValueError("A film note must be an object.")
    fields = ("text", "t_start", "t_end", "box")
    if old is not None:
        if all(note.get(field) == old.get(field) for field in fields):
            if note.get("state") not in ("open", "done"):
                raise ValueError("Note state must be open or done.")
            return {**old, "state": note["state"]}
        if not by or old.get("by") != by:
            raise NoteEditDenied(
                "Only the memo's author can change its text, time or pin."
            )
    return validate_note({**note, "by": by} if by is not None else note)


def encode_records(records):
    return json.dumps(records, ensure_ascii=False, allow_nan=False, indent=2) + "\n"


def write_records(path: Path, records: list[dict]) -> None:
    """Replace the sidecar after the complete JSON has been written."""
    with NamedTemporaryFile(
        dir=path.parent, encoding="utf-8", mode="w", delete=False
    ) as temporary:
        temporary_path = Path(temporary.name)
        try:
            temporary.write(encode_records(records))
            temporary.close()
            os.replace(temporary_path, path)
        finally:
            temporary_path.unlink(missing_ok=True)
