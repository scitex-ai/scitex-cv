#!/usr/bin/env python3
# Timestamp: 2026-12-21
# File: src/scitex_cv/_tables/_models.py
"""Local model store for the table reader — never downloaded at call time.

RapidOCR and RapidTable fetch their ONNX weights from modelscope.cn the first
time they are constructed, into their own ``site-packages`` directory. That
is a network call hidden inside a read, which an in-house deploy cannot
allow. scitex-cv instead loads the four files below by explicit path from one
directory, and fails with the fix when one is missing. The only thing that
downloads is ``scitex-cv models fetch`` (:func:`fetch_models`), which checks
each file's SHA-256 before keeping it.

Directory, highest precedence first:

1. ``models_dir=`` argument
2. ``$SCITEX_CV_MODELS_DIR``
3. ``$SCITEX_DIR/cv/models`` (default ``~/.scitex/cv/models``)
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Union

ENV_MODELS_DIR = "SCITEX_CV_MODELS_DIR"

_RAPIDOCR = "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx"
_RAPIDTABLE = "https://www.modelscope.cn/models/RapidAI/RapidTable/resolve/v2.0.0"


@dataclass(frozen=True)
class ModelFile:
    role: str
    filename: str
    url: str
    sha256: str
    licence: str


#: Pinned to the URLs and hashes rapidocr 3.10 / rapid-table 3.0 ship in
#: their own ``default_models.yaml``.
MODEL_FILES: Dict[str, ModelFile] = {
    m.role: m
    for m in (
        ModelFile(
            "table",
            "slanet-plus.onnx",
            f"{_RAPIDTABLE}/slanet-plus.onnx",
            "d57a942af6a2f57d6a4a0372573c696a2379bf5857c45e2ac69993f3b334514b",
            "Apache-2.0 (PaddleOCR SLANet-plus)",
        ),
        ModelFile(
            "det",
            "PP-OCRv6_det_small.onnx",
            f"{_RAPIDOCR}/PP-OCRv6/det/PP-OCRv6_det_small.onnx",
            "090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f",
            "Apache-2.0 (PaddleOCR PP-OCRv6)",
        ),
        ModelFile(
            "rec",
            "PP-OCRv6_rec_small.onnx",
            f"{_RAPIDOCR}/PP-OCRv6/rec/PP-OCRv6_rec_small.onnx",
            "6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884",
            "Apache-2.0 (PaddleOCR PP-OCRv6, multilingual incl. Japanese)",
        ),
        ModelFile(
            "cls",
            "ch_ppocr_mobile_v2.0_cls_mobile.onnx",
            f"{_RAPIDOCR}/PP-OCRv4/cls/ch_ppocr_mobile_v2.0_cls_mobile.onnx",
            "e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c",
            "Apache-2.0 (PaddleOCR text-direction classifier)",
        ),
    )
}


class ModelsMissingError(FileNotFoundError):
    """A table-reader model file is not in the local model directory."""


def _default_models_dir() -> Path:
    try:
        from scitex_config._ecosystem import local_state
    except ImportError:  # scitex-config absent: same layout, resolved by hand
        root = Path(os.environ.get("SCITEX_DIR", "~/.scitex")).expanduser()
        return root / "cv" / "models"
    return Path(local_state.user_path("cv", "models"))


def models_dir(models_dir: Union[str, Path, None] = None) -> Path:
    """Resolve the model directory (see the module docstring for precedence)."""
    if models_dir is not None:
        return Path(models_dir).expanduser()
    env = os.environ.get(ENV_MODELS_DIR)
    if env:
        return Path(env).expanduser()
    return _default_models_dir()


def list_models(models_dir_: Union[str, Path, None] = None) -> List[dict]:
    """Status of every required model file (``present`` = file exists)."""
    d = models_dir(models_dir_)
    return [
        {
            "role": m.role,
            "filename": m.filename,
            "path": str(d / m.filename),
            "present": (d / m.filename).is_file(),
            "url": m.url,
            "sha256": m.sha256,
            "licence": m.licence,
        }
        for m in MODEL_FILES.values()
    ]


def model_paths(models_dir_: Union[str, Path, None] = None) -> Dict[str, Path]:
    """Paths by role; raises :class:`ModelsMissingError` if any is missing."""
    d = models_dir(models_dir_)
    paths = {role: d / m.filename for role, m in MODEL_FILES.items()}
    missing = [str(p) for p in paths.values() if not p.is_file()]
    if missing:
        raise ModelsMissingError(
            "scitex_cv.read_tables needs local model files that are missing:\n  "
            + "\n  ".join(missing)
            + "\nFetch them once with:  scitex-cv models fetch"
            + (f" --dir {d}" if models_dir_ is not None else "")
            + f"\n(or copy them into {d}, or point ${ENV_MODELS_DIR} at a "
            "directory that has them). scitex-cv never downloads at read time."
        )
    return paths


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_models(
    models_dir_: Union[str, Path, None] = None,
    force: bool = False,
    timeout: float = 120.0,
) -> List[dict]:
    """Download the pinned model files, verifying each SHA-256.

    The only network access in the table reader. A file already present with
    the right hash is kept; a corrupt one is replaced. Returns one status dict
    per file (``action``: ``kept`` / ``downloaded``).
    """
    d = models_dir(models_dir_)
    d.mkdir(parents=True, exist_ok=True)
    report = []
    for m in MODEL_FILES.values():
        dest = d / m.filename
        if dest.is_file() and not force and _sha256(dest) == m.sha256:
            report.append({"filename": m.filename, "path": str(dest), "action": "kept"})
            continue
        fd, tmp = tempfile.mkstemp(dir=d, prefix=f".{m.filename}.", suffix=".part")
        os.close(fd)
        try:
            req = urllib.request.Request(m.url, headers={"User-Agent": "scitex-cv"})
            with urllib.request.urlopen(req, timeout=timeout) as r, open(tmp, "wb") as f:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
            got = _sha256(Path(tmp))
            if got != m.sha256:
                raise ValueError(
                    f"SHA-256 mismatch for {m.url}: got {got}, expected {m.sha256}"
                )
            os.replace(tmp, dest)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        report.append({"filename": m.filename, "path": str(dest), "action": "downloaded"})
    return report


# EOF
