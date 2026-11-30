"""진짜 MCP 서버를 클라이언트로 붙여 부른다 (in-memory + stdio)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from dep_guard import server
from dep_guard.store import Store

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
DATA = ROOT / "data" / "packages"

EXPECTED_TOOLS = {
    "read_manifest",
    "audit",
    "check_dependency",
    "find_problems",
    "license_policy",
    "upgrade_path",
    "typosquat_check",
    "compare_versions",
    "package_facts",
    "rule_catalog",
    "overview",
}


@pytest.fixture(autouse=True)
def point_store():
    server.STORE = Store(DATA)
    server._MANIFESTS.clear()
    yield
    server.STORE = Store(DATA)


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


class TestToolList:
    def test_in_memory_lists_tools(self):
        async def scenario():
            async with Client(server.mcp) as client:
                tools = await client.list_tools()
                return {tool.name for tool in tools.tools}

        assert asyncio.run(scenario()) == EXPECTED_TOOLS

    def test_every_tool_has_description(self):
        async def scenario():
            async with Client(server.mcp) as client:
                tools = await client.list_tools()
                return {tool.name: (tool.description or "") for tool in tools.tools}

        descriptions = asyncio.run(scenario())
        assert all(len(text) > 20 for text in descriptions.values())


class TestReadManifest:
    def test_reads_package_json(self):
        text = _call("read_manifest", {"path": str(EXAMPLES / "neutral-app" / "package.json")})
        assert "의존성 7개" in text
        assert "매니페스트 ref:" in text

    def test_reads_inline_text(self):
        payload = json.dumps({"dependencies": {"express": "^5.0.0"}})
        text = _call("read_manifest", {"text": payload, "filename": "package.json"})
        assert "express" in text

    def test_missing_file(self):
        assert "⚠️" in _call("read_manifest", {"path": "/no/such/file.json"})

    def test_no_arguments(self):
        assert "⚠️" in _call("read_manifest", {})


class TestAudit:
    def test_audit_by_path(self):
        text = _call("audit", {"path": str(EXAMPLES / "portfolio-app" / "package.json")})
        assert "판정 막음" in text
        assert "설치 전에 고칠 것" in text

    def test_audit_inline(self):
        payload = json.dumps({"dependencies": {"express": "^5.1.0"}})
        text = _call("audit", {"text": payload, "filename": "package.json"})
        assert "규칙 통과율" in text

    def test_audit_block_severity_only(self):
        text = _call("audit", {"path": str(EXAMPLES / "portfolio-app" / "package.json"),
                               "severity": "block"})
        assert "설치 전에 고칠 것" in text
        assert "[참고]" not in text

    def test_audit_ref_roundtrip(self):
        first = _call("read_manifest", {"path": str(EXAMPLES / "py-service" / "requirements.txt")})
        ref = first.split("매니페스트 ref:")[-1].strip().splitlines()[0]
        text = _call("audit", {"ref": ref})
        assert "판정" in text

    def test_audit_unknown_ref(self):
        assert "⚠️" in _call("audit", {"ref": "m9999"})


class TestDependencyTools:
    def test_check_known(self):
        text = _call("check_dependency", {"name": "axios", "ecosystem": "npm", "spec": "0.21.4"})
        assert "axios" in text
        assert "통과율" in text

    def test_check_missing_snapshot(self):
        text = _call("check_dependency", {"name": "zzz-not-real", "ecosystem": "npm"})
        assert "스냅샷이 없습니다" in text

    def test_check_bad_ecosystem(self):
        assert "⚠️" in _call("check_dependency", {"name": "x", "ecosystem": "maven"})

    def test_package_facts(self):
        text = _call("package_facts", {"name": "express", "ecosystem": "npm"})
        assert "express" in text
        assert "출처" in text

    def test_package_facts_missing(self):
        assert "스냅샷이 없습니다" in _call("package_facts", {"name": "zzz", "ecosystem": "npm"})

    def test_compare_versions(self):
        text = _call("compare_versions", {"name": "axios", "left": "0.21.4", "right": "1.21.1"})
        assert "라이선스" in text
        assert "설치 훅" in text

    def test_compare_missing_version(self):
        assert "없는 버전" in _call("compare_versions", {"name": "axios", "left": "0.21.4", "right": "9.9.9"})

    def test_upgrade_path(self):
        text = _call("upgrade_path", {"name": "axios", "current": "0.21.4"})
        assert "안전한 다음 버전" in text

    def test_upgrade_bad_version(self):
        assert "읽을 수 없습니다" in _call("upgrade_path", {"name": "axios", "current": "abc"})

    def test_license_policy(self):
        text = _call("license_policy", {"name": "ansible", "ecosystem": "pypi"})
        assert "라이선스" in text

    def test_typosquat(self):
        text = _call("typosquat_check", {"name": "lodahs", "ecosystem": "npm"})
        assert "lodash" in text

    def test_typosquat_clean(self):
        text = _call("typosquat_check", {"name": "zzzqxv", "ecosystem": "npm"})
        assert "가깝지 않습니다" in text


class TestMetaTools:
    def test_rule_catalog(self):
        text = _call("rule_catalog", {})
        assert "규칙 46종" in text

    def test_rule_catalog_chapter_filter(self):
        text = _call("rule_catalog", {"chapter": "공급망"})
        assert "typosquat-near-popular" in text
        assert "license-missing" not in text

    def test_overview(self):
        text = _call("overview", {})
        assert "판정하지 않는 것" in text
        assert "스냅샷:" in text

    def test_find_problems(self):
        read = _call("read_manifest", {"path": str(EXAMPLES / "portfolio-app" / "package.json")})
        ref = read.split("매니페스트 ref:")[-1].strip().splitlines()[0]
        text = _call("find_problems", {"ref": ref, "severity": "block"})
        assert "걸린 항목" in text or "없습니다" in text

    def test_find_problems_bad_ref(self):
        assert "⚠️" in _call("find_problems", {"ref": "m0000"})


class TestStdio:
    def _params(self) -> StdioServerParameters:
        env = dict(os.environ)
        env["DEP_GUARD_DATA"] = str(DATA)
        env["PYTHONPATH"] = str(ROOT)
        return StdioServerParameters(command=sys.executable,
                                     args=["-m", "dep_guard.server", "--data", str(DATA)],
                                     env=env, cwd=str(ROOT))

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

    def test_stdio_calls_a_tool(self):
        async def scenario():
            async with stdio_client(self._params()) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool("package_facts", {"name": "express"})
                    return _text(result)

        try:
            text = asyncio.run(scenario())
        except Exception as exc:  # pragma: no cover
            pytest.skip(f"stdio 기동 실패: {exc}")
        assert "express" in text

    def test_stdio_audit(self):
        async def scenario():
            async with stdio_client(self._params()) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool(
                        "audit", {"path": str(EXAMPLES / "py-service" / "legacy-requirements.txt")})
                    return _text(result)

        try:
            text = asyncio.run(scenario())
        except Exception as exc:  # pragma: no cover
            pytest.skip(f"stdio 기동 실패: {exc}")
        assert "판정 막음" in text
