"""The queue: order, budget, damaged sidecars, failing documents."""

import json
import os
import time

import pytest

from scitex_cv import sidecar_path_for
from scitex_cv._document._sidecar import ladder_fingerprint
from scitex_cv._intake._bands import band_pages, band_sidecar_for
from scitex_cv._intake._files import append_jsonl, load_object
from scitex_cv._intake._worker import (
    STALLED,
    document_pages,
    queue,
    work_for,
    work_queue,
)
from scitex_cv._ocr_surya import SURYA_RENDER_LADDER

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


def test_a_server_that_refuses_everything_is_said(config, make_pdf, ocr, said):
    # Arrange -- it listens, and a document with a text layer still works.
    ocr.code = 500
    make_pdf(config.staging / "a_00000000.pdf")
    make_pdf(config.staging / "b_00000001.pdf", text="a text layer")
    # Act
    report = work_queue(config, said.append)
    # Assert
    assert report.server_fails is True


def test_a_server_that_refuses_everything_retires_no_page(config, make_pdf, ocr, said):
    # Arrange -- a page that waits for its second look, and four bad runs.
    ocr.code = 500
    path = make_pdf(config.staging / "a_00000000.pdf")
    page = {"index": 0, "status": "unreadable", "attempts": 6}
    ladder = ladder_fingerprint(SURYA_RENDER_LADDER)
    payload = {"sidecar_version": 1, "ladder_fingerprint": ladder, "pages": [page]}
    sidecar_path_for(path).write_text(json.dumps(payload))
    # Act
    failing = [work_queue(config, said.append).server_fails for _ in range(4)]
    # Assert
    assert (failing, work_for(path)) == ([True] * 4, "bands")


def test_one_paper_the_server_cannot_digest_is_no_broken_server(
    config, make_pdf, ocr, said
):
    # Arrange -- the only document left, and it fails on every run.
    ocr.square_code = 500
    make_pdf(config.staging / "a_00000000.pdf", square=[0])
    # Act
    report = work_queue(config, said.append)
    # Assert
    assert (len(report.failed), report.server_fails) == (1, False)


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes everywhere")
def test_a_folder_that_cannot_be_written_is_no_fault_of_the_papers(
    config, make_pdf, said
):
    # Arrange
    make_pdf(config.staging / "a_00000000.pdf")
    config.staging.chmod(0o500)
    # Act
    report = work_queue(config, said.append)
    config.staging.chmod(0o700)
    # Assert
    assert report.install_fault == "PermissionError: Permission denied"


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
    # Arrange -- the thick one is taken first and needs four slow requests.
    config = configure(ocr={"endpoint": ocr.url, "slice_seconds": 3.0})
    ocr.delay = 1.0
    make_pdf(config.staging / "a_00000000.pdf", pages=4)
    make_pdf(config.staging / "b_00000001.pdf")
    # Act
    report = work_queue(config, said.append)
    # Assert
    assert (report.advanced, report.finished) == (1, 1)


def test_the_pages_read_before_the_slice_ended_are_kept(configure, make_pdf, ocr, said):
    # Arrange
    config = configure(ocr={"endpoint": ocr.url, "slice_seconds": 3.0})
    ocr.delay = 1.0
    path = make_pdf(config.staging / "a_00000000.pdf", pages=4)
    # Act
    work_queue(config, said.append)
    # Assert
    assert [p["status"] for p in document_pages(path)][::3] == ["text", "error"]


def _read_before(path, pages, failed):
    """The sidecar of a document of which one page got an HTTP 500."""
    entries = [
        {"index": i, "status": "text", "text": f"page {i}", "source": "ocr"}
        for i in range(pages)
    ]
    entries[failed] = {"index": failed, "status": "error", "detail": "HTTP Error 500"}
    sidecar_path_for(path).write_text(
        json.dumps({"sidecar_version": 1, "ladder_fingerprint": "", "pages": entries})
    )


def test_text_read_earlier_survives_a_slice_that_ends_in_a_reread(
    configure, make_pdf, ocr, said
):
    # Arrange -- page 1 of 5 is read again and takes longer than the slice.
    config = configure(ocr={"endpoint": ocr.url, "slice_seconds": 3.0})
    ocr.square_delay = 8.0
    path = make_pdf(config.staging / "a_00000000.pdf", pages=5, square=[1])
    _read_before(path, 5, failed=1)
    # Act
    work_queue(config, said.append)
    # Assert
    assert [p.get("text") for p in document_pages(path)] == [
        "page 0",
        None,
        "page 2",
        "page 3",
        "page 4",
    ]


@pytest.fixture
def hanging(configure, make_pdf, ocr, said):
    """After one run: the first page of the document never finished."""
    config = configure(ocr={"endpoint": ocr.url, "slice_seconds": 3.0})
    ocr.square_delay = 8.0
    path = make_pdf(config.staging / "a_00000000.pdf", pages=3, square=[0])
    report = work_queue(config, said.append, limit=1)
    return config, path, report


def test_a_page_that_hangs_does_not_keep_the_next_ones_unread(hanging, said):
    # Arrange
    config, path, _ = hanging
    # Act
    work_queue(config, said.append)
    # Assert
    assert [p["status"] for p in document_pages(path)] == ["error", "text", "text"]


def _set_page(path, index, **entry):
    payload = json.loads(sidecar_path_for(path).read_text())
    payload["pages"][index] = {"index": index, **entry}
    payload["ladder_fingerprint"] = ladder_fingerprint(SURYA_RENDER_LADDER)
    sidecar_path_for(path).write_text(json.dumps(payload))


@pytest.fixture
def two_bad(configure, make_pdf, ocr):
    """A document of which page 0 hangs every time, and all the rest is read."""
    config = configure(ocr={"endpoint": ocr.url, "slice_seconds": 3.0})
    ocr.square_delay = 8.0
    path = make_pdf(config.staging / "a_00000000.pdf", pages=3, square=[0])
    _read_before(path, 3, failed=2)
    return config, path


def test_two_pages_that_hang_do_not_keep_a_third_unread(configure, make_pdf, ocr, said):
    # Arrange -- pages 0 and 1 hang every time, page 2 got one HTTP 500.
    config = configure(ocr={"endpoint": ocr.url, "slice_seconds": 3.0})
    ocr.square_delay = 8.0
    path = make_pdf(config.staging / "a_00000000.pdf", pages=3, square=[0, 1])
    _read_before(path, 3, failed=2)
    for index in (0, 1):
        _set_page(path, index, status="error", detail="interrupted while being read")
    # Act
    for _ in range(4):
        work_queue(config, said.append)
    # Assert
    assert [p["status"] for p in document_pages(path)] == ["error", "error", "text"]


HANGS = {"status": "partial", "partial": True, "band_count": 3, "bands": []}
OTHER = {
    "failed once": {"status": "error", "band_count": 3, "error_attempts": 1},
    "waits for six bands": {"status": "unreadable", "band_count": 3, "bands": []},
}


@pytest.mark.parametrize("other", OTHER)
def test_two_bad_pages_do_not_block_each_other_in_the_second_look(two_bad, said, other):
    # Arrange -- the bands of page 0 hang, those of page 2 would read.
    config, path = two_bad
    for index in (0, 2):
        _set_page(path, index, status="unreadable")
    pages = {"0": HANGS, "2": OTHER[other]}
    band_sidecar_for(path).write_text(json.dumps({"pages": pages}))
    # Act
    for _ in range(2):
        work_queue(config, said.append)
    # Assert
    assert band_pages(path)["2"]["status"] == "text"


def test_a_turn_that_brought_nothing_is_not_called_progress(hanging):
    # Arrange
    _, path, report = hanging
    # Act
    found = (report.stuck, report.advanced)
    # Assert
    assert found == ([path.name], 0)


def test_a_document_that_did_not_advance_goes_behind_all_others(hanging, make_pdf):
    # Arrange -- even behind a document that waits for its second look.
    config, _, _ = hanging
    other = make_pdf(config.staging / "b_00000001.pdf")
    sidecar_path_for(other).write_text(json.dumps(UNREAD))
    # Act
    order = [path.name[0] for path, _ in queue(config)]
    # Assert
    assert order == ["b", "a"]


def test_a_document_that_advanced_again_is_no_longer_held_back(hanging, said):
    # Arrange
    config, _, _ = hanging
    # Act
    work_queue(config, said.append)
    # Assert
    assert load_object(config.state / STALLED) == {}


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
