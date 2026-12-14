#!/usr/bin/env python3
# File: src/scitex_cv/benchmark/_generate.py
"""Write a fixed, seeded synthetic set to disk.

Layout of a set directory::

    manifest.json          seed, split, versions, font, per-page sha256
    forms/<layout>.png     blank form (what a survey office owns)
    forms/<layout>.json    field and option boxes for that form
    pages/<page_id>.png    degraded page (the engine input)
    truth/<page_id>.json   ground truth + degradation parameters

Each form (one respondent) is rendered once and degraded at every level, so
levels are paired: a score difference between levels is the effect of the
degradation, not of different content. Every form draws from its own child
seed, so page ``f007_*`` is identical whatever ``n_forms`` is.

Use the ``dev`` split for developing engines and prompts and the ``test``
split only for reporting; the two splits never share a seed.
"""

from __future__ import annotations

import hashlib
import json
import platform
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Optional, Sequence

import cv2
import numpy as np

from . import _fax, _form
from ._content import sample_answers
from ._fonts import FontSpec, find_japanese_font

SET_NAME = "jbiz-synth"
SET_VERSION = "1"
SPLIT_SEEDS = {"test": 20261214, "dev": 31415926}


def _ver(pkg: str) -> Optional[str]:
    try:
        return version(pkg)
    except PackageNotFoundError:
        return None


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_png(path: Path, gray: np.ndarray) -> None:
    if not cv2.imwrite(str(path), gray):
        raise OSError(f"could not write {path}")


def generate_set(
    out_dir,
    n_forms: int = 50,
    split: str = "test",
    levels: Sequence[str] = _fax.LEVELS,
    font: Optional[FontSpec] = None,
    seed: Optional[int] = None,
) -> dict:
    """Generate ``n_forms * len(levels)`` pages and return the manifest.

    Parameters
    ----------
    out_dir : path
        Created if missing. Existing pages with the same ids are overwritten.
    split : {"test", "dev"}
        Selects the seed. Ignored when ``seed`` is given.
    font : FontSpec, optional
        Defaults to :func:`find_japanese_font`; raises if none is installed,
        since a Japanese set rendered without Japanese glyphs is meaningless.
    """
    if split not in SPLIT_SEEDS and seed is None:
        raise ValueError(f"split must be one of {sorted(SPLIT_SEEDS)}")
    for level in levels:
        if level not in _fax.LEVELS:
            raise ValueError(f"unknown level {level!r}")
    font = font or find_japanese_font()
    if font is None:
        raise RuntimeError(
            "no Japanese font found; install fonts-noto-cjk or pass font=FontSpec"
        )
    seed = SPLIT_SEEDS[split] if seed is None else int(seed)
    out = Path(out_dir)
    for sub in ("forms", "pages", "truth"):
        (out / sub).mkdir(parents=True, exist_ok=True)

    for layout in _form.LAYOUTS:
        blank, lay, _ = _form.render_sheet(layout, font, None)
        _write_png(out / "forms" / f"{layout}.png", _form.to_gray(blank))
        (out / "forms" / f"{layout}.json").write_text(
            json.dumps(lay.to_dict(), ensure_ascii=False, indent=1)
        )

    pages = []
    children = np.random.SeedSequence(seed).spawn(n_forms)
    for k, child in enumerate(children):
        content_seq, *level_seqs = child.spawn(1 + len(_fax.LEVELS))
        rng = np.random.default_rng(content_seq)
        layout = _form.LAYOUTS[int(rng.integers(len(_form.LAYOUTS)))]
        answers = sample_answers(rng)
        rgb, _, truth = _form.render_sheet(layout, font, answers, rng)
        for level in levels:
            lrng = np.random.default_rng(level_seqs[_fax.LEVELS.index(level)])
            params = _fax.sample_params(level, lrng)
            gray, affine = _fax.degrade(rgb, params, lrng)
            page_id = f"f{k:03d}_{level}"
            png = out / "pages" / f"{page_id}.png"
            _write_png(png, gray)
            record = dict(
                truth,
                page_id=page_id,
                form_index=k,
                level=level,
                degradation=params.to_dict(),
                affine_clean_to_page=np.round(affine, 6).tolist(),
            )
            (out / "truth" / f"{page_id}.json").write_text(
                json.dumps(record, ensure_ascii=False, indent=1)
            )
            pages.append(
                {
                    "page_id": page_id,
                    "layout": layout,
                    "level": level,
                    "image": f"pages/{page_id}.png",
                    "sha256": _sha256(png),
                }
            )

    manifest = {
        "set": SET_NAME,
        "set_version": SET_VERSION,
        "split": split,
        "seed": seed,
        "n_forms": n_forms,
        "levels": list(levels),
        "n_pages": len(pages),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "font": font.to_dict(),
        "versions": {
            p: _ver(p)
            for p in ("scitex-cv", "numpy", "opencv-python-headless", "Pillow")
        }
        | {"python": platform.python_version()},
        "forms": {
            lay: {"image": f"forms/{lay}.png", "layout": f"forms/{lay}.json"}
            for lay in _form.LAYOUTS
        },
        "pages": pages,
        "license": "CC BY 4.0 (synthetic; font: SIL OFL / IPA licence)",
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1)
    )
    return manifest


def load_set(set_dir) -> dict:
    """Read a set's manifest and verify every page against its sha256."""
    root = Path(set_dir)
    manifest = json.loads((root / "manifest.json").read_text())
    for page in manifest["pages"]:
        if _sha256(root / page["image"]) != page["sha256"]:
            raise ValueError(f"page {page['page_id']} does not match its sha256")
    manifest["root"] = str(root)
    return manifest


# EOF
