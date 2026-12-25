#!/usr/bin/env python3
"""Second look at a page the render ladder could not read: cut it into bands.

Measured with a control on the same pages, endpoint, prompt and long edge: of
six pages that every ladder rung returned layout-only for, three horizontal
bands read three; of four pages that three bands could not read either, six
bands read four. The effect is established, its cause is not.

The results go to a sidecar of their own, ``<document>.docs-bands.json``, so
they can be thrown away without touching the first reading.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .._document._read import _import_pymupdf
from ._files import load_object, write_json

#: Same value the ladder starts at, so banding changes the framing only.
LONG_EDGE = 1770

#: Cuts, tried in order. One request per band, so only for unread pages.
BAND_LADDER = (3, 6)

#: A page may fail this often in transport before it stops competing for the
#: budget. Not one: the same page was measured reading at one time and failing
#: a quarter of an hour later.
MAX_BAND_ERROR_ATTEMPTS = 3

#: Overlap of neighbouring bands, so a line on a cut is whole in one of them.
OVERLAP = 0.08

#: More than the default of ``ocr_surya``: dense bands were cut off at that.
MAX_TOKENS = 8192

BAND_SUFFIX = ".docs-bands.json"

CONTROL_FAILED = "the endpoint reads nothing, not even a test page"


def band_sidecar_for(document: Path) -> Path:
    return document.with_name(document.name + BAND_SUFFIX)


def looks_layout(body: Optional[str]) -> bool:
    """True for layout JSON, also when it was cut off and does not parse."""
    stripped = (body or "").strip()
    return stripped.startswith("[") and '"bbox"' in stripped and '"label"' in stripped


def band_pages(document: Path) -> Dict[str, Dict[str, Any]]:
    """The recorded pages by index (as text, the JSON key), damaged ones left out."""
    pages = (load_object(band_sidecar_for(document)) or {}).get("pages")
    if not isinstance(pages, dict):
        return {}
    return {key: page for key, page in pages.items() if isinstance(page, dict)}


def is_settled(entry: Optional[Dict[str, Any]], bands: int) -> bool:
    """Whether a recorded page needs nothing more at a depth of ``bands`` cuts.

    A page that got as far as a deeper cut is done with this one, or every run
    would begin at the first depth and overwrite what the last one had read.
    At its own depth a partial record is never settled, or a page interrupted
    on the last rung would be sealed with half its bands unread.
    """
    if entry is None:
        return False
    if entry.get("status") == "text":
        return True
    if int(entry.get("error_attempts", 0)) >= MAX_BAND_ERROR_ATTEMPTS:
        return True
    depth = int(entry.get("band_count", BAND_LADDER[0]))
    if entry.get("partial") or entry.get("status") == "error":
        return depth > bands
    return depth >= bands


def longest_ago(indexes: List[int], pages: Dict[str, Dict[str, Any]]) -> List[int]:
    """Pages nobody looked at yet first, then the one tried longest ago, so a
    page that never finishes keeps no other waiting. The sidecar holds the pages
    in the order they were last written."""
    order = {key: position for position, key in enumerate(pages)}
    return sorted(indexes, key=lambda i: (order.get(str(i), -1), i))


def _render_band(page, index: int, bands: int):
    """Rasterize one horizontal slice of ``page`` (BGR)."""
    import numpy as np

    pymupdf = _import_pymupdf()

    rect = page.rect
    height = rect.height / bands
    top = min(index * height * (1.0 - OVERLAP), rect.height - height)
    clip = pymupdf.Rect(rect.x0, rect.y0 + top, rect.x1, rect.y0 + top + height)
    zoom = LONG_EDGE / float(max(clip.width, clip.height))
    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip, alpha=False)
    array = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(
        pixmap.height, pixmap.width, pixmap.n
    )
    return array[:, :, ::-1].copy()


def _read_page(
    page,
    endpoint: str,
    bands: int,
    done: List[Dict[str, Any]],
    on_band: Callable[[List[Dict[str, Any]]], None],
) -> Dict[str, Any]:
    """Read the bands after ``done``. ``on_band`` persists each one.

    The band is the unit of progress, not the page: one page of six bands took
    longer than half a run, was interrupted, and began again for ever.
    """
    from .._ocr_surya import ocr_surya

    results = list(done)
    for index in range(len(results), bands):
        image = _render_band(page, index, bands)
        reading = ocr_surya(image, endpoint=endpoint, ladder=(), max_tokens=MAX_TOKENS)
        read = reading.status == "text" and not looks_layout(reading.body)
        results.append(
            {
                "band": index,
                "status": "text" if read else "layout",
                "image_tokens": reading.image_tokens,
                "text": reading.body if read else None,
            }
        )
        on_band(list(results))

    # Overlapping bands repeat a little text. Cutting the repeat would be a
    # guess at where it begins.
    texts = [result["text"] for result in results if result["text"]]
    return {
        "status": "text" if texts else "unreadable",
        "text": "\n".join(texts) if texts else None,
        "bands": results,
        "detail": f"{len(texts)} of {bands} bands produced characters",
    }


def read_document_bands(
    path: Path,
    endpoint: str,
    indexes: List[int],
    bands: int,
    is_alive: Callable[[], bool],
) -> Dict[str, Dict[str, Any]]:
    """Read the listed pages at one depth and record each in the sidecar.

    ``is_alive`` tells a page the endpoint cannot digest from an endpoint that
    is down or fails everything. Only the first is counted against the page. The
    second raises ``ConnectionError``, or three runs would retire the page. It
    is asked as well before a page of which no band gave text is settled.
    """
    pymupdf = _import_pymupdf()
    sidecar = band_sidecar_for(path)
    pages = band_pages(path)

    def record(index: int, entry: Dict[str, Any]) -> None:
        pages.pop(str(index), None)  # written last is last, see longest_ago
        pages[str(index)] = entry
        payload = {"document": str(path), "bands": BAND_LADDER[0], "pages": pages}
        write_json(sidecar, payload)

    with pymupdf.open(str(path)) as document:
        for index in longest_ago(indexes, pages):
            before = pages.get(str(index))
            if is_settled(before, bands):
                continue
            before = before or {}
            attempts = int(before.get("error_attempts", 0))
            # Bands on disk count only if they were cut at this depth.
            done: List[Dict[str, Any]] = []
            if before.get("band_count") == bands:
                done = list(before.get("bands") or [])

            def persist(partial, index=index, attempts=attempts, done=done):
                done[:] = partial
                entry = {
                    "status": "partial",
                    "partial": True,
                    "text": None,
                    "bands": partial,
                    "band_count": bands,
                    "error_attempts": attempts,
                    "detail": f"{len(partial)} of {bands} bands read so far",
                }
                record(index, entry)

            try:
                entry = _read_page(document[index], endpoint, bands, done, persist)
            except ConnectionError as exc:
                if not is_alive():
                    raise
                entry = {
                    "status": "error",
                    "text": None,
                    "bands": done,
                    "band_count": bands,
                    "error_attempts": attempts + 1,
                    "detail": f"no usable answer from the endpoint: {exc}",
                }
                record(index, entry)
                break  # the next run tries again, up to the limit
            except BaseException:  # the time slice is over
                persist(list(done))
                raise
            if entry["status"] != "text" and not is_alive():
                persist([])  # the answers of a server that reads nothing
                raise ConnectionError(CONTROL_FAILED)
            record(index, {**entry, "band_count": bands, "error_attempts": 0})
    return pages


# EOF
