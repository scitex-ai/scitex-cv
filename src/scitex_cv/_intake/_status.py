#!/usr/bin/env python3
"""Counts, and whether the intake stands still.

An intake that stops makes no noise: the folders look as they did yesterday.
So ``healthy`` asks when a run last succeeded, and whether something waits for a
hand: files that cannot be staged, an OCR server that reads nothing, a publish
host that keeps refusing, a source away for too long.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from ._config import IntakeConfig
from ._files import staged_documents
from ._propose import document_text
from ._run import publish_problems, read_state, source_problems
from ._worker import BANDS, OCR, work_for


def _iso(stamp: Optional[float]) -> Optional[str]:
    if stamp is None:
        return None
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(stamp))


def _is_about(problem: str, names) -> bool:
    return any(problem.startswith((f"source {n} ", f"source {n}:")) for n in names)


def _has_text(path: Path) -> bool:
    return bool(document_text(path)[0].strip())


def status(config: IntakeConfig, now: Optional[float] = None) -> Dict[str, Any]:
    """Read-only. ``healthy`` is what the exit code follows."""
    now = time.time() if now is None else now
    state = read_state(config)
    documents = staged_documents(config.staging)
    work = [work_for(path) for path in documents]
    success = state.get("last_success")
    age = None if success is None else round((now - success) / 3600, 1)
    # A success in the future is a clock that was wrong, and proves nothing.
    recent = success is not None and -300 <= now - success
    recent = recent and now - success <= config.max_age_hours * 3600
    wrong = list(state.get("needs_hand") or [])
    # Asked again, because it depends on the time and no run may have come.
    names = {source.name for source in config.sources}
    wrong = [w for w in wrong if not _is_about(w, names)]
    wrong = [w for w in wrong if not w.startswith("publishing")]
    wrong += source_problems(config, now) + publish_problems(config, now)
    if not recent:
        wrong.append(f"no successful run in the last {config.max_age_hours:g} h")
    publish = state.get("publish") or {}
    never = list((publish.get("never_published") or {}).values())
    known = state.get("sources") or {}
    sources: List[Dict[str, Any]] = []
    for source in config.sources:
        entry = known.get(source.name) or {}
        sources.append(
            {
                "name": source.name,
                "state": entry.get("state", "never tried"),
                "detail": entry.get("detail", ""),
                "failed": entry.get("failed", 0),
                "waiting": entry.get("waiting", 0),
                "last_ok": _iso(entry.get("last_ok")),
            }
        )
    return {
        "healthy": not wrong,
        "problems": wrong,
        "documents": len(documents),
        "without_text": sum(1 for path in documents if not _has_text(path)),
        "to_read": work.count(OCR),
        "to_band": work.count(BANDS),
        "failed": len(state.get("failed") or {}),
        "stuck": len(state.get("stuck") or []),
        "not_built": dict(publish.get("not_built") or {}),
        "never_published": {why: never.count(why) for why in sorted(set(never))},
        "last_run": _iso(state.get("last_run")),
        "last_success": _iso(success),
        "hours_since_success": age,
        "max_age_hours": config.max_age_hours,
        "last_error": state.get("last_error"),
        "unsent": publish.get("unsent", 0),
        "publish_problem": publish.get("problem"),
        "sources": sources,
    }


def as_text(report: Dict[str, Any]) -> List[str]:
    lines = [
        f"documents      {report['documents']}",
        f"without text   {report['without_text']}",
        f"still to read  {report['to_read']} (+{report['to_band']} second looks)",
        f"failed         {report['failed']} (+{report['stuck']} stuck)",
        f"last success   {report['last_success'] or 'never'}",
    ]
    if report["last_error"]:
        lines.append(f"last error     {report['last_error']}")
    if report["unsent"]:
        why = f" ({report['publish_problem']})" if report["publish_problem"] else ""
        lines.append(f"not sent yet   {report['unsent']}{why}")
    for staged, why in report["not_built"].items():
        lines.append(f"not built      {staged}: {why}")
    for why, count in report["never_published"].items():
        lines.append(f"not published  {count}: {why}")
    for source in report["sources"]:
        line = f"source         {source['name']}: {source['state']}"
        if source["state"] != "ok":
            line += f", last reached {source['last_ok'] or 'never'}"
            line += f" ({source['detail']})" if source["detail"] else ""
        elif source["failed"]:
            line += f", {source['failed']} file(s) not fetched ({source['detail']})"
        if source["waiting"]:
            line += f", {source['waiting']} file(s) waiting until they stop changing"
        lines.append(line)
    return lines + [f"PROBLEM: {problem}" for problem in report["problems"]]


# EOF
