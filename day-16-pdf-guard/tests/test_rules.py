"""규칙 41종 — 심은 비밀 13개를 각각 잡는지, 깨끗한 문서를 억울하게 잡지 않는지."""

from __future__ import annotations

import pytest

from pdf_guard.inspect import inspect
from pdf_guard.rules import (BLOCK, INFO, PENALTY, RULES, SEVERITY_LABEL, VERIFY_RULES, WARN,
                             Options, catalog, evaluate, explain)

from conftest import CLEAN, LEAK, PLANTED, REPORT, SCAN


@pytest.fixture(scope="module")
def leak():
    return evaluate(inspect(LEAK))


@pytest.fixture(scope="module")
def clean():
    return evaluate(inspect(REPORT))


@pytest.fixture(scope="module")
def scan():
    return evaluate(inspect(SCAN))


@pytest.fixture(scope="module")
def planted_report():
    return evaluate(inspect(PLANTED))


class TestCatalog:
    def test_rule_count(self):
        assert len(RULES) == 41

    def test_groups(self):
        assert {info.group for info in RULES.values()} == {"노출", "전달", "읽기", "확인"}

    def test_every_rule_explains_itself(self):
        for info in RULES.values():
            assert info.title.strip()
            assert info.checks.strip(), info.id
            assert info.fine_when.strip(), info.id
            assert info.severity in (BLOCK, WARN, INFO)

    def test_catalog_order(self):
        items = catalog()
        assert len(items) == 41
        groups = [info.group for info in items]
        assert groups == sorted(groups, key=["노출", "전달", "읽기", "확인"].index)

    def test_explain(self):
        text = explain("hidden-box-text")
        assert "검은 도형" in text
        assert "문제 아닌 때" in text
        assert "[막음]" in text

    def test_verify_rules(self):
        assert all(RULES[rule_id].group == "확인" for rule_id in VERIFY_RULES)
        assert len(VERIFY_RULES) == 5

    def test_labels(self):
        assert SEVERITY_LABEL == {BLOCK: "막음", WARN: "주의", INFO: "참고"}
        assert PENALTY[BLOCK] > PENALTY[WARN] > PENALTY[INFO]


class TestPlanted:
    """대조군 13쪽에 하나씩 심은 비밀 — 심은 규칙이 그 쪽에서 걸려야 한다."""

    CASES = [
        ("hidden-box-text", 1),
        ("white-text", 2),
        ("tiny-text", 3),
        ("hidden-annot-text", 4),
        ("metadata-author", 0),
        ("metadata-path", 0),
        ("metadata-draft", 0),
        ("xmp-history", 0),
        ("attachment", 0),
        ("hidden-layer", 0),
        ("form-values", 11),
        ("secret-pattern", 12),
        ("hidden-image-text", 13),
    ]

    @pytest.mark.parametrize("rule_id,page", CASES)
    def test_planted_rule_fires(self, planted_report, rule_id, page):
        hits = [finding for finding in planted_report.findings if finding.rule_id == rule_id]
        assert hits, rule_id
        if page:
            assert page in [finding.page for finding in hits]

    def test_all_thirteen_present(self, planted_report):
        found = {finding.rule_id for finding in planted_report.findings}
        assert {rule_id for rule_id, _ in self.CASES} <= found

    def test_planted_verdict(self, planted_report):
        assert planted_report.verdict == "보류"
        assert len(planted_report.by_severity(BLOCK)) == 6


class TestContract:
    def test_leak_score(self, leak):
        assert leak.score == 0
        assert leak.verdict == "보류"
        assert leak.rules_checked == 36

    def test_leak_counts(self, leak):
        assert len(leak.by_severity(BLOCK)) == 5
        assert len(leak.by_severity(WARN)) == 6
        assert len(leak.by_severity(INFO)) == 6

    def test_leak_block_rules(self, leak):
        assert {finding.rule_id for finding in leak.by_severity(BLOCK)} == {
            "hidden-box-text", "hidden-annot-text", "white-text", "tiny-text", "secret-pattern"}

    def test_leak_stats(self, leak):
        assert leak.stats["pages"] == 2
        assert leak.stats["hidden"] == 3
        assert leak.stats["secrets"] == 3
        assert leak.stats["chars"] > 150

    def test_clean_report_is_100(self, clean):
        assert clean.score == 100
        assert clean.verdict == "통과"
        assert clean.findings == []

    def test_scan_only(self, scan):
        assert scan.verdict == "주의"
        assert scan.score == 84
        assert {finding.rule_id for finding in scan.findings} == {
            "no-text-layer", "low-dpi-image"}


class TestFixed:
    def test_after_redact_no_blocks(self):
        from pdf_guard.redact import apply_plan, plan
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "fixed.pdf"
            facts = inspect(LEAK)
            result = apply_plan(LEAK, plan(facts, include_contact=True), out)
            after = evaluate(result.after)
            assert result.clean is True
            assert len(after.by_severity(BLOCK)) == 0
            assert after.score == 76
            assert after.verdict == "주의"


class TestOptions:
    def test_file_size_limit(self):
        facts = inspect(REPORT)
        result = evaluate(facts, Options(max_file_mb=0.001, near_file_mb=0.0005))
        assert any(finding.rule_id == "file-too-large" for finding in result.findings)

    def test_near_limit(self):
        facts = inspect(REPORT)
        result = evaluate(facts, Options(max_file_mb=100, near_file_mb=0.001))
        assert any(finding.rule_id == "file-near-limit" for finding in result.findings)

    def test_page_limit(self):
        facts = inspect(REPORT)
        result = evaluate(facts, Options(max_pages=1))
        assert any(finding.rule_id == "too-many-pages" for finding in result.findings)

    def test_body_size(self):
        facts = inspect(REPORT)
        result = evaluate(facts, Options(body_pt=20))
        assert any(finding.rule_id == "font-too-small" for finding in result.findings)

    def test_margin(self):
        facts = inspect(REPORT)
        result = evaluate(facts, Options(margin_mm=40))
        assert any(finding.rule_id == "no-margin" for finding in result.findings)

    def test_dense(self):
        facts = inspect(REPORT)
        result = evaluate(facts, Options(dense_chars=1))
        assert any(finding.rule_id == "dense-text" for finding in result.findings)

    def test_dpi(self):
        facts = inspect(SCAN)
        result = evaluate(facts, Options(min_dpi=500))
        assert any(finding.rule_id == "low-dpi-image" for finding in result.findings)

    def test_light_luma(self):
        facts = inspect(REPORT)
        result = evaluate(facts, Options(light_luma=-0.1))
        assert any(finding.rule_id == "low-contrast" for finding in result.findings)


class TestVerify:
    def test_verify_rules_not_run_by_default(self, leak):
        assert all(RULES[finding.rule_id].group != "확인" for finding in leak.findings)

    def test_verify_rules_can_run(self):
        facts = inspect(LEAK)
        facts.stats["lost_chars"] = 5
        facts.stats["pages_before"] = 3
        facts.stats["size_before"] = 1
        result = evaluate(facts, include_verify=True)
        ids = {finding.rule_id for finding in result.findings}
        assert "text-lost" in ids
        assert "page-count-changed" in ids

    def test_checked_count_is_verify_only(self):
        facts = inspect(LEAK)
        result = evaluate(facts, include_verify=True)
        assert result.rules_checked == 5
        assert {finding.rule_id for finding in result.findings} <= set(VERIFY_RULES)


class TestScoring:
    def test_penalty_once_per_rule(self):
        # planted 는 secret-pattern 이 1쪽과 12쪽 두 번 걸리지만 감점은 한 번
        facts = inspect(PLANTED)
        result = evaluate(facts)
        expected = sum(PENALTY[RULES[rule_id].severity]
                       for rule_id in {finding.rule_id for finding in result.findings})
        assert result.score == max(0, 100 - expected)

    def test_score_never_negative(self):
        assert inspect and evaluate(inspect(PLANTED)).score >= 0

    def test_idempotent(self):
        facts = inspect(LEAK)
        first = evaluate(facts)
        second = evaluate(facts)
        assert (first.score, first.verdict) == (second.score, second.verdict)

    def test_findings_sorted(self, leak):
        order = {BLOCK: 0, WARN: 1, INFO: 2}
        keys = [(order[finding.severity], finding.page) for finding in leak.findings]
        assert keys == sorted(keys)

    def test_no_verify_rule_in_findings(self, leak):
        assert not [finding for finding in leak.findings if finding.rule_id in VERIFY_RULES]
