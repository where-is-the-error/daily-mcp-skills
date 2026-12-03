"""진짜 MCP 서버를 클라이언트로 붙여 부른다 (in-memory + stdio)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from photo_guard import server
from photo_guard.store import Store

ROOT = Path(__file__).resolve().parent.parent

EXPECTED_TOOLS = {
    "open_photo",
    "check_photo",
    "find_problems",
    "where_and_when",
    "device_report",
    "thumbnail_report",
    "list_fields",
    "strip_plan",
    "apply_strip",
    "compare_photos",
    "rule_catalog",
    "overview",
}


@pytest.fixture(autouse=True)
def fresh_store():
    server.STORE = Store()
    yield
    server.STORE = Store()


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
    text = _call("open_photo", {"path": str(path)})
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
    def test_open_gps(self, gps_path):
        text = _call("open_photo", {"path": str(gps_path)})
        assert "home-gps.jpg" in text
        assert "37.50000" in text
        assert "ref p" in text

    def test_open_missing(self, tmp_path):
        assert _call("open_photo", {"path": str(tmp_path / "nope.jpg")}).startswith("오류:")

    def test_open_unsupported(self, tmp_path):
        path = tmp_path / "x.heic"
        path.write_bytes(b"\x00\x00\x00\x18ftypheic" + b"\x00" * 40)
        text = _call("open_photo", {"path": str(path)})
        assert "HEIC" in text

    def test_unknown_ref(self):
        assert _call("check_photo", {"ref": "p9999"}).startswith("오류:")


class TestReports:
    def test_check_held(self, gps_path):
        ref = _open(gps_path)
        text = _call("check_photo", {"ref": ref})
        assert "판정 보류" in text
        assert "점수 0/100" in text

    def test_check_clean(self, clean_path):
        ref = _open(clean_path)
        assert "판정 통과" in _call("check_photo", {"ref": ref})

    def test_find_problems_block(self, gps_path):
        ref = _open(gps_path)
        text = _call("find_problems", {"ref": ref})
        assert "gps-exif" in text
        assert "[참고]" not in text

    def test_find_problems_none(self, clean_path):
        ref = _open(clean_path)
        assert "걸린 규칙이 없습니다" in _call("find_problems", {"ref": ref, "severity": "block"})

    def test_where(self, gps_path):
        ref = _open(gps_path)
        text = _call("where_and_when", {"ref": ref})
        assert "37.500000" in text and "고도 42.0m" in text

    def test_device(self, gps_path):
        ref = _open(gps_path)
        assert "SN-0421-8877" in _call("device_report", {"ref": ref})

    def test_thumbnail(self, gps_path):
        ref = _open(gps_path)
        assert "다른 장면" in _call("thumbnail_report", {"ref": ref})

    def test_fields(self, gps_path):
        ref = _open(gps_path)
        text = _call("list_fields", {"ref": ref, "limit": 4})
        assert len([ln for ln in text.splitlines() if " = " in ln]) == 4

    def test_rule_catalog(self):
        text = _call("rule_catalog", {})
        assert "규칙 48종" in text
        assert "gps-exif" in text

    def test_rule_catalog_domain(self):
        text = _call("rule_catalog", {"domain": "사람"})
        assert "owner-name" in text
        assert "gps-exif" not in text

    def test_rule_catalog_unknown_domain(self):
        assert "영역의 규칙이 없습니다" in _call("rule_catalog", {"domain": "없는영역"})

    def test_overview(self):
        text = _call("overview", {})
        assert "보 speaking" not in text
        assert "보내기 전에" in text
        assert "HEIC" in text


class TestStripFlow:
    def test_plan_is_dry(self, gps_path, tmp_path):
        ref = _open(gps_path)
        out = tmp_path / "no.jpg"
        text = _call("strip_plan", {"ref": ref})
        assert "· EXIF 1개" in text
        assert "원본은 그대로" in text
        assert not out.exists()

    def test_apply_writes_and_registers(self, gps_path, tmp_path):
        ref = _open(gps_path)
        out = tmp_path / "clean.jpg"
        text = _call("apply_strip", {"ref": ref, "out_path": str(out)})
        assert out.exists()
        assert "저장:" in text
        assert "위경도 있음 → 없음" in text
        assert "새 ref: p" in text

    def test_compare_after_apply(self, gps_path, tmp_path):
        ref = _open(gps_path)
        out = tmp_path / "clean.jpg"
        text = _call("apply_strip", {"ref": ref, "out_path": str(out)})
        new_ref = [ln for ln in text.splitlines() if ln.startswith("새 ref:")][0].split()[2]
        compared = _call("compare_photos", {"before_ref": ref, "after_ref": new_ref})
        assert "막음 6 → 0" in compared
        assert "위경도 EXIF + XMP → 없음" in compared

    def test_apply_refuses_overwrite(self, gps_path, tmp_path):
        ref = _open(gps_path)
        out = tmp_path / "exists.jpg"
        out.write_bytes(b"x")
        assert _call("apply_strip", {"ref": ref, "out_path": str(out)}).startswith("오류:")

    def test_apply_unsupported(self, tmp_path):
        path = tmp_path / "x.heic"
        path.write_bytes(b"\x00\x00\x00\x18ftypheic" + b"\x00" * 40)
        ref = _open(path)
        assert _call("apply_strip", {"ref": ref, "out_path": str(tmp_path / "o.heic")}).startswith("오류:")


class TestConfinement:
    def test_relative_path_uses_root(self, gps_path, monkeypatch, tmp_path):
        import shutil
        shutil.copy(gps_path, tmp_path / "inside.jpg")
        monkeypatch.setenv("PHOTO_GUARD_DIR", str(tmp_path))
        text = _call("open_photo", {"path": "inside.jpg"})
        assert "inside.jpg" in text
        assert not text.startswith("오류:")

    def test_escape_is_refused(self, gps_path, monkeypatch, tmp_path):
        monkeypatch.setenv("PHOTO_GUARD_DIR", str(tmp_path))
        text = _call("open_photo", {"path": "../outside.jpg"})
        assert text.startswith("오류:")


class TestStdio:
    @staticmethod
    def _params() -> StdioServerParameters:
        return StdioServerParameters(command=sys.executable, args=["-m", "photo_guard.server"],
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

    def test_stdio_check_flow(self, gps_path):
        async def scenario():
            async with stdio_client(self._params()) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    opened = _text(await session.call_tool("open_photo", {"path": str(gps_path)}))
                    ref = [ln for ln in opened.splitlines() if ln.startswith("ref ")][0].split()[1]
                    return _text(await session.call_tool("check_photo", {"ref": ref}))

        try:
            text = asyncio.run(scenario())
        except Exception as exc:  # pragma: no cover
            pytest.skip(f"stdio 기동 실패: {exc}")
        assert "판정 보류" in text

    def test_stdio_strip_flow(self, gps_path, tmp_path):
        out = tmp_path / "stdio.jpg"

        async def scenario():
            async with stdio_client(self._params()) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    opened = _text(await session.call_tool("open_photo", {"path": str(gps_path)}))
                    ref = [ln for ln in opened.splitlines() if ln.startswith("ref ")][0].split()[1]
                    return _text(await session.call_tool("apply_strip",
                                                         {"ref": ref, "out_path": str(out)}))

        try:
            text = asyncio.run(scenario())
        except Exception as exc:  # pragma: no cover
            pytest.skip(f"stdio 기동 실패: {exc}")
        assert out.exists()
        assert "저장:" in text
