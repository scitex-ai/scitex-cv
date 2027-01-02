"""Real file, HTTP and FFmpeg checks for the film review workflow."""

import json
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from click.testing import CliRunner
from PIL import Image

from scitex_cv._cli import main
from scitex_cv._film._media import ffmpeg
from scitex_cv._film._note_server import FilmNotesServer
from scitex_cv._film._notes import (
    NoteConflict,
    change_record,
    current_records,
    film_version,
    notes_path,
)


def sample(version, key="memo", rev=0):
    return {
        "id": key,
        "rev": rev,
        "version": version,
        "note": {
            "t_start": 0.3,
            "t_end": 0.3,
            "box": [0.35, 0.35, 0.65, 0.65],
            "text": "凡例を確認",
            "by": "Reviewer",
            "state": "open",
        },
    }


@pytest.fixture
def local_review(tmp_path):
    film = tmp_path / "sample.mp4"
    film.write_bytes(b"0123456789")
    with FilmNotesServer(film) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield film, server
        finally:
            server.shutdown()
            worker.join()


def test_notes_survive_replacing_the_film(tmp_path):
    # Arrange
    film = tmp_path / "sample.mp4"
    film.write_bytes(b"version one")
    version = film_version(film)
    change_record(film, sample(version))

    # Act
    film.write_bytes(b"version two")
    new_version = film_version(film)
    current = current_records(film, new_version)
    previous = current_records(film, version)

    # Assert
    assert (current["older"], current["notes"], previous["notes"][0]["text"]) == (
        1,
        [],
        "凡例を確認",
    )


def test_stale_edit_cannot_replace_a_saved_note(tmp_path):
    # Arrange
    film = tmp_path / "sample.mp4"
    film.write_bytes(b"film")
    change = sample(film_version(film))
    change_record(film, change)

    # Act
    different = {**change, "note": {**change["note"], "text": "New text"}}
    repeat = partial(change_record, film, different, by="Reviewer")

    # Assert
    with pytest.raises(NoteConflict, match="edited this note"):
        repeat()


def test_parallel_writers_preserve_each_note(tmp_path):
    # Arrange
    film = tmp_path / "sample.mp4"
    film.write_bytes(b"film")
    version = film_version(film)
    changes = [sample(version, key=str(index)) for index in range(8)]

    # Act
    with ThreadPoolExecutor(max_workers=4) as workers:
        list(workers.map(lambda change: change_record(film, change), changes))

    # Assert
    assert [note["id"] for note in current_records(film, version)["notes"]] == list(
        "01234567"
    )


def test_retrying_the_same_save_does_not_duplicate_a_note(tmp_path):
    # Arrange
    film = tmp_path / "sample.mp4"
    film.write_bytes(b"film")
    change = sample(film_version(film))
    first = change_record(film, change)

    # Act
    repeat = change_record(film, change)

    # Assert
    assert repeat == first


def test_local_api_persists_a_note_beside_the_film(local_review):
    # Arrange
    film, server = local_review
    version = film_version(film)
    req = Request(
        server.origin + "/notes",
        data=json.dumps(sample(version)).encode(),
        headers={"Content-Type": "application/json", "Origin": server.origin},
    )

    # Act
    with urlopen(req, timeout=3) as response:
        saved = json.load(response)
    disk = json.loads(notes_path(film).read_text(encoding="utf-8"))

    # Assert
    assert (
        disk
        == saved["notes"]
        == [{**sample(version)["note"], "id": "memo", "rev": 1, "version": version}]
    )


def test_notes_post_requires_the_review_page_origin(local_review):
    # Arrange
    film, server = local_review
    req = Request(
        server.origin + "/notes",
        data=json.dumps(sample(film_version(film))).encode(),
        headers={
            "Content-Type": "application/json",
            "Origin": "https://example.invalid",
        },
    )

    # Act
    request_note = partial(urlopen, req, timeout=3)

    # Assert
    with pytest.raises(HTTPError, match="403"):
        request_note()


def test_local_video_allows_byte_range_seeks(local_review):
    # Arrange
    _, server = local_review
    req = Request(server.origin + "/video", headers={"Range": "bytes=4-7"})

    # Act
    with urlopen(req, timeout=3) as response:
        result = response.status, response.headers["Content-Range"], response.read()

    # Assert
    assert result == (206, "bytes 4-7/10", b"4567")


def test_cli_exports_agent_notes_and_a_marked_still(tmp_path):
    # Arrange
    film = tmp_path / "sample.mp4"
    ffmpeg("-f", "lavfi", "-i", "color=blue:s=160x120:d=1", "-c:v", "libx264", film)
    change_record(film, sample(film_version(film)))
    bundle = tmp_path / "handoff"

    # Act
    result = CliRunner().invoke(
        main, ["export-notes", str(film), str(bundle)], catch_exceptions=False
    )
    manifest = json.loads((bundle / "notes.json").read_text(encoding="utf-8"))
    with Image.open(bundle / manifest[0]["still"]) as still:
        colors = set(still.getdata())

    # Assert
    assert (
        result.exit_code,
        manifest[0]["t_start"],
        manifest[0]["text"],
        (224, 89, 42) in colors,
    ) == (0, 0.3, "凡例を確認", True)
