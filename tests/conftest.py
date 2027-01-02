"""Pytest fixtures and rootdir marker for this package.

The conftest.py at tests/ is the canonical SciTeX
convention (audit-project PS208) — it pins the pytest
rootdir and gives downstream fixtures a home.

Coverage of child Python processes is set in pyproject.toml (coverage's own
``patch = ["subprocess"]``). Nothing here writes into site-packages or changes
the COVERAGE_* variables.
"""

import os
from pathlib import Path
from shutil import which

import pytest

_film_browser_reports = set()


def pytest_terminal_summary(terminalreporter):
    for report in sorted(_film_browser_reports):
        terminalreporter.write_line(report)


@pytest.fixture
def _film_browser_and_codecs():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as session:
        executable = os.environ.get("CHROMIUM_EXECUTABLE")
        if not executable:
            executable = next(
                (
                    path
                    for path in (
                        "/opt/browser/chrome",
                        session.chromium.executable_path,
                    )
                    if Path(path).is_file()
                ),
                None,
            )
        executable = executable or which("chromium") or which("google-chrome")
        if not executable or not Path(executable).is_file():
            pytest.skip("Chromium is unavailable for the film browser tests.")
        with session.chromium.launch(executable_path=executable) as browser:
            tab = browser.new_page()
            try:
                codecs = tab.evaluate("""() => {
                    const media = document.createElement('video');
                    return {
                        av1: media.canPlayType('video/mp4; codecs="av01.0.00M.08"'),
                        h264: media.canPlayType('video/mp4; codecs="avc1.64001F"'),
                    };
                }""")
            finally:
                tab.close()
            _film_browser_reports.add(
                f"Film browser: {executable} ({browser.version}); canPlayType: {codecs}"
            )
            yield browser, codecs


@pytest.fixture
def film_browser(_film_browser_and_codecs):
    browser, _ = _film_browser_and_codecs
    return browser


@pytest.fixture
def film_browser_codecs(_film_browser_and_codecs):
    _, codecs = _film_browser_and_codecs
    return codecs


@pytest.fixture
def h264_film_browser(film_browser, film_browser_codecs):
    if not film_browser_codecs["h264"]:
        pytest.skip(
            "The selected Chromium cannot play H.264 in MP4 (canPlayType is empty)."
        )
    return film_browser


@pytest.fixture(scope="session")
def create_browser_film():
    """Generate a small MP4 using an open codec unless H.264 is under test."""
    from scitex_cv._film._media import ffmpeg

    def create(path, duration, *, codec="av1", megabytes=0):
        encoders = {
            "av1": ("libaom-av1", "-cpu-used", "8", "-crf", "40"),
            "h264": ("libx264", "-preset", "ultrafast", "-profile:v", "high"),
        }
        # With a reserved moov, the actual video lies past the first Range response.
        reservation = ("-moov_size", str(megabytes * 1_000_000)) if megabytes else ()
        ffmpeg(
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size=160x90:rate=5:duration={duration}",
            "-threads",
            "1",
            "-c:v",
            *encoders[codec],
            "-pix_fmt",
            "yuv420p",
            *reservation,
            path,
        )
        return path

    return create
