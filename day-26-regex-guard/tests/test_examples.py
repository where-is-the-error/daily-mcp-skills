"""예제 before → after — 이 도구가 실제로 무엇을 바꾸는지."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from regex_guard import audit as auditmod, model  # noqa: E402

from conftest import AFTER, BEFORE  # noqa: E402


def test_before_and_after_are_real_bundles():
    assert len(model.load(BEFORE)) == 11
    assert len(model.load(AFTER)) == 11


def test_before_holds_after_passes(after_static, before_static):
    assert before_static.verdict == "보류"
    assert after_static.verdict == "통과"
    assert after_static.score == 100


def test_before_score_is_not_zero():
    # 예제는 '전부 망가진' 것이 아니라 흔한 실수 모음이다
    report = auditmod.audit(model.load(BEFORE), measure_mode="none")
    assert 30 <= report.score <= 65


def test_compare_resolves_many_rules():
    result = auditmod.compare(model.load(BEFORE), model.load(AFTER), timeout=0.08)
    assert len(result["resolved"]) >= 15
    assert result["remaining"] == []
    assert result["introduced"] == []


def test_after_has_no_findings_at_all(after_static):
    assert after_static.findings == []


def test_two_patterns_really_blow_up():
    report = auditmod.audit(model.load(BEFORE), measure_mode="risky", timeout=0.08)
    slow = [item.unit.name for item in report.measured_curves()
            if item.measured and item.measured.cls in ("timeout", "exponential", "quadratic")]
    assert {"tags", "path"} <= set(slow)


def test_email_newline_leak_is_caught():
    report = auditmod.audit(model.load(BEFORE), measure_mode="none")
    email = report.resolve("email")
    assert email is not None
    assert any(f.rule == "anchor-dollar-newline" for f in email.findings)


def test_username_prefix_leak_is_caught():
    report = auditmod.audit(model.load(BEFORE), measure_mode="none")
    username = report.resolve("username")
    assert username is not None
    assert any(f.rule == "anchor-prefix-passes" for f in username.findings)


def test_examples_have_readme_pointers():
    readme = (Path(__file__).resolve().parent.parent / "README.md")
    assert readme.exists()
