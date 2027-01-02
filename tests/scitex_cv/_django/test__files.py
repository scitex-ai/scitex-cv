"""Exercise folder replacement while a hosted film is being opened or used."""

import hashlib
import json
import os
import stat

import pytest


@pytest.fixture
def workspace(tmp_path):
    pytest.importorskip("scitex_sdk.files_below")
    pytest.importorskip("django")
    project = tmp_path / "project"
    folder = project / "media"
    outside = tmp_path / "outside"
    folder.mkdir(parents=True)
    outside.mkdir()
    (folder / "film.mp4").write_bytes(b"inside film")
    (outside / "film.mp4").write_bytes(b"outside film")
    return project, folder, outside


def replace_folder(folder, outside):
    saved = folder.with_name("original")
    folder.rename(saved)
    folder.symlink_to(outside, target_is_directory=True)
    return saved


@pytest.mark.parametrize("operation", ["read", "write"])
def test_hosted_open_refuses_folder_swapped_after_path_check(workspace, operation):
    # Arrange
    from scitex_sdk.host import AccessError, ProjectAccess

    from scitex_cv._django._files import open_project_film

    project, folder, outside = workspace
    access = ProjectAccess("project", "Project", project, can_write=True)
    checked = access.path("media/film.mp4")
    operations = {
        "read": lambda film: film.source.read(),
        "write": lambda film: film.change({}, by="Reviewer", before_write=None),
    }

    # Act
    replace_folder(folder, outside)

    # Assert
    with pytest.raises(AccessError):
        with open_project_film(
            access.root, checked.relative_to(project).as_posix()
        ) as film:
            operations[operation](film)


def test_hosted_video_stream_uses_handle_after_folder_swap(workspace):
    # Arrange
    from scitex_cv._django._files import open_project_film
    from scitex_cv._django.views import _VideoChunks

    project, folder, outside = workspace
    with open_project_film(project, "media/film.mp4") as film:
        chunks = _VideoChunks(film.source, 1, 6)

    # Act
    try:
        replace_folder(folder, outside)
        body = b"".join(chunks)
    finally:
        chunks.close()

    # Assert
    assert body == b"nside"


def test_hosted_notes_write_stays_in_open_folder_after_admission(workspace):
    # Arrange
    from scitex_cv._django._files import open_project_film

    project, folder, outside = workspace
    outside_notes = outside / "film.notes.json"
    outside_notes.write_text("[]\n", encoding="utf-8")
    version = hashlib.sha256(b"inside film").hexdigest()
    change = {
        "id": "memo",
        "rev": 0,
        "version": version,
        "note": {"t_start": 1, "t_end": 1, "text": "Example memo", "state": "open"},
    }

    # Act
    with open_project_film(project, "media/film.mp4") as film:
        result = film.change(
            change,
            by="Reviewer",
            before_write=lambda size: replace_folder(folder, outside),
        )
    original = project / "original" / "film.notes.json"
    observed = (json.loads(outside_notes.read_text()), json.loads(original.read_text()))

    # Assert
    assert observed == ([], result["notes"])


def test_project_film_list_includes_nested_files_and_skips_links(workspace):
    # Arrange
    from scitex_cv._django._files import project_films

    project, _, outside = workspace
    (project / "opening.MP4").touch()
    (project / "audio.wav").touch()
    (project / "linked.mp4").symlink_to(outside / "film.mp4")
    (project / "linked").symlink_to(outside, target_is_directory=True)

    # Act
    films = project_films(project)

    # Assert
    assert films == (["media/film.mp4", "opening.MP4"], False)


def test_project_film_list_skips_hidden_folders_and_node_modules(workspace):
    # Arrange
    from scitex_cv._django._files import project_films

    project, folder, _ = workspace
    for ignored in (project / ".git", folder / ".cache", folder / "node_modules"):
        ignored.mkdir()
        (ignored / "hidden.mp4").touch()

    # Act
    films = project_films(project)

    # Assert
    assert films == (["media/film.mp4"], False)


def test_hosted_save_applies_project_permissions_to_legacy_sidecar(workspace):
    # Arrange
    from scitex_cv._django._files import open_project_film

    project, folder, _ = workspace
    sidecar = folder / "film.notes.json"
    sidecar.write_text("[]", encoding="utf-8")
    sidecar.chmod(0o600)
    change = {
        "id": "memo",
        "rev": 0,
        "version": hashlib.sha256(b"inside film").hexdigest(),
        "note": {"t_start": 1, "t_end": 1, "text": "Example memo", "state": "open"},
    }

    # Act
    prior_umask = os.umask(0o027)
    try:
        with open_project_film(project, "media/film.mp4") as film:
            film.change(change, by="Reviewer", before_write=None)
    finally:
        os.umask(prior_umask)

    # Assert
    assert stat.S_IMODE(sidecar.stat().st_mode) == 0o640
