"""Check that every film memo can be reached by touch on a narrow screen."""

import os
import re
from pathlib import Path
from threading import Thread

import pytest


@pytest.fixture
def browser():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as session:
        executable = os.environ.get("CHROMIUM_EXECUTABLE")
        if not executable and Path("/opt/browser/chrome").is_file():
            executable = "/opt/browser/chrome"
        if not Path(executable or session.chromium.executable_path).is_file():
            pytest.skip("Chromium is unavailable for the film memo touch test.")
        with session.chromium.launch(executable_path=executable) as chromium:
            yield chromium


@pytest.fixture(scope="module")
def film(tmp_path_factory):
    from scitex_cv._film._media import ffmpeg

    video = tmp_path_factory.mktemp("marker-video") / "film.mp4"
    ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=160x90:rate=5:duration=70",
        "-threads",
        "1",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        video,
    )
    return video


@pytest.mark.parametrize(
    ("times", "groups"),
    [
        ([20, 20], False),
        ([20, 20.2, 20.4, 20.6, 20.8], False),
        ([index * 2 + 1 for index in range(30)], True),
        ([0, 0, 69.9, 70, 70], False),
    ],
)
def test_all_memos_are_reachable_from_one_marker_row(
    browser, film, tmp_path, times, groups
):
    # Arrange
    from shutil import copyfile

    from scitex_cv._film._note_server import FilmNotesServer
    from scitex_cv._film._notes import change_record, film_version

    video = tmp_path / "film.mp4"
    copyfile(film, video)
    version = film_version(video)
    for index, time in enumerate(times, start=1):
        change_record(
            video,
            {
                "id": f"memo-{index:02d}",
                "rev": 0,
                "version": version,
                "note": {
                    "t_start": time,
                    "t_end": time,
                    "text": f"Example {index}",
                    "state": "open",
                },
            },
            by="Reviewer",
        )

    # Act
    with FilmNotesServer(video, author="Reviewer") as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            tab = browser.new_page(
                viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
            )
            tab.goto(server.origin)
            markers = tab.locator("#markers button")
            markers.first.wait_for()
            buttons = markers.all()
            boxes = [button.bounding_box() for button in buttons]
            memo_in_view, two_notes_in_view = tab.evaluate("""() => [
                document.querySelector('#note').getBoundingClientRect().bottom < innerHeight,
                document.querySelector('#notes li:nth-child(2)').getBoundingClientRect().bottom < innerHeight
            ]""")
            chosen = []
            seek_times = []
            for button in buttons:
                count = re.match(r"(\d+) memos", button.inner_text())
                for _ in range(int(count[1]) if count else 1):
                    button.tap(timeout=1500)
                    chosen.append(
                        tab.locator("#notes [aria-current] .words").inner_text()
                    )
                    seek_times.append(
                        tab.locator("video").evaluate("film => film.currentTime")
                    )
            observed = (
                chosen,
                seek_times,
                len({box["y"] for box in boxes}),
                all(box["x"] >= 0 and box["x"] + box["width"] <= 390 for box in boxes),
                all(
                    right["x"] >= left["x"] + left["width"]
                    for left, right in zip(boxes, boxes[1:])
                ),
                memo_in_view and two_notes_in_view,
                len(buttons) < len(times),
            )
        finally:
            server.shutdown()
            worker.join()

    # Assert
    assert observed == (
        [f"Example {index}" for index in range(1, len(times) + 1)],
        pytest.approx(times, abs=0.05),
        1,
        True,
        True,
        True,
        groups,
    )
