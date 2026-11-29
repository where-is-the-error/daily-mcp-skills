"""CLI — 종료 코드와 출력."""

from __future__ import annotations

import json

import pytest

from conftest import ROOT
from tool_budget import cli

EXAMPLES = ROOT / "examples"


def run(capsys, *args):
    code = cli.main(list(args))
    captured = capsys.readouterr()
    return code, captured.out + captured.err


class TestRead:
    def test_read_file(self, capsys):
        code, out = run(capsys, "read", str(EXAMPLES / "clean.json"))
        assert code == 0
        assert "Runner API" in out
        assert "조작 8개" in out

    def test_read_inline_json(self, capsys):
        code, out = run(capsys, "read", json.dumps({
            "openapi": "3.0.3", "info": {"title": "X", "version": "1"},
            "paths": {"/a": {"get": {"operationId": "getA", "responses": {"200": {"description": "ok"}}}}}}))
        assert code == 0
        assert "X 1" in out

    def test_read_bad_spec_exit_3(self, capsys):
        code, out = run(capsys, "read", "{bad json")
        assert code == 3
        assert "⚠️" in out


class TestSurface:
    def test_surface_under_budget(self, capsys):
        code, out = run(capsys, "surface", str(EXAMPLES / "clean.json"))
        assert code == 0
        assert "툴 8개" in out

    def test_surface_over_budget_exit_2(self, capsys):
        code, out = run(capsys, "surface", str(EXAMPLES / "clean.json"), "--budget-tools", "3")
        assert code == 2
        assert "초과" in out

    def test_surface_tokens(self, capsys):
        code, out = run(capsys, "surface", str(EXAMPLES / "clean.json"))
        assert "토큰" in out
        assert "200,000" in out


class TestCheck:
    def test_check_clean_exit_0(self, capsys):
        code, out = run(capsys, "check", str(EXAMPLES / "clean.json"))
        assert code == 0
        assert "100/100" in out

    def test_check_bloated_exit_2(self, capsys):
        code, out = run(capsys, "check", str(EXAMPLES / "bloated.json"))
        assert code == 2
        assert "보류" in out

    def test_check_with_response_file(self, capsys, tmp_path):
        payload = tmp_path / "resp.json"
        payload.write_text("{}", encoding="utf-8")
        code, out = run(capsys, "check", str(EXAMPLES / "clean.json"), "--response", str(payload),
                        "--operation", "listProjects")
        assert code in {0, 1, 2}
        assert "응답" in out or "검사" in out


class TestPlan:
    def test_plan_auto(self, capsys):
        code, out = run(capsys, "plan", str(EXAMPLES / "bloated.json"), "--strategy", "hybrid", "--k", "4")
        assert code == 0
        assert "hybrid" in out
        assert "덮지 못한 조작: 0개" in out

    def test_plan_unknown_strategy(self, capsys):
        with pytest.raises(SystemExit):
            cli.main(["plan", str(EXAMPLES / "clean.json"), "--strategy", "nope"])

    def test_manifest_is_json(self, capsys):
        code, out = run(capsys, "manifest", str(EXAMPLES / "clean.json"), "--strategy", "all")
        assert code == 0
        payload = json.loads(out[: out.rindex("]") + 1])
        assert len(payload) == 8
        assert payload[0]["inputSchema"]["type"] == "object"

    def test_manifest_compact(self, capsys):
        code, out = run(capsys, "manifest", str(EXAMPLES / "clean.json"), "--strategy", "meta", "--compact")
        assert code == 0
        assert "api_call" in out.replace("\n", "")


class TestOthers:
    def test_rules_all(self, capsys):
        code, out = run(capsys, "rules")
        assert code == 0
        assert "규칙 45종" in out

    def test_rules_one(self, capsys):
        code, out = run(capsys, "rules", "no-pagination")
        assert "보는 것" in out

    def test_search_hit(self, capsys):
        code, out = run(capsys, "search", str(EXAMPLES / "clean.json"), "project")
        assert code == 0
        assert "list_projects" in out

    def test_search_miss(self, capsys):
        code, out = run(capsys, "search", str(EXAMPLES / "clean.json"), "zzzz")
        assert code == 1
        assert "찾은 조작이 없습니다" in out

    def test_compare(self, capsys):
        code, out = run(capsys, "compare", str(EXAMPLES / "bloated.json"), "--before", "all", "--after", "grouped")
        assert code == 0
        assert "비교" in out

    def test_overview(self, capsys):
        code, out = run(capsys, "overview")
        assert code == 0
        assert "tool-budget" in out
        assert "판정하지 않는" in out

    def test_drift_clean(self, capsys, tmp_path):
        spec_text = {
            "openapi": "3.0.3", "info": {"title": "T", "version": "1"},
            "paths": {"/a": {"get": {"operationId": "getA", "responses": {"200": {
                "description": "ok", "content": {"application/json": {"schema": {
                    "type": "object", "required": ["id"], "properties": {"id": {"type": "integer"}}}}}}}}}},
        }
        path = tmp_path / "spec.json"
        path.write_text(json.dumps(spec_text), encoding="utf-8")
        payload = tmp_path / "resp.json"
        payload.write_text('{"id": 1}', encoding="utf-8")
        code, out = run(capsys, "drift", str(path), "getA", str(payload))
        assert code == 0
        assert "어긋난 자리가 없습니다" in out

    def test_drift_findings_exit_1(self, capsys, tmp_path):
        spec_text = {
            "openapi": "3.0.3", "info": {"title": "T", "version": "1"},
            "paths": {"/a": {"get": {"operationId": "getA", "responses": {"200": {
                "description": "ok", "content": {"application/json": {"schema": {
                    "type": "object", "required": ["id"], "properties": {"id": {"type": "integer"}}}}}}}}}},
        }
        path = tmp_path / "spec.json"
        path.write_text(json.dumps(spec_text), encoding="utf-8")
        payload = tmp_path / "resp.json"
        payload.write_text('{"id": "x"}', encoding="utf-8")
        code, out = run(capsys, "drift", str(path), "getA", str(payload))
        assert code == 1
        assert "어긋난 자리" in out

    def test_missing_file_exit_3(self, capsys):
        code, out = run(capsys, "surface", "/nonexistent/spec.json")
        assert code == 3
        assert "⚠️" in out
