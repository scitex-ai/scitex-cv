#!/usr/bin/env python3
"""The ``intake`` section of ``config.yaml``.

Looked up, highest first: ``--config``, ``$SCITEX_CV_CONFIG``, the project's
``.scitex/cv/config.yaml``, ``$SCITEX_DIR/cv/config.yaml`` (``~/.scitex``).
"""

from __future__ import annotations

import os
import re
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from .._ocr_surya import SURYA_DEFAULT_ENDPOINT

ENV_CONFIG = "SCITEX_CV_CONFIG"
DEFAULT_SSH = "ssh -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=15"

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_EVERY = re.compile(r"^[0-9]+(s|min|h|d)$")
_MODE = re.compile(r"^0?7[0-7]{2}$")
_UNIT = re.compile(r"^[\w@.:-]+$")

_SOURCE_KEYS = ("name", "host", "path", "min_age_seconds", "max_off_hours")

EXAMPLE = """\
intake:
  root: ~/scans                       # raw/, staging/, published/ are made here
  sources:                            # only read, nothing is ever deleted there
    - name: nas                       # files land in raw/nas/
      host: user@nas.example          # over ssh, with a key
      path: /srv/scans/inbox
    - name: laptop
      host: user@laptop.example
      path: ~/Scans
      max_off_hours: 72               # off for longer is a problem (default 24)
    - name: local                     # no host: a folder of this machine
      path: /mnt/scanner
  ocr:
    endpoint: http://127.0.0.1:18081/v1/chat/completions
    budget_seconds: 240               # OCR time of one run
    slice_seconds: 180                # the most one document may take of it
  filing_rules: ~/.scitex/cv/filing-rules.yaml    # optional
  publish:                            # optional, text back to a host
    host: user@nas.example
    path: /srv/scans/docs
    folder_mode: "0700"               # who may read it there, "0750" adds the group
    max_off_hours: 24                 # off for longer is a problem
  timer:
    every: 5min
    after: []                         # units to start first, such as the OCR server
  max_age_hours: 24                   # `intake status` fails after this long
"""


class ConfigError(ValueError):
    """The settings are missing or wrong. The message says what to change."""


@dataclass(frozen=True)
class Source:
    """One folder scans arrive in. ``host`` None means this machine."""

    name: str
    path: str
    host: Optional[str] = None
    min_age_seconds: float = 30.0
    max_off_hours: float = 24.0


@dataclass(frozen=True)
class IntakeConfig:
    path: Path
    root: Path
    sources: Tuple[Source, ...]
    ssh: Tuple[str, ...]
    endpoint: str
    budget_seconds: float
    slice_seconds: float
    fetch_seconds: float
    filing_rules: Optional[Path]
    publish_host: Optional[str]
    publish_path: Optional[str]
    publish_seconds: float
    publish_mode: int
    publish_max_off_hours: float
    timer_every: str
    timer_after: Tuple[str, ...]
    max_age_hours: float

    @property
    def raw(self) -> Path:
        return self.root / "raw"

    @property
    def staging(self) -> Path:
        return self.root / "staging"

    @property
    def manifest(self) -> Path:
        return self.root / "manifest.jsonl"

    @property
    def aliases(self) -> Path:
        return self.root / "aliases.jsonl"

    @property
    def proposals(self) -> Path:
        return self.root / "proposals.jsonl"

    @property
    def published(self) -> Path:
        return self.root / "published"

    @property
    def state(self) -> Path:
        return self.root / ".intake"


def config_path(explicit: Union[str, Path, None] = None) -> Path:
    """Where the settings are read from, whether or not the file exists."""
    if explicit:
        return Path(explicit).expanduser().absolute()
    if os.environ.get(ENV_CONFIG):
        return Path(os.environ[ENV_CONFIG]).expanduser().absolute()
    try:
        from scitex_config._ecosystem import local_state
    except ImportError:  # the user file, without scitex-config
        root = Path(os.environ.get("SCITEX_DIR", "~/.scitex")).expanduser()
        return root / "cv" / "config.yaml"
    return Path(local_state.path("cv", "config.yaml"))


def _section(payload: Dict[str, Any], key: str, allowed: Tuple[str, ...]) -> dict:
    value = payload.get(key)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigError(f"intake.{key} must be a mapping")
    _refuse_unknown(value, allowed, f"intake.{key}")
    return value


def _refuse_unknown(payload: Dict[str, Any], allowed, where: str) -> None:
    unknown = sorted(str(key) for key in set(payload) - set(allowed))
    if unknown:
        raise ConfigError(f"{where}: unknown key(s) {', '.join(unknown)}")


def _positive(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise ConfigError(f"{where} must be a positive number, not {value!r}")
    return float(value)


def _host(value: Any, where: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip() or value.startswith("-"):
        raise ConfigError(f"{where} must be an ssh destination, not {value!r}")
    return value


def _folder(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.startswith(("/", "~/")):
        raise ConfigError(f"{where} must begin with / or ~/")
    return value


def _mode(value: Any, where: str) -> int:
    # Quoted only: YAML reads 0750 as octal and 750 as another number.
    if not isinstance(value, str) or not _MODE.match(value):
        raise ConfigError(f'{where} must be in quotes and begin with 7, as in "0750"')
    return int(value, 8)


def _sources(entries: Any) -> Tuple[Source, ...]:
    if not isinstance(entries, list) or not entries:
        raise ConfigError("intake.sources must list at least one source")
    found: List[Source] = []
    for position, entry in enumerate(entries):
        where = f"intake.sources[{position}]"
        if not isinstance(entry, dict):
            raise ConfigError(f"{where} must be a mapping with name and path")
        _refuse_unknown(entry, _SOURCE_KEYS, where)
        name = entry.get("name")
        if not isinstance(name, str) or not _NAME.match(name):
            raise ConfigError(f"{where}.name must be letters, digits, '.', '_', '-'")
        if name in [source.name for source in found]:
            raise ConfigError(f"{where}.name {name!r} is used twice")
        age = entry.get("min_age_seconds", 30.0)
        found.append(
            Source(
                name=name,
                path=_folder(entry.get("path"), f"{where}.path"),
                host=_host(entry.get("host"), f"{where}.host"),
                min_age_seconds=age and _positive(age, f"{where}.min_age_seconds"),
                max_off_hours=_positive(
                    entry.get("max_off_hours", 24), f"{where}.max_off_hours"
                ),
            )
        )
    return tuple(found)


def import_yaml():
    """Import pyyaml, or say which extra brings it."""
    try:
        import yaml
    except ImportError as exc:
        raise ConfigError("pyyaml is missing: pip install 'scitex-cv[intake]'") from exc
    return yaml


def _refuse_doubled(yaml, text: str, path: Path) -> None:
    """YAML takes the last of two equal keys without a word. An example added to
    a file that has settings already would replace them in a running timer."""

    def check(node, where: str) -> None:
        if isinstance(node, yaml.SequenceNode):
            for item in node.value:
                check(item, where)
        if not isinstance(node, yaml.MappingNode):
            return
        seen = set()
        for key, value in node.value:
            name = f"{where}{key.value}"
            # Other sections of the file belong to others.
            if not where and key.value != "intake":
                continue
            if name in seen:
                raise ConfigError(f"{path}: `{name}` is there twice, keep one")
            seen.add(name)
            check(value, f"{name}.")

    check(yaml.compose(text, Loader=yaml.SafeLoader), "")


def _read_section(path: Path) -> dict:
    yaml = import_yaml()
    try:
        text = path.read_text(encoding="utf-8")
        _refuse_doubled(yaml, text, path)
        payload = yaml.safe_load(text)
    except FileNotFoundError as exc:
        raise ConfigError(
            f"no settings at {path}. `scitex-cv intake show-example` prints some"
        ) from exc
    except ConfigError:
        raise
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise ConfigError(f"could not read {path}: {exc}") from exc
    intake = payload.get("intake") if isinstance(payload, dict) else None
    if not isinstance(intake, dict):
        raise ConfigError(f"{path} has no `intake` section")
    return intake


def load_config(explicit: Union[str, Path, None] = None) -> IntakeConfig:
    """Read and check the settings. Raises :class:`ConfigError`."""
    path = config_path(explicit)
    intake = _read_section(path)
    allowed = (
        "root sources ssh ocr fetch_seconds filing_rules publish timer max_age_hours"
    )
    _refuse_unknown(intake, allowed.split(), "intake")
    ocr = _section(intake, "ocr", ("endpoint", "budget_seconds", "slice_seconds"))
    publish_keys = ("host", "path", "seconds", "folder_mode", "max_off_hours")
    publish = _section(intake, "publish", publish_keys)
    if publish and not publish.get("host"):
        raise ConfigError("intake.publish.host is missing")
    timer = _section(intake, "timer", ("every", "after"))
    every = timer.get("every", "5min")
    if not isinstance(every, str) or not _EVERY.match(every):
        raise ConfigError(f"intake.timer.every {every!r} must look like 5min or 1h")
    after = timer.get("after") or []
    if not isinstance(after, list) or not all(_UNIT.match(str(u)) for u in after):
        raise ConfigError("intake.timer.after must be a list of unit names")
    rules = intake.get("filing_rules")

    return IntakeConfig(
        path=path,
        root=Path(_folder(intake.get("root"), "intake.root")).expanduser(),
        sources=_sources(intake.get("sources")),
        ssh=tuple(shlex.split(intake.get("ssh") or DEFAULT_SSH)),
        endpoint=ocr.get("endpoint") or SURYA_DEFAULT_ENDPOINT,
        budget_seconds=_positive(ocr.get("budget_seconds", 240), "budget_seconds"),
        slice_seconds=_positive(ocr.get("slice_seconds", 180), "slice_seconds"),
        fetch_seconds=_positive(intake.get("fetch_seconds", 300), "fetch_seconds"),
        filing_rules=Path(rules).expanduser() if rules else None,
        publish_host=_host(publish.get("host"), "intake.publish.host"),
        publish_path=_folder(publish.get("path"), "intake.publish.path")
        if publish
        else None,
        publish_seconds=_positive(publish.get("seconds", 150), "publish.seconds"),
        publish_mode=_mode(
            publish.get("folder_mode", "0700"), "intake.publish.folder_mode"
        ),
        publish_max_off_hours=_positive(
            publish.get("max_off_hours", 24), "intake.publish.max_off_hours"
        ),
        timer_every=every,
        timer_after=tuple(str(unit) for unit in after),
        max_age_hours=_positive(intake.get("max_age_hours", 24), "max_age_hours"),
    )


# EOF
