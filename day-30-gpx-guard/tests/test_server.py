"""MCP 서버 — in-memory 와 stdio 양쪽에서 같은 답이 오는가."""

from __future__ import annotations

import asyncio
import math
import os
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from conftest import gpx_text, straight
from gpx_guard import server

EXPECTED_TOOLS = {
    "open_track", "track_report", "measure_track", "privacy_report", "routine_report",
    "metadata_report", "quality_report", "text_report", "find_text", "scan_folder",
    "home_candidates", "cluster_report", "compare_tracks", "scrub_track", "verify_scrub",
    "rule_catalog", "explain_rule", "overview",
}

HOME = (37.5447, 127.0372)


@pytest.fixture(autouse=True)
def fresh_state():
    server._STATE.clear()
    yield
    server._STATE.clear()


def loop(n: int = 50, radius: float = 0.004):
    out = []
    for i in range(n):
        t = i / (n - 1)
        r = radius * abs(math.sin(math.pi * t))
        out.append((HOME[0] + r * math.sin(2 * math.pi * t),
                    HOME[1] + r * math.cos(2 * math.pi * t),
                    20.0, f"2026-01-01T07:{i // 60:02d}:{i % 60:02d}+09:00"))
    return out


@pytest.fixture()
def track(tmp_path):
    path = tmp_path / "ride.gpx"
    path.write_text(gpx_text(loop(), author_name="김병권", trk_name="집에서 출발",
                             waypoints=[(HOME[0], HOME[1], "집")]), encoding="utf-8")
    return path


@pytest.fixture()
def folder(tmp_path):
    for i in range(3):
        (tmp_path / f"ride-{i}.gpx").write_text(
            gpx_text(loop(), author_name="김병권"), encoding="utf-8")
    return tmp_path


def _text(result) -> str:
    return "\n".join(getattr(block, "text", "") for block in result.content
                     if getattr(block, "text", None))


def _call(name: str, arguments: dict | None = None) -> str:
    async def scenario():
        async with Client(server.mcp) as client:
            return _text(await client.call_tool(name, arguments or {}))
    return asyncio.run(scenario())


def test_lists_expected_tools():
    async def scenario():
        async with Client(server.mcp) as client:
            return {tool.name for tool in (await client.list_tools()).tools}
    assert asyncio.run(scenario()) == EXPECTED_TOOLS


def test_open_and_report(track):
    text = _call("open_track", {"path": str(track)})
    assert "열었습니다" in text
    assert "판정 보류" in text
    assert "거리" in text


def test_track_report(track):
    _call("open_track", {"path": str(track)})
    text = _call("track_report")
    assert "위치" in text and "한계" in text


def test_measure_track(track):
    _call("open_track", {"path": str(track)})
    assert "거리" in _call("measure_track")


def test_privacy_report(track):
    _call("open_track", {"path": str(track)})
    text = _call("privacy_report")
    assert "priv-round-trip" in text


def test_routine_report(track):
    _call("open_track", {"path": str(track)})
    assert "rout-start-hour" in _call("routine_report")


def test_metadata_report(track):
    _call("open_track", {"path": str(track)})
    text = _call("metadata_report")
    assert "meta-author-name" in text


def test_quality_report(track):
    _call("open_track", {"path": str(track)})
    assert "속도 상한" in _call("quality_report")


def test_text_report(track):
    _call("open_track", {"path": str(track)})
    text = _call("text_report")
    assert "text-home-word" in text or "경유지" in text


def test_find_text(track):
    _call("open_track", {"path": str(track)})
    assert "찾지 못했습니다" in _call("find_text", {"term": "없는말"})
    assert "집" in _call("find_text", {"term": "집"})


def test_find_text_empty(track):
    _call("open_track", {"path": str(track)})
    assert "오류" in _call("find_text", {"term": "  "})


def test_scan_folder(folder):
    text = _call("scan_folder", {"path": str(folder)})
    assert "파일 3개" in text
    assert "multi-shared-start" in text


def test_home_candidates(folder):
    _call("scan_folder", {"path": str(folder)})
    text = _call("home_candidates")
    assert "집 후보" in text
    assert "37.54470" not in text  # 무게중심 좌표(소수 5자리)는 출력하지 않는다


def test_cluster_report(folder):
    _call("scan_folder", {"path": str(folder)})
    assert "여러 기록" in _call("cluster_report")


def test_scrub_and_verify(track, tmp_path):
    _call("open_track", {"path": str(track)})
    out = tmp_path / "public.gpx"
    text = _call("scrub_track", {"output": str(out), "radius": 300, "strip_time": True})
    assert "→" in text
    assert out.exists()
    text2 = _call("verify_scrub")
    assert "남은 것" in text2


def test_scrub_refuses_overwrite(track):
    _call("open_track", {"path": str(track)})
    assert "오류" in _call("scrub_track", {"output": str(track)})


def test_compare_tracks(track, tmp_path):
    other = tmp_path / "other.gpx"
    other.write_text(gpx_text(straight(10, lat0=38.0)), encoding="utf-8")
    _call("open_track", {"path": str(track)})
    text = _call("compare_tracks", {"other": str(other)})
    assert "A " in text and "B " in text


def test_rule_catalog():
    assert "priv-round-trip" in _call("rule_catalog")
    assert "qual-speed-spike" in _call("rule_catalog", {"area": "qual"})


def test_rule_catalog_unknown():
    assert "오류" in _call("rule_catalog", {"area": "nope"})


def test_explain_rule():
    text = _call("explain_rule", {"rule": "priv-round-trip"})
    assert "왜" in text and "고치기" in text


def test_overview():
    text = _call("overview")
    assert "gpx-guard" in text and "한계" in text


def test_state_required():
    assert "먼저 open_track" in _call("track_report")
    assert "먼저 scan_folder" in _call("cluster_report")
    assert "먼저 scrub_track" in _call("verify_scrub")


def test_bad_path():
    assert "오류" in _call("open_track", {"path": "/nope/x.gpx"})


def test_home_parameter(track):
    text = _call("open_track", {"path": str(track), "home": "37.5447,127.0372"})
    assert "열었습니다" in text


def test_home_parameter_invalid(track):
    assert "오류" in _call("open_track", {"path": str(track), "home": "abc"})


def test_root_restriction(track, monkeypatch, tmp_path):
    monkeypatch.setenv("GPX_GUARD_DIR", str(tmp_path / "allowed"))
    assert "밖입니다" in _call("open_track", {"path": str(track)})


def test_stdio_subprocess(track):
    """MCP 클라이언트가 프로세스를 띄워 말을 걸어도 같은 답이 온다."""
    async def scenario():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "gpx_guard.server"],
            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parent.parent)},
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = {tool.name for tool in (await session.list_tools()).tools}
                result = await session.call_tool("open_track", {"path": str(track)})
                overview = await session.call_tool("overview", {})
                return tools, _text(result), _text(overview)
    tools, text, overview = asyncio.run(scenario())
    assert tools == EXPECTED_TOOLS
    assert "판정" in text
    assert "gpx-guard" in overview
