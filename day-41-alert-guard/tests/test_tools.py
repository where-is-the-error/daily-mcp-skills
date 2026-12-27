"""도구 스크립트의 작은 단위들 — 코퍼스 필터·정규식 표본·후보 라벨·구조 판정."""

from __future__ import annotations

import crosscheck
import corpus_probe

import testkit as T


def test_corpus_probe_path_filter():
    ok = corpus_probe._ok_path
    assert ok("deploy/rules/alerts.yml")
    assert ok("monitoring/alertmanager.yaml")
    assert not ok("templates/alertmanager.yml.j2")
    assert not ok("rules.yaml.tmpl")
    assert not ok("rules.yml.example")
    assert not ok("rules.yml.old")
    assert not ok("rules.md")
    assert not ok("rules.json")


def test_corpus_probe_summarize():
    rows = [
        {"verdict": "pass", "findings": [{"rule": "rule-x", "severity": "note"}]},
        {"verdict": "warn", "findings": [{"rule": "rule-y", "severity": "warn"}, {"rule": "rule-y", "severity": "warn"}]},
        {"verdict": "hold", "findings": [{"rule": "expr-z", "severity": "block"}]},
    ]
    summary = corpus_probe.summarize_rule_results(rows)
    assert summary["verdicts"] == {"pass": 1, "warn": 1, "hold": 1}
    assert summary["severity_totals"] == {"block": 1, "warn": 2, "note": 1, "hold": 0}
    assert summary["top_rules"][0] == ("rule-y", 2)
    assert summary["distinct_rules_hit"] == 3


def test_crosscheck_sample_from_regex():
    assert crosscheck.sample_from_regex("api|web") in ("api", "web")
    assert crosscheck.sample_from_regex("api.*") == "apix"
    assert crosscheck.sample_from_regex("(?=api).*") is None
    assert crosscheck.sample_from_regex("[a-z]+") == "a"


def test_crosscheck_candidate_label_sets():
    bundle, _ = T.load_example("after")
    combos = crosscheck.candidate_label_sets(bundle.alertmanager, limit=12)
    assert 1 <= len(combos) <= 12
    assert all(c["alertname"] == "TestAlert" for c in combos)
    assert any(c.get("severity") == "critical" for c in combos)
    assert any(c.get("severity") == "__nomatch__" for c in combos)


def test_crosscheck_structural_blocks_before_after():
    bundle, before = T.load_example("before")
    _, after = T.load_example("after")
    assert crosscheck.structural_blocks(before)
    assert crosscheck.structural_blocks(after) == []


def test_crosscheck_am_blocks_excludes_security():
    bundle, before = T.load_example("before")
    blocks = crosscheck.am_blocks(before)
    assert "am-root-route-matchers" in blocks
    assert "am-url-secret" not in blocks and "am-webhook-url-insecure" not in blocks
