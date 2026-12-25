#!/usr/bin/env python3
"""Give every file in ``raw/`` its canonical name in ``staging/``.

    YYYYMMDD-HHMMSS_<hash8>.<ext>

The time is the file's own, in the time zone of this machine, that is when it
was scanned. ``hash8`` begins the SHA-256 of the bytes, so the same bytes from
two sources are one document. The whole hash decides that, not its beginning.
Staged files are hard links where possible.
"""

from __future__ import annotations

import os
import re
import shutil
import time
from pathlib import Path
from typing import Any, Callable, Dict, Set

from .._document._read import _import_pymupdf
from ._config import IntakeConfig
from ._files import (
    append_jsonl,
    is_document,
    last_by_staged,
    printable_name,
    read_jsonl,
    sha256_of,
    staged_documents,
)
from ._sources import KEPT

_KEPT = re.compile(re.escape(KEPT) + r"[0-9a-f]{8}(?=\.[^.]+$)")


def original_name(path: Path) -> str:
    """The name the scanner gave, printable, also for a scan that was renamed
    because a later one has its name."""
    return printable_name(_KEPT.sub("", path.name))


def observe(path: Path) -> Dict[str, Any]:
    """Page geometry and text-layer size, or why there is none."""
    if path.suffix.lower() != ".pdf":
        return {"pages": None, "error": "not a pdf; geometry not applicable"}
    try:
        pymupdf = _import_pymupdf()
        pages = []
        with pymupdf.open(str(path)) as document:
            for page in document:
                width, height = page.rect.width, page.rect.height
                long_edge, short_edge = max(width, height), min(width, height)
                aspect = round(long_edge / short_edge, 2) if short_edge else None
                pages.append(
                    {
                        "w_pt": round(width, 1),
                        "h_pt": round(height, 1),
                        "aspect": aspect,
                        "portrait": height >= width,
                        "text_layer_chars": len(page.get_text().strip()),
                    }
                )
        return {"pages": pages, "error": None}
    except Exception as exc:  # a damaged PDF is a finding, not a crash
        return {"pages": None, "error": f"{type(exc).__name__}: {exc}"}


def canonical_name(path: Path, digest: str, digits: int = 8) -> str:
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(path.stat().st_mtime))
    return f"{stamp}_{digest[:digits]}{path.suffix.lower()}"


def _place(source: Path, target: Path) -> None:
    try:
        os.link(source, target)
    except FileExistsError:
        raise
    except OSError:  # another filesystem
        temporary = target.with_name(target.name + ".partial")
        shutil.copy2(source, temporary)
        temporary.chmod(0o600)
        os.replace(temporary, target)


def _manifest_row(raw: Path, path: Path, digest: str, name: str) -> Dict[str, Any]:
    seen = observe(path)
    inside = path.relative_to(raw).parts
    return {
        "staged": name,
        "source": inside[0] if len(inside) > 1 else None,
        "source_name": original_name(path),
        "sha256": digest,
        "bytes": path.stat().st_size,
        "mtime": int(path.stat().st_mtime),
        "staged_at": int(time.time()),
        "page_count": len(seen["pages"]) if seen["pages"] else None,
        "pages": seen["pages"],
        "observe_error": seen["error"],
    }


class _Register:
    """Which digests are staged, and under which names each was ever seen."""

    def __init__(self, config: IntakeConfig):
        self.staged: Dict[str, str] = {}
        known = last_by_staged(config.manifest)
        for document in staged_documents(config.staging):
            digest = str(known.get(document.name, {}).get("sha256", ""))
            if len(digest) != 64:  # staged by a run that died before its row
                try:
                    digest = sha256_of(document)
                except OSError:
                    continue
            self.staged[digest] = document.name
        # Names come from BOTH logs: the manifest keeps the first name only, so
        # a renamed file would otherwise be noted again on every run.
        self.in_manifest: Set[str] = set()
        self.names: Dict[str, Set[str]] = {}
        for log in (config.manifest, config.aliases):
            for row in read_jsonl(log):
                digest = str(row.get("sha256", ""))
                if log == config.manifest:
                    self.in_manifest.add(digest)
                self.names.setdefault(digest, set()).add(row.get("source_name"))


def _stage_one(config: IntakeConfig, register: _Register, path: Path) -> bool:
    """Stage one file. True when its bytes were new."""
    digest = sha256_of(path)
    name = original_name(path)
    new = digest not in register.staged
    if new:
        staged = canonical_name(path, digest)
        if staged in register.staged.values():  # another paper, same beginning
            staged = canonical_name(path, digest, 32)
        _place(path, config.staging / staged)
        register.staged[digest] = staged
    if digest not in register.in_manifest:
        # Also for a document staged by a run that died before this line.
        row = _manifest_row(config.raw, path, digest, register.staged[digest])
        append_jsonl(config.manifest, row)
        register.in_manifest.add(digest)
    elif name not in register.names.get(digest, ()):
        row = {"sha256": digest, "source_name": name, "seen_at": int(time.time())}
        append_jsonl(config.aliases, row)
    register.names.setdefault(digest, set()).add(name)
    return new


def count_pages_again(config: IntakeConfig) -> None:
    """Renew the rows written while pymupdf was missing. The last row counts."""
    for staged, row in last_by_staged(config.manifest).items():
        path = config.staging / staged
        missing = str(row.get("observe_error")).startswith("ImportError")
        if missing and path.exists():
            seen = observe(path)
            if seen["pages"]:
                fresh = {"pages": seen["pages"], "page_count": len(seen["pages"])}
                append_jsonl(config.manifest, {**row, **fresh, "observe_error": None})


def stage(
    config: IntakeConfig, say: Callable[[str], None], dry_run: bool = False
) -> Dict[str, int]:
    """Stage what is new. One file that cannot be read does not stop the rest."""
    if not dry_run:
        config.staging.mkdir(parents=True, exist_ok=True)
    register = _Register(config)
    counts = {"candidates": 0, "staged": 0, "already_present": 0, "failed": 0}
    for path in sorted(p for p in config.raw.rglob("*") if is_document(p)):
        counts["candidates"] += 1
        try:
            if dry_run:
                digest = sha256_of(path)
                new = digest not in register.staged
                register.staged.setdefault(digest, path.name)
            else:
                new = _stage_one(config, register, path)
            counts["staged" if new else "already_present"] += 1
        except Exception as exc:  # no single file is worth the others
            counts["failed"] += 1
            reason = getattr(exc, "strerror", None) or ""
            say(f"  one file not staged: {type(exc).__name__} {reason}".rstrip())
    if not dry_run:
        count_pages_again(config)
    return counts


# EOF
