#!/usr/bin/env python3
# File: examples/ocr_benchmark_baseline.py
"""Generate the synthetic Japanese business-paperwork set and score Tesseract.

With no arguments this is a quick smoke run (one dev form, written to
./ocr_benchmark_out). The published baseline used::

    python examples/ocr_benchmark_baseline.py OUT_DIR --splits dev test \
        --n-forms 50 --n-dev-forms 10 --workers 24

Writes OUT_DIR/{dev,test}/ (the sets) and OUT_DIR/runs/{ground-truth,
tesseract}-{dev,test}/ (run.json, pages.jsonl, scores.json, scores.txt).
Engine thresholds were chosen on ``dev``; ``test`` is for reporting only.
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

import scitex_logging as slogging

from scitex_cv import benchmark as bm

log = slogging.getLogger(__name__)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out_dir", nargs="?", default="ocr_benchmark_out")
    ap.add_argument("--n-forms", type=int, default=1)
    ap.add_argument("--n-dev-forms", type=int, default=1)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--splits", nargs="+", default=["dev"])
    args = ap.parse_args()
    out = Path(args.out_dir)
    font = bm.find_japanese_font()
    if font is None:
        log.warning("no Japanese font installed: Japanese text renders as boxes")
        font = bm.default_font()
    have_tesseract = shutil.which("tesseract") is not None
    if not have_tesseract:
        log.warning("tesseract not installed: only the ground-truth check runs")
    for split in args.splits:
        set_dir = out / split
        n = args.n_forms if split == "test" else args.n_dev_forms
        manifest = bm.generate_set(set_dir, n_forms=n, split=split, font=font)
        log.info(f"{split}: {manifest['n_pages']} pages, seed {manifest['seed']}")
        engines = [("ground-truth", bm.GroundTruthEngine(set_dir))]
        if have_tesseract:
            engines.append(("tesseract", bm.TesseractEngine()))
        for name, engine in engines:
            run_dir = bm.run_engine(
                set_dir, engine, out / "runs" / f"{name}-{split}", workers=args.workers
            )
            scores = bm.score_run(set_dir, run_dir)
            log.info(f"{name} on {split}:\n{bm.format_scores(scores)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

# EOF
