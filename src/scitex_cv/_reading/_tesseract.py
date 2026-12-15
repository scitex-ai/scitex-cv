#!/usr/bin/env python3
# File: src/scitex_cv/_reading/_tesseract.py
"""Deterministic OCR with the local ``tesseract`` command (Japanese + English).

Install: ``apt install tesseract-ocr tesseract-ocr-jpn`` (no Python
binding needed). The TSV output gives per-word confidence, from which the
reading's confidence is the character-weighted mean (0-100). Same image and
same tesseract version give the same reading.
"""

from __future__ import annotations

import functools
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from ._engines import OcrEngine, TextReading

__all__ = ["OcrWord", "TesseractEngine", "tesseract_languages"]

_INSTALL_HINT = "apt install tesseract-ocr tesseract-ocr-jpn"


@dataclass(frozen=True)
class OcrWord:
    text: str
    confidence: float  # 0-100
    box: tuple  # (left, top, right, bottom) in pixels
    line: tuple  # (page, block, paragraph, line) from tesseract


def _is_cjk(ch: str) -> bool:
    return ord(ch) > 0x2E7F


def _join(words) -> str:
    """Join words of a line: no space between CJK neighbours (Japanese has none)."""
    out = ""
    for word in words:
        if out and not (_is_cjk(out[-1]) and _is_cjk(word[0])):
            out += " "
        out += word
    return out


@functools.lru_cache(maxsize=4)
def tesseract_languages(binary: str = "tesseract") -> tuple:
    """Languages the local tesseract has data for (empty when not installed)."""
    if not shutil.which(binary):
        return ()
    proc = subprocess.run(
        [binary, "--list-langs"], capture_output=True, text=True, timeout=20
    )
    return tuple(x.strip() for x in proc.stdout.splitlines()[1:] if x.strip())


def _to_pil(image):
    from PIL import Image

    if isinstance(image, Image.Image):
        return image
    import numpy as np

    array = np.asarray(image)
    if array.ndim == 3 and array.shape[2] == 3:
        array = array[:, :, ::-1]  # cv2 BGR -> RGB
    return Image.fromarray(array)


class TesseractEngine(OcrEngine):
    """The local ``tesseract`` CLI; ``lang`` like ``"jpn+eng"``."""

    name = "tesseract"
    kind = "ocr"

    def __init__(self, lang: str = "jpn+eng", binary: str = "tesseract"):
        if not shutil.which(binary):
            raise RuntimeError(f"OCR needs tesseract: {_INSTALL_HINT}")
        missing = [x for x in lang.split("+") if x not in tesseract_languages(binary)]
        if missing:
            raise RuntimeError(
                f"tesseract has no data for {', '.join(missing)} "
                f"(apt install tesseract-ocr-{missing[0]})"
            )
        self.lang = lang
        self.binary = binary
        out = subprocess.run([binary, "--version"], capture_output=True, text=True)
        lines = (out.stdout or out.stderr).splitlines()
        self.version = lines[0].strip() if lines else ""

    def describe(self) -> dict:
        return {**super().describe(), "lang": self.lang}

    def recognize(self, image, *, lang=None, single_line=False, charset=None):
        cmd = [self.binary, "", "stdout", "-l", lang or self.lang,
               "--psm", "7" if single_line else "4",
               "-c", "preserve_interword_spaces=1"]  # fmt: skip
        if charset:
            cmd += ["-c", f"tessedit_char_whitelist={charset}"]
        with tempfile.TemporaryDirectory(prefix="scitex-cv-ocr-") as tmp:
            path = Path(tmp) / "page.png"
            _to_pil(image).save(path, dpi=(300, 300))
            cmd[1] = str(path)
            proc = subprocess.run(cmd + ["tsv"], capture_output=True, timeout=300)
        if proc.returncode != 0:
            tail = proc.stderr.decode("utf-8", "replace").strip()[-200:]
            raise RuntimeError(f"tesseract failed (rc={proc.returncode}): {tail}")
        return _parse_tsv(proc.stdout.decode("utf-8", "replace"))


def _parse_tsv(tsv: str) -> TextReading:
    words = []
    for row in tsv.splitlines()[1:]:
        cols = row.split("\t")
        if len(cols) < 12 or cols[0] != "5" or not cols[11].strip():
            continue
        left, top, width, height = (int(c) for c in cols[6:10])
        words.append(OcrWord(
            cols[11].strip(), max(0.0, float(cols[10])),
            (left, top, left + width, top + height),
            tuple(int(c) for c in cols[1:5]),
        ))  # fmt: skip
    lines: dict = {}
    for word in words:
        lines.setdefault(word.line, []).append(word.text)
    text = "\n".join(_join(parts) for parts in lines.values())
    chars = sum(len(w.text) for w in words)
    mean = sum(w.confidence * len(w.text) for w in words) / chars if chars else 0.0
    return TextReading(text=text, confidence=round(mean, 1), words=tuple(words))


# EOF
