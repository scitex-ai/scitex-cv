"""A server that answers and reads nothing, against a paper it cannot digest."""

import json

import pytest

from scitex_cv import sidecar_path_for
from scitex_cv._document._sidecar import ladder_fingerprint
from scitex_cv._intake._worker import (
    document_pages,
    endpoint_reads,
    work_for,
    work_queue,
)
from scitex_cv._ocr_surya import SURYA_RENDER_LADDER

from .conftest import LAYOUT

NOTHING = {"empty": "", "layout": LAYOUT, "other words": "<p>Invoice</p>"}


@pytest.fixture
def config(configure):
    return configure()


def _unread(path):
    """The sidecar of a page that no rendering of the first look read."""
    page = {"index": 0, "status": "unreadable", "attempts": 6}
    ladder = ladder_fingerprint(SURYA_RENDER_LADDER)
    payload = {"sidecar_version": 1, "ladder_fingerprint": ladder, "pages": [page]}
    sidecar_path_for(path).write_text(json.dumps(payload))


def test_a_server_that_fails_pages_of_real_size_only_is_said(
    config, make_pdf, ocr, said
):
    # Arrange -- short of memory: a small picture is still answered.
    ocr.large_code = 500
    make_pdf(config.staging / "a_00000000.pdf")
    # Act
    report = work_queue(config, said.append)
    # Assert
    assert report.server_fails is True


@pytest.mark.parametrize("answer", ["empty", "layout"])
def test_a_server_that_answers_and_reads_nothing_is_said(
    config, make_pdf, ocr, said, answer
):
    # Arrange -- HTTP 200 for every page.
    ocr.whole = ocr.band = ocr.control = NOTHING[answer]
    make_pdf(config.staging / "a_00000000.pdf")
    # Act
    report = work_queue(config, said.append)
    # Assert
    assert report.server_fails is True


@pytest.mark.parametrize("answer", ["empty", "layout"])
def test_a_server_that_reads_nothing_settles_no_page(
    config, make_pdf, ocr, said, answer
):
    # Arrange
    ocr.whole = ocr.band = ocr.control = NOTHING[answer]
    path = make_pdf(config.staging / "a_00000000.pdf", pages=2)
    # Act
    work_queue(config, said.append)
    # Assert
    assert [page["status"] for page in document_pages(path)] == ["error", "error"]


@pytest.mark.parametrize("answer", ["empty", "layout"])
def test_a_second_look_by_a_server_that_reads_nothing_settles_no_page(
    config, make_pdf, ocr, said, answer
):
    # Arrange -- the server lost its model between the first look and this one.
    ocr.band = ocr.control = NOTHING[answer]
    path = make_pdf(config.staging / "a_00000000.pdf")
    _unread(path)
    # Act
    work_queue(config, said.append)
    # Assert
    assert work_for(path) == "bands"


@pytest.mark.parametrize("answer", NOTHING)
def test_the_words_of_the_test_page_must_come_back(ocr, answer):
    # Arrange
    ocr.whole = ocr.control = NOTHING[answer]
    # Act
    reads = endpoint_reads(ocr.url)
    # Assert
    assert reads is False


def test_a_page_without_words_is_settled_when_the_server_reads(
    config, make_pdf, ocr, said
):
    # Arrange -- a drawing: nothing comes back, and the test page does.
    ocr.whole = ""
    path = make_pdf(config.staging / "a_00000000.pdf")
    # Act
    report = work_queue(config, said.append)
    # Assert
    assert (document_pages(path)[0]["status"], report.server_fails) == ("blank", False)


def test_only_text_that_came_by_ocr_counts_as_read(config, make_pdf, said):
    # Arrange -- a text layer says nothing about the server.
    make_pdf(config.staging / "a_00000000.pdf", pages=2)
    make_pdf(config.staging / "b_00000001.pdf", text="a text layer")
    # Act
    report = work_queue(config, said.append)
    # Assert
    assert report.read == 2
