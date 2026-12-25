"""Rules, dates and verdicts on real sidecars."""

import json
from contextlib import suppress

import pytest

from scitex_cv import sidecar_path_for
from scitex_cv._intake._files import append_jsonl, read_jsonl
from scitex_cv._intake._propose import (
    classify,
    find_date,
    load_rules,
    propose_all,
)

RULES = {
    "sensitive": [{"name": "insurance", "dest": "private", "any": ["Insurance"]}],
    "rules": [
        {"name": "invoice", "dest": "accounting", "any": ["Invoice", "請求書"]},
        {"name": "order", "dest": "orders", "any": ["Order"]},
        {
            "name": "card",
            "dest": "cards",
            "dateless": True,
            "decides": True,
            "geometry": {"long_edge_pt": [240, 270], "short_edge_pt": [140, 170]},
        },
    ],
}
CARD = {"pages": [{"w_pt": 258, "h_pt": 156}]}


@pytest.mark.parametrize(
    "text, record, verdict, dest",
    [
        ("請 求 書", {}, "classified", "accounting"),
        ("Invoice Order", {}, "ambiguous", ["accounting", "orders"]),
        ("Insurance Invoice", {}, "classified", "private"),
        ("Invoice", CARD, "classified", "accounting"),
        ("", CARD, "classified", "cards"),
        ("something else", {}, "unknown", None),
    ],
)
def test_classify_gives_verdict_and_place(text, record, verdict, dest):
    # Arrange
    rules = RULES
    # Act
    found = classify(text, record, rules)
    # Assert
    assert (found["verdict"], found["dest"]) == (verdict, dest)


@pytest.mark.parametrize(
    "text, date",
    [
        ("令和8年1月5日", "20260105"),
        ("平成元年 2月 3日", "19890203"),
        ("born 2001-02-03, issued 2026/01/05", "20260105"),
        ("valid until 2031-01-01, issued 2026-01-05", "20260105"),
        ("call 2010-26-00", None),
    ],
)
def test_find_date_takes_the_latest_past_one(text, date):
    # Arrange
    today = "20260601"
    # Act
    found = find_date(text, today)
    # Assert
    assert found[0] == date


@pytest.fixture
def config(tmp_path, configure):
    rules = tmp_path / "rules.yaml"
    rules.write_text(json.dumps(RULES), encoding="utf-8")  # JSON is YAML
    return configure(filing_rules=str(rules))


def _document(config, make_pdf, name, sidecar):
    path = make_pdf(config.staging / name)
    append_jsonl(config.manifest, {"staged": name, "sha256": "f" * 64})
    sidecar_path_for(path).write_bytes(sidecar)


def test_a_damaged_sidecar_does_not_stop_the_proposals(config, make_pdf, said):
    # Arrange
    page = {"index": 0, "status": "text", "text": "<p>Invoice</p> 2026-01-05"}
    whole = json.dumps({"pages": [page]}).encode()
    _document(config, make_pdf, "a.pdf", '{"pages": "書'.encode()[:-1])
    _document(config, make_pdf, "b.pdf", whole)
    # Act
    propose_all(config, said.append)
    # Assert
    assert [
        (r["verdict"], r["proposed_name"]) for r in read_jsonl(config.proposals)
    ] == [
        ("no_text", None),
        ("classified", "20260105_invoice_ffffffff.pdf"),
    ]


def test_without_rules_there_are_no_proposals(configure, said):
    # Arrange
    config = configure()
    # Act
    counts = propose_all(config, said.append)
    # Assert
    assert (counts, config.proposals.exists()) == ({}, False)


@pytest.mark.parametrize(
    "rule",
    [
        {"name": "invoice", "any": ["Invoice"]},
        {"name": "invoice", "dest": "x", "any": "Invoice"},
        {"name": "card", "dest": "x", "geometry": {"long_edge_pt": [1, 2]}},
    ],
    ids=["no dest", "text for a list", "half a geometry"],
)
def test_a_rule_that_cannot_work_is_refused_before_the_documents(tmp_path, rule):
    # Arrange
    path = tmp_path / "rules.yaml"
    path.write_text(json.dumps({"rules": [rule]}))
    # Act
    expected = pytest.raises(ValueError, match=r"rules\[0\]")
    # Assert
    with expected:
        load_rules(path)


def test_broken_rules_leave_the_old_proposals(config, make_pdf, said):
    # Arrange
    page = {"index": 0, "status": "text", "text": "<p>Invoice</p> 2026-01-05"}
    whole = json.dumps({"pages": [page]}).encode()
    _document(config, make_pdf, "b.pdf", whole)
    propose_all(config, said.append)
    config.filing_rules.write_text(json.dumps({"rules": [{"name": "x"}]}))
    # Act
    with suppress(ValueError):
        propose_all(config, said.append)
    # Assert
    assert [r["verdict"] for r in read_jsonl(config.proposals)] == ["classified"]
