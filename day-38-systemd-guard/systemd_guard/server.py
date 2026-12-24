"""MCP 배선 — 스물다섯 개 툴. 유닛 하나(+drop-in)를 읽고 하드닝을 잰다.

    python -m systemd_guard.server

    {"mcpServers": {"systemd-guard": {
      "command": "python", "args": ["-m", "systemd_guard.server"],
      "env": {"SYSTEMD_GUARD_DIR": "/path/to/unit-files"}}}}

`SYSTEMD_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않는다.
원본 유닛은 건드리지 않고 새 drop-in(또는 새 유닛)만 쓴다 — 이미 있는 파일은 덮어쓰지 않는다.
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

try:
    from mcp.server.mcpserver import MCPServer
except Exception as exc:  # pragma: no cover
    raise SystemExit("mcp 패키지가 필요합니다: pip install 'mcp>=2.3,<3'") from exc

TOOL_COUNT = 25

mcp = MCPServer(
    name="systemd-guard",
    title="systemd-guard",
    version="0.1.0",
    instructions=(
        "systemd 유닛 파일을 systemd 가 읽는 방식대로 읽고 하드닝을 잽니다. "
        "load_unit(텍스트: load_unit_text) · load_dropin(텍스트: load_dropin_text) 로 한 벌을 모으고, "
        "set_context 로 유닛 이름·템플릿 인스턴스·파일 권한을 줍니다. "
        "effective_unit 은 마지막 값이 이김·목록 누적·빈 값 비우기를 적용한 유효 설정을 출처와 함께 보여줍니다. "
        "parse_report · exec_report · specifier_report · sandbox_report · capability_report · resource_report · "
        "logging_report · dependency_report · install_report 로 영역별 측정을 보고, audit 으로 점수·판정(통과/주의/보류)과 "
        "걸린 규칙을 봅니다. harden_plan 은 자동/사람 몫을 나누고, write_hardened_dropin(또는 write_hardened_unit)은 "
        "새 파일만 쓰고 다시 읽어 채점하며 compare_audits 로 전/후를 비교합니다. "
        "실제 systemd(systemd-analyze verify·security) · 계정 · 파일 존재 · 런타임 상태는 판정하지 않으며, "
        "모르는 지시어는 통과로 바꾸지 않습니다."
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
    root = os.environ.get("SYSTEMD_GUARD_DIR")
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
            raise ValueError(f"{path} 는 SYSTEMD_GUARD_DIR 밖입니다")
    return resolved


def _read(path: str) -> Path:
    resolved = _inside(path)
    if not resolved.exists() and not resolved.is_symlink():
        raise FileNotFoundError(str(resolved))
    if resolved.is_dir():
        raise ValueError(f"{path} 는 폴더입니다 — 파일을 주세요")
    return resolved


def _write(path: str) -> Path:
    resolved = _inside(path)
    if resolved.exists() and resolved.is_dir():
        raise ValueError(f"{path} 는 폴더입니다")
    if resolved.suffix.lower() not in fix_mod.ALLOWED_SUFFIXES:
        raise ValueError("출력은 .conf · .service · .txt 로 주세요")
    return resolved


def _opened(label: str) -> str:
    result = audit_mod.audit_bundle(_BUNDLE)
    _STATE["baseline"] = _STATE.get("last")
    _STATE["last"] = result
    lines = [f"열었습니다 — {label}", report.header(_BUNDLE), result.summary_line(), ""]
    lines.extend(report.finding_lines(result, limit=3))
    return "\n".join(lines)


def _need_something() -> None:
    if not _BUNDLE.has_anything():
        raise ValueError("먼저 유닛이나 drop-in 을 불러오세요 (load_unit · load_unit_text 등)")


@mcp.tool()
@safe
def reset() -> str:
    """불러온 유닛·drop-in·메모를 전부 지운다."""
    global _BUNDLE
    _BUNDLE = bundle_mod.Bundle()
    _STATE["last"] = None
    _STATE["baseline"] = None
    return "초기화했습니다 — unit.service · 파일 0개"


@mcp.tool()
@safe
def load_unit(path: str, name: str = "") -> str:
    """유닛 파일 하나를 읽는다 (drop-in 은 load_dropin 으로 따로)."""
    resolved = _read(path)
    bundle_mod.load_unit(_BUNDLE, resolved, name=name or None)
    return _opened(f"유닛 {resolved}")


@mcp.tool()
@safe
def load_unit_text(text: str, name: str = "app.service") -> str:
    """유닛 텍스트를 이름과 함께 읽는다 (파일 시스템을 보지 않는다)."""
    bundle_mod.load_unit_text(_BUNDLE, text, name=name)
    return _opened(f"유닛 텍스트 {name}")


@mcp.tool()
@safe
def load_dropin(path: str) -> str:
    """drop-in 파일 하나를 읽는다 — `<유닛이름>.d/*.conf` 여야 적용된다."""
    resolved = _read(path)
    bundle_mod.load_dropin(_BUNDLE, resolved)
    return _opened(f"drop-in {resolved}")


@mcp.tool()
@safe
def load_dropin_text(text: str, filename: str = "99-override.conf", folder: str = "") -> str:
    """drop-in 텍스트를 읽는다. folder 를 주면 `<유닛>.d` 인지 검사한다."""
    bundle_mod.load_dropin_text(_BUNDLE, text, filename=filename, folder=folder or None)
    return _opened(f"drop-in 텍스트 {filename}")


@mcp.tool()
@safe
def set_context(unit_name: str = "", instance: str = "", mode: str = "", masked: bool = False) -> str:
    """유닛 이름 · 템플릿 인스턴스 · 유닛 파일 권한(8진수, 예 '644') · masked 를 정한다."""
    if unit_name:
        if not unit_name.endswith(tuple("." + s for s in ("service", "socket", "timer", "target",
                                                           "path", "mount", "swap", "slice",
                                                           "scope", "device", "automount"))):
            unit_name = unit_name + ".service"
        _BUNDLE.set_unit_name(unit_name)
    if instance:
        _BUNDLE.instance = instance
    if mode:
        try:
            _BUNDLE.mode = int(mode, 8)
        except ValueError:
            raise ValueError(f"mode 는 8진수로 주세요: {mode}")
    if masked:
        _BUNDLE.masked = True
    return report.header(_BUNDLE)


@mcp.tool()
@safe
def effective_unit() -> str:
    """유효 설정(마지막 값이 이김 · 목록 누적 · 빈 값 비우기 · drop-in 순서)을 출처와 함께."""
    _need_something()
    return report.effective_text(_BUNDLE)


@mcp.tool()
@safe
def parse_report() -> str:
    """문법 측정 — 파일·줄·지시어와 모르는 지시어·잘못된 값."""
    _need_something()
    return report.parse_report_text(_BUNDLE)


@mcp.tool()
@safe
def exec_report() -> str:
    """Exec 줄을 셸 없이 해석한 결과 — 접두사·argv·셸 연산자·따옴표."""
    _need_something()
    return report.exec_report_text(_BUNDLE)


@mcp.tool()
@safe
def specifier_report() -> str:
    """specifier(%i·%t·%n …)를 맥락으로 펼친 결과와 모르는 specifier."""
    _need_something()
    return report.specifier_report_text(_BUNDLE)


@mcp.tool()
@safe
def sandbox_report() -> str:
    """샌드박스 지시어 적용 현황과 노출 % (systemd-analyze security 항목을 본뜬 자체 계측)."""
    _need_something()
    return report.sandbox_report_text(_BUNDLE)


@mcp.tool()
@safe
def capability_report() -> str:
    """CapabilityBoundingSet·AmbientCapabilities 측정."""
    _need_something()
    return report.capability_report_text(_BUNDLE)


@mcp.tool()
@safe
def resource_report() -> str:
    """메모리·TasksMax·제한·타임아웃·재시작·UMask 측정."""
    _need_something()
    return report.resource_report_text(_BUNDLE)


@mcp.tool()
@safe
def logging_report() -> str:
    """로깅 설정과 Environment 비밀 탐지 (값은 출력하지 않는다)."""
    _need_something()
    return report.logging_report_text(_BUNDLE)


@mcp.tool()
@safe
def dependency_report() -> str:
    """의존·순서(Requires·Wants·After·Before …)와 걸린 규칙."""
    _need_something()
    return report.dependency_report_text(_BUNDLE)


@mcp.tool()
@safe
def install_report() -> str:
    """[Install] 섹션 — enable 가능 여부·WantedBy·DefaultInstance."""
    _need_something()
    return report.install_report_text(_BUNDLE)


@mcp.tool()
@safe
def audit(limit: int = 20, grouped: bool = False) -> str:
    """전체 채점 — 점수·판정(통과/주의/보류)·걸린 규칙. grouped=True 면 심각도별로 묶는다."""
    _need_something()
    result = audit_mod.audit_bundle(_BUNDLE)
    _STATE["baseline"] = _STATE.get("last")
    _STATE["last"] = result
    return report.audit_text(_BUNDLE, result, limit=limit, grouped=grouped)


@mcp.tool()
@safe
def findings(area: str = "", severity: str = "") -> str:
    """마지막 audit 의 걸린 규칙을 영역(parse·structure·exec·service·sandbox·capability·resource·logging·dependency·install·file)이나 심각도로 거른다."""
    _need_something()
    result = _STATE.get("last") or audit_mod.audit_bundle(_BUNDLE)
    items = result.findings
    if area:
        if area not in rules_mod.AREA_ORDER:
            raise ValueError(f"그런 영역이 없습니다: {area}")
        items = [f for f in items if rules_mod.RULES[f.rule].area == area]
    if severity:
        items = [f for f in items if f.severity == severity]
    if not items:
        return "걸린 규칙이 없습니다"
    return "\n".join(report.finding_line(f) for f in items)


@mcp.tool()
@safe
def harden_plan() -> str:
    """하드닝 계획 — 자동으로 고칠 규칙과 사람이 정할 규칙, 안전한 적용 순서."""
    _need_something()
    result = audit_mod.audit_bundle(_BUNDLE)
    return report.harden_plan_text(_BUNDLE, fix_mod.harden_plan(_BUNDLE, result))


@mcp.tool()
@safe
def write_hardened_dropin(path: str, user: str = "", group: str = "", memory_max: str = "512M",
                          deny_write_execute: bool = True, overwrite: bool = False) -> str:
    """하드닝 drop-in 을 **새 파일**로 쓰고 다시 채점한다 (원본 불변 · 있는 파일 덮어쓰기 거부)."""
    _need_something()
    result = audit_mod.audit_bundle(_BUNDLE)
    target = _write(path)
    out = fix_mod.write_hardened_dropin(_BUNDLE, result, target, user=user or None,
                                        group=group or None, memory_max=memory_max,
                                        deny_write_execute=deny_write_execute, overwrite=overwrite)
    _STATE["baseline"] = result
    _STATE["last"] = out["after"]
    lines = [f"새 파일: {out['path']}", f"자동 수정 {len(out['auto'])}개",
             report.compare_text(out["before"], out["after"])]
    if out["after"].findings:
        lines.extend(report.finding_lines(out["after"], limit=12))
    lines.append("한계: " + " · ".join(report.LIMITATIONS[:3]))
    return "\n".join(lines)


@mcp.tool()
@safe
def write_hardened_unit(path: str, user: str = "", group: str = "", memory_max: str = "512M",
                        deny_write_execute: bool = True, overwrite: bool = False) -> str:
    """유효 설정을 합쳐 하드닝한 **새 유닛 파일 하나**로 쓰고 다시 채점한다 (원본 불변)."""
    _need_something()
    result = audit_mod.audit_bundle(_BUNDLE)
    target = _write(path)
    out = fix_mod.write_hardened_unit(_BUNDLE, result, target, user=user or None,
                                      group=group or None, memory_max=memory_max,
                                      deny_write_execute=deny_write_execute, overwrite=overwrite)
    _STATE["baseline"] = result
    _STATE["last"] = out["after"]
    lines = [f"새 파일: {out['path']}", f"자동 수정 {len(out['auto'])}개",
             report.compare_text(out["before"], out["after"])]
    if out["after"].findings:
        lines.extend(report.finding_lines(out["after"], limit=12))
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
def rule_catalog(area: str = "") -> str:
    """규칙 목록과 개수. area: parse·structure·exec·specifier·service·sandbox·capability·resource·logging·dependency·install·file."""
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
