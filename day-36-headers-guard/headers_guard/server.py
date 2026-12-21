"""MCP 배선 — 스물한 개 툴. 헤더 파일은 읽고, 고친 결과는 새 파일로 쓴다.

    python -m headers_guard.server

    {"mcpServers": {"headers-guard": {
      "command": "python", "args": ["-m", "headers_guard.server"],
      "env": {"HEADERS_GUARD_DIR": "/path/to/headers"}}}}

`HEADERS_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않는다.
"""

from __future__ import annotations

import functools
import json
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import audit as audit_mod
from . import fix as fix_mod
from . import report
from . import rules as rules_mod

try:
    from mcp.server.mcpserver import MCPServer
except Exception as exc:  # pragma: no cover - only when mcp is missing
    raise SystemExit("mcp 패키지가 필요합니다: pip install 'mcp>=2.3,<3'") from exc

TOOL_COUNT = 21

mcp = MCPServer(
    name="headers-guard",
    title="headers-guard",
    version="0.1.0",
    instructions=(
        "HTTP 응답 헤더 한 벌을 배포 전에 읽고, 브라우저가 실제로 적용할 유효 정책을 계산합니다. "
        "open_headers(파일) · open_headers_text(문자열) · fetch_url(공개 URL) 로 열고 "
        "host·scheme·origin 맥락을 줄 수 있습니다. audit_headers 로 점수·판정(통과/주의/보류)과 걸린 규칙을 보고, "
        "csp_report·csp_effective·hsts_report·cookie_report·frame_report·browser_report·cors_report·"
        "disclosure_report·header_detail 로 영역별 측정을 봅니다. set_context 로 맥락을 바꿔 다시 잽니다. "
        "fix_plan 은 자동으로 고칠 것과 사람이 판단할 것을 나누고, write_fixed_headers 는 안전한 보정만 새 파일에 "
        "쓰고 다시 재며(원본 덮어쓰기 거부, CSP 는 사람이 준 값만) 전/후를 비교합니다. compare_headers 로 두 헤더를 "
        "같은 잣대로 비교합니다. Set-Cookie 값은 읽지도 출력하지도 않습니다. 판정하지 못한 것은 통과로 바꾸지 않습니다."
    ),
)


@dataclass
class Session:
    audit: audit_mod.Audit
    host: str | None = None
    scheme: str | None = None
    origin: str | None = None
    now: datetime | None = None


_STATE: dict[str, Session] = {}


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
    root = os.environ.get("HEADERS_GUARD_DIR")
    return Path(root).expanduser().resolve() if root else None


def _inside(path: Path) -> Path:
    root = _root()
    candidate = path.expanduser()
    if root and not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if root:
        try:
            resolved.relative_to(root)
        except ValueError:
            raise ValueError(f"{path} 는 HEADERS_GUARD_DIR 밖입니다")
    return resolved


def _resolve_read(path: str) -> Path:
    resolved = _inside(Path(path))
    if not resolved.exists():
        raise FileNotFoundError(str(resolved))
    if resolved.is_dir():
        raise ValueError(f"{path} 는 폴더입니다 — 파일을 주세요")
    return resolved


def _resolve_write(path: str) -> Path:
    resolved = _inside(Path(path))
    if resolved.exists() and resolved.is_dir():
        raise ValueError(f"{path} 는 폴더입니다")
    if resolved.suffix.lower() not in fix_mod.ALLOWED_SUFFIXES:
        raise ValueError("출력은 .txt · .headers · .http · .hdr · .json 으로 주세요")
    return resolved


def _session(name: str) -> Session:
    if name not in _STATE:
        raise ValueError("먼저 open_headers · open_headers_text · fetch_url 로 엽니다")
    return _STATE[name]


def _opened(audit: audit_mod.Audit, session: str) -> str:
    lines = [f"열었습니다 — {audit.name}", report.header(audit), report.summary(audit), ""]
    if audit.findings:
        lines.append(report.findings(audit, limit=4))
    else:
        lines.append("걸린 규칙이 없습니다.")
    return "\n".join(lines)


def _store(audit: audit_mod.Audit, session: str) -> Session:
    sess = Session(audit=audit, host=audit.context.host, scheme=audit.context.scheme,
                   origin=audit.context.origin, now=audit.context.now)
    _STATE[session] = sess
    return sess


def _reaudit(sess: Session) -> Session:
    audit = audit_mod.audit_text(sess.audit.raw, name=sess.audit.name, host=sess.host,
                                 scheme=sess.scheme, origin=sess.origin, now=sess.now)
    audit.source_path = sess.audit.source_path
    audit.source_url = sess.audit.source_url
    audit.http_status = sess.audit.http_status
    audit.redirects = sess.audit.redirects
    return Session(audit=audit, host=sess.host, scheme=sess.scheme, origin=sess.origin, now=sess.now)


@mcp.tool()
@safe
def open_headers(path: str, host: str = "", scheme: str = "", origin: str = "", now: str = "",
                 session: str = "default") -> str:
    """헤더 파일(.txt·.headers·.http·.json)을 연다 — 점수·판정 요약과 걸린 규칙. host·scheme·origin·now 맥락."""
    resolved = _resolve_read(path)
    audit = audit_mod.audit_file(resolved, host=host or None, scheme=scheme or None,
                                 origin=origin or None, now=now or None)
    _store(audit, session)
    return _opened(audit, session)


@mcp.tool()
@safe
def open_headers_text(text: str, host: str = "", scheme: str = "", origin: str = "", now: str = "",
                      session: str = "default") -> str:
    """원시 헤더 텍스트 또는 JSON 문자열을 파일 없이 연다."""
    audit = audit_mod.audit_text(text, name="(텍스트)", host=host or None, scheme=scheme or None,
                                 origin=origin or None, now=now or None)
    _store(audit, session)
    return _opened(audit, session)


@mcp.tool()
@safe
def fetch_url(url: str, origin: str = "", now: str = "", allow_private: bool = False,
              session: str = "default") -> str:
    """공개 URL 을 GET 으로 한 번 받아 최종 응답 헤더를 잰다(본문은 읽지 않음, 사설망 기본 차단)."""
    audit = audit_mod.fetch_headers(url, allow_private=allow_private, origin=origin or None,
                                    now=now or None)
    _store(audit, session)
    return _opened(audit, session)


@mcp.tool()
@safe
def set_context(host: str = "", scheme: str = "", origin: str = "", now: str = "",
                session: str = "default") -> str:
    """검사 맥락을 바꿔 다시 잰다. 빈 값은 유지, '-' 는 지우기, now='now' 는 지금 시각."""
    sess = _session(session)
    host_v = sess.host if host == "" else (None if host == "-" else host)
    scheme_v = sess.scheme if scheme == "" else (None if scheme == "-" else scheme)
    origin_v = sess.origin if origin == "" else (None if origin == "-" else origin)
    now_v = sess.now if now == "" else (None if now == "now" else audit_mod.parse_when(now))
    updated = _reaudit(Session(audit=sess.audit, host=host_v, scheme=scheme_v, origin=origin_v, now=now_v))
    _STATE[session] = updated
    a = updated.audit
    return "\n".join([report.header(a), report.summary(a), "", report.group_table(a)])


@mcp.tool()
@safe
def headers_report(session: str = "default") -> str:
    """연 헤더의 요약 — 점수·판정·영역별 개수·먼저 고칠 것."""
    a = _session(session).audit
    lines = [report.header(a), report.summary(a), "", report.group_table(a), ""]
    if a.findings:
        lines.append("먼저 고칠 것:")
        lines.append(report.first_advice(a))
    else:
        lines.append("걸린 규칙이 없습니다.")
    return "\n".join(lines)


@mcp.tool()
@safe
def audit_headers(limit: int = 6, session: str = "default") -> str:
    """점수·판정과 걸린 규칙(측정값·할 일), 그리고 한계."""
    a = _session(session).audit
    return "\n".join([report.summary(a), "", report.findings(a, limit=limit), "",
                      report.LIMITS])


@mcp.tool()
@safe
def csp_report(session: str = "default") -> str:
    """CSP 정책·지시어·유효 지시어(폴백 포함)와 결론."""
    return report.csp_text(_session(session).audit)


@mcp.tool()
@safe
def csp_effective(directive: str = "script-src", session: str = "default") -> str:
    """지시어 하나가 각 정책에서 실제로 무엇으로 적용되는지(폴백·교집합)."""
    return report.csp_effective_text(_session(session).audit, directive)


@mcp.tool()
@safe
def hsts_report(session: str = "default") -> str:
    """HSTS — max-age·includeSubDomains·preload·중복."""
    return report.hsts_text(_session(session).audit)


@mcp.tool()
@safe
def cookie_report(session: str = "default") -> str:
    """Set-Cookie 속성과 걸린 쿠키 규칙 (값은 길이만)."""
    a = _session(session).audit
    lines = [report.cookie_text(a)]
    if a.by_group("cookie"):
        lines += ["", report.findings(a, groups=["cookie"], limit=8)]
    return "\n".join(lines)


@mcp.tool()
@safe
def frame_report(session: str = "default") -> str:
    """X-Frame-Options 와 CSP frame-ancestors 를 나란히."""
    return report.frame_text(_session(session).audit)


@mcp.tool()
@safe
def browser_report(session: str = "default") -> str:
    """MIME·Referrer-Policy·Permissions-Policy·COOP/COEP/CORP."""
    a = _session(session).audit
    lines = [report.browser_text(a)]
    group_findings = [f for f in a.findings if f.group in ("mime", "referrer", "permission", "crossorigin")]
    if group_findings:
        lines += ["", report.findings(a, groups=["mime", "referrer", "permission", "crossorigin"], limit=8)]
    return "\n".join(lines)


@mcp.tool()
@safe
def cors_report(session: str = "default") -> str:
    """CORS 헤더와 맥락(요청 Origin)에서 본 판정."""
    a = _session(session).audit
    lines = [report.cors_text(a)]
    if a.by_group("cors"):
        lines += ["", report.findings(a, groups=["cors"], limit=8)]
    return "\n".join(lines)


@mcp.tool()
@safe
def disclosure_report(session: str = "default") -> str:
    """서버 정보 노출·폐기된 헤더·캐시."""
    a = _session(session).audit
    lines = [report.disclosure_text(a)]
    groups = ["disclosure", "legacy", "cache"]
    if any(a.by_group(g) for g in groups):
        lines += ["", report.findings(a, groups=groups, limit=8)]
    return "\n".join(lines)


@mcp.tool()
@safe
def header_detail(name: str, session: str = "default") -> str:
    """헤더 하나의 원문 값 (Set-Cookie 는 이름·속성만, 값은 가림)."""
    return report.header_detail(_session(session).audit, name)


@mcp.tool()
@safe
def fix_plan(session: str = "default") -> str:
    """자동으로 고칠 것과 사람이 판단할 것."""
    return report.fix_actions_text(_session(session).audit)


@mcp.tool()
@safe
def write_fixed_headers(output: str, csp: str = "", session: str = "default") -> str:
    """안전한 보정만 한 새 헤더 파일을 쓰고 다시 잰다. csp 를 주면 그 정책으로 바꾼다. 원본 덮어쓰기 거부."""
    sess = _session(session)
    out = _resolve_write(output)
    res = fix_mod.fix_headers(sess.audit, out, csp=csp or None)
    return "\n".join([report.fix_result_text(res), "", report.LIMITS])


@mcp.tool()
@safe
def compare_headers(before_path: str, after_path: str, host: str = "", scheme: str = "",
                    origin: str = "", now: str = "") -> str:
    """두 헤더 파일을 같은 잣대로 비교 — 해결·남음·새로 생김과 헤더 차이."""
    before = audit_mod.audit_file(_resolve_read(before_path), host=host or None,
                                  scheme=scheme or None, origin=origin or None, now=now or None)
    after = audit_mod.audit_file(_resolve_read(after_path), host=host or None,
                                 scheme=scheme or None, origin=origin or None, now=now or None)
    return report.compare_text(fix_mod.compare_audits(before, after))


@mcp.tool()
@safe
def rule_catalog(group: str = "") -> str:
    """규칙 목록. group: parse·csp·hsts·cookie·frame·mime·referrer·permission·crossorigin·cors·disclosure·legacy·cache."""
    rows = [f"{r.severity:<5} {r.group:<12} {r.id:<34} {r.title}" for r in rules_mod.by_group(group or None)]
    c = rules_mod.count_by_severity()
    rows.append(f"\n규칙 {len(rules_mod.RULES)}개 · 막음 {c['block']} · 주의 {c['warn']} · 참고 {c['info']} · "
                + " · ".join(f"{g} {len(rules_mod.by_group(g))}" for g in rules_mod.GROUPS))
    return "\n".join(rows)


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나의 뜻·괜찮은 조건·할 일·OWASP 분류."""
    r = rules_mod.BY_ID.get(rule)
    if r is None:
        raise ValueError(f"그런 규칙이 없습니다: {rule}")
    return (f"[{r.id}] {r.title}\n영역 {r.group}({rules_mod.GROUP_KO[r.group]}) · 심각도 {r.severity}\n"
            f"OWASP {r.owasp} · {r.cheat}\n괜찮은 조건: {r.fine_when}\n할 일: {r.advice}")


@mcp.tool()
@safe
def overview(session: str = "default") -> str:
    """이 서버가 무엇을 하고 무엇을 하지 않는지 (연 헤더가 있으면 요약도)."""
    text = report.overview_text(TOOL_COUNT)
    if session in _STATE:
        a = _STATE[session].audit
        text += "\n\n" + report.header(a) + "\n" + report.summary(a)
    return text


def overview_text() -> str:
    return report.overview_text(TOOL_COUNT)


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
