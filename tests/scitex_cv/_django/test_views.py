"""Exercise the hosted video response through Django's ASGI handler."""

import asyncio
from pathlib import Path

import pytest


def process_bytes_read():
    io_stats = Path("/proc/self/io")
    return int(io_stats.read_text().splitlines()[0].split()[1])


@pytest.mark.skipif(
    not Path("/proc/self/io").is_file(), reason="Requires Linux procfs."
)
def test_asgi_starts_sending_before_reading_the_entire_range(hosted_project):
    # Arrange
    from django.core.handlers.asgi import ASGIHandler
    from django.test import AsyncRequestFactory

    from scitex_cv._django.views import video

    size = 64 * 1024 * 1024
    with (hosted_project / "big.mp4").open("wb") as film:
        film.write(b"video")
        film.truncate(size)
    request = AsyncRequestFactory().get(
        "/video/?project=demo&film=big.mp4", headers={"Range": "bytes=0-"}
    )
    handler = ASGIHandler()
    before_request = process_bytes_read()

    # Act
    response = video(request)
    read_before_body = None
    body_bytes = 0

    async def send(message):
        nonlocal read_before_body, body_bytes
        body = message.get("body", b"")
        if body and not body_bytes:
            read_before_body = process_bytes_read() - before_request
        body_bytes += len(body)

    try:
        asyncio.run(handler.send_response(response, send))
    finally:
        response.close()
    print(
        f"First ASGI body after {read_before_body} bytes read; sent {body_bytes} bytes."
    )
    observed = (
        response.status_code,
        response["Content-Range"],
        body_bytes,
        read_before_body is not None and 0 < read_before_body < 1024 * 1024,
    )

    # Assert
    assert observed == (206, f"bytes 0-4194303/{size}", 4194304, True)


def test_hosted_picker_escapes_film_names(hosted_project):
    # Arrange
    from django.test import RequestFactory

    from scitex_cv._django.views import index

    (hosted_project / 'take "&.mp4').touch()
    request = RequestFactory().get("/?project=demo")

    # Act
    response = index(request)

    # Assert
    assert b"<strong>take &quot;&amp;</strong>" in response.content


def test_hosted_picker_discloses_when_search_hits_its_limit(hosted_project):
    # Arrange
    from django.test import RequestFactory

    from scitex_cv._django.views import index

    media = hosted_project / "media"
    media.mkdir()
    (media / "late.mp4").touch()
    for number in range(20_000):
        (hosted_project / f"{number}.txt").touch()
    request = RequestFactory().get("/?project=demo")

    # Act
    content = index(request).content
    observed = (b'data-word="scanTruncated"' in content, b"late.mp4" in content)

    # Assert
    assert observed == (True, False)


def test_wsgi_video_uses_regular_streaming_iterator(hosted_project):
    # Arrange
    from django.test import RequestFactory

    from scitex_cv._django.views import video

    (hosted_project / "film.mp4").write_bytes(b"0123456789")
    request = RequestFactory().get(
        "/video/?project=demo&film=film.mp4", headers={"Range": "bytes=2-5"}
    )

    # Act
    response = video(request)
    try:
        observed = (
            response.status_code,
            response.is_async,
            response["Content-Range"],
            b"".join(response),
        )
    finally:
        response.close()

    # Assert
    assert observed == (206, False, "bytes 2-5/10", b"2345")


def hosted_playback(browser, url, width, height):
    tab = browser.new_page(
        viewport={"width": width, "height": height},
        is_mobile=width == 390,
        has_touch=width == 390,
    )
    tab.set_default_timeout(8_000)
    try:
        with tab.expect_response(lambda response: "/video/?" in response.url) as first:
            tab.goto(url)
        response = first.value
        tab.locator("#play").click()
        player = tab.locator("video")
        tab.wait_for_function("""() => {
            const film = document.querySelector('video');
            if (film.error) throw Error(film.error.message || "Video decoding failed");
            return film.currentTime > 0.15;
        }""")
        duration = player.evaluate("film => film.duration")
        positions = []
        for second in (duration / 2, duration - 1.05):
            player.evaluate(
                "(film, t) => { film.pause(); film.currentTime = t; }", second
            )
            tab.wait_for_function(
                """t => {
                    const film = document.querySelector('video');
                    return !film.seeking && film.readyState >= 2 &&
                        Math.abs(film.currentTime - t) < 0.05;
                }""",
                arg=second,
            )
            positions.append(player.evaluate("film => film.currentTime"))
        tab.locator("#play").click()
        tab.wait_for_function("document.querySelector('video').ended")
        return (
            response.request.header_value("range"),
            response.status,
            response.header_value("content-range"),
            response.header_value("content-length"),
            response.header_value("accept-ranges"),
            *positions,
            player.evaluate("film => film.currentTime"),
        )
    finally:
        tab.close()


def read_hosted_range(url, requested):
    from urllib.request import Request, urlopen

    with urlopen(Request(url, headers={"Range": requested}), timeout=10) as response:
        return (
            response.status,
            response.headers["Content-Range"],
            response.headers["Content-Length"],
            response.headers["Accept-Ranges"],
            response.read(),
        )


@pytest.mark.parametrize("megabytes", [5, 7])
def test_daphne_player_can_seek_and_finish_large_film(
    daphne_project, film_browser, film_browser_codecs, create_browser_film, megabytes
):
    # Arrange
    origin, folder = daphne_project
    film = create_browser_film(folder / "sample.mp4", 8, megabytes=megabytes)
    data = film.read_bytes()
    size = len(data)
    limit = 4 * 1024 * 1024
    query = "?project=demo&film=sample.mp4"

    # Act
    playback = [
        hosted_playback(film_browser, origin + "/" + query, width, height)
        for width, height in [(390, 844), (1280, 800)]
    ]
    url = origin + "/video/" + query
    end_start = size - 1000
    ranges = [
        read_hosted_range(url, requested)
        for requested in (
            "bytes=0-",
            f"bytes={limit}-",
            f"bytes={end_start}-{size - 1}",
        )
    ]
    observed = (round(size / 1_000_000), playback, ranges)

    # Assert
    assert (bool(film_browser_codecs["av1"]), observed) == (
        True,
        (
            megabytes,
            [
                (
                    "bytes=0-",
                    206,
                    f"bytes 0-{limit - 1}/{size}",
                    str(limit),
                    "bytes",
                    4.0,
                    pytest.approx(6.95, abs=0.05),
                    pytest.approx(8.0, abs=0.05),
                )
            ]
            * 2,
            [
                (206, f"bytes 0-{limit - 1}/{size}", str(limit), "bytes", data[:limit]),
                (
                    206,
                    f"bytes {limit}-{size - 1}/{size}",
                    str(size - limit),
                    "bytes",
                    data[limit:],
                ),
                (
                    206,
                    f"bytes {end_start}-{size - 1}/{size}",
                    "1000",
                    "bytes",
                    data[end_start:],
                ),
            ],
        ),
    )


def test_daphne_player_can_seek_and_finish_h264_when_supported(
    daphne_project, h264_film_browser, create_browser_film
):
    # Arrange
    origin, folder = daphne_project
    film = create_browser_film(folder / "sample.mp4", 8, codec="h264", megabytes=5)
    size = film.stat().st_size
    limit = 4 * 1024 * 1024

    # Act
    playback = hosted_playback(
        h264_film_browser, origin + "/?project=demo&film=sample.mp4", 390, 844
    )

    # Assert
    assert playback == (
        "bytes=0-",
        206,
        f"bytes 0-{limit - 1}/{size}",
        str(limit),
        "bytes",
        4.0,
        pytest.approx(6.95, abs=0.05),
        pytest.approx(8.0, abs=0.05),
    )


@pytest.fixture
def hosted_memo_edit(hosted_project):
    from django.test import RequestFactory

    from scitex_cv._django.views import notes
    from scitex_cv._film._notes import film_version, write_records

    film = hosted_project / "review.mp4"
    film.write_bytes(b"review film")
    version = film_version(film)
    memo = {"t_start": 1, "t_end": 1, "text": "Check this", "state": "open"}

    def edit(author, changes, *, previous_state="open"):
        record = {
            **memo,
            **author,
            "state": previous_state,
            "id": "memo",
            "rev": 1,
            "version": version,
        }
        write_records(film.with_suffix(".notes.json"), [record])
        request = RequestFactory().post(
            "/notes/?project=demo&film=review.mp4",
            {"id": "memo", "rev": 1, "version": version, "note": {**memo, **changes}},
            content_type="application/json",
        )
        request._dont_enforce_csrf_checks = True
        return notes(request)

    return edit


@pytest.mark.parametrize(
    ("author", "changes"),
    [
        ({"by": "Other reviewer"}, {"text": "Changed"}),
        ({"by": "Other reviewer"}, {"t_start": 2, "t_end": 2}),
        ({"by": "Other reviewer"}, {"box": [0.2, 0.2, 0.4, 0.4]}),
        ({}, {"text": "Changed"}),
        ({"by": ""}, {"text": "Changed"}),
    ],
)
def test_hosted_refuses_changes_to_another_authors_memo(
    hosted_memo_edit, author, changes
):
    # Arrange
    import json

    # Act
    response = hosted_memo_edit(author, {**changes, "by": "Other reviewer"})

    # Assert
    assert (response.status_code, json.loads(response.content)) == (
        403,
        {"error": "Only the memo's author can change its text, time or pin."},
    )


def test_hosted_author_can_change_memo_content(hosted_memo_edit):
    # Arrange
    import json

    changes = {
        "text": "Revised memo",
        "t_start": 2,
        "t_end": 3,
        "box": [0.2, 0.2, 0.4, 0.4],
    }

    # Act
    response = hosted_memo_edit({"by": "Reviewer"}, changes)
    saved = json.loads(response.content)["notes"][0]

    # Assert
    assert (response.status_code, {field: saved[field] for field in changes}) == (
        200,
        changes,
    )


@pytest.mark.parametrize("author", [{"by": "Reviewer"}, {"by": "Other reviewer"}, {}])
@pytest.mark.parametrize(("before", "after"), [("open", "done"), ("done", "open")])
def test_hosted_writer_can_change_only_the_state_of_any_memo(
    hosted_memo_edit, author, before, after
):
    # Arrange
    import json

    # Act
    response = hosted_memo_edit(author, {"state": after}, previous_state=before)
    saved = json.loads(response.content)["notes"][0]

    # Assert
    assert (response.status_code, saved["state"], saved.get("by"), saved["text"]) == (
        200,
        after,
        author.get("by"),
        "Check this",
    )


def test_hosted_refuses_an_overlong_memo_with_the_count(hosted_memo_edit):
    # Arrange
    import json

    # Act
    response = hosted_memo_edit({"by": "Reviewer"}, {"text": "字" * 8001})

    # Assert
    assert (response.status_code, json.loads(response.content)) == (
        400,
        {
            "error": "Memo not saved: 8001 of 8000 allowed characters. "
            "Shorten it to 8000 characters or split it into separate memos."
        },
    )
