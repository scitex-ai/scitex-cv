"""The queue: order, budget, damaged sidecars, failing documents."""

import json
import os
import time

import pytest

from scitex_cv import sidecar_path_for
from scitex_cv._intake._bands import band_pages, band_sidecar_for
from scitex_cv._intake._files import append_jsonl
from scitex_cv._intake._worker import document_pages, queue, work_for, work_queue

from .conftest import LAYOUT, closed_port

UNREAD = {"pages": [{"index": 0, "status": "unreadable"}]}
BANDS = json.dumps(
    {"pages": {"0": {"text": "日本語の書類"}}}, ensure_ascii=False
).encode()
CUTS = {
    "inside a character": BANDS[: BANDS.index("書".encode()) + 1],
    "inside the JSON": BANDS[:20],
    "empty": b"",
    "a list": b"[]",
}


@pytest.fixture
def config(configure):
    return configure()


@pytest.mark.parametrize("cut", CUTS)
def test_a_damaged_band_sidecar_means_bands_again(tmp_path, make_pdf, cut):
    # Arrange
    path = make_pdf(tmp_path / "a.pdf")
    sidecar_path_for(path).write_text(json.dumps(UNREAD))
    band_sidecar_for(path).write_bytes(CUTS[cut])
    # Act
    kind = work_for(path)
    # Assert
    assert kind == "bands"


@pytest.mark.parametrize("cut", CUTS)
def test_a_damaged_first_sidecar_means_reading_again(tmp_path, make_pdf, cut):
    # Arrange
    path = make_pdf(tmp_path / "a.pdf")
    sidecar_path_for(path).write_bytes(CUTS[cut])
    # Act
    kind = work_for(path)
    # Assert
    assert kind == "ocr"


def test_a_sidecar_of_the_predecessor_is_settled(tmp_path, make_pdf):
    # Arrange -- the exact forms the scripts before this package wrote.
    path = make_pdf(tmp_path / "a.pdf", pages=2)
    sidecar_path_for(path).write_text(
        json.dumps(
            {
                "sidecar_version": 1,
                "pages": [
                    {"index": 0, "status": "text", "text": "x"},
                    {"index": 1, "status": "unreadable", "text": None},
                ],
            }
        )
    )
    page = {"status": "unreadable", "text": None, "bands": [], "band_count": 6}
    band_sidecar_for(path).write_text(
        json.dumps({"document": "x", "bands": 3, "pages": {"1": page}})
    )
    # Act
    kind = work_for(path)
    # Assert
    assert kind is None


def test_the_run_repairs_a_sidecar_cut_inside_a_character(config, make_pdf, said):
    # Arrange
    path = make_pdf(config.staging / "a_00000000.pdf")
    sidecar_path_for(path).write_bytes(CUTS["inside a character"])
    # Act
    work_queue(config, said.append)
    # Assert
    assert document_pages(path)[0]["status"] == "text"


def test_unread_pages_get_their_second_look_in_the_same_run(
    config, make_pdf, ocr, said
):
    # Arrange
    ocr.whole = LAYOUT
    path = make_pdf(config.staging / "a_00000000.pdf")
    # Act
    work_queue(config, said.append)
    # Assert
    assert (band_pages(path)["0"]["status"], work_for(path)) == ("text", None)


def test_a_document_that_fails_does_not_stop_the_others(config, make_pdf, said):
    # Arrange
    config.staging.mkdir(parents=True)
    (config.staging / "a_00000000.pdf").write_bytes(b"this is no PDF")
    make_pdf(config.staging / "b_00000001.pdf")
    # Act
    report = work_queue(config, said.append)
    # Assert
    assert (list(report.failed), report.finished) == (["a_00000000.pdf"], 1)


def test_an_answer_the_server_refuses_fails_that_document_only(
    config, make_pdf, ocr, said
):
    # Arrange
    ocr.code = 500
    make_pdf(config.staging / "a_00000000.pdf")
    make_pdf(config.staging / "b_00000001.pdf", text="a text layer")
    # Act
    report = work_queue(config, said.append)
    # Assert
    assert (len(report.failed), report.finished, report.endpoint_down) == (1, 1, False)


def test_an_endpoint_that_is_down_is_said(configure, make_pdf, said):
    # Arrange
    down = f"http://127.0.0.1:{closed_port()}/v1/chat/completions"
    config = configure(ocr={"endpoint": down})
    make_pdf(config.staging / "a_00000000.pdf")
    # Act
    report = work_queue(config, said.append)
    # Assert
    assert (report.endpoint_down, report.failed) == (True, {})


def test_a_slice_ends_inside_a_document_and_the_next_one_is_read(
    configure, make_pdf, ocr, said
):
    # Arrange -- the thick one is taken first and needs three slow requests.
    config = configure(ocr={"endpoint": ocr.url, "slice_seconds": 1.0})
    ocr.delay = 0.45
    make_pdf(config.staging / "a_00000000.pdf", pages=4)
    make_pdf(config.staging / "b_00000001.pdf")
    # Act
    report = work_queue(config, said.append)
    # Assert
    assert (report.advanced, report.finished) == (1, 1)


def test_the_pages_read_before_the_slice_ended_are_kept(configure, make_pdf, ocr, said):
    # Arrange
    config = configure(ocr={"endpoint": ocr.url, "slice_seconds": 1.0})
    ocr.delay = 0.45
    path = make_pdf(config.staging / "a_00000000.pdf", pages=4)
    # Act
    work_queue(config, said.append)
    # Assert
    assert [p["status"] for p in document_pages(path)][::3] == ["text", "error"]


def test_a_spent_budget_stops_the_run(config, make_pdf, said):
    # Arrange
    make_pdf(config.staging / "a_00000000.pdf")
    # Act
    report = work_queue(config, said.append, budget=0)
    # Assert
    assert (report.pending, report.finished) == (1, 0)


def test_short_documents_come_first_and_worked_ones_go_to_the_back(config, make_pdf):
    # Arrange
    for name, pages in (("a", 9), ("b", 1), ("c", 1)):
        make_pdf(config.staging / f"{name}_00000000.pdf", mark=pages)
        append_jsonl(
            config.manifest, {"staged": f"{name}_00000000.pdf", "page_count": pages}
        )
    sidecar_path_for(config.staging / "b_00000000.pdf").write_text("{}")
    os.utime(config.staging / "a_00000000.pdf", (time.time(),) * 2)
    # Act
    order = [path.name[0] for path, _ in queue(config)]
    # Assert
    assert order == ["c", "a", "b"]


def test_a_page_that_failed_at_six_cuts_is_tried_there_again(
    config, make_pdf, ocr, said
):
    # Arrange
    path = make_pdf(config.staging / "a_00000000.pdf")
    sidecar_path_for(path).write_text(
        json.dumps(
            {
                "sidecar_version": 1,
                "ladder_fingerprint": "",
                "pages": UNREAD["pages"],
            }
        )
    )
    entry = {"status": "error", "band_count": 6, "error_attempts": 1, "bands": []}
    band_sidecar_for(path).write_text(json.dumps({"pages": {"0": entry}}))
    # Act
    work_queue(config, said.append)
    # Assert
    assert (ocr.requests, band_pages(path)["0"]["status"]) == (6, "text")


def test_left_over_partial_files_are_no_documents(config, make_pdf):
    # Arrange
    path = make_pdf(config.staging / "a_00000000.pdf")
    for ending in (".scitex-cv-ocr.json.partial", ".docs-bands.json.tmp.json"):
        path.with_name(path.name + ending).write_text("{")
    # Act
    found = queue(config)
    # Assert
    assert [p.name for p, _ in found] == ["a_00000000.pdf"]
