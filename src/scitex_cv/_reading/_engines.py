#!/usr/bin/env python3
# File: src/scitex_cv/_reading/_engines.py
"""Text-reading engines: one contract, a deterministic default, plug-ins.

An engine turns one page image (or one form-field crop) into text with a
0-100 confidence. scitex-cv ships the deterministic default,
:class:`~scitex_cv._reading._tesseract.TesseractEngine`. Other packages add
engines through the entry-point group :data:`ENTRY_POINT_GROUP`
(``scitex_cv.ocr_engines``)::

    [project.entry-points."scitex_cv.ocr_engines"]
    my-vision = "my_package.engines:MyVisionEngine"

The entry point names a class (or factory) taking no arguments and
returning an :class:`OcrEngine`. An engine with ``kind = "agentic"`` (an AI
vision model, say) is chosen by ``engine="agentic"``, or by
``engine="auto"`` when it reports :meth:`OcrEngine.is_configured`. Its
endpoint, model and keys are the engine package's own configuration;
scitex-cv holds none and imports no AI SDK.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from typing import Optional, Tuple, Union

__all__ = [
    "ENTRY_POINT_GROUP",
    "EngineSelection",
    "OcrEngine",
    "TextReading",
    "list_ocr_engines",
    "select_ocr_engine",
]

ENTRY_POINT_GROUP = "scitex_cv.ocr_engines"
ENGINE_MODES = ("ocr", "agentic", "auto")


@dataclass(frozen=True)
class TextReading:
    """Text of one image. ``confidence`` is 0-100 (character-weighted mean)."""

    text: str
    confidence: float
    words: tuple = field(default=(), repr=False)


class OcrEngine(ABC):
    """Recognise text in an image (PIL image or numpy array, any channels)."""

    name: str = "base"
    version: str = ""
    #: ``"ocr"`` (deterministic) or ``"agentic"`` (model-based, may vary).
    kind: str = "ocr"

    @abstractmethod
    def recognize(
        self,
        image,
        *,
        lang: Optional[str] = None,
        single_line: bool = False,
        charset: Optional[str] = None,
    ) -> TextReading:
        """``single_line`` for a form field; ``charset`` restricts characters."""

    def is_configured(self) -> bool:
        """Ready to run (credentials, endpoint, model) without further setup."""
        return True

    def describe(self) -> dict:
        """Provenance: which engine produced a reading."""
        return {"name": self.name, "version": self.version, "kind": self.kind}


@dataclass(frozen=True)
class EngineSelection:
    """The engine used, and a note when the request was not met as asked."""

    engine: OcrEngine
    requested: str
    note: Optional[str] = None


def list_ocr_engines() -> dict:
    """Registered plug-in engines: ``{name: entry point value}``."""
    return {ep.name: ep.value for ep in entry_points(group=ENTRY_POINT_GROUP)}


def _load_plugins() -> Tuple[list, list]:
    engines, problems = [], []
    for ep in entry_points(group=ENTRY_POINT_GROUP):
        try:
            engine = ep.load()()
        except Exception as exc:  # noqa: BLE001 - a broken plug-in is reported
            problems.append(f"{ep.name}: {type(exc).__name__}: {exc}")
            continue
        if not isinstance(engine, OcrEngine):
            problems.append(f"{ep.name}: does not return an OcrEngine")
            continue
        engines.append(engine)
    return engines, problems


def _default_engine(lang: Optional[str]) -> OcrEngine:
    from ._tesseract import TesseractEngine

    return TesseractEngine(lang=lang) if lang else TesseractEngine()


def select_ocr_engine(
    engine: Union[str, OcrEngine] = "ocr", *, lang: Optional[str] = None
) -> EngineSelection:
    """Resolve ``engine``: ``"ocr"`` | ``"agentic"`` | ``"auto"`` | a name | an instance.

    * ``"ocr"`` (default): the deterministic Tesseract engine.
    * ``"agentic"``: the first installed plug-in with ``kind="agentic"``
      that is configured; ``RuntimeError`` when there is none.
    * ``"auto"``: that agentic engine when one is installed and configured,
      otherwise the deterministic engine with a ``note`` saying so.
    * a plug-in's entry-point name selects it directly.
    """
    if isinstance(engine, OcrEngine):
        return EngineSelection(engine=engine, requested=engine.name)
    if engine == "ocr":
        return EngineSelection(engine=_default_engine(lang), requested="ocr")
    plugins, problems = _load_plugins()
    if engine not in ENGINE_MODES:
        named = [p for p in plugins if p.name == engine]
        if not named:
            raise ValueError(
                f"unknown OCR engine {engine!r}; modes: {', '.join(ENGINE_MODES)}; "
                f"installed: {', '.join(list_ocr_engines()) or 'none'}"
            )
        return EngineSelection(engine=named[0], requested=engine)
    agentic = [p for p in plugins if p.kind == "agentic" and p.is_configured()]
    if agentic:
        return EngineSelection(engine=agentic[0], requested=engine)
    why = "no configured agentic OCR engine is installed"
    if problems:
        why += " (" + "; ".join(problems) + ")"
    if engine == "agentic":
        raise RuntimeError(why)
    return EngineSelection(
        engine=_default_engine(lang),
        requested="auto",
        note=f"{why}; used the deterministic OCR engine",
    )


# EOF
