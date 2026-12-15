#!/usr/bin/env python3
"""TesseractEngine: TSV parsing (no binary needed) and a real recognition."""

import pytest

from scitex_cv._reading._tesseract import (
    TesseractEngine,
    _join,
    _parse_tsv,
    tesseract_languages,
)

HEADER = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"
TSV = "\n".join([
    HEADER,
    "5\t1\t1\t1\t1\t1\t10\t10\t40\t20\t90\t株式会社",
    "5\t1\t1\t1\t1\t2\t50\t10\t40\t20\t80\t山田",
    "5\t1\t1\t1\t2\t1\t10\t40\t40\t20\t60\tOrder",
    "5\t1\t1\t1\t2\t2\t50\t40\t40\t20\t60\t12",
    "4\t1\t1\t1\t2\t0\t10\t40\t80\t20\t-1\t",
])  # fmt: skip


def test_tsv_lines_join_japanese_without_spaces():
    # Arrange
    tsv = TSV
    # Act
    reading = _parse_tsv(tsv)
    # Assert
    assert reading.text == "株式会社山田\nOrder 12"


def test_tsv_confidence_is_character_weighted():
    # Arrange
    tsv = TSV
    # Act
    reading = _parse_tsv(tsv)
    # Assert
    assert reading.confidence == round((90 * 4 + 80 * 2 + 60 * 5 + 60 * 2) / 13, 1)


def test_empty_tsv_reads_as_nothing_with_zero_confidence():
    # Arrange
    tsv = HEADER
    # Act
    reading = _parse_tsv(tsv)
    # Assert
    assert (reading.text, reading.confidence) == ("", 0.0)


def test_join_keeps_spaces_around_latin_words():
    # Arrange
    words = ["注文", "No.", "12345"]
    # Act
    joined = _join(words)
    # Assert
    assert joined == "注文 No. 12345"


@pytest.mark.skipif("eng" not in tesseract_languages(), reason="no tesseract eng")
def test_real_engine_reads_a_printed_word():
    # Arrange
    import numpy as np

    cv2 = pytest.importorskip("cv2")
    image = np.full((120, 600, 3), 255, dtype=np.uint8)
    cv2.putText(image, "INVOICE 2026", (20, 80), cv2.FONT_HERSHEY_SIMPLEX, 2.0,
                (0, 0, 0), 4)  # fmt: skip
    # Act
    reading = TesseractEngine(lang="eng").recognize(image, single_line=True)
    # Assert
    assert reading.text == "INVOICE 2026"


if __name__ == "__main__":
    import os

    pytest.main([os.path.abspath(__file__), "-v"])

# EOF
