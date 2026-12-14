#!/usr/bin/env python3
# File: src/scitex_cv/benchmark/_fax.py
"""FAX and scan degradation with recorded parameters.

Group 3 FAX sends 1-bit pages at 200 dpi across, and either 200 lpi (fine)
or ~100 lpi (standard) down. A received standard-mode page therefore has
every scan line doubled. On top of that come skew from the sheet feeder,
thresholding that thins or thickens strokes, speckle, and transmission
errors that drop or blacken whole scan lines.

Every function takes an explicit ``numpy.random.Generator`` and
:func:`degrade` returns the parameters it drew, so each page's degradation
is part of its ground truth.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Tuple

import cv2
import numpy as np

LEVELS = ("scan", "fax_fine", "fax_standard", "fax_poor")


@dataclass(frozen=True)
class FaxParams:
    level: str
    skew_deg: float
    vertical_lpi: int  # 200 (fine) or 100 (standard)
    binarize: bool
    threshold: int
    blur_sigma: float
    speckle: float  # fraction of pixels flipped
    n_line_errors: int
    n_band_shifts: int

    def to_dict(self) -> dict:
        return asdict(self)


def sample_params(level: str, rng: np.random.Generator) -> FaxParams:
    """Draw degradation parameters for one of :data:`LEVELS`."""
    if level == "scan":
        return FaxParams(
            level,
            float(rng.normal(0, 0.3)),
            200,
            False,
            0,
            float(rng.uniform(0.3, 0.7)),
            0.0,
            0,
            0,
        )
    if level == "fax_fine":
        return FaxParams(
            level,
            float(rng.uniform(-1, 1)),
            200,
            True,
            int(rng.integers(150, 180)),
            float(rng.uniform(0.4, 0.8)),
            float(rng.uniform(0.0003, 0.001)),
            int(rng.integers(0, 2)),
            0,
        )
    if level == "fax_standard":
        return FaxParams(
            level,
            float(rng.uniform(-1.5, 1.5)),
            100,
            True,
            int(rng.integers(140, 185)),
            float(rng.uniform(0.5, 1.0)),
            float(rng.uniform(0.0008, 0.002)),
            int(rng.integers(0, 3)),
            int(rng.integers(0, 2)),
        )
    if level == "fax_poor":
        return FaxParams(
            level,
            float(rng.uniform(-2.5, 2.5)),
            100,
            True,
            int(rng.choice([int(rng.integers(105, 130)), int(rng.integers(195, 215))])),
            float(rng.uniform(0.9, 1.5)),
            float(rng.uniform(0.003, 0.007)),
            int(rng.integers(2, 7)),
            int(rng.integers(1, 4)),
        )
    raise ValueError(f"level must be one of {LEVELS}, got {level!r}")


def skew(gray: np.ndarray, degrees: float) -> Tuple[np.ndarray, np.ndarray]:
    """Rotate about the page centre on white; return image and 2x3 affine."""
    h, w = gray.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), degrees, 1.0)
    out = cv2.warpAffine(
        gray,
        m,
        (w, h),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=255,
    )
    return out, m


def standard_mode(gray: np.ndarray) -> np.ndarray:
    """Keep every other scan line and double it (100 lpi received as 200)."""
    h = gray.shape[0]
    return np.repeat(gray[::2], 2, axis=0)[:h]


def binarize(gray: np.ndarray, threshold: int) -> np.ndarray:
    return np.where(gray < threshold, 0, 255).astype(np.uint8)


def speckle(img: np.ndarray, fraction: float, rng: np.random.Generator) -> np.ndarray:
    """Flip a random ``fraction`` of pixels, mostly to black (dust, toner)."""
    out = img.copy()
    n = int(out.size * fraction)
    if n == 0:
        return out
    ys = rng.integers(0, out.shape[0], n)
    xs = rng.integers(0, out.shape[1], n)
    out[ys, xs] = np.where(rng.random(n) < 0.8, 0, 255).astype(np.uint8)
    return out


def line_errors(img: np.ndarray, n: int, rng: np.random.Generator) -> np.ndarray:
    """Black or dropped (white) scan lines across the page width."""
    out = img.copy()
    for _ in range(n):
        y = int(rng.integers(0, out.shape[0] - 3))
        t = int(rng.integers(1, 4))
        out[y : y + t] = 0 if rng.random() < 0.5 else 255
    return out


def band_shifts(img: np.ndarray, n: int, rng: np.random.Generator) -> np.ndarray:
    """Shift a horizontal band sideways, as when a scan line resyncs late."""
    out = img.copy()
    for _ in range(n):
        y = int(rng.integers(0, out.shape[0] - 40))
        t = int(rng.integers(4, 30))
        out[y : y + t] = np.roll(out[y : y + t], int(rng.integers(-12, 13)), axis=1)
    return out


def degrade(
    rgb: np.ndarray,
    params: FaxParams,
    rng: np.random.Generator,
) -> Tuple[np.ndarray, np.ndarray]:
    """Apply ``params`` to an RGB page; return (grayscale page, 2x3 affine).

    The affine maps clean-page coordinates to degraded-page coordinates.
    """
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    if params.blur_sigma > 0:
        gray = cv2.GaussianBlur(gray, (0, 0), params.blur_sigma)
    gray, m = skew(gray, params.skew_deg)
    if params.vertical_lpi == 100:
        gray = standard_mode(gray)
    if params.binarize:
        gray = binarize(gray, params.threshold)
    gray = speckle(gray, params.speckle, rng)
    gray = line_errors(gray, params.n_line_errors, rng)
    gray = band_shifts(gray, params.n_band_shifts, rng)
    return gray, m


# EOF
