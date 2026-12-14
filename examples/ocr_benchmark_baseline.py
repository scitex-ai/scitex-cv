#!/usr/bin/env python3
# File: examples/ocr_benchmark_baseline.py
"""Generate the synthetic Japanese business-paperwork set and score Tesseract.

Usage::

    python examples/ocr_benchmark_baseline.py OUT_DIR [--n-forms 50] [--workers 8]

Writes OUT_DIR/{dev,test}/ (the sets) and OUT_DIR/runs/{ground-truth,
tesseract}-{dev,test}/ (run.json, pages.jsonl, scores.json, scores.txt).
Engine thresholds were chosen on ``dev``; ``test`` is for reporting only.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import scitex_logging as slogging

from scitex_cv import benchmark as bm

log = slogging.getLogger(__name__)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out_dir")
    ap.add_argument("--n-forms", type=int, default=50)
    ap.add_argument("--n-dev-forms", type=int, default=10)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--splits", nargs="+", default=["dev", "test"])
    args = ap.parse_args()
    out = Path(args.out_dir)
    for split in args.splits:
        set_dir = out / split
        n = args.n_forms if split == "test" else args.n_dev_forms
        manifest = bm.generate_set(set_dir, n_forms=n, split=split)
        log.info(f"{split}: {manifest['n_pages']} pages, seed {manifest['seed']}")
        for name, engine in (
            ("ground-truth", bm.GroundTruthEngine(set_dir)),
            ("tesseract", bm.TesseractEngine()),
        ):
            run_dir = bm.run_engine(
                set_dir, engine, out / "runs" / f"{name}-{split}", workers=args.workers
            )
            scores = bm.score_run(set_dir, run_dir)
            log.info(f"{name} on {split}:\n{bm.format_scores(scores)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

# EOF
