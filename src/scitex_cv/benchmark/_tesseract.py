#!/usr/bin/env python3
# File: src/scitex_cv/benchmark/_tesseract.py
"""Deterministic baseline: form registration + Tesseract + ink-based OMR.

This is how a careful non-learning pipeline reads a known form:

1. register the received page to the blank form (OpenCV ECC, affine);
2. subtract the form's own printed ink, leaving only what was written;
3. read text fields and digit cells with Tesseract (``tesseract`` CLI via
   stdin, no Python binding needed);
4. call an option circled when enough new ink surrounds it.

Thresholds are fixed constants chosen on the ``dev`` split; they are recorded
in :meth:`TesseractEngine.info` so a run states exactly what it used.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from ._engine import PageInput, PageResult

_DIGITS = "0123456789-"


def tesseract_version(binary: str = "tesseract") -> Optional[str]:
    path = shutil.which(binary)
    if path is None:
        return None
    out = subprocess.run(
        [path, "--version"], capture_output=True, text=True, timeout=30
    )
    first = (out.stdout or out.stderr).splitlines()[0]
    return first.split()[-1]


def run_tesseract(
    gray: np.ndarray,
    lang: str,
    psm: int,
    whitelist: Optional[str] = None,
    binary: str = "tesseract",
) -> Tuple[str, Optional[float]]:
    """OCR an image; return (text, mean word confidence in [0,1] or None)."""
    ok, png = cv2.imencode(".png", gray)
    if not ok:
        raise ValueError("could not encode image")
    cmd = [binary, "stdin", "stdout", "-l", lang, "--psm", str(psm)]
    if whitelist:
        cmd += ["-c", f"tessedit_char_whitelist={whitelist}"]
    cmd += ["tsv"]
    proc = subprocess.run(
        cmd,
        input=png.tobytes(),
        capture_output=True,
        timeout=120,
        env={"OMP_THREAD_LIMIT": "1", "PATH": "/usr/bin:/bin"},
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode(errors="replace")[-400:])
    lines: Dict[tuple, List[str]] = {}
    confs = []
    for row in proc.stdout.decode("utf-8", errors="replace").splitlines()[1:]:
        cols = row.split("\t")
        if len(cols) < 12 or cols[0] != "5" or not cols[11].strip():
            continue
        lines.setdefault((int(cols[2]), int(cols[3]), int(cols[4])), []).append(
            cols[11]
        )
        confs.append(float(cols[10]))
    text = "\n".join(
        "".join(words) if _is_cjk(words) else " ".join(words)
        for _, words in sorted(lines.items())
    )
    return text, (float(np.mean(confs)) / 100.0 if confs else None)


def _is_cjk(words: List[str]) -> bool:
    return any(re.search(r"[぀-ヿ一-鿿]", w) for w in words)


def register(
    page: np.ndarray, form: np.ndarray, scale: float = 0.25
) -> Optional[np.ndarray]:
    """Affine warp mapping form coordinates to page coordinates, or None."""

    def prep(img):
        small = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        return cv2.GaussianBlur(small, (0, 0), 1.5).astype(np.float32) / 255.0

    warp = np.eye(2, 3, dtype=np.float32)
    criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-6)
    try:
        _, warp = cv2.findTransformECC(
            prep(form), prep(page), warp, cv2.MOTION_AFFINE, criteria, None, 5
        )
    except cv2.error:
        return None
    warp[:, 2] /= scale
    return warp


class TesseractEngine:
    """Template-aware deterministic reader built on the Tesseract CLI."""

    name = "tesseract-template"

    def __init__(
        self,
        lang: str = "jpn",
        page_psm: int = 3,
        binary: str = "tesseract",
        omr_threshold: float = 0.22,
        blank_ink: float = 0.012,
    ):
        self.lang = lang
        self.page_psm = page_psm
        self.binary = binary
        self.omr_threshold = omr_threshold  # new-ink fraction of an option's ring
        self.blank_ink = blank_ink  # new-ink fraction below which a cell is blank

    def info(self) -> dict:
        return {
            "name": self.name,
            "engine": "tesseract",
            "version": tesseract_version(self.binary),
            "lang": self.lang,
            "page_psm": self.page_psm,
            "omr_threshold": self.omr_threshold,
            "blank_ink": self.blank_ink,
            "opencv": cv2.__version__,
            "deterministic": True,
        }

    # -- helpers ---------------------------------------------------------
    @staticmethod
    def _new_ink(aligned: np.ndarray, form: np.ndarray) -> np.ndarray:
        """Binary mask of ink present on the page but not on the blank form."""
        page_ink = (aligned < 128).astype(np.uint8)
        form_ink = cv2.dilate((form < 160).astype(np.uint8), np.ones((7, 7), np.uint8))
        new = page_ink & (1 - form_ink)
        return cv2.medianBlur(new * 255, 3) > 0  # drop isolated speckle

    @staticmethod
    def _crop(img: np.ndarray, box, inset: int = 0) -> np.ndarray:
        x, y, w, h = (int(v) for v in box)
        return img[max(y + inset, 0) : y + h - inset, max(x + inset, 0) : x + w - inset]

    def _read_digits(self, ink, box) -> Tuple[str, Optional[float]]:
        """Read handwritten digits in ``box`` from the new-ink mask, as one line.

        Whole-box single-line reading (psm 7) beat per-cell single-character
        reading (psm 10) on the dev split, so digit boxes are read this way too.
        An inked box that yields no text gets confidence 0, so it is flagged.
        """
        crop = self._crop(ink, box, 4)
        if crop.size == 0 or crop.mean() < self.blank_ink:
            return "", 0.9
        img = np.where(crop, 0, 255).astype(np.uint8)
        img = cv2.copyMakeBorder(img, 30, 30, 30, 30, cv2.BORDER_CONSTANT, value=255)
        text, conf = run_tesseract(img, "eng", 7, _DIGITS, self.binary)
        text = re.sub(r"\s", "", text)
        return text, (conf if text else 0.0)

    def _read_omr(self, ink: np.ndarray, spec: dict) -> dict:
        scores = []
        for opt in spec["options"]:
            x, y, w, h = opt["bbox"]
            ring = (x - 22, y - int(h * 1.1), w + 44, int(h * 3.2))
            region = self._crop(ink, ring)
            scores.append(float(region.mean()) / 0.05 if region.size else 0.0)
        chosen = [k for k, s in enumerate(scores) if s > self.omr_threshold]
        margins = [abs(s - self.omr_threshold) / self.omr_threshold for s in scores]
        return {
            "answer": chosen,
            "confidence": float(min(1.0, min(margins))),
            "scores": [round(s, 4) for s in scores],
        }

    # -- engine contract -------------------------------------------------
    def read_page(self, page: PageInput) -> PageResult:
        text, _ = run_tesseract(page.image, self.lang, self.page_psm, None, self.binary)
        warp = register(page.image, page.form_image)
        result = PageResult(text=text, cost_usd=0.0, usage={"tesseract_calls": 1})
        if warp is None:
            result.error = "registration failed"
            return result
        h, w = page.form_image.shape
        aligned = cv2.warpAffine(
            page.image,
            warp,
            (w, h),
            flags=cv2.INTER_LINEAR + cv2.WARP_INVERSE_MAP,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=255,
        )
        ink = self._new_ink(aligned, page.form_image)
        form_ink = cv2.dilate(
            (page.form_image < 160).astype(np.uint8), np.ones((5, 5), np.uint8)
        )
        calls = 1
        for name, spec in page.layout["fields"].items():
            if spec["type"] == "text":
                # whiten the form's own lines so cell borders are not read
                crop = np.where(
                    self._crop(form_ink, spec["bbox"], 6) > 0,
                    255,
                    self._crop(aligned, spec["bbox"], 6),
                ).astype(np.uint8)
                value, conf = run_tesseract(crop, self.lang, 7, None, self.binary)
                value = value.strip()
                conf = conf if value else 0.0
            else:  # handwritten digits, boxed or free
                value, conf = self._read_digits(ink, spec["bbox"])
            calls += 1
            result.fields[name] = {"value": value, "confidence": conf}
        for qid, spec in page.layout["omr"].items():
            result.omr[qid] = self._read_omr(ink, spec)
        result.usage["tesseract_calls"] = calls
        return result


# EOF
