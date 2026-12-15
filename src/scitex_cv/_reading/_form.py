#!/usr/bin/env python3
# File: src/scitex_cv/_reading/_form.py
"""Scanned/FAX documents -> text per page and, with a template, form fields.

:func:`read_form` reads a PDF, TIFF (multi-page; non-square FAX resolutions
are squared), PNG or JPEG. Each page gets text and a 0-100 confidence. With
a template, named fields are read from boxes on the page. A field below its
confidence threshold, or that reads as empty, gets ``value: None`` and
``needs_review: True``; its recognised text stays in ``raw_text`` for a
person (or an app's agent) to check and is never passed off as the value.
Those fields are also returned on their own in ``review``, so the app
decides where they go. Every page and field records the engine (name,
version, kind) that produced it, and ``source.sha256`` is the hash of the
original bytes, so a reading always names the exact document it came from.

Template (a dict, or a JSON/YAML file)::

    {"name": "order-form", "page_size_mm": [210, 297], "min_confidence": 80,
     "fields": [{"name": "customer", "page": 1, "box": [20, 40, 120, 52]},
                {"name": "phone", "page": 1, "box": [20, 60, 120, 72],
                 "charset": "0123456789-"}]}

``box`` is ``[left, top, right, bottom]`` from the page's top-left corner in
``units`` of ``mm`` (default, against ``page_size_mm``) or ``fraction``.
"""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Union

from ._engines import OcrEngine, select_ocr_engine

__all__ = ["load_form_template", "load_pages", "read_form"]

A4_MM = (210.0, 297.0)
_OCR_WIDTH = 2480  # A4 at 300 dpi, tesseract's preferred resolution
_MEDIA = {b"%PDF-": "application/pdf", b"II*\x00": "image/tiff",
          b"MM\x00*": "image/tiff", b"\x89PNG": "image/png",
          b"\xff\xd8\xff": "image/jpeg"}  # fmt: skip


def _media_type(data: bytes) -> Optional[str]:
    return next((m for magic, m in _MEDIA.items() if data.startswith(magic)), None)


def _pdf_pages(data: bytes, dpi: int) -> list:
    from PIL import Image

    try:
        import pymupdf
    except ImportError:
        pymupdf = None
    if pymupdf is not None:
        pages = []
        with pymupdf.open(stream=data, filetype="pdf") as document:
            for page in document:
                pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
                pages.append(Image.frombytes("L", (pix.width, pix.height), pix.samples))
        return pages
    if not shutil.which("pdftoppm"):
        raise RuntimeError(
            "reading PDF pages needs pymupdf (pip install 'scitex-cv[pdf]') "
            "or pdftoppm (poppler-utils)"
        )
    with tempfile.TemporaryDirectory(prefix="scitex-cv-pdf-") as tmp:
        source = Path(tmp) / "in.pdf"
        source.write_bytes(data)
        subprocess.run(["pdftoppm", "-r", str(dpi), "-gray", "-png", str(source),
                        str(Path(tmp) / "p")], check=True, capture_output=True,
                       timeout=300)  # fmt: skip
        pages = []
        for png in sorted(Path(tmp).glob("p-*.png")):
            with Image.open(png) as image:
                pages.append(image.convert("L"))
    return pages


def load_pages(data: bytes, dpi: int = 300) -> list:
    """Greyscale PIL pages of a PDF, TIFF, PNG or JPEG (bytes)."""
    from PIL import Image

    media = _media_type(data)
    if media is None:
        raise ValueError("not a PDF, TIFF, PNG or JPEG document")
    if media == "application/pdf":
        return _pdf_pages(data, dpi)
    pages = []
    with Image.open(io.BytesIO(data)) as image:
        for index in range(getattr(image, "n_frames", 1)):
            image.seek(index)
            page = image.convert("L")
            xdpi, ydpi = (float(d) for d in (image.info.get("dpi") or (0, 0))[:2])
            if xdpi and ydpi and abs(xdpi - ydpi) > 1:  # e.g. FAX 204x98 dpi
                page = page.resize((page.width, round(page.height * xdpi / ydpi)),
                                   Image.Resampling.LANCZOS)  # fmt: skip
            pages.append(page)
    return pages


def _for_ocr(page):
    from PIL import Image

    if page.width >= _OCR_WIDTH * 0.8:
        return page
    height = round(page.height * _OCR_WIDTH / page.width)
    return page.resize((_OCR_WIDTH, height), Image.Resampling.LANCZOS)


def load_form_template(template: Union[dict, str, Path]) -> dict:
    """Load and check a template; ``ValueError`` names the first problem."""
    if not isinstance(template, dict):
        path = Path(template)
        text = path.read_text(encoding="utf-8")
        if path.suffix.lower() in (".yaml", ".yml"):
            try:
                import yaml
            except ImportError as exc:
                raise ValueError("YAML templates need PyYAML; use a JSON template") from exc

            template = yaml.safe_load(text)
        else:
            template = json.loads(text)
    if not isinstance(template, dict) or not isinstance(template.get("fields"), list):
        raise ValueError("form template needs a 'fields' list")
    names = set()
    for i, spec in enumerate(template["fields"]):
        if not isinstance(spec, dict) or not spec.get("name") or spec["name"] in names:
            raise ValueError(f"field {i}: a mapping with a unique 'name' is required")
        names.add(spec["name"])
        box = spec.get("box")
        if not (isinstance(box, list) and len(box) == 4 and box[0] < box[2]
                and box[1] < box[3]):  # fmt: skip
            raise ValueError(f"field {spec['name']}: box is [left, top, right, bottom]")
        if spec.get("units", "mm") not in ("mm", "fraction"):
            raise ValueError(f"field {spec['name']}: units must be mm or fraction")
    return template


def _crop(page, spec: dict, size_mm):
    from PIL import ImageOps

    if spec.get("units", "mm") == "fraction":
        sx, sy = page.width, page.height
    else:
        sx, sy = page.width / size_mm[0], page.height / size_mm[1]
    left, top, right, bottom = spec["box"]
    region = page.crop((round(left * sx), round(top * sy),
                        round(right * sx), round(bottom * sy)))  # fmt: skip
    return ImageOps.expand(region, border=20, fill=255)


def _read_fields(pages, template, engine: OcrEngine, default_min) -> list:
    size_mm = template.get("page_size_mm") or A4_MM
    threshold = float(template.get("min_confidence", default_min))
    fields = []
    for spec in template["fields"]:
        number = int(spec.get("page", 1))
        if not 1 <= number <= len(pages):
            raise ValueError(f"field {spec['name']}: page {number} does not exist")
        reading = engine.recognize(
            _crop(pages[number - 1], spec, size_mm), lang=spec.get("lang"),
            single_line=not spec.get("multiline", False), charset=spec.get("charset"),
        )  # fmt: skip
        raw = reading.text.strip()
        limit = float(spec.get("min_confidence", threshold))
        reason = None
        if not raw:
            reason = "nothing recognised"
        elif reading.confidence < limit:
            reason = f"confidence {reading.confidence:.1f} < {limit:g}"
        fields.append({
            "name": spec["name"], "page": number, "box": spec["box"],
            "value": None if reason else raw, "raw_text": raw,
            "confidence": reading.confidence, "min_confidence": limit,
            "needs_review": reason is not None, "review_reason": reason,
            "engine": engine.describe(),
        })  # fmt: skip
    return fields


def read_form(
    source: Union[str, Path, bytes],
    *,
    template: Union[dict, str, Path, None] = None,
    engine: Union[str, OcrEngine] = "ocr",
    min_confidence: float = 80.0,
    lang: Optional[str] = None,
) -> dict:
    """Read a scanned or FAX document; see the module docstring.

    ``engine``: ``"ocr"`` (deterministic Tesseract, default), ``"agentic"``,
    ``"auto"``, a plug-in name, or an :class:`OcrEngine` instance (see
    :func:`select_ocr_engine`). Returns ``{"source", "engine",
    "engine_note", "pages", "text", "text_sha256", "fields", "review",
    "needs_review", "created"}``; ``fields`` is empty without a template and
    ``review`` lists the fields that need a person.
    """
    data = source if isinstance(source, bytes) else Path(source).read_bytes()
    name = "" if isinstance(source, bytes) else Path(source).name
    form = load_form_template(template) if template is not None else None
    selection = select_ocr_engine(engine, lang=lang)
    chosen = selection.engine
    pages = [_for_ocr(p) for p in load_pages(data)]
    page_results = []
    for index, page in enumerate(pages, 1):
        reading = chosen.recognize(page)
        page_results.append({
            "page": index, "text": reading.text, "confidence": reading.confidence,
            "needs_review": reading.confidence < min_confidence,
            "image_sha256": hashlib.sha256(page.tobytes()).hexdigest(),
            "engine": chosen.describe(),
        })  # fmt: skip
    fields = _read_fields(pages, form, chosen, min_confidence) if form else []
    text = "\n\f\n".join(p["text"] for p in page_results)
    return {
        "source": {
            "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data),
            "media_type": _media_type(data),
            "name": name,
        },  # fmt: skip
        "engine": chosen.describe(),
        "engine_requested": selection.requested,
        "engine_note": selection.note,
        "template": (form or {}).get("name"),
        "min_confidence": min_confidence,
        "pages": page_results,
        "text": text,
        "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "fields": fields,
        "review": [f for f in fields if f["needs_review"]],
        "needs_review": any(p["needs_review"] for p in page_results)
        or any(f["needs_review"] for f in fields),
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


# EOF
