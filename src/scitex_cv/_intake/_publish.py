#!/usr/bin/env python3
"""One folder per document with its text, and a copy of it on another host.

    published/<scan time>_<source name>/
        page-001.pdf    one PDF per sheet
        page-001.txt    its words ("" when nothing was read)
        page-001.html   the layout markup, when the reading had any
        text.txt        all pages, for searching
        meta.json       hashes, verdict and the status of each page

A PDF without text is published as well. Leaving it out would make a failed OCR
look like a document that was never scanned. Two kinds of documents have no
folder, and every run and ``intake status`` say how many: images, which have no
pages to split, and PDFs whose pages cannot be counted, damaged or encrypted.

Text that was published is never replaced by nothing. To get rid of wrong text,
delete the sidecars AND the folder in ``published/``. Originals are never
touched.
"""

from __future__ import annotations

import hashlib
import html
import os
import re
import shlex
import socket
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .._document._read import _import_pymupdf
from ._bands import band_pages
from ._config import IntakeConfig
from ._files import cut_bytes, last_by_staged, load_object, write_atomic, write_json
from ._sources import SourceProblem, quote_remote, ssh_problem
from ._worker import document_pages

PENDING = "publish-pending.json"
META = "meta.json"
#: Folders that may fail in one run before the host is left alone until the next.
MAX_FAILURES = 3
#: What a file name may have on the usual file systems.
NAME_BYTES = 255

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
    name = cut_bytes(f"{staged.split('_', 1)[0]}_{stem}", NAME_BYTES)
    folder = root / name
    taken_by = (load_object(folder / "meta.json") or {}).get("sha256")
    if taken_by and taken_by != record.get("sha256"):
        # Two sources, one second, one name: both are kept.
        digest8 = str(record.get("sha256"))[:8]
        folder = root / f"{cut_bytes(name, NAME_BYTES - 9)}_{digest8}"
    return folder


def _split_pages(path: Path, folder: Path, count: int) -> int:
    pymupdf = _import_pymupdf()
    with pymupdf.open(str(path)) as document:
        count = min(count, document.page_count)
        for index in range(count):
            with pymupdf.open() as single:
                single.insert_pdf(document, from_page=index, to_page=index)
                target = folder / f"page-{index + 1:03d}.pdf"
                temporary = target.with_name(target.name + ".partial")
                single.save(str(temporary))
                os.replace(temporary, target)
    return count


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return ""


def _keep_old_text(folder: Path, before, pages, plain) -> None:
    """Take a page over from the published folder when the reading lost it."""
    old_pages = before.get("pages")
    for old in old_pages if isinstance(old_pages, list) else []:
        i = int(old.get("page") or 0) - 1
        if not 0 <= i < len(pages) or plain[i] or not old.get("chars"):
            continue
        text = _read_text(folder / f"page-{i + 1:03d}.txt")
        if text:
            plain[i] = text
            pages[i] = {
                "text": "",  # its markup is on disk already
                "status": old.get("status") or "text",
                "source": old.get("text_source") or "none",
                "kept": "yes",
            }


def _outdated_markup(folder: Path, pages, plain) -> List[Path]:
    """``page-NNN.html`` of pages whose reading has no markup any more."""
    names = [
        folder / f"page-{i + 1:03d}.html"
        for i, page in enumerate(pages)
        if not page.get("kept") and page["text"] in ("", plain[i])
    ]
    return [name for name in names if name.exists()]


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
    before = load_object(folder / META) or {}
    if before.get("sha256") == record.get("sha256"):
        _keep_old_text(folder, before, pages, plain)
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
    # The words themselves are compared, not only how many there are.
    body = "\n\n".join(text for i, text in enumerate(plain) if i + 1 not in blanks)
    same = {**before, "page_pdfs_written": count} == meta
    outdated = _outdated_markup(folder, pages, plain)
    if same and not outdated and _read_text(folder / "text.txt") == body:
        return ""
    folder.mkdir(parents=True, exist_ok=True)
    for name in outdated:
        name.unlink()
    for i, page in enumerate(pages):
        name = folder / f"page-{i + 1:03d}.txt"
        write_atomic(name, plain[i])
        if page["text"] and page["text"] != plain[i]:
            write_atomic(name.with_suffix(".html"), page["text"])
    write_atomic(folder / "text.txt", body)
    meta["page_pdfs_written"] = _split_pages(path, folder, count)
    write_json(folder / META, meta)  # last: it says the folder is whole
    return folder.name


def _pack(folder: Path, spool: Path, mode: int = 0o700) -> None:
    """One folder as a tar file, ``meta.json`` last. Whoever may enter a folder
    of ``mode`` may read the files, nobody else.

    Packed before anything is sent, so a file that cannot be read here never
    leaves half a folder there.
    """

    def private(member: tarfile.TarInfo) -> tarfile.TarInfo:
        member.mode = mode if member.isdir() else mode & 0o666
        return member

    files = sorted(
        path
        for path in folder.iterdir()
        if path.is_file() and path.name != META and path.suffix != ".partial"
    )
    with tarfile.open(spool, "w", format=tarfile.GNU_FORMAT) as archive:
        archive.add(folder, arcname=folder.name, recursive=False, filter=private)
        for path in [*files, folder / META]:
            archive.add(path, arcname=f"{folder.name}/{path.name}", filter=private)


def _incoming(config: IntakeConfig) -> str:
    """The folder a transfer is unpacked in. Its name differs per machine and
    root, or two that publish to one place delete each other's transfer."""
    who = f"{socket.gethostname()}:{config.root}".encode()
    return f"./.scitex-cv-incoming-{hashlib.sha256(who).hexdigest()[:8]}"


def _receive(where: str, name: str, mode: int, new: str) -> str:
    """The far command: unpack beside the old folder, then move file by file.

    A full disk or a line that drops costs the new copy and not the old one.
    ``meta.json`` goes last here as well, so it marks a whole folder. A file
    somebody else put into the folder stays, markup of ours that is outdated
    goes. Only a new folder gets ``mode``: an existing one may belong to another
    account, or was opened to others on purpose.
    """
    where, name = quote_remote(where), shlex.quote(name)
    digit = "[0-9]"
    ours = " ".join(f"./{name}/page-{digit * n}.html" for n in (3, 4))
    return (
        f"umask {0o777 & ~mode:03o} && mkdir -p {where} && cd {where} && "
        f"trap 'rm -rf {new}' EXIT && rm -rf {new} && mkdir -m 700 {new} && "
        f"tar xf - -C {new} && test -f {new}/{name}/{META} && "
        f"{{ test -d ./{name} || mkdir -m {mode:o} ./{name}; }} && "
        f'for f in {ours}; do test ! -f "$f" || test -f {new}/{name}/"${{f##*/}}" '
        f'|| rm -f "$f" || exit 1; done && '
        f"for f in {new}/{name}/*; do "
        f'case "$f" in */{META}) ;; *) mv -f "$f" ./{name}/ || exit 1;; esac; done '
        f"&& mv -f {new}/{name}/{META} ./{name}/"
    )


def _send(config: IntakeConfig, name: str, seconds: float) -> None:
    """Copy one folder to the publish host with tar over ssh."""
    spool = config.state / "outgoing.tar"
    command = _receive(
        config.publish_path or "", name, config.publish_mode, _incoming(config)
    )
    try:
        _pack(config.published / name, spool, config.publish_mode)
        with open(spool, "rb") as packed, tempfile.TemporaryFile() as errors:
            code = subprocess.run(
                [*config.ssh, config.publish_host, command],
                stdin=packed,
                stdout=subprocess.DEVNULL,
                stderr=errors,
                timeout=seconds,
            ).returncode
            errors.seek(0)
            if code:
                raise ssh_problem(code, errors.read().decode(errors="replace"))
    finally:
        spool.unlink(missing_ok=True)


def _push(
    config: IntakeConfig, pending: List[str]
) -> Tuple[List[str], Optional[str], bool]:
    """Send folder by folder. Returns the rest, what went wrong, and whether that
    is only a host that is off.

    Each one is ticked off when it is there. One that fails goes to the back,
    so it cannot keep the others waiting.
    """
    problem = None
    failures = 0
    stop = time.monotonic() + config.publish_seconds
    for turn in range(len(pending)):
        remaining = stop - time.monotonic()
        if remaining <= 0 or failures >= MAX_FAILURES:
            break
        try:
            _send(config, pending[0], remaining)
        except subprocess.TimeoutExpired:
            if turn:  # it had the rest of the time only, and is first next time
                break
            problem = f"one folder takes longer than {config.publish_seconds:.0f} s"
            failures = MAX_FAILURES
            pending = pending[1:] + pending[:1]
        except (SourceProblem, OSError) as exc:
            # Without the path before the last colon, it names the paper.
            problem = getattr(exc, "strerror", None) or str(exc).rsplit(": ", 1)[-1]
            if getattr(exc, "state", "") == "off":
                return pending, problem, True
            failures += 1
            pending = pending[1:] + pending[:1]
        else:
            pending = pending[1:]
        write_json(config.state / PENDING, {"folders": pending})
    return pending, problem, False


def _why_never(path: Path, record: Dict[str, Any]) -> Optional[str]:
    """Why this document gets no folder, or None when it gets one."""
    if path.suffix.lower() != ".pdf":
        return "an image, only PDFs are published"
    if not record.get("page_count"):
        return "its pages cannot be counted, damaged or encrypted"
    return None


def publish_all(
    config: IntakeConfig, say: Callable[[str], None], everything: bool = False
) -> Dict[str, Any]:
    """Build what changed and send it. What could not be sent stays on a list,
    so a host that is off gets it later. ``everything`` sends all folders again.
    """
    config.state.mkdir(parents=True, exist_ok=True)
    proposals = last_by_staged(config.proposals)
    pending = (load_object(config.state / PENDING) or {}).get("folders") or []
    report = {"built": 0, "failed": 0, "unsent": 0, "problem": None, "off": False}
    never: Dict[str, str] = {}
    not_built: Dict[str, str] = {}
    for staged, record in last_by_staged(config.manifest).items():
        path = config.staging / staged
        if not path.exists():
            continue
        why = _why_never(path, record)
        if why:
            never[staged] = why
            continue
        try:
            name = build(path, record, proposals.get(staged, {}), config.published)
        except Exception as exc:  # one damaged PDF does not stop the others
            report["failed"] += 1
            not_built[staged] = type(exc).__name__
            say(f"  {staged}: not published, {type(exc).__name__}")
            if getattr(exc, "errno", None):  # the disk or a permission, not the paper
                report["problem"] = f"folders not written: {exc.strerror}"
            continue
        if name:
            report["built"] += 1
            pending.append(name)
    if everything and config.published.is_dir():
        pending = [entry.name for entry in sorted(config.published.iterdir())]
    # In order and once each: what failed last time stays behind the others.
    pending = [
        name
        for name in dict.fromkeys(str(name) for name in pending)
        if (config.published / name / META).is_file()
    ]
    if config.publish_host:
        write_json(config.state / PENDING, {"folders": pending})
        pending, problem, off = _push(config, pending)
        report["off"] = off and not report["problem"]
        report["problem"] = report["problem"] or problem
        report["unsent"] = len(pending)
    text = "publish: " + " ".join(f"{k}={report[k]}" for k in ("built", "failed"))
    if config.publish_host:
        text += f" unsent={report['unsent']}"
    say(text + (f" -- {report['problem']}" if report["problem"] else ""))
    for why in sorted(set(never.values())):
        say(f"  {list(never.values()).count(why)} never published: {why}")
    return {**report, "never_published": never, "not_built": not_built}


# EOF
