"""The counts, and the exit criterion."""

import os
import time

import pytest

from scitex_cv._intake._files import write_json
from scitex_cv._intake._run import RUN_STATE, read_state, run
from scitex_cv._intake._status import as_text, status


@pytest.fixture
def after_a_run(tmp_path, configure, make_pdf, said):
    """One readable document, one that cannot be opened, one source off."""
    sources = [
        {"name": "local", "path": str(tmp_path / "inbox"), "min_age_seconds": 0},
        {"name": "laptop", "path": str(tmp_path / "off")},
    ]
    config = configure(sources=sources)
    make_pdf(tmp_path / "inbox/a.pdf")
    make_pdf(tmp_path / "inbox/b.pdf").write_bytes(b"no PDF")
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


def _off_since(config, hours, reached):
    """Date the record of the laptop back by ``hours``."""
    state = read_state(config)
    entry = state["sources"]["laptop"]
    entry["first_tried"] = time.time() - hours * 3600
    entry["last_ok"] = entry["first_tried"] if reached else None
    write_json(config.state / RUN_STATE, state)


def test_a_laptop_that_is_off_for_some_hours_is_healthy(after_a_run):
    # Arrange
    config = after_a_run
    _off_since(config, 10, reached=True)
    # Act
    found = status(config)
    # Assert
    assert (found["healthy"], found["sources"][1]["state"]) == (True, "off")


@pytest.mark.parametrize("reached", [True, False])
def test_a_source_that_is_off_for_more_than_a_day_is_not_healthy(after_a_run, reached):
    # Arrange -- never reached: perhaps a mistyped host or folder.
    config = after_a_run
    _off_since(config, 25, reached)
    # Act
    problem = status(config)["problems"][0]
    # Assert
    assert ("laptop away for 25 h" in problem, "check it" in problem) == (
        True,
        not reached,
    )


def test_a_run_with_a_source_off_for_more_than_a_day_is_an_error(after_a_run, said):
    # Arrange
    config = after_a_run
    _off_since(config, 25, reached=False)
    # Act
    code = run(config, said.append)
    # Assert
    assert code == 3


def test_the_time_a_source_may_be_off_is_a_setting(tmp_path, configure, said):
    # Arrange
    laptop = {"name": "laptop", "path": str(tmp_path / "off"), "max_off_hours": 72}
    config = configure(sources=[laptop])
    run(config, said.append)
    _off_since(config, 60, reached=True)
    # Act
    found = status(config)
    # Assert
    assert found["healthy"] is True


def test_a_success_in_the_future_proves_nothing(after_a_run):
    # Arrange
    config = after_a_run
    # Act
    found = status(config, now=time.time() - 9000)
    # Assert
    assert found["healthy"] is False


def test_what_is_never_published_is_counted_with_its_reason(after_a_run):
    # Arrange -- b.pdf is no PDF.
    config = after_a_run
    # Act
    lines = as_text(status(config))
    # Assert
    assert [line for line in lines if line.startswith("not published")] == [
        "not published  1: its pages cannot be counted, damaged or encrypted"
    ]
