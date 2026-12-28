"""Policy — defaults, validation, unknown keys."""

from __future__ import annotations

from graphql_guard.policy import DEFAULTS, Policy, load_policy


def test_missing_policy_uses_defaults():
    policy, findings = load_policy(None)
    assert policy.to_dict() == DEFAULTS
    assert [f.rule for f in findings] == ["policy-missing"]
    assert policy.provided is False


def test_full_policy():
    policy, findings = load_policy('''{
      "max_depth": 5, "max_complexity": 500, "max_aliases": 8, "max_root_fields": 4,
      "max_list_limit": 50, "default_list_size": 7, "allow_introspection": true,
      "allow_anonymous_operations": true, "require_slicing": false
    }''')
    assert findings == []
    assert policy.max_depth == 5 and policy.max_complexity == 500 and policy.max_aliases == 8
    assert policy.max_root_fields == 4 and policy.max_list_limit == 50 and policy.default_list_size == 7
    assert policy.allow_introspection is True and policy.allow_anonymous_operations is True
    assert policy.require_slicing is False
    assert policy.specified == set(DEFAULTS)
    assert "max_depth 5" in policy.summary()


def test_partial_policy_notes_defaults():
    policy, findings = load_policy('{"max_depth": 4}')
    assert policy.max_depth == 4
    assert [f.rule for f in findings] == ["policy-default-assumed"]
    assert "8개" in findings[0].message


def test_unknown_key_warns():
    policy, findings = load_policy('{"max_depth": 4, "max_dept": 3}')
    assert [f.rule for f in findings] == ["policy-unknown-key", "policy-default-assumed"]
    assert "max_dept" in findings[0].message


def test_invalid_values_keep_defaults():
    policy, findings = load_policy('''{
      "max_depth": 0, "max_complexity": "big", "max_aliases": true, "max_root_fields": 1.5,
      "max_list_limit": -3, "default_list_size": 10, "allow_introspection": "yes",
      "allow_anonymous_operations": false, "require_slicing": true
    }''')
    rules = [f.rule for f in findings]
    assert rules.count("policy-invalid-value") == 6
    assert policy.max_depth == 7 and policy.max_complexity == 1000 and policy.max_aliases == 20
    assert policy.max_root_fields == 10 and policy.max_list_limit == 100 and policy.default_list_size == 10
    assert policy.allow_introspection is False
    assert "policy-default-assumed" not in rules


def test_parse_errors():
    _, findings = load_policy("{not json")
    assert findings[0].rule == "policy-parse-error" and findings[0].line >= 1
    _, findings = load_policy("[1, 2]")
    assert findings[0].rule == "policy-parse-error"


def test_empty_text_is_parse_error():
    _, findings = load_policy("")
    assert findings[0].rule == "policy-parse-error"
