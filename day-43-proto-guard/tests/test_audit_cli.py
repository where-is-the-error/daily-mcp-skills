"""audit 점수·판정 + CLI."""

from __future__ import annotations

import json

import pytest

from helpers import EXAMPLES, audit_of, bundle_of, p3
from proto_guard.audit import score_of, summarize, verdict_of
from proto_guard.cli import main
from proto_guard.finding import make_finding

BEFORE = str(EXAMPLES / "before")
AFTER = str(EXAMPLES / "after")


@pytest.mark.parametrize("block,warn,score", [(0, 0, 100), (1, 0, 75), (0, 1, 92), (1, 1, 67),
                                              (4, 0, 0), (0, 13, 0), (3, 2, 9)])
def test_score_formula(block, warn, score):
    counts = {"block": block, "warn": warn, "note": 5, "hold": 0}
    assert score_of(counts) == score


@pytest.mark.parametrize("counts,verdict", [
    ({"block": 0, "warn": 0, "note": 9, "hold": 0}, "pass"),
    ({"block": 0, "warn": 1, "note": 0, "hold": 0}, "warn"),
    ({"block": 1, "warn": 0, "note": 0, "hold": 0}, "hold"),
    ({"block": 0, "warn": 0, "note": 0, "hold": 1}, "hold"),
])
def test_verdict_rules(counts, verdict):
    assert verdict_of(counts) == verdict


def test_summarize_areas_and_rules():
    findings = [make_finding("field-name-style", "x"), make_finding("diff-field-added", "y"),
                make_finding("import-unused", "z"), make_finding("import-unused", "z2")]
    res = summarize(findings)
    assert res.counts == {"block": 0, "warn": 3, "note": 1, "hold": 0}
    assert res.area_counts["message"]["warn"] == 1
    assert res.area_counts["file"]["warn"] == 2
    assert res.rules_hit == 3
    assert res.verdict == "warn" and res.score == 76
    assert "막음 0 · 주의 3 · 참고 1 · 확인 0" in res.summary_line()


def test_cli_check_before_and_after(capsys):
    code = main(["check", BEFORE, "--limit", "3"])
    out = capsys.readouterr().out
    assert code == 2
    assert "점수 0/100 · 판정 보류" in out and "기준선 대비: breaking" in out
    assert "나머지" in out

    code = main(["check", AFTER])
    out = capsys.readouterr().out
    assert code == 0
    assert "점수 100/100 · 판정 통과" in out and "breaking 0 · dangerous 0" in out


def test_cli_check_json_and_sections(capsys):
    code = main(["check", BEFORE, "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 2
    assert payload["score"] == 0 and payload["verdict"] == "hold"
    assert payload["counts"]["block"] == 64
    assert payload["diff"]["breaking"] == 20
    assert payload["header"].startswith("파일 4 · 메시지 17")
    assert len(payload["findings"]) == payload["counts"]["block"] + payload["counts"]["warn"] + payload["counts"]["note"]

    code = main(["check", AFTER, "--diff", "--surface", "--plan", "--grouped"])
    out = capsys.readouterr().out
    assert code == 0
    assert "## 기준선 대비" in out and "## MCP 표면" in out and "## 고치기 계획" in out
    assert "get_book" in out and "자동" in out


def test_cli_lint_ignores_baseline(capsys):
    clean = bundle_of(p3("// M.\nmessage M { string a = 1; }"))
    assert clean is not None
    code = main(["lint", BEFORE, "--limit", "2"])
    out = capsys.readouterr().out
    assert code == 2 and "판정 보류" in out and "diff-baseline-missing" not in out
    code = main(["lint", AFTER, "--area", "json"])
    out = capsys.readouterr().out
    assert code == 0 and "json-int64-string" in out
    code = main(["lint", AFTER, "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["verdict"] == "pass" and payload["diff"]["has_baseline"] is False


def test_cli_lint_clean_dir(tmp_path, capsys):
    (tmp_path / "protos").mkdir()
    (tmp_path / "protos" / "clean.proto").write_text(p3("// M.\nmessage M { string a = 1; }"))
    code = main(["lint", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0 and "100/100" in out and "통과" in out


def test_cli_diff_bundle_and_pair(capsys):
    code = main(["diff", BEFORE, "--limit", "5"])
    out = capsys.readouterr().out
    assert code == 2 and "breaking 20" in out and "나머지" in out
    code = main(["diff", AFTER])
    out = capsys.readouterr().out
    assert code == 0 and "breaking 0 · dangerous 0 · compatible 14" in out
    code = main(["diff", str(EXAMPLES / "after" / "baseline" / "protos"), str(EXAMPLES / "after" / "protos"), "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 0 and payload["breaking"] == 0 and payload["compatible"] == 14
    assert all("class" in f for f in payload["findings"])


def test_cli_diff_dangerous_only_exit_1(tmp_path, capsys):
    base = p3("// M.\nmessage M {\n  // f.\n  int32 a = 1;\n}")
    cur = p3("// M.\nmessage M {\n  // f.\n  int64 a = 1;\n}")
    (tmp_path / "b").mkdir(); (tmp_path / "c").mkdir()
    (tmp_path / "b" / "m.proto").write_text(base)
    (tmp_path / "c" / "m.proto").write_text(cur)
    code = main(["diff", str(tmp_path / "b"), str(tmp_path / "c")])
    out = capsys.readouterr().out
    assert code == 1 and "dangerous 1" in out


def test_cli_surface(capsys):
    code = main(["surface", AFTER])
    out = capsys.readouterr().out
    assert code == 0 and "MCP 툴 8개" in out and "get_book" in out
    code = main(["surface", AFTER, "--message", "Book"])
    schema = json.loads(capsys.readouterr().out)
    assert schema["title"] == "acme.library.v1.Book" and schema["properties"]["name"]["type"] == "string"
    code = main(["surface", AFTER, "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["tools"] == 8 and len(payload["tools"]) == 8


def test_cli_catalog_explain_overview(capsys):
    code = main(["catalog"])
    out = capsys.readouterr().out
    assert code == 0 and "규칙 157종" in out and "## diff" in out
    code = main(["catalog", "--area", "json", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert all(r["area"] == "json" for r in payload) and len(payload) == 7
    code = main(["explain", "diff-field-number-reused"])
    out = capsys.readouterr().out
    assert code == 0 and "block" in out and "자동 수정: 없음" in out
    code = main(["overview"])
    out = capsys.readouterr().out
    assert code == 0 and "판정하지 않는 것" in out and "규칙 157종" in out


def test_cli_errors_are_reported(tmp_path, capsys):
    code = main(["check", str(tmp_path / "nope")])
    err = capsys.readouterr().err
    assert code == 2 and err.startswith("오류:")
    code = main(["fix", AFTER, "--out", AFTER])
    err = capsys.readouterr().err
    assert code == 2 and "원본" in err
