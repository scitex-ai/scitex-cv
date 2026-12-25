#!/usr/bin/env python3
"""The systemd user timer that runs the intake, written by this package.

Same form as ``scitex-storage timers``: the units point at the interpreter that
installs them, carry a marker line, and a unit without the marker is never
overwritten or deleted.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from ._config import IntakeConfig

MARKER = "# managed-by: scitex-cv intake"
UNIT = "scitex-cv-intake"


@dataclass(frozen=True)
class TimerPlan:
    folder: Path
    service: str
    timer: str

    @property
    def files(self) -> Dict[Path, str]:
        return {
            self.folder / f"{UNIT}.service": self.service,
            self.folder / f"{UNIT}.timer": self.timer,
        }


def user_unit_folder() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "systemd" / "user"


def _executable() -> str:
    beside = Path(sys.executable).parent / "scitex-cv"
    return str(beside if beside.exists() else shutil.which("scitex-cv") or beside)


def _quote(word: str) -> str:
    """One ExecStart word: systemd expands %, $ and backslashes by itself."""
    for char, safe in (("\\", "\\\\"), ('"', '\\"'), ("%", "%%"), ("$", "$$")):
        word = word.replace(char, safe)
    return f'"{word}"'


def plan_timer(config: IntakeConfig, folder: Optional[Path] = None) -> TimerPlan:
    """Render both units. Writes nothing."""
    after = " ".join(("network-online.target", *config.timer_after))
    words = [_executable(), "intake", "run", "--config", str(config.path)]
    # A backstop. The run keeps its own times and ends before this.
    reading = config.budget_seconds + config.publish_seconds
    fetching = (config.fetch_seconds + 120) * len(config.sources)
    service = [
        MARKER,
        "[Unit]",
        "Description=scitex-cv intake: fetch, read and publish scanned documents",
        "Documentation=https://github.com/scitex-ai/scitex-cv",
        f"After={after}",
        *([f"Wants={' '.join(config.timer_after)}"] if config.timer_after else []),
        "",
        "[Service]",
        "Type=oneshot",
        "Environment=PYTHONUNBUFFERED=1",
        f"ExecStart={' '.join(_quote(word) for word in words)}",
        f"TimeoutStartSec={int(reading + fetching + 300)}",
        "Nice=10",
        "",
    ]
    timer = [
        MARKER,
        "[Unit]",
        f"Description=Every {config.timer_every}: scitex-cv intake",
        "",
        "[Timer]",
        "OnBootSec=2min",
        f"OnUnitActiveSec={config.timer_every}",
        "AccuracySec=30s",
        f"Unit={UNIT}.service",
        "",
        "[Install]",
        "WantedBy=timers.target",
        "",
    ]
    return TimerPlan(folder or user_unit_folder(), "\n".join(service), "\n".join(timer))


def _refuse_foreign(paths: List[Path]) -> None:
    for path in paths:
        if path.exists() and MARKER not in path.read_text(encoding="utf-8"):
            raise FileExistsError(
                f"{path} was not written by `intake install-timer`, not touching it"
            )


def _systemctl(*words: str) -> str:
    """Run ``systemctl --user``. Returns what went wrong, "" when nothing did."""
    try:
        done = subprocess.run(
            ["systemctl", "--user", *words], capture_output=True, text=True, timeout=60
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return str(exc)
    if done.returncode == 0:
        return ""
    return done.stderr.strip() or f"systemctl exited {done.returncode}"


def install_timer(plan: TimerPlan, enable: bool = True) -> Dict[str, Any]:
    """Write the units and start the timer."""
    _refuse_foreign(list(plan.files))
    plan.folder.mkdir(parents=True, exist_ok=True)
    for path, text in plan.files.items():
        path.write_text(text, encoding="utf-8")
    problem = ""
    if enable:
        problem = _systemctl("daemon-reload") or _systemctl(
            "enable", "--now", f"{UNIT}.timer"
        )
    return {
        "written": [str(path) for path in plan.files],
        "enabled": enable and not problem,
        "problem": problem or None,
    }


def remove_timer(folder: Optional[Path] = None, disable: bool = True) -> Dict[str, Any]:
    """Stop the timer and delete the two units this package wrote."""
    base = folder or user_unit_folder()
    paths = [base / f"{UNIT}.timer", base / f"{UNIT}.service"]
    _refuse_foreign(paths)
    present = [path for path in paths if path.exists()]
    problem = ""
    if disable and present:
        problem = _systemctl("disable", "--now", f"{UNIT}.timer")
    for path in present:
        path.unlink()
    if disable and present:
        problem = problem or _systemctl("daemon-reload")
    return {"removed": [str(path) for path in present], "problem": problem or None}


# EOF
