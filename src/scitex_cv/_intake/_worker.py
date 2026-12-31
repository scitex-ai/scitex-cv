#!/usr/bin/env python3
"""The OCR queue: what each document still needs, under a wall-clock budget.

The budget is time, not documents, because a page costs from two seconds to
several minutes. Stopping inside a document is safe: every page, and every
band, is on disk before the next one begins, and the next run continues there.
"""

from __future__ import annotations

import re
import signal
import socket
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from .._document._read import _import_pymupdf, render_page_at_height
from .._document._sidecar import sidecar_path_for
from .._document._types import SOURCE_TEXT_LAYER
from .._ocr_surya import SURYA_PAGE_HEIGHT
from ._bands import (
    BAND_LADDER,
    CONTROL_FAILED,
    band_pages,
    band_sidecar_for,
    is_settled,
    longest_ago,
    read_document_bands,
)
from ._config import IntakeConfig
from ._files import last_by_staged, load_object, staged_documents, write_json

OCR, BANDS = "ocr", "bands"

#: Under ``.intake/``: documents whose last turn brought nothing, and when.
STALLED = "stalled.json"

CONTROL_TEXT = """\
Test page of the document intake.
The quick brown fox jumps over the lazy dog.
Seven wizards mix five quarts of green liquor.
When these words come back, the server reads."""

#: The part of its words that must come back. Not all of them: one misread word
#: is no broken server.
CONTROL_SHARE = 0.5

#: How long the plain test page may take before the OCR server counts as stuck.
CONTROL_SECONDS = 60

#: A page with one of these needs no further reading. ``error`` is left out: it
#: is also how an interrupted reading marks the pages it did not reach.
SETTLED = frozenset({"text", "blank", "unreadable"})


class SliceSpent(BaseException):
    """The time of this document is over.

    Not an ``Exception``: the reading code turns those into an error verdict on
    the page, which would swallow the interrupt and blame the page for it.
    """


@dataclass
class QueueReport:
    """What one run did with the queue."""

    staged: int = 0
    pending: int = 0
    finished: int = 0
    advanced: int = 0
    failed: Dict[str, str] = field(default_factory=dict)
    endpoint_down: bool = False
    stuck: List[str] = field(default_factory=list)
    server_fails: bool = False
    #: Documents the server refused, or answered while it reads nothing at all.
    refused: List[str] = field(default_factory=list)
    #: Documents that failed because they are no document at all.
    unopened: List[str] = field(default_factory=list)
    #: Pages and bands that gave text by OCR in this run.
    read: int = 0
    install_fault: Optional[str] = None


def document_pages(path: Path) -> Optional[List[Dict[str, Any]]]:
    """The pages recorded by the first reading, or None when it is unusable."""
    pages = (load_object(sidecar_path_for(path)) or {}).get("pages")
    if not isinstance(pages, list) or not pages:
        return None
    return pages if all(isinstance(page, dict) for page in pages) else None


def work_for(path: Path) -> Optional[str]:
    """``"ocr"``, ``"bands"`` or None. Never raises for a damaged sidecar."""
    pages = document_pages(path)
    if pages is None or any(page.get("status") not in SETTLED for page in pages):
        return OCR
    unread = [page.get("index") for page in pages if page["status"] == "unreadable"]
    if unread:
        seen = band_pages(path)
        if not all(is_settled(seen.get(str(i)), BAND_LADDER[-1]) for i in unread):
            return BANDS
    return None


def _last_worked(path: Path) -> float:
    newest = 0.0
    for sidecar in (sidecar_path_for(path), band_sidecar_for(path)):
        try:
            newest = max(newest, sidecar.stat().st_mtime)
        except OSError:
            continue
    return newest


def _progress(path: Path) -> Tuple[Any, ...]:
    """What is settled so far. The same before and after means nothing moved."""
    pages = document_pages(path) or []
    settled = [page.get("index") for page in pages if page.get("status") in SETTLED]
    bands = [
        (index, page.get("band_count"), len(page.get("bands") or []))
        for index, page in band_pages(path).items()
        if page.get("bands") or page.get("status") == "text"
    ]
    return settled, sorted(bands, key=str)


def _ocr_texts(path: Path) -> int:
    """How many pages and bands gave text by OCR, not by a text layer."""
    readings = [
        page
        for page in document_pages(path) or []
        if page.get("status") == "text" and page.get("source") != SOURCE_TEXT_LAYER
    ]
    for page in band_pages(path).values():
        readings += [band for band in page.get("bands") or [] if band.get("text")]
    return len(readings)


def queue(config: IntakeConfig) -> List[Tuple[Path, str]]:
    """Pending documents: unread ones before band retries, longest wait first.
    One whose last turn brought nothing waits behind all others.

    Among documents never worked on, the shortest first, so a thick stack does
    not hold up a hundred single sheets. An unknown length counts as long.
    """
    manifest = last_by_staged(config.manifest)
    stalled = load_object(config.state / STALLED) or {}

    def order(item: Tuple[Path, str]):
        path, kind = item
        pages = manifest.get(path.name, {}).get("page_count") or 1 << 20
        waits = path.name in stalled
        worked = max(_last_worked(path), stalled.get(path.name) or 0.0)
        return (waits, kind != OCR, worked, pages, path.name)

    pending = [(path, work_for(path)) for path in staged_documents(config.staging)]
    return sorted([(path, kind) for path, kind in pending if kind], key=order)


def endpoint_answers(endpoint: str, timeout: float = 5.0) -> bool:
    """Whether anything listens there. Says nothing about how well it reads."""
    parts = urlsplit(endpoint)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        socket.create_connection((parts.hostname or "", port), timeout).close()
    except OSError:
        return False
    return True


def control_page():
    """An A4 page with :data:`CONTROL_TEXT`, rendered the way a scan is.

    The size matters: a server short of memory refuses every real page and
    still answers a small picture.
    """
    pymupdf = _import_pymupdf()
    with pymupdf.open() as document:
        page = document.new_page(width=595, height=842)
        page.insert_text((60, 120), CONTROL_TEXT.splitlines(), fontsize=18)
        return render_page_at_height(page, SURYA_PAGE_HEIGHT)


def endpoint_reads(endpoint: str) -> bool:
    """Whether the server reads a plain page of ours, by the words it returns.

    It tells a server that fails everything from the one paper it cannot
    digest. The page goes through the same renderings as any other, because one
    answer without words is no broken server.
    """
    from .._ocr_surya import ocr_surya

    try:
        reading = ocr_surya(control_page(), endpoint=endpoint, timeout=CONTROL_SECONDS)
    except ConnectionError:
        return False
    wanted = set(re.findall(r"[a-z]+", CONTROL_TEXT.lower()))
    found = set(re.findall(r"[a-z]+", (reading.text or "").lower()))
    return len(wanted & found) >= CONTROL_SHARE * len(wanted)


def _is_install_fault(exc: Exception) -> bool:
    """A missing library, a full disk, no permission. Not a damaged document,
    for which ``read_document`` raises an ``OSError`` without a number."""
    if isinstance(exc, ConnectionError):
        return False
    return isinstance(exc, ImportError) or bool(getattr(exc, "errno", None))


def _is_unopened(exc: Exception) -> bool:
    """``read_document`` could not open the file: an ``OSError`` of its own,
    without the number one of the system has."""
    return (
        isinstance(exc, OSError)
        and not isinstance(exc, ConnectionError)
        and exc.errno is None
    )


@contextmanager
def _slice(seconds: float):
    """Raise :class:`SliceSpent` in the block after ``seconds``."""

    def spent(signum, frame):
        raise SliceSpent()

    before = signal.signal(signal.SIGALRM, spent)
    signal.setitimer(signal.ITIMER_REAL, max(0.01, seconds))
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def _read_whole(path: Path, endpoint: str) -> None:
    from .._document import read_document

    def confirm() -> None:
        if not endpoint_reads(endpoint):
            raise ConnectionError(CONTROL_FAILED)

    reading = read_document(path, endpoint=endpoint, confirm=confirm)
    errors = [page for page in reading.pages if page.status == "error"]
    if errors:
        text = f"{len(errors)} of {reading.page_count} page(s): {errors[0].detail}"
        if any(str(page.detail).startswith("endpoint unreach") for page in errors):
            raise ConnectionError(text)
        raise ValueError(text)


def _read_bands(path: Path, endpoint: str) -> None:
    pages = document_pages(path) or []
    unread = [page["index"] for page in pages if page.get("status") == "unreadable"]
    # Page by page through all depths, or a page that hangs at the first depth
    # would keep the others from the next.
    for index in longest_ago(unread, band_pages(path)):
        for bands in BAND_LADDER:
            seen = read_document_bands(
                path, endpoint, [index], bands, lambda: endpoint_reads(endpoint)
            )
            entry = seen.get(str(index), {})
            if entry.get("status") == "text":
                break
            if entry.get("status") == "error" and not is_settled(entry, bands):
                return  # tried and failed just now, the next run goes on


def _has_text_layer(record: Dict[str, Any]) -> bool:
    pages = record.get("pages") or []
    return bool(pages) and all(page.get("text_layer_chars") for page in pages)


def work_queue(
    config: IntakeConfig,
    say: Callable[[str], None],
    budget: Optional[float] = None,
    limit: Optional[int] = None,
) -> QueueReport:
    """Work on the queue until the budget is spent. A document that fails is
    reported and the next one is taken."""
    budget = config.budget_seconds if budget is None else budget
    pending = queue(config)
    report = QueueReport(
        staged=len(staged_documents(config.staging)), pending=len(pending)
    )
    known = load_object(config.state / STALLED) or {}
    stalled = {path.name: known[path.name] for path, _ in pending if path.name in known}
    config.state.mkdir(parents=True, exist_ok=True)
    unread = sum(1 for _, kind in pending if kind == OCR)
    say(f"staged={report.staged} to_read={unread} to_band={len(pending) - unread}")
    if pending and not endpoint_answers(config.endpoint):
        report.endpoint_down = True
        manifest = last_by_staged(config.manifest)
        pending = [i for i in pending if _has_text_layer(manifest.get(i[0].name, {}))]
    if limit is not None:
        pending = pending[:limit]

    moved = False
    started = time.monotonic()
    for path, kind in pending:
        remaining = budget - (time.monotonic() - started)
        if remaining <= 0:
            break
        # Noted before, so that a document which kills the run goes last too.
        stalled[path.name] = time.time()
        write_json(config.state / STALLED, stalled)
        whole_turn = remaining >= min(config.slice_seconds, budget) * 0.9
        before, texts = _progress(path), _ocr_texts(path)
        try:
            with _slice(min(config.slice_seconds, remaining)):
                if kind == OCR:
                    _read_whole(path, config.endpoint)
                _read_bands(path, config.endpoint)
        except SliceSpent:
            if _progress(path) != before or not whole_turn:
                stalled.pop(path.name)
                report.advanced += 1
                say(f"  {path.name}: time slice spent, continued by a later run")
            else:
                report.stuck.append(path.name)
                say(f"  {path.name}: time slice spent and nothing read, goes last")
        except Exception as exc:
            if isinstance(exc, ConnectionError) and not endpoint_answers(
                config.endpoint
            ):
                report.endpoint_down = True
                stalled.pop(path.name)
                break
            if isinstance(exc, ConnectionError):
                report.refused.append(path.name)
            if _is_unopened(exc):
                report.unopened.append(path.name)
            if _is_install_fault(exc):
                reason = getattr(exc, "strerror", None) or str(exc)
                report.install_fault = f"{type(exc).__name__}: {reason}"[:200]
            report.failed[path.name] = f"{type(exc).__name__}: {exc}"[:300]
            say(f"  {path.name}: failed, {type(exc).__name__}")
        else:
            report.finished += 1
            say(f"  {path.name}: {kind} done")
        report.read += max(0, _ocr_texts(path) - texts)
        if _progress(path) != before:
            moved = True
            stalled.pop(path.name, None)
    write_json(config.state / STALLED, stalled)
    if moved or report.finished:
        report.install_fault = None  # said per document, and others went through
    if (report.refused or report.stuck and not moved) and not report.endpoint_down:
        report.server_fails = not endpoint_reads(config.endpoint)
    say(
        f"finished={report.finished} advanced={report.advanced} "
        f"stuck={len(report.stuck)} failed={len(report.failed)} of pending={report.pending}"
    )
    return report


# EOF
