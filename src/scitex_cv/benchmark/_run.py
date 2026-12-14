#!/usr/bin/env python3
# File: src/scitex_cv/benchmark/_run.py
"""Run an engine over a set, then score the run.

``run_engine`` writes ``<run_dir>/run.json`` (engine info, set manifest hash,
host, start/end time) and one ``<run_dir>/pages.jsonl`` row per page with the
engine output and its wall-clock latency. ``score_run`` reads only those
files plus the set's ground truth, so a run made elsewhere (for instance on
a GPU node) is scored the same way.
"""

from __future__ import annotations

import hashlib
import json
import platform
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import cv2

from . import _metrics as M
from ._engine import Engine, PageInput, PageResult, field_types
from ._generate import load_set

FLAG_THRESHOLDS = (0.5, 0.7, 0.9)


def _read_gray(path: Path):
    img = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise OSError(f"could not read {path}")
    return img


def _page_input(root: Path, manifest: dict, page: dict, cache: dict) -> PageInput:
    lay = page["layout"]
    if lay not in cache:
        spec = manifest["forms"][lay]
        cache[lay] = (
            _read_gray(root / spec["image"]),
            json.loads((root / spec["layout"]).read_text()),
        )
    form, layout = cache[lay]
    path = root / page["image"]
    return PageInput(page["page_id"], str(path), _read_gray(path), form, layout)


def _read_one(args) -> dict:
    engine, root, manifest, page = args
    inp = _page_input(Path(root), manifest, page, {})
    t0 = time.perf_counter()
    try:
        res = engine.read_page(inp)
    except Exception as exc:  # recorded per page, never hidden
        res = PageResult(error=f"{type(exc).__name__}: {exc}")
    return {
        "page_id": page["page_id"],
        "latency_s": time.perf_counter() - t0,
        **res.to_dict(),
    }


def run_engine(
    set_dir,
    engine: Engine,
    run_dir,
    workers: int = 1,
    page_ids: Optional[Sequence[str]] = None,
) -> Path:
    """Read every page of a set with ``engine``; return the run directory."""
    manifest = load_set(set_dir)
    root = Path(manifest["root"])
    pages = [
        p for p in manifest["pages"] if page_ids is None or p["page_id"] in page_ids
    ]
    out = Path(run_dir)
    out.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    jobs = [(engine, str(root), manifest, p) for p in pages]
    if workers > 1:
        with ProcessPoolExecutor(workers) as pool:
            rows = list(pool.map(_read_one, jobs))
    else:
        rows = [_read_one(j) for j in jobs]
    with open(out / "pages.jsonl", "w") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    run = {
        "engine": engine.info(),
        "set": {
            k: manifest[k] for k in ("set", "set_version", "split", "seed", "n_pages")
        },
        "manifest_sha256": hashlib.sha256(
            (root / "manifest.json").read_bytes()
        ).hexdigest(),
        "workers": workers,
        "host": {
            "node": platform.node(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "started_at": started,
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (out / "run.json").write_text(json.dumps(run, ensure_ascii=False, indent=1))
    return out


def _rate(rows: List[dict], key: str = "match") -> Optional[float]:
    return sum(r[key] for r in rows) / len(rows) if rows else None


def _group_summary(pages: List[dict]) -> dict:
    fields = [f for p in pages for f in p["fields"]]
    omr = [o for p in pages for o in p["omr"]]
    by_kind: Dict[str, List[dict]] = {}
    for f in fields:
        by_kind.setdefault(f["kind"], []).append(f)
    return {
        "n_pages": len(pages),
        "cer": M.summarize(p["cer"] for p in pages),
        "char_bag_f1": M.summarize(p["char_bag_f1"] for p in pages),
        "field_exact": _rate(fields, "exact"),
        "field_match": _rate(fields),
        "field_match_by_kind": {k: _rate(v) for k, v in sorted(by_kind.items())},
        "omr_accuracy": _rate(omr),
        "page_all_correct": _rate(
            [
                {
                    "match": all(f["match"] for f in p["fields"])
                    and all(o["match"] for o in p["omr"])
                }
                for p in pages
            ]
        ),
        "flags": {
            "fields": [M.flag_calibration(fields, t) for t in FLAG_THRESHOLDS],
            "omr": [M.flag_calibration(omr, t) for t in FLAG_THRESHOLDS],
        },
        "latency_s": M.summarize(p["latency_s"] for p in pages),
        "cost_usd_per_page": M.summarize(p["cost_usd"] for p in pages),
        "n_errors": sum(p["error"] is not None for p in pages),
    }


def score_run(set_dir, run_dir) -> dict:
    """Score a run against ground truth; write and return ``scores.json``."""
    root, out = Path(set_dir), Path(run_dir)
    manifest = json.loads((root / "manifest.json").read_text())
    levels = {p["page_id"]: p["level"] for p in manifest["pages"]}
    types = {
        lay: field_types(json.loads((root / spec["layout"]).read_text()))
        for lay, spec in manifest["forms"].items()
    }
    scored = []
    for line in (out / "pages.jsonl").read_text().splitlines():
        row = json.loads(line)
        truth = json.loads((root / "truth" / f"{row['page_id']}.json").read_text())
        scored.append(
            {
                "page_id": row["page_id"],
                "level": levels[row["page_id"]],
                "cer": M.cer(truth["text"], row["text"]),
                "char_bag_f1": M.char_bag_f1(truth["text"], row["text"]),
                "fields": M.field_scores(
                    truth["fields"], row["fields"], types[truth["layout"]]
                ),
                "omr": M.omr_scores(truth["omr"], row["omr"]),
                "latency_s": row["latency_s"],
                "cost_usd": row.get("cost_usd"),
                "error": row.get("error"),
            }
        )
    scores = {
        "run": json.loads((out / "run.json").read_text()),
        "overall": _group_summary(scored),
        "by_level": {
            lv: _group_summary([p for p in scored if p["level"] == lv])
            for lv in manifest["levels"]
        },
    }
    (out / "scores.json").write_text(json.dumps(scores, ensure_ascii=False, indent=1))
    (out / "scores.txt").write_text(format_scores(scores) + "\n")
    with open(out / "scored_pages.jsonl", "w") as fh:
        for p in scored:
            fh.write(json.dumps(p, ensure_ascii=False) + "\n")
    return scores


def format_scores(scores: dict) -> str:
    """A plain-text table: one row per degradation level plus overall."""
    head = f"{'level':<14}{'pages':>6}{'CER':>8}{'bagF1':>8}{'field':>8}{'hw':>8}{'typed':>8}{'OMR':>8}{'s/page':>8}"
    lines = [head]

    def fmt(x):
        return "   -   " if x is None else f"{x:7.3f}"

    groups = list(scores["by_level"].items()) + [("overall", scores["overall"])]
    for name, g in groups:
        kinds = g["field_match_by_kind"]
        lines.append(
            f"{name:<14}{g['n_pages']:>6} {fmt(g['cer']['mean'])} "
            f"{fmt(g['char_bag_f1']['mean'])} {fmt(g['field_match'])} "
            f"{fmt(kinds.get('handwritten'))} {fmt(kinds.get('typed'))} "
            f"{fmt(g['omr_accuracy'])} {fmt(g['latency_s']['mean'])}"
        )
    return "\n".join(lines)


# EOF
