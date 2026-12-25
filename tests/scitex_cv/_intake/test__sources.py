"""Several sources, one of them off (real folders, a real refused ssh)."""

import os
import shutil
import time

import pytest

from scitex_cv._intake._sources import fetch_all, in_error, quote_remote, ssh_problem

from .conftest import closed_port


@pytest.fixture
def two(tmp_path, configure, far_shell):
    """A local folder and one behind the far shell."""
    far = tmp_path / "far folder's"
    far.mkdir()
    config = configure(
        ssh=far_shell,
        sources=[
            {"name": "local", "path": str(tmp_path / "inbox")},
            {"name": "far", "host": "user@far.example", "path": str(far)},
        ],
    )
    return config, tmp_path / "inbox", far


def test_each_source_lands_in_its_own_folder(two, make_pdf):
    # Arrange
    config, inbox, far = two
    make_pdf(inbox / "a.pdf")
    make_pdf(far / "-b 書類.pdf")
    # Act
    fetch_all(config)
    # Assert
    assert sorted(
        str(p.relative_to(config.raw)) for p in config.raw.rglob("*.pdf")
    ) == [
        "far/-b 書類.pdf",
        "local/a.pdf",
    ]


def test_the_scan_time_is_carried_over(two, make_pdf):
    # Arrange
    config, _, far = two
    sent = make_pdf(far / "b.pdf", age=5000)
    # Act
    fetch_all(config)
    # Assert
    assert abs((config.raw / "far/b.pdf").stat().st_mtime - sent.stat().st_mtime) < 2


def test_the_sources_keep_their_files(two, make_pdf):
    # Arrange
    config, inbox, far = two
    make_pdf(inbox / "a.pdf")
    make_pdf(far / "b.pdf")
    # Act
    fetch_all(config)
    # Assert
    assert [p.name for d in (inbox, far) for p in d.iterdir()] == ["a.pdf", "b.pdf"]


def test_a_second_run_fetches_nothing(two, make_pdf):
    # Arrange
    config, inbox, far = two
    make_pdf(inbox / "a.pdf")
    make_pdf(far / "b.pdf")
    fetch_all(config)
    # Act
    again = fetch_all(config)
    # Assert
    assert [(r.listed, r.fetched) for r in again] == [(1, 0), (1, 0)]


def test_a_name_used_again_for_another_scan_is_fetched(two, make_pdf):
    # Arrange -- same name and, but for the time, nothing to tell them apart.
    config, inbox, _ = two
    make_pdf(inbox / "a.pdf", age=9000)
    fetch_all(config)
    make_pdf(inbox / "a.pdf", age=4000)
    # Act
    again = fetch_all(config)
    # Assert
    assert again[0].fetched == 1


def test_a_file_still_being_written_waits(two, make_pdf):
    # Arrange
    config, _, far = two
    make_pdf(far / "new.pdf", age=1)
    # Act
    report = fetch_all(config)[1]
    # Assert
    assert (report.too_new, report.fetched) == (1, 0)


def test_files_that_are_no_documents_stay_where_they_are(two):
    # Arrange
    config, inbox, _ = two
    (inbox / "notes.txt").write_text("x")
    # Act
    report = fetch_all(config)[0]
    # Assert
    assert (report.ignored, report.fetched) == (1, 0)


def test_dry_run_counts_and_copies_nothing(two, make_pdf):
    # Arrange
    config, inbox, _ = two
    make_pdf(inbox / "a.pdf")
    # Act
    report = fetch_all(config, dry_run=True)[0]
    # Assert
    assert (report.fetched, config.root.exists()) == (1, False)


@pytest.mark.skipif(shutil.which("ssh") is None, reason="needs an ssh client")
def test_a_machine_that_is_off_is_said_and_the_next_source_is_read(
    tmp_path, configure, make_pdf
):
    # Arrange -- a real ssh to a port nothing listens on.
    make_pdf(tmp_path / "inbox" / "a.pdf")
    config = configure(
        ssh=f"ssh -F /dev/null -o BatchMode=yes -o ConnectTimeout=5 -p {closed_port()}",
        sources=[
            {"name": "laptop", "host": "user@127.0.0.1", "path": "/x"},
            {"name": "local", "path": str(tmp_path / "inbox")},
        ],
    )
    # Act
    reports = fetch_all(config)
    # Assert
    assert [(r.state, r.fetched) for r in reports] == [("off", 0), ("ok", 1)]


def test_a_wrong_folder_on_a_machine_that_answers_is_an_error(two):
    # Arrange
    config, _, far = two
    far.rmdir()
    # Act
    reports = fetch_all(config)
    # Assert
    assert in_error(reports) == "source in error: far"


def test_a_transfer_cut_short_leaves_nothing_in_raw(two, make_pdf, far_shell):
    # Arrange -- the far side sends the first 600 bytes of the archive only.
    config, _, far = two
    make_pdf(far / "b.pdf", pages=5)
    with open(far_shell, "w") as handle:
        handle.write(
            '#!/bin/sh\ncase "$2" in *tar*) sh -c "$2" | head -c 600;; '
            '*) exec sh -c "$2";; esac\n'
        )
    # Act
    report = fetch_all(config)[1]
    # Assert
    assert (report.failed, list(config.raw.rglob("*.pdf"))) == (1, [])


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads everything")
def test_one_file_that_cannot_be_read_does_not_cost_the_others(two, make_pdf):
    # Arrange -- a name that is listed and gone when it is copied.
    config, inbox, _ = two
    make_pdf(inbox / "a.pdf").chmod(0)
    make_pdf(inbox / "b.pdf")
    # Act
    report = fetch_all(config)[0]
    # Assert
    assert (report.state, report.fetched, report.failed) == ("ok", 1, 1)


def test_a_refused_login_is_no_machine_that_is_off():
    # Arrange
    stderr = "user@host: Permission denied (publickey).\n"
    # Act
    problem = ssh_problem(255, stderr)
    # Assert
    assert problem.state == "error"


def test_home_stays_open_to_the_far_shell():
    # Arrange
    path = "~/my scans; echo x"
    # Act
    quoted = quote_remote(path)
    # Assert
    assert quoted == "\"$HOME\"/'my scans; echo x'"


def test_a_time_in_the_future_does_not_hold_a_file_back(two, make_pdf):
    # Arrange
    config, inbox, _ = two
    make_pdf(inbox / "a.pdf")
    os.utime(inbox / "a.pdf", (time.time() + 9000,) * 2)
    # Act
    report = fetch_all(config)[0]
    # Assert
    assert report.fetched == 1
