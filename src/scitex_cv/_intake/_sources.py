#!/usr/bin/env python3
"""List and fetch new files from the source folders. Sources are only read.

A file is taken when an earlier run saw it with the same size and time, so one
that is still being written waits, whatever the clocks say. It goes to
``.intake/incoming/<source>/`` first and moves to ``raw/<source>/`` once its
size is the listed one, so a broken transfer never leaves half a document where
staging would pick it up.

Transport is ``find`` and ``tar`` (GNU) over ssh rather than rsync: storage
appliances were met that refuse rsync for paths a plain ssh command reads.

Three outcomes per source. ``ok``. ``off``: the machine does not answer, which
is normal for a laptop and must not fail the run, but is said. ``error``: it
answers and the folder or the login is wrong, which nobody but us will repair.
"""

from __future__ import annotations

import os
import shlex
import shutil
import stat as modes
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Tuple

from ._config import IntakeConfig, Source
from ._files import (
    DOCUMENT_SUFFIXES,
    cut_bytes,
    load_object,
    printable_name,
    sha256_of,
    tar_reason,
    write_json,
)

LIST_SECONDS = 60

#: Under ``.intake/``: files that were seen and are not taken yet.
WAITING = "waiting.json"

#: A file that changed this often while it waited is one that may never be taken.
#: Fewer changes are a scan that was still being written.
CHANGES = 3

#: Between the name of a kept scan and the beginning of its hash.
KEPT = ".kept-"


class Listed(NamedTuple):
    name: str
    size: int
    mtime: float


@dataclass
class SourceReport:
    """What happened with one source in one run."""

    name: str
    state: str = "ok"
    detail: str = ""
    listed: int = 0
    fetched: int = 0
    ignored: int = 0
    too_new: int = 0
    failed: int = 0
    #: Since when the longest waiting file has kept changing.
    changing_since: Optional[float] = None

    def line(self) -> str:
        text = f"source {self.name}: "
        if self.state != "ok":
            text += f"{self.state.upper()} -- {self.detail} "
        elif self.failed:
            text += f"INCOMPLETE -- {self.detail} "
        text += f"listed={self.listed} fetched={self.fetched}"
        for key in ("ignored", "too_new", "failed"):
            if getattr(self, key):
                text += f" {key}={getattr(self, key)}"
        return text


class SourceProblem(Exception):
    def __init__(self, state: str, detail: str):
        super().__init__(detail)
        self.state = state


#: ssh exits 255 for these too, but waiting for the machine will not help.
_LOGIN_TROUBLE = (
    "Permission denied",
    "Host key verification failed",
    "Bad configuration option",
)


#: What the local tar says when the far side stopped sending.
_CUT_SHORT = ("EOF", "tar archive")


def quote_remote(path: str) -> str:
    """Quote a path for the far shell and keep a leading ``~/`` working."""
    if path.startswith("~/"):
        return '"$HOME"/' + shlex.quote(path[2:])
    return shlex.quote(path)


def ssh_problem(returncode: int, stderr: str) -> SourceProblem:
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    detail = lines[-1] if lines else f"ssh exited {returncode}"
    detail = tar_reason(stderr) or detail
    if returncode == 255 and not any(word in stderr for word in _LOGIN_TROUBLE):
        return SourceProblem("off", detail)
    return SourceProblem("error", detail)


def _list_remote(source: Source, ssh: Sequence[str]) -> Tuple[List[Listed], float]:
    """Files directly in the folder, and the time on the far clock."""
    # The leading NUL separates whatever a login banner printed before it.
    script = (
        f"cd {quote_remote(source.path)} && printf '\\0%s\\0' \"$(date +%s)\" && "
        "find . -maxdepth 1 -type f -printf '%s\\t%T@\\t%f\\0'"
    )
    try:
        done = subprocess.run(
            [*ssh, source.host, script],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=LIST_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise SourceProblem("off", f"no answer within {LIST_SECONDS} s") from exc
    except OSError as exc:
        raise SourceProblem("error", f"{ssh[0]} could not be started: {exc}") from exc
    if done.returncode != 0:
        raise ssh_problem(done.returncode, done.stderr.decode(errors="replace"))
    fields = done.stdout.split(b"\0")
    try:
        now = float(fields[1])
        found = []
        for record in fields[2:]:
            if record:
                size, mtime, name = record.split(b"\t", 2)
                found.append(Listed(os.fsdecode(name), int(size), float(mtime)))
    except (IndexError, ValueError) as exc:
        raise SourceProblem("error", "the listing could not be understood") from exc
    if any("/" in item.name or item.name in ("", ".", "..") for item in found):
        # ``find`` never prints one. Taken as a path it could lead out of raw/.
        raise SourceProblem("error", 'the listing holds a name with "/", refused')
    return found, now


def _list_local(source: Source) -> Tuple[List[Listed], float]:
    folder = Path(source.path).expanduser()
    if not folder.is_dir():
        raise SourceProblem("off", f"{folder} is not there")
    found = []
    try:
        for entry in os.scandir(folder):
            if entry.is_file(follow_symlinks=False):
                stat = entry.stat()
                found.append(Listed(entry.name, stat.st_size, stat.st_mtime))
    except OSError as exc:
        raise SourceProblem("error", str(exc)) from exc
    return found, time.time()


def _is_here(path: Path, item: Listed) -> bool:
    """Same name, size and time. A scanner may use one name twice."""
    try:
        stat = path.stat()
    except OSError:
        return False
    return stat.st_size == item.size and abs(stat.st_mtime - item.mtime) < 2


def _copy_remote(
    source: Source, ssh: Sequence[str], items: List[Listed], into: Path, seconds: float
) -> str:
    """Stream the files over ONE connection. Returns what went wrong, if known.

    A handshake per file made a first pass over a hundred files outlast the
    timer. The caller checks each file, so one that vanished does not cost the
    others.
    """
    script = f"cd {quote_remote(source.path)} && tar cf - --null -T -"
    spool = tempfile.TemporaryFile
    with spool() as names, spool() as errors, spool() as near_errors:
        # "./" keeps a name that begins with a dash from reading as an option.
        names.write(b"".join(b"./" + os.fsencode(i.name) + b"\0" for i in items))
        names.seek(0)
        far = subprocess.Popen(
            [*ssh, source.host, script],
            stdin=names,
            stdout=subprocess.PIPE,
            stderr=errors,
        )
        near = subprocess.Popen(
            ["tar", "xf", "-", "-C", str(into)],
            stdin=far.stdout,
            stderr=near_errors,
        )
        far.stdout.close()
        try:
            near.wait(timeout=seconds)
            far.wait(timeout=30)
        except subprocess.TimeoutExpired:
            return f"transfer stopped after {seconds:.0f} s"
        finally:
            for process in (far, near):
                if process.poll() is None:
                    process.kill()
                    process.wait()
        near_errors.seek(0)
        reason = tar_reason(near_errors.read().decode(errors="replace"))
        if near.returncode and not any(w in reason for w in _CUT_SHORT):
            # Said first: a full disk here breaks the far side off as well.
            return f"on this machine: {reason or 'tar failed'}"
        errors.seek(0)
        if far.returncode:
            text = errors.read().decode(errors="replace")
            return str(ssh_problem(far.returncode, text))
    return ""


def _copy_local(source: Source, items: List[Listed], into: Path) -> str:
    problem = ""
    for item in items:
        try:
            origin = Path(source.path).expanduser() / item.name
            shutil.copy2(origin, into / item.name, follow_symlinks=False)
        except OSError as exc:
            problem = f"{type(exc).__name__}: {exc.strerror}"
    return problem


def _keep_other_scan(path: Path, arrived: Path) -> None:
    """Rename what ``path`` holds when ``arrived`` is a different scan.

    A scanner that uses a name again must not cost the first scan, which may
    not be staged yet. Staging undoes the renaming when it notes the name.
    """
    if not path.exists():
        return
    digest = sha256_of(path)
    if digest == sha256_of(arrived):
        return
    ending = f"{KEPT}{digest[:8]}{path.suffix}"
    stem = cut_bytes(path.stem, 255 - len(ending.encode()))
    os.replace(path, path.with_name(stem + ending))


def _bring(config: IntakeConfig, source: Source, wanted, report: SourceReport) -> None:
    incoming = config.state / "incoming" / source.name
    target = config.raw / source.name
    shutil.rmtree(incoming, ignore_errors=True)
    incoming.mkdir(parents=True)
    target.mkdir(parents=True, exist_ok=True)
    try:
        if source.host:
            seconds = config.fetch_seconds
            problem = _copy_remote(source, config.ssh, wanted, incoming, seconds)
        else:
            problem = _copy_local(source, wanted, incoming)
        for item in wanted:
            arrived = incoming / item.name
            try:
                found = arrived.lstat()
            except OSError:
                report.failed += 1
                continue
            if not modes.S_ISREG(found.st_mode):
                # Listed as a file and a link now. It would be followed on this
                # machine, to a file nobody meant to publish.
                report.failed += 1
                problem = "a file was replaced by a link, refused"
            elif found.st_size != item.size:
                report.failed += 1
            else:
                arrived.chmod(0o600)
                _keep_other_scan(target / item.name, arrived)
                os.replace(arrived, target / item.name)
                report.fetched += 1
    finally:
        shutil.rmtree(incoming, ignore_errors=True)
    if report.failed:
        report.detail = problem or "size differed from the listing"
        if not report.fetched:
            report.state = "error"


def _is_steady(seen: Dict[str, Any], item: Listed, wait: float) -> bool:
    """Whether an earlier run saw this file as it is now. Notes it in ``seen``.

    The clock of this machine decides, not the time of the file: a share whose
    clock is ahead, or an upload that pauses, made half a file look finished.
    """
    if not wait:
        return True
    key, now = printable_name(item.name), time.time()
    before = seen.get(key)
    if not isinstance(before, list) or len(before) < 3:
        seen[key] = [item.size, item.mtime, now, now, 0]
        return False
    # Size, time, since when so, since when it waits, how often it changed. The
    # last two are absent in a note of an earlier version.
    first, changes = before[3:5] if len(before) >= 5 else (before[2], 0)
    if before[:2] == [item.size, item.mtime]:
        since = min(before[2], now)
        seen[key] = [item.size, item.mtime, since, first, changes]
        return now - since >= wait
    seen[key] = [item.size, item.mtime, now, first, changes + 1]
    return False


def _choose(
    config: IntakeConfig, source: Source, files: List[Listed], far_now: float, dry: bool
) -> Tuple[List[Listed], int, List[List[Any]]]:
    """The files to take, how many are no documents, and the notes of those that
    must wait."""
    everything = load_object(config.state / WAITING) or {}
    seen = everything.get(source.name)
    seen = dict(seen) if isinstance(seen, dict) else {}
    ignored = 0
    waiting: List[List[Any]] = []
    wanted: List[Listed] = []
    missing = set()
    for item in files:
        if Path(item.name).suffix.lower() not in DOCUMENT_SUFFIXES:
            ignored += 1
            continue
        if _is_here(config.raw / source.name / item.name, item):
            continue
        missing.add(printable_name(item.name))
        steady = _is_steady(seen, item, source.min_age_seconds)
        young = 0 <= far_now - item.mtime < source.min_age_seconds
        # A dry run keeps no notes, so it answers for the runs that follow.
        if young or not (steady or dry):
            waiting.append(seen.get(printable_name(item.name)) or [])
        else:
            wanted.append(item)
    rest = {name: note for name, note in seen.items() if name in missing}
    if not dry and rest != everything.get(source.name, {}):
        config.state.mkdir(parents=True, exist_ok=True)
        write_json(config.state / WAITING, {**everything, source.name: rest})
    return wanted, ignored, waiting


def fetch_source(
    config: IntakeConfig, source: Source, dry_run: bool = False
) -> SourceReport:
    """Bring what is new in one source to ``raw/<name>/``."""
    report = SourceReport(source.name)
    try:
        if source.host:
            files, now = _list_remote(source, config.ssh)
        else:
            files, now = _list_local(source)
    except SourceProblem as problem:
        report.state, report.detail = problem.state, str(problem)
        return report

    report.listed = len(files)
    wanted, report.ignored, waiting = _choose(config, source, files, now, dry_run)
    report.too_new = len(waiting)
    changing = [note[3] for note in waiting if len(note) >= 5 and note[4] >= CHANGES]
    report.changing_since = min(changing, default=None)
    if dry_run:
        report.fetched = len(wanted)
    elif wanted:
        _bring(config, source, wanted, report)
    return report


def fetch_all(config: IntakeConfig, dry_run: bool = False) -> List[SourceReport]:
    """Every source in turn. What is wrong with one is its own report only."""
    reports: List[SourceReport] = []
    for source in config.sources:
        try:
            reports.append(fetch_source(config, source, dry_run=dry_run))
        except OSError as exc:  # this side: disk full, no permission
            reports.append(SourceReport(source.name, "error", str(exc)))
    return reports


def in_error(reports: Sequence[SourceReport]) -> Optional[str]:
    """The sources that need somebody's hand, as one sentence, or None."""
    names = [report.name for report in reports if report.state == "error"]
    return f"source in error: {', '.join(names)}" if names else None


# EOF
