"""고치기 — 자동 수정본을 새 파일에 쓰고 다시 잰다. 원본은 그대로, 덮어쓰기 거부."""

from __future__ import annotations

from pathlib import Path

import pytest

import testkit as T
from alert_guard import audit as A
from alert_guard import fix as F
from alert_guard import ruleset as RS


def test_fix_rules_before_changes(tmp_path):
    bundle, before = T.load_example("before")
    original = (T.EXAMPLES / "before" / "rules.yml").read_bytes()
    out = tmp_path / "rules-fixed.yml"
    outcome = F.apply_rules_fix(bundle, bundle.rule_files[0], str(out), before)
    assert len(outcome.changes) == 4
    joined = "\n".join(outcome.changes)
    assert "labels.value" in joined and "labels.alertname" in joined and "`for` 제거" in joined
    assert outcome.after.counts["block"] < before.counts["block"]
    assert outcome.after.counts["warn"] <= before.counts["warn"]
    assert (T.EXAMPLES / "before" / "rules.yml").read_bytes() == original   # 원본 불변
    assert out.exists()


def test_fix_rules_output_reparses(tmp_path):
    bundle, before = T.load_example("before")
    out = tmp_path / "rules-fixed.yml"
    outcome = F.apply_rules_fix(bundle, bundle.rule_files[0], str(out), before)
    entry = RS.load_rules_text(out.name, out.read_text(encoding="utf-8"))
    assert entry.yaml.ok and entry.groups


def test_fix_rules_refuses_overwrite(tmp_path):
    bundle, before = T.load_example("before")
    out = tmp_path / "rules-fixed.yml"
    F.apply_rules_fix(bundle, bundle.rule_files[0], str(out), before)
    with pytest.raises(FileExistsError):
        F.apply_rules_fix(bundle, bundle.rule_files[0], str(out), before)


def test_fix_rules_requires_yaml_suffix(tmp_path):
    bundle, before = T.load_example("before")
    with pytest.raises(ValueError):
        F.apply_rules_fix(bundle, bundle.rule_files[0], str(tmp_path / "rules.txt"), before)


def test_fix_rules_moves_value_and_drops_for_on_record():
    text = T.rules_text(T.make_group([
        T.alert_rule(labels={"severity": "warning", "value": "{{ $value }}", "alertname": "X"}),
        T.record_rule(**{"for": "5m"}),
    ]))
    entry = RS.load_rules_text("rules.yml", text)
    fixed, changes, skipped = F.fix_rules_text(entry)
    assert any("$value" in c for c in changes)
    assert any("alertname" in c for c in changes)
    assert any("for" in c for c in changes)
    assert "value: '{{ $value | humanize }}'" in fixed or 'value: "{{ $value | humanize }}"' in fixed
    assert "alertname" not in fixed.split("record:")[0]
    reparsed = RS.load_rules_text("fixed.yml", fixed)
    assert reparsed.groups[0].rules[0].labels == {"severity": "warning"}
    assert "value" in reparsed.groups[0].rules[0].annotations
    assert not reparsed.groups[0].rules[1].for_given


def test_fix_rules_removes_exact_duplicate():
    text = T.rules_text(T.make_group([T.alert_rule(), T.alert_rule()]))
    entry = RS.load_rules_text("rules.yml", text)
    fixed, changes, _ = F.fix_rules_text(entry)
    assert any("중복 규칙 제거" in c for c in changes)
    assert len(RS.load_rules_text("fixed.yml", fixed).groups[0].rules) == 1


def test_fix_rules_noop_on_after_example():
    bundle, _ = T.load_example("after")
    _, changes, skipped = F.fix_rules_text(bundle.rule_files[0])
    assert changes == []


def test_fix_rules_unreadable_structure():
    entry = RS.load_rules_text("rules.yml", "foo: bar\n")
    fixed, changes, skipped = F.fix_rules_text(entry)
    assert fixed is None and skipped


def test_fix_alertmanager_before(tmp_path):
    bundle, before = T.load_example("before")
    out = tmp_path / "alertmanager-fixed.yml"
    outcome = F.apply_alertmanager_fix(bundle, str(out), before)
    assert len(outcome.changes) == 2
    joined = "\n".join(outcome.changes)
    assert "match/match_re" in joined and "source_match*" in joined
    assert "am-legacy-match" not in outcome.after.rules_hit
    assert "am-inhibit-legacy-match" not in outcome.after.rules_hit
    assert outcome.after.counts["note"] < before.counts["note"]


def test_fix_alertmanager_refuses_overwrite_and_suffix(tmp_path):
    bundle, before = T.load_example("before")
    out = tmp_path / "am.yml"
    F.apply_alertmanager_fix(bundle, str(out), before)
    with pytest.raises(FileExistsError):
        F.apply_alertmanager_fix(bundle, str(out), before)
    with pytest.raises(ValueError):
        F.apply_alertmanager_fix(bundle, str(tmp_path / "am.json"), before)


def test_fix_alertmanager_without_config():
    bundle = T.bundle(rules=T.alert_text())
    with pytest.raises(ValueError):
        F.apply_alertmanager_fix(bundle, "/tmp/x.yml")


def test_harden_plan_split():
    _, before = T.load_example("before")
    plan = F.harden_plan(before)
    assert plan["auto_count"] == 3
    assert set(plan["auto"]) == {"template-value-in-label", "rule-label-reserved", "rule-for-on-record"}
    assert "expr-empty-selector" in plan["human"]
    lines = F.summarize_plan(plan)
    assert any("자동 수정 가능" in line for line in lines)


def test_verification_plan_mentions_tools():
    bundle, _ = T.load_example("after")
    steps = F.verification_plan(bundle)
    text = "\n".join(steps)
    assert "promtool check rules" in text and "amtool check-config" in text and "amtool config routes test" in text
    assert len(steps) >= 8


def test_verification_plan_warns_default_scrape():
    bundle = T.bundle(rules=T.alert_text(), scrape=None)
    steps = F.verification_plan(bundle)
    assert "scrape_interval" in steps[0]


def test_rule_title_helper():
    assert F.rule_title("rule-for-on-record") == "녹화 규칙에 `for` 가 있다"
    assert F.rule_title("nope") == "nope"


def test_auto_fixes_preserve_original_file(tmp_path):
    bundle, before = T.load_example("before")
    F.apply_rules_fix(bundle, bundle.rule_files[0], str(tmp_path / "r.yml"), before)
    F.apply_alertmanager_fix(bundle, str(tmp_path / "a.yml"), before)
    assert (T.EXAMPLES / "before" / "rules.yml").exists()
    assert (T.EXAMPLES / "before" / "alertmanager.yml").exists()
