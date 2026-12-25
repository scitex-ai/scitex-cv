"""The second look, against a real HTTP server."""

import json
from contextlib import suppress

from scitex_cv._intake._bands import (
    MAX_BAND_ERROR_ATTEMPTS,
    band_pages,
    band_sidecar_for,
    is_settled,
    looks_layout,
    read_document_bands,
)

from .conftest import LAYOUT


def _alive():
    return True


def test_a_page_reads_in_bands(tmp_path, ocr, make_pdf):
    # Arrange
    path = make_pdf(tmp_path / "a.pdf")
    # Act
    pages = read_document_bands(path, ocr.url, [0], 3, _alive)
    # Assert
    assert (pages["0"]["status"], ocr.requests) == ("text", 3)


def test_the_bands_on_disk_are_not_read_again(tmp_path, ocr, make_pdf):
    # Arrange -- the record an interrupt after two of three bands leaves.
    path = make_pdf(tmp_path / "a.pdf")
    done = [{"band": i, "status": "text", "text": f"kept {i}"} for i in range(2)]
    entry = {"status": "partial", "partial": True, "bands": done, "band_count": 3}
    band_sidecar_for(path).write_text(json.dumps({"pages": {"0": entry}}))
    # Act
    pages = read_document_bands(path, ocr.url, [0], 3, _alive)
    # Assert
    assert (ocr.requests, pages["0"]["text"][:13]) == (1, "kept 0\nkept 1")


def test_layout_answers_are_no_text(tmp_path, ocr, make_pdf):
    # Arrange
    ocr.band = LAYOUT[:-5]  # cut off, so it does not parse
    path = make_pdf(tmp_path / "a.pdf")
    # Act
    pages = read_document_bands(path, ocr.url, [0], 3, _alive)
    # Assert
    assert pages["0"]["status"] == "unreadable"


def test_a_page_that_always_fails_is_given_up(tmp_path, ocr, make_pdf):
    # Arrange
    ocr.code = 500
    path = make_pdf(tmp_path / "a.pdf")
    # Act
    for _ in range(MAX_BAND_ERROR_ATTEMPTS + 2):
        read_document_bands(path, ocr.url, [0], 3, _alive)
    # Assert
    assert ocr.requests == MAX_BAND_ERROR_ATTEMPTS


def test_an_endpoint_that_is_down_is_not_counted_against_the_page(
    tmp_path, ocr, make_pdf
):
    # Arrange
    ocr.code = 500
    path = make_pdf(tmp_path / "a.pdf")
    # Act
    with suppress(ConnectionError):
        read_document_bands(path, ocr.url, [0], 3, lambda: False)
    # Assert
    assert band_pages(path) == {}


def test_a_partial_record_at_the_last_depth_is_not_settled():
    # Arrange
    entry = {"status": "partial", "partial": True, "band_count": 6}
    # Act
    settled = is_settled(entry, 6)
    # Assert
    assert settled is False


def test_a_deeper_record_is_not_begun_again_at_a_shallower_cut():
    # Arrange
    entry = {"status": "partial", "partial": True, "band_count": 6}
    # Act
    settled = is_settled(entry, 3)
    # Assert
    assert settled is True


def test_bands_of_another_depth_are_not_kept_after_an_error(tmp_path, ocr, make_pdf):
    # Arrange -- unread at three cuts, then the first of six fails.
    path = make_pdf(tmp_path / "a.pdf")
    ocr.band = LAYOUT
    read_document_bands(path, ocr.url, [0], 3, _alive)
    ocr.code = 500
    # Act
    pages = read_document_bands(path, ocr.url, [0], 6, _alive)
    # Assert
    assert (pages["0"]["band_count"], pages["0"]["bands"]) == (6, [])


def test_words_are_not_taken_for_layout():
    # Arrange
    body = "[1] a footnote"
    # Act
    found = looks_layout(body)
    # Assert
    assert found is False
