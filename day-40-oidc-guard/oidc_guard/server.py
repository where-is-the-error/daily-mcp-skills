"""MCP 배선 — 스물네 개 툴. OIDC discovery·JWKS·JWT 한 묶음을 읽고 믿기 전에 잰다.

    python -m oidc_guard.server

    {"mcpServers": {"oidc-guard": {
      "command": "python", "args": ["-m", "oidc_guard.server"],
      "env": {"OIDC_GUARD_DIR": "/path/to/oidc-bundle"}}}}

`OIDC_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않는다.
네트워크를 쓰지 않고, 원본은 건드리지 않으며, 새 파일만 쓴다 — 이미 있는 파일은 덮어쓰지 않는다.
"""

from __future__ import annotations

import copy
import functools
import json
import os
from pathlib import Path

from . import audit as audit_mod
from . import fix as fix_mod
from . import model as M
from . import report
from . import rules as rules_mod
from . import verify as V

try:
    from mcp.server.mcpserver import MCPServer
except Exception as exc:  # pragma: no cover
    raise SystemExit("mcp 패키지가 필요합니다: pip install 'mcp>=2.3,<3'") from exc

TOOL_COUNT = 24

mcp = MCPServer(
    name="oidc-guard",
    title="oidc-guard",
    version="0.1.0",
    instructions=(
        "OIDC discovery 문서 · JWKS · JWT 를 믿기 전에 읽고 잽니다. 네트워크를 쓰지 않고 아무것도 실행하지 않습니다. "
        "load_bundle(폴더) 또는 load_discovery·load_jwks·load_token·load_protected_resource 로 묶음을 모으고, "
        "set_expected 로 기대한 issuer·audience·client_id·허용 alg·leeway·now 를 줍니다. "
        "token_report 는 토큰을 검증 없이 읽고(decoded ≠ verified), verify_token 은 서명과 클레임을 판정합니다. "
        "jwks_report·discovery_report 로 키와 발급자 문서를 보고, audit 으로 점수·판정(통과/주의/보류)과 "
        "걸린 규칙 180종을, findings 로 영역·심각도별 목록을 봅니다. "
        "harden_plan 은 자동/사람 몫을 나누고, write_fixed 는 discovery·JWKS 자동 수정본을 새 파일에 쓰고 "
        "다시 읽어 채점하며 compare_audits 로 전/후를 비교합니다. verification_plan 은 실제 IdP 로 확인할 순서를 만듭니다. "
        "토큰의 `iss` 를 기준으로 삼지 않고, 확인하지 못한 것은 '확인(hold)' 으로 남겨 통과로 바꾸지 않습니다."
    ),
)

_BUNDLE = M.Bundle()
_STATE: dict = {"last": None, "baseline": None}


def safe(fn):
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, FileNotFoundError, FileExistsError, KeyError, OSError,
                json.JSONDecodeError) as exc:
            return f"오류: {exc}"
    return inner


def _root() -> Path | None:
    root = os.environ.get("OIDC_GUARD_DIR")
    return Path(root).expanduser().resolve() if root else None


def _inside(path: str | Path) -> Path:
    root = _root()
    candidate = Path(path).expanduser()
    if root and not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if root:
        try:
            resolved.relative_to(root)
        except ValueError:
            raise ValueError(f"{path} 는 OIDC_GUARD_DIR 밖입니다")
    return resolved


def _write_target(path: str) -> Path:
    resolved = _inside(path)
    if resolved.exists() and resolved.is_dir():
        raise ValueError(f"{path} 는 폴더입니다")
    if resolved.suffix.lower() not in fix_mod.ALLOWED_SUFFIXES:
        raise ValueError("출력은 .json 으로 주세요")
    return resolved


def _need_something() -> None:
    if not _BUNDLE.has_anything():
        raise ValueError("먼저 무언가 불러오세요 (load_bundle · load_discovery · load_jwks · load_token)")


def _need_token(label: str) -> M.TokenEntry:
    if not _BUNDLE.tokens:
        raise ValueError("불러온 토큰이 없습니다 — load_token 으로 넣으세요")
    return _BUNDLE.token(label)


def _opened(label: str) -> str:
    result = audit_mod.audit_bundle(_BUNDLE)
    _STATE["baseline"] = _STATE.get("last")
    _STATE["last"] = result
    lines = [f"열었습니다 — {label}", report.header(_BUNDLE), result.summary_line(), ""]
    lines.extend(report.finding_lines(result, limit=3))
    return "\n".join(lines)


@mcp.tool()
@safe
def reset() -> str:
    """불러온 discovery·JWKS·토큰·검증 기준을 전부 지운다."""
    global _BUNDLE
    _BUNDLE = M.Bundle()
    _STATE["last"] = None
    _STATE["baseline"] = None
    return "초기화했습니다 — discovery 0 · JWKS 0 · 토큰 0"


@mcp.tool()
@safe
def load_bundle(path: str) -> str:
    """폴더 하나를 묶음으로 읽는다 — expected.json · discovery(issuer 가 있는 JSON) · JWKS(keys) · *.jwt · protected-resource."""
    resolved = _inside(path)
    if not resolved.is_dir():
        raise ValueError(f"{path} 는 폴더가 아닙니다 — load_discovery·load_jwks·load_token 을 쓰세요")
    global _BUNDLE
    _BUNDLE = M.Bundle()
    M.load_bundle_dir(_BUNDLE, resolved)
    return _opened(f"묶음 {resolved}")


@mcp.tool()
@safe
def load_discovery(text: str, source_url: str = "") -> str:
    """OIDC discovery 문서 JSON 텍스트를 읽는다. source_url 을 주면 문서 issuer 가 그 URL 에서 뺀 값과 같은지 본다."""
    M.add_discovery_text(_BUNDLE, text, source_url or None)
    return _opened(f"discovery {source_url}".strip())


@mcp.tool()
@safe
def load_jwks(text: str, source_url: str = "") -> str:
    """JWKS(JSON Web Key Set) JSON 텍스트를 읽는다 — 키 비트 수·곡선·개인키 재료·x5c 까지."""
    M.add_jwks_text(_BUNDLE, text, source_url or None)
    return _opened(f"JWKS {source_url}".strip())


@mcp.tool()
@safe
def load_token(text: str, label: str = "", kind: str = "auto") -> str:
    """JWT 텍스트를 읽는다 (검증하지 않는다). kind: auto · id_token · access_token · token."""
    entry = M.add_token_text(_BUNDLE, text, label=label, kind=kind)
    return _opened(f"토큰 {entry.label} ({entry.kind})")


@mcp.tool()
@safe
def load_protected_resource(text: str) -> str:
    """RFC 9728 보호 리소스 메타데이터(/.well-known/oauth-protected-resource) JSON 을 읽는다."""
    M.add_protected_resource_text(_BUNDLE, text)
    return _opened("보호 리소스 메타데이터")


@mcp.tool()
@safe
def set_expected(
    issuer: str = "", audience: str = "", client_id: str = "", allowed_algs: str = "",
    leeway_s: int = -1, max_lifetime_s: int = -1, now: int = -1, nonce: str = "",
    max_age_s: int = -1, required_scopes: str = "", resource: str = "",
    discovery_url: str = "", hmac_secret: str = "", clear: bool = False,
) -> str:
    """검증 기준을 정한다 — 기대 issuer · audience(쉼표 구분) · client_id · 허용 alg(쉼표) · leeway_s · max_lifetime_s ·
    now(고정 시각) · nonce · max_age_s · required_scopes(쉼표) · resource(MCP endpoint) · discovery_url · hmac_secret(HS*).
    비운 인자는 그대로 둔다. clear=True 면 전부 지우고 새로 쓴다. hmac_secret 은 출력하지 않는다."""
    exp = M.Expected() if clear else _BUNDLE.expected
    if issuer:
        exp.issuer = issuer
    if audience:
        exp.audiences = [x.strip() for x in audience.split(",") if x.strip()]
    if client_id:
        exp.client_id = client_id
    if allowed_algs:
        exp.allowed_algs = [x.strip() for x in allowed_algs.split(",") if x.strip()]
    if leeway_s != -1:
        exp.leeway_s = leeway_s
    if max_lifetime_s != -1:
        exp.max_lifetime_s = max_lifetime_s
    if now != -1:
        exp.now = now
    if nonce:
        exp.nonce = nonce
    if max_age_s != -1:
        exp.max_age_s = max_age_s
    if required_scopes:
        exp.required_scopes = [x.strip() for x in required_scopes.split(",") if x.strip()]
    if resource:
        exp.resource = resource
    if discovery_url:
        exp.discovery_url = discovery_url
        if _BUNDLE.discovery is not None:
            _BUNDLE.discovery.source_url = discovery_url
    if hmac_secret:
        exp.hmac_secret = hmac_secret
    _BUNDLE.expected = exp
    shown = exp.to_dict()
    shown["audience"] = exp.audiences
    shown["now_iso"] = V.iso(exp.now) if exp.now is not None else "(지금 시각)"
    return "검증 기준:\n" + json.dumps(shown, ensure_ascii=False, indent=2)


@mcp.tool()
@safe
def discovery_report() -> str:
    """읽은 discovery 문서 — issuer·endpoint·PKCE·response_types·grant_types·서명 alg 목록."""
    _need_something()
    return report.discovery_report_text(_BUNDLE)


@mcp.tool()
@safe
def jwks_report() -> str:
    """JWKS 키 목록 — kid·kty·alg·use·비트 수·곡선·개인키 재료·x5c 만료."""
    _need_something()
    if _BUNDLE.jwks is None:
        raise ValueError("불러온 JWKS 가 없습니다 — load_jwks 로 넣으세요")
    return report.jwks_report_text(_BUNDLE)


@mcp.tool()
@safe
def list_tokens() -> str:
    """불러온 토큰 목록 — 라벨·종류·alg·만료 상태 (검증 없음)."""
    if not _BUNDLE.tokens:
        raise ValueError("불러온 토큰이 없습니다 — load_token 으로 넣으세요")
    now = _BUNDLE.expected.resolved_now()
    lines = []
    for entry in _BUNDLE.tokens:
        alg = entry.header().get("alg")
        lines.append(f"{entry.label} · {entry.kind} · alg={alg} · {report.token_expiry_text(entry, now)}")
    return "\n".join(lines)


@mcp.tool()
@safe
def token_report(label: str = "") -> str:
    """토큰을 검증 없이 읽는다 — 헤더·페이로드 JSON, 표준 클레임, 시각(UTC), 흔적. decoded ≠ verified."""
    entry = _need_token(label)
    return report.token_decode_text(entry)


@mcp.tool()
@safe
def claims_report(label: str = "") -> str:
    """클레임 판정 — exp·nbf·iat·iss·sub·aud·azp·nonce·scope·email 에서 걸린 규칙."""
    entry = _need_token(label)
    result = audit_mod.audit_bundle(_BUNDLE)
    items = [f for f in result.by_severity()
             if f.where == entry.label and rules_mod.RULES[f.rule].area == "claims"]
    items += [f for f in result.by_severity()
              if f.where == entry.label and f.rule == "policy-required-scope-missing"]
    lines = [f"클레임 — {entry.label} ({entry.kind}) · 기준 시각 {V.iso(_BUNDLE.expected.resolved_now())}"]
    lines.append(report.token_expiry_text(entry, _BUNDLE.expected.resolved_now()))
    lines.extend(report.finding_line(f) for f in items) if items else lines.append("  걸린 클레임 규칙이 없습니다")
    return "\n".join(lines)


@mcp.tool()
@safe
def signature_report(label: str = "") -> str:
    """서명 확인 — 어떤 키로 확인했는지, 실패 이유, 키 강도(RSA 비트·곡선·용도)와 걸린 규칙."""
    entry = _need_token(label)
    res = V.verify_token(_BUNDLE, entry)
    result = audit_mod.audit_bundle(_BUNDLE)
    items = [f for f in result.by_severity()
             if f.where == entry.label and rules_mod.RULES[f.rule].area == "signature"]
    lines = [f"서명 — {entry.label} · alg={entry.header().get('alg')!r} · kid={entry.header().get('kid')!r}"]
    sig = res.signature
    lines.append(f"  상태: {sig.status} — {sig.detail}" if sig else "  상태: 확인하지 않음")
    if sig and sig.key is not None:
        lines.append(f"  키: {sig.key.summary()}")
    if items:
        lines.extend(report.finding_line(f) for f in items)
    else:
        lines.append("  걸린 서명 규칙이 없습니다")
    return "\n".join(lines)


@mcp.tool()
@safe
def verify_token(label: str = "") -> str:
    """서명 + 클레임을 판정한다 — 수락/거부와 검사별 통과 여부 (PyJWT 와 같은 exp·nbf·iat·iss·aud 규칙)."""
    entry = _need_token(label)
    if _BUNDLE.expected.is_empty():
        return "검증 기준이 없습니다 (policy-expected-missing) — set_expected 로 issuer·audience 를 주세요.\n" \
               + report.verify_text(_BUNDLE, entry)
    return report.verify_text(_BUNDLE, entry)


@mcp.tool()
@safe
def crack_hmac(label: str = "") -> str:
    """HS* 토큰의 비밀키를 기본 단어장으로 오프라인 대조한다 (약한 비밀 탐지 — 크래킹 도구가 아님)."""
    entry = _need_token(label)
    alg = str(entry.header().get("alg", ""))
    if alg not in ("HS256", "HS384", "HS512"):
        raise ValueError(f"HS* 토큰이 아닙니다: alg={alg!r}")
    parsed = entry.parsed
    word = V.crack_hmac(alg, parsed.signing_input or b"", parsed.signature or b"",
                        _BUNDLE.normalized_wordlist())
    if word is not None:
        return f"⚠ 비밀키가 단어장에서 나왔습니다: {word!r} — 누구나 토큰을 서명할 수 있습니다. 즉시 교체하세요"
    return f"기본 단어장 {len(_BUNDLE.normalized_wordlist())}개에서 나오지 않았습니다 — 강한 비밀이라는 뜻은 아닙니다 (32바이트+ 무작위인지 확인)"


@mcp.tool()
@safe
def audit(limit: int = 25, grouped: bool = False) -> str:
    """전체 측정 — 점수·판정(통과/주의/보류)·걸린 규칙. baseline 을 갱신하고 last 로 남긴다."""
    _need_something()
    result = audit_mod.audit_bundle(_BUNDLE)
    _STATE["baseline"] = _STATE.get("last")
    _STATE["last"] = result
    return report.audit_text(_BUNDLE, result, limit=limit, grouped=grouped)


@mcp.tool()
@safe
def findings(area: str = "", severity: str = "", limit: int = 40) -> str:
    """걸린 규칙 목록 — area(parse·header·claims·signature·jwks·discovery·mcp·policy) · severity(block·hold·warn·note)."""
    _need_something()
    if area and area not in rules_mod.AREA_ORDER:
        raise ValueError(f"그런 영역이 없습니다: {area} — {', '.join(rules_mod.AREA_ORDER)}")
    if severity and severity not in ("block", "hold", "warn", "note"):
        raise ValueError("severity 는 block · hold · warn · note 중 하나")
    result = audit_mod.audit_bundle(_BUNDLE)
    items = result.by_severity()
    if area:
        items = [f for f in items if rules_mod.RULES[f.rule].area == area]
    if severity:
        items = [f for f in items if f.severity == severity]
    if not items:
        return "걸린 규칙이 없습니다"
    lines = [report.finding_line(f) for f in items[:limit]]
    if len(items) > limit:
        lines.append(f"… 외 {len(items) - limit}건")
    return "\n".join(lines)


@mcp.tool()
@safe
def harden_plan() -> str:
    """고치기 계획 — 자동으로 고칠 수 있는 것(discovery·JWKS)과 사람이 정해야 하는 것."""
    _need_something()
    result = audit_mod.audit_bundle(_BUNDLE)
    return report.harden_plan_text(fix_mod.harden_plan(_BUNDLE, result))


@mcp.tool()
@safe
def write_fixed(kind: str, out: str, overwrite: bool = False) -> str:
    """자동 수정본을 **새 파일**로 쓰고 다시 읽어 채점한다 (원본 불변 · 있는 파일 거부).
    kind: discovery · jwks. out: 새 .json 경로."""
    _need_something()
    if kind not in ("discovery", "jwks"):
        raise ValueError("kind 는 discovery 또는 jwks")
    text = _BUNDLE.files.get(kind)
    if text is None:
        raise ValueError(f"불러온 {kind} 문서가 없습니다")
    target = _write_target(out)
    outcome = fix_mod.write_fixed(text, target, kind=kind, overwrite=overwrite)
    before = audit_mod.audit_bundle(_BUNDLE)
    after_bundle = copy.deepcopy(_BUNDLE)
    if kind == "discovery":
        M.add_discovery_text(after_bundle, outcome["text"], _BUNDLE.discovery_source)
    else:
        M.add_jwks_text(after_bundle, outcome["text"])
    after = audit_mod.audit_bundle(after_bundle)
    _STATE["baseline"] = before
    _STATE["last"] = after
    lines = [f"새 파일: {outcome['path']}",
             f"자동 수정 {len(outcome['changes'])}개" + (":" if outcome["changes"] else "")]
    lines.extend(f"  - {c}" for c in outcome["changes"])
    if outcome["skipped"]:
        lines.append("건너뜀(사람 몫): " + "; ".join(outcome["skipped"][:6]))
    lines.append(report.compare_text(before, after))
    if after.findings:
        lines.extend(report.finding_lines(after, limit=12))
    lines.append("한계: " + " · ".join(report.LIMITATIONS[:3]))
    return "\n".join(lines)


@mcp.tool()
@safe
def compare_audits() -> str:
    """이전 기준선과 마지막 audit 을 비교 — 해결·새로 생김·남음."""
    _need_something()
    if _STATE.get("last") is None:
        _STATE["last"] = audit_mod.audit_bundle(_BUNDLE)
    if _STATE.get("baseline") is None:
        return "이전 기준선이 없습니다 — 첫 audit 입니다. " + _STATE["last"].summary_line()
    return report.compare_text(_STATE["baseline"], _STATE["last"])


@mcp.tool()
@safe
def verification_plan() -> str:
    """실제 IdP·검증기로 확인할 순서 (이 도구는 실행하지 않음)."""
    _need_something()
    return report.verification_text(fix_mod.verification_plan(_BUNDLE))


@mcp.tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 목록과 개수. area: parse·header·claims·signature·jwks·discovery·mcp·policy."""
    if area and area not in rules_mod.AREA_ORDER:
        raise ValueError(f"그런 영역이 없습니다: {area} — {', '.join(rules_mod.AREA_ORDER)}")
    return report.catalog_text(area or None)


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나의 제목·심각도·할 일·근거."""
    if rule not in rules_mod.RULES:
        raise ValueError(f"그런 규칙이 없습니다: {rule}")
    return report.explain_text(rule)


@mcp.tool()
@safe
def overview() -> str:
    """이 서버가 무엇을 하고 무엇을 하지 않는지 (불러온 묶음이 있으면 요약도)."""
    text = report.overview_text(TOOL_COUNT)
    if _BUNDLE.has_anything():
        result = audit_mod.audit_bundle(_BUNDLE)
        text += "\n\n" + report.header(_BUNDLE) + "\n" + result.summary_line()
    return text


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
