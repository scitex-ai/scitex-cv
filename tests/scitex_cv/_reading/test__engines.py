#!/usr/bin/env python3
"""Engine selection: deterministic default, entry-point plug-ins, auto fallback.

The plug-in is registered for real: a throwaway distribution (``*.dist-info``
with ``entry_points.txt``) is put on ``sys.path`` so ``importlib.metadata``
discovers it exactly as it would an installed package. No mocks.
"""

import importlib
import shutil
import sys

import pytest

from scitex_cv._reading._engines import (
    ENTRY_POINT_GROUP,
    list_ocr_engines,
    select_ocr_engine,
)
from scitex_cv._reading._tesseract import tesseract_languages

needs_tesseract = pytest.mark.skipif(
    not {"jpn", "eng"} <= set(tesseract_languages()),
    reason="tesseract with jpn+eng data is not installed",
)

ENGINE_SOURCE = """
from scitex_cv import OcrEngine, TextReading


class AgenticTestEngine(OcrEngine):
    name = "test-agentic"
    version = "0.0.1"
    kind = "agentic"

    def recognize(self, image, *, lang=None, single_line=False, charset=None):
        return TextReading(text="agent says hello", confidence=97.0)


class UnconfiguredAgenticEngine(AgenticTestEngine):
    name = "test-agentic-unconfigured"

    def is_configured(self):
        return False
"""


def _register(root, entries):
    package = root / "cv_test_engines"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(ENGINE_SOURCE)
    info = root / "cv_test_engines-0.0.1.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: cv-test-engines\nVersion: 0.0.1\n"
    )
    lines = "\n".join(f"{name} = cv_test_engines:{cls}" for name, cls in entries)
    (info / "entry_points.txt").write_text(f"[{ENTRY_POINT_GROUP}]\n{lines}\n")
    sys.path.insert(0, str(root))
    importlib.invalidate_caches()


@pytest.fixture
def plugin_site(tmp_path):
    def install(*entries):
        _register(tmp_path / "site", entries)

    yield install
    if str(tmp_path / "site") in sys.path:
        sys.path.remove(str(tmp_path / "site"))
    sys.modules.pop("cv_test_engines", None)
    shutil.rmtree(tmp_path / "site", ignore_errors=True)
    importlib.invalidate_caches()


def test_no_plugin_engines_are_registered_by_default():
    # Arrange
    group = ENTRY_POINT_GROUP
    # Act
    engines = list_ocr_engines()
    # Assert
    assert "test-agentic" not in engines, group


@needs_tesseract
def test_default_mode_is_the_deterministic_tesseract_engine():
    # Arrange
    mode = "ocr"
    # Act
    selection = select_ocr_engine(mode)
    # Assert
    assert (selection.engine.name, selection.engine.kind, selection.note) == (
        "tesseract", "ocr", None)  # fmt: skip


def test_agentic_mode_selects_the_registered_plugin(plugin_site):
    # Arrange
    plugin_site(("test-agentic", "AgenticTestEngine"))
    # Act
    selection = select_ocr_engine("agentic")
    # Assert
    assert selection.engine.name == "test-agentic"


def test_auto_mode_selects_the_registered_plugin(plugin_site):
    # Arrange
    plugin_site(("test-agentic", "AgenticTestEngine"))
    # Act
    selection = select_ocr_engine("auto")
    # Assert
    assert (selection.engine.name, selection.note) == ("test-agentic", None)


def test_plugin_is_selectable_by_name(plugin_site):
    # Arrange
    plugin_site(("test-agentic", "AgenticTestEngine"))
    # Act
    selection = select_ocr_engine("test-agentic")
    # Assert
    assert selection.engine.version == "0.0.1"


def test_agentic_mode_without_a_plugin_is_an_error():
    # Arrange
    mode = "agentic"
    # Act
    ctx = pytest.raises(RuntimeError, match="no configured agentic")
    # Assert
    with ctx:
        select_ocr_engine(mode)


@needs_tesseract
def test_auto_mode_without_a_plugin_falls_back_with_a_note():
    # Arrange
    mode = "auto"
    # Act
    selection = select_ocr_engine(mode)
    # Assert
    assert (selection.engine.name, "deterministic" in (selection.note or "")) == (
        "tesseract", True)  # fmt: skip


@needs_tesseract
def test_auto_mode_skips_an_unconfigured_plugin(plugin_site):
    # Arrange
    plugin_site(("test-agentic-unconfigured", "UnconfiguredAgenticEngine"))
    # Act
    selection = select_ocr_engine("auto")
    # Assert
    assert selection.engine.name == "tesseract"


def test_unknown_engine_name_is_an_error():
    # Arrange
    name = "no-such-engine"
    # Act
    ctx = pytest.raises(ValueError, match="unknown OCR engine")
    # Assert
    with ctx:
        select_ocr_engine(name)


def test_read_form_records_the_plugin_engine_per_field(plugin_site, tmp_path):
    # Arrange
    from PIL import Image

    from scitex_cv import read_form

    plugin_site(("test-agentic", "AgenticTestEngine"))
    image = tmp_path / "page.png"
    Image.new("L", (1654, 2339), 255).save(image)
    template = {"fields": [{"name": "greeting", "box": [10, 10, 100, 20]}]}
    # Act
    reading = read_form(image, template=template, engine="agentic")
    # Assert
    assert (reading["fields"][0]["engine"]["name"], reading["fields"][0]["value"]) == (
        "test-agentic", "agent says hello")  # fmt: skip


if __name__ == "__main__":
    import os

    pytest.main([os.path.abspath(__file__), "-v"])

# EOF
