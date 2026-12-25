#!/usr/bin/env python3
"""One folder per document with its text, and a copy of it on another host.

    published/<scan time>_<source name>/
        page-001.pdf    one PDF per sheet
        page-001.txt    its words ("" when nothing was read)
        page-001.html   the layout markup, when the reading had any
        text.txt        all pages, for searching
        meta.json       hashes, verdict and the status of each page

A document without text is published as well. Leaving it out would make a failed
OCR look like a document that was never scanned. Originals are never touched.
"""

from __future__ import annotations

import html
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Dict, List

from .._document._read import _import_pymupdf
from ._bands import band_pages
from ._config import IntakeConfig
from ._files import last_by_staged, load_object, write_json
from ._sources import quote_remote, ssh_problem
from ._worker import document_pages

PENDING = "publish-pending.json"
#: Sent and ticked off together, so a large backlog shrinks with every run.
BATCH = 20

_TAG = re.compile(r"<[^>]+>")
_BREAK = re.compile(r"</(?:p|h[1-6]|div|li|tr)>|<br\s*/?>", re.I)
#: The strictest set of the file systems the folder may be copied to.
_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def to_plain_text(markup: str) -> str:
    """The words of layout HTML, one block per line."""
    text = html.unescape(_TAG.sub("", _BREAK.sub("\n", markup)))
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def page_readings(path: Path, count: int) -> List[Dict[str, str]]:
    """Best text, status and origin per page. Bands were read on the pages the
    first reading could not, so their text is the newer answer."""
    pages = [{"text": "", "status": "unknown", "source": "none"} for _ in range(count)]
    readings = [("cv", page.get("index"), page) for page in document_pages(path) or []]
    readings += [
        ("bands", int(index), page)
        for index, page in band_pages(path).items()
        if index.isdigit()
    ]
    for origin, index, page in readings:
        if not isinstance(index, int) or not 0 <= index < count:
            continue
        text = page.get("text")
        if not text and origin == "bands":  # not every band is read yet
            parts = [band.get("text") for band in page.get("bands") or []]
            text = "\n".join(part for part in parts if part)
        if text:
            pages[index].update(text=text, source=origin)
        if page.get("status"):
            pages[index]["status"] = page["status"]
    return pages


def folder_for(root: Path, staged: str, record: Dict[str, Any]) -> Path:
    """Scan time for the order, the scanner's own name for recognition."""
    stem = Path(record.get("source_name") or staged).stem
    stem = _UNSAFE.sub("_", stem).strip(" .")[:80] or "untitled"
    folder = root / f"{staged.split('_', 1)[0]}_{stem}"
    taken_by = (load_object(folder / "meta.json") or {}).get("sha256")
    if taken_by and taken_by != record.get("sha256"):
        # Two sources, one second, one name: both are kept.
        folder = root / f"{folder.name}_{str(record.get('sha256'))[:8]}"
    return folder


def _split_pages(path: Path, folder: Path, count: int) -> int:
    pymupdf = _import_pymupdf()
    with pymupdf.open(str(path)) as document:
        count = min(count, document.page_count)
        for index in range(count):
            with pymupdf.open() as single:
                single.insert_pdf(document, from_page=index, to_page=index)
                single.save(str(folder / f"page-{index + 1:03d}.pdf"))
    return count


def build(
    path: Path, record: Dict[str, Any], proposal: Dict[str, Any], root: Path
) -> str:
    """Write the folder when it is new or its reading changed. Returns its name,
    or "" when there was nothing to do."""
    count = int(record.get("page_count") or 0)
    if count <= 0:
        return ""
    folder = folder_for(root, path.name, record)
    pages = page_readings(path, count)
    plain = [to_plain_text(page["text"]) for page in pages]
    # Blank backs keep their file, so page-005 stays sheet 5, and stay out of
    # the searchable text.
    blanks = [i + 1 for i, page in enumerate(pages) if page["status"] == "blank"]
    meta = {
        "doc_id": folder.name,
        "source_name": record.get("source_name"),
        "staged_name": path.name,
        "sha256": record.get("sha256"),
        "bytes": record.get("bytes"),
        "page_count": count,
        "page_pdfs_written": count,
        "blank_pages": blanks,
        "text_chars": sum(len(text) for text in plain),
        "verdict": proposal.get("verdict"),
        "classification": proposal.get("dest"),
        "proposed_name": proposal.get("proposed_name"),
        "date": proposal.get("date"),
        "pages": [
            {
                "page": i + 1,
                "status": page["status"],
                "text_source": page["source"],
                "chars": len(plain[i]),
            }
            for i, page in enumerate(pages)
        ],
    }
    before = load_object(folder / "meta.json") or {}
    if {**before, "page_pdfs_written": count} == meta:
        return ""
    folder.mkdir(parents=True, exist_ok=True)
    for i, page in enumerate(pages):
        name = folder / f"page-{i + 1:03d}.txt"
        name.write_text(plain[i], encoding="utf-8")
        if page["text"] and page["text"] != plain[i]:
            name.with_suffix(".html").write_text(page["text"], encoding="utf-8")
    body = [text for i, text in enumerate(plain) if i + 1 not in blanks]
    (folder / "text.txt").write_text("\n\n".join(body), encoding="utf-8")
    meta["page_pdfs_written"] = _split_pages(path, folder, count)
    write_json(folder / "meta.json", meta)  # last: it says the folder is whole
    return folder.name


def _send(config: IntakeConfig, names: List[str], seconds: float) -> None:
    """Copy folders to the publish host with tar over ssh."""
    where = quote_remote(config.publish_path or "")
    far = subprocess.Popen(
        [*config.ssh, config.publish_host, f"mkdir -p {where} && tar xf - -C {where}"],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    near = subprocess.Popen(
        ["tar", "cf", "-", "-C", str(config.published), "--", *names],
        stdout=far.stdin,
        stderr=subprocess.DEVNULL,
    )
    far.stdin.close()
    far.stdin = None  # tar owns the pipe now, communicate() must not touch it
    try:
        _, errors = far.communicate(timeout=seconds)
        near.wait(timeout=30)
    except subprocess.TimeoutExpired as exc:
        raise ConnectionError(f"not finished within {seconds:.0f} s") from exc
    finally:
        for process in (near, far):
            if process.poll() is None:
                process.kill()
                process.wait()
    if far.returncode:
        problem = ssh_problem(far.returncode, errors.decode(errors="replace"))
        raise ConnectionError(str(problem))
    if near.returncode:
        raise OSError(f"tar exited {near.returncode} while packing")


def _push(config: IntakeConfig, pending: List[str]) -> List[str]:
    """Send what is pending, batch by batch. Returns the rest."""
    stop = time.monotonic() + config.publish_seconds
    while pending:
        remaining = stop - time.monotonic()
        if remaining <= 0:
            break
        _send(config, pending[:BATCH], remaining)
        pending = pending[BATCH:]
        write_json(config.state / PENDING, {"folders": pending})
    return pending


def publish_all(
    config: IntakeConfig, say: Callable[[str], None], everything: bool = False
) -> Dict[str, Any]:
    """Build what changed and send it. What could not be sent stays on a list,
    so a host that is off gets it later. ``everything`` sends all folders again.
    """
    config.state.mkdir(parents=True, exist_ok=True)
    proposals = last_by_staged(config.proposals)
    pending = (load_object(config.state / PENDING) or {}).get("folders") or []
    report = {"built": 0, "failed": 0, "unsent": 0, "problem": None}
    for staged, record in last_by_staged(config.manifest).items():
        path = config.staging / staged
        if path.suffix.lower() != ".pdf" or not path.exists():
            continue
        try:
            name = build(path, record, proposals.get(staged, {}), config.published)
        except Exception as exc:  # one damaged PDF does not stop the others
            report["failed"] += 1
            say(f"  {staged}: not published, {type(exc).__name__}")
            continue
        if name:
            report["built"] += 1
            pending.append(name)
    if everything and config.published.is_dir():
        pending = [entry.name for entry in config.published.iterdir() if entry.is_dir()]
    pending = sorted({n for n in pending if (config.published / n).is_dir()})
    if config.publish_host:
        write_json(config.state / PENDING, {"folders": pending})
        try:
            pending = _push(config, pending)
        except OSError as exc:  # ConnectionError is one
            report["problem"] = str(exc)
            pending = (load_object(config.state / PENDING) or {}).get("folders") or []
        report["unsent"] = len(pending)
    text = "publish: " + " ".join(f"{k}={report[k]}" for k in ("built", "failed"))
    if config.publish_host:
        text += f" unsent={report['unsent']}"
    say(text + (f" -- {report['problem']}" if report["problem"] else ""))
    return report


# EOF
