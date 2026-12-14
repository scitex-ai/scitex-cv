#!/usr/bin/env python3
# File: src/scitex_cv/benchmark/_metrics.py
"""Scoring functions: text error rates, field match, OMR, flag calibration.

All functions are pure and engine-agnostic. Normalisation is explicit and
the same for every engine:

* ``normalize_text`` — Unicode NFKC (full-width digits/Latin to half-width),
  unify dash variants, drop all whitespace. Japanese has no word spaces, and
  engines differ in whether they insert them, so whitespace never counts.
* ``normalize_field`` — per field type: digit fields keep digits and a
  leading minus only; text fields use ``normalize_text``.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Dict, Iterable, List, Optional, Sequence

import numpy as np

_DASHES = "‐‑‒–—―−－ーｰ─━"  # hyphens, minus, long-vowel marks, box rules
_WS = re.compile(r"\s+")


def normalize_text(s: Optional[str]) -> str:
    if not s:
        return ""
    s = unicodedata.normalize("NFKC", s)
    s = s.translate({ord(c): "-" for c in _DASHES})
    return _WS.sub("", s)


def normalize_field(s: Optional[str], field_type: str = "text") -> str:
    s = normalize_text(s)
    if field_type in ("digits", "digit_boxes"):
        neg = s.startswith("-")
        digits = re.sub(r"\D", "", s)
        return ("-" if neg and digits else "") + digits
    return s


def levenshtein(a: Sequence, b: Sequence) -> int:
    """Edit distance (insert/delete/substitute = 1), O(len(a)*len(b))."""
    if len(a) < len(b):
        a, b = b, a
    if not b:
        return len(a)
    ids: Dict = {}
    b_arr = np.array([ids.setdefault(t, len(ids)) for t in b])
    prev = np.arange(len(b) + 1)
    for i, ca in enumerate(a, 1):
        key = ids.get(ca, -1)
        sub = prev[:-1] + (b_arr != key)
        cur = np.empty_like(prev)
        cur[0] = i
        cur[1:] = np.minimum(sub, prev[1:] + 1)
        # insertion costs depend on the left neighbour: one cumulative pass
        cur = np.minimum.accumulate(cur - np.arange(len(cur))) + np.arange(len(cur))
        prev = cur
    return int(prev[-1])


def cer(reference: str, hypothesis: str) -> float:
    """Character error rate on normalised text (can exceed 1)."""
    ref, hyp = normalize_text(reference), normalize_text(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    return levenshtein(ref, hyp) / len(ref)


def wer(reference: str, hypothesis: str) -> float:
    """Word error rate over whitespace tokens of NFKC text.

    Meaningful only for space-delimited text; for Japanese report CER.
    """
    ref = unicodedata.normalize("NFKC", reference or "").split()
    hyp = unicodedata.normalize("NFKC", hypothesis or "").split()
    if not ref:
        return 0.0 if not hyp else 1.0
    return levenshtein(ref, hyp) / len(ref)


def char_bag_f1(reference: str, hypothesis: str) -> float:
    """Order-free character F1: separates recognition from reading order."""
    ref, hyp = Counter(normalize_text(reference)), Counter(normalize_text(hypothesis))
    if not ref and not hyp:
        return 1.0
    tp = sum((ref & hyp).values())
    if tp == 0:
        return 0.0
    p, r = tp / sum(hyp.values()), tp / sum(ref.values())
    return 2 * p * r / (p + r)


def field_scores(
    truth: Dict[str, dict],
    predicted: Dict[str, dict],
    field_types: Dict[str, str],
) -> List[dict]:
    """One row per ground-truth field: exact and normalised match, confidence.

    A field the engine did not return counts as predicted "" with confidence
    None (never flagged, so an omission cannot hide as a calibrated flag).
    """
    rows = []
    for name, t in truth.items():
        p = predicted.get(name, {})
        value = p.get("value", "") or ""
        ftype = field_types.get(name, "text")
        rows.append(
            {
                "field": name,
                "kind": t.get("kind", ""),
                "type": ftype,
                "truth": t["value"],
                "pred": value,
                "exact": value.strip() == t["value"],
                "match": normalize_field(value, ftype)
                == normalize_field(t["value"], ftype),
                "confidence": p.get("confidence"),
            }
        )
    return rows


def omr_scores(truth: Dict[str, dict], predicted: Dict[str, dict]) -> List[dict]:
    """One row per question; correct iff the set of circled options matches."""
    rows = []
    for qid, t in truth.items():
        p = predicted.get(qid, {})
        answer = sorted(int(i) for i in (p.get("answer") or []))
        rows.append(
            {
                "question": qid,
                "truth": sorted(t["answer"]),
                "pred": answer,
                "match": answer == sorted(t["answer"]),
                "confidence": p.get("confidence"),
            }
        )
    return rows


def flag_calibration(rows: Iterable[dict], threshold: float) -> dict:
    """Does "confidence < threshold" catch the errors?

    Returns precision (flagged items that are wrong), recall (wrong items that
    were flagged), the flag rate, and the residual error rate among unflagged
    items — the error a human reviewer who checks only flags would miss.
    Items with confidence None are treated as unflagged.
    """
    rows = list(rows)
    flagged = [
        r["confidence"] is not None and r["confidence"] < threshold for r in rows
    ]
    wrong = [not r["match"] for r in rows]
    tp = sum(f and w for f, w in zip(flagged, wrong))
    n_flag, n_wrong = sum(flagged), sum(wrong)
    n_unflag = len(rows) - n_flag
    missed = sum((not f) and w for f, w in zip(flagged, wrong))
    return {
        "threshold": threshold,
        "n": len(rows),
        "n_errors": n_wrong,
        "n_flagged": n_flag,
        "precision": tp / n_flag if n_flag else None,
        "recall": tp / n_wrong if n_wrong else None,
        "flag_rate": n_flag / len(rows) if rows else None,
        "residual_error_rate": missed / n_unflag if n_unflag else None,
    }


def summarize(values: Iterable[float]) -> dict:
    v = np.asarray([x for x in values if x is not None], dtype=float)
    if v.size == 0:
        return {"n": 0, "mean": None, "median": None, "p95": None}
    return {
        "n": int(v.size),
        "mean": float(v.mean()),
        "median": float(np.median(v)),
        "p95": float(np.percentile(v, 95)),
    }


# EOF
