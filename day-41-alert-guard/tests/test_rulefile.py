"""규칙 YAML 읽기 — 중복 키·줄 번호·숫자 식·빈 groups."""

from __future__ import annotations

import yaml

import testkit as T
from alert_guard import ruleset as RS
from alert_guard.yamlutil import parse_yaml


def test_parse_yaml_records_duplicate_keys():
    doc = parse_yaml("a: 1\na: 2\nb: 3\n")
    assert doc.ok and doc.data == {"a": 2, "b": 3}
    assert doc.duplicate_keys == [("a", 2)]


def test_parse_yaml_lines():
    doc = parse_yaml("groups:\n  - name: g\n    rules:\n      - alert: A\n")
    assert doc.line("groups") == 2
    assert doc.line("groups", 0) == 2
    assert doc.line("groups", 0, "rules", 0) == 4


def test_parse_yaml_tab_and_bom():
    doc = parse_yaml("\ufeffgroups:\n\t- name: g\n")
    assert doc.has_bom and doc.has_tab == 2 and not doc.ok


def test_parse_yaml_empty():
    assert parse_yaml("").error == "빈 파일"
    assert parse_yaml("   \n").error == "빈 파일"


def test_parse_yaml_error_line():
    doc = parse_yaml("a: [1, 2\n")
    assert not doc.ok and doc.error_line == 2


def test_parse_yaml_complex_key_survives():
    doc = parse_yaml("? [a, b]\n: value\nx: 1\n")
    assert doc.ok


def test_load_rules_numeric_expr_is_string():
    text = T.rules_text(T.make_group([T.alert_rule(expr=0.1, **{"for": "5m"})]))
    entry = RS.load_rules_text("rules.yml", text)
    rule = entry.groups[0].rules[0]
    assert rule.expr_text == "0.1"
    assert rule.expr is not None and rule.expr_error is None


def test_load_rules_groups_null_is_empty():
    entry = RS.load_rules_text("rules.yml", "groups:\n")
    assert entry.has_groups and not entry.groups_not_list and entry.groups == []


def test_load_rules_rule_fields():
    text = T.rules_text(T.make_group([T.alert_rule(**{"for": "1h30m"}, keep_firing_for="5m")]))
    entry = RS.load_rules_text("rules.yml", text)
    rule = entry.groups[0].rules[0]
    assert rule.kind == "alert" and rule.name == "GoodAlert"
    assert rule.for_s == 5400.0 and rule.keep_s == 300.0
    assert rule.for_given and rule.keep_given


def test_load_rules_query_offset_negative_parsed():
    entry = RS.load_rules_text("rules.yml", T.group_text(query_offset="-5m"))
    group = entry.groups[0]
    assert group.query_offset_s == -300.0 and group.query_offset_error is None


def test_load_rules_unknown_fields_and_partial_strategy():
    entry = RS.load_rules_text("rules.yml", T.group_text(concurrency=4, partial_response_strategy="warn"))
    group = entry.groups[0]
    assert group.unknown_fields == ["concurrency"]
    assert group.partial_given and group.partial_strategy == "warn"


def test_load_rules_top_keys():
    entry = RS.load_rules_text("rules.yml", yaml.safe_dump({"groups": [], "apiVersion": "v1"}))
    assert entry.unknown_top == ["apiVersion"]


def test_load_rules_both_and_neither():
    text = T.rules_text(T.make_group([{"alert": "A", "record": "job:a:b", "expr": "up"}, {"expr": "up"}]))
    entry = RS.load_rules_text("rules.yml", text)
    kinds = [r.kind for r in entry.groups[0].rules]
    assert kinds == ["invalid", "invalid"]


def test_line_numbers_survive():
    text = "# header\n" + T.alert_text()
    entry = RS.load_rules_text("rules.yml", text)
    rule = entry.groups[0].rules[0]
    assert rule.line is not None and rule.line > 1


def test_where_contains_name_and_line():
    entry = RS.load_rules_text("rules.yml", T.alert_text())
    where = entry.groups[0].rules[0].where
    assert "GoodAlert" in where and "줄" in where


def test_bom_stripped_before_parse():
    entry = RS.load_rules_text("rules.yml", "\ufeff" + T.alert_text())
    assert entry.groups and entry.yaml.has_bom
