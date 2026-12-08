"""점수·판정·비교."""

from __future__ import annotations

from nginx_guard.audit import EXIT, WEIGHTS, audit, compare, score_of, verdict_of
from nginx_guard.rules import Finding, RULES

from conftest import build_model


def finding(severity, rule="syntax-error"):
    rule_meta = RULES[rule]
    return Finding(rule, rule_meta.area, severity, rule_meta.title, "x", "", "", "")


def test_weights():
    assert WEIGHTS == {"block": 20, "warn": 6, "info": 1}


def test_score_no_findings():
    assert score_of([]) == 100


def test_score_one_block():
    assert score_of([finding("block")]) == 80


def test_score_floor_zero():
    assert score_of([finding("block")] * 9) == 0


def test_score_mixed():
    assert score_of([finding("block"), finding("warn"), finding("info")]) == 73


def test_verdict_pass():
    assert verdict_of([]) == "통과"


def test_verdict_warn():
    assert verdict_of([finding("info"), finding("warn")]) == "주의"


def test_verdict_hold():
    assert verdict_of([finding("warn"), finding("block")]) == "보류"


def test_exit_codes():
    assert EXIT == {"통과": 0, "주의": 1, "보류": 2}


def test_audit_counts_and_areas():
    result = audit(build_model("listen 80; ssl_protocols TLSv1; gzip on;"))
    assert result.counts["block"] >= 1
    assert result.verdict == "보류"
    assert result.areas


def test_audit_by_rule():
    result = audit(build_model("listen 80;"))
    by_rule = result.by_rule()
    assert "server-tokens-on" in by_rule
    assert len(by_rule["server-tokens-on"]) >= 1


def test_audit_fix_plan_puts_blocks_first():
    result = audit(build_model("ssl_protocols TLSv1; gzip on; listen 80;"))
    assert result.fix_plan[0].severity == "block"


def test_audit_exit_code():
    result = audit(build_model("listen 80;"))
    assert result.exit_code in (0, 1, 2)


def test_compare_fixed_and_score():
    before = audit(build_model("listen 80; ssl_protocols TLSv1; gzip on;"))
    after = audit(build_model("server_tokens off; ssl_protocols TLSv1.2; gzip on; gzip_vary on;"))
    diff = compare(before, after)
    assert "tls-old-protocol" in diff.fixed
    assert diff.score_delta > 0
    assert diff.verdict_changed


def test_compare_added():
    before = audit(build_model("server_tokens off;"))
    after = audit(build_model("ssl_protocols TLSv1;"))
    diff = compare(before, after)
    assert "tls-old-protocol" in diff.added


def test_compare_same():
    before = audit(build_model("listen 80;"))
    diff = compare(before, before)
    assert diff.fixed == [] and diff.added == [] and diff.score_delta == 0
