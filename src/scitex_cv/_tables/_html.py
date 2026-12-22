#!/usr/bin/env python3
# Timestamp: 2026-12-21
# File: src/scitex_cv/_tables/_html.py
"""HTML ``<table>`` <-> grid of strings, with row/col spans resolved.

Stdlib ``html.parser`` only: a VLM answer and the RapidTable output are both
small, and parsing them must not pull lxml or bs4 into the base install.
"""

from __future__ import annotations

import html as _html
from html.parser import HTMLParser
from typing import List, Tuple

# (row, col, rowspan, colspan, text) for each <td>/<th>, in document order.
HtmlCell = Tuple[int, int, int, int, str]


class _TableParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows: List[List[Tuple[int, int, str]]] = []  # (rowspan, colspan, text)
        self._in_cell = False
        self._buf: List[str] = []
        self._span = (1, 1)
        self._tables = 0

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._tables += 1
        if self._tables > 1:
            return  # nested tables are flattened into their parent cell text
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            if not self.rows:
                self.rows.append([])
            a = dict(attrs)
            self._span = (_int(a.get("rowspan")), _int(a.get("colspan")))
            self._in_cell = True
            self._buf = []
        elif tag == "br" and self._in_cell:
            self._buf.append(" ")

    def handle_endtag(self, tag):
        if tag == "table":
            self._tables -= 1
        if self._tables > 1:
            return
        if tag in ("td", "th") and self._in_cell:
            text = " ".join("".join(self._buf).split())
            self.rows[-1].append((self._span[0], self._span[1], text))
            self._in_cell = False

    def handle_data(self, data):
        if self._in_cell:
            self._buf.append(data)


def _int(v) -> int:
    try:
        return max(1, int(v))
    except (TypeError, ValueError):
        return 1


def parse_html_table(html: str) -> Tuple[List[HtmlCell], List[int]]:
    """Parse the first ``<table>`` into positioned cells.

    Returns ``(cells, raw_row_widths)`` where ``raw_row_widths`` is each
    ``<tr>``'s width counted in grid columns *including* columns occupied by
    row-spans from above — the input to the ragged-row check.
    """
    p = _TableParser()
    p.feed(html or "")
    occupied = set()
    cells: List[HtmlCell] = []
    widths: List[int] = []
    for r, row in enumerate(p.rows):
        c = 0
        for rs, cs, text in row:
            while (r, c) in occupied:
                c += 1
            cells.append((r, c, rs, cs, text))
            for dr in range(rs):
                for dc in range(cs):
                    occupied.add((r + dr, c + dc))
            c += cs
        widths.append(max([cc + 1 for (rr, cc) in occupied if rr == r], default=0))
    return cells, widths


def cells_to_grid(cells: List[HtmlCell]) -> List[List[str]]:
    """Rectangular grid; a spanning cell's text sits in its top-left slot."""
    if not cells:
        return []
    nrows = max(r + rs for r, _, rs, _, _ in cells)
    ncols = max(c + cs for _, c, _, cs, _ in cells)
    grid = [["" for _ in range(ncols)] for _ in range(nrows)]
    for r, c, _, _, text in cells:
        grid[r][c] = text
    return grid


def grid_to_html(rows: List[List[str]], n_header_rows: int = 0) -> str:
    out = ["<table>"]
    for i, row in enumerate(rows):
        tag = "th" if i < n_header_rows else "td"
        out.append(
            "<tr>"
            + "".join(f"<{tag}>{_html.escape(t or '')}</{tag}>" for t in row)
            + "</tr>"
        )
    out.append("</table>")
    return "".join(out)


# EOF
