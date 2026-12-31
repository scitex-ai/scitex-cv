"""Command-line entry points for film production and inspection."""

from pathlib import Path

import click

_FILE = click.Path(exists=True, dir_okay=False, path_type=Path)
_FOLDER = click.Path(file_okay=False, path_type=Path)


@click.group()
def film():
    """Build and inspect films from a storyboard.

    \b
    Example:
      $ scitex-cv film build storyboard.json output
    """


@film.command()
@click.argument("manifest", type=_FILE)
@click.argument("output_dir", type=_FOLDER)
@click.option(
    "--dry-run", is_flag=True, help="Validate the manifest without writing files."
)
@click.option("-y", "--yes", is_flag=True, help="Replace existing film output files.")
def build(manifest, output_dir, dry_run, yes):
    """Build a film, subtitles and a review sheet from a JSON manifest.

    \b
    Example:
      $ scitex-cv film build storyboard.json output
    """
    from .. import build_film
    from .._film._story import read_story

    try:
        if dry_run:
            story = read_story(manifest)
            click.echo(f"{len(story.chapters)} chapters ready to render")
            return
        names = ("film.mp4", "film.srt", "chapters.json", "edges.png")
        if not yes and any((output_dir / name).exists() for name in names):
            raise click.ClickException(
                "Use --yes to replace existing film output files."
            )
        click.echo(build_film(manifest, output_dir))
    except (OSError, RuntimeError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc


@film.command()
@click.argument("manifest", type=_FILE)
@click.argument("output_dir", type=_FOLDER)
def preview(manifest, output_dir):
    """Render preview images from a JSON film manifest.

    \b
    Example:
      $ scitex-cv film preview storyboard.json preview
    """
    from .. import film_stills

    try:
        for path in film_stills(manifest, output_dir):
            click.echo(path)
    except (OSError, RuntimeError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc


@film.command("check")
@click.argument("path", type=_FILE)
@click.option("--logo", type=_FILE, help="Check the supplied logo on scene frames.")
def check_film(path, logo):
    """Check a film's chapters, visual layout and audio.

    \b
    Example:
      $ scitex-cv film check output/film.mp4
    """
    from .. import inspect_film

    try:
        findings = inspect_film(path, logo=logo)
    except (OSError, RuntimeError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    if findings:
        raise click.ClickException("\n".join(findings))
    click.echo("Film checks passed")
