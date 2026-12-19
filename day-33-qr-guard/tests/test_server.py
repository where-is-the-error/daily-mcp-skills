"""MCP 서버 — in-memory 와 stdio 양쪽에서 같은 답이 오는가."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from qr_guard import encoder as enc
from qr_guard import render, server

EXPECTED_TOOLS = {
    "open_image", "open_payload", "image_report", "audit_image", "geometry_report",
    "format_report", "contrast_report", "payload_report", "decode_report", "exposure_report",
    "probe_report", "print_plan", "fix_plan", "write_fixed_image", "build_payload_tool",
    "make_qr", "compare_images", "rule_catalog", "explain_rule", "overview",
}


def _text(result) -> str:
    return "\n".join(block.text for block in result.content if getattr(block, "text", None))


def _call(name: str, arguments: dict | None = None) -> str:
    async def scenario():
        async with Client(server.mcp) as client:
            return _text(await client.call_tool(name, arguments or {}))
    return asyncio.run(scenario())


@pytest.fixture(autouse=True)
def fresh_state():
    server._STATE.clear()
    yield
    server._STATE.clear()


@pytest.fixture()
def good_image(tmp_path):
    path = tmp_path / "good.png"
    render.save_png(enc.encode("https://ex.kr", ecc="Q"), path, scale=8, border=4)
    return path


@pytest.fixture()
def bad_image(tmp_path):
    path = tmp_path / "bad.png"
    sym = enc.encode("https://ex.kr/show", ecc="L")
    render.matrix_to_image(sym.matrix, scale=2, border=0, dark=(255, 140, 0),
                           light=(18, 24, 48)).save(path)
    return path


def test_lists_expected_tools():
    async def scenario():
        async with Client(server.mcp) as client:
            return {tool.name for tool in (await client.list_tools()).tools}
    assert asyncio.run(scenario()) == EXPECTED_TOOLS


def test_open_image_and_audit(good_image):
    opened = _call("open_image", {"path": str(good_image)})
    assert "열었습니다" in opened and "good.png" in opened and "통과" in opened
    audit = _call("audit_image", {"limit": 3})
    assert "100/100" in audit and "한계:" in audit
    report = _call("image_report")
    assert "격자·모양" in report and "통과" in report


def test_open_image_missing_and_directory(tmp_path):
    assert _call("open_image", {"path": str(tmp_path / "nope.png")}).startswith("오류")
    assert _call("open_image", {"path": str(tmp_path)}).startswith("오류")


def test_open_image_outside_root(good_image, monkeypatch):
    monkeypatch.setenv("QR_GUARD_DIR", str(good_image.parent))
    assert _call("open_image", {"path": "/etc/hostname"}).startswith("오류")
    assert "열었습니다" in _call("open_image", {"path": str(good_image)})


def test_reports_require_open():
    assert _call("audit_image").startswith("오류")
    assert _call("geometry_report").startswith("오류")


def test_area_reports(good_image):
    _call("open_image", {"path": str(good_image)})
    assert "격자 25×25" in _call("geometry_report")
    assert "정정 수준 Q" in _call("format_report")
    assert "21.0:1" in _call("contrast_report")
    assert "종류 url" in _call("payload_report") and "ex.kr" in _call("payload_report")
    assert "격자 판독 O" in _call("decode_report")
    assert _call("exposure_report") == "걸린 것이 없습니다."
    assert "카메라 시험" in _call("probe_report")
    assert "300DPI" in _call("print_plan")
    assert "인쇄 폭 60mm" in _call("print_plan", {"width_mm": 60})
    assert _call("fix_plan") == "고칠 것이 없습니다."


def test_bad_image_full_flow(bad_image, tmp_path, monkeypatch):
    monkeypatch.setenv("QR_GUARD_DIR", str(tmp_path))
    opened = _call("open_image", {"path": "bad.png"})
    assert "보류" in opened or "0/100" in opened
    audit = _call("audit_image", {"limit": 20})
    assert "quiet-zone-missing" in audit and "ecc-l" in audit
    assert "quiet-zone" in _call("exposure_report") or _call("exposure_report") == "걸린 것이 없습니다."
    plan = _call("fix_plan")
    assert "[quiet-zone-missing]" in plan and "(자동)" in plan

    fixed = _call("write_fixed_image", {"output": "fixed.png"})
    assert "점수 0 → 100" in fixed and "내용 보존: O" in fixed
    assert (tmp_path / "fixed.png").exists()

    compared = _call("compare_images", {"before_path": "bad.png", "after_path": "fixed.png"})
    assert "해결" in compared and "내용 같음: O" in compared


def test_write_fixed_refuses_source_and_bad_output(bad_image, tmp_path, monkeypatch):
    monkeypatch.setenv("QR_GUARD_DIR", str(tmp_path))
    _call("open_image", {"path": "bad.png"})
    assert _call("write_fixed_image", {"output": "bad.png"}).startswith("오류: 원본")
    assert _call("write_fixed_image", {"output": "fixed.jpg"}).startswith("오류")
    assert _call("write_fixed_image", {"output": "/tmp/outside-qr-guard.png"}).startswith("오류")


def test_open_payload_and_exposures():
    text = _call("open_payload", {"text": "http://bit.ly/abc?utm_source=x"})
    assert "주의" in text and "url-shortener" in text
    exp = _call("exposure_report")
    assert "url-http" in exp
    wifi = _call("open_payload", {"text": "WIFI:T:WPA;S:x;P:secret123;;"})
    assert "secret123" not in wifi and "wifi-password" in wifi


def test_build_payload_tool():
    out = _call("build_payload_tool", {"kind": "wifi", "params_json": '{"ssid": "my net", "password": "p@ss"}'})
    assert "WIFI:T:WPA;S:my net;P:p@ss;;" in out
    assert "wifi-password" in out
    assert _call("build_payload_tool", {"kind": "url", "params_json": "{}"}).startswith("오류")
    assert _call("build_payload_tool", {"kind": "url", "params_json": "{bad json"}).startswith("오류")


def test_make_qr_and_open(tmp_path, monkeypatch):
    monkeypatch.setenv("QR_GUARD_DIR", str(tmp_path))
    out = _call("make_qr", {"output": "made.png", "kind": "url", "params_json": '{"url": "https://ex.kr/a"}'})
    assert "만든 파일" in out and "통과" in out
    assert (tmp_path / "made.png").exists()
    # make_qr opens the result in the session
    assert "made.png" in _call("image_report")
    assert _call("make_qr", {"output": "x.png"}).startswith("오류")


def test_make_qr_exposes_wifi_warning(tmp_path, monkeypatch):
    monkeypatch.setenv("QR_GUARD_DIR", str(tmp_path))
    out = _call("make_qr", {"output": "wifi.png", "kind": "wifi",
                            "params_json": '{"ssid": "x", "password": "12345678"}'})
    assert "주의" in out and "exposure-wifi-password" in out
    assert "12345678" not in out


def test_sessions_are_separate(good_image, bad_image):
    _call("open_image", {"path": str(good_image), "session": "a"})
    _call("open_image", {"path": str(bad_image), "session": "b"})
    assert "통과" in _call("image_report", {"session": "a"})
    assert "보류" in _call("image_report", {"session": "b"})


def test_rule_catalog_and_explain():
    cat = _call("rule_catalog")
    assert "quiet-zone-missing" in cat and "규칙 64개" in cat
    only = _call("rule_catalog", {"group": "probe"})
    assert "probe-fail-blur" in only and "ecc-l" not in only
    one = _call("explain_rule", {"rule": "exposure-otp-secret"})
    assert "otpauth" in one and "심각도 block" in one
    assert _call("explain_rule", {"rule": "nope"}).startswith("오류")


def test_overview(good_image):
    text = _call("overview")
    assert "qr-guard" in text and "규칙 64종" in text and "툴 20개" in text
    _call("open_image", {"path": str(good_image)})
    assert "통과" in _call("overview")


def test_stdio_server(good_image, tmp_path):
    async def scenario():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "qr_guard.server"],
            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parent.parent),
                 "QR_GUARD_DIR": str(tmp_path)},
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = {tool.name for tool in (await session.list_tools()).tools}
                opened = await session.call_tool("open_image", {"path": "good.png"})
                audit = await session.call_tool("audit_image", {"limit": 2})
                made = await session.call_tool("make_qr", {"output": "stdio-made.png", "payload": "https://ex.kr"})
                overview = await session.call_tool("overview", {})
                return tools, _text(opened), _text(audit), _text(made), _text(overview)
    tools, opened, audit, made, overview = asyncio.run(scenario())
    assert tools == EXPECTED_TOOLS
    assert "열었습니다" in opened and "통과" in opened
    assert "100/100" in audit and "한계:" in audit
    assert "만든 파일" in made and "100/100" in made
    assert "qr-guard" in overview
    assert (tmp_path / "stdio-made.png").exists()
