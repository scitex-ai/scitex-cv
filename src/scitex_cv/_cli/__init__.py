#!/usr/bin/env python3
# Timestamp: 2026-12-21
# File: src/scitex_cv/_cli/__init__.py
"""``scitex-cv`` command line (noun-verb).

  scitex-cv tables read <image|pdf> [--page N] [--engine rapid] [--json]
  scitex-cv tables repair-opencv
  scitex-cv models list [--json]
  scitex-cv models fetch [--dir DIR] [--force]
  scitex-cv intake run|sync|publish|status|show-example|install-timer|remove-timer
  scitex-cv dev list-python-apis [-v] [--json]
  scitex-cv skills list|get|install

Each command is a thin wrapper over the Python API of the same name.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import click

from ._film import film
from ._film_notes import annotate, export_notes
from ._intake import intake

CONTEXT_SETTINGS = {"help_option_names": ["-h", "--help"]}


def _version() -> str:
    from .. import __version__

    return __version__


def _print_help_recursive(ctx, group, prefix="scitex-cv"):
    click.echo(f"━━━ {prefix} ━━━")
    click.echo(group.get_help(ctx))
    for name in sorted(group.list_commands(ctx)):
        cmd = group.get_command(ctx, name)
        if cmd is None:
            continue
        with click.Context(cmd, info_name=name, parent=ctx) as sub:
            if isinstance(cmd, click.Group):
                _print_help_recursive(sub, cmd, f"{prefix} {name}")
            else:
                click.echo(f"━━━ {prefix} {name} ━━━")
                click.echo(cmd.get_help(sub))


@click.group(
    context_settings=CONTEXT_SETTINGS,
    invoke_without_command=True,
    help=f"""scitex-cv (v{_version()}) — image utilities, OCR and table reading.

\b
State: table-reader models live in $SCITEX_CV_MODELS_DIR, else
~/.scitex/cv/models ($SCITEX_DIR/cv/models).

\b
Config: read by `intake` only, highest first: --config, $SCITEX_CV_CONFIG,
<project>/.scitex/cv/config.yaml, ~/.scitex/cv/config.yaml.

\b
Example:
  $ scitex-cv tables read report.pdf --page 1
""",
)
@click.option("--help-recursive", is_flag=True, help="Show help for all commands.")
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    help="Machine-readable output (subcommands take their own --json too).",
)
@click.version_option(_version(), "-V", "--version")
@click.pass_context
def main(ctx, help_recursive, as_json):
    ctx.ensure_object(dict)
    ctx.obj["as_json"] = as_json
    if help_recursive:
        _print_help_recursive(ctx, main)
        ctx.exit(0)
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


main.add_command(intake)
main.add_command(film)
main.add_command(annotate)
main.add_command(export_notes)


# --------------------------------------------------------------------- tables
@main.group()
def tables():
    """Read tables from images and image-only PDF pages.

    \b
    Example:
      $ scitex-cv tables read scan.png --json
    """


@tables.command("repair-opencv")
@click.option(
    "--system",
    is_flag=True,
    help="Allow repair outside a virtual environment during a disposable image build.",
)
def tables_repair_opencv(system: bool):
    """Replace overlapping OpenCV wheels in the current Python environment.

    \b
    Example:
      $ scitex-cv tables repair-opencv
      $ scitex-cv tables repair-opencv --system
    """
    from .._opencv import HEADLESS_CONTRIB, repair_opencv

    try:
        repair_opencv(system=system)
    except ValueError as error:
        raise click.ClickException(str(error)) from error
    except subprocess.CalledProcessError as error:
        raise click.ClickException(
            "OpenCV repair could not finish. Resolve the error above and run the command again."
        ) from error
    click.echo(f"OpenCV ready: {HEADLESS_CONTRIB}")


def _render_pdf_page(path: Path, page: int, dpi: int):
    try:
        import pymupdf
    except ImportError as e:
        raise click.ClickException(
            "reading a PDF needs pymupdf: pip install 'scitex-cv[tables]'"
        ) from e
    import numpy as np

    with pymupdf.open(str(path)) as doc:
        if not 1 <= page <= doc.page_count:
            raise click.ClickException(
                f"--page {page} is out of range (1..{doc.page_count})"
            )
        pix = doc[page - 1].get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
        return np.frombuffer(pix.samples, dtype=np.uint8).reshape(
            pix.height, pix.width, 3
        )


@tables.command("read")
@click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--page", default=1, show_default=True, help="1-based PDF page.")
@click.option("--dpi", default=300, show_default=True, help="PDF render resolution.")
@click.option(
    "--engine",
    type=click.Choice(["auto", "rapid"]),
    default="auto",
    show_default=True,
    help="'vlm' needs a Python callable, so it is API-only.",
)
@click.option("--no-detect", is_flag=True, help="Treat the whole image as one table.")
@click.option("--models-dir", type=click.Path(path_type=Path), default=None)
@click.option("--json", "as_json", is_flag=True, help="Machine-readable output.")
def tables_read(path, page, dpi, engine, no_detect, models_dir, as_json):
    """Read every table in an image or one PDF page.

    \b
    Example:
      $ scitex-cv tables read report.pdf --page 1
      $ scitex-cv tables read scan.png --json > tables.json
    """
    from .._tables import ModelsMissingError, read_tables

    t0 = time.perf_counter()
    if path.suffix.lower() == ".pdf":
        image = _render_pdf_page(path, page, dpi)
    else:
        image = path
    try:
        found = read_tables(
            image, engine=engine, models_dir=models_dir, detect=not no_detect
        )
    except (ModelsMissingError, ImportError) as e:
        raise click.ClickException(str(e)) from e
    elapsed = time.perf_counter() - t0
    if as_json:
        click.echo(
            json.dumps(
                {
                    "source": str(path),
                    "page": page if path.suffix.lower() == ".pdf" else None,
                    "seconds": round(elapsed, 2),
                    "tables": [t.to_dict() for t in found],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    if not found:
        click.echo("no table found", err=True)
    for i, t in enumerate(found):
        click.secho(
            f"# table {i}  bbox={tuple(round(v) for v in t.bbox)}  "
            f"method={t.method}  {'OK' if t.ok else 'CHECK'}",
            bold=True,
        )
        for row in t.rows:
            click.echo("\t".join(row))
        for n in t.notes:
            click.echo(f"  note: {n}")
        for w in t.warnings:
            click.secho(f"  warning: {w}", fg="yellow")
    click.echo(f"({elapsed:.1f} s)", err=True)


# --------------------------------------------------------------------- models
@main.group()
def models():
    """Local ONNX models for the table reader (no download at read time).

    \b
    Example:
      $ scitex-cv models list
    """


@models.command("list")
@click.option("--dir", "dir_", type=click.Path(path_type=Path), default=None)
@click.option("--json", "as_json", is_flag=True)
def models_list(dir_, as_json):
    """Show each required model file and whether it is present.

    Exits 1 when a file is missing.

    \b
    Example:
      $ scitex-cv models list --json
    """
    from .._tables import list_models

    rows = list_models(dir_)
    if as_json:
        click.echo(json.dumps(rows, indent=2))
        return
    for r in rows:
        mark = "ok     " if r["present"] else "MISSING"
        click.echo(f"{mark} {r['role']:5s} {r['path']}  [{r['licence']}]")
    if not all(r["present"] for r in rows):
        sys.exit(1)


@models.command("fetch")
@click.option("--dir", "dir_", type=click.Path(path_type=Path), default=None)
@click.option("--force", is_flag=True, help="Download even if present and valid.")
@click.option("--json", "as_json", is_flag=True)
def models_fetch(dir_, force, as_json):
    """Download the pinned model files (SHA-256 checked). The only network call.

    \b
    Example:
      $ scitex-cv models fetch
      $ scitex-cv models fetch --dir /srv/models   # then SCITEX_CV_MODELS_DIR=/srv/models
    """
    from .._tables import fetch_models

    rows = fetch_models(dir_, force=force)
    if as_json:
        click.echo(json.dumps(rows, indent=2))
        return
    for r in rows:
        click.echo(f"{r['action']:10s} {r['path']}")


# ------------------------------------------------------------------------ dev
@main.group()
def dev():
    """Developer introspection.

    \b
    Example:
      $ scitex-cv dev list-python-apis -v
    """


def _list_python_apis_options(f):
    f = click.option("--json", "as_json", is_flag=True)(f)
    return click.option(
        "-v", "--verbose", count=True, help="-v signatures, -vv docs, -vvv full docs."
    )(f)


def _list_python_apis(verbose, as_json):
    """List the public Python API (``scitex_cv.__all__``).

    \b
    Example:
      $ scitex-cv dev list-python-apis -vv
    """
    import inspect

    import scitex_cv

    out = []
    for name in scitex_cv.__all__:
        if name.startswith("__"):
            continue
        item = {"name": name}
        if verbose:
            try:
                obj = getattr(scitex_cv, name)
                if callable(obj):
                    item["signature"] = f"{name}{inspect.signature(obj)}"
                if verbose >= 2:
                    doc = inspect.getdoc(obj) or ""
                    item["doc"] = doc if verbose >= 3 else doc.split("\n")[0]
            except Exception as e:  # optional extra not installed
                item["error"] = f"{type(e).__name__}: {e}"
        out.append(item)
    if as_json:
        click.echo(json.dumps(out, indent=2, ensure_ascii=False))
        return
    for item in out:
        click.echo(item.get("signature", item["name"]))
        if "doc" in item:
            click.echo(f"    {item['doc']}")


dev.command("list-python-apis")(_list_python_apis_options(_list_python_apis))
# Phase W alias at the top level, for parity with sibling packages.
main.command("list-python-apis", hidden=True)(
    _list_python_apis_options(_list_python_apis)
)


# ------------------------------------------------------------------------ mcp
@main.group()
def mcp():
    """MCP server surface (scitex-cv registers no MCP tools yet).

    \b
    Example:
      $ scitex-cv mcp list-tools --json
    """


@mcp.command("list-tools")
@click.option("-v", "--verbose", count=True)
@click.option("--json", "as_json", is_flag=True)
def mcp_list_tools(verbose, as_json):
    """List registered MCP tools (none yet; table reading is reached through
    scitex-io's PDF loading).

    \b
    Example:
      $ scitex-cv mcp list-tools
    """
    if as_json:
        click.echo("[]")


# --------------------------------------------------------------------- skills
def _skills_root() -> Path:
    return Path(__file__).resolve().parent.parent / "_skills" / "scitex-cv"


def _skills_dest() -> Path:
    try:
        from scitex_config._ecosystem import local_state
    except ImportError:  # same layout without scitex-config
        import os

        root = Path(os.environ.get("SCITEX_DIR", "~/.scitex")).expanduser()
        return root / "skills" / "scitex-cv" / "public"
    return Path(local_state.user_path("skills", "scitex-cv", "public"))


@main.group()
def skills():
    """Agent-facing skill pages bundled with scitex-cv.

    \b
    Example:
      $ scitex-cv skills get 05_read-tables
    """


@skills.command("list")
@click.option("--json", "as_json", is_flag=True)
def skills_list(as_json):
    """List the bundled skill pages.

    \b
    Example:
      $ scitex-cv skills list
    """
    names = sorted(p.stem for p in _skills_root().glob("*.md"))
    if as_json:
        click.echo(json.dumps(names))
        return
    for n in names:
        click.echo(n)


@skills.command("get")
@click.argument("name")
@click.option("--json", "as_json", is_flag=True)
def skills_get(name, as_json):
    """Print one skill page (name with or without .md).

    \b
    Example:
      $ scitex-cv skills get SKILL
    """
    path = _skills_root() / (name if name.endswith(".md") else f"{name}.md")
    if not path.is_file():
        raise click.ClickException(
            f"no skill page {name!r}; see `scitex-cv skills list`"
        )
    text = path.read_text(encoding="utf-8")
    if as_json:
        click.echo(json.dumps({"name": path.stem, "content": text}, ensure_ascii=False))
        return
    click.echo(text)


@skills.command("install")
@click.option("--dest", type=click.Path(path_type=Path), default=None)
@click.option("--dry-run", is_flag=True, help="Print what would be copied.")
@click.option("-y", "--yes", is_flag=True, help="No prompt (none is asked anyway).")
def skills_install(dest, dry_run, yes):
    """Copy the skill pages to ~/.scitex/skills/scitex-cv/public/.

    \b
    Example:
      $ scitex-cv skills install --dry-run
    """
    import shutil

    dest = dest or _skills_dest()
    pages = sorted(_skills_root().glob("*.md"))
    if dry_run:
        for p in pages:
            click.echo(f"would copy {p.name} -> {dest / p.name}")
        return
    dest.mkdir(parents=True, exist_ok=True)
    for p in pages:
        shutil.copyfile(p, dest / p.name)
    click.echo(str(dest))


try:  # shell completion leaves, when scitex-dev is installed
    from scitex_dev._cli._completion import attach_shell_completion
except ImportError:  # pragma: no cover - scitex-dev is optional at runtime
    pass
else:
    attach_shell_completion(main, prog_name="scitex-cv")


if __name__ == "__main__":  # pragma: no cover
    main()

# EOF
