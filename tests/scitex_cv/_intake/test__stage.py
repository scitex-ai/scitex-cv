"""Canonical names and the logs (real files)."""

import os
import re
import shutil

import pytest

from scitex_cv._intake._files import read_jsonl
from scitex_cv._intake._stage import stage


@pytest.fixture
def config(configure):
    return configure()


def test_the_name_is_scan_time_and_content_hash(config, make_pdf, said):
    # Arrange
    make_pdf(config.raw / "local/a.PDF".replace("PDF", "pdf"))
    # Act
    stage(config, said.append)
    # Assert
    assert re.fullmatch(
        r"\d{8}-\d{6}_[0-9a-f]{8}\.pdf", next(config.staging.iterdir()).name
    )


def test_the_same_bytes_from_two_sources_are_one_document(config, make_pdf, said):
    # Arrange
    first = make_pdf(config.raw / "nas/a.pdf")
    (config.raw / "laptop").mkdir()
    shutil.copy2(first, config.raw / "laptop/b.pdf")
    # Act
    counts = stage(config, said.append)
    # Assert
    assert (counts["staged"], counts["already_present"]) == (1, 1)


def test_a_second_name_is_noted_once(config, make_pdf, said):
    # Arrange
    first = make_pdf(config.raw / "nas/a.pdf")
    shutil.copy2(first, config.raw / "nas/b.pdf")
    # Act
    for _ in range(3):
        stage(config, said.append)
    # Assert
    assert [row["source_name"] for row in read_jsonl(config.aliases)] == ["b.pdf"]


def test_files_directly_in_raw_are_staged_too(config, make_pdf, said):
    # Arrange -- where the predecessor kept its only source.
    make_pdf(config.raw / "old.pdf")
    # Act
    stage(config, said.append)
    # Assert
    assert read_jsonl(config.manifest)[0]["source"] is None


def test_a_manifest_row_lost_in_a_crash_is_written_again(config, make_pdf, said):
    # Arrange
    make_pdf(config.raw / "nas/a.pdf")
    stage(config, said.append)
    config.manifest.write_bytes(config.manifest.read_bytes()[:40])
    # Act
    stage(config, said.append)
    # Assert
    assert [row["source_name"] for row in read_jsonl(config.manifest)] == ["a.pdf"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads everything")
def test_a_file_that_cannot_be_read_does_not_stop_the_next(config, make_pdf, said):
    # Arrange
    make_pdf(config.raw / "nas/a.pdf").chmod(0)
    make_pdf(config.raw / "nas/b.pdf")
    # Act
    counts = stage(config, said.append)
    # Assert
    assert (counts["failed"], counts["staged"]) == (1, 1)


def test_dry_run_writes_nothing(config, make_pdf, said):
    # Arrange
    make_pdf(config.raw / "nas/a.pdf")
    # Act
    counts = stage(config, said.append, dry_run=True)
    # Assert
    assert (counts["staged"], config.staging.exists()) == (1, False)
