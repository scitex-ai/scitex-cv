#!/usr/bin/env python3
"""Atomic writes and tolerant reads shared by the intake modules."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

#: What counts as a document. Everything else is reported and left alone.
DOCUMENT_SUFFIXES = frozenset({".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff"})


def is_document(path: Path) -> bool:
    return path.suffix.lower() in DOCUMENT_SUFFIXES and path.is_file()


def staged_documents(staging: Path) -> List[Path]:
    """The documents in ``staging``, without sidecars and unfinished files."""
    return sorted(p for p in staging.glob("*") if is_document(p))


def printable_name(name: str) -> str:
    """``name`` with bytes that are no UTF-8 written out, as in ``\\x8f.pdf``.

    A file system allows any bytes. Python carries them as lone surrogates,
    which no JSON file and no terminal takes.
    """
    return os.fsencode(name).decode("utf-8", "backslashreplace")


def cut_bytes(text: str, limit: int) -> str:
    """The beginning of ``text`` that fits ``limit`` bytes of UTF-8. File
    systems count bytes, and a kanji is three of them."""
    data = os.fsencode(text)
    if len(data) <= limit:
        return text
    return data[:limit].decode("utf-8", "ignore")


def tar_reason(stderr: str) -> str:
    """What went wrong according to tar, without the file name it is about."""
    for line in stderr.splitlines():
        if line.startswith("tar:"):
            return line.rsplit(": ", 1)[-1].strip()
    return ""


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_atomic(path: Path, text: str) -> None:
    """Replace ``path`` in one step, so an interrupt never leaves half a file.

    A full disk once cut progress files short, one of them inside a character,
    and that single file stopped the whole intake.
    """
    temporary = path.with_name(path.name + ".partial")
    try:
        with open(temporary, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def write_json(path: Path, payload: Any) -> None:
    write_atomic(path, json.dumps(payload, ensure_ascii=False, indent=2))


def load_object(path: Path) -> Optional[Dict[str, Any]]:
    """The JSON object in ``path``, or None when there is no usable one.

    ``ValueError`` covers both JSON that stops early and bytes that stop inside
    a multi-byte character (``UnicodeDecodeError``). ``JSONDecodeError`` alone
    does not cover the second.
    """
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def read_jsonl(path: Path) -> List[Dict[str, Any]]:
    """Every whole row of an append-only log. A damaged row is skipped."""
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").split("\n"):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def last_by_staged(path: Path) -> Dict[str, Dict[str, Any]]:
    """Last row per ``staged`` name: earlier rows are superseded."""
    return {row["staged"]: row for row in read_jsonl(path) if row.get("staged")}


def append_jsonl(path: Path, row: Dict[str, Any]) -> None:
    """Append one row, on a line of its own even after a row that was cut off."""
    glue = b""
    if path.exists() and path.stat().st_size:
        with open(path, "rb") as handle:
            handle.seek(-1, os.SEEK_END)
            glue = b"" if handle.read(1) == b"\n" else b"\n"
    with open(path, "ab") as handle:
        handle.write(glue + json.dumps(row, ensure_ascii=False).encode() + b"\n")


# EOF
