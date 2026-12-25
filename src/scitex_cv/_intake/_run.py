#!/usr/bin/env python3
"""One run from end to end, and the record ``intake status`` reads.

Exit codes: 0 the run did its part (a document that failed is reported and does
not count against it, neither does a source that is off), 2 the OCR endpoint
does not answer, 3 a source or the filing rules need somebody's hand. Never 1,
which could not be told from an interpreter error.
"""

from __future__ import annotations

import fcntl
import time
from contextlib import contextmanager
from typing import Any, Callable, Dict, List, Optional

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


def read_state(config: IntakeConfig) -> Dict[str, Any]:
    return load_object(config.state / RUN_STATE) or {}


@contextmanager
def only_one(config: IntakeConfig):
    """Yield False when another run holds the lock."""
    config.root.mkdir(parents=True, exist_ok=True)
    with open(config.root / LOCK, "w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


def _record(config: IntakeConfig, **changes: Any) -> None:
    config.state.mkdir(parents=True, exist_ok=True)
    write_json(config.state / RUN_STATE, {**read_state(config), **changes})


def _record_sources(config: IntakeConfig, reports: List[SourceReport]) -> None:
    known = read_state(config).get("sources") or {}
    now = time.time()
    entries = {}
    for report in reports:
        last_ok = (known.get(report.name) or {}).get("last_ok")
        entries[report.name] = {
            "state": report.state,
            "detail": report.detail,
            "listed": report.listed,
            "last_ok": now if report.state == "ok" else last_ok,
        }
    _record(config, sources=entries)


def _sync(config: IntakeConfig, say: Callable[[str], None]) -> List[SourceReport]:
    reports = fetch_all(config)
    for report in reports:
        say(report.line())
    _record_sources(config, reports)
    counts = stage(config, say)
    say("stage: " + " ".join(f"{key}={value}" for key, value in counts.items()))
    return reports


def sync(config: IntakeConfig, say: Callable[[str], None], dry_run: bool = False):
    """Fetch and stage only. Returns the reports, or None when a run is on."""
    if dry_run:
        reports = fetch_all(config, dry_run=True)
        for report in reports:
            say("would fetch, " + report.line())
        counts = stage(config, say, dry_run=True)
        say(f"would stage {counts['staged']} file(s) that are here already")
        return reports
    with only_one(config) as mine:
        if not mine:
            say("another run is on, nothing done")
            return None
        return _sync(config, say)


def run(
    config: IntakeConfig,
    say: Callable[[str], None],
    budget: Optional[float] = None,
    limit: Optional[int] = None,
    fetch: bool = True,
    publish: bool = True,
) -> int:
    """Fetch, stage, read, propose, publish. Returns the exit code."""
    with only_one(config) as mine:
        if not mine:
            say("another run is on, nothing done")
            return EXIT_OK
        _record(config, last_run=time.time(), last_error="the run did not finish")
        try:
            problems, code = _run(config, say, budget, limit, fetch, publish)
        except Exception as exc:
            _record(config, last_error=f"{type(exc).__name__}: {exc}"[:300])
            raise
        if problems:
            _record(config, last_error="; ".join(problems))
        else:
            _record(config, last_error=None, last_success=time.time())
        return code


def _run(config, say, budget, limit, fetch, publish):
    problems: List[str] = []
    code = EXIT_OK
    if fetch:
        trouble = in_error(_sync(config, say))
        if trouble:
            problems.append(trouble)
            code = EXIT_SETUP
    report = work_queue(config, say, budget=budget, limit=limit)
    _record(config, failed=report.failed)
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
        # Said in the status, no error: the text is on disk and is sent later.
        _record(config, publish=publish_all(config, say))
    return problems, code


# EOF
