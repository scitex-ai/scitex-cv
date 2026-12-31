#!/usr/bin/env python3
"""Say where each document probably belongs. Nothing is moved or renamed.

The rules are data of the installation (``intake.filing_rules``), not code::

    sensitive:                       # looked at first, first match decides
      - {name: insurance, dest: private/insurance, any: [Insurance card]}
    rules:
      - {name: invoice, dest: accounting, slug: invoice, any: [Invoice]}
      - {name: contract, dest: legal, all: [Agreement, Signature], max_pages: 9}
      - {name: card, dest: cards, dateless: true, decides: true,
         geometry: {long_edge_pt: [240, 270], short_edge_pt: [140, 170]}}

Verdicts: ``classified``, ``ambiguous`` (several rules, or no date found),
``unknown`` (text, and no rule for it) and ``no_text`` (nothing recovered to
match against, which says something about the OCR and nothing about the rules).
"""

from __future__ import annotations

import datetime
import json
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ._bands import band_pages, looks_layout
from ._config import IntakeConfig, import_yaml
from ._files import last_by_staged, write_atomic
from ._worker import document_pages

#: From this many pages on, one PDF is probably several documents.
MULTI_DOCUMENT_PAGES = 3

_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")
_ERA = {"令和": 2018, "平成": 1988, "昭和": 1925}
_ERA_DATE = re.compile(
    r"(令和|平成|昭和)\s*(\d{1,2}|元)\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日"
)
_WESTERN_DATE = re.compile(r"(20\d{2})\s*[年/\-.]\s*(\d{1,2})\s*[月/\-.]\s*(\d{1,2})")


def _squeeze(text: Optional[str]) -> str:
    """Drop all whitespace: OCR sets characters of a heading apart."""
    return _SPACE.sub("", text or "")


def document_text(path: Path) -> Tuple[str, Dict[str, int]]:
    """All recovered characters, and how many pages came from which reading."""
    by_page: Dict[int, List[str]] = {}
    seen = {"text_layer": 0, "ocr": 0, "bands": 0, "no_text": 0}
    for page in document_pages(path) or []:
        text = page.get("text")
        if page.get("status") == "text" and text and not looks_layout(text):
            by_page.setdefault(page.get("index", 0), []).append(_TAG.sub(" ", text))
            layer = page.get("source") == "pdf-text-layer"
            seen["text_layer" if layer else "ocr"] += 1
        else:
            seen["no_text"] += 1
    for index, page in band_pages(path).items():
        if page.get("status") == "text" and page.get("text"):
            by_page.setdefault(int(index), []).append(_TAG.sub(" ", page["text"]))
            seen["bands"] += 1
            seen["no_text"] = max(0, seen["no_text"] - 1)
    return "\n".join(part for i in sorted(by_page) for part in by_page[i]), seen


def all_dates(text: str) -> List[Tuple[str, str]]:
    """Every date as (YYYYMMDD, form). A day that does not exist is dropped:
    digits inside a reference number match the pattern too."""
    found = []
    for form, pattern in (("era", _ERA_DATE), ("western", _WESTERN_DATE)):
        for match in pattern.finditer(text):
            *era, year, month, day = match.groups()
            number = 1 if year == "元" else int(year)
            number += _ERA[era[0]] if era else 0
            try:
                date = datetime.date(number, int(month), int(day))
            except ValueError:
                continue
            found.append((date.strftime("%Y%m%d"), form))
    return found


def find_date(text: str, today: str) -> Tuple[Optional[str], str, List[str]]:
    """The latest date that is not in the future, its form, and all candidates.

    Not the first one: forms name older dates, such as a birthday, before the
    day they were issued.
    """
    found = all_dates(text)
    usable = [entry for entry in found if entry[0] <= today]
    date, form = max(usable) if usable else (None, "none")
    return date, form, [value for value, _ in found]


def _match_geometry(box: Dict[str, Any], record: Dict[str, Any]) -> Optional[str]:
    pages = record.get("pages")
    if not pages:
        return None
    edges = pages[0]["w_pt"], pages[0]["h_pt"]
    long_edge, short_edge = max(edges), min(edges)
    if not box["long_edge_pt"][0] <= long_edge <= box["long_edge_pt"][1]:
        return None
    if not box["short_edge_pt"][0] <= short_edge <= box["short_edge_pt"][1]:
        return None
    return f"page geometry {long_edge:.0f}x{short_edge:.0f}pt"


def match(rule: Dict[str, Any], text: str, record: Dict[str, Any]) -> Optional[str]:
    """The evidence when ``rule`` holds for the whole document, else None."""
    limit = rule.get("max_pages")
    if limit is not None and (record.get("page_count") or 0) > limit:
        return None
    if rule.get("geometry"):
        return _match_geometry(rule["geometry"], record)
    packed = _squeeze(text)
    required = [_squeeze(phrase) for phrase in rule.get("all") or []]
    if not all(phrase in packed for phrase in required):
        return None
    for phrase in required + [_squeeze(phrase) for phrase in rule.get("any") or []]:
        at = packed.find(phrase)
        if at >= 0:
            return f"{phrase!r} in {packed[max(0, at - 20) : at + 40]!r}"
    return None


def _decided(rule: Dict[str, Any], evidence: str, **extra) -> Dict[str, Any]:
    return {
        "verdict": "classified",
        "rule": rule["name"],
        "dest": rule["dest"],
        "slug": rule.get("slug", rule["name"]),
        "evidence": evidence,
        **extra,
    }


def classify(
    text: str, record: Dict[str, Any], rules: Dict[str, Any]
) -> Dict[str, Any]:
    """Text outranks shape: a page that says what it is, is not a card because
    it happens to have the size of one."""
    for rule in rules.get("sensitive") or []:
        evidence = match(rule, text, record)
        if evidence:
            return _decided(rule, evidence, sensitive=True)

    by_text, by_shape = [], []
    for rule in rules.get("rules") or []:
        evidence = match(rule, text, record)
        if evidence:
            hits = by_shape if rule.get("geometry") else by_text
            hits.append((rule, evidence))
    decisive = [hit for hit in by_shape if hit[0].get("decides")][:1]
    hits = by_text or decisive or by_shape
    if not hits:
        return {"verdict": "unknown", "rule": None, "dest": None, "evidence": None}
    if len(hits) > 1:
        return {
            "verdict": "ambiguous",
            "rule": [rule["name"] for rule, _ in hits],
            "dest": [rule["dest"] for rule, _ in hits],
            "evidence": [evidence for _, evidence in hits],
        }
    rule, evidence = hits[0]
    return _decided(rule, evidence, dateless=bool(rule.get("dateless")))


def _is_words(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(word, str) for word in value)


def load_rules(path: Path) -> Dict[str, Any]:
    """Read the rules and check them. A rule that cannot work is refused here,
    where it is one message, and not once per document."""
    rules = import_yaml().safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(rules, dict):
        raise ValueError("the file must be a mapping with `sensitive` and `rules`")
    for section in ("sensitive", "rules"):
        entries = rules.get(section) or []
        if not isinstance(entries, list):
            raise ValueError(f"{section} must be a list")
        for position, rule in enumerate(entries):
            where = f"{section}[{position}]"
            if not isinstance(rule, dict):
                raise ValueError(f"{where} must be a mapping")
            for key in ("name", "dest"):
                if not isinstance(rule.get(key), str) or not rule[key]:
                    raise ValueError(f"{where} has no {key}")
            for key in ("any", "all"):
                if rule.get(key) is not None and not _is_words(rule[key]):
                    raise ValueError(f"{where}.{key} must be a list of texts")
            box = rule.get("geometry")
            for key in ("long_edge_pt", "short_edge_pt") if box else ():
                if not isinstance(box, dict) or len(box.get(key) or ()) != 2:
                    raise ValueError(f"{where}.geometry needs {key}: [from, to]")
    return rules


def propose(
    path: Path, record: Dict[str, Any], rules: Dict[str, Any], today: str
) -> Dict[str, Any]:
    """One proposal, with the observations it rests on beside it."""
    text, seen = document_text(path)
    result = classify(text, record, rules)
    verdict, evidence = result["verdict"], result["evidence"]
    date, source, candidates = find_date(text, today)
    if verdict == "classified" and date is None:
        if result.get("dateless"):
            # Labelled "scan": when it was scanned, not a date of the document.
            stamp = time.localtime(record.get("mtime", 0))
            date, source = time.strftime("%Y%m%d", stamp), "scan"
        else:
            verdict = "ambiguous"
            evidence = f"{evidence} | no date found in the text"
    elif verdict != "classified" and not text.strip():
        verdict = "no_text"
        evidence = f"{seen['no_text']} page(s) produced no characters"
    name = None
    if verdict == "classified":
        name = f"{date}_{result['slug']}_{record['sha256'][:8]}{path.suffix}"
    return {
        "staged": path.name,
        "source_name": record.get("source_name"),
        "pages": record.get("page_count"),
        "verdict": verdict,
        "rule": result["rule"],
        "dest": result["dest"],
        "proposed_name": name,
        "date": date,
        "date_source": source,
        "date_candidates": candidates,
        "evidence": evidence,
        "text_pages": seen,
        "text_chars": len(text),
        "needs_splitting": (record.get("page_count") or 0) >= MULTI_DOCUMENT_PAGES,
    }


def propose_all(config: IntakeConfig, say: Callable[[str], None]) -> Dict[str, int]:
    """Rewrite ``proposals.jsonl``. Returns the number of each verdict."""
    if config.filing_rules is None:
        return {}
    rules = load_rules(config.filing_rules)
    before = last_by_staged(config.proposals)
    today = time.strftime("%Y%m%d")
    counts: Dict[str, int] = {}
    lines = []
    for staged, record in last_by_staged(config.manifest).items():
        path = config.staging / staged
        if not path.exists():
            continue
        try:
            proposal = propose(path, record, rules, today)
        except (KeyError, TypeError, ValueError, OSError) as exc:
            counts["failed"] = counts.get("failed", 0) + 1
            say(f"  {staged}: no new proposal, {type(exc).__name__}: {exc}")
            if staged in before:  # the last one it had is better than none
                lines.append(json.dumps(before[staged], ensure_ascii=False) + "\n")
            continue
        counts[proposal["verdict"]] = counts.get(proposal["verdict"], 0) + 1
        lines.append(json.dumps(proposal, ensure_ascii=False) + "\n")
    write_atomic(config.proposals, "".join(lines))
    say("proposals: " + " ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    return counts


# EOF
