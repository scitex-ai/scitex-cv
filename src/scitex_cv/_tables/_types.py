#!/usr/bin/env python3
# Timestamp: 2026-12-21
# File: src/scitex_cv/_tables/_types.py
"""The reported shape of a table read from an image.

A :class:`Table` keeps the grid of cell strings it was read as, the cell
geometry that grid came from, and every doubt raised while reading it. Values
stay strings: deciding that ``"1.16"`` is a number is the caller's business,
and a silent conversion would hide exactly the OCR errors the checks exist to
surface.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

#: ``(x1, y1, x2, y2)`` in pixels of the image passed to ``read_tables``.
BBox = Tuple[float, float, float, float]

METHOD_RAPID = "rapid"
METHOD_VLM = "vlm"
METHOD_RAPID_VLM = "rapid+vlm"


@dataclass
class Cell:
    """One grid cell.

    ``row``/``col`` index the top-left grid slot the cell occupies;
    ``rowspan``/``colspan`` its extent. ``bbox`` is in page (input image)
    coordinates, or ``None`` when the engine gave no geometry (a VLM answer).
    ``confidence`` is the lowest OCR score of the text inside the cell.
    ``candidates`` is set only when two engines disagree on this cell: it maps
    the engine name to the text that engine read, and ``text`` is then empty.
    """

    row: int
    col: int
    text: str
    bbox: Optional[BBox] = None
    rowspan: int = 1
    colspan: int = 1
    confidence: Optional[float] = None
    candidates: Optional[Dict[str, str]] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "row": self.row,
            "col": self.col,
            "rowspan": self.rowspan,
            "colspan": self.colspan,
            "text": self.text,
            "bbox": list(self.bbox) if self.bbox is not None else None,
            "confidence": self.confidence,
            "candidates": self.candidates,
        }


@dataclass
class Table:
    """A table read from an image.

    Attributes
    ----------
    rows
        The rectangular grid of cell strings, header rows included.
    n_header_rows
        How many leading rows were judged to be header (non-numeric) rows.
    bbox
        The table's box in the input image.
    cells
        Every non-empty grid cell with its geometry.
    method
        ``"rapid"``, ``"vlm"`` or ``"rapid+vlm"`` (cross-checked).
    warnings
        Every consistency check that failed, every repair made, and every
        cell two engines disagreed on. Empty means all checks passed.
    html
        The final grid as an HTML ``<table>``.
    engine_html
        What the structure engine itself returned, before any repair.
    notes
        Repairs made while reading (e.g. text re-placed by cell geometry).
        They do not make the table fail; they say what was changed and why.
    """

    rows: List[List[str]]
    bbox: Optional[BBox]
    cells: List[Cell]
    method: str
    warnings: List[str] = field(default_factory=list)
    n_header_rows: int = 0
    engine_html: str = ""
    notes: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """True when no consistency check failed and no cell is disputed."""
        return not self.warnings

    @property
    def html(self) -> str:
        from ._html import grid_to_html

        return grid_to_html(self.rows, self.n_header_rows)

    @property
    def df(self):
        """The grid as a ``pandas.DataFrame`` of strings.

        Header rows become the column labels (joined with a space when there
        are several); disputed cells are missing (``pandas.NA`` / NaN by dtype).
        """
        try:
            import pandas as pd
        except ImportError as e:
            raise ImportError(
                "Table.df needs pandas: pip install 'scitex-cv[tables]' "
                "(Table.rows holds the same grid as plain lists)"
            ) from e

        h = self.n_header_rows
        body = [list(r) for r in self.rows[h:]]
        disputed = {(c.row, c.col) for c in self.cells if c.candidates}
        for r, c in disputed:
            if r >= h:
                body[r - h][c] = pd.NA
        ncols = len(self.rows[0]) if self.rows else 0
        if h:
            labels = []
            for c in range(ncols):
                parts = []
                for r in range(h):
                    t = self.rows[r][c]
                    if t and t not in parts:
                        parts.append(t)
                labels.append(" ".join(parts))
            columns = _dedupe(labels)
        else:
            columns = list(range(ncols))
        df = pd.DataFrame(body, columns=columns)
        df.attrs.update(
            {
                "bbox": list(self.bbox) if self.bbox is not None else None,
                "method": self.method,
                "warnings": list(self.warnings),
            }
        )
        return df

    def to_numeric_df(self):
        """``df`` with every parseable cell as a float, others unchanged.

        Uses :func:`scitex_cv._tables.parse_number` (full-width digits,
        commas, ``△``/``▲`` negatives). Disputed cells stay missing. The
        string ``df`` remains the record of what was printed.
        """
        from ._checks import parse_number

        df = self.df.astype(object)
        for col in range(df.shape[1]):
            for row in range(df.shape[0]):
                v = df.iat[row, col]
                if isinstance(v, str):
                    num = parse_number(v)
                    if num is not None:
                        df.iat[row, col] = num
        return df

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rows": self.rows,
            "n_header_rows": self.n_header_rows,
            "bbox": list(self.bbox) if self.bbox is not None else None,
            "method": self.method,
            "ok": self.ok,
            "warnings": list(self.warnings),
            "notes": list(self.notes),
            "cells": [c.to_dict() for c in self.cells],
            "html": self.html,
        }


def _dedupe(labels: List[str]) -> List[str]:
    """Make column labels unique (``""`` stays the row-label column)."""
    seen: Dict[str, int] = {}
    out = []
    for lab in labels:
        n = seen.get(lab, 0)
        seen[lab] = n + 1
        out.append(lab if n == 0 else f"{lab}.{n}")
    return out


# EOF
