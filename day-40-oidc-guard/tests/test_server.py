"""MCP 서버 — in-memory 와 stdio 양쪽에서 같은 답이 오는가."""

from __future__ import annotations

import asyncio
import os
import sys

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from oidc_guard import server
import testkit as T

BEFORE = T.EXAMPLES / "before"
AFTER = T.EXAMPLES / "after"

EXPECTED_TOOLS = {
    "reset", "load_bundle", "load_discovery", "load_jwks", "load_token", "load_protected_resource",
    "set_expected", "discovery_report", "jwks_report", "list_tokens", "token_report", "claims_report",
    "signature_report", "verify_token", "crack_hmac", "audit", "findings", "harden_plan", "write_fixed",
    "compare_audits", "verification_plan", "rule_catalog", "explain_rule", "overview",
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
    _call("reset")
    yield
    _call("reset")


def test_lists_expected_tools():
    async def scenario():
        async with Client(server.mcp) as client:
            return {tool.name for tool in (await client.list_tools()).tools}
    assert asyncio.run(scenario()) == EXPECTED_TOOLS
    assert server.TOOL_COUNT == 24


def test_reports_need_something_loaded():
    for tool in ("discovery_report", "jwks_report", "list_tokens", "token_report", "claims_report",
                 "signature_report", "verify_token", "crack_hmac", "audit", "findings", "harden_plan",
                 "compare_audits", "verification_plan"):
        assert _call(tool).startswith("오류:"), tool


def test_load_bundle_before_and_audit():
    out = _call("load_bundle", {"path": str(BEFORE)})
    assert "열었습니다" in out and "0/100" in out and "보류" in out
    audit = _call("audit", {"limit": 40})
    assert "disc-pkce-no-s256" in audit and "한계:" in audit
    grouped = _call("audit", {"limit": 2, "grouped": True})
    assert "── 막음" in grouped
    found = _call("findings", {"area": "claims", "severity": "block"})
    assert "claim-iss-mismatch" in found and "disc-pkce-no-s256" not in found
    assert "걸린 규칙이 없습니다" in _call("findings", {"area": "mcp", "severity": "hold"})
    assert "오류" in _call("findings", {"area": "nope"})
    assert "오류" in _call("findings", {"severity": "nope"})


def test_reports_after_loading_before():
    _call("load_bundle", {"path": str(BEFORE)})
    assert "issuer" in _call("discovery_report")
    jwks = _call("jwks_report")
    assert "legacy-1024" in jwks and "x5c 만료" in jwks
    tokens = _call("list_tokens")
    assert "id_token" in tokens and "access_token" in tokens and "만료" in tokens
    tok = _call("token_report", {"label": "id_token"})
    assert "decoded ≠ verified" in tok and "HS256" in tok
    claims = _call("claims_report", {"label": "id_token"})
    assert "claim-iss-mismatch" in claims
    sig = _call("signature_report", {"label": "id_token"})
    assert "hmac-cracked" in sig and "secret" in sig
    sig2 = _call("signature_report", {"label": "access_token"})
    assert "legacy-1024" in sig2 and "sig-key-rsa-small" in sig2
    ver = _call("verify_token", {"label": "id_token"})
    assert "거부" in ver
    crack = _call("crack_hmac", {"label": "id_token"})
    assert "secret" in crack
    assert "오류" in _call("crack_hmac", {"label": "access_token"})
    plan = _call("harden_plan")
    assert "자동 수정 가능" in plan and "사람이 정한다" in plan
    vplan = _call("verification_plan")
    assert "PyJWKSet" in vplan and "실행하지 않음" in vplan


def test_after_bundle_verifies_accepted():
    _call("load_bundle", {"path": str(AFTER)})
    assert "100/100" in _call("audit")
    ver = _call("verify_token", {"label": "id_token"})
    assert "수락" in ver and "✓ exp" in ver
    ver2 = _call("verify_token", {"label": "access_token"})
    assert "수락" in ver2 and "scope" in ver2
    assert "걸린 클레임 규칙이 없습니다" in _call("claims_report", {"label": "id_token"})
    assert "sig-verify-ok" in _call("signature_report", {"label": "access_token"})


def test_load_text_tools_and_set_expected():
    out = _call("load_discovery", {"text": T.json.dumps(T.CLEAN_DISCOVERY), "source_url": T.DISC_URL})
    assert "열었습니다" in out and "issuer" in out
    _call("load_jwks", {"text": T.json.dumps({"keys": T.clean_jwk_list()})})
    tok = T.encode({"alg": "RS256", "typ": "JWT", "kid": "k1"}, T.valid_id_payload(), T.sign_rs())
    _call("load_token", {"text": tok, "label": "id_token"})
    _call("load_protected_resource", {"text": T.json.dumps(T.CLEAN_PR)})
    exp_out = _call("set_expected", {"issuer": T.ISS, "audience": "client-1", "client_id": "client-1",
                                     "allowed_algs": "RS256,ES256", "now": T.NOW, "nonce": "n-1",
                                     "required_scopes": "profile", "resource": T.RESOURCE,
                                     "discovery_url": T.DISC_URL, "leeway_s": 60})
    assert "검증 기준" in exp_out and "client-1" in exp_out
    audit = _call("audit")
    assert "100/100" in audit
    ver = _call("verify_token", {"label": "id_token"})
    assert "수락" in ver


def test_set_expected_masks_hmac_secret_and_clear():
    out = _call("set_expected", {"hmac_secret": "super-secret-value", "issuer": T.ISS})
    assert "super-secret-value" not in out and "***" in out
    cleared = _call("set_expected", {"clear": True, "issuer": "https://x.example"})
    assert "https://x.example" in cleared


def test_write_fixed_in_memory(tmp_path):
    _call("load_bundle", {"path": str(BEFORE)})
    out_path = tmp_path / "fixed-discovery.json"
    out = _call("write_fixed", {"kind": "discovery", "out": str(out_path)})
    assert "새 파일" in out and "자동 수정" in out and "해결 15종" in out
    assert out_path.exists()
    again = _call("write_fixed", {"kind": "discovery", "out": str(out_path)})
    assert again.startswith("오류:")
    jw = tmp_path / "fixed-jwks.json"
    out2 = _call("write_fixed", {"kind": "jwks", "out": str(jw)})
    assert "해결 3종" in out2
    assert "오류" in _call("write_fixed", {"kind": "nope", "out": str(tmp_path / "x.json")})
    assert "오류" in _call("write_fixed", {"kind": "discovery", "out": str(tmp_path / "x.txt")})
    cmp_text = _call("compare_audits")
    assert "전:" in cmp_text or "이전 기준선" in cmp_text


def test_overview_catalog_explain():
    text = _call("overview")
    assert "oidc-guard" in text and "규칙" in text and "하지 않는 것" in text
    cat = _call("rule_catalog", {"area": "mcp"})
    assert "mcp-pr-resource-mismatch" in cat and "parse-empty" not in cat
    ex = _call("explain_rule", {"rule": "jwks-private-material"})
    assert "막음" in ex and "RFC 7517" in ex
    assert "오류" in _call("explain_rule", {"rule": "nope"})
    assert "오류" in _call("rule_catalog", {"area": "nope"})


def test_findings_after_cleanup_and_kind_errors():
    _call("load_bundle", {"path": str(BEFORE)})
    assert "오류" in _call("token_report", {"label": "nope"})
    assert "오류" in _call("load_token", {"text": "a.b.c", "label": "t", "kind": "weird"})
    _call("reset")
    assert _call("overview").startswith("oidc-guard")


def test_stdio_subprocess_matches_in_memory():
    _call("load_bundle", {"path": str(AFTER)})
    memory = _call("audit", {"limit": 3})

    async def scenario():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "oidc_guard.server"],
            env={**os.environ, "PYTHONPATH": str(T.ROOT)}, cwd=str(T.ROOT),
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = {t.name for t in (await session.list_tools()).tools}
                await session.call_tool("load_bundle", {"path": str(AFTER)})
                res = await session.call_tool("audit", {"limit": 3})
                ver = await session.call_tool("verify_token", {"label": "id_token"})
                return tools, _text(res), _text(ver)

    tools, remote, ver = asyncio.run(scenario())
    assert tools == EXPECTED_TOOLS
    assert remote == memory
    assert "수락" in ver


def test_stdio_env_dir_guard(tmp_path):
    async def scenario():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "oidc_guard.server"],
            env={**os.environ, "PYTHONPATH": str(T.ROOT), "OIDC_GUARD_DIR": str(tmp_path)},
            cwd=str(T.ROOT),
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                bad = await session.call_tool("load_bundle", {"path": str(BEFORE)})
                good = await session.call_tool("load_bundle", {"path": str(tmp_path)})
                return _text(bad), _text(good)

    bad, good = asyncio.run(scenario())
    assert "밖입니다" in bad
    assert "오류" not in good
