#!/usr/bin/env python3
# File: src/scitex_cv/benchmark/_handwriting.py
"""Stroke-based synthetic handwriting: digits and hand-drawn circles.

Each digit is a set of polylines in a unit box. A writer style (slant, width,
jitter) is sampled once per page so one respondent writes consistently, and
every glyph gets its own small random affine and point jitter. This is a
parametric approximation of handwriting, not a model of real writers; the
benchmark reports it as "synthetic stroke digits".

All randomness comes from the ``numpy.random.Generator`` passed in.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Sequence, Tuple

import cv2
import numpy as np

# Unit-box strokes (x right, y down, 0..1). Curves are sampled densely enough
# that jitter + smoothing reads as a pen line.


def _arc(cx, cy, rx, ry, a0, a1, n=24):
    t = np.linspace(np.deg2rad(a0), np.deg2rad(a1), n)
    return np.stack([cx + rx * np.cos(t), cy + ry * np.sin(t)], axis=1)


_DIGITS = {
    "0": [_arc(0.5, 0.5, 0.32, 0.46, -90, 275, 40)],
    "1": [np.array([[0.35, 0.2], [0.55, 0.04], [0.55, 0.96]])],
    "2": [
        np.vstack(
            [_arc(0.5, 0.3, 0.3, 0.26, 200, 380, 20), [[0.2, 0.95], [0.85, 0.95]]]
        )
    ],
    "3": [
        _arc(0.5, 0.28, 0.28, 0.24, 210, 450, 20),
        _arc(0.5, 0.72, 0.32, 0.25, 270, 510, 20),
    ],
    "4": [np.array([[0.65, 0.96], [0.65, 0.04], [0.12, 0.68], [0.9, 0.68]])],
    "5": [
        np.vstack(
            [
                [[0.8, 0.05], [0.28, 0.05], [0.24, 0.45]],
                _arc(0.5, 0.66, 0.32, 0.3, 230, 500, 22),
            ]
        )
    ],
    "6": [
        np.vstack(
            [
                _arc(0.6, 0.5, 0.35, 0.46, 270, 180, 12),
                _arc(0.5, 0.7, 0.3, 0.26, 180, 540, 30),
            ]
        )
    ],
    "7": [np.array([[0.15, 0.05], [0.85, 0.05], [0.42, 0.96]])],
    "8": [
        _arc(0.5, 0.27, 0.26, 0.23, 90, 450, 28),
        _arc(0.5, 0.73, 0.32, 0.25, -90, 270, 30),
    ],
    "9": [
        np.vstack([_arc(0.5, 0.3, 0.3, 0.26, 0, 360, 30), [[0.8, 0.3], [0.72, 0.96]]])
    ],
    "-": [np.array([[0.2, 0.5], [0.8, 0.5]])],
}

DIGITS = tuple(k for k in _DIGITS if k.isdigit())


@dataclass(frozen=True)
class WriterStyle:
    """Per-respondent handwriting parameters."""

    slant: float  # shear factor, positive leans right
    width: int  # pen width in px
    jitter: float  # point jitter as a fraction of glyph height
    ink: Tuple[int, int, int]  # RGB

    @classmethod
    def sample(cls, rng: np.random.Generator) -> "WriterStyle":
        inks = [(20, 20, 30), (25, 35, 110), (40, 40, 40)]
        return cls(
            slant=float(rng.uniform(-0.05, 0.3)),
            width=int(rng.integers(2, 5)),
            jitter=float(rng.uniform(0.01, 0.035)),
            ink=inks[int(rng.integers(len(inks)))],
        )


def _smooth(points: np.ndarray, passes: int = 2) -> np.ndarray:
    for _ in range(passes):
        if len(points) < 3:
            return points
        mid = (points[:-2] + 2 * points[1:-1] + points[2:]) / 4.0
        points = np.vstack([points[:1], mid, points[-1:]])
    return points


def _densify(points: np.ndarray, step: float = 0.04) -> np.ndarray:
    out = [points[0]]
    for a, b in zip(points[:-1], points[1:]):
        n = max(1, int(np.ceil(np.linalg.norm(b - a) / step)))
        for k in range(1, n + 1):
            out.append(a + (b - a) * k / n)
    return np.asarray(out)


def glyph_strokes(
    char: str,
    box: Tuple[int, int, int, int],
    style: WriterStyle,
    rng: np.random.Generator,
) -> List[np.ndarray]:
    """Return pixel polylines for one handwritten ``char`` inside ``box``.

    ``box`` is (x, y, w, h). The glyph is placed with a random scale and
    offset so it does not sit perfectly centred, as real entries don't.
    """
    if char not in _DIGITS:
        raise ValueError(f"no stroke template for {char!r}")
    x, y, w, h = box
    gh = h * rng.uniform(0.62, 0.82)
    gw = gh * rng.uniform(0.5, 0.66)
    ox = x + (w - gw) / 2 + rng.normal(0, w * 0.05)
    oy = y + (h - gh) / 2 + rng.normal(0, h * 0.04)
    shear = style.slant + rng.normal(0, 0.05)
    rot = np.deg2rad(rng.normal(0, 3))
    c, s = np.cos(rot), np.sin(rot)
    strokes = []
    for stroke in _DIGITS[char]:
        p = _densify(np.asarray(stroke, dtype=float))
        p = p + rng.normal(0, style.jitter, p.shape)
        p = _smooth(p)
        p[:, 0] = p[:, 0] + shear * (1.0 - p[:, 1])
        p = (p - 0.5) @ np.array([[c, -s], [s, c]]).T + 0.5
        strokes.append(np.stack([ox + p[:, 0] * gw, oy + p[:, 1] * gh], axis=1))
    return strokes


def draw_strokes(
    img: np.ndarray,
    strokes: Sequence[np.ndarray],
    style: WriterStyle,
) -> None:
    """Draw polylines onto an RGB uint8 image in place (anti-aliased)."""
    for stroke in strokes:
        pts = np.round(stroke * 4).astype(np.int32).reshape(-1, 1, 2)
        cv2.polylines(img, [pts], False, style.ink, style.width, cv2.LINE_AA, shift=2)


def write_digits(
    img: np.ndarray,
    text: str,
    box: Tuple[int, int, int, int],
    style: WriterStyle,
    rng: np.random.Generator,
) -> None:
    """Write a digit string free-hand across ``box`` (no per-digit cells)."""
    x, y, w, h = box
    cell = min(h * 0.62, w / max(len(text), 1))
    start = x + rng.uniform(0.02, 0.15) * w
    for k, ch in enumerate(text):
        cx = start + k * cell * rng.uniform(0.92, 1.05)
        draw_strokes(
            img, glyph_strokes(ch, (int(cx), y, int(cell), h), style, rng), style
        )


def circle_strokes(
    box: Tuple[int, int, int, int],
    rng: np.random.Generator,
) -> np.ndarray:
    """A hand-drawn loop around ``box``: overshoot, wobble, slight tilt."""
    x, y, w, h = box
    cx = x + w / 2 + rng.normal(0, w * 0.04)
    cy = y + h / 2 + rng.normal(0, h * 0.06)
    rx = w / 2 * rng.uniform(1.06, 1.22)
    ry = h / 2 * rng.uniform(1.7, 2.3)
    start = rng.uniform(0, 360)
    sweep = rng.uniform(330, 400)
    t = np.deg2rad(np.linspace(start, start + sweep, 60))
    wobble = 1 + np.cumsum(rng.normal(0, 0.008, t.size))
    tilt = np.deg2rad(rng.normal(0, 6))
    px = rx * wobble * np.cos(t)
    py = ry * wobble * np.sin(t)
    c, s = np.cos(tilt), np.sin(tilt)
    return np.stack([cx + c * px - s * py, cy + s * px + c * py], axis=1)


# EOF
