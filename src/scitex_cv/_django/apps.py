"""Register the embedded SciTeX film notes application."""

try:
    from scitex_sdk import app
except ImportError as exc:
    raise ImportError("Install scitex-cv[app] with Python 3.10 or newer.") from exc


class FilmNotesAppConfig(app.embed.ScitexAppConfig):
    name = "scitex_cv._django"
    label = "scitex_cv_film_notes"
    verbose_name = "Film Notes"
    default = True
