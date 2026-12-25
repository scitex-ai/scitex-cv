#!/usr/bin/env python3
"""Counts, and whether the intake stands still.

An intake that stops makes no noise: the folders look as they did yesterday.
So ``healthy`` rests on one question, when did a run last succeed, and the
command exits non-zero when that is too long ago or never happened.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from ._config import IntakeConfig
from ._files import staged_documents
from ._propose import document_text
from ._run import read_state
from ._worker import BANDS, OCR, work_for


def _iso(stamp: Optional[float]) -> Optional[str]:
    if stamp is None:
        return None
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(stamp))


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
    known = state.get("sources") or {}
    sources: List[Dict[str, Any]] = []
    for source in config.sources:
        entry = known.get(source.name) or {}
        sources.append(
            {
                "name": source.name,
                "state": entry.get("state", "never tried"),
                "detail": entry.get("detail", ""),
                "last_ok": _iso(entry.get("last_ok")),
            }
        )
    return {
        "healthy": age is not None and age <= config.max_age_hours,
        "documents": len(documents),
        "without_text": sum(1 for path in documents if not _has_text(path)),
        "to_read": work.count(OCR),
        "to_band": work.count(BANDS),
        "failed": len(state.get("failed") or {}),
        "last_run": _iso(state.get("last_run")),
        "last_success": _iso(success),
        "hours_since_success": age,
        "max_age_hours": config.max_age_hours,
        "last_error": state.get("last_error"),
        "unsent": (state.get("publish") or {}).get("unsent", 0),
        "publish_problem": (state.get("publish") or {}).get("problem"),
        "sources": sources,
    }


def as_text(report: Dict[str, Any]) -> List[str]:
    lines = [
        f"documents      {report['documents']}",
        f"without text   {report['without_text']}",
        f"still to read  {report['to_read']} (+{report['to_band']} second looks)",
        f"failed         {report['failed']}",
        f"last success   {report['last_success'] or 'never'}",
    ]
    if report["last_error"]:
        lines.append(f"last error     {report['last_error']}")
    if report["unsent"]:
        lines.append(f"not sent yet   {report['unsent']} ({report['publish_problem']})")
    for source in report["sources"]:
        line = f"source         {source['name']}: {source['state']}"
        if source["state"] != "ok":
            line += f", last reached {source['last_ok'] or 'never'}"
            line += f" ({source['detail']})" if source["detail"] else ""
        lines.append(line)
    if not report["healthy"]:
        hours = f"{report['max_age_hours']:g}"
        lines.append(f"STANDS STILL: no successful run in the last {hours} h")
    return lines


# EOF
