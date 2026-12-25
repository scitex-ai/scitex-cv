"""Atomic writes and tolerant reads (real files)."""

import json
from contextlib import suppress

import pytest

from scitex_cv._intake._files import (
    append_jsonl,
    load_object,
    read_jsonl,
    write_atomic,
)

WHOLE = json.dumps({"text": "日本語の書類"}, ensure_ascii=False).encode()
CASES = {
    "inside a character": WHOLE[: WHOLE.index("書".encode()) + 1],
    "inside the JSON": WHOLE[:12],
    "empty": b"",
    "not an object": b"[1, 2]",
}


@pytest.mark.parametrize("name", CASES)
def test_a_damaged_file_reads_as_none(tmp_path, name):
    # Arrange
    path = tmp_path / "x.json"
    path.write_bytes(CASES[name])
    # Act
    found = load_object(path)
    # Assert
    assert found is None


def test_a_whole_file_reads_as_its_object(tmp_path):
    # Arrange
    path = tmp_path / "x.json"
    path.write_bytes(WHOLE)
    # Act
    found = load_object(path)
    # Assert
    assert found == {"text": "日本語の書類"}


def test_write_atomic_leaves_no_temporary_file(tmp_path):
    # Arrange
    path = tmp_path / "x.json"
    # Act
    write_atomic(path, "あ" * 10)
    # Assert
    assert [(p.name, p.read_text(encoding="utf-8")) for p in tmp_path.iterdir()] == [
        ("x.json", "あ" * 10)
    ]


def test_write_atomic_keeps_the_old_file_when_the_new_text_cannot_be_written(tmp_path):
    # Arrange -- a lone surrogate cannot be encoded, a real failure mid-write.
    path = tmp_path / "x.json"
    path.write_text("old", encoding="utf-8")
    # Act
    with suppress(UnicodeEncodeError):
        write_atomic(path, "new \ud800")
    # Assert
    assert path.read_text(encoding="utf-8") == "old"


def test_a_row_after_a_cut_off_row_is_on_its_own_line(tmp_path):
    # Arrange
    path = tmp_path / "log.jsonl"
    path.write_bytes(b'{"a": 1}\n' + '{"a": "書'.encode()[:-1])
    # Act
    append_jsonl(path, {"a": 3})
    # Assert
    assert read_jsonl(path) == [{"a": 1}, {"a": 3}]
