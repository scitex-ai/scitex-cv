"""Whole runs: real folders, real PDFs, a real HTTP server."""

import fcntl
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from scitex_cv._intake._run import LOCK, read_state, run, sync
from scitex_cv._intake._status import status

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
        {"name": "local", "path": str(tmp_path / "inbox"), "min_age_seconds": 0},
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
        {"name": "local", "path": str(tmp_path / "inbox"), "min_age_seconds": 0},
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
    code = run(config, said.append)
    # Assert
    assert (code, read_state(config)["last_error"][:15]) == (3, "FileExistsError")


def test_a_full_disk_ends_the_run_with_a_word_and_no_traceback(
    configure, small_disk, said
):
    # Arrange
    config = configure()
    # Act
    with small_disk(0):
        code = run(config, said.append)
    # Assert
    assert (code, said[0].startswith("ERROR: the run stopped, OSError")) == (3, True)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads everything")
def test_a_file_that_cannot_be_staged_is_no_success(configure, make_pdf, said):
    # Arrange
    config = configure()
    make_pdf(config.raw / "local/a.pdf").chmod(0)
    # Act
    code = run(config, said.append)
    # Assert
    assert (code, status(config)["problems"][0]) == (
        3,
        "1 file(s) could not be staged",
    )


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads everything")
def test_a_run_without_fetching_does_not_clear_a_staging_failure(
    configure, make_pdf, said
):
    # Arrange
    config = configure()
    make_pdf(config.raw / "local/a.pdf").chmod(0)
    run(config, said.append)
    # Act
    code = run(config, said.append, fetch=False)
    # Assert
    assert (code, status(config)["healthy"], "last_success" in read_state(config)) == (
        3,
        False,
        False,
    )


@pytest.fixture
def six_runs(tmp_path, configure, make_pdf, ocr, said):
    """``six_runs(papers)``: runs in which the server refuses these papers and
    reads the test page. Returns the settings and the exit codes."""

    def make(papers):
        config = configure()
        ocr.square_code = 500
        for mark in range(papers):
            make_pdf(tmp_path / f"inbox/{mark}.pdf", mark=mark, square=[0])
        return config, [run(config, said.append) for _ in range(6)]

    return make


def test_papers_refused_in_six_runs_in_a_row_are_a_problem(six_runs):
    # Arrange
    papers = 2
    # Act
    config, codes = six_runs(papers)
    # Assert
    assert (codes, status(config)["healthy"]) == ([0] * 5 + [2], False)


def test_pages_slower_than_the_slice_in_six_runs_are_a_problem(
    tmp_path, configure, make_pdf, ocr, said
):
    # Arrange -- the server lost its graphics card, a short test page passes.
    config = configure(ocr={"endpoint": ocr.url, "slice_seconds": 1.0})
    ocr.square_delay = 4.0
    for mark in (1, 2):
        make_pdf(tmp_path / f"inbox/{mark}.pdf", mark=mark, square=[0])
    # Act
    codes = [run(config, said.append) for _ in range(6)]
    # Assert
    assert (codes, status(config)["healthy"]) == ([0] * 5 + [2], False)


def test_a_missing_image_library_is_a_problem_after_six_runs(
    tmp_path, configure, make_pdf
):
    # Arrange -- in a process of its own, in which OpenCV cannot be loaded.
    config = configure()
    for mark in (1, 2):
        make_pdf(tmp_path / f"inbox/{mark}.pdf", mark=mark)
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken/cv2.py").write_text("raise ImportError('libGL.so.1')\n")
    paths = [str(tmp_path / "broken"), os.environ.get("PYTHONPATH", "")]
    environment = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, paths))}
    words = ["-m", "scitex_cv", "intake", "run", "--config", str(config.path)]
    # Act
    codes = [
        subprocess.run(
            [sys.executable, *words], env=environment, capture_output=True
        ).returncode
        for _ in range(6)
    ]
    # Assert
    assert (codes, status(config)["healthy"]) == ([0] * 5 + [2], False)


def test_files_that_cannot_be_opened_say_nothing_about_the_reading(
    tmp_path, configure, make_pdf, said
):
    # Arrange
    config = configure()
    for mark in (1, 2):
        make_pdf(tmp_path / f"inbox/{mark}.pdf").write_bytes(b"no PDF %d" % mark)
    # Act
    codes = [run(config, said.append) for _ in range(6)]
    # Assert
    assert (codes, status(config)["healthy"]) == ([0] * 6, True)


def test_one_paper_refused_in_every_run_is_no_fault_of_the_server(six_runs):
    # Arrange
    papers = 1
    # Act
    config, codes = six_runs(papers)
    # Assert
    assert (codes, status(config)["healthy"]) == ([0] * 6, True)


def test_a_paper_that_is_read_ends_the_row_of_refusals(
    six_runs, tmp_path, make_pdf, said
):
    # Arrange
    config, _ = six_runs(2)
    make_pdf(tmp_path / "inbox/good.pdf", mark=9)
    # Act
    code = run(config, said.append)
    # Assert
    assert (code, status(config)["healthy"]) == (0, True)


def test_a_run_in_which_every_reading_fails_is_no_success(
    tmp_path, configure, make_pdf, ocr, said
):
    # Arrange
    config = configure()
    ocr.code = 500
    for mark in (1, 2):
        make_pdf(tmp_path / f"inbox/{mark}.pdf", mark=mark)
    # Act
    code = run(config, said.append)
    # Assert
    assert (code, status(config)["healthy"]) == (2, False)


@pytest.fixture
def refusing(tmp_path, configure, far_shell, make_pdf):
    """A publish host that answers and has no such place."""
    (tmp_path / "file").write_text("no folder")
    where = {"host": "user@far.example", "path": str(tmp_path / "file/docs")}
    config = configure(ssh=far_shell, publish=where)
    make_pdf(tmp_path / "inbox/scan.pdf")
    return config


def test_publishing_that_fails_once_is_said_and_no_error(refusing, said):
    # Arrange
    config = refusing
    # Act
    code = run(config, said.append)
    # Assert
    assert (code, status(config)["healthy"], status(config)["unsent"]) == (0, True, 1)


def test_publishing_that_fails_three_times_in_a_row_is_an_error(refusing, said):
    # Arrange
    config = refusing
    # Act
    codes = [run(config, said.append) for _ in range(3)]
    # Assert
    assert (codes, status(config)["healthy"]) == ([0, 0, 3], False)


@pytest.fixture
def switched_off(tmp_path, configure, far_shell, make_pdf):
    """A publish host that does not answer, as while it is being restarted."""
    refused = "#!/bin/sh\necho 'No route to host' >&2\nexit 255\n"
    Path(far_shell).write_text(refused)
    where = {"host": "user@far.example", "path": str(tmp_path / "far docs")}
    config = configure(ssh=far_shell, publish=where)
    make_pdf(tmp_path / "inbox/scan.pdf")
    return config


def test_a_publish_host_that_is_off_for_a_while_is_no_error(switched_off, said):
    # Arrange
    config = switched_off
    # Act
    codes = [run(config, said.append) for _ in range(5)]
    # Assert
    assert (codes, status(config)["healthy"]) == ([0] * 5, True)


def test_a_publish_host_that_is_off_for_more_than_a_day_is_a_problem(
    switched_off, said
):
    # Arrange
    config = switched_off
    run(config, said.append)
    # Act
    problems = status(config, now=time.time() + 25 * 3600)["problems"]
    # Assert
    assert "publishing: host away for 25 h, 1 folder(s) wait" in problems


def test_publishing_that_works_again_is_healthy_again(refusing, tmp_path, said):
    # Arrange
    config = refusing
    for _ in range(3):
        run(config, said.append)
    (tmp_path / "file").unlink()
    # Act
    code = run(config, said.append)
    # Assert
    assert (code, status(config)["healthy"]) == (0, True)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads everything")
def test_a_file_that_never_arrives_is_an_error_after_some_runs(
    tmp_path, configure, make_pdf, said
):
    # Arrange -- each time another file arrives and this one is refused.
    config = configure()
    make_pdf(tmp_path / "inbox/a.pdf").chmod(0)
    codes = []
    # Act
    for mark in (2, 3, 4):
        make_pdf(tmp_path / f"inbox/{mark}.pdf", mark=mark)
        codes.append(run(config, said.append))
    # Assert
    assert codes == [0, 0, 3]


@pytest.fixture
def group_writes():
    """A umask that lets others read, as many machines have it."""
    before = os.umask(0o002)
    yield
    os.umask(before)


def test_nobody_else_can_open_the_papers(
    tmp_path, configure, far_shell, make_pdf, group_writes, said
):
    # Arrange -- the root of an earlier version is open to the group.
    far = tmp_path / "far docs"
    config = configure(
        ssh=far_shell, publish={"host": "user@far.example", "path": str(far)}
    )
    config.root.mkdir()
    make_pdf(tmp_path / "inbox/scan.pdf").chmod(0o666)
    # Act
    run(config, said.append)
    # Assert
    assert [
        str(path)
        for root in (config.root, far)
        for path in (root, *root.rglob("*"))
        if path.stat().st_mode & 0o077
    ] == []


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
