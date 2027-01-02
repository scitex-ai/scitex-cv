"""Check that every film memo can be reached by touch on a narrow screen."""

import re
from threading import Thread

import pytest


@pytest.fixture(scope="module")
def film(tmp_path_factory, create_browser_film):
    video = tmp_path_factory.mktemp("marker-video") / "film.mp4"
    return create_browser_film(video, 70)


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
    film_browser, film, tmp_path, times, groups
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
            tab = film_browser.new_page(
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


@pytest.fixture
def single_memo_server():
    from contextlib import contextmanager

    from scitex_cv._film._note_server import FilmNotesServer
    from scitex_cv._film._notes import change_record, film_version

    @contextmanager
    def review(video):
        change_record(
            video,
            {
                "id": "example",
                "rev": 0,
                "version": film_version(video),
                "note": {
                    "t_start": 3,
                    "t_end": 3,
                    "text": "Review the opening",
                    "state": "open",
                },
            },
            by="Reviewer",
        )
        with FilmNotesServer(video, author="Reviewer") as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                yield server.origin
            finally:
                server.shutdown()
                worker.join()

    return review


def test_unreadable_film_memo_can_be_selected_from_list(
    film_browser, tmp_path, single_memo_server
):
    # Arrange
    video = tmp_path / "unreadable.mp4"
    video.write_bytes(b"An unreadable film.")
    tab = film_browser.new_page()
    tab.set_default_timeout(5_000)

    # Act
    try:
        with single_memo_server(video) as origin:
            tab.goto(origin)
            tab.wait_for_function("document.querySelector('video').error !== null")
            tab.get_by_role("button", name="0:03", exact=True).click()
            observed = (
                tab.locator("#notes [aria-current] .words").inner_text(),
                tab.locator("#markers button").count(),
                tab.locator("#seek").is_disabled(),
            )
    finally:
        tab.close()

    # Assert
    assert observed == ("Review the opening", 0, True)


def test_note_selected_while_loading_seeks_when_length_arrives(
    film_browser, tmp_path, create_browser_film, single_memo_server
):
    # Arrange
    video = create_browser_film(tmp_path / "loading.mp4", 8)
    tab = film_browser.new_page()
    tab.set_default_timeout(5_000)
    media_requests = []
    tab.route("**/video", media_requests.append, times=1)

    # Act
    try:
        with single_memo_server(video) as origin:
            tab.goto(origin, wait_until="domcontentloaded")
            tab.get_by_role("button", name="0:03", exact=True).click()
            while_loading = (
                tab.locator("#notes [aria-current] .words").inner_text(),
                tab.locator("#markers button").count(),
                tab.locator("#seek").is_disabled(),
            )
            media_requests[0].continue_()
            tab.wait_for_function("""() => {
                const film = document.querySelector('video');
                return !film.seeking && film.readyState >= 2 && film.currentTime === 3;
            }""")
            after_loading = (
                tab.locator("#markers button").count(),
                tab.locator("#seek").is_enabled(),
            )
    finally:
        tab.close()

    # Assert
    assert (while_loading, after_loading) == (
        ("Review the opening", 0, True),
        (1, True),
    )


@pytest.mark.parametrize(
    ("language", "near", "over", "saved_message"),
    [
        (
            "en",
            "7999 / 8000 characters",
            "8003 / 8000 characters. Memo not saved. All text is still here. "
            "Remove 3 to save, or split the text into separate memos.",
            "Saved beside the film.",
        ),
        (
            "ja",
            "7999 / 8000 字",
            "8003 / 8000 字. メモは保存されていません。全文が欄に残っています。"
            "3 字減らすか、複数のメモに分けてください。",
            "動画と同じ場所に保存しました。",
        ),
    ],
)
def test_long_memo_paste_is_kept_and_save_is_refused(
    film_browser,
    tmp_path,
    create_browser_film,
    single_memo_server,
    language,
    near,
    over,
    saved_message,
):
    # Arrange
    from scitex_cv._film._notes import current_records, film_version

    video = create_browser_film(tmp_path / "review.mp4", 4)
    tab = film_browser.new_page(viewport={"width": 390, "height": 844})
    tab.set_default_timeout(5_000)
    memo = tab.locator("#note")
    count = tab.locator("#noteLength")
    base = "字" * 7998 + " "
    pasted = base + "🎬" + "end"

    # Act
    try:
        with single_memo_server(video) as origin:
            tab.goto(origin)
            tab.locator("#notes li").first.wait_for()
            tab.wait_for_function("document.querySelector('video').videoWidth > 0")
            tab.locator("#language").select_option(language)
            memo.focus()
            tab.keyboard.insert_text(base)
            near_limit = count.text_content()
            tab.keyboard.insert_text("🎬end")
            length_after_paste = len(memo.input_value())
            tab.locator("#save").click()
            kept = memo.input_value() == pasted
            warning = count.text_content()
            validity = memo.evaluate("field => field.validity.valid")
            memo.fill(base + "🎬")
            tab.locator("#save").click()
            tab.get_by_text(saved_message, exact=True).wait_for()
            records = current_records(video, film_version(video))["notes"]
            saved = [record["text"] for record in records]
    finally:
        tab.close()

    # Assert
    assert (near_limit, length_after_paste, kept, warning, validity, saved) == (
        near,
        8003,
        True,
        over,
        False,
        [base + "🎬", "Review the opening"],
    )
