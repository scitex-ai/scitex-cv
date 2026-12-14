#!/usr/bin/env python3
# File: src/scitex_cv/benchmark/_fonts.py
"""Locate a Japanese-capable font for rendering synthetic pages.

A benchmark page is only reproducible if the font is pinned, so the font file
and its face name are recorded in every generated set's manifest. Fonts are
searched in a fixed order; pass an explicit path to override.

Noto CJK and IPA fonts are SIL OFL / IPA-licensed, so images rendered with
them may be redistributed.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

from PIL import ImageFont

# (path, preferred family substring) in search order.
_CANDIDATES = (
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "JP"),
    ("/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc", "JP"),
    ("/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc", "JP"),
    ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc", "JP"),
    ("/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf", ""),
    ("/usr/share/fonts/truetype/fonts-japanese-gothic.ttf", ""),
    ("/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc", ""),
    ("C:/Windows/Fonts/msgothic.ttc", ""),
)


@dataclass(frozen=True)
class FontSpec:
    """A pinned font face: file path, collection index and content hash."""

    path: Optional[str]
    index: int = 0
    name: str = "PIL default"
    sha256: Optional[str] = None

    @property
    def supports_japanese(self) -> bool:
        return self.path is not None

    def load(self, size: int) -> ImageFont.ImageFont:
        """Return a font object at ``size`` pixels."""
        if self.path is None:
            return ImageFont.load_default(size=size)
        return ImageFont.truetype(self.path, size, index=self.index)

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "index": self.index,
            "name": self.name,
            "sha256": self.sha256,
        }


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _pick_face(path: str, prefer: str) -> FontSpec:
    """Pick the face of a (possibly multi-face) font file matching ``prefer``."""
    for index in range(16):
        try:
            family, style = ImageFont.truetype(path, 12, index=index).getname()
        except OSError:
            break
        if prefer in family and "Mono" not in family:
            return FontSpec(path, index, f"{family} {style}", _sha256(path))
    family, style = ImageFont.truetype(path, 12, index=0).getname()
    return FontSpec(path, 0, f"{family} {style}", _sha256(path))


def find_japanese_font(
    path: Optional[str] = None,
    candidates: Iterable = _CANDIDATES,
) -> Optional[FontSpec]:
    """Return a :class:`FontSpec` for a Japanese font, or None when none exists.

    Parameters
    ----------
    path : str, optional
        Explicit font file. Raises FileNotFoundError when it does not exist,
        rather than silently falling back to another font.
    candidates : iterable of (path, family-substring)
        Search order used when ``path`` is not given.
    """
    if path is not None:
        if not Path(path).is_file():
            raise FileNotFoundError(f"font not found: {path}")
        return _pick_face(str(path), "JP")
    for cand, prefer in candidates:
        if Path(cand).is_file():
            return _pick_face(cand, prefer)
    return None


def default_font() -> FontSpec:
    """Pillow's built-in font: Latin only, used by tests on font-less hosts."""
    return FontSpec(path=None)


# EOF
