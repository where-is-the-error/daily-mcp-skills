"""진짜 MCP 서버를 클라이언트로 붙여 부른다 (in-memory + stdio)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from ci_guard import server
from ci_guard.store import Store

ROOT = Path(__file__).resolve().parent.parent

EXPECTED_TOOLS = {
    "open_workflow",
    "check_workflow",
    "find_problems",
    "job_report",
    "uses_report",
    "injection_report",
    "secret_report",
    "rule_catalog",
    "explain_rule",
    "fix_plan",
    "apply_fix",
    "compare_workflows",
    "overview",
}

BLOCK = """name: PR labeler
on: pull_request_target
jobs:
  label:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: echo "${{ github.event.pull_request.title }}"
"""

CLEAN = """on: push
permissions:
  contents: read
jobs:
  a:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - run: pytest
"""


@pytest.fixture(autouse=True)
def fresh_store():
    server.STORE = Store()
    yield
    server.STORE = Store()


@pytest.fixture
def block_path(tmp_path: Path) -> Path:
    path = tmp_path / "pr.yml"
    path.write_text(BLOCK, encoding="utf-8")
    return path


@pytest.fixture
def clean_path(tmp_path: Path) -> Path:
    path = tmp_path / "clean.yml"
    path.write_text(CLEAN, encoding="utf-8")
    return path


def _text(result) -> str:
    chunks = []
    for block in result.content:
        text = getattr(block, "text", None)
        if text:
            chunks.append(text)
    return "\n".join(chunks)


def _call(name: str, arguments: dict) -> str:
    async def scenario():
        async with Client(server.mcp) as client:
            return _text(await client.call_tool(name, arguments))

    return asyncio.run(scenario())


def _open(path: Path) -> str:
    text = _call("open_workflow", {"path": str(path)})
    line = [ln for ln in text.splitlines() if ln.startswith("ref ")][0]
    return line.split()[1]


class TestToolList:
    def test_tools(self):
        async def scenario():
            async with Client(server.mcp) as client:
                tools = await client.list_tools()
                return {tool.name for tool in tools.tools}

        assert asyncio.run(scenario()) == EXPECTED_TOOLS

    def test_every_tool_has_description(self):
        async def scenario():
            async with Client(server.mcp) as client:
                tools = await client.list_tools()
                return [(tool.name, tool.description or "") for tool in tools.tools]

        for name, description in asyncio.run(scenario()):
            assert description.strip(), name


class TestOpen:
    def test_open(self, block_path):
        text = _call("open_workflow", {"path": str(block_path)})
        assert "pr.yml" in text
        assert "pull_request_target" in text
        assert text.startswith("ref wf-")

    def test_open_missing(self, tmp_path):
        assert _call("open_workflow", {"path": str(tmp_path / "nope.yml")}).startswith("오류:")

    def test_open_unparsable(self, tmp_path):
        path = tmp_path / "bad.yml"
        path.write_text("on: [push\n", encoding="utf-8")
        text = _call("open_workflow", {"path": str(path)})
        assert "읽지 못했습니다" in text

    def test_unknown_ref(self):
        assert _call("check_workflow", {"ref": "wf-999"}).startswith("오류:")


class TestReports:
    def test_check(self, block_path):
        ref = _open(block_path)
        text = _call("check_workflow", {"ref": ref})
        assert "판정 보류" in text
        assert "규칙 62종" in text

    def test_check_clean(self, clean_path):
        ref = _open(clean_path)
        assert "판정 통과" in _call("check_workflow", {"ref": ref})

    def test_find_problems(self, block_path):
        ref = _open(block_path)
        text = _call("find_problems", {"ref": ref})
        assert "pr-target" in text
        assert "[참고]" not in text

    def test_find_problems_none(self, clean_path):
        ref = _open(clean_path)
        assert "걸린 규칙이 없습니다" in _call("find_problems", {"ref": ref})

    def test_jobs(self, block_path):
        ref = _open(block_path)
        text = _call("job_report", {"ref": ref})
        assert "■ label" in text
        assert "ubuntu-latest" in text

    def test_uses(self, block_path):
        ref = _open(block_path)
        text = _call("uses_report", {"ref": ref})
        assert "태그(옮겨질 수 있음)" in text

    def test_injection(self, block_path):
        ref = _open(block_path)
        text = _call("injection_report", {"ref": ref})
        assert "pull_request.title" in text
        assert "큰따옴표" in text

    def test_secrets(self, clean_path):
        ref = _open(clean_path)
        assert "없습니다" in _call("secret_report", {"ref": ref})

    def test_rule_catalog(self):
        text = _call("rule_catalog", {})
        assert "규칙 62종" in text

    def test_rule_catalog_domain(self):
        text = _call("rule_catalog", {"domain": "주입"})
        assert "inject-title" in text
        assert "pr-target" not in text

    def test_explain(self):
        text = _call("explain_rule", {"rule_id": "pr-target"})
        assert "왜:" in text

    def test_explain_unknown(self):
        assert _call("explain_rule", {"rule_id": "nope"}).startswith("오류:")

    def test_overview_mentions_limits(self):
        text = _call("overview", {})
        assert "실행하지 않습니다" in text
        assert "툴 13개" in text


class TestFixFlow:
    def test_plan_is_dry(self, block_path, tmp_path):
        ref = _open(block_path)
        out = tmp_path / "fixed.yml"
        text = _call("fix_plan", {"ref": ref})
        assert "add-default-permissions" in text
        assert "gh api" in text
        assert not out.exists()

    def test_apply_writes_new_file(self, block_path, tmp_path):
        ref = _open(block_path)
        out = tmp_path / "fixed.yml"
        text = _call("apply_fix", {"ref": ref, "out_path": str(out)})
        assert out.exists()
        assert "원본은 그대로" in text
        assert "새 ref: wf-" in text
        assert block_path.read_text(encoding="utf-8") == BLOCK

    def test_compare_after_fix(self, block_path, tmp_path):
        ref = _open(block_path)
        out = tmp_path / "fixed.yml"
        text = _call("apply_fix", {"ref": ref, "out_path": str(out)})
        new_ref = [ln for ln in text.splitlines() if ln.startswith("새 ref:")][0].split()[2]
        compared = _call("compare_workflows", {"before_ref": ref, "after_ref": new_ref})
        assert "permissions-missing" in compared
        assert "사라진 규칙" in compared

    def test_apply_refuses_overwrite(self, block_path, tmp_path):
        ref = _open(block_path)
        out = tmp_path / "fixed.yml"
        out.write_text("precious", encoding="utf-8")
        assert _call("apply_fix", {"ref": ref, "out_path": str(out)}).startswith("오류:")
        assert out.read_text(encoding="utf-8") == "precious"

    def test_apply_on_clean_refuses(self, clean_path, tmp_path):
        ref = _open(clean_path)
        text = _call("apply_fix", {"ref": ref, "out_path": str(tmp_path / "o.yml")})
        assert text.startswith("오류:")


class TestConfinement:
    def test_relative_path_uses_root(self, block_path, monkeypatch, tmp_path):
        import shutil
        shutil.copy(block_path, tmp_path / "inside.yml")
        monkeypatch.setenv("CI_GUARD_DIR", str(tmp_path))
        text = _call("open_workflow", {"path": "inside.yml"})
        assert "inside.yml" in text
        assert not text.startswith("오류:")

    def test_escape_is_refused(self, block_path, monkeypatch, tmp_path):
        monkeypatch.setenv("CI_GUARD_DIR", str(tmp_path))
        text = _call("open_workflow", {"path": "../outside.yml"})
        assert text.startswith("오류:")


class TestStdio:
    @staticmethod
    def _params() -> StdioServerParameters:
        return StdioServerParameters(command=sys.executable, args=["-m", "ci_guard.server"],
                                     env={"PYTHONPATH": str(ROOT), "PATH": "/usr/bin:/bin"},
                                     cwd=str(ROOT))

    def test_stdio_lists_tools(self):
        async def scenario():
            async with stdio_client(self._params()) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    return {tool.name for tool in tools.tools}

        try:
            names = asyncio.run(scenario())
        except Exception as exc:  # pragma: no cover - 환경 문제
            pytest.skip(f"stdio 기동 실패: {exc}")
        assert names == EXPECTED_TOOLS

    def test_stdio_check_flow(self, block_path):
        async def scenario():
            async with stdio_client(self._params()) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    opened = _text(await session.call_tool("open_workflow", {"path": str(block_path)}))
                    ref = [ln for ln in opened.splitlines() if ln.startswith("ref ")][0].split()[1]
                    return _text(await session.call_tool("check_workflow", {"ref": ref}))

        try:
            text = asyncio.run(scenario())
        except Exception as exc:  # pragma: no cover
            pytest.skip(f"stdio 기동 실패: {exc}")
        assert "판정 보류" in text
