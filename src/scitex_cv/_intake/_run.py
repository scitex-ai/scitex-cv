#!/usr/bin/env python3
"""One run from end to end, and the record ``intake status`` reads.

Exit codes: 0 the run did its part, 2 the OCR endpoint does not answer or reads
nothing, 3 somebody's hand is needed. Never 1, which could not be told from an
interpreter error.

Not a failure of the run: a document that fails while the OCR server reads a
plain test page, and a source that has been off for less than its
``max_off_hours``. Both are said.

What will not mend by itself is also written down as ``needs_hand``, and
``intake status`` is unhealthy from that moment and not a day later.
"""

from __future__ import annotations

import fcntl
import os
import time
import traceback
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ._config import IntakeConfig
from ._files import load_object, write_json
from ._propose import propose_all
from ._publish import publish_all
from ._sources import SourceReport, fetch_all, in_error
from ._stage import stage
from ._worker import work_queue

RUN_STATE = "status.json"
#: The name the predecessor of this package used, so the two never run at once.
LOCK = ".docs_intake.lock"

EXIT_OK, EXIT_ENDPOINT, EXIT_SETUP = 0, 2, 3

#: Runs in a row before a thing that may mend by itself counts as broken: a
#: publish host being restarted, a file that vanished before it was copied.
SEVERAL = 3


def read_state(config: IntakeConfig) -> Dict[str, Any]:
    return load_object(config.state / RUN_STATE) or {}


def _close_to_others(root: Path) -> None:
    """The papers are private: nobody else on this machine opens the root."""
    if root.stat().st_mode & 0o077:
        root.chmod(0o700)


@contextmanager
def only_one(config: IntakeConfig):
    """Yield False when another run holds the lock. New files are private."""
    before = os.umask(0o077)
    try:
        config.root.mkdir(parents=True, exist_ok=True)
        with open(config.root / LOCK, "w") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                yield False
                return
            _close_to_others(config.root)
            yield True
    finally:
        os.umask(before)


def _record(config: IntakeConfig, **changes: Any) -> None:
    config.state.mkdir(parents=True, exist_ok=True)
    write_json(config.state / RUN_STATE, {**read_state(config), **changes})


def _record_sources(config: IntakeConfig, reports: List[SourceReport]) -> None:
    known = read_state(config).get("sources") or {}
    now = time.time()
    entries = {}
    for report in reports:
        before = known.get(report.name) or {}
        entries[report.name] = {
            "state": report.state,
            "detail": report.detail,
            "listed": report.listed,
            "failed": report.failed,
            "failed_runs": before.get("failed_runs", 0) + 1 if report.failed else 0,
            "first_tried": before.get("first_tried") or now,
            "last_ok": now if report.state == "ok" else before.get("last_ok"),
        }
    _record(config, sources=entries)


def source_problems(config: IntakeConfig, now: Optional[float] = None) -> List[str]:
    """Sources nobody reached for too long, and those that never give a file.

    A mistyped host looks like a laptop that is off. Only the time tells them
    apart, counted from the first try when it was never reached.
    """
    now = time.time() if now is None else now
    known = read_state(config).get("sources") or {}
    found = []
    for source in config.sources:
        entry = known.get(source.name) or {}
        since = entry.get("last_ok") or entry.get("first_tried") or now
        if entry and entry.get("state") != "ok":
            hours = (now - since) / 3600
            if hours > source.max_off_hours:
                never = "" if entry.get("last_ok") else ", never reached: check it"
                found.append(f"source {source.name} away for {hours:.0f} h{never}")
        if entry.get("failed_runs", 0) >= SEVERAL:
            found.append(
                f"source {source.name}: files not fetched in "
                f"{entry['failed_runs']} runs ({entry.get('detail')})"
            )
    return found


def _sync(
    config: IntakeConfig, say: Callable[[str], None]
) -> Tuple[List[SourceReport], List[str], List[str]]:
    """The reports, all problems, and those of them that need a hand."""
    reports = fetch_all(config)
    for report in reports:
        say(report.line())
    _record_sources(config, reports)
    counts = stage(config, say)
    say("stage: " + " ".join(f"{key}={value}" for key, value in counts.items()))
    hand = source_problems(config)
    if counts["failed"]:
        hand.append(f"{counts['failed']} file(s) could not be staged")
    trouble = in_error(reports)
    return reports, ([trouble] if trouble else []) + hand, hand


def sync(config: IntakeConfig, say: Callable[[str], None], dry_run: bool = False):
    """Fetch and stage only. Returns the reports and what is wrong."""
    if dry_run:
        reports = fetch_all(config, dry_run=True)
        for report in reports:
            say("would fetch, " + report.line())
        counts = stage(config, say, dry_run=True)
        say(f"would stage {counts['staged']} file(s) that are here already")
        trouble = in_error(reports)
        return reports, [trouble] if trouble else []
    with only_one(config) as mine:
        if not mine:
            say("another run is on, nothing done")
            return [], []
        reports, problems, _ = _sync(config, say)
        for problem in problems:
            say(f"ERROR: {problem}")
        return reports, problems


def run(
    config: IntakeConfig,
    say: Callable[[str], None],
    budget: Optional[float] = None,
    limit: Optional[int] = None,
    fetch: bool = True,
    publish: bool = True,
) -> int:
    """Fetch, stage, read, propose, publish. Returns the exit code."""
    try:
        with only_one(config) as mine:
            if not mine:
                say("another run is on, nothing done")
                return EXIT_OK
            _record(config, last_run=time.time(), last_error="the run did not finish")
            problems, hand, code = _run(config, say, budget, limit, fetch, publish)
            for problem in problems:
                say(f"ERROR: {problem}")
            error = "; ".join(problems) or None
            _record(config, last_error=error, needs_hand=hand)
            if not problems:
                _record(config, last_success=time.time())
            return code
    except Exception as exc:  # a full disk, a fault in here
        return _stopped(config, say, exc)


def _stopped(config: IntakeConfig, say: Callable[[str], None], exc: Exception) -> int:
    """Say and note why the run ended early. The place in the code and not the
    message goes to the output: a message may name a paper."""
    at = traceback.extract_tb(exc.__traceback__)[-1]
    reason = getattr(exc, "strerror", None) or ""
    where = f"{Path(at.filename).name}:{at.lineno}"
    say(f"ERROR: the run stopped, {type(exc).__name__} {reason} at {where}")
    try:
        _record(
            config,
            last_error=f"{type(exc).__name__}: {exc}"[:300],
            needs_hand=[f"the run stopped: {type(exc).__name__} {reason}".strip()],
        )
    except (OSError, ValueError) as again:
        # The old record stays, and with no new success it runs out.
        say(f"ERROR: that could not be noted either, {type(again).__name__}")
    return EXIT_SETUP


def _run(config, say, budget, limit, fetch, publish):
    problems: List[str] = []
    hand: List[str] = []
    code = EXIT_OK
    if fetch:
        _, problems, hand = _sync(config, say)
        code = EXIT_SETUP if problems else EXIT_OK
    report = work_queue(config, say, budget=budget, limit=limit)
    _record(config, failed=report.failed, stuck=report.stuck)
    if report.install_fault:
        hand.append(f"no document could be worked on: {report.install_fault}")
        problems.append(hand[-1])
        code = EXIT_SETUP
    if report.server_fails:
        hand.append("the OCR endpoint answers and reads nothing, not even a test page")
        problems.append(hand[-1])
        code = EXIT_ENDPOINT
    if report.endpoint_down:
        problems.append("the OCR endpoint does not answer")
        code = EXIT_ENDPOINT
    try:
        propose_all(config, say)
    except Exception as exc:  # a derived view: the documents are read already
        say(f"ERROR: filing rules not applied, {type(exc).__name__}: {exc}")
        problems.append(f"filing rules: {type(exc).__name__}")
        code = code or EXIT_SETUP
    if publish:
        sent = publish_all(config, say)
        # Once is no error: the text is on disk and is sent later.
        before = (read_state(config).get("publish") or {}).get("failed_runs", 0)
        sent["failed_runs"] = before + 1 if sent["problem"] else 0
        _record(config, publish=sent)
        if sent["failed_runs"] >= SEVERAL:
            text = f"publishing failed in {sent['failed_runs']} runs in a row"
            hand.append(f"{text} ({sent['problem']})")
            problems.append(hand[-1])
            code = code or EXIT_SETUP
    return problems, hand, code


# EOF
