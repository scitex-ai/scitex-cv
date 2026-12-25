"""Whole runs: real folders, real PDFs, a real HTTP server."""

import fcntl
import re
from contextlib import suppress

from scitex_cv._intake._run import LOCK, read_state, run, sync

from .conftest import closed_port


def test_a_scan_becomes_published_text(tmp_path, configure, make_pdf, said):
    # Arrange
    config = configure()
    make_pdf(tmp_path / "inbox/scan.pdf")
    # Act
    code = run(config, said.append)
    # Assert
    assert (code, next(config.published.glob("*/text.txt")).read_text()) == (
        0,
        "Invoice\n2026-01-05",
    )


def test_a_source_that_is_off_does_not_fail_the_run(tmp_path, configure, said):
    # Arrange
    sources = [
        {"name": "gone", "path": str(tmp_path / "not mounted")},
        {"name": "local", "path": str(tmp_path / "inbox")},
    ]
    config = configure(sources=sources)
    # Act
    code = run(config, said.append)
    # Assert
    assert (code, [line for line in said if "gone: OFF" in line] != []) == (0, True)


def test_a_successful_run_is_recorded(configure, said):
    # Arrange
    config = configure()
    # Act
    run(config, said.append)
    # Assert
    assert read_state(config)["last_success"] >= read_state(config)["last_run"]


def test_an_endpoint_that_is_down_is_no_success(tmp_path, configure, make_pdf, said):
    # Arrange
    down = f"http://127.0.0.1:{closed_port()}/v1/chat/completions"
    config = configure(ocr={"endpoint": down})
    make_pdf(tmp_path / "inbox/scan.pdf")
    # Act
    code = run(config, said.append)
    # Assert
    assert (code, "last_success" in read_state(config)) == (2, False)


def test_a_source_in_error_is_no_success_and_the_rest_is_done(
    tmp_path, configure, far_shell, make_pdf, said
):
    # Arrange
    sources = [
        {"name": "far", "host": "user@far.example", "path": str(tmp_path / "wrong")},
        {"name": "local", "path": str(tmp_path / "inbox")},
    ]
    config = configure(ssh=far_shell, sources=sources)
    make_pdf(tmp_path / "inbox/scan.pdf")
    # Act
    code = run(config, said.append)
    # Assert
    assert (code, len(list(config.published.iterdir()))) == (3, 1)


def test_broken_filing_rules_do_not_keep_the_text_back(
    tmp_path, configure, make_pdf, said
):
    # Arrange
    config = configure(filing_rules=str(tmp_path / "missing.yaml"))
    make_pdf(tmp_path / "inbox/scan.pdf")
    # Act
    code = run(config, said.append)
    # Assert
    assert (code, len(list(config.published.iterdir()))) == (3, 1)


def test_a_run_that_dies_leaves_its_reason(tmp_path, configure, said):
    # Arrange -- a file where the staging folder belongs.
    config = configure()
    config.root.mkdir()
    config.staging.write_text("x")
    # Act
    with suppress(FileExistsError):
        run(config, said.append)
    # Assert
    assert read_state(config)["last_error"].startswith("FileExistsError")


def test_a_second_run_at_the_same_time_does_nothing(configure, said):
    # Arrange -- the lock of the predecessor counts as well, it is the same file.
    config = configure()
    config.root.mkdir()
    with open(config.root / LOCK, "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        # Act
        code = run(config, said.append)
    # Assert
    assert (code, said, read_state(config)) == (
        0,
        ["another run is on, nothing done"],
        {},
    )


def test_sync_does_not_read(tmp_path, configure, make_pdf, ocr, said):
    # Arrange
    config = configure()
    make_pdf(tmp_path / "inbox/scan.pdf")
    # Act
    sync(config, said.append)
    # Assert
    assert (len(list(config.staging.iterdir())), ocr.requests) == (1, 0)


def test_the_output_does_not_name_the_papers(tmp_path, configure, make_pdf, said):
    # Arrange
    config = configure()
    make_pdf(tmp_path / "inbox/private matter.pdf")
    # Act
    run(config, said.append)
    # Assert
    assert re.search("private matter", "\n".join(said)) is None
