"""Exercise the hosted video response through Django's ASGI handler."""

import asyncio
import os
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import pytest


class DemoProjects:
    def list_projects(self, request):
        return [SimpleNamespace(id="demo", name="Demo")]


class DemoStorage:
    def __init__(self, root):
        self.root = root

    def project_path(self, project_id, request):
        return self.root

    def can_write(self, project_id, request):
        return True


def demo_user(request):
    return SimpleNamespace(is_authenticated=True, get_username=lambda: "Reviewer")


@pytest.fixture
def hosted_project(tmp_path):
    django = pytest.importorskip("django")
    pytest.importorskip("scitex_sdk.files_below")
    from django.apps import apps
    from django.conf import settings
    from django.test.utils import override_settings

    if not settings.configured:
        settings.configure(SECRET_KEY="test-only")
    if not apps.ready:
        django.setup()
    with override_settings(
        SCITEX_PROJECT_PROVIDER=f"{__name__}.DemoProjects",
        SCITEX_PROJECT_STORAGE=DemoStorage(tmp_path),
        SCITEX_API_AUTHENTICATOR=demo_user,
        STATIC_URL="/static/",
        USE_I18N=False,
    ):
        yield tmp_path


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
    assert (
        b'<option value="take &quot;&amp;.mp4">take &quot;&amp;.mp4</option>'
        in response.content
    )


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
    observed = (b'data-scan-truncated="yes"' in content, b"late.mp4" in content)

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


@lru_cache(maxsize=1)
def _daphne_handler():
    """Mount the production views against a temporary project in Daphne."""
    from types import ModuleType

    from django.conf import settings
    from django.core.asgi import get_asgi_application
    from django.urls import include, path
    from django.views.static import serve

    from scitex_cv._film._note_page import ASSETS

    urls = ModuleType("film_test_urls")
    settings.configure(
        SECRET_KEY="test-only",
        ROOT_URLCONF=urls,
        STATIC_URL="/static/",
        ALLOWED_HOSTS=["127.0.0.1"],
        USE_I18N=False,
        SCITEX_PROJECT_PROVIDER=f"{__name__}.DemoProjects",
        SCITEX_PROJECT_STORAGE=DemoStorage(Path(os.environ["CV_BROWSER_TEST_PROJECT"])),
        SCITEX_API_AUTHENTICATOR=demo_user,
    )
    application = get_asgi_application()
    urls.urlpatterns = [
        path("", include("scitex_cv._django.urls")),
        path("static/scitex_cv/<path:path>", serve, {"document_root": ASSETS}),
    ]
    return application


async def daphne_application(scope, receive, send):
    await _daphne_handler()(scope, receive, send)


@pytest.fixture
def daphne_project(tmp_path):
    from shutil import which
    from socket import socket
    from subprocess import Popen, TimeoutExpired
    from time import monotonic, sleep
    from urllib.request import urlopen

    import scitex_cv

    pytest.importorskip("django")
    pytest.importorskip("scitex_sdk.files_below")
    daphne = which("daphne")
    if not daphne or os.name != "posix":
        pytest.skip(
            "Daphne with file descriptor support is needed for hosted playback."
        )
    env = {
        **os.environ,
        "CV_BROWSER_TEST_PROJECT": str(tmp_path),
        "PYTHONPATH": os.pathsep.join(
            filter(
                None,
                [
                    str(Path(scitex_cv.__file__).resolve().parents[1]),
                    os.environ.get("PYTHONPATH"),
                ],
            )
        ),
    }
    directory = Path(__file__).resolve().parent
    with socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
        descriptor = listener.fileno()
        process = Popen(
            [
                daphne,
                "--fd",
                str(descriptor),
                f"{Path(__file__).stem}:daphne_application",
            ],
            cwd=directory,
            env=env,
            pass_fds=(descriptor,),
        )
    try:
        deadline = monotonic() + 10
        while monotonic() < deadline and process.poll() is None:
            try:
                with urlopen(origin + "/?project=demo", timeout=0.5):
                    break
            except OSError:
                sleep(0.05)
        else:
            pytest.fail("Daphne did not start the hosted film notes app.")
        yield origin, tmp_path
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except TimeoutExpired:
            process.kill()
            process.wait()


def create_test_film(film, rate):
    from scitex_cv._film._media import ffmpeg

    ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=320x180:rate=10:duration=8",
        "-threads",
        "1",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-b:v",
        rate,
        "-minrate",
        rate,
        "-maxrate",
        rate,
        "-bufsize",
        "1M",
        "-x264-params",
        "nal-hrd=cbr",
        "-pix_fmt",
        "yuv420p",
        film,
    )


def hosted_playback(browser, url, width, height):
    tab = browser.new_page(
        viewport={"width": width, "height": height},
        is_mobile=width == 390,
        has_touch=width == 390,
    )
    try:
        with tab.expect_response(lambda response: "/video/?" in response.url) as first:
            tab.goto(url)
        response = first.value
        tab.locator("#play").click()
        player = tab.locator("video")
        tab.wait_for_function("document.querySelector('video').currentTime > 0.15")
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


@pytest.mark.parametrize(("rate", "megabytes"), [("5M", 5), ("7M", 7)])
def test_daphne_player_can_seek_and_finish_large_film(
    daphne_project, film_browser, rate, megabytes
):
    # Arrange
    origin, folder = daphne_project
    film = folder / "sample.mp4"
    create_test_film(film, rate)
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
    assert observed == (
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
    )
