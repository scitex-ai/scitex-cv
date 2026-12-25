"""Canonical names and the logs (real files)."""

import os
import re
import shutil

import pytest

from scitex_cv._intake._files import append_jsonl, read_jsonl, sha256_of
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


def test_two_papers_whose_hashes_begin_alike_are_both_staged(config, make_pdf, said):
    # Arrange -- the staged one has the same eight digits, and no others.
    path = make_pdf(config.raw / "nas/a.pdf")
    digest = sha256_of(path)
    other = f"20200101-000000_{digest[:8]}.pdf"
    make_pdf(config.staging / other, mark=70)
    append_jsonl(
        config.manifest, {"staged": other, "sha256": digest[:8] + "0" * 56, "pages": []}
    )
    # Act
    counts = stage(config, said.append)
    # Assert
    assert (counts["staged"], len(list(config.staging.iterdir()))) == (1, 2)


@pytest.mark.parametrize(
    "name, noted",
    [(b"\x8f\x91.pdf", "\\x8f\\x91.pdf"), (b"a\nb.pdf", "a\nb.pdf")],
    ids=["sjis", "newline"],
)
def test_any_name_a_file_system_allows_is_staged(config, make_pdf, said, name, noted):
    # Arrange
    path = make_pdf(config.raw / "nas/x.pdf")
    path.rename(path.with_name(os.fsdecode(name)))
    # Act
    stage(config, said.append)
    # Assert
    assert [row["source_name"] for row in read_jsonl(config.manifest)] == [noted]


def test_pages_are_counted_once_pymupdf_is_there(config, make_pdf, said):
    # Arrange -- the row a run without the library wrote.
    path = make_pdf(config.staging / "20200101-000000_00000000.pdf", pages=2)
    row = {"staged": path.name, "sha256": sha256_of(path), "source_name": "a.pdf"}
    missing = {"page_count": None, "pages": None, "observe_error": "ImportError: x"}
    append_jsonl(config.manifest, {**row, **missing})
    config.raw.mkdir()
    # Act
    stage(config, said.append)
    # Assert
    assert read_jsonl(config.manifest)[-1]["page_count"] == 2
