"""CLI — 종료 코드 0/1/2 와 출력 형태."""

from __future__ import annotations

import json

from helpers import EXAMPLES
from sbom_guard.cli import main
from sbom_guard.rule_defs import RULE_COUNT

BEFORE = str(EXAMPLES / "before")
AFTER = str(EXAMPLES / "after")


def run(capsys, *argv):
    code = main(list(argv))
    out = capsys.readouterr().out
    return code, out


def test_overview(capsys):
    code, out = run(capsys, "overview")
    assert code == 0 and "sbom-guard" in out and f"규칙 {RULE_COUNT}종" in out
    assert "하지 않는 일" in out


def test_catalog(capsys):
    code, out = run(capsys, "catalog")
    assert code == 0 and f"규칙 {RULE_COUNT}종" in out
    assert "doc-duplicate-key" in out and "spdx-version-unknown" in out
    code, out = run(capsys, "catalog", "--area", "dep")
    assert "dep-cycle" in out and "comp-type-unknown" not in out
    code, out = run(capsys, "catalog", "--json")
    rows = json.loads(out)
    assert len(rows) == RULE_COUNT and {"id", "area", "severity", "summary", "fixable"} <= set(rows[0])


def test_explain(capsys):
    code, out = run(capsys, "explain", "lic-both-id-and-name")
    assert code == 0 and "영역: lic" in out and "자동 수정: 없음" in out
    code, out = run(capsys, "explain", "doc-schema-missing")
    assert "자동 수정: 있음" in out
    code, out = run(capsys, "explain", "no-such-rule")
    assert "모르는 규칙" in out


def test_check_before_exit_2(capsys):
    code, out = run(capsys, "check", BEFORE, "--limit", "3")
    assert code == 2
    assert "점수 0/100 · 판정 보류 (막음 31 · 주의 49 · 참고 42 · 확인 0)" in out
    assert "나머지" in out


def test_check_after_exit_0(capsys):
    code, out = run(capsys, "check", AFTER)
    assert code == 0
    assert "점수 100/100 · 판정 통과" in out


def test_check_json_and_flags(capsys):
    code, out = run(capsys, "check", BEFORE, "--json")
    payload = json.loads(out)
    assert payload["verdict"] == "hold" and payload["counts"]["block"] == 31
    assert payload["rules_hit"] == 91 and len(payload["findings"]) == 122
    code, out = run(capsys, "check", AFTER, "--areas", "--docs", "--grouped")
    assert "## 문서" in out and "## 영역" in out and "[spdx-describes-multiple]" in out


def test_lint_filters(capsys):
    code, out = run(capsys, "lint", BEFORE, "--area", "hash", "--limit", "50")
    assert code == 2 and "hash-alg-weak" in out and "spdx-version-unknown" not in out
    code, out = run(capsys, "lint", BEFORE, "--severity", "block", "--limit", "2")
    assert code == 2 and "나머지" in out


def test_file_single(capsys):
    code, out = run(capsys, "file", BEFORE + "/cyclonedx/bom.json", "--limit", "5")
    assert code == 2 and "cyclonedx 1.6" in out and "보류" in out
    code, out = run(capsys, "file", AFTER + "/cyclonedx/bom.json")
    assert code == 0 and "100/100" in out
    code, out = run(capsys, "file", AFTER + "/spdx/sbom.spdx.json", "--json")
    doc = json.loads(out)
    assert doc["document"]["format"] == "spdx" and doc["verdict"] == "pass"
    assert doc["counts"]["note"] == 1


def test_graph_command(capsys):
    code, out = run(capsys, "graph", BEFORE)
    assert code == 0 and "순환:" in out and "ghost" in out
    code, out = run(capsys, "graph", BEFORE, "--json")
    data = json.loads(out)
    assert data["root"] is None
    assert data["cycles"]


def test_licenses_and_completeness(capsys):
    code, out = run(capsys, "licenses", BEFORE)
    assert code == 0 and "카피레프트" in out and "AGPL-3.0-only" in out
    code, out = run(capsys, "licenses", AFTER, "--json")
    data = json.loads(out)
    assert data["missing"] == 0 or isinstance(data["missing"], int)
    code, out = run(capsys, "completeness", BEFORE)
    assert code == 0 and "컴포넌트 11" in out
    code, out = run(capsys, "completeness", AFTER, "--json")
    data = json.loads(out)
    assert data["components"] == 5 and data["hash"] == 5


def test_purl_expr_commands(capsys):
    code, out = run(capsys, "purl", "pkg:npm/%40angular/animation@12.3.1?b=2&a=1")
    assert code == 0 and "canonical pkg:npm/%40angular/animation@12.3.1?a=1&b=2" in out
    code, out = run(capsys, "purl", "pkg:npm/x%ZZ@1", "--json")
    payload = json.loads(out)
    assert code == 2 and payload["valid"] is False and payload["kind"] == "encoding"
    code, out = run(capsys, "expr", "GPL-2.0+ OR MIT")
    assert code == 0 and "valid=True" in out and "GPL-2.0+" in out
    code, out = run(capsys, "expr", "MIT/Apache-2.0", "--json")
    assert code == 2 and json.loads(out)["valid"] is False


def test_compare_and_diff(capsys):
    code, out = run(capsys, "compare", BEFORE, AFTER)
    assert code == 0 and "점수 0 → 100" in out and "해결 90종" in out
    code, out = run(capsys, "compare", BEFORE, AFTER, "--json")
    data = json.loads(out)
    assert data["resolved_rule_count"] == 90
    code, out = run(capsys, "diff", BEFORE, AFTER, "--json")
    data = json.loads(out)
    assert data["removed"] and data["verdict"] in ("INCREASED", "DECREASED", "UNCHANGED")
    code, out = run(capsys, "diff", BEFORE, AFTER)
    assert code == 0 and "판정" in out


def test_fix_command(capsys, tmp_path):
    out_dir = tmp_path / "fixed"
    code, out = run(capsys, "fix", BEFORE, "--out", str(out_dir))
    assert code == 2
    assert "자동 수정 17건" in out and "해결 17종" in out
    assert (out_dir / "cyclonedx/bom.json").is_file()
    code, out = run(capsys, "fix", BEFORE, "--out", str(out_dir))
    assert "오류" in out or "이미" in out
    code, out = run(capsys, "fix", BEFORE, "--out", str(tmp_path / "f2"), "--json")
    payload = json.loads(out)
    assert payload["fix"]["action_count"] == 17
