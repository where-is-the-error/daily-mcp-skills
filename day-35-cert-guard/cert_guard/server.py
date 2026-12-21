"""MCP 배선 — 스무 개 툴. 인증서 번들은 읽기만 하고, 고친 결과는 새 파일로 쓴다.

    python -m cert_guard.server

    {"mcpServers": {"cert-guard": {
      "command": "python", "args": ["-m", "cert_guard.server"],
      "env": {"CERT_GUARD_DIR": "/path/to/certs"}}}}

`CERT_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않는다.
"""

from __future__ import annotations

import functools
import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import audit as audit_mod
from . import fix as fix_mod
from . import report
from . import rules as rules_mod
from .chain import load_trust_store
from .x509 import Cert

try:
    from mcp.server.mcpserver import MCPServer
except Exception as exc:  # pragma: no cover - only when mcp is missing
    raise SystemExit("mcp 패키지가 필요합니다: pip install 'mcp>=2.3,<3'") from exc

mcp = MCPServer(
    name="cert-guard",
    title="cert-guard",
    version="0.1.0",
    instructions=(
        "TLS 인증서 체인(.pem)을 붙이기 전에 읽습니다. open_bundle 로 파일을(문자열은 open_bundle_text), "
        "hostname·trust(certifi·system·파일)·at(검사 시각)을 함께 주고 audit_bundle 로 점수·판정(통과/주의/보류)을 봅니다. "
        "pem_report·chain_report·trust_report·hostname_report·expiry_report·key_report·extensions_report·"
        "cert_detail 은 영역별 측정입니다. set_context 로 호스트 이름·신뢰 저장소·시각을 바꿔 다시 잽니다. "
        "fix_plan 은 자동으로 고칠 것과 사람이 판단할 것을 나누고, write_fixed_bundle 은 리프 우선·중복 제거·"
        "루트 제외·개인키 제거한 체인을 새 파일에 쓰고 다시 재며(원본 덮어쓰기 거부) 체인 지문이 보존됐는지 봅니다. "
        "compare_bundles 와 scan_folder 로 여러 파일을 같은 잣대로 비교합니다. 판정하지 못한 것은 통과로 바꾸지 않습니다."
    ),
)


@dataclass
class Session:
    audit: audit_mod.Audit
    hostname: str | None = None
    at_time: datetime | None = None
    roots: list[Cert] | None = None
    roots_label: str | None = None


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
    root = os.environ.get("CERT_GUARD_DIR")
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
            raise ValueError(f"{path} 는 CERT_GUARD_DIR 밖입니다")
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
    if resolved.suffix.lower() not in (".pem", ".crt", ".cer", ".chain"):
        raise ValueError("출력은 .pem · .crt · .cer · .chain 으로 주세요")
    return resolved


def _trust(spec: str | None):
    if not spec:
        return None, None
    return load_trust_store(spec)


def _session(name: str) -> Session:
    if name not in _STATE:
        raise ValueError("먼저 open_bundle 또는 open_bundle_text 로 엽니다")
    return _STATE[name]


def _reaudit(sess: Session) -> Session:
    fresh = audit_mod.audit_bytes(sess.audit.raw, name=sess.audit.name, hostname=sess.hostname,
                                  at_time=sess.at_time, roots=sess.roots, roots_label=sess.roots_label)
    fresh.source_path = sess.audit.source_path
    return Session(audit=fresh, hostname=sess.hostname, at_time=sess.at_time, roots=sess.roots,
                   roots_label=sess.roots_label)


def _opened(audit: audit_mod.Audit, hostname: str, trust: str, at: str, session: str) -> str:
    roots, label = _trust(trust or None)
    moment = audit_mod.parse_when(at) if at else None
    if hostname or roots is not None or moment is not None:
        fresh = audit_mod.audit_bytes(audit.raw, name=audit.name, hostname=hostname or None,
                                      at_time=moment, roots=roots, roots_label=label)
        fresh.source_path = audit.source_path
        audit = fresh
    _STATE[session] = Session(audit=audit, hostname=hostname or None, at_time=moment, roots=roots,
                              roots_label=label)
    lines = [f"열었습니다 — {audit.name}", report.header(audit), report.summary(audit), ""]
    if audit.findings:
        lines.append(report.findings(audit, limit=4))
    else:
        lines.append("걸린 규칙이 없습니다.")
    return "\n".join(lines)


@mcp.tool()
@safe
def open_bundle(path: str, hostname: str = "", trust: str = "", at: str = "",
                session: str = "default") -> str:
    """인증서 번들(.pem)을 연다 — 점수·판정 요약과 걸린 규칙. hostname·trust·at 로 맥락을 줄 수 있다."""
    resolved = _resolve_read(path)
    audit = audit_mod.audit_file(resolved)
    return _opened(audit, hostname, trust, at, session)


@mcp.tool()
@safe
def open_bundle_text(text: str, hostname: str = "", trust: str = "", at: str = "",
                     session: str = "default") -> str:
    """PEM(또는 DER base64) 문자열을 파일 없이 연다."""
    audit = audit_mod.audit_text(text)
    return _opened(audit, hostname, trust, at, session)


@mcp.tool()
@safe
def set_context(hostname: str = "", trust: str = "", at: str = "", session: str = "default") -> str:
    """검사 맥락을 바꿔 다시 잰다. 빈 값은 유지, '-' 는 지우기, at='now' 는 지금 시각."""
    sess = _session(session)
    host = sess.hostname
    if hostname == "-":
        host = None
    elif hostname:
        host = hostname
    roots, label = sess.roots, sess.roots_label
    if trust == "-":
        roots, label = None, None
    elif trust:
        roots, label = load_trust_store(trust)
    moment = sess.at_time
    if at == "now":
        moment = None
    elif at:
        moment = audit_mod.parse_when(at)
    updated = Session(audit=sess.audit, hostname=host, at_time=moment, roots=roots, roots_label=label)
    _STATE[session] = _reaudit(updated)
    a = _STATE[session].audit
    return "\n".join([report.header(a), report.summary(a)])


@mcp.tool()
@safe
def bundle_report(session: str = "default") -> str:
    """연 번들의 요약 — 점수·판정·영역별 개수."""
    audit = _session(session).audit
    return "\n".join([report.header(audit), report.summary(audit), "", report.group_table(audit)])


@mcp.tool()
@safe
def audit_bundle(limit: int = 6, session: str = "default") -> str:
    """점수·판정과 걸린 규칙(측정값·할 일), 그리고 한계."""
    audit = _session(session).audit
    return "\n".join([report.summary(audit), "", report.findings(audit, limit=limit), "",
                      report.LIMITS])


@mcp.tool()
@safe
def pem_report(session: str = "default") -> str:
    """PEM 블록·라벨·줄바꿈·BOM·블록 밖 글자·크기."""
    return report.pem_text(_session(session).audit)


@mcp.tool()
@safe
def chain_report(session: str = "default") -> str:
    """역할·순서·발급자 연결·서명 검증·신뢰 앵커."""
    return report.chain_text(_session(session).audit)


@mcp.tool()
@safe
def trust_report(session: str = "default") -> str:
    """신뢰 저장소·앵커·NameConstraints 판정."""
    return report.trust_text(_session(session).audit)


@mcp.tool()
@safe
def hostname_report(hostname: str = "", session: str = "default") -> str:
    """호스트 이름 맞춤 — SAN·와일드카드·CN. hostname 을 주면 맥락에 반영해 다시 잰다."""
    sess = _session(session)
    if hostname and hostname != sess.hostname:
        sess.hostname = hostname
        _STATE[session] = _reaudit(sess)
        sess = _STATE[session]
    audit = sess.audit
    lines = [report.host_text(audit)]
    host_findings = audit.by_group("host")
    if host_findings:
        lines += ["", report.findings(audit, groups=["host"], limit=8)]
    return "\n".join(lines)


@mcp.tool()
@safe
def expiry_report(session: str = "default") -> str:
    """인증서마다 notBefore·notAfter·남은 날·유효기간."""
    return report.expiry_text(_session(session).audit)


@mcp.tool()
@safe
def key_report(session: str = "default") -> str:
    """공개키 종류·비트·곡선과 서명 알고리즘·서명 확인 결과."""
    return report.key_text(_session(session).audit)


@mcp.tool()
@safe
def extensions_report(session: str = "default") -> str:
    """BasicConstraints·KeyUsage·EKU·SAN·SKI/AKI·AIA·SCT 등 확장."""
    return report.ext_text(_session(session).audit)


@mcp.tool()
@safe
def cert_detail(index: int = 1, session: str = "default") -> str:
    """인증서 하나의 자세한 사실 — 주체·발급자·serial·지문·키·확장·걸림."""
    return report.cert_detail(_session(session).audit, index)


@mcp.tool()
@safe
def fix_plan(session: str = "default") -> str:
    """걸린 규칙 → 할 일. 자동으로 고칠 수 있는 것과 사람이 판단할 것을 나눈다."""
    return report.fix_actions_text(_session(session).audit)


@mcp.tool()
@safe
def write_fixed_bundle(output: str, session: str = "default") -> str:
    """보낼 체인을 새 파일로 쓰고 다시 잰다 — 원본 덮어쓰기 거부, 지문 보존 확인."""
    sess = _session(session)
    out = _resolve_write(output)
    res = fix_mod.write_fixed_bundle(sess.audit, out, hostname=sess.hostname,
                                     at_time=sess.at_time, roots=sess.roots,
                                     roots_label=sess.roots_label)
    return "\n".join([report.fix_result_text(res), "", report.LIMITS])


@mcp.tool()
@safe
def compare_bundles(before_path: str, after_path: str, hostname: str = "", trust: str = "",
                    at: str = "") -> str:
    """두 번들을 같은 잣대로 비교 — 해결·남음·새로 생김, 리프 지문 보존."""
    roots, label = _trust(trust or None)
    moment = audit_mod.parse_when(at) if at else None
    before = audit_mod.audit_file(_resolve_read(before_path), hostname=hostname or None,
                                  at_time=moment, roots=roots, roots_label=label)
    after = audit_mod.audit_file(_resolve_read(after_path), hostname=hostname or None,
                                 at_time=moment, roots=roots, roots_label=label)
    return report.compare_text(fix_mod.compare_audits(before, after))


@mcp.tool()
@safe
def scan_folder(path: str, hostname: str = "", trust: str = "", at: str = "") -> str:
    """폴더 안의 인증서 파일(.pem .crt .cer .der .chain)을 모두 잰다."""
    roots, label = _trust(trust or None)
    moment = audit_mod.parse_when(at) if at else None
    folder = _inside(Path(path))
    if not folder.is_dir():
        raise ValueError(f"{path} 는 폴더가 아닙니다")
    suffixes = {".pem", ".crt", ".cer", ".der", ".chain"}
    files = sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in suffixes)
    lines = []
    for file in files:
        try:
            audit = audit_mod.audit_file(file, hostname=hostname or None, at_time=moment,
                                         roots=roots, roots_label=label)
            c = audit.counts()
            lines.append(f"{audit.score:>3}/100 {report.VERDICT_KO[audit.verdict]} · 막음 {c['block']} "
                         f"주의 {c['warn']} 참고 {c['info']} · 인증서 {len(audit.certs)} · {file.name}")
        except Exception as exc:
            lines.append(f"오류 · {file.name} · {exc}")
    lines.append(f"\n{len(files)}개 파일")
    return "\n".join(lines)


@mcp.tool()
@safe
def rule_catalog(group: str = "") -> str:
    """규칙 목록. group: pem·parse·time·chain·trust·host·key·ext·policy."""
    rows = [f"{r.severity:<5} {r.group:<8} {r.id:<38} {r.title}" for r in rules_mod.by_group(group or None)]
    rows.append(f"\n규칙 {len(rules_mod.RULES)}개 · " + " · ".join(
        f"{g} {len(rules_mod.by_group(g))}" for g in rules_mod.GROUPS))
    return "\n".join(rows)


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나의 뜻·괜찮은 조건·할 일."""
    r = rules_mod.BY_ID.get(rule)
    if r is None:
        raise ValueError(f"그런 규칙이 없습니다: {rule}")
    return (f"[{r.id}] {r.title}\n영역 {r.group}({rules_mod.GROUP_KO[r.group]}) · 심각도 {r.severity}\n"
            f"괜찮은 조건: {r.fine_when}\n할 일: {r.advice}")


@mcp.tool()
@safe
def overview(session: str = "default") -> str:
    """이 서버가 무엇을 하고 무엇을 하지 않는지 (열린 번들이 있으면 요약도)."""
    text = report.overview_text()
    if session in _STATE:
        a = _STATE[session].audit
        text += "\n\n" + report.header(a) + "\n" + report.summary(a)
    return text


def overview_text() -> str:
    return report.overview_text()


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
