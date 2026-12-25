"""Several sources, one of them off (real folders, a real refused ssh)."""

import os
import shutil
import time

import pytest

from scitex_cv._intake._files import load_object, read_jsonl, tar_reason
from scitex_cv._intake._sources import (
    WAITING,
    fetch_all,
    in_error,
    quote_remote,
    ssh_problem,
)
from scitex_cv._intake._stage import stage

from .conftest import closed_port


@pytest.fixture
def two(tmp_path, configure, far_shell):
    """A local folder and one behind the far shell."""
    far = tmp_path / "far folder's"
    far.mkdir()
    config = configure(
        ssh=far_shell,
        sources=[
            {"name": "local", "path": str(tmp_path / "inbox"), "min_age_seconds": 0},
            {
                "name": "far",
                "host": "user@far.example",
                "path": str(far),
                "min_age_seconds": 0,
            },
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


def test_a_name_used_again_keeps_both_scans(two, make_pdf):
    # Arrange -- the first one is fetched and not staged yet.
    config, inbox, _ = two
    first = make_pdf(inbox / "a.pdf", age=9000, mark=1).read_bytes()
    fetch_all(config)
    second = make_pdf(inbox / "a.pdf", age=4000, mark=50).read_bytes()
    # Act
    fetch_all(config)
    # Assert
    assert sorted(p.read_bytes() for p in config.raw.rglob("*.pdf")) == sorted(
        [first, second]
    )


def test_the_staged_first_scan_survives_a_name_used_again(two, make_pdf, said):
    # Arrange -- staged as a hard link of the file in raw/.
    config, inbox, _ = two
    first = make_pdf(inbox / "a.pdf", age=9000, mark=1).read_bytes()
    fetch_all(config)
    stage(config, said.append)
    staged = next(config.staging.iterdir())
    make_pdf(inbox / "a.pdf", age=4000, mark=50)
    # Act
    fetch_all(config)
    # Assert
    assert staged.read_bytes() == first


def test_both_scans_of_one_name_are_noted_under_it(two, make_pdf, said):
    # Arrange
    config, inbox, _ = two
    for age, mark in ((9000, 1), (4000, 50)):
        make_pdf(inbox / "a.pdf", age=age, mark=mark)
        fetch_all(config)
    # Act
    stage(config, said.append)
    # Assert
    assert [row["source_name"] for row in read_jsonl(config.manifest)] == ["a.pdf"] * 2


@pytest.fixture
def waiting(tmp_path, configure):
    """One source whose files wait, for a moment only."""
    folder = str(tmp_path / "inbox")
    source = {"name": "local", "path": folder, "min_age_seconds": 0.05}
    return configure(sources=[source])


def test_a_young_file_waits(tmp_path, configure, make_pdf):
    # Arrange
    folder = str(tmp_path / "inbox")
    config = configure(sources=[{"name": "local", "path": folder}])
    make_pdf(tmp_path / "inbox/new.pdf", age=1)
    fetch_all(config)
    # Act
    report = fetch_all(config)[0]
    # Assert
    assert (report.too_new, report.fetched) == (1, 0)


@pytest.mark.parametrize("age", [3600, -10], ids=["old", "clock ahead"])
def test_a_file_seen_for_the_first_time_waits_whatever_its_time(
    tmp_path, waiting, make_pdf, age
):
    # Arrange
    make_pdf(tmp_path / "inbox/a.pdf", age=age)
    # Act
    report = fetch_all(waiting)[0]
    # Assert
    assert (report.too_new, report.fetched) == (1, 0)


@pytest.mark.parametrize("age", [3600, -9000], ids=["old", "clock ahead"])
def test_a_file_unchanged_in_two_runs_is_taken(tmp_path, waiting, make_pdf, age):
    # Arrange
    make_pdf(tmp_path / "inbox/a.pdf", age=age)
    fetch_all(waiting)
    time.sleep(0.06)
    # Act
    report = fetch_all(waiting)[0]
    # Assert
    assert report.fetched == 1


def test_an_upload_that_went_on_waits_again(tmp_path, waiting, make_pdf):
    # Arrange -- half of it, a pause, and more of it before the next run.
    path = make_pdf(tmp_path / "inbox/a.pdf")
    fetch_all(waiting)
    time.sleep(0.06)
    path.write_bytes(path.read_bytes() + b"more")
    os.utime(path, (time.time() - 3600,) * 2)
    # Act
    report = fetch_all(waiting)[0]
    # Assert
    assert (report.too_new, report.fetched) == (1, 0)


def test_files_that_were_taken_are_not_remembered_as_waiting(
    tmp_path, waiting, make_pdf
):
    # Arrange
    make_pdf(tmp_path / "inbox/a.pdf")
    for _ in range(2):
        fetch_all(waiting)
        time.sleep(0.06)
    # Act
    fetch_all(waiting)
    # Assert
    assert load_object(waiting.state / WAITING) == {"local": {}}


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
            {"name": "local", "path": str(tmp_path / "inbox"), "min_age_seconds": 0},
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


def test_a_name_that_leads_out_of_the_folder_is_refused(two, far_shell):
    # Arrange -- a tampered source lists what `find` never prints.
    config, _, _ = two
    with open(far_shell, "w") as handle:
        handle.write(
            "#!/bin/sh\nprintf '\\0%s\\0' \"$(date +%s)\"\n"
            "printf '1\\t1.0\\t../../../staging/x.pdf\\0'\n"
        )
    # Act
    report = fetch_all(config)[1]
    # Assert
    assert (report.state, "refused" in report.detail) == ("error", True)


def test_a_file_that_became_a_link_is_refused(two, make_pdf, far_shell, tmp_path):
    # Arrange -- listed as a file, a link to a file of this machine when sent.
    config, _, far = two
    size = make_pdf(far / "a.pdf").stat().st_size
    private = tmp_path / "private.pdf"
    private.write_bytes(b"x" * size)
    with open(far_shell, "w") as handle:
        handle.write(
            f"#!/bin/sh\ncase \"$2\" in *'tar cf'*) ln -sf '{private}' "
            f'"{far}/a.pdf";; esac\nexec sh -c "$2"\n'
        )
    # Act
    report = fetch_all(config)[1]
    # Assert
    assert (report.failed, list(config.raw.rglob("*.pdf"))) == (1, [])


@pytest.mark.parametrize(
    "name", [b"\x8f\x91.pdf", b"a\nb.pdf"], ids=["sjis", "newline"]
)
def test_any_name_a_file_system_allows_is_fetched(two, make_pdf, name):
    # Arrange
    config, _, far = two
    make_pdf(far / "x.pdf").rename(far / os.fsdecode(name))
    # Act
    fetch_all(config)
    # Assert
    assert [os.fsencode(p.name) for p in (config.raw / "far").iterdir()] == [name]


def test_a_full_disk_here_is_not_blamed_on_the_source(two, small_disk):
    # Arrange
    config, _, far = two
    (far / "a.pdf").write_bytes(b"x" * 100_000)
    # Act
    with small_disk(40_000):
        report = fetch_all(config)[1]
    # Assert
    assert (report.state, report.detail[:15]) == ("error", "on this machine")


def test_the_reason_of_tar_comes_without_the_name_of_the_paper():
    # Arrange
    stderr = (
        "tar: ./private matter.pdf: Cannot write: No space left on device\n"
        "tar: Exiting with failure status due to previous errors\n"
    )
    # Act
    reason = tar_reason(stderr)
    # Assert
    assert reason == "No space left on device"
