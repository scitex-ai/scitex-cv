#!/usr/bin/env python3
# Timestamp: 2026-12-21
# File: src/scitex_cv/_tables/_checks.py
"""Consistency checks on a read table grid.

The checks look for the failure shapes measured on real pages: a header cell
that swallowed its neighbours (header count != value count), a spurious empty
column, a ragged row, a stray letter inside a column of numbers, and two
values read as one because their columns touch. Each
failed check is one human-readable warning; an empty list means the grid is
consistent. Nothing here repairs or chooses — that is the caller's decision.
"""

from __future__ import annotations

import re
import unicodedata
from typing import List, Optional, Sequence

_NUM = re.compile(r"^(?:\d{1,3}(?:,\d{3})+|\d+)?(?:\.\d+)?$")
_SIGNS = "+-−△▲()%"
# No printed number looks like this: four digits before or after a thousands
# comma, two two-place decimals in a row, or a month (2026-10) that goes on
# with the digits of an amount (2026-105,293).
_GLUED = re.compile(
    r"\d{4},\d{3}|,\d{4}|^\d+\.\d{2}\d+\.\d{2}$"
    r"|(?<!\d)(?:19|20)\d{2}[-/](?:0[1-9]|1[0-2])\d{1,3},\d{3}"
)

LOW_CONFIDENCE = 0.8


def is_numeric(text: str) -> bool:
    """True for ``1.16``, ``1,234``, ``-0.5``, ``△1.2``, ``12%``, full-width digits."""
    t = unicodedata.normalize("NFKC", text or "").replace(" ", "").strip(_SIGNS)
    return bool(t) and any(ch.isdigit() for ch in t) and bool(_NUM.match(t))


_NEGATIVE = ("-", "−", "△", "▲")


def parse_number(text: str) -> Optional[float]:
    """Parse a printed number; ``None`` when the text is not one number.

    Generic rules (no table- or locale-specific logic beyond notation):
    full-width digits are normalised (NFKC); thousands commas are dropped;
    a leading ``-``, ``−``, ``△`` or ``▲`` (the Japanese negative marks)
    makes the value negative; ``+`` is ignored; a trailing ``%`` is
    dropped without scaling (``"12%"`` -> ``12.0``); surrounding
    parentheses are dropped without changing the sign.
    """
    if not is_numeric(text):
        return None
    t = unicodedata.normalize("NFKC", text).replace(" ", "")
    negative = t.lstrip("+(").startswith(_NEGATIVE)
    core = t.strip(_SIGNS).replace(",", "")
    value = float(core)
    return -value if negative else value


def count_header_rows(rows: Sequence[Sequence[str]]) -> int:
    """Leading rows whose data cells are mostly non-numeric.

    Column 0 is skipped (it usually holds row labels). Returns 0 when no row
    below is numeric, i.e. a text-only table has no detectable header.
    """
    n = 0
    for row in rows:
        vals = [t for t in row[1:] if t]
        if not vals:
            n += 1
            continue
        if sum(is_numeric(t) for t in vals) / len(vals) >= 0.5:
            return n
        n += 1
    return 0


def check_grid(
    rows: List[List[str]],
    n_header_rows: int,
    raw_row_widths: Optional[List[int]] = None,
    confidences: Optional[dict] = None,
) -> List[str]:
    """Return one warning per failed check (empty list = consistent)."""
    warns: List[str] = []
    if not rows:
        return ["empty table"]
    ncols = len(rows[0])

    if raw_row_widths and len(set(raw_row_widths)) > 1:
        warns.append(f"ragged rows: row widths {raw_row_widths}")

    for c in range(ncols):
        if all(not r[c] for r in rows):
            warns.append(f"column {c} is empty in every row")

    body = rows[n_header_rows:]
    for i, r in enumerate(body):
        for c, t in enumerate(r):
            parts = (t or "").split()
            if len(parts) > 1 and all(is_numeric(p) for p in parts):
                warns.append(
                    f"cell at row {i + n_header_rows}, column {c} holds "
                    f"{len(parts)} values {t!r} (merged cells?)"
                )

    # Judged by the cell alone: when a whole column is glued, no neighbour is a
    # number and the check of numeric columns below stays silent.
    for i, r in enumerate(rows):
        for c, t in enumerate(r):
            if _GLUED.search(unicodedata.normalize("NFKC", t or "")):
                warns.append(
                    f"cell at row {i}, column {c} {t!r} looks like "
                    "two values glued together"
                )

    numeric_cols = []
    for c in range(ncols):
        vals = [r[c] for r in body if r[c]]
        nnum = sum(is_numeric(t) for t in vals)
        if nnum >= 2 and nnum / len(vals) >= 0.5:
            numeric_cols.append(c)
            for i, r in enumerate(body):
                if r[c] and not is_numeric(r[c]):
                    warns.append(
                        f"non-numeric value {r[c]!r} in numeric column {c}, "
                        f"row {i + n_header_rows}"
                    )

    if n_header_rows and numeric_cols:
        labelled = [
            c for c in numeric_cols if any(rows[h][c] for h in range(n_header_rows))
        ]
        if len(labelled) != len(numeric_cols):
            missing = sorted(set(numeric_cols) - set(labelled))
            warns.append(
                f"header count {len(labelled)} != value count {len(numeric_cols)}: "
                f"value columns {missing} have no header"
            )
        last = rows[n_header_rows - 1]
        for c in range(1, ncols):
            if last[c] and last[c] == last[c - 1]:
                warns.append(
                    f"header cells {c - 1} and {c} repeat {last[c]!r} "
                    "(likely one merged cell)"
                )

    if confidences:
        for (r, c), score in sorted(confidences.items()):
            if score is not None and score < LOW_CONFIDENCE:
                warns.append(
                    f"low OCR confidence {score:.2f} at row {r}, column {c} "
                    f"({rows[r][c]!r})"
                )
    return warns


# EOF
