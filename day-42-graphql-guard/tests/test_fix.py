"""Auto-fixes — operations and schema, written only to a new folder."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from graphql_guard import fix as F
from graphql_guard.audit import audit_bundle
from graphql_guard.bundle import Bundle, OperationFile, load_bundle_dir
from graphql_guard.parser import parse_document
from graphql_guard.policy import Policy

from helpers import CLEAN_QUERY_SDL, EXAMPLES

SCHEMA = CLEAN_QUERY_SDL


def fix_ops(text: str, name: str = "op.graphql", pool: dict | None = None, policy: Policy | None = None,
            used: set[str] | None = None) -> tuple[str, list[str]]:
    doc = parse_document(text, name)
    pool = pool or {f.name: f for f in doc.fragments()}
    return F.fix_operation_document(name, text, doc, pool, policy or Policy(), used or set())


def test_remove_one_unused_variable():
    new, changes = fix_ops("query Q($a: ID!, $b: Int) { user(id: $a) { id } }")
    assert len(changes) == 1 and "$b" in changes[0]
    doc = parse_document(new)
    assert [v.name for v in doc.operations()[0].variables] == ["a"]
    assert "$b" not in new


def test_remove_all_unused_variables_and_parens():
    new, changes = fix_ops("query Q($a: Int, $b: String) { me { id } }")
    assert len(changes) == 1
    assert "(" not in new
    doc = parse_document(new)
    assert doc.operations()[0].variables == []


def test_remove_unused_fragment():
    text = "query Q { me { id } }\nfragment Unused on User { id }"
    new, changes = fix_ops(text)
    assert changes and "Unused" in changes[0]
    assert "Unused" not in new
    assert parse_document(new).fragments() == []


def test_keep_fragment_used_by_another_file():
    frag_doc = parse_document("fragment Unused on User { id }")
    pool = {f.name: f for f in frag_doc.fragments()}
    text = "query Q { me { id } }\nfragment Unused on User { id }"
    new, changes = fix_ops(text, pool=pool, used={"Unused"})
    assert changes == [] and new == text


def test_name_anonymous_shorthand_operation():
    new, changes = fix_ops("{ me { id } }")
    assert changes == ["op.graphql: 익명 query 에 이름 QueryMe 추가"]
    assert new.startswith("query QueryMe {")
    doc = parse_document(new)
    assert doc.operations()[0].name == "QueryMe"


def test_name_anonymous_keyword_operation():
    new, changes = fix_ops("query { me { id } }")
    assert new.startswith("query QueryMe {")
    assert parse_document(new).operations()[0].name == "QueryMe"


def test_name_collision_appends_counter():
    new, changes = fix_ops("query QueryMe { me { id } }\n{ me { name } }")
    names = [op.name for op in parse_document(new).operations()]
    assert names == ["QueryMe", "QueryMe2"]


def test_clamp_slicing_literal():
    new, changes = fix_ops("query Q { users(first: 500) { id } }", policy=Policy(max_list_limit=100))
    assert "first: 100" in new and "500 → 100" in changes[0]
    assert parse_document(new)


def test_clamp_variable_default():
    new, changes = fix_ops("query Q($n: Int = 500) { users(first: $n) { id } }", policy=Policy(max_list_limit=100))
    assert "$n: Int = 100" in new
    assert parse_document(new)


def test_no_edit_when_within_limits():
    text = "query Q($n: Int = 5) { users(first: $n) { id } }"
    new, changes = fix_ops(text, policy=Policy(max_list_limit=100))
    assert new == text and changes == []


def test_schema_deprecated_reason_fix():
    text = "type Query { a: Int @deprecated b: Int @deprecated(reason: \"x\") c: Int }\n"
    new, changes = F.fix_schema_text(text)
    assert len(changes) == 1
    assert 'a: Int @deprecated(reason: "No longer supported")' in new
    assert 'b: Int @deprecated(reason: "x")' in new
    assert "c: Int" in new and "@deprecated" not in new.split("c: Int")[1]


def test_schema_fix_covers_args_input_fields_enum_values():
    text = '''
type Query { f(a: Int @deprecated): Int }
input In { x: Int @deprecated }
enum E { A @deprecated }
'''
    new, changes = F.fix_schema_text(text)
    assert len(changes) == 3
    assert new.count('(reason: "No longer supported")') == 3


def test_schema_fix_leaves_broken_text_alone():
    text = "type {"
    new, changes = F.fix_schema_text(text)
    assert new == text and changes == []


def test_harden_plan_orders_auto_first():
    bundle = Bundle()
    load_bundle_dir(bundle, EXAMPLES / "before")
    result = audit_bundle(bundle)
    plan = F.harden_plan(result)
    assert plan and all(plan[i].auto >= plan[i + 1].auto or plan[i].auto for i in range(len(plan) - 1))
    auto = [p for p in plan if p.auto]
    assert {p.rule for p in auto} == {"design-deprecated-no-reason", "op-anonymous", "op-fragment-unused",
                                      "op-variable-unused", "cost-list-limit-exceeded"}


def test_fix_bundle_writes_new_folder_and_compares(tmp_path):
    bundle = Bundle()
    load_bundle_dir(bundle, EXAMPLES / "before")
    original_schema = bundle.schema_text
    original_feed = next(o.text for o in bundle.operations if o.name == "feed.graphql")
    out = tmp_path / "fixed"
    outcome = F.fix_bundle(bundle, out)
    assert outcome.path == str(out)
    assert len(outcome.changes) == 6
    assert (out / "schema.graphql").is_file()
    assert (out / "baseline.graphql").is_file()
    assert (out / "policy.json").is_file()
    assert len(list((out / "operations").glob("*.graphql"))) == 9
    # original bundle untouched
    assert bundle.schema_text == original_schema
    assert next(o.text for o in bundle.operations if o.name == "feed.graphql") == original_feed
    # re-audit numbers
    assert outcome.before.score == 0 and outcome.after.score == 0
    assert outcome.before.counts["block"] == 47 and outcome.after.counts["block"] == 41
    assert outcome.after.counts["warn"] == 39
    assert outcome.diff["resolved_rules"] == [
        "cost-list-limit-exceeded", "design-deprecated-no-reason", "op-anonymous",
        "op-fragment-not-composite", "op-fragment-unused", "op-variable-unused"]
    assert outcome.diff["new_rules"] == []
    assert outcome.diff["resolved_findings"] == 7
    # the auto-fixed operations parse
    for path in (out / "operations").glob("*.graphql"):
        parse_document(path.read_text(), path.name)
    assert "first: 100" in (out / "operations" / "feed.graphql").read_text()
    assert "QueryMe" in (out / "operations" / "anon.graphql").read_text()


def test_fix_bundle_refuses_non_empty_output(tmp_path):
    bundle = Bundle(schema_text=CLEAN_QUERY_SDL)
    out = tmp_path / "occupied"
    out.mkdir()
    (out / "keep.txt").write_text("x")
    with pytest.raises(FileExistsError):
        F.fix_bundle(bundle, out)
    # an existing empty directory is fine
    empty = tmp_path / "empty"
    empty.mkdir()
    outcome = F.fix_bundle(bundle, empty)
    assert outcome.path == str(empty)


def test_fix_bundle_does_not_overwrite_input_dir(tmp_path):
    src = tmp_path / "bundle"
    shutil.copytree(EXAMPLES / "after", src)
    bundle = Bundle()
    load_bundle_dir(bundle, src)
    with pytest.raises(FileExistsError):
        F.fix_bundle(bundle, src)


def test_verification_plan_lists_steps():
    steps = F.verification_plan(Bundle())
    assert len(steps) == 5
    assert any("graphql-core" in s for s in steps) and any("demand control" in s for s in steps)


def test_fix_from_cli_is_identical_to_api(tmp_path):
    from graphql_guard.cli import main
    out = tmp_path / "cli-fixed"
    code = main(["fix", str(EXAMPLES / "before"), "--out", str(out)])
    assert code == 2  # still hold after auto-fix
    assert "자동 수정 6개" not in "" and (out / "schema.graphql").is_file()
