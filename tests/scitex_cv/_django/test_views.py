"""Exercise the hosted video response through Django's ASGI handler."""

import asyncio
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
