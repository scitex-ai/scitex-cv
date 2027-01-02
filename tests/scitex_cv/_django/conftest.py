"""Fixtures for exercising the hosted app in Django and Daphne."""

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


class DemoGate:
    def require_storage_write(self, project_id, request, *, incoming_sizes):
        pass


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
        SCITEX_STORAGE_GATE=DemoGate(),
        STATIC_URL="/static/",
        USE_I18N=False,
    ):
        yield tmp_path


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
        MIDDLEWARE=["django.middleware.csrf.CsrfViewMiddleware"],
        USE_I18N=False,
        SCITEX_PROJECT_PROVIDER=f"{__name__}.DemoProjects",
        SCITEX_PROJECT_STORAGE=DemoStorage(Path(os.environ["CV_BROWSER_TEST_PROJECT"])),
        SCITEX_API_AUTHENTICATOR=demo_user,
        SCITEX_STORAGE_GATE=DemoGate(),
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
