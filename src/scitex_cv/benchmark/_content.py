#!/usr/bin/env python3
# File: src/scitex_cv/benchmark/_content.py
"""What goes on a synthetic answer sheet: the questionnaire and its answers.

The questionnaire is a generic business survey (employment, wages, bonuses)
of the kind chambers of commerce and regional research institutes send by
FAX. It names no real organisation. Values are sampled per page from small
built-in vocabularies, so every ground-truth string is known exactly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

TITLE = "雇用・賃金動向に関するアンケート 回答用紙"
INSTRUCTION = "該当する番号を○で囲み、数字は枠内に記入してください。"

# (id, question, options). Single choice unless noted on the sheet.
CHOICE_QUESTIONS: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = (
    (
        "q1",
        "問1 今年度の賃上げ(定期昇給を含む)の実施状況",
        ("実施した", "実施予定", "実施しない", "未定"),
    ),
    ("q2", "問2 前年同期と比べた従業員数", ("増加", "横ばい", "減少")),
    (
        "q3",
        "問3 賃上げの最も大きな理由",
        ("人材確保", "物価上昇", "業績改善", "同業他社の動向", "その他"),
    ),
    ("q4", "問4 今年の賞与の支給状況", ("増額", "前年並み", "減額", "支給なし")),
    ("q5", "問5 現在の人手の過不足感", ("過剰", "適正", "やや不足", "不足")),
)
RANK_QUESTION = (
    "q6",
    "問6 今後重視する取り組みを上位3つまで選び、枠に順位(1〜3)を記入",
    ("賃金引上げ", "人材育成", "設備投資", "業務のデジタル化", "働き方改革"),
)
TABLE_ROWS = ("正社員", "パート・アルバイト", "契約・派遣")
TABLE_COLS = ("人数(人)", "前年比増減(人)")

_CORP_PREFIX = ("株式会社", "有限会社", "合同会社")
_CORP_STEM = (
    "駿河",
    "遠州",
    "富岳",
    "清水",
    "大井川",
    "天竜",
    "浜名",
    "伊豆",
    "三保",
    "葵",
)
_CORP_SUFFIX = (
    "製作所",
    "工業",
    "商事",
    "運輸",
    "建設",
    "精機",
    "食品",
    "電機",
    "印刷",
    "物産",
)
_SURNAMES = (
    "佐藤",
    "鈴木",
    "高橋",
    "田中",
    "渡辺",
    "伊藤",
    "山本",
    "中村",
    "小林",
    "加藤",
    "望月",
    "杉山",
)
_GIVEN = ("一郎", "健太", "裕子", "美穂", "大輔", "直樹", "恵", "隆", "陽子", "誠")
_DEPTS = ("総務部", "人事部", "経理課", "管理部", "総務課")


@dataclass
class Answers:
    """Every value written on one sheet: the ground truth of a page."""

    company: str
    department: str
    respondent: str
    phone: str
    date: str
    employees: str  # boxed digits, right-aligned in 4 cells, unpadded
    industry_code: str  # boxed digits, 2 cells
    choices: Dict[str, List[int]]  # question id -> circled option indices
    ranks: Dict[int, int]  # option index -> written rank (1..3)
    table: Dict[Tuple[int, int], str]  # (row, col) -> handwritten number
    stamp: Optional[str] = None  # surname on the seal, if stamped
    extra: Dict[str, str] = field(default_factory=dict)


def _company(rng: np.random.Generator) -> str:
    prefix = _CORP_PREFIX[int(rng.integers(len(_CORP_PREFIX)))]
    stem = _CORP_STEM[int(rng.integers(len(_CORP_STEM)))]
    suffix = _CORP_SUFFIX[int(rng.integers(len(_CORP_SUFFIX)))]
    return prefix + stem + suffix if rng.random() < 0.6 else stem + suffix + prefix


def _choices(
    rng: np.random.Generator, n_options: int, p_blank: float, p_multi: float
) -> List[int]:
    u = rng.random()
    if u < p_blank:
        return []
    if u < p_blank + p_multi:
        return sorted(int(i) for i in rng.choice(n_options, size=2, replace=False))
    return [int(rng.integers(n_options))]


def sample_answers(
    rng: np.random.Generator,
    p_blank: float = 0.05,
    p_multi: float = 0.03,
    p_stamp: float = 0.6,
) -> Answers:
    """Sample one respondent's answers.

    ``p_blank`` / ``p_multi`` set how often a choice question is left blank or
    has two circles (an invalid answer the reader should report, not guess).
    """
    surname = _SURNAMES[int(rng.integers(len(_SURNAMES)))]
    given = _GIVEN[int(rng.integers(len(_GIVEN)))]
    phone = (
        f"0{rng.integers(10, 99)}-{rng.integers(100, 999)}-{rng.integers(0, 10000):04d}"
    )
    reiwa = int(rng.integers(7, 10))
    date = f"令和{reiwa}年{rng.integers(1, 13)}月{rng.integers(1, 29)}日"
    employees = int(
        rng.choice(
            [rng.integers(1, 30), rng.integers(30, 300), rng.integers(300, 3000)]
        )
    )
    choices = {
        qid: _choices(rng, len(opts), p_blank, p_multi)
        for qid, _, opts in CHOICE_QUESTIONS
    }
    n_rank = int(rng.integers(0, 4)) if rng.random() < 0.1 else 3
    picked = rng.choice(len(RANK_QUESTION[2]), size=n_rank, replace=False)
    ranks = {int(opt): k + 1 for k, opt in enumerate(picked)}
    table: Dict[Tuple[int, int], str] = {}
    for r in range(len(TABLE_ROWS)):
        count = int(rng.integers(0, max(2, employees)))
        table[(r, 0)] = str(count)
        delta = int(rng.integers(-5, 6))
        table[(r, 1)] = str(delta) if delta >= 0 else f"-{abs(delta)}"
    return Answers(
        company=_company(rng),
        department=_DEPTS[int(rng.integers(len(_DEPTS)))],
        respondent=f"{surname} {given}",
        phone=phone,
        date=date,
        employees=str(employees),
        industry_code=f"{int(rng.integers(1, 100)):02d}",
        choices=choices,
        ranks=ranks,
        table=table,
        stamp=surname if rng.random() < p_stamp else None,
    )


# EOF
