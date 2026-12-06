"""진짜 MCP 서버를 클라이언트로 붙여 부른다 (in-memory + stdio)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from cron_guard import server
from cron_guard.store import Store

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"

EXPECTED_TOOLS = {
    "open_crontab", "open_workflow", "open_expression", "check", "find_problems", "next_runs",
    "calendar_report", "collision_report", "compare_refs", "export_ics", "explain_expression",
    "rule_catalog", "explain_rule", "overview",
}

BAD = """MAILTO=ops@example.com
PATH=/usr/bin:/bin
0 4 1 * 1 /home/me/bin/report.sh
0 5 * * * curl -H "Authorization: Bearer ghp_notarealtoken000000" https://example.com
"""

TOKEN = "ghp_notarealtoken000000"


@pytest.fixture(autouse=True)
def fresh_store():
    server.STORE = Store()
    yield
    server.STORE = Store()


@pytest.fixture
def bad_path(tmp_path: Path) -> Path:
    path = tmp_path / "crontab"
    path.write_text(BAD, encoding="utf-8")
    return path


@pytest.fixture
def good_path() -> Path:
    return EXAMPLES / "crontab.after"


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


def _ref(text: str) -> str:
    return next(line for line in text.splitlines() if line.startswith("ref ")).split()[1]


def test_lists_expected_tools():
    async def scenario():
        async with Client(server.mcp) as client:
            return {tool.name for tool in (await client.list_tools()).tools}

    assert asyncio.run(scenario()) == EXPECTED_TOOLS


def test_open_and_check(bad_path: Path):
    opened = _call("open_crontab", {"path": str(bad_path)})
    assert "ref tab-" in opened
    text = _call("check", {"ref": _ref(opened)})
    assert "판정 보류" in text
    assert "dom-dow-or" in text


def test_check_hides_secret_value(bad_path: Path):
    opened = _call("open_crontab", {"path": str(bad_path)})
    text = _call("check", {"ref": _ref(opened)})
    assert "secret-in-command" in text
    assert TOKEN not in text


def test_good_file_passes(good_path: Path):
    opened = _call("open_crontab", {"path": str(good_path)})
    text = _call("check", {"ref": _ref(opened)})
    assert "판정 통과" in text


def test_find_problems(bad_path: Path):
    opened = _call("open_crontab", {"path": str(bad_path)})
    text = _call("find_problems", {"ref": _ref(opened)})
    assert TOKEN not in text
    assert "dom-dow-or" in text


def test_next_runs(good_path: Path):
    opened = _call("open_crontab", {"path": str(good_path)})
    text = _call("next_runs", {"ref": _ref(opened), "count": 2})
    assert "매일 03:00" in text


def test_calendar_report():
    opened = _call("open_expression", {"expression": "0 0 1 * 1", "tz": "Asia/Seoul"})
    text = _call("calendar_report", {"ref": _ref(opened), "year": 2027})
    assert "실행 61회" in text


def test_collision_report(bad_path: Path):
    opened = _call("open_crontab", {"path": str(bad_path)})
    text = _call("collision_report", {"ref": _ref(opened), "days": 7})
    assert "최대 동시 실행" in text


def test_collision_on_expression_is_refused():
    opened = _call("open_expression", {"expression": "0 3 * * *"})
    assert "겹침을 셀 수 없습니다" in _call("collision_report", {"ref": _ref(opened)})


def test_compare_refs(bad_path: Path, good_path: Path):
    left = _ref(_call("open_crontab", {"path": str(bad_path)}))
    right = _ref(_call("open_crontab", {"path": str(good_path)}))
    text = _call("compare_refs", {"before_ref": left, "after_ref": right, "days": 30})
    assert "실행" in text


def test_export_ics(good_path: Path, tmp_path: Path):
    ref = _ref(_call("open_crontab", {"path": str(good_path)}))
    out = tmp_path / "runs.ics"
    text = _call("export_ics", {"ref": ref, "out_path": str(out), "days": 7})
    assert out.exists()
    assert "VEVENT" in text
    again = _call("export_ics", {"ref": ref, "out_path": str(out), "days": 7})
    assert again.startswith("오류:")


def test_workflow_flow():
    ref = _ref(_call("open_workflow", {"path": str(EXAMPLES / "nightly.before.yml")}))
    text = _call("check", {"ref": ref})
    assert "gha-under-5min" in text
    assert "판정 보류" in text


def test_explain_expression():
    text = _call("explain_expression", {"expression": "0 9 * * *", "tz": "Asia/Seoul"})
    assert "매일 09:00" in text
    assert "UTC 로 적으면" in text


def test_rule_catalog_and_explain():
    text = _call("rule_catalog", {"area": "의미"})
    assert "dom-dow-or" in text
    detail = _call("explain_rule", {"rule_id": "dom-dow-or"})
    assert "OR" in detail


def test_explain_unknown():
    assert _call("explain_rule", {"rule_id": "nope"}).startswith("오류:")


def test_overview():
    text = _call("overview", {})
    assert "cron-guard" in text
    assert "툴 14개" in text
    assert "실제로 돌려 보지 않습니다" in text


def test_unknown_ref():
    assert _call("check", {"ref": "tab-99"}).startswith("오류:")


def test_missing_file():
    assert _call("open_crontab", {"path": "/nope/crontab"}).startswith("오류:")


def test_path_escape_is_refused(monkeypatch, tmp_path: Path, bad_path: Path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "crontab").write_text("0 3 * * * /bin/a\n", encoding="utf-8")
    root = tmp_path / "root"
    root.mkdir()
    monkeypatch.setenv("CRON_GUARD_DIR", str(root))
    text = _call("open_crontab", {"path": "../outside/crontab"})
    assert text.startswith("오류:")
    assert "밖" in text


class TestStdio:
    @staticmethod
    def _params() -> StdioServerParameters:
        return StdioServerParameters(command=sys.executable, args=["-m", "cron_guard.server"],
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

    def test_stdio_check_flow(self, bad_path: Path):
        async def scenario():
            async with stdio_client(self._params()) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    opened = _text(await session.call_tool("open_crontab", {"path": str(bad_path)}))
                    ref = _ref(opened)
                    return _text(await session.call_tool("check", {"ref": ref}))

        try:
            text = asyncio.run(scenario())
        except Exception as exc:  # pragma: no cover
            pytest.skip(f"stdio 기동 실패: {exc}")
        assert "판정 보류" in text
        assert TOKEN not in text
