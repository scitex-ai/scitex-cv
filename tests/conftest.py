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


@pytest.fixture
def film_browser():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as session:
        executable = os.environ.get("CHROMIUM_EXECUTABLE")
        if not executable and Path("/opt/browser/chrome").is_file():
            executable = "/opt/browser/chrome"
        if not executable and not Path(session.chromium.executable_path).is_file():
            executable = which("chromium") or which("google-chrome")
        if not Path(executable or session.chromium.executable_path).is_file():
            pytest.skip("Chromium is unavailable for the film browser tests.")
        with session.chromium.launch(executable_path=executable) as chromium:
            yield chromium
