"""MCP 배선 — 열여덟 툴. 읽기 전용: 메일을 보내지 않고, 레코드를 바꾸지 않는다.

    python -m send_guard.server

    {"mcpServers": {"send-guard": {
      "command": "python", "args": ["-m", "send_guard.server"],
      "env": {"SEND_GUARD_DIR": "/path/to/workspace"}}}}

`SEND_GUARD_DIR` 를 주면 경로가 그 폴더 밖으로 나가지 않는다.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import address as A, alignment as AL, bundle as B, dkim as D, dmarc as DM
from . import lookalike as L, message as M, mx as X, report, rules, spf as S
from .dns import FixtureResolver, LiveResolver, load_records, normalize

mcp = MCPServer(
    name="send-guard",
    title="send-guard",
    version="0.1.0",
    instructions=(
        "메일을 보내기 전에 '이 메일이 도착하는지'를 레코드로 잽니다. open_bundle 로 "
        "domain.json+emails 폴더를 열고, release_gate 로 점수·판정(통과/주의/보류)을 봅니다. "
        "spf_report·dmarc_report·dkim_report·mx_report 는 도메인 쪽을, message_report·"
        "alignment_report 는 메일 한 통을, address_report·lookalike_report 는 주소와 변형 "
        "도메인을 봅니다. DKIM 서명은 검증하지 않고 공개키의 상태만 보며, 메일을 보내거나 "
        "레코드를 바꾸지 않습니다."
    ),
)

_STATE: dict[str, object] = {}


def safe(fn):
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, FileNotFoundError, KeyError, OSError, B.BundleError,
                M.MessageError, S.SpfError) as exc:
            return f"오류: {exc}"
    return inner


def _root() -> Path | None:
    root = os.environ.get("SEND_GUARD_DIR")
    return Path(root).expanduser().resolve() if root else None


def _resolve(path: str) -> Path:
    root = _root()
    candidate = Path(path).expanduser()
    if root and not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if root:
        try:
            resolved.relative_to(root)
        except ValueError:
            raise ValueError(f"{path} 는 SEND_GUARD_DIR 밖입니다")
    if not resolved.exists():
        raise FileNotFoundError(str(resolved))
    return resolved


def _audit() -> B.Audit:
    audit = _STATE.get("audit")
    if audit is None:
        raise ValueError("먼저 open_bundle 로 대상을 여세요")
    return audit  # type: ignore[return-value]


def _resolver():
    audit = _audit()
    return audit.resolver or FixtureResolver(audit.bundle.records)


@mcp.tool()
@safe
def open_bundle(path: str, live: bool = False) -> str:
    """domain.json + emails 폴더를 연다. live=true 면 실제 DNS 로 읽는다(저장 레코드 대신)."""
    target = _resolve(path)
    loaded = B.load(target)
    resolver = LiveResolver() if live else loaded.resolver("fixture")
    audit = B.audit(loaded, resolver)
    _STATE.update({"bundle": loaded, "audit": audit, "path": str(target)})
    counts = audit.counts()
    return "\n".join([
        f"열었습니다: {target}",
        f"도메인 {loaded.domain} · 메일 {len(loaded.messages)}통 · 레코드 {len(loaded.records)}개",
        f"점수 {audit.score}/100 · 판정 {audit.verdict} "
        f"(막음 {counts['block']} · 주의 {counts['warn']} · 참고 {counts['info']})",
    ])


@mcp.tool()
@safe
def release_gate(limit: int = 10) -> str:
    """점수·판정·막음/주의 요약. 판정: 통과 / 주의 / 보류."""
    return report.render_summary(_audit(), limit=limit)


@mcp.tool()
@safe
def list_messages() -> str:
    """묶음 안의 메일 목록 — 점수·판정 한 줄씩."""
    audit = _audit()
    if not audit.messages:
        return "메일이 없습니다"
    lines = []
    for name in audit.messages:
        part = audit.parts[f"message:{name}"]
        counts = rules.counts(part.findings)
        lines.append(f"{name} — {rules.score(part.findings)}/100 · "
                     f"{rules.verdict(part.findings)} (막음 {counts['block']} · 주의 {counts['warn']})")
    return "\n".join(lines)


@mcp.tool()
@safe
def spf_report(domain: str = "", ip: str = "") -> str:
    """SPF — 레코드, include 사슬, 조회 예산(10/2), 이 IP 의 판정."""
    target = normalize(domain) if domain else _audit().bundle.domain
    result = S.audit(target, _resolver(), sender_ip=ip)
    lines = [f"# SPF {target} — {S.summary(result)}"]
    if result.facts.get("include_trace"):
        lines.extend(result.facts["include_trace"])
    if result.facts.get("eval"):
        facts = result.facts["eval"]
        lines.append(f"판정 {facts['ip']} → {facts['result']} ({facts['term'] or '기본값'})")
    lines.append(report.render_findings(result.findings, limit=20) or "걸린 것이 없습니다")
    return "\n".join(lines)


@mcp.tool()
@safe
def dmarc_report(domain: str = "") -> str:
    """DMARC — 정책(p·sp·pct), 보고 주소, 하위 도메인 상속."""
    target = normalize(domain) if domain else _audit().bundle.domain
    result = DM.audit(target, _resolver())
    return "\n".join([
        f"# DMARC {target} — {DM.summary(result)}",
        report.render_findings(result.findings, limit=20) or "걸린 것이 없습니다",
    ])


@mcp.tool()
@safe
def dkim_report(domain: str = "", selectors: str = "") -> str:
    """DKIM — 셀렉터·키 종류/비트·폐기·테스트 플래그, 메일 서명 헤더."""
    target = normalize(domain) if domain else _audit().bundle.domain
    chosen = [item.strip() for item in selectors.split(",") if item.strip()] or None
    audit = _STATE.get("audit")
    signatures = []
    if isinstance(audit, B.Audit):
        for message in audit.messages.values():
            signatures.extend(D.parse_signature(raw) for raw in message.signatures())
    result = D.audit(target, _resolver(), chosen, signatures)
    return "\n".join([
        f"# DKIM {target} — {D.summary(result)}",
        report.render_findings(result.findings, limit=20) or "걸린 것이 없습니다",
    ])


@mcp.tool()
@safe
def mx_report(domain: str = "") -> str:
    """MX — null MX, CNAME, 주소 없는 호스트, 백업 여부."""
    target = normalize(domain) if domain else _audit().bundle.domain
    result = X.audit(target, _resolver())
    return "\n".join([
        f"# MX {target} — {X.summary(result)}",
        report.render_findings(result.findings, limit=20) or "걸린 것이 없습니다",
    ])


@mcp.tool()
@safe
def message_report(name: str = "") -> str:
    """메일 한 통 — 헤더·MIME·링크·첨부·대량 발송 요건."""
    audit = _audit()
    if not audit.messages:
        return "메일이 없습니다"
    target = name or next(iter(audit.messages))
    return report.render_message(audit, target)


@mcp.tool()
@safe
def alignment_report(name: str = "") -> str:
    """정렬 — From · 반송 · DKIM d= 가 같은 조직인가."""
    audit = _audit()
    if not audit.messages:
        return "메일이 없습니다"
    target = name or next(iter(audit.messages))
    part = audit.parts.get(f"alignment:{target}")
    if part is None:
        return f"정렬 검사가 없습니다: {target}"
    return "\n".join([
        f"# 정렬 {target} — " + ", ".join(f"{key}={value}" for key, value in part.facts.items()
                                          if not isinstance(value, list)),
        report.render_findings(part.findings, limit=20) or "정렬이 서 있습니다",
    ])


@mcp.tool()
@safe
def address_report(address: str) -> str:
    """주소 — 문법·길이·역할·일회용·오타."""
    result = A.audit(address, _resolver())
    return report.render_findings(result.findings, limit=20) or f"{address} — 걸린 것이 없습니다"


@mcp.tool()
@safe
def lookalike_report(domain: str = "", fuzzers: str = "", max_probe: int = 40) -> str:
    """변형 도메인 — 등록됐고 DMARC 로 막지 못하는 사칭 도메인."""
    audit = _audit()
    target = normalize(domain) if domain else audit.bundle.domain
    chosen = [item.strip() for item in fuzzers.split(",") if item.strip()] or None
    result = L.audit(target, _resolver(), fuzzers=chosen, max_probe=max(1, min(max_probe, 200)))
    return "\n".join([
        f"# 변형 도메인 {target} — {L.summary(result)}",
        report.render_findings(result.findings, limit=20) or "걸린 것이 없습니다",
    ])


@mcp.tool()
@safe
def find_problems(severity: str = "", area: str = "", limit: int = 30) -> str:
    """막음/주의/참고로 거르기 — area: spf·dmarc·dkim·mx·message·alignment·address·lookalike."""
    findings = [finding for finding in _audit().findings()
                if (not severity or rules.severity_of(finding.rule) == severity)
                and (not area or finding.area == area)]
    if not findings:
        return "조건에 맞는 걸린 것이 없습니다"
    return report.render_findings(findings, limit=max(1, min(limit, 200)))


@mcp.tool()
@safe
def compare_bundles(before: str, after: str, live: bool = False) -> str:
    """두 묶음(전/후) — 해결·남음·새로 생김."""
    first, second = B.load(_resolve(before)), B.load(_resolve(after))
    diff = B.compare(
        B.audit(first, LiveResolver() if live else first.resolver("fixture")),
        B.audit(second, LiveResolver() if live else second.resolver("fixture")),
    )
    return report.render_compare(diff)


@mcp.tool()
@safe
def check_address(address: str) -> str:
    """받는 주소 하나 — 형식·역할·일회용·오타만 본다(메일함 존재는 모른다)."""
    problems = A.check(address)
    if not problems:
        return f"{address} — 걸린 것이 없습니다"
    return "\n".join(f"· [{rule}] {message}" for rule, message in problems)


@mcp.tool()
@safe
def record_lookup(name: str, type: str = "TXT", live: bool = True) -> str:
    """레코드 그대로 읽기(기본 실제 DNS). TXT·MX·A·AAAA·CNAME."""
    resolver = LiveResolver() if live else _resolver()
    rr = type.upper()
    if rr == "TXT":
        values = resolver.txt(name)
    elif rr == "MX":
        values = [str(host) for host in resolver.mx(name)]
    elif rr == "A":
        values = resolver.a(name)
    elif rr == "AAAA":
        values = resolver.aaaa(name)
    elif rr == "CNAME":
        values = [resolver.cname(name) or "(없음)"]
    else:
        return f"지원하지 않는 타입입니다: {type}"
    return "\n".join([f"{name} {rr} — {len(values)}개"] + [f"  {value}" for value in values])


@mcp.tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 목록 — 영역별."""
    return report.render_rules(area)


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나의 뜻·이유·고치는 법·괜찮을 때."""
    return report.render_rule(rule)


@mcp.tool()
@safe
def overview() -> str:
    """대상 요약과 이 도구가 모르는 것."""
    audit = _STATE.get("audit")
    return report.render_overview(audit if isinstance(audit, B.Audit) else None)


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
