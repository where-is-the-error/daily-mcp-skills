"""Audit aggregate, reports and CLI."""

from __future__ import annotations

import json

import pytest

from graphql_guard import report as R
from graphql_guard.audit import audit_bundle, audit_dir, compare_audits, compare_text
from graphql_guard.bundle import Bundle, load_bundle_dir
from graphql_guard.cli import main
from graphql_guard.policy import Policy

from helpers import CLEAN_QUERY_SDL, EXAMPLES, audit, bundle


def test_scoring_and_verdicts():
    # clean → pass 100
    clean = audit(schema=CLEAN_QUERY_SDL, baseline=CLEAN_QUERY_SDL)
    assert clean.score == 100 and clean.verdict == "pass" and clean.counts["block"] == 0
    # warn only → 100 - 8
    warned = audit(schema=CLEAN_QUERY_SDL, ops={"q.graphql": "query Q { me { bio } }"},
                   baseline=CLEAN_QUERY_SDL)
    assert warned.counts["warn"] == 1 and warned.score == 92 and warned.verdict == "warn"
    # block → hold, floor at 0
    blocked = audit(schema=CLEAN_QUERY_SDL, ops={"q.graphql": "query Q { me { nope } }"},
                    baseline=CLEAN_QUERY_SDL)
    assert blocked.verdict == "hold" and blocked.score == 75
    # missing baseline → hold with note? no: hold rule, score stays 100
    no_base = audit(schema=CLEAN_QUERY_SDL)
    assert no_base.verdict == "hold" and no_base.score == 100
    assert no_base.by_rule["diff-baseline-missing"] == 1
    # missing policy → note only
    assert no_base.by_rule["policy-missing"] == 1


def test_schema_parse_error_stops_deeper_checks():
    result = audit(schema="type {", ops={"q.graphql": "query Q { me { id } }"},
                   baseline="type Query { a: Int }")
    assert result.schema is None
    assert result.by_rule["schema-parse-error"] == 1
    assert "op-parse-error" not in result.by_rule
    assert result.metrics == []
    assert result.score == 75 and result.verdict == "hold"


def test_operation_parse_error_continues_other_files():
    result = audit(schema=CLEAN_QUERY_SDL,
                   ops={"bad.graphql": "query {", "good.graphql": "query Q { me { id } }"},
                   baseline=CLEAN_QUERY_SDL)
    assert result.by_rule["op-parse-error"] == 1
    assert result.operations_total == 2 and result.operations_parsed == 1
    assert len(result.metrics) == 1 and result.metrics[0].name == "Q"


def test_schema_with_executable_definitions_flagged():
    result = audit(schema="type Query { a: Int }\nquery Q { a }")
    assert result.by_rule["schema-executable-definition"] == 1


def test_cross_file_fragments_and_duplicates():
    ops = {
        "fragments.graphql": "fragment F on User { id }\nfragment Unused on User { name }",
        "query.graphql": "query Q { me { ...F } }",
    }
    result = audit(schema=CLEAN_QUERY_SDL, ops=ops, baseline=CLEAN_QUERY_SDL)
    assert "op-fragment-unknown" not in result.by_rule
    assert result.by_rule.get("op-fragment-unused", 0) == 1
    unused = [f for f in result.findings if f.rule == "op-fragment-unused"][0]
    assert unused.file == "fragments.graphql"
    # duplicate across files
    ops2 = {"a.graphql": "fragment F on User { id }", "b.graphql": "fragment F on User { name }",
            "q.graphql": "query Q { me { ...F } }"}
    result2 = audit(schema=CLEAN_QUERY_SDL, ops=ops2, baseline=CLEAN_QUERY_SDL)
    assert result2.by_rule.get("op-fragment-duplicate", 0) >= 1


def test_bundle_dir_loading_variants(tmp_path):
    # flat layout: schema.graphql + *.graphql beside it
    flat = tmp_path / "flat"
    flat.mkdir()
    (flat / "schema.graphql").write_text(CLEAN_QUERY_SDL)
    (flat / "q.graphql").write_text("query Q { me { id } }")
    b = Bundle()
    load_bundle_dir(b, flat)
    assert [o.name for o in b.operations] == ["q.graphql"]
    assert b.schema_text == CLEAN_QUERY_SDL
    # schema/*.graphql + operations/
    nested = tmp_path / "nested"
    (nested / "schema").mkdir(parents=True)
    (nested / "operations" / "sub").mkdir(parents=True)
    (nested / "schema" / "a.graphql").write_text("type Query { a: Int }")
    (nested / "operations" / "sub" / "q.graphql").write_text("query Q { a }")
    (nested / "policy.json").write_text('{"max_depth": 3}')
    b2 = Bundle()
    load_bundle_dir(b2, nested)
    assert b2.operations[0].name == "sub/q.graphql"
    assert b2.has_policy_file and b2.policy_text.startswith("{")
    result = audit_bundle(b2)
    assert result.schema_stats["types"] == 1 and result.policy.max_depth == 3


def test_compare_audits_before_after_examples():
    _, before = audit_dir(EXAMPLES / "before")
    _, after = audit_dir(EXAMPLES / "after")
    diff = compare_audits(before, after)
    assert diff["before_score"] == 0 and diff["after_score"] == 100 and diff["score_delta"] == 100
    assert diff["new_rules"] == ["diff-field-deprecated"]
    assert len(diff["resolved_rules"]) == 63
    assert diff["resolved_findings"] == 99  # all before findings except the shared compatible notes
    text = compare_text(before, after)
    assert "전: 0/100 · 보류" in text and "후: 100/100 · 통과" in text and "새로 생김 1종" in text


def test_report_renderers():
    b, before = audit_dir(EXAMPLES / "before")
    _, after = audit_dir(EXAMPLES / "after")
    assert "스키마: 타입" in R.header(b, before)
    assert "오퍼레이션 9개" in R.header(b, before)
    assert before.summary_line() == "점수 0/100 · 판정 보류 (막음 47 · 주의 40 · 참고 21 · 확인 0)"
    assert after.summary_line() == "점수 100/100 · 판정 통과 (막음 0 · 주의 0 · 참고 9 · 확인 0)"
    lines = R.finding_lines(before, limit=None, area="cost", severity="block")
    assert lines and all("[cost-" in line for line in lines)
    assert R.finding_lines(after, severity="block") == []
    grouped = R.grouped_lines(before, limit=5)
    assert grouped[0].startswith("── 막음") and len(grouped) <= 6
    text = R.audit_text(b, before, limit=5)
    assert "점수 0/100" in text and "한계:" in text and "오퍼레이션:" in text
    metrics = R.metrics_text(before)
    assert "Feed · query · 깊이 15" in metrics and "introspection 예" in metrics
    diff_text = R.diff_changes_text(before.diff_changes, limit=10)
    assert "breaking 17 · dangerous 1 · compatible 9" in diff_text
    assert "호환성 변화가 없습니다" in R.diff_changes_text([])
    types = R.types_text(before)
    assert "OBJECT" in types and "User" in types and "타입이 없습니다" not in types
    assert "OBJECT" not in R.types_text(before, kind="ENUM")
    ins = R.inspect_type_text(after.schema, "User")
    assert "implements: Node" in ins and "followers" in ins and "in @deprecated" not in ins
    assert "enum PostStatus" in R.inspect_type_text(after.schema, "PostStatus")
    assert "DESC" not in R.inspect_type_text(after.schema, "PostStatus")
    assert "유니온 SearchResult" in R.inspect_type_text(after.schema, "SearchResult")
    assert "input CreatePostInput" in R.inspect_type_text(after.schema, "CreatePostInput")
    assert "스칼라 DateTime" in R.inspect_type_text(after.schema, "DateTime")
    with pytest.raises(ValueError):
        R.inspect_type_text(after.schema, "NoSuch")
    with pytest.raises(ValueError):
        R.inspect_type_text(after.schema, "__Schema")
    found = R.find_field_text(after.schema, "User.posts")
    assert "User.posts: PostConnection!" in found
    assert "User" in R.find_field_text(after.schema, "user")
    assert "없습니다" in R.find_field_text(after.schema, "zzz")
    cat = R.catalog_text()
    assert "규칙 137종" in cat and "schema-parse-error" in cat
    assert "op (" in R.catalog_text("op")
    ex = R.explain_text("cost-depth-exceeded")
    assert "막음" in ex and "max_depth" in ex
    ov = R.overview_text(22)
    assert "하지 않는 것" in ov and "툴 22개" in ov
    assert "없습니다" in R.unused_types_text([]) and "User" in R.unused_types_text(["User"])
    assert "검증 오류가 없습니다" in R.validate_operation_text([])
    assert "지표:" in R.validate_operation_text(before.findings[:1], before.metrics[0])
    assert json.loads(R.json_dumps({"가": 1})) == {"가": 1}


def test_cli_check_exit_codes_and_json(capsys):
    assert main(["check", str(EXAMPLES / "before")]) == 2
    out = capsys.readouterr().out
    assert "점수 0/100 · 판정 보류" in out and "한계:" in out
    assert main(["check", str(EXAMPLES / "after")]) == 0
    out = capsys.readouterr().out
    assert "점수 100/100 · 판정 통과" in out
    assert main(["check", str(EXAMPLES / "after"), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["score"] == 100 and data["verdict"] == "pass"
    assert len(data["metrics"]) == 7 and data["diff"]["counts"] == {"breaking": 0, "dangerous": 0, "compatible": 9}
    assert main(["check", str(EXAMPLES / "before"), "--metrics", "--diff", "--types", "--plan",
                 "--verification", "--limit", "1"]) == 2
    out = capsys.readouterr().out
    assert "Feed · query" in out and "breaking 17" in out and "OBJECT" in out
    assert "자동 수정 가능" in out and "검증 순서" in out


def test_cli_metrics_and_catalog_and_explain(capsys):
    assert main(["metrics", str(EXAMPLES / "after")]) == 0
    assert "GetFeed · query · 깊이 5" in capsys.readouterr().out
    assert main(["metrics", str(EXAMPLES / "after"), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data) == 7 and {"name", "depth", "complexity"} <= set(data[0])
    assert main(["catalog"]) == 0
    assert "규칙 137종" in capsys.readouterr().out
    assert main(["catalog", "--area", "op"]) == 0
    assert "op-fragment-cycle" in capsys.readouterr().out
    assert main(["explain", "diff-field-removed"]) == 0
    assert "막음" in capsys.readouterr().out
    assert main(["explain", "nope"]) == 3
    assert main(["overview"]) == 0
    assert "graphql-guard" in capsys.readouterr().out


def test_cli_diff_command(tmp_path, capsys):
    base = tmp_path / "base.graphql"
    new_break = tmp_path / "new_break.graphql"
    new_ok = tmp_path / "new_ok.graphql"
    base.write_text("type Query { a: Int b: String }")
    new_break.write_text("type Query { a: String }")
    new_ok.write_text("type Query { a: Int b: String c: Int }")
    assert main(["diff", str(base), str(new_break)]) == 2
    out = capsys.readouterr().out
    assert "breaking" in out and "Query.b" in out
    assert main(["diff", str(base), str(new_ok)]) == 0
    assert "compatible 1" in capsys.readouterr().out
    assert main(["diff", str(base), str(new_ok), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data[0]["rule"] == "diff-compatible-change"
    with pytest.raises(SystemExit):
        main(["diff", str(tmp_path / "missing.graphql"), str(new_ok)])


def test_cli_unknown_bundle_path():
    with pytest.raises(SystemExit):
        main(["check", "/no/such/folder"])
