"""검사 실행 — 점수·판정·결론."""

from __future__ import annotations

import json

import pytest

from conftest import make, operation
from tool_budget import check, plan, rules, spec


class TestRun:
    def test_clean_passes_100(self, clean_text):
        result = check.run(spec.load(clean_text))
        assert result.score == 100
        assert result.verdict == "pass"
        assert result.findings == ()

    def test_bloated_holds(self, bloated_text):
        result = check.run(spec.load(bloated_text))
        assert result.verdict == "hold"
        assert result.score < 60
        assert result.blocking()

    def test_block_wins_over_warn(self, bloated_text):
        result = check.run(spec.load(bloated_text))
        assert result.verdict == "hold"

    def test_warn_without_block(self):
        shield = spec.load(make({"/a": {"get": operation("getA")}}))
        result = check.run(shield)
        assert result.verdict == "warn"
        assert not result.blocking()

    def test_score_uses_weights(self):
        # 막음 1종이 걸리면 3/78 만큼 떨어진다 (규칙 45종 가중치 합 78)
        text = make({"/a/{id}": {"get": operation("getA")}})
        result = check.run(spec.load(text))
        lost = sum({"block": 3, "warn": 2, "info": 1}[f.severity]
                   for f in {f.rule: f for f in result.findings}.values())
        assert result.score == round(100 * (78 - lost) / 78)

    def test_skipped_rule_does_not_stop(self, monkeypatch):
        def boom(rule, ctx):
            raise RuntimeError("일부러")

        monkeypatch.setattr(rules.CATALOG["no-4xx-at-all"], "check", boom)
        result = check.run(spec.load(make({"/a": {"get": operation("getA")}})))
        assert any("no-4xx-at-all" in s for s in result.skipped)
        assert result.findings is not None

    def test_only_one_rule(self, bloated_text):
        result = check.run(spec.load(bloated_text), only="deprecated-exposed")
        assert {f.rule for f in result.findings} <= {"deprecated-exposed"}
        assert result.findings

    def test_only_unknown_raises(self, clean_text):
        with pytest.raises(KeyError):
            check.run(spec.load(clean_text), only="nope")

    def test_drift_findings_included(self, clean_text):
        from tool_budget.drift import DriftResult
        from tool_budget.types import Finding

        drift = DriftResult(findings=(Finding(rule="response-missing-required", severity="block",
                                              title="필수 필드가 응답에 없다", evidence="/id — 없다"),))
        result = check.run(spec.load(clean_text), drift=drift)
        assert result.blocking()
        assert result.verdict == "hold"

    def test_argues_block(self, bloated_text):
        result = check.run(spec.load(bloated_text))
        assert "내보내면 안 된다" in result.argues

    def test_argues_warn(self):
        result = check.run(spec.load(make({"/a": {"get": operation("getA")}})))
        assert "내보낼 수는 있다" in result.argues

    def test_argues_pass(self, clean_text):
        assert "막는 항목이 없다" in check.run(spec.load(clean_text)).argues

    def test_budget_changes_verdict(self):
        shield = spec.load(make({f"/a{i}": {"get": operation(f"getA{i}")} for i in range(10)}))
        assert check.run(shield, budget_tools=40).verdict == "pass"
        assert check.run(shield, budget_tools=5).verdict == "warn"  # 툴 예산 초과는 주의
        assert check.run(shield, budget_tokens=1).verdict == "hold"  # 토큰 예산 초과는 막음


class TestSurfaceAndAlternative:
    def test_surface_is_all_strategy(self, bloated_text):
        chosen = check.surface(spec.load(bloated_text))
        assert chosen.strategy == "all"
        assert chosen.cost.tools == 20

    def test_alternative_auto(self, clean_text):
        chosen = check.alternative(spec.load(clean_text), "auto")
        assert chosen.strategy == "all"

    def test_alternative_named(self, bloated_text):
        assert check.alternative(spec.load(bloated_text), "grouped").strategy == "grouped"

    def test_alternative_unknown_raises(self, clean_text):
        with pytest.raises(ValueError):
            check.alternative(spec.load(clean_text), "nope")


class TestReportText:
    def test_check_report_has_sections(self, bloated_text):
        from tool_budget import report

        shield = spec.load(bloated_text)
        text = report.check_report(shield, check.run(shield))
        for needle in ("검사 —", "점수", "결론", "걸린 것", "한계"):
            assert needle in text

    def test_check_report_counts(self, bloated_text):
        from tool_budget import report

        shield = spec.load(bloated_text)
        result = check.run(shield)
        text = report.check_report(shield, result)
        assert f"규칙 45종 중 {len({f.rule for f in result.findings})}종 걸림" in text

    def test_rule_lines_one(self):
        from tool_budget import report

        text = report.rule_lines("tool-name-collision")
        assert "보는 것" in text and "문제 아닌 때" in text

    def test_rule_lines_all(self):
        from tool_budget import report

        text = report.rule_lines()
        assert "규칙 45종" in text
        assert text.count("[") >= 45

    def test_spec_lines(self, bloated_text):
        from tool_budget import report

        shield = spec.load(bloated_text)
        text = "\n".join(report.spec_lines(shield))
        assert "조작 20개" in text
        assert "Shop API" in text

    def test_plan_lines_mentions_notes(self, bloated_text):
        from tool_budget import report

        shield = spec.load(bloated_text)
        chosen = plan.build("hybrid", shield, k=5)
        text = report.plan_lines(shield, chosen)
        assert "왜 이 전략인가" in text
        assert "덮지 못한 조작: 0개" in text

    def test_compare_lines(self, bloated_text):
        from tool_budget import report

        shield = spec.load(bloated_text)
        diff = plan.compare(plan.plan_all(shield), plan.plan_grouped(shield))
        text = report.compare_lines(diff)
        assert "비교 — all → grouped" in text
        assert "타입이 남은 조작" in text
