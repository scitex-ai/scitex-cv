"""The counts, and the exit criterion."""

import time

import pytest

from scitex_cv._intake._run import run
from scitex_cv._intake._status import as_text, status


@pytest.fixture
def after_a_run(tmp_path, configure, make_pdf, said):
    """One readable document, one that cannot be opened, one source off."""
    sources = [
        {"name": "local", "path": str(tmp_path / "inbox")},
        {"name": "laptop", "path": str(tmp_path / "off")},
    ]
    config = configure(sources=sources)
    make_pdf(tmp_path / "inbox/a.pdf")
    make_pdf(tmp_path / "inbox/b.pdf").write_bytes(b"no PDF")
    import os

    os.utime(tmp_path / "inbox/b.pdf", (time.time() - 99,) * 2)
    run(config, said.append)
    return config


def test_documents_and_those_without_text_are_counted(after_a_run):
    # Arrange
    config = after_a_run
    # Act
    found = status(config)
    # Assert
    assert (found["documents"], found["without_text"], found["failed"]) == (2, 1, 1)


def test_healthy_right_after_a_success(after_a_run):
    # Arrange
    config = after_a_run
    # Act
    found = status(config)
    # Assert
    assert found["healthy"] is True


def test_not_healthy_a_day_later(after_a_run):
    # Arrange
    config = after_a_run
    # Act
    found = status(config, now=time.time() + 24.2 * 3600)
    # Assert
    assert found["healthy"] is False


def test_not_healthy_when_no_run_ever_succeeded(configure):
    # Arrange
    config = configure()
    # Act
    found = status(config)
    # Assert
    assert (found["healthy"], found["last_success"]) == (False, None)


def test_the_source_that_is_off_is_named(after_a_run):
    # Arrange
    config = after_a_run
    # Act
    lines = as_text(status(config))
    # Assert
    assert [line.split()[1:5] for line in lines if "laptop" in line] == [
        ["laptop:", "off,", "last", "reached"]
    ]
