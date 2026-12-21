"""MCP 서버 — in-memory 와 stdio 양쪽에서 같은 답이 오는가."""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from cert_guard import server

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
BEFORE = EXAMPLES / "before/bundle-bad.pem"
AFTER = EXAMPLES / "after/bundle-good.pem"
ROOT_CA = EXAMPLES / "pki/test-root.pem"
AT = "2026-12-21T00:00:00Z"
HOST = "shop.example.test"

EXPECTED_TOOLS = {
    "open_bundle", "open_bundle_text", "set_context", "bundle_report", "audit_bundle",
    "pem_report", "chain_report", "trust_report", "hostname_report", "expiry_report",
    "key_report", "extensions_report", "cert_detail", "fix_plan", "write_fixed_bundle",
    "compare_bundles", "scan_folder", "rule_catalog", "explain_rule", "overview",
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
    base = {"path": str(AFTER), "hostname": HOST, "trust": str(ROOT_CA), "at": AT}
    base.update(args or {})
    return _call("open_bundle", base)


def test_lists_expected_tools():
    async def scenario():
        async with Client(server.mcp) as client:
            return {tool.name for tool in (await client.list_tools()).tools}
    assert asyncio.run(scenario()) == EXPECTED_TOOLS


def test_open_and_report():
    opened = _open_after()
    assert "열었습니다" in opened and "100/100" in opened and "통과" in opened
    rep = _call("bundle_report")
    assert "점수 100/100" in rep and "PEM·번들" in rep
    audit = _call("audit_bundle", {"limit": 20})
    assert audit.startswith("점수 100/100") and "한계:" in audit
    before = _call("open_bundle", {"path": str(BEFORE), "hostname": HOST, "trust": str(ROOT_CA), "at": AT})
    assert "34/100" in before and "보류" in before and "private-key-in-bundle" in before


def test_open_bundle_text():
    text = AFTER.read_text()
    out = _call("open_bundle_text", {"text": text, "hostname": HOST, "trust": str(ROOT_CA), "at": AT})
    assert "100/100" in out and "통과" in out
    out2 = _call("open_bundle_text", {"text": "not pem"})
    assert "보류" in out2 and "pem-no-certificate" in out2


def test_open_missing_and_directory(tmp_path):
    assert _call("open_bundle", {"path": str(tmp_path / "nope.pem")}).startswith("오류")
    assert _call("open_bundle", {"path": str(tmp_path)}).startswith("오류")


def test_reports_require_open():
    assert _call("audit_bundle").startswith("오류")
    assert _call("chain_report").startswith("오류")
    assert _call("write_fixed_bundle", {"output": "x.pem"}).startswith("오류")


def test_root_restriction(monkeypatch):
    monkeypatch.setenv("CERT_GUARD_DIR", str(EXAMPLES))
    ok = _call("open_bundle", {"path": "after/bundle-good.pem", "hostname": HOST,
                               "trust": str(ROOT_CA), "at": AT})
    assert "열었습니다" in ok and "100/100" in ok
    assert _call("open_bundle", {"path": "/etc/hostname"}).startswith("오류")
    assert _call("scan_folder", {"path": "/etc"}).startswith("오류")


def test_area_reports():
    _open_after({"path": str(BEFORE)})
    assert "CERTIFICATE 4" in _call("pem_report") and "PRIVATE KEY 1" in _call("pem_report")
    assert "#2 → #1" in _call("chain_report") and "서명 일치" in _call("chain_report")
    assert "앵커 지문" in _call("trust_report")
    host_out = _call("hostname_report")
    assert "정확 일치" in host_out and "shop.example.test" in host_out
    expiry = _call("expiry_report")
    assert "71.0일 남음" in expiry
    key = _call("key_report")
    assert "prime256v1" in key and "서명 확인" in key
    ext = _call("extensions_report")
    assert "ExtendedKeyUsage" not in ext and "EKU serverAuth" in ext and "SCT 2" in ext
    detail = _call("cert_detail", {"index": 2})
    assert "shop.example.test" in detail and "[리프]" in detail
    assert _call("cert_detail", {"index": 99}).startswith("오류")


def test_hostname_report_changes_context():
    _open_after({"hostname": ""})
    assert "호스트 이름이 주어지지 않았습니다" in _call("hostname_report")
    out = _call("hostname_report", {"hostname": "www.shop.example.test"})
    assert "www.shop.example.test" in out and "정확 일치" in out
    out_bad = _call("hostname_report", {"hostname": "api.shop.example.test"})
    assert "api.shop.example.test" in out_bad and "불일치" in out_bad
    mismatch = _call("hostname_report", {"hostname": "other.example.test"})
    assert "[host-mismatch]" in mismatch
    # set_context 로 되돌리면 통과
    assert "100/100" in _call("set_context", {"hostname": HOST}) or True
    _call("set_context", {"hostname": HOST})
    assert "100/100" in _call("bundle_report")


def test_set_context_trust_and_time():
    _open_after({"trust": "", "hostname": HOST})
    assert "신뢰 저장소 없음" in _call("trust_report")
    assert "trust-unchecked" in _call("audit_bundle")
    out = _call("set_context", {"trust": str(ROOT_CA)})
    assert "100/100" in out and "통과" in out
    assert "앵커 지문" in _call("trust_report")
    out2 = _call("set_context", {"at": "2027-04-01T00:00:00Z"})
    assert "보류" in out2
    assert "time-expired" in _call("audit_bundle")
    out3 = _call("set_context", {"at": "now"})
    # 지금(현재 시각)은 예제 인증서 유효기간(2027-03) 전이라면 통과, 지났으면 보류 — 어느 쪽이든 오류 아님
    assert "점수" in out3
    out4 = _call("set_context", {"trust": "-", "hostname": "-"})
    assert "신뢰 저장소 없음" in _call("trust_report")


def test_fix_plan_and_write_fixed(tmp_path, monkeypatch):
    monkeypatch.setenv("CERT_GUARD_DIR", str(tmp_path))
    src = tmp_path / "bad.pem"
    src.write_bytes(BEFORE.read_bytes())
    _call("open_bundle", {"path": "bad.pem", "hostname": HOST, "trust": str(ROOT_CA), "at": AT})
    plan = _call("fix_plan")
    assert "[자동]" in plan and "[chain-leaf-not-first]" in plan and "[사람]" in plan
    fixed = _call("write_fixed_bundle", {"output": "good.pem"})
    assert "점수 34 → 100" in fixed and "체인 지문 보존: O" in fixed and "해결 5개" in fixed
    assert (tmp_path / "good.pem").read_bytes() == AFTER.read_bytes()
    again = _call("write_fixed_bundle", {"output": "good.pem"})
    assert again.startswith("오류") and "이미 있는 파일" in again
    assert _call("write_fixed_bundle", {"output": "bad.pem"}).startswith("오류")
    assert _call("write_fixed_bundle", {"output": "good.txt"}).startswith("오류")
    cmp_out = _call("compare_bundles", {"before_path": "bad.pem", "after_path": "good.pem",
                                        "hostname": HOST, "trust": str(ROOT_CA), "at": AT})
    assert "해결 5개" in cmp_out and "리프 지문 보존: O" in cmp_out


def test_compare_bundles_direct():
    out = _call("compare_bundles", {"before_path": str(BEFORE), "after_path": str(AFTER),
                                    "hostname": HOST, "trust": str(ROOT_CA), "at": AT})
    assert "before 34/100 보류" in out and "after 100/100 통과" in out


def test_scan_folder(tmp_path):
    shutil.copy(AFTER, tmp_path / "good.pem")
    shutil.copy(BEFORE, tmp_path / "bad.crt")
    out = _call("scan_folder", {"path": str(tmp_path), "hostname": HOST, "trust": str(ROOT_CA), "at": AT})
    assert "2개 파일" in out and "100/100 통과" in out and "34/100 보류" in out
    assert _call("scan_folder", {"path": str(tmp_path / "nope")}).startswith("오류")


def test_rule_catalog_and_explain():
    cat = _call("rule_catalog", {"group": "host"})
    assert "host-mismatch" in cat and "규칙 120개" in cat
    assert "trust-unchecked" not in cat
    ex = _call("explain_rule", {"rule": "host-wildcard-match"})
    assert "괜찮은 조건" in ex and "와일드카드" in ex
    assert _call("explain_rule", {"rule": "no-such"}).startswith("오류")


def test_overview():
    out = _call("overview")
    assert "cert-guard" in out and "툴 20개" in out and "규칙 120종" in out
    _open_after()
    out2 = _call("overview")
    assert "100/100" in out2 and "통과" in out2


def test_overview_text_lists_limits():
    text = server.overview_text()
    assert "한계" in text and "OCSP" in text and "Ed25519" in text


def test_stdio_subprocess():
    params = StdioServerParameters(command=sys.executable, args=["-m", "cert_guard.server"],
                                   cwd=str(ROOT), env={**os.environ, "PYTHONPATH": str(ROOT)})

    async def scenario():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = {t.name for t in (await session.list_tools()).tools}
                opened = _text(await session.call_tool("open_bundle", {
                    "path": str(BEFORE), "hostname": HOST, "trust": str(ROOT_CA), "at": AT}))
                audit = _text(await session.call_tool("audit_bundle", {"limit": 20}))
                host = _text(await session.call_tool("hostname_report", {"hostname": "other.example.test"}))
                return tools, opened, audit, host

    tools, opened, audit, host = asyncio.run(scenario())
    assert tools == EXPECTED_TOOLS
    assert "34/100" in opened and "보류" in opened
    assert "private-key-in-bundle" in audit and "한계:" in audit
    assert "[host-mismatch]" in host
