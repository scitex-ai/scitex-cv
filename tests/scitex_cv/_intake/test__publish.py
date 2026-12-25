"""Published folders, and sending them to a host that may be off."""

import json
import os
import tarfile

import pytest

from scitex_cv import sidecar_path_for
from scitex_cv._intake._files import load_object
from scitex_cv._intake._publish import (
    PENDING,
    _pack,
    folder_for,
    publish_all,
    to_plain_text,
)
from scitex_cv._intake._stage import stage


def _read_as(path, text):
    page = {"index": 0, "status": "text", "text": text}
    sidecar_path_for(path).write_text(json.dumps({"pages": [page]}))


@pytest.fixture
def published(tmp_path, configure, far_shell, make_pdf, said):
    """One staged, read document and a publish host behind the far shell."""
    config = configure(
        ssh=far_shell,
        publish={"host": "user@far.example", "path": str(tmp_path / "far docs")},
    )
    make_pdf(config.raw / "nas/scan 1.pdf")
    stage(config, said.append)
    document = next(config.staging.glob("*.pdf"))
    _read_as(document, "<p>one</p><p>two</p>")
    return config, document, tmp_path / "far docs"


def test_the_folder_arrives_on_the_host(published, said):
    # Arrange
    config, _, far = published
    # Act
    publish_all(config, said.append)
    # Assert
    assert sorted(p.name for p in far.glob("*_scan 1/*")) == [
        "meta.json",
        "page-001.html",
        "page-001.pdf",
        "page-001.txt",
        "text.txt",
    ]


def test_an_unchanged_document_is_not_built_again(published, said):
    # Arrange
    config, _, _ = published
    publish_all(config, said.append)
    # Act
    again = publish_all(config, said.append)
    # Assert
    assert again["built"] == 0


def test_text_that_came_later_is_published(published, said):
    # Arrange -- published first when nothing was read yet.
    config, document, far = published
    sidecar_path_for(document).unlink()
    publish_all(config, said.append)
    _read_as(document, "read later")
    # Act
    publish_all(config, said.append)
    # Assert
    assert next(far.glob("*/text.txt")).read_text() == "read later"


def test_a_host_that_was_off_gets_the_folder_later(published, far_shell, said):
    # Arrange
    config, _, far = published
    whole = open(far_shell).read()
    with open(far_shell, "w") as handle:
        handle.write("#!/bin/sh\necho 'No route to host' >&2\nexit 255\n")
    off = publish_all(config, said.append)
    with open(far_shell, "w") as handle:
        handle.write(whole)
    # Act
    back = publish_all(config, said.append)
    # Assert
    assert (off["unsent"], back["unsent"], len(list(far.iterdir()))) == (1, 0, 1)


def test_the_list_of_unsent_folders_is_on_disk(published, far_shell, said):
    # Arrange
    config, _, _ = published
    with open(far_shell, "w") as handle:
        handle.write("#!/bin/sh\nexit 255\n")
    # Act
    publish_all(config, said.append)
    # Assert
    assert len(load_object(config.state / PENDING)["folders"]) == 1


def test_two_documents_of_one_name_and_second_are_both_kept(configure, make_pdf, said):
    # Arrange
    config = configure()
    for source, mark in (("nas", 1), ("laptop", 9)):
        path = make_pdf(config.raw / source / "scan.pdf", mark=mark)
        os.utime(path, (1_700_000_000,) * 2)
    stage(config, said.append)
    # Act
    publish_all(config, said.append)
    # Assert
    assert len(list(config.published.iterdir())) == 2


def test_plain_text_has_one_block_per_line():
    # Arrange
    markup = '<div data-bbox="1 2"><p>a &amp; b</p><p>c</p></div>'
    # Act
    text = to_plain_text(markup)
    # Assert
    assert text == "a & b\nc"


def _far_does(far_shell, line):
    """Let the far host do ``line`` before what it is asked."""
    with open(far_shell, "w") as handle:
        handle.write(f'#!/bin/sh\n{line}\nexec sh -c "$2"\n')


def test_text_that_was_published_is_not_replaced_by_nothing(published, said):
    # Arrange -- a sidecar that lost the page.
    config, document, far = published
    publish_all(config, said.append)
    page = {"index": 0, "status": "error", "detail": "not yet processed"}
    sidecar_path_for(document).write_text(json.dumps({"pages": [page]}))
    # Act
    publish_all(config, said.append)
    # Assert
    assert [
        next(root.glob(f"*/{name}")).read_text()
        for root in (config.published, far)
        for name in ("page-001.txt", "text.txt")
    ] == ["one\ntwo"] * 4


def test_new_text_of_the_same_length_is_published(published, said):
    # Arrange
    config, document, far = published
    _read_as(document, "aaaa")
    publish_all(config, said.append)
    _read_as(document, "bbbb")
    # Act
    publish_all(config, said.append)
    # Assert
    assert next(far.glob("*/text.txt")).read_text() == "bbbb"


@pytest.fixture
def several(tmp_path, configure, far_shell, make_pdf, said):
    """Three documents, in the order they are sent, and a few seconds a run."""
    far = tmp_path / "far docs"
    config = configure(
        ssh=far_shell,
        publish={"host": "user@far.example", "path": str(far), "seconds": 5},
    )
    for position, name in enumerate(("first", "second", "third")):
        make_pdf(config.raw / f"{name}.pdf", mark=position + 1, age=9000 - position)
    stage(config, said.append)
    return config, far


def _arrived(far):
    return sorted(p.name.rsplit("_", 1)[-1] for p in far.glob("*") if p.is_dir())


def test_a_folder_that_takes_too_long_does_not_hold_up_the_others(
    several, far_shell, tmp_path, said
):
    # Arrange -- slow is whatever brings the first folder, by what is sent and
    # not by the command, so sending all in one stream would be slow as well.
    config, far = several
    with open(far_shell, "w") as handle:
        handle.write(
            f'#!/bin/sh\nt="{tmp_path}/received.$$"\ncat > "$t"\n'
            'if grep -aq _first/ "$t"; then sleep 15; fi\nexec sh -c "$2" < "$t"\n'
        )
    publish_all(config, said.append)
    # Act
    publish_all(config, said.append)
    # Assert
    assert _arrived(far) == ["second", "third"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads everything")
def test_a_folder_that_cannot_be_packed_does_not_hold_up_the_others(
    several, tmp_path, said
):
    # Arrange -- built and sent once, and the host lost everything.
    config, far = several
    publish_all(config, said.append)
    far.rename(tmp_path / "gone")
    next(config.published.glob("*first/page-001.pdf")).chmod(0)
    # Act
    report = publish_all(config, said.append, everything=True)
    # Assert
    assert (_arrived(far), report["unsent"], report["problem"]) == (
        ["second", "third"],
        1,
        "Permission denied",
    )


def test_a_full_disk_on_the_host_leaves_the_old_copy(published, far_shell, said):
    # Arrange -- no file may grow there any more.
    config, document, far = published
    publish_all(config, said.append)
    _read_as(document, "something new")
    _far_does(far_shell, "ulimit -f 0")
    # Act
    report = publish_all(config, said.append)
    # Assert
    assert (report["unsent"], next(far.glob("*/text.txt")).read_text()) == (
        1,
        "one\ntwo",
    )


def test_a_file_somebody_put_into_the_folder_stays(published, said):
    # Arrange
    config, document, far = published
    publish_all(config, said.append)
    note = next(far.iterdir()) / "note.txt"
    note.write_text("mine")
    _read_as(document, "something new")
    # Act
    publish_all(config, said.append)
    # Assert
    assert note.read_text() == "mine"


def test_nothing_is_left_beside_the_folders_on_the_host(published, said):
    # Arrange
    config, _, far = published
    # Act
    publish_all(config, said.append)
    # Assert
    assert [p.name.endswith("_scan 1") for p in far.iterdir()] == [True]


def test_the_file_that_marks_a_whole_folder_is_sent_last(published, tmp_path, said):
    # Arrange
    config, _, _ = published
    publish_all(config, said.append)
    folder = next(config.published.iterdir())
    # Act
    _pack(folder, tmp_path / "x.tar")
    # Assert
    with tarfile.open(tmp_path / "x.tar") as archive:
        assert archive.getnames()[-1] == f"{folder.name}/meta.json"


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes everywhere")
def test_a_publish_path_that_cannot_be_written_is_a_problem(published, said):
    # Arrange
    config, _, far = published
    far.mkdir(mode=0o500)
    # Act
    report = publish_all(config, said.append)
    # Assert
    assert (report["unsent"], "Permission denied" in report["problem"]) == (1, True)


def test_what_is_never_published_is_said_with_the_reason(configure, said):
    # Arrange
    config = configure()
    (config.raw / "nas").mkdir(parents=True)
    (config.raw / "nas/photo.jpg").write_bytes(b"an image")
    (config.raw / "nas/damaged.pdf").write_bytes(b"no PDF")
    stage(config, said.append)
    # Act
    report = publish_all(config, said.append)
    # Assert
    assert sorted(report["never_published"].values()) == [
        "an image, only PDFs are published",
        "its pages cannot be counted, damaged or encrypted",
    ]


LONG = {"source_name": "書" * 80 + ".pdf", "sha256": "a" * 64}


def test_a_long_japanese_name_fits_the_file_system(tmp_path):
    # Arrange
    folder = folder_for(tmp_path, "20260105-120000_aaaaaaaa.pdf", LONG)
    # Act
    folder.mkdir()
    # Assert
    assert folder.name.startswith("20260105-120000_" + "書" * 79)


def test_a_long_name_that_is_taken_fits_with_its_hash(tmp_path):
    # Arrange -- another paper has the folder of this name.
    folder = folder_for(tmp_path, "20260105-120000_aaaaaaaa.pdf", LONG)
    folder.mkdir()
    (folder / "meta.json").write_text(json.dumps({"sha256": "b" * 64}))
    # Act
    second = folder_for(tmp_path, "20260105-120000_aaaaaaaa.pdf", LONG)
    second.mkdir()
    # Assert
    assert second.name.endswith("書_aaaaaaaa")


def test_a_name_that_fitted_before_keeps_its_folder(tmp_path):
    # Arrange -- 250 bytes, published by an earlier version.
    record = {"source_name": "書" * 78 + ".pdf", "sha256": "a" * 64}
    # Act
    folder = folder_for(tmp_path, "20260105-120000_aaaaaaaa.pdf", record)
    # Assert
    assert folder.name == "20260105-120000_" + "書" * 78


def _mode(path):
    return oct(path.stat().st_mode & 0o777)


@pytest.mark.parametrize(
    "setting, folder, file",
    [
        ({}, "0o700", "0o600"),
        ({"folder_mode": "0750"}, "0o750", "0o640"),
        ({"folder_mode": "755"}, "0o755", "0o644"),
    ],
    ids=["nothing set", "0750", "755"],
)
def test_who_may_read_a_new_folder_on_the_host_is_a_setting(
    published, configure, said, setting, folder, file
):
    # Arrange
    config, _, far = published
    where = {"host": config.publish_host, "path": config.publish_path, **setting}
    config = configure(ssh=config.ssh[0], publish=where)
    # Act
    publish_all(config, said.append)
    # Assert
    made = next(far.iterdir())
    assert (_mode(made), {_mode(p) for p in made.iterdir()}) == (folder, {file})


def test_a_folder_that_is_there_keeps_its_mode(published, said):
    # Arrange -- somebody opened it to others.
    config, document, far = published
    publish_all(config, said.append)
    next(far.iterdir()).chmod(0o755)
    _read_as(document, "something new")
    # Act
    publish_all(config, said.append)
    # Assert
    assert _mode(next(far.iterdir())) == "0o755"


def test_a_folder_of_another_owner_is_still_sent(published, tmp_path, far_shell, said):
    # Arrange -- another owner shows as a chmod that is refused. Only root could
    # give the folder away here, so the far host has such a chmod.
    config, document, far = published
    publish_all(config, said.append)
    (tmp_path / "bin").mkdir()
    refusing = tmp_path / "bin/chmod"
    refusing.write_text("#!/bin/sh\necho 'chmod: not permitted' >&2\nexit 1\n")
    refusing.chmod(0o755)
    _far_does(far_shell, f'PATH="{tmp_path}/bin:$PATH"; export PATH')
    _read_as(document, "something new")
    # Act
    report = publish_all(config, said.append)
    # Assert
    assert (report["unsent"], next(far.glob("*/text.txt")).read_text()) == (
        0,
        "something new",
    )


@pytest.mark.parametrize("there", [False, True], ids=["here", "on the host"])
def test_markup_of_an_earlier_reading_goes(published, said, there):
    # Arrange -- markup first, then a reading with the bare words.
    config, document, far = published
    publish_all(config, said.append)
    _read_as(document, "one\ntwo")
    # Act
    publish_all(config, said.append)
    # Assert
    assert list((far if there else config.published).glob("*/*.html")) == []


def test_markup_stays_with_text_that_was_kept(published, said):
    # Arrange -- the sidecar is gone, text and markup are only published.
    config, document, far = published
    publish_all(config, said.append)
    sidecar_path_for(document).unlink()
    # Act
    publish_all(config, said.append, everything=True)
    # Assert
    assert [p.name for p in far.glob("*/*.html")] == ["page-001.html"]


@pytest.mark.parametrize("name", [".scitex-cv-incoming", ".scitex-cv-incoming-0000"])
def test_the_transfer_of_another_machine_is_left_alone(published, said, name):
    # Arrange
    config, _, far = published
    (far / name).mkdir(parents=True)
    (far / name / "half").write_text("on its way")
    # Act
    publish_all(config, said.append)
    # Assert
    assert (far / name / "half").exists()


def test_wrong_text_goes_with_the_sidecar_and_the_folder(published, said):
    # Arrange -- the way the documentation gives.
    config, document, far = published
    publish_all(config, said.append)
    sidecar_path_for(document).unlink()
    next(config.published.iterdir()).rename(config.root / "thrown away")
    # Act
    publish_all(config, said.append)
    # Assert
    assert [
        next(root.glob("*/text.txt")).read_text() for root in (config.published, far)
    ] == ["", ""]
