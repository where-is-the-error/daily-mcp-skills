"""보고서 출력."""

from __future__ import annotations

from conftest import BUDGETS, GLOSSARY
from i18n_guard import report
from i18n_guard.audit import audit, compare
from i18n_guard.fix import apply_plan, build_plan
from i18n_guard.loader import load_catalog


def test_summary(broken_audit):
    text = report.render_summary(broken_audit, limit=5)
    assert "판정 보류" in text and "점수" in text
    assert "로케일" in text and "모르는 것" in text
    assert "먼저 볼 것" in text


def test_summary_fixed(fixed_audit):
    text = report.render_summary(fixed_audit)
    assert "판정 통과" in text and "걸린 것이 없습니다" not in text  # info 4건은 있다
    assert "100/100" in text


def test_locales_report(broken_audit):
    text = report.render_locales(broken_audit)
    assert "de" in text and "ko" in text and "번역률" in text


def test_states_report(broken_audit):
    text = report.render_states(broken_audit)
    assert "state-new" in text and "po-fuzzy" in text


def test_plural_report(broken_audit):
    text = report.render_plural(broken_audit)
    assert "one/few/many" in text or "one, few, many" in text
    assert "other" in text


def test_placeholder_report(broken_audit):
    text = report.render_placeholders(broken_audit)
    assert "자리표시자" in text


def test_glossary_report_without_glossary(fixed_catalog):
    result = audit(load_catalog(fixed_catalog.root))
    assert "용어집을 주지 않았습니다" in report.render_glossary(result)


def test_glossary_report(broken_audit):
    assert "메모" in report.render_glossary(broken_audit)


def test_length_report_without_budget(fixed_catalog):
    result = audit(load_catalog(fixed_catalog.root))
    assert "길이 예산을 주지 않았습니다" in report.render_length(result)


def test_length_report(broken_audit):
    assert "예산" in report.render_length(broken_audit)


def test_consistency_report(broken_audit):
    assert "editor.delete" in report.render_consistency(broken_audit)


def test_fix_plan_report(broken_catalog):
    text = report.render_fix_plan(build_plan(broken_catalog))
    assert "추가할 키" in text and "손으로 고칠 것" in text


def test_apply_report(broken_catalog, tmp_path):
    result = apply_plan(broken_catalog, tmp_path / "out")
    text = report.render_apply(result)
    assert "새 폴더" in text and "기존 번역이 사라지거나 바뀐 것: 0건" in text


def test_compare_report(broken_catalog, fixed_catalog):
    text = report.render_compare(compare(audit(broken_catalog), audit(fixed_catalog)))
    assert "→ 100" in text and "해결된 규칙" in text


def test_rules_report():
    text = report.render_rules()
    assert "missing-key" in text and "규칙" in text


def test_rules_by_area():
    text = report.render_rules("복수형")
    assert "plural-missing-other" in text and "missing-key" not in text


def test_rule_report():
    text = report.render_rule("state-new")
    assert "왜:" in text and "고치기:" in text


def test_rule_unknown():
    assert "모르는" in report.render_rule("nope")


def test_overview(broken_catalog, broken_audit):
    text = report.render_overview(broken_catalog, broken_audit)
    assert "읽는 형식" in text and "모르는 것" in text


def test_key_report(broken_audit):
    text = report.render_key(broken_audit, "home.plural")
    assert "home.plural" in text and "발견" in text


def test_key_report_missing(broken_audit):
    assert "찾지 못했습니다" in report.render_key(broken_audit, "no.such.key")


def test_findings_report_empty(fixed_audit):
    assert "없습니다" in report.render_findings(fixed_audit, [])
