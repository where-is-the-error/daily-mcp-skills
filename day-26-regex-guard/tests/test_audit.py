"""판정 묶음 — 점수·판정·비교·공격 문자열."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from regex_guard import audit as auditmod, model  # noqa: E402

from conftest import AFTER, BEFORE  # noqa: E402


def test_static_audit_has_no_measurement(before_static):
    assert before_static.measured_curves() == []
    assert before_static.measure_mode == "none"


def test_static_audit_marks_hold(before_static):
    assert before_static.verdict == "보류"
    assert before_static.score < 70


def test_after_static_passes(after_static):
    assert after_static.verdict == "통과"
    assert after_static.score == 100


def test_pattern_verdicts_counted(before_static):
    counts = before_static.pattern_verdicts()
    assert sum(counts.values()) == 11
    assert counts["보류"] >= 1


def test_severity_counts_are_unique_rules(before_static):
    counts = before_static.severity_counts()
    assert counts["block"] >= 1
    assert set(counts) == {"block", "warn", "info"}


def test_area_counts(before_static):
    areas = before_static.area_counts()
    assert "앵커" in areas


def test_resolve_pattern():
    report = auditmod.audit(model.load(BEFORE), measure_mode="none")
    assert report.resolve("email") is not None
    assert report.resolve("없음") is None


def test_risky_mode_measures_only_candidates():
    report = auditmod.audit(model.load(BEFORE), measure_mode="risky", timeout=0.08)
    measured = {item.unit.name for item in report.measured_curves()}
    assert "tags" in measured
    assert "port" not in measured


def test_risky_mode_finds_slow_patterns():
    report = auditmod.audit(model.load(BEFORE), measure_mode="risky", timeout=0.08)
    slow = [item for item in report.measured_curves()
            if item.measured and item.measured.cls in ("timeout", "exponential")]
    assert slow
    assert report.verdict == "보류"


def test_measured_pattern_verdict_blocked():
    report = auditmod.audit(model.load(BEFORE), measure_mode="risky", timeout=0.08)
    tags = report.resolve("tags")
    assert tags is not None
    assert tags.verdict == "보류"
    assert any(f.rule.startswith("backtrack-measured") for f in tags.findings)


def test_fixes_attached():
    report = auditmod.audit(model.load(BEFORE), measure_mode="none")
    email = report.resolve("email")
    assert email is not None and email.fixes


def test_fix_findings_only_for_equivalent():
    report = auditmod.audit(model.load(BEFORE), measure_mode="none")
    for item in report.patterns:
        if any(f.rule == "fix-available" for f in item.findings):
            assert any(fix.equivalent is True for fix in item.fixes)


def test_attack_report():
    result = auditmod.attack("tags", model.load(BEFORE), timeout=0.08)
    assert result["name"] == "tags"
    assert result["measured"]["class"] in ("timeout", "exponential", "quadratic")
    assert result["witness"]


def test_attack_unknown_name():
    import pytest
    with pytest.raises(KeyError):
        auditmod.attack("없음", model.load(BEFORE))


def test_attack_parse_error():
    ruleset = model.RuleSet(name="x", units=[model.PatternUnit("bad", "(", where="search")])
    assert "error" in auditmod.attack("bad", ruleset)


def test_compare_before_after():
    result = auditmod.compare(model.load(BEFORE), model.load(AFTER), timeout=0.08)
    assert result["before"]["score"] < result["after"]["score"]
    assert result["after"]["score"] == 100
    assert len(result["resolved"]) >= 10
    assert result["remaining"] == []


def test_compare_records_changed_matches():
    result = auditmod.compare(model.load(BEFORE), model.load(AFTER), timeout=0.08)
    names = {row["name"] for row in result["lost_matches"]}
    assert "username" in names


def test_compare_reports_missing_after_pattern():
    ruleset = model.RuleSet(name="after", units=[])
    result = auditmod.compare(model.load(BEFORE), ruleset, timeout=0.05)
    assert result["lost_matches"]


def test_as_dict_shape():
    report = auditmod.audit(model.load(AFTER), measure_mode="none")
    data = report.as_dict()
    assert set(data) >= {"ruleset", "patterns", "score", "verdict", "severity", "items"}
    assert data["score"] == 100


def test_pattern_report_as_dict():
    report = auditmod.audit(model.load(AFTER), measure_mode="none")
    item = report.patterns[0].as_dict()
    assert set(item) >= {"name", "pattern", "verdict", "findings", "fixes", "candidates"}


def test_seconds_recorded():
    report = auditmod.audit(model.load(AFTER), measure_mode="none")
    assert report.seconds >= 0


def test_measure_all_mode_covers_every_pattern():
    report = auditmod.audit(model.load(AFTER), measure_mode="all", timeout=0.05)
    assert len(report.measured_curves()) == len(report.patterns)
