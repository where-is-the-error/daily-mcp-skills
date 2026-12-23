"""MCP 배선 — 스물다섯 개 툴. 한 벌의 SSH 설정(sshd·ssh_config·키·권한)을 읽고 잰다.

    python -m ssh_guard.server

    {"mcpServers": {"ssh-guard": {
      "command": "python", "args": ["-m", "ssh_guard.server"],
      "env": {"SSH_GUARD_DIR": "/path/to/ssh-files"}}}}

`SSH_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않는다.
개인키는 읽어도 내용을 출력하지 않는다 (형식·암호 유무·지문만).
"""

from __future__ import annotations

import functools
import json
import os
from pathlib import Path

from . import audit as audit_mod
from . import bundle as bundle_mod
from . import fix as fix_mod
from . import report
from . import rules as rules_mod
from . import sshconfig as client_mod
from . import sshd as sshd_mod

try:
    from mcp.server.mcpserver import MCPServer
except Exception as exc:  # pragma: no cover
    raise SystemExit("mcp 패키지가 필요합니다: pip install 'mcp>=2.3,<3'") from exc

TOOL_COUNT = 25

mcp = MCPServer(
    name="ssh-guard",
    title="ssh-guard",
    version="0.1.0",
    instructions=(
        "SSH 설정을 sshd(8)·ssh(1) 처럼 읽고 잠금 없이 조입니다. "
        "load_sshd·load_sshd_text · load_ssh_config·load_ssh_config_text · load_authorized_keys(text) · "
        "load_known_hosts · load_key(text) 로 한 벌을 모으고, set_context 로 user·host·addr·lport·alias·now 를 줍니다. "
        "effective_sshd 는 sshd -T 처럼 기본값까지 채운 유효 설정을, effective_ssh_config 는 ssh -G 처럼 별칭 기준 유효 설정을 보여줍니다. "
        "audit 으로 점수·판정(통과/주의/보류)과 걸린 규칙을 보고, crypto_report·keys_report·authorized_keys_report·"
        "known_hosts_report·lockout_report 로 영역별 측정을 봅니다. harden_plan 은 안전한 순서와 자동/사람 몫을 나누고, "
        "write_hardened_sshd 는 하드닝 블록을 앞에 붙인 새 파일만 쓰고 다시 재며 compare_audits 로 전/후를 비교합니다. "
        "개인키 내용은 출력하지 않습니다. 실제 서버 상태·비밀번호·방화벽은 판정하지 않으며, 모르는 것은 통과로 바꾸지 않습니다."
    ),
)

_BUNDLE = bundle_mod.Bundle()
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
    root = os.environ.get("SSH_GUARD_DIR")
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
            raise ValueError(f"{path} 는 SSH_GUARD_DIR 밖입니다")
    return resolved


def _read(path: str) -> Path:
    resolved = _inside(path)
    if not resolved.exists():
        raise FileNotFoundError(str(resolved))
    if resolved.is_dir():
        raise ValueError(f"{path} 는 폴더입니다 — 파일을 주세요")
    return resolved


def _write(path: str) -> Path:
    resolved = _inside(path)
    if resolved.exists() and resolved.is_dir():
        raise ValueError(f"{path} 는 폴더입니다")
    if resolved.suffix.lower() not in fix_mod.ALLOWED_SUFFIXES:
        raise ValueError("출력은 .conf · .sshd · .txt · .cfg · .config 로 주세요")
    return resolved


def _opened(label: str) -> str:
    result = audit_mod.audit_bundle(_BUNDLE)
    _STATE["baseline"] = _STATE.get("last")
    _STATE["last"] = result
    lines = [f"열었습니다 — {label}", report.header(_BUNDLE), report.context_line(_BUNDLE),
             result.summary_line(), ""]
    lines.extend(report.finding_lines(result, limit=3))
    return "\n".join(lines)


def _need_something() -> None:
    if not _BUNDLE.has_anything():
        raise ValueError("먼저 파일이나 텍스트를 불러오세요 (load_sshd · load_key 등)")


@mcp.tool()
@safe
def load_sshd(path: str) -> str:
    """sshd_config 파일을 연다 (Include 는 그 파일 폴더 기준으로 따라 들어간다). 요약·점수·걸린 규칙."""
    resolved = _read(path)
    bundle_mod.load_sshd(_BUNDLE, resolved)
    return _opened(f"sshd_config {resolved.name}")


@mcp.tool()
@safe
def load_sshd_text(text: str, name: str = "sshd_config") -> str:
    """sshd_config 원문을 파일 없이 연다. Include 는 풀지 못한다."""
    bundle_mod.load_sshd_text(_BUNDLE, text, name=name)
    return _opened(f"sshd_config {name} (텍스트)")


@mcp.tool()
@safe
def load_ssh_config(path: str, alias: str = "") -> str:
    """~/.ssh/config 같은 클라이언트 설정 파일을 연다. alias 로 Host 블록을 평가한다."""
    resolved = _read(path)
    bundle_mod.load_ssh_config(_BUNDLE, resolved)
    if alias:
        _BUNDLE.ctx["alias"] = alias
    return _opened(f"ssh_config {resolved.name}")


@mcp.tool()
@safe
def load_ssh_config_text(text: str, name: str = "ssh_config", alias: str = "") -> str:
    """클라이언트 ssh_config 원문을 파일 없이 연다."""
    bundle_mod.load_ssh_config_text(_BUNDLE, text, name=name)
    if alias:
        _BUNDLE.ctx["alias"] = alias
    return _opened(f"ssh_config {name} (텍스트)")


@mcp.tool()
@safe
def load_authorized_keys(path: str) -> str:
    """authorized_keys 파일을 연다 — 옵션을 해석하고 키 지문을 잰다. 여러 개 불러도 된다."""
    resolved = _read(path)
    item = bundle_mod.load_authorized_keys(_BUNDLE, resolved)
    return _opened(f"authorized_keys {resolved.name} ({len(item.parse.entries)}키)")


@mcp.tool()
@safe
def load_authorized_keys_text(text: str, name: str = "authorized_keys") -> str:
    """authorized_keys 원문을 파일 없이 연다."""
    item = bundle_mod.load_authorized_keys_text(_BUNDLE, text, name=name)
    return _opened(f"authorized_keys {name} (텍스트, {len(item.parse.entries)}키)")


@mcp.tool()
@safe
def load_known_hosts(path: str) -> str:
    """known_hosts 파일을 연다 — 호스트별 키 지문과 충돌·폐기를 잰다."""
    resolved = _read(path)
    item = bundle_mod.load_known_hosts(_BUNDLE, resolved)
    return _opened(f"known_hosts {resolved.name} ({len(item.parse.entries)}항목)")


@mcp.tool()
@safe
def load_key(path: str) -> str:
    """공개키 또는 개인키 파일을 연다. 개인키는 형식·암호 유무·라운드·comment 만 꺼내고 내용은 저장·출력하지 않는다."""
    resolved = _read(path)
    item = bundle_mod.load_key(_BUNDLE, resolved)
    return _opened(f"key {resolved.name} ({item.kind})")


@mcp.tool()
@safe
def load_key_text(text: str, name: str = "key") -> str:
    """공개키·개인키 원문을 파일 없이 연다 (개인키 내용은 출력하지 않는다)."""
    item = bundle_mod.load_key_text(_BUNDLE, text, name=name)
    return _opened(f"key {name} ({item.kind})")


@mcp.tool()
@safe
def set_context(user: str = "", host: str = "", addr: str = "", lport: int = 0, laddr: str = "",
                alias: str = "", local_user: str = "", home: str = "", now: str = "",
                groups: str = "") -> str:
    """검사 맥락. 빈 문자열은 유지, '-' 는 지우기. now 는 ISO 시각(예: 2026-12-23T00:00:00Z). groups 는 쉼표 목록."""
    updates = {"user": user, "host": host, "addr": addr, "laddr": laddr, "alias": alias,
               "local_user": local_user, "home": home}
    for key, value in updates.items():
        if value == "":
            continue
        _BUNDLE.ctx[key] = None if value == "-" else value
    if lport:
        _BUNDLE.ctx["lport"] = lport
    if now:
        _BUNDLE.ctx["now"] = None if now == "-" else now
    if groups:
        _BUNDLE.ctx["groups"] = None if groups == "-" else [g.strip() for g in groups.split(",") if g.strip()]
    result = audit_mod.audit_bundle(_BUNDLE)
    _STATE["baseline"] = _STATE.get("last")
    _STATE["last"] = result
    return "\n".join([report.context_line(_BUNDLE), result.summary_line()])


@mcp.tool()
@safe
def reset() -> str:
    """불러온 파일·맥락·기준선을 모두 비운다."""
    global _BUNDLE
    _BUNDLE = bundle_mod.Bundle()
    _STATE["last"] = None
    _STATE["baseline"] = None
    return "비웠습니다 — 새 묶음을 불러오세요."


@mcp.tool()
@safe
def effective_sshd(keyword: str = "") -> str:
    """sshd -T 처럼 기본값까지 채운 유효 설정과 출처. keyword 하나만 볼 수도 있다. 평가 못 한 Match 를 표시."""
    if _BUNDLE.sshd is None:
        raise ValueError("먼저 load_sshd · load_sshd_text 로 sshd_config 을 여세요")
    eff = sshd_mod.effective_sshd(_BUNDLE.sshd, bundle_mod.sshd_context(_BUNDLE.ctx))
    if keyword:
        key = keyword.lower()
        if key not in eff.values:
            raise ValueError(f"그런 지시어가 없습니다: {keyword}")
        ev = eff.values[key]
        return f"{key} = {ev.text or '(없음)'}  [{ev.source}]"
    return report.effective_text(eff)


@mcp.tool()
@safe
def effective_ssh_config(alias: str = "") -> str:
    """ssh -G 처럼 별칭 하나에 실제로 적용되는 클라이언트 설정(첫 값이 이김·IdentityFile 누적)."""
    if _BUNDLE.ssh_config is None:
        raise ValueError("먼저 load_ssh_config · load_ssh_config_text 로 클라이언트 설정을 여세요")
    if alias:
        _BUNDLE.ctx["alias"] = alias
    eff = client_mod.effective_client(_BUNDLE.ssh_config, bundle_mod.client_alias(_BUNDLE.ctx),
                                      bundle_mod.client_context(_BUNDLE.ctx))
    return report.client_effective_text(eff)


@mcp.tool()
@safe
def audit(limit: int = 10, grouped: bool = False) -> str:
    """점수·판정(통과/주의/보류)과 걸린 규칙 — 측정값과 할 일, 그리고 한계."""
    _need_something()
    result = audit_mod.audit_bundle(_BUNDLE)
    _STATE["baseline"] = _STATE.get("last")
    _STATE["last"] = result
    lines = [report.header(_BUNDLE), report.context_line(_BUNDLE), result.summary_line(), ""]
    if grouped:
        lines.extend(report.grouped_lines(result, limit_per_severity=limit))
    else:
        lines.extend(report.finding_lines(result, limit=limit))
    lines.append("")
    lines.append(report.LIMITS_LINE)
    return "\n".join(lines)


@mcp.tool()
@safe
def crypto_report() -> str:
    """KEX·Ciphers·MACs·HostKey 의 약한 항목과 현대 알고리즘 유무."""
    _need_something()
    return report.crypto_text(_BUNDLE)


@mcp.tool()
@safe
def keys_report() -> str:
    """불러온 키들의 형식·비트·지문·암호 유무·인증서 유효기간·권한."""
    _need_something()
    return report.keys_text(_BUNDLE)


@mcp.tool()
@safe
def authorized_keys_report() -> str:
    """authorized_keys 항목별 키·지문·옵션과 해석 문제."""
    _need_something()
    return report.authorized_keys_text(_BUNDLE)


@mcp.tool()
@safe
def known_hosts_report() -> str:
    """known_hosts 항목별 호스트·키 종류·지문·마커."""
    _need_something()
    return report.known_hosts_text(_BUNDLE)


@mcp.tool()
@safe
def lockout_report() -> str:
    """인증 경로(키·비밀번호·PAM·root·AllowUsers·authorized_keys 유무)와 잠금 안전 순서."""
    _need_something()
    return report.lockout_text(_BUNDLE)


@mcp.tool()
@safe
def harden_plan() -> str:
    """안전한 순서(백업→병렬 경로→확인→닫기→실제 상태 확인)와 기계적으로 고칠 것/사람이 정할 것."""
    _need_something()
    return fix_mod.harden_plan(_BUNDLE, audit_mod.audit_bundle(_BUNDLE))


@mcp.tool()
@safe
def write_hardened_sshd(out_path: str, overwrite: bool = False) -> str:
    """하드닝 블록을 원본 앞에 붙인 **새** sshd 설정 파일을 쓰고 다시 재 전/후 비교. 원본 덮어쓰기 거부."""
    resolved = _write(out_path)
    text, before, after = fix_mod.write_hardened_sshd(_BUNDLE, resolved, overwrite=overwrite)
    _STATE["baseline"] = before
    _STATE["last"] = after
    return text + "\n\n" + report.LIMITS_LINE


@mcp.tool()
@safe
def compare_audits() -> str:
    """직전 audit 결과(기준선)와 현재를 비교 — 해결·남음·새로 생김."""
    if _STATE.get("last") is None:
        raise ValueError("먼저 audit 을 불러 기준선을 만드세요")
    if _STATE.get("baseline") is None:
        return "이전 기준선이 없습니다 — 첫 audit 입니다. " + _STATE["last"].summary_line()
    return fix_mod.compare_text(_STATE["baseline"], _STATE["last"])


@mcp.tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 목록과 개수. area: parse·keyparse·akparse·khparse·sshd·crypto·client·ak·kh·key·perms·lockout."""
    if area and area not in rules_mod.AREAS:
        raise ValueError(f"그런 영역이 없습니다: {area} — {', '.join(rules_mod.AREAS)}")
    lines = rules_mod.catalog_lines(area or None)
    counts = rules_mod.severity_counts()
    lines.append(f"\n규칙 {rules_mod.rule_count()}종 · 막음 {counts['block']} · 주의 {counts['warn']} · "
                 f"참고 {counts['note']} · 확인 {counts['hold']}")
    return "\n".join(lines)


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나의 제목·심각도·할 일·근거."""
    if rule not in rules_mod.RULES:
        raise ValueError(f"그런 규칙이 없습니다: {rule}")
    return rules_mod.explain(rule)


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
