#!/usr/bin/env python3
"""``scitex-cv intake`` -- unattended intake of scanned documents."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click


@click.group()
def intake():
    """Fetch scans from folders, read them, propose a place, publish the text.

    Settings: the `intake` section of config.yaml, looked up as --config,
    $SCITEX_CV_CONFIG, <project>/.scitex/cv/config.yaml, ~/.scitex/cv/config.yaml.

    \b
    Example:
      $ scitex-cv intake show-example      # settings to start from
      $ scitex-cv intake sync --dry-run    # what would be fetched
      $ scitex-cv intake run
      $ scitex-cv intake status --json
    """


_config_option = click.option(
    "--config",
    "config_file",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Settings file (default: see `scitex-cv intake --help`).",
)
_json_option = click.option(
    "--json", "as_json", is_flag=True, help="Machine-readable output."
)


_yes_option = click.option(
    "-y", "--yes", is_flag=True, help="No prompt (none is asked anyway)."
)


def _load(config_file):
    from .._intake._config import ConfigError, load_config

    try:
        return load_config(config_file)
    except ConfigError as exc:
        raise click.ClickException(str(exc)) from exc


def _progress(as_json):
    """Progress lines, on stderr when stdout carries JSON."""
    return lambda line: click.echo(line, err=as_json)


def _echo_json(payload):
    click.echo(json.dumps(payload, ensure_ascii=False, indent=2))


@intake.command("show-example")
@_json_option
def intake_show_example(as_json):
    """Print settings to start from.

    For a config.yaml without an `intake:` section. A section that is there
    twice is refused by every other command.

    \b
    Example:
      $ scitex-cv intake show-example
    """
    from .._intake._config import EXAMPLE

    if as_json:
        _echo_json({"config.yaml": EXAMPLE})
    else:
        click.echo(EXAMPLE, nl=False)


@intake.command("run")
@_config_option
@click.option("--budget", type=float, default=None, help="Seconds of OCR in this run.")
@click.option("--limit", type=int, default=None, help="Read at most this many.")
@click.option("--no-sync", is_flag=True, help="Work on what is staged already.")
@click.option("--no-publish", is_flag=True, help="Do not build or send the text.")
@click.option("--dry-run", is_flag=True, help="Say what is new and pending only.")
@_json_option
def intake_run(config_file, budget, limit, no_sync, no_publish, dry_run, as_json):
    """One run: fetch, stage, read, propose, publish.

    Exits 2 when the OCR endpoint does not answer or reads nothing, and 3 when
    a source, the filing rules, the disk or the publish host need attention. A
    source or a publish host that is off for some hours is said, and no error.
    With --no-sync, what the last fetch found wrong still counts.

    \b
    Example:
      $ scitex-cv intake run
      $ scitex-cv intake run --no-sync --limit 1
    """
    from .._intake._run import read_state, run, sync
    from .._intake._status import status

    config = _load(config_file)
    say = _progress(as_json)
    code = 0
    if dry_run:
        if not no_sync:
            sync(config, say, dry_run=True)
        now = status(config)
        say(f"would read {now['to_read']} and look again at {now['to_band']}")
    else:
        code = run(config, say, budget, limit, not no_sync, not no_publish)
    if as_json:
        _echo_json({"exit_code": code, "dry_run": dry_run, **read_state(config)})
    sys.exit(code)


@intake.command("sync")
@_config_option
@click.option("--dry-run", is_flag=True, help="List the sources, fetch nothing.")
@_yes_option
@_json_option
def intake_sync(config_file, dry_run, yes, as_json):
    """Fetch new files from every source and stage them, without reading.

    \b
    Example:
      $ scitex-cv intake sync --dry-run
    """
    from dataclasses import asdict

    from .._intake._run import EXIT_SETUP, sync

    reports, wrong = sync(_load(config_file), _progress(as_json), dry_run=dry_run)
    if as_json:
        _echo_json([asdict(report) for report in reports])
    sys.exit(EXIT_SETUP if wrong else 0)


@intake.command("publish")
@_config_option
@click.option("--all", "everything", is_flag=True, help="Send every folder again.")
@click.option("--dry-run", is_flag=True, help="Say how many are waiting only.")
@_yes_option
@_json_option
def intake_publish(config_file, everything, dry_run, yes, as_json):
    """Build the text folders that changed and send them to the publish host.

    \b
    Example:
      $ scitex-cv intake publish --all
    """
    from .._intake._files import load_object
    from .._intake._publish import PENDING, publish_all
    from .._intake._run import only_one

    config = _load(config_file)
    if dry_run:
        waiting = (load_object(config.state / PENDING) or {}).get("folders") or []
        report = {"unsent": len(waiting), "dry_run": True}
        click.echo(f"{len(waiting)} folder(s) waiting to be sent", err=as_json)
    else:
        with only_one(config) as mine:
            if not mine:
                raise click.ClickException("another run is on, try again later")
            report = publish_all(config, _progress(as_json), everything=everything)
    if as_json:
        _echo_json(report)
    sys.exit(1 if report.get("problem") else 0)


@intake.command("status")
@_config_option
@_json_option
def intake_status(config_file, as_json):
    """Documents, documents without text, last success, state of the sources.

    Exits 1 when no run succeeded within `max_age_hours` (24 by default), or
    when something needs a hand. Each reason is a line that begins PROBLEM.

    \b
    Example:
      $ scitex-cv intake status --json
    """
    from .._intake._status import as_text, status

    report = status(_load(config_file))
    if as_json:
        _echo_json(report)
    else:
        for line in as_text(report):
            click.echo(line)
    sys.exit(0 if report["healthy"] else 1)


@intake.command("install-timer")
@_config_option
@click.option("--dry-run", is_flag=True, help="Print the units only (the default).")
@click.option("-y", "--yes", is_flag=True, help="Write the units and start the timer.")
@_json_option
def intake_install_timer(config_file, dry_run, yes, as_json):
    """Write and start a systemd user timer for `intake run`.

    Prints the units unless --yes is given. A unit of the same name that this
    command did not write is never overwritten.

    \b
    Example:
      $ scitex-cv intake install-timer
      $ scitex-cv intake install-timer --yes
    """
    from .._intake._timer import install_timer, plan_timer

    plan = plan_timer(_load(config_file))
    result = None
    if yes and not dry_run:
        try:
            result = install_timer(plan)
        except OSError as exc:
            raise click.ClickException(str(exc)) from exc
    if as_json:
        units = {str(path): text for path, text in plan.files.items()}
        _echo_json({"units": units, "applied": result})
    elif result is None:
        for path, text in plan.files.items():
            click.echo(f"# {path}\n{text}")
        click.echo("(nothing written, add --yes)", err=True)
    else:
        for path in result["written"]:
            click.echo(f"written {path}")
    if result and result["problem"]:
        raise click.ClickException(f"timer not started: {result['problem']}")


@intake.command("remove-timer")
@click.option("--dry-run", is_flag=True, help="Say what would go (the default).")
@click.option("-y", "--yes", is_flag=True, help="Stop the timer, delete the units.")
@_json_option
def intake_remove_timer(dry_run, yes, as_json):
    """Stop the timer and delete the units `install-timer` wrote.

    \b
    Example:
      $ scitex-cv intake remove-timer --yes
    """
    from .._intake._timer import UNIT, remove_timer, user_unit_folder

    if dry_run or not yes:
        result = {"removed": [], "problem": None}
        folder = user_unit_folder()
        click.echo(f"would stop and delete {folder}/{UNIT}.*, add --yes", err=as_json)
    else:
        try:
            result = remove_timer()
        except OSError as exc:
            raise click.ClickException(str(exc)) from exc
        for path in result["removed"]:
            click.echo(f"removed {path}", err=as_json)
    if as_json:
        _echo_json(result)
    if result["problem"]:
        raise click.ClickException(result["problem"])


# EOF
