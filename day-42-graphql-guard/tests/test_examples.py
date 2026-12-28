"""examples/ — before 0/100 → after 100/100 and the auto-fix step."""

from __future__ import annotations

from graphql_guard import fix as F
from graphql_guard.audit import audit_dir
from graphql_guard.bundle import Bundle, load_bundle_dir

from helpers import EXAMPLES


def test_example_files_exist():
    for side in ("before", "after"):
        root = EXAMPLES / side
        for name in ("schema.graphql", "baseline.graphql", "policy.json"):
            assert (root / name).is_file(), f"{side}/{name}"
        ops = sorted((root / "operations").glob("*.graphql"))
        assert len(ops) >= 7
    assert (EXAMPLES / "before" / "baseline.graphql").read_text() == (EXAMPLES / "after" / "baseline.graphql").read_text()
    assert (EXAMPLES / "before" / "policy.json").read_text() == (EXAMPLES / "after" / "policy.json").read_text()


def test_before_is_zero_and_blocked():
    bundle, result = audit_dir(EXAMPLES / "before")
    assert result.score == 0 and result.verdict == "hold" and result.verdict_ko == "보류"
    assert result.counts == {"block": 47, "warn": 40, "note": 21, "hold": 0}
    assert len(result.by_rule) == 64
    assert result.operations_total == 9 and result.operations_parsed == 9
    assert result.diff_counts() == {"breaking": 17, "dangerous": 1, "compatible": 9}
    assert result.schema_stats["types"] == 24


def test_before_metrics():
    _, result = audit_dir(EXAMPLES / "before")
    m = {x.name: x for x in result.metrics}
    feed = m["Feed"]
    assert (feed.depth, feed.complexity, feed.max_list_value, feed.list_nesting) == (15, 640206359793, 999999, 4)
    spam = m["AliasSpam"]
    assert spam.aliases == 14 and spam.root_fields == 14
    intro = m["IntrospectionQuery"]
    assert intro.introspection is True
    assert m["(익명)"].depth == 2
    assert m["Search"].depth == 4 and m["Search"].complexity == 100
    assert m["BadQuery"].root_fields == 4


def test_after_is_hundred_and_passes():
    bundle, result = audit_dir(EXAMPLES / "after")
    assert result.score == 100 and result.verdict == "pass" and result.verdict_ko == "통과"
    assert result.counts == {"block": 0, "warn": 0, "note": 9, "hold": 0}
    assert set(result.by_rule) == {"diff-compatible-change", "diff-field-deprecated"}
    assert result.diff_counts() == {"breaking": 0, "dangerous": 0, "compatible": 9}
    assert result.operations_total == 7 and result.operations_parsed == 7
    # every operation respects the policy
    for m in result.metrics:
        assert m.depth <= result.policy.max_depth, m.name
        assert m.complexity <= result.policy.max_complexity, m.name
        assert m.aliases <= result.policy.max_aliases, m.name
        assert m.root_fields <= result.policy.max_root_fields, m.name
        assert m.introspection is False
        assert m.findings == []


def test_before_ops_carry_the_intended_problems():
    _, result = audit_dir(EXAMPLES / "before")
    by = result.by_rule
    for rule in ("op-missing-required-arg", "op-variable-unused", "op-fragment-unused", "op-fragment-cycle",
                 "op-variable-type-mismatch", "op-input-field-unknown", "op-input-field-required",
                 "op-unknown-field", "op-unknown-arg", "op-anonymous",
                 "op-field-conflict", "op-fragment-impossible-spread", "op-deprecated-field",
                 "op-deprecated-arg", "op-leaf-with-selection",
                 "op-fragment-unknown", "op-fragment-cycle"):
        assert rule in by, rule
    # diff finds the breaking changes
    for rule in ("diff-type-removed", "diff-field-removed", "diff-output-made-nullable",
                 "diff-field-type-changed", "diff-arg-removed", "diff-arg-made-required",
                 "diff-required-arg-added", "diff-input-field-removed",
                 "diff-required-input-field-added",
                 "diff-enum-value-removed", "diff-enum-value-added", "diff-union-member-removed",
                 "diff-interface-removed", "diff-directive-removed"):
        assert rule in by, rule
    # structural and design rules
    for rule in ("schema-unknown-type", "schema-interface-field-type-mismatch", "schema-deprecated-required",
                 "design-type-no-description", "design-field-no-description", "design-list-nullability",
                 "design-list-no-pagination", "design-connection-no-pageinfo", "design-connection-no-edges",
                 "design-id-field-type", "design-field-name-style", "design-enum-value-style",
                 "design-deprecated-no-reason"):
        assert rule in by, rule


def test_before_after_rule_delta_drives_the_100_points():
    _, before = audit_dir(EXAMPLES / "before")
    _, after = audit_dir(EXAMPLES / "after")
    assert set(after.by_rule) - set(before.by_rule) == {"diff-field-deprecated"}
    assert set(after.by_rule) - {"diff-field-deprecated"} < set(before.by_rule)
    assert before.score == 0 and after.score == 100


def test_auto_fix_moves_the_needle_but_not_to_100(tmp_path):
    bundle = Bundle()
    load_bundle_dir(bundle, EXAMPLES / "before")
    outcome = F.fix_bundle(bundle, tmp_path / "auto")
    assert len(outcome.changes) == 6
    assert outcome.after.counts["block"] == 41 and outcome.after.counts["warn"] == 39
    assert outcome.diff["resolved_findings"] == 7 and outcome.diff["new_rules"] == []
    for gone in ("cost-list-limit-exceeded", "design-deprecated-no-reason", "op-anonymous",
                 "op-fragment-not-composite", "op-fragment-unused", "op-variable-unused"):
        assert gone not in outcome.after.by_rule, gone
    # the things a person must decide are still there
    assert "diff-type-removed" in outcome.after.by_rule
    assert "op-missing-required-arg" in outcome.after.by_rule
    assert len(outcome.skipped) >= 10


def test_caption_has_no_school_names():
    caption = EXAMPLES.parent / "instagram-caption.md"
    if caption.exists():
        text = caption.read_text(encoding="utf-8")
        assert "동양미래대학교" not in text and "동양미래" not in text
        assert any(tag in text for tag in ("#GraphQL", "#graphql"))
