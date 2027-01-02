"""Paths mounted by the SciTeX SDK host."""

try:
    from django.urls import path
except ImportError as exc:
    raise ImportError("Install scitex-cv[app] with Python 3.10 or newer.") from exc

from . import views

app_name = "scitex_cv_film_notes"
urlpatterns = [
    path("", views.index, name="index"),
    path("video/", views.video, name="video"),
    path("notes/", views.notes, name="notes"),
]
