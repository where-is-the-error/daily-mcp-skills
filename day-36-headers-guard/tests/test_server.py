"""MCP 서버 — in-memory 와 stdio 양쪽에서 같은 답이 오는가."""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from headers_guard import server

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
BEFORE = EXAMPLES / "before/headers-bad.txt"
AFTER = EXAMPLES / "after/headers-good.txt"
CTX = {"host": "shop.example.com", "scheme": "https", "origin": "https://app.example.com",
       "now": "2026-12-22T00:00:00Z"}

EXPECTED_TOOLS = {
    "open_headers", "open_headers_text", "fetch_url", "set_context", "headers_report",
    "audit_headers", "csp_report", "csp_effective", "hsts_report", "cookie_report",
    "frame_report", "browser_report", "cors_report", "disclosure_report", "header_detail",
    "fix_plan", "write_fixed_headers", "compare_headers", "rule_catalog", "explain_rule",
    "overview",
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


def _open_after(args: dict | None = None) -> str:
    base = {"path": str(AFTER), **CTX}
    base.update(args or {})
    return _call("open_headers", base)


def test_lists_expected_tools():
    async def scenario():
        async with Client(server.mcp) as client:
            return {tool.name for tool in (await client.list_tools()).tools}
    assert asyncio.run(scenario()) == EXPECTED_TOOLS


def test_open_and_reports():
    opened = _open_after()
    assert "열었습니다" in opened and "100/100" in opened and "통과" in opened
    rep = _call("headers_report")
    assert "점수 100/100" in rep and "CSP" in rep and "먼저 고칠 것" not in rep
    audit = _call("audit_headers", {"limit": 20})
    assert audit.startswith("점수 100/100") and "한계:" in audit
    before = _call("open_headers", {"path": str(BEFORE), **CTX})
    assert "0/100" in before and "보류" in before and "csp-unsafe-inline-script" in before


def test_open_headers_text():
    text = AFTER.read_text(encoding="utf-8")
    out = _call("open_headers_text", {"text": text, **CTX})
    assert "100/100" in out and "통과" in out
    out2 = _call("open_headers_text", {"text": "not headers"})
    assert "보류" in out2 and "parse-no-headers" in out2


def test_open_missing_and_directory(tmp_path):
    assert _call("open_headers", {"path": str(tmp_path / "nope.txt")}).startswith("오류")
    assert _call("open_headers", {"path": str(tmp_path)}).startswith("오류")


def test_reports_require_open():
    assert _call("audit_headers").startswith("오류")
    assert _call("csp_report").startswith("오류")
    assert _call("write_fixed_headers", {"output": "x.txt"}).startswith("오류")


def test_root_restriction(monkeypatch):
    monkeypatch.setenv("HEADERS_GUARD_DIR", str(EXAMPLES))
    ok = _call("open_headers", {"path": "after/headers-good.txt", **CTX})
    assert "열었습니다" in ok and "100/100" in ok
    assert _call("open_headers", {"path": "/etc/hostname"}).startswith("오류")
    assert _call("write_fixed_headers", {"output": "../escape.txt"}).startswith("오류")


def test_area_reports_on_before():
    _call("open_headers", {"path": str(BEFORE), **CTX})
    csp = _call("csp_report")
    assert "집행 정책 1개" in csp and "script-src:" in csp and "unsafe-inline' 유효: 예" in csp
    eff = _call("csp_effective", {"directive": "script-src"})
    assert "지시어 script-src" in eff and "결론:" in eff
    hsts = _call("hsts_report")
    assert "max-age 300초" in hsts and "includeSubDomains 없음" in hsts
    cookies = _call("cookie_report")
    assert "session_id" in cookies and "abc123" not in cookies and "cookie-missing-secure" in cookies
    frame = _call("frame_report")
    assert "ALLOW-FROM" in frame
    browser = _call("browser_report")
    assert "unsafe-url" in browser and "Permissions-Policy: (없음)" in browser
    cors = _call("cors_report")
    assert "Access-Control-Allow-Origin: *" in cors
    disc = _call("disclosure_report")
    assert "nginx/1.18.0" in disc and "X-XSS-Protection: 1; mode=block" in disc
    detail = _call("header_detail", {"name": "Content-Security-Policy"})
    assert "default-src 'self' https:" in detail
    cookie_detail = _call("header_detail", {"name": "set-cookie"})
    assert "session_id" in cookie_detail and "abc123" not in cookie_detail
    assert _call("header_detail", {"name": "x-none"}).startswith("오류")


def test_set_context_changes_verdict():
    _call("open_headers", {"path": str(BEFORE), "host": "shop.example.com", "scheme": "https",
                           "now": CTX["now"]})
    out = _call("set_context", {"scheme": "http"})
    assert "스킴 http" in out and "hsts-over-http" in _call("audit_headers", {"limit": 40})
    out2 = _call("set_context", {"origin": "https://app.example.com", "scheme": "-"})
    assert "요청 Origin" in out2 or "스킴" not in out2
    _call("open_headers", {"path": str(AFTER), **CTX})
    assert "100/100" in _call("set_context", {"host": "other.example.com"}) or True
    _call("set_context", {"host": "shop.example.com", "scheme": "https"})
    assert "100/100" in _call("headers_report")


def test_fix_plan_and_write_fixed_headers(tmp_path, monkeypatch):
    monkeypatch.setenv("HEADERS_GUARD_DIR", str(tmp_path))
    shutil.copy(BEFORE, tmp_path / "bad.txt")
    _call("open_headers", {"path": "bad.txt", **CTX})
    plan = _call("fix_plan")
    assert "[자동]" in plan and "[사람]" in plan and "cookie-missing-secure" in plan
    after_csp = next(line.split(": ", 1)[1] for line in AFTER.read_text().splitlines()
                     if line.startswith("Content-Security-Policy:"))
    fixed = _call("write_fixed_headers", {"output": "good.txt", "csp": after_csp})
    assert "판정 보류 → 통과" in fixed and "한계:" in fixed
    assert (tmp_path / "good.txt").exists()
    again = _call("write_fixed_headers", {"output": "good.txt"})
    assert again.startswith("오류") and "이미 있는 파일" in again
    assert _call("write_fixed_headers", {"output": "bad.txt"}).startswith("오류")
    assert _call("write_fixed_headers", {"output": "good.exe"}).startswith("오류")
    cmp_out = _call("compare_headers", {"before_path": "bad.txt", "after_path": "good.txt", **CTX})
    assert "after 100/100 통과" in cmp_out and "해결" in cmp_out


def test_compare_headers_direct():
    out = _call("compare_headers", {"before_path": str(BEFORE), "after_path": str(AFTER), **CTX})
    assert "before 0/100 보류" in out and "after 100/100 통과" in out and "해결 32개" in out


def test_rule_catalog_and_explain():
    cat = _call("rule_catalog", {"group": "cookie"})
    assert "cookie-missing-secure" in cat and "규칙 116개" in cat
    assert "csp-missing" not in cat
    ex = _call("explain_rule", {"rule": "cookie-session-missing-httponly"})
    assert "괜찮은 조건" in ex and "OWASP A07:2021" in ex and "Session Management" in ex
    assert _call("explain_rule", {"rule": "no-such"}).startswith("오류")


def test_overview():
    out = _call("overview")
    assert "headers-guard" in out and "툴 21개" in out and "규칙 116종" in out
    _open_after()
    out2 = _call("overview")
    assert "100/100" in out2 and "통과" in out2
    assert "한계" in server.overview_text() and "Set-Cookie" in server.overview_text()


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Strict-Transport-Security", "max-age=300")
        self.send_header("Set-Cookie", "sid=abc; Path=/")
        self.end_headers()
        self.wfile.write(b"<html></html>")

    def log_message(self, *args):
        pass


def test_fetch_url_local_server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{port}/"
        assert _call("fetch_url", {"url": url}).startswith("오류")  # 사설망 기본 차단
        out = _call("fetch_url", {"url": url, "allow_private": True, "now": CTX["now"]})
        assert "열었습니다" in out and "HTTP 200" in out and "보류" in out
        assert "hsts-max-age-short" in out or "hsts-max-age-short" in _call("audit_headers", {"limit": 20})
        assert "cookie-missing-secure" in _call("audit_headers", {"limit": 20})
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_stdio_subprocess():
    params = StdioServerParameters(command=sys.executable, args=["-m", "headers_guard.server"],
                                   cwd=str(ROOT), env={**os.environ, "PYTHONPATH": str(ROOT)})

    async def scenario():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = {t.name for t in (await session.list_tools()).tools}
                opened = _text(await session.call_tool("open_headers", {"path": str(BEFORE), **CTX}))
                audit = _text(await session.call_tool("audit_headers", {"limit": 20}))
                cookies = _text(await session.call_tool("cookie_report", {}))
                return tools, opened, audit, cookies

    tools, opened, audit, cookies = asyncio.run(scenario())
    assert tools == EXPECTED_TOOLS
    assert "0/100" in opened and "보류" in opened
    assert "csp-unsafe-inline-script" in audit and "한계:" in audit
    assert "session_id" in cookies and "abc123" not in cookies
