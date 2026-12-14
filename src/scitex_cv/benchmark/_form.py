#!/usr/bin/env python3
# File: src/scitex_cv/benchmark/_form.py
"""Render a survey answer sheet and its exact ground truth.

``render_sheet(answers=None)`` draws the blank form; the same layout with
answers filled in gives a respondent's sheet. The blank form plus its
:class:`Layout` (field and option boxes) is the "form definition" every
engine receives, the way a survey office owns its own blank questionnaire.

Pages are A4 at 200 dpi (1654 x 2339 px), the fine resolution of G3 FAX.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw

from . import _content as C
from ._fonts import FontSpec
from ._handwriting import (
    WriterStyle,
    circle_strokes,
    draw_strokes,
    glyph_strokes,
    write_digits,
)

PAGE_W, PAGE_H = 1654, 2339
LAYOUTS = ("A", "B")
_LINE = (30, 30, 30)
_STAMP_RED = (200, 35, 40)

Box = Tuple[int, int, int, int]


@dataclass
class Layout:
    """Form definition: where every field and option sits on the blank page."""

    version: str
    fields: Dict[str, dict] = field(default_factory=dict)
    omr: Dict[str, dict] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "size": [PAGE_W, PAGE_H],
            "fields": self.fields,
            "omr": self.omr,
        }


class _Canvas:
    """Draw printed text and record every string as a ground-truth line."""

    def __init__(self, font: FontSpec):
        self.font = font
        self.image = Image.new("RGB", (PAGE_W, PAGE_H), "white")
        self.draw = ImageDraw.Draw(self.image)
        self.lines: List[dict] = []
        self._cache: Dict[int, object] = {}

    def _f(self, size: int):
        if size not in self._cache:
            self._cache[size] = self.font.load(size)
        return self._cache[size]

    def text(
        self, xy, s: str, size: int = 30, kind: str = "printed", fill=_LINE
    ) -> Box:
        f = self._f(size)
        self.draw.text(xy, s, font=f, fill=fill)
        x0, y0, x1, y1 = self.draw.textbbox(xy, s, font=f)
        box = (int(x0), int(y0), int(x1 - x0), int(y1 - y0))
        self.lines.append({"text": s, "bbox": list(box), "kind": kind})
        return box

    def width(self, s: str, size: int = 30) -> int:
        x0, _, x1, _ = self.draw.textbbox((0, 0), s, font=self._f(size))
        return int(x1 - x0)

    def rect(self, box: Box, width: int = 2) -> None:
        x, y, w, h = box
        self.draw.rectangle([x, y, x + w, y + h], outline=_LINE, width=width)


def _header(cv: _Canvas, y: int) -> int:
    size = 44
    cv.text(((PAGE_W - cv.width(C.TITLE, size)) // 2, y), C.TITLE, size)
    cv.text((140, y + 90), C.INSTRUCTION, 28)
    return y + 160


_TEXT_FIELDS = (
    ("company", "事業所名"),
    ("department", "部署名"),
    ("respondent", "ご記入者名"),
    ("phone", "電話番号"),
    ("date", "記入日"),
)


def _text_fields(cv: _Canvas, lay: Layout, ans, y: int, x0: int) -> int:
    row_h, label_w, right = 78, 280, PAGE_W - 130
    for name, label in _TEXT_FIELDS:
        cv.rect((x0, y, label_w, row_h))
        cv.rect((x0 + label_w, y, right - x0 - label_w, row_h))
        cv.text((x0 + 16, y + 20), label, 30)
        vbox = (x0 + label_w, y, right - x0 - label_w, row_h)
        lay.fields[name] = {"label": label, "type": "text", "bbox": list(vbox)}
        if ans is not None:
            cv.text((vbox[0] + 24, y + 18), getattr(ans, name), 32, kind="typed")
        y += row_h
    return y + 40


def _digit_boxes(
    cv: _Canvas,
    lay: Layout,
    name: str,
    label: str,
    n: int,
    x: int,
    y: int,
) -> List[Box]:
    cv.text((x, y + 18), label, 30)
    lx = x + cv.width(label, 30) + 24
    cells = [(lx + k * 70, y, 70, 80) for k in range(n)]
    for c in cells:
        cv.rect(c)
    lay.fields[name] = {
        "label": label,
        "type": "digit_boxes",
        "n_cells": n,
        "cells": [list(c) for c in cells],
        "bbox": [cells[0][0], y, 70 * n, 80],
    }
    return cells


def _numbers(cv, lay, ans, y, x0, style, rng, hw_img) -> int:
    emp = _digit_boxes(cv, lay, "employees", "従業員数(人)", 4, x0, y)
    ind = _digit_boxes(cv, lay, "industry_code", "業種コード", 2, x0 + 760, y)
    if ans is not None:
        for cells, value in ((emp, ans.employees), (ind, ans.industry_code)):
            for cell, ch in zip(cells[len(cells) - len(value) :], value):
                draw_strokes(hw_img, glyph_strokes(ch, cell, style, rng), style)
    return y + 130


def _choice(cv, lay, ans, y, x0, rng, hw_img, qid, question, options) -> int:
    cv.text((x0, y), question, 30)
    y += 58
    x = x0 + 40
    opts = []
    for k, label in enumerate(options):
        s = f"{k + 1} {label}"
        w = cv.width(s, 30)
        if x + w > PAGE_W - 140:
            x, y = x0 + 40, y + 60
        box = cv.text((x, y), s, 30)
        opts.append({"label": label, "bbox": list(box)})
        x += w + 70
    lay.omr[qid] = {"question": question, "options": opts, "multi": False}
    if ans is not None:
        for k in ans.choices[qid]:
            ink = (20, 20, 30) if rng.random() < 0.7 else (25, 35, 110)
            pen = WriterStyle(0.0, int(rng.integers(2, 5)), 0.0, ink)
            draw_strokes(hw_img, [circle_strokes(tuple(opts[k]["bbox"]), rng)], pen)
    return y + 82


def _ranks(cv, lay, ans, y, x0, style, rng, hw_img) -> int:
    qid, question, options = C.RANK_QUESTION
    cv.text((x0, y), question, 30)
    y += 60
    x = x0 + 40
    for k, label in enumerate(options):
        w = 76 + cv.width(label, 30)
        if x + w > PAGE_W - 140:
            x, y = x0 + 40, y + 84
        cell = (x, y, 62, 66)
        cv.rect(cell)
        cv.text((x + 76, y + 14), label, 30)
        name = f"{qid}_rank_{k}"
        lay.fields[name] = {
            "label": f"{label}の順位",
            "type": "digit_boxes",
            "n_cells": 1,
            "cells": [list(cell)],
            "bbox": list(cell),
        }
        if ans is not None and k in ans.ranks:
            ch = str(ans.ranks[k])
            draw_strokes(hw_img, glyph_strokes(ch, cell, style, rng), style)
        x += w + 60
    return y + 110


def _table(cv, lay, ans, y, x0, style, rng, hw_img) -> int:
    cols = [x0, x0 + 480, x0 + 950, PAGE_W - 130]
    row_h = 80
    cv.text((x0, y), "問7 雇用形態別の人数", 30)
    y += 56
    cv.rect((cols[0], y, cols[3] - cols[0], row_h))
    for c, head in enumerate(C.TABLE_COLS):
        cv.rect((cols[c + 1], y, cols[c + 2] - cols[c + 1], row_h))
        cv.text((cols[c + 1] + 20, y + 22), head, 28)
    cv.text((cols[0] + 20, y + 22), "雇用形態", 28)
    y += row_h
    for r, row in enumerate(C.TABLE_ROWS):
        cv.rect((cols[0], y, cols[1] - cols[0], row_h))
        cv.text((cols[0] + 20, y + 22), row, 28)
        for c in range(len(C.TABLE_COLS)):
            cell = (cols[c + 1], y, cols[c + 2] - cols[c + 1], row_h)
            cv.rect(cell)
            name = f"table_r{r}_c{c}"
            lay.fields[name] = {
                "label": f"{row}・{C.TABLE_COLS[c]}",
                "type": "digits",
                "bbox": list(cell),
            }
            if ans is not None:
                write_digits(hw_img, ans.table[(r, c)], cell, style, rng)
        y += row_h
    return y + 50


def _stamp(img: np.ndarray, name: str, lay: Layout, font: FontSpec, rng) -> None:
    """A red personal seal near the respondent's name, often overlapping it."""
    x, y, w, h = lay.fields["respondent"]["bbox"]
    cx = int(x + w * rng.uniform(0.45, 0.85))
    cy = int(y + h * rng.uniform(0.3, 0.7))
    r = int(rng.uniform(38, 50))
    layer = Image.new("RGBA", (PAGE_W, PAGE_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    alpha = int(rng.uniform(150, 230))
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=_STAMP_RED + (alpha,), width=4)
    f = font.load(int(r * 0.78))
    chars = list(name)
    step = 2 * r * 0.78 / max(len(chars), 1)
    for k, ch in enumerate(chars):
        bx0, by0, bx1, by1 = d.textbbox((0, 0), ch, font=f)
        d.text(
            (
                cx - (bx1 - bx0) / 2 - bx0,
                cy - r * 0.78 + k * step + (step - (by1 - by0)) / 2 - by0,
            ),
            ch,
            font=f,
            fill=_STAMP_RED + (alpha,),
        )
    base = Image.fromarray(img).convert("RGBA")
    img[:] = np.asarray(Image.alpha_composite(base, layer).convert("RGB"))


def _reading_order(lines: List[dict]) -> List[dict]:
    """Group lines into rows by vertical centre, then order rows top-down and
    lines left-right. A line joins the current row when its centre lies
    within half the row's height of the row's first centre."""
    rows: List[List[dict]] = []
    for ln in sorted(lines, key=lambda ln: ln["bbox"][1] + ln["bbox"][3] / 2):
        cy = ln["bbox"][1] + ln["bbox"][3] / 2
        if rows:
            first = rows[-1][0]["bbox"]
            if abs(cy - (first[1] + first[3] / 2)) <= max(first[3], 30) / 2:
                rows[-1].append(ln)
                continue
        rows.append([ln])
    return [ln for row in rows for ln in sorted(row, key=lambda ln: ln["bbox"][0])]


def render_sheet(
    layout: str,
    font: FontSpec,
    answers: Optional[C.Answers] = None,
    rng: Optional[np.random.Generator] = None,
) -> Tuple[np.ndarray, Layout, dict]:
    """Render one sheet.

    Returns ``(rgb_image, layout, ground_truth)``. With ``answers=None`` the
    blank form is drawn and the ground truth holds only printed lines.
    """
    if layout not in LAYOUTS:
        raise ValueError(f"layout must be one of {LAYOUTS}, got {layout!r}")
    rng = rng if rng is not None else np.random.default_rng(0)
    cv = _Canvas(font)
    lay = Layout(layout)
    x0 = 130 if layout == "A" else 150
    y = _header(cv, 110 if layout == "A" else 140)
    y = _text_fields(cv, lay, answers, y, x0)
    hw = np.zeros((PAGE_H, PAGE_W, 3), np.uint8) + 255  # handwriting layer
    style = WriterStyle.sample(rng)
    y = _numbers(cv, lay, answers, y, x0, style, rng, hw)
    questions = list(C.CHOICE_QUESTIONS)
    if layout == "B":  # same questions, table first: a second form version
        y = _table(cv, lay, answers, y, x0, style, rng, hw)
    for qid, question, options in questions:
        y = _choice(cv, lay, answers, y, x0, rng, hw, qid, question, options)
    y = _ranks(cv, lay, answers, y, x0, style, rng, hw)
    if layout == "A":
        y = _table(cv, lay, answers, y, x0, style, rng, hw)
    cv.text((x0, min(y + 10, PAGE_H - 90)), "ご協力ありがとうございました。", 28)
    img = np.asarray(cv.image).copy()
    img = np.minimum(img, hw)  # ink on paper: darker wins
    if answers is not None and answers.stamp:
        _stamp(img, answers.stamp, lay, font, rng)
    gt = _ground_truth(cv.lines, lay, answers)
    return img, lay, gt


def _ground_truth(lines: List[dict], lay: Layout, ans: Optional[C.Answers]) -> dict:
    fields: Dict[str, dict] = {}
    omr: Dict[str, dict] = {}
    hw_lines: List[dict] = []
    if ans is not None:
        for name, _ in _TEXT_FIELDS:
            fields[name] = {"value": getattr(ans, name), "kind": "typed"}
        for name in ("employees", "industry_code"):
            value = getattr(ans, name)
            fields[name] = {"value": value, "kind": "handwritten"}
            hw_lines.append(
                {"text": value, "bbox": lay.fields[name]["bbox"], "kind": "handwritten"}
            )
        for k in range(len(C.RANK_QUESTION[2])):
            name = f"{C.RANK_QUESTION[0]}_rank_{k}"
            value = str(ans.ranks[k]) if k in ans.ranks else ""
            fields[name] = {"value": value, "kind": "handwritten"}
            if value:
                hw_lines.append(
                    {
                        "text": value,
                        "bbox": lay.fields[name]["bbox"],
                        "kind": "handwritten",
                    }
                )
        for (r, c), value in ans.table.items():
            name = f"table_r{r}_c{c}"
            fields[name] = {"value": value, "kind": "handwritten"}
            hw_lines.append(
                {"text": value, "bbox": lay.fields[name]["bbox"], "kind": "handwritten"}
            )
        omr = {qid: {"answer": list(ans.choices[qid])} for qid in lay.omr}
    ordered = _reading_order(lines + hw_lines)
    return {
        "layout": lay.version,
        "lines": ordered,
        "text": "\n".join(ln["text"] for ln in ordered),
        "fields": fields,
        "omr": omr,
        "stamp": None if ans is None else ans.stamp,
    }


def to_gray(img: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)


# EOF
