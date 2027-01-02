"""Command-line entry points for reviewing films and handing off notes."""

import webbrowser
from pathlib import Path

import click

_FILM = click.Path(exists=True, dir_okay=False, path_type=Path)


@click.command()
@click.argument("film", type=_FILM)
@click.option(
    "--port",
    type=click.IntRange(0, 65535),
    default=0,
    help="Loopback port. 0 chooses a free port.",
)
@click.option("--by", "author", default="", help="Name to use for notes.")
@click.option(
    "--lang", type=click.Choice(["en", "ja"]), default="en", show_default=True
)
@click.option(
    "--no-browser",
    is_flag=True,
    help="Print the local address without opening a browser.",
)
def annotate(film, port, author, lang, no_browser):
    """Open a film and save notes beside it.

    \b
    Example:
      $ scitex-cv annotate review.mp4 --lang ja
    """
    from .._film._note_server import FilmNotesServer

    try:
        with FilmNotesServer(film, port=port, author=author, language=lang) as server:
            click.echo(server.origin + "/")
            if not no_browser:
                webbrowser.open(server.origin + "/", new=2)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc


@click.command("export-notes")
@click.argument("film", type=_FILM)
@click.argument("output_dir", type=click.Path(file_okay=False, path_type=Path))
@click.option("--dry-run", is_flag=True, help="Check the notes without writing files.")
@click.option(
    "-y", "--yes", is_flag=True, help="Allow reuse of an existing empty directory."
)
def export_notes(film, output_dir, dry_run, yes):
    """Write an agent handoff with notes and pinned film stills.

    \b
    Example:
      $ scitex-cv export-notes review.mp4 review-notes
    """
    from .. import export_film_notes
    from .._film._note_export import exportable_records

    try:
        if dry_run:
            records = exportable_records(film)
            click.echo(f"{len(records['notes'])} notes to export to {output_dir}")
            return
        export_film_notes(film, output_dir, allow_empty_dir=yes)
        click.echo(output_dir / "notes.json")
    except (OSError, RuntimeError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
