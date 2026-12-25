"""Published folders, and sending them to a host that may be off."""

import json

import pytest

from scitex_cv import sidecar_path_for
from scitex_cv._intake._files import load_object
from scitex_cv._intake._publish import PENDING, publish_all, to_plain_text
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
    import os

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
