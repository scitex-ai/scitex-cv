#!/usr/bin/env python3
"""Give every file in ``raw/`` its canonical name in ``staging/``.

    YYYYMMDD-HHMMSS_<hash8>.<ext>

The time is the file's own, in the time zone of this machine, that is when it
was scanned. ``hash8`` begins the SHA-256 of the bytes, so the same bytes from
two sources are one document. Staged files are hard links where possible.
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
    read_jsonl,
    sha256_of,
    staged_documents,
)

_DIGEST = re.compile(r"_([0-9a-f]{8})\.")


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


def canonical_name(path: Path, digest: str) -> str:
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(path.stat().st_mtime))
    return f"{stamp}_{digest[:8]}{path.suffix.lower()}"


def _place(source: Path, target: Path) -> None:
    try:
        os.link(source, target)
    except FileExistsError:
        return
    except OSError:  # another filesystem
        temporary = target.with_name(target.name + ".partial")
        shutil.copy2(source, temporary)
        os.replace(temporary, target)


def _manifest_row(raw: Path, path: Path, digest: str, name: str) -> Dict[str, Any]:
    seen = observe(path)
    inside = path.relative_to(raw).parts
    return {
        "staged": name,
        "source": inside[0] if len(inside) > 1 else None,
        "source_name": path.name,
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
        for document in staged_documents(config.staging):
            match = _DIGEST.search(document.name)
            if match:
                self.staged[match.group(1)] = document.name
        # Names come from BOTH logs: the manifest keeps the first name only, so
        # a renamed file would otherwise be noted again on every run.
        self.in_manifest: Set[str] = set()
        self.names: Dict[str, Set[str]] = {}
        for log in (config.manifest, config.aliases):
            for row in read_jsonl(log):
                digest8 = str(row.get("sha256", ""))[:8]
                if log == config.manifest:
                    self.in_manifest.add(digest8)
                self.names.setdefault(digest8, set()).add(row.get("source_name"))


def _stage_one(config: IntakeConfig, register: _Register, path: Path) -> bool:
    """Stage one file. True when its bytes were new."""
    digest = sha256_of(path)
    digest8 = digest[:8]
    new = digest8 not in register.staged
    if new:
        name = canonical_name(path, digest)
        _place(path, config.staging / name)
        register.staged[digest8] = name
    if digest8 not in register.in_manifest:
        # Also for a document staged by a run that died before this line.
        row = _manifest_row(config.raw, path, digest, register.staged[digest8])
        append_jsonl(config.manifest, row)
        register.in_manifest.add(digest8)
    elif path.name not in register.names.get(digest8, ()):
        row = {"sha256": digest, "source_name": path.name, "seen_at": int(time.time())}
        append_jsonl(config.aliases, row)
    register.names.setdefault(digest8, set()).add(path.name)
    return new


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
                digest8 = sha256_of(path)[:8]
                new = digest8 not in register.staged
                register.staged.setdefault(digest8, path.name)
            else:
                new = _stage_one(config, register, path)
            counts["staged" if new else "already_present"] += 1
        except OSError as exc:
            counts["failed"] += 1
            say(f"  one file not staged: {type(exc).__name__} {exc.strerror}")
    return counts


# EOF
