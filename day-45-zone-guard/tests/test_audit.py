from helpers import BASE, lint, zone_with
from zone_guard.audit import (audit_zone, compare_audits, score_of, summarize,
                              verdict_of, zone_stats)
from zone_guard.finding import Finding
from zone_guard.rule_defs import BLOCK, HOLD, NOTE, WARN
from zone_guard.zone import load_text


def test_score_formula():
    assert score_of({BLOCK: 0, WARN: 0, NOTE: 5, HOLD: 0}) == 100
    assert score_of({BLOCK: 1, WARN: 0, NOTE: 0, HOLD: 0}) == 75
    assert score_of({BLOCK: 0, WARN: 1, NOTE: 0, HOLD: 0}) == 92
    assert score_of({BLOCK: 1, WARN: 2, NOTE: 0, HOLD: 0}) == 59
    assert score_of({BLOCK: 9, WARN: 0, NOTE: 0, HOLD: 0}) == 0   # 0 아래로 안 내려간다


def test_verdict_rules():
    assert verdict_of({BLOCK: 0, WARN: 0, NOTE: 3, HOLD: 0}) == "pass"
    assert verdict_of({BLOCK: 0, WARN: 1, NOTE: 0, HOLD: 0}) == "warn"
    assert verdict_of({BLOCK: 1, WARN: 0, NOTE: 0, HOLD: 0}) == "hold"
    assert verdict_of({BLOCK: 0, WARN: 0, NOTE: 0, HOLD: 1}) == "hold"   # 확인도 통과로 안 바꾼다


def test_audit_clean_zone_is_100_pass():
    res = audit_zone(load_text(BASE))
    assert res.score == 100 and res.verdict == "pass" and res.exit_code() == 0
    assert res.counts == {BLOCK: 0, WARN: 0, NOTE: 0, HOLD: 0}
    assert res.summary_line() == "점수 100/100 · 판정 통과 (막음 0 · 주의 0 · 참고 0 · 확인 0)"


def test_audit_zone_with_findings():
    res = audit_zone(zone_with("x IN A 10.0.0.1\n"))
    assert res.verdict == "warn" and res.counts[WARN] >= 1 and res.exit_code() == 1
    res2 = audit_zone(zone_with("x IN A 300.1.1.1\n"))
    assert res2.verdict == "hold" and res2.exit_code() == 2


def test_summarize_without_zone():
    res = summarize([Finding("file-empty", "x.zone", "레코드 0개", 1)])
    assert res.score == 75 and res.verdict == "hold"


def test_zone_stats():
    st = zone_stats(load_text(BASE))
    assert st["records"] == 5 and st["owners"] == 3 and st["rrsets"] == 4
    assert st["types"] == 3
    assert st["by_type"]["A"] == 2 and st["by_type"]["NS"] == 2
    assert st["ttl_min"] == 3600 and st["ttl_max"] == 3600 and st["default_ttl"] == 3600
    assert st["apex"] == "example.com." and st["origin"] == "example.com."


def test_zone_stats_unchecked_types():
    st = zone_stats(zone_with('h IN HINFO "a" "b"\n'))
    assert st["unchecked_types"] == ["HINFO"]


def test_compare_audits():
    before = audit_zone(zone_with("x IN CNAME www.example.com\nz 5 IN A 203.0.113.9\n"))
    after = audit_zone(load_text(BASE))
    cmp = compare_audits(before, after)
    assert cmp.before_score < cmp.after_score and cmp.after_score == 100
    assert "name-doubled-origin" in cmp.resolved_rules
    assert "ttl-too-low" in cmp.resolved_rules
    assert cmp.new_rules == []
    assert cmp.resolved_findings >= 2


def test_compare_new_rules():
    before = audit_zone(load_text(BASE))
    after = audit_zone(zone_with("x IN A 10.0.0.1\n"))
    cmp = compare_audits(before, after)
    assert "addr-private" in cmp.new_rules and cmp.new_findings >= 1
