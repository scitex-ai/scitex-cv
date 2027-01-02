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


@pytest.mark.parametrize(
    ("author", "status", "remaining"),
    [("Reviewer", 200, []), ("Another reviewer", 403, ["A retained memo"])],
)
def test_hosted_memo_delete_checks_saved_author(
    hosted_project, author, status, remaining
):
    # Arrange
    from django.test import RequestFactory

    from scitex_cv._django.views import notes
    from scitex_cv._film._notes import change_record, film_version, notes_path

    film = hosted_project / "example.mp4"
    film.write_bytes(b"example film")
    version = film_version(film)
    change_record(
        film,
        {
            "id": "example",
            "rev": 0,
            "version": version,
            "note": {
                "t_start": 1,
                "t_end": 1,
                "text": "A retained memo",
                "state": "open",
            },
        },
        by=author,
    )
    request = RequestFactory().post(
        "/notes/?project=demo&film=example.mp4",
        {"id": "example", "rev": 1, "version": version, "note": None, "by": author},
        content_type="application/json",
    )
    request._dont_enforce_csrf_checks = True

    # Act
    response = notes(request)
    saved = json.loads(notes_path(film).read_text(encoding="utf-8"))

    # Assert
    assert (response.status_code, [note["text"] for note in saved]) == (
        status,
        remaining,
    )


@pytest.mark.parametrize(
    "width,height,language,columns",
    [(390, 844, "ja", 1), (1_280, 800, "en", 2)],
)
def test_film_picker_and_memo_delete_in_browser(
    daphne_project,
    film_browser,
    width,
    height,
    language,
    columns,
):
    # Arrange
    from pathlib import Path

    from scitex_cv._film._media import ffmpeg
    from scitex_cv._film._notes import change_record, film_version

    origin, folder = daphne_project
    for name, seconds in [
        ("field_recording_v01_ja", 12),
        ("field_recording_v01_en", 15),
        ("focus_check_v02", 9),
        ("stack_review", 18),
        ("timing_check", 7),
    ]:
        ffmpeg(
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size=160x90:rate=5:duration={seconds}",
            "-threads",
            "1",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            folder / f"{name}.mp4",
        )
    for code, title in [("ja", "野外収録"), ("en", "Field recording")]:
        name = f"field_recording_v01_{code}"
        video = folder / f"{name}.mp4"
        (folder / f"{name}.film.json").write_text(json.dumps({"title": title}))
        for index, (owner, state) in enumerate(
            [("Reviewer", "open"), ("Guest", "done")]
        ):
            change_record(
                video,
                {
                    "id": f"memo-{index}",
                    "rev": 0,
                    "version": film_version(video),
                    "note": {
                        "t_start": index,
                        "t_end": index,
                        "text": f"Note by {owner}",
                        "state": state,
                    },
                },
                by=owner,
            )
    title_lines, delete_label, question = {
        "ja": (
            ["野外収録", "0:12", "未対応メモ 1件"],
            "削除",
            "このメモを削除しますか？",
        ),
        "en": (
            ["Field recording", "0:15", "1 open memo"],
            "Delete",
            "Delete this memo?",
        ),
    }[language]

    # Act
    tab = film_browser.new_page(
        viewport={"width": width, "height": height},
        is_mobile=width == 390,
        has_touch=True,
    )
    tab.set_default_timeout(5_000)
    media_requests = []
    tab.on(
        "request",
        lambda request: (
            media_requests.append(request.url)
            if request.resource_type == "media"
            else None
        ),
    )
    try:
        tab.goto(origin + "/?project=demo")
        tab.locator("#language").select_option(language)
        rows = tab.locator("#filmList .film-choice")
        cards = rows.all()
        rects = [card.bounding_box() for card in cards]
        versions = rows.first.locator(".film-editions a").all_inner_texts()
        first = rows.first.locator(".film-link:visible")
        title_and_details = first.inner_text().splitlines()
        fallback_title = rows.nth(1).locator("strong").inner_text()
        before_open = list(media_requests)
        evidence = os.environ.get("CV_FILM_LIST_SCREENSHOTS")
        if evidence:
            tab.screenshot(path=Path(evidence) / f"film-list-{width}.png")
        other = {"ja": "en", "en": "ja"}[language]
        rows.first.locator(f".film-editions a[lang={other}]").tap()
        tab.wait_for_url(f"**/?project=demo&film=field_recording_v01_{other}.mp4")
        tab.go_back()
        first.tap()
        tab.locator("#notes li").nth(1).wait_for()
        delete = tab.get_by_role("button", name=delete_label, exact=True)
        delete_buttons = delete.count()
        dialogs = []
        actions = iter(["dismiss", "accept"])

        def confirm(dialog):
            dialogs.append(dialog.message)
            getattr(dialog, next(actions))()

        tab.on("dialog", confirm)
        delete.tap()
        notes_after_cancel = tab.locator("#notes .words").all_inner_texts()
        delete.tap()
        tab.locator("#notes li").filter(has_text="Note by Reviewer").wait_for(
            state="detached"
        )
        observed = (
            len(cards),
            len({round(rect["x"]) for rect in rects}),
            min(rect["height"] for rect in rects) >= 48,
            before_open,
            versions,
            title_and_details,
            fallback_title,
            f"field_recording_v01_{language}.mp4" in tab.url,
            delete_buttons,
            dialogs,
            notes_after_cancel,
            tab.locator("#notes .words").all_inner_texts(),
        )
    finally:
        tab.close()

    # Assert
    assert observed == (
        4,
        columns,
        True,
        [],
        ["日本語", "English"],
        title_lines,
        "focus check",
        True,
        1,
        [question] * 2,
        ["Note by Reviewer", "Note by Guest"],
        ["Note by Guest"],
    )
