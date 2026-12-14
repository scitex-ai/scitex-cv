#!/usr/bin/env python3
# File: src/scitex_cv/benchmark/_engine.py
"""The contract between the benchmark and an OCR engine.

An engine receives exactly what a survey office has: the received page and
its own blank form with the field/option definitions. It returns page text,
field values and circled options, each with a confidence in [0, 1] (or None
when the engine has no notion of confidence), plus cost and usage if any.

Every engine — deterministic or agentic — gets the same :class:`PageInput`,
so no engine sees more of the task than another.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Protocol, runtime_checkable

import numpy as np


@dataclass
class PageInput:
    page_id: str
    image_path: str
    image: np.ndarray  # grayscale uint8, as received
    form_image: np.ndarray  # blank form, grayscale uint8
    layout: dict  # forms/<layout>.json: field and option definitions


@dataclass
class PageResult:
    text: str = ""
    fields: Dict[str, dict] = field(default_factory=dict)  # name -> {value, confidence}
    omr: Dict[str, dict] = field(
        default_factory=dict
    )  # qid -> {answer: [int], confidence}
    cost_usd: Optional[float] = None
    usage: Dict[str, float] = field(default_factory=dict)  # tokens, calls, ...
    error: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "fields": self.fields,
            "omr": self.omr,
            "cost_usd": self.cost_usd,
            "usage": self.usage,
            "error": self.error,
        }


@runtime_checkable
class Engine(Protocol):
    """Anything with ``info()`` and ``read_page()`` can be benchmarked."""

    def info(self) -> dict:
        """Name, version, model id and every parameter that affects output."""
        ...

    def read_page(self, page: PageInput) -> PageResult: ...


class GroundTruthEngine:
    """Returns the ground truth: the harness's own upper-bound self-check.

    Scoring it must give CER 0 and every match 1. It is not a baseline.
    """

    def __init__(self, set_dir):
        self.truth_dir = Path(set_dir) / "truth"

    def info(self) -> dict:
        return {"name": "ground-truth", "version": "1", "deterministic": True}

    def read_page(self, page: PageInput) -> PageResult:
        truth = json.loads((self.truth_dir / f"{page.page_id}.json").read_text())
        return PageResult(
            text=truth["text"],
            fields={
                k: {"value": v["value"], "confidence": 1.0}
                for k, v in truth["fields"].items()
            },
            omr={
                k: {"answer": v["answer"], "confidence": 1.0}
                for k, v in truth["omr"].items()
            },
            cost_usd=0.0,
        )


def field_types(layout: dict) -> Dict[str, str]:
    return {name: spec["type"] for name, spec in layout["fields"].items()}


def option_labels(layout: dict, qid: str) -> List[str]:
    return [opt["label"] for opt in layout["omr"][qid]["options"]]


# EOF
