"""MCP 배선 — 스물여덟 개 툴. Ansible 플레이북 한 묶음을 읽고 실행 전에 잰다.

    python -m playbook_guard.server

    {"mcpServers": {"playbook-guard": {
      "command": "python", "args": ["-m", "playbook_guard.server"],
      "env": {"PLAYBOOK_GUARD_DIR": "/path/to/ansible-project"}}}}

`PLAYBOOK_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않는다.
아무것도 실행하지 않고, 원본은 건드리지 않으며, 새 파일만 쓴다 — 이미 있는 파일은 덮어쓰지 않는다.
"""

from __future__ import annotations

import functools
import json
import os
from pathlib import Path

from . import audit as audit_mod
from . import fix as fix_mod
from . import model as M
from . import report
from . import rules as rules_mod
from . import yaml11 as Y

try:
    from mcp.server.mcpserver import MCPServer
except Exception as exc:  # pragma: no cover
    raise SystemExit("mcp 패키지가 필요합니다: pip install 'mcp>=2.3,<3'") from exc

TOOL_COUNT = 28

mcp = MCPServer(
    name="playbook-guard",
    title="playbook-guard",
    version="0.1.0",
    instructions=(
        "Ansible 플레이북 묶음을 실행 전에 읽고 잽니다. 아무것도 실행하지 않습니다. "
        "load_project(폴더) 또는 load_playbook_text(text)·load_file_text(text, name) 로 플레이북·역할·"
        "ansible.cfg·인벤토리·requirements.yml 을 한 묶음으로 모으세요. "
        "project_report · list_plays · list_tasks · get_task 로 구조를 보고, yaml_report(YAML 1.1 함정·중복 키) · "
        "play_report · become_report · module_report · secret_report · idempotency_report · handler_report · "
        "dependency_report · config_report · sensitivity_report 로 영역별 측정을 봅니다. "
        "audit 으로 점수·판정(통과/주의/보류)과 걸린 규칙 132종을, findings 로 영역·심각도별 목록을 봅니다. "
        "harden_plan 은 자동/사람 몫을 나누고, write_hardened_playbook 은 자동 수정본을 새 파일에 쓰고 "
        "다시 읽어 채점하며 compare_audits 로 전/후를 비교합니다. verification_plan 은 저장소가 실제로 가진 "
        "도구(molecule·tox·ansible-lint·Makefile·CI)로 검증 순서를 만듭니다. "
        "실제 실행(ansible-playbook·ansible-lint·molecule) 결과, 설치된 컬렉션 버전의 모듈 옵션, "
        "묶음 밖 역할·동적 include, 호스트 상태는 판정하지 않으며 모르는 것은 '확인(hold)' 으로 남깁니다."
    ),
)

_PROJECT = M.Project()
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
    root = os.environ.get("PLAYBOOK_GUARD_DIR")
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
            raise ValueError(f"{path} 는 PLAYBOOK_GUARD_DIR 밖입니다")
    return resolved


def _write_target(path: str) -> Path:
    resolved = _inside(path)
    if resolved.exists() and resolved.is_dir():
        raise ValueError(f"{path} 는 폴더입니다")
    if resolved.suffix.lower() not in fix_mod.ALLOWED_SUFFIXES:
        raise ValueError("출력은 .yml · .yaml 로 주세요")
    return resolved


def _refresh() -> None:
    M._rebuild_roles(_PROJECT)
    M.build_plays(_PROJECT)


def _need_something() -> None:
    if not _PROJECT.has_anything():
        raise ValueError("먼저 플레이북을 불러오세요 (load_project · load_playbook_text · load_file_text)")


def _opened(label: str) -> str:
    result = audit_mod.audit_project(_PROJECT)
    _STATE["baseline"] = _STATE.get("last")
    _STATE["last"] = result
    lines = [f"열었습니다 — {label}", report.header(_PROJECT), result.summary_line(), ""]
    lines.extend(report.finding_lines(result, limit=3))
    return "\n".join(lines)


@mcp.tool()
@safe
def reset() -> str:
    """불러온 파일·플레이·메모를 전부 지운다."""
    global _PROJECT
    _PROJECT = M.Project()
    _STATE["last"] = None
    _STATE["baseline"] = None
    return "초기화했습니다 — 파일 0개"


@mcp.tool()
@safe
def load_project(path: str) -> str:
    """폴더 하나를 Ansible 프로젝트 묶음으로 읽는다 (.yml·.yaml·ansible.cfg·인벤토리·requirements.yml). 실행하지 않는다."""
    resolved = _inside(path)
    if not resolved.is_dir():
        raise ValueError(f"{path} 는 폴더가 아닙니다 — load_playbook_text 를 쓰세요")
    global _PROJECT
    _PROJECT = M.Project()
    M.load_project_dir(_PROJECT, resolved)
    M.build_plays(_PROJECT)
    return _opened(f"프로젝트 {resolved}")


@mcp.tool()
@safe
def load_playbook_text(text: str, name: str = "site.yml") -> str:
    """플레이북 YAML 텍스트를 이름과 함께 읽는다 (파일 시스템을 보지 않는다)."""
    M.add_text(_PROJECT, text, name)
    _refresh()
    return _opened(f"플레이북 텍스트 {name}")


@mcp.tool()
@safe
def load_file_text(text: str, name: str, kind: str = "auto") -> str:
    """다른 파일 텍스트를 묶음에 더한다 — 예: ansible.cfg · inventory/hosts.ini · group_vars/all.yml · roles/webapp/tasks/main.yml · requirements.yml.
    이름으로 종류를 정한다 (역할 파일은 roles/<이름>/tasks/main.yml 처럼 경로를 주세요)."""
    if kind != "auto":
        lf = M.add_text(_PROJECT, text, name)
        mapping = {"tasks": M.KIND_TASKS, "handlers": M.KIND_HANDLERS, "defaults": M.KIND_DEFAULTS,
                   "vars": M.KIND_VARS, "meta": M.KIND_META, "requirements": M.KIND_REQUIREMENTS,
                   "config": M.KIND_CONFIG, "inventory": M.KIND_INVENTORY, "playbook": M.KIND_PLAYBOOK}
        if kind not in mapping:
            raise ValueError(f"알 수 없는 kind: {kind} — auto/{'/'.join(mapping)}")
        lf.kind = mapping[kind]
        if kind == "inventory" and lf.inventory is not None:
            _PROJECT.inventory = lf.inventory
    else:
        M.add_text(_PROJECT, text, name)
    _refresh()
    return _opened(f"파일 텍스트 {name}")


@mcp.tool()
@safe
def project_report() -> str:
    """무엇을 읽었는지 — 파일 종류별 목록·역할·플레이·태스크 수."""
    _need_something()
    return "\n".join(M.project_report(_PROJECT))


@mcp.tool()
@safe
def list_plays() -> str:
    """플레이 목록 — 이름·hosts·태스크 수·핸들러 수·become·serial."""
    _need_something()
    return "\n".join(M.list_plays_text(_PROJECT))


@mcp.tool()
@safe
def list_tasks(limit: int = 60) -> str:
    """펼친 태스크 목록 (pre_tasks · 역할 · tasks · post_tasks · 핸들러 순서, #번호)."""
    _need_something()
    return "\n".join(report.task_index_lines(_PROJECT, limit=limit))


@mcp.tool()
@safe
def get_task(selector: str) -> str:
    """태스크 하나의 유효값 — #번호 또는 이름·모듈 이름 일부. 상속된 become·when·tags·no_log 를 보여 준다 (비밀 값은 가림)."""
    _need_something()
    return report.effective_task_text(_PROJECT, selector)


@mcp.tool()
@safe
def yaml_report() -> str:
    """YAML 1.1 파싱 결과와 함정 — 중복 키 · 0755→493 · 644→10진 · 1:30→90 · 1.10→1.1 · off→false · 빈 값 · 안 닫힌 Jinja."""
    _need_something()
    return report.yaml_report_text(_PROJECT)


@mcp.tool()
@safe
def play_report() -> str:
    """플레이 수준 측정 — hosts: all · remote_user root · serial · strategy · vars_prompt · 모르는 그룹."""
    _need_something()
    return report.play_report_text(_PROJECT)


@mcp.tool()
@safe
def become_report() -> str:
    """권한(become) — 상속 후 root 로 도는 태스크와 걸린 것."""
    _need_something()
    return report.become_report_text(_PROJECT)


@mcp.tool()
@safe
def module_report() -> str:
    """모듈 사용 — 종류별 횟수, FQCN 아님, 카탈로그 밖(확인), 명령·셸·권한·validate·TLS 함정."""
    _need_something()
    return report.module_report_text(_PROJECT)


@mcp.tool()
@safe
def secret_report() -> str:
    """비밀 — 평문 변수·인자·인벤토리·debug 출력·no_log 누락·개인키 (값은 출력하지 않는다)."""
    _need_something()
    return report.secret_report_text(_PROJECT)


@mcp.tool()
@safe
def idempotency_report() -> str:
    """멱등성 — creates·removes·changed_when 없는 명령, 항상 changed, 압축 풀기, git HEAD, pip 고정."""
    _need_something()
    return report.idempotency_report_text(_PROJECT)


@mcp.tool()
@safe
def handler_report() -> str:
    """핸들러 — 플레이·역할별 핸들러와 notify 연결(없는 핸들러·안 쓰는 핸들러)."""
    _need_something()
    return report.handler_report_text(_PROJECT)


@mcp.tool()
@safe
def dependency_report() -> str:
    """역할·의존 — 역할 파일, requirements.yml 고정, 없는 include 파일, 묶음 밖 역할(확인)."""
    _need_something()
    return report.dependency_report_text(_PROJECT)


@mcp.tool()
@safe
def config_report() -> str:
    """ansible.cfg 와 인벤토리 — host_key_checking·remote_user·inventory 경로·SSH 인자·평문 비밀번호·root 접속."""
    _need_something()
    return report.config_report_text(_PROJECT)


@mcp.tool()
@safe
def sensitivity_report() -> str:
    """고민감 경로 — sshd·sudo·PAM·audit·SELinux/AppArmor·방화벽·마운트·sysctl·systemd·cron·커널을 건드리는 태스크."""
    _need_something()
    return report.sensitivity_report_text(_PROJECT)


@mcp.tool()
@safe
def verification_plan() -> str:
    """검증 계획 — 저장소가 가진 도구(molecule·tox·ansible-lint·Makefile·CI)로 무엇을 어떤 순서로 확인할지 (이 도구는 실행하지 않음)."""
    _need_something()
    return report.verification_text(_PROJECT)


@mcp.tool()
@safe
def audit(limit: int = 25, grouped: bool = False) -> str:
    """전체 측정 — 점수·판정(통과/주의/보류)·걸린 규칙. baseline 을 갱신하고 last 로 남긴다."""
    _need_something()
    result = audit_mod.audit_project(_PROJECT)
    _STATE["baseline"] = _STATE.get("last")
    _STATE["last"] = result
    return report.audit_text(_PROJECT, result, limit=limit, grouped=grouped)


@mcp.tool()
@safe
def findings(area: str = "", severity: str = "", limit: int = 40) -> str:
    """걸린 규칙 목록 — area(parse·yaml11·play·become·task·module·idempotency·secret·handler·dependency·config·sensitive) · severity(block·hold·warn·note)."""
    _need_something()
    if area and area not in rules_mod.AREA_ORDER:
        raise ValueError(f"그런 영역이 없습니다: {area} — {', '.join(rules_mod.AREA_ORDER)}")
    if severity and severity not in ("block", "hold", "warn", "note"):
        raise ValueError("severity 는 block · hold · warn · note 중 하나")
    result = audit_mod.audit_project(_PROJECT)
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
    """고치기 계획 — 자동으로 고칠 수 있는 것과 사람이 정해야 하는 것."""
    _need_something()
    result = audit_mod.audit_project(_PROJECT)
    return report.harden_plan_text(fix_mod.harden_plan(_PROJECT, result))


@mcp.tool()
@safe
def write_hardened_playbook(source: str, out: str, overwrite: bool = False) -> str:
    """자동 수정본을 **새 파일**로 쓰고 다시 읽어 채점한다 (원본 불변 · 있는 파일 덮어쓰기 거부).
    source 는 묶음 안 플레이북·태스크 파일 경로, out 은 새 .yml 경로."""
    _need_something()
    if source not in _PROJECT.by_rel:
        raise ValueError(f"묶음 안에 없는 파일입니다: {source} — project_report 로 경로를 확인하세요")
    target = _write_target(out)
    out_result = fix_mod.write_hardened_playbook(_PROJECT, source, target, overwrite=overwrite)
    _STATE["baseline"] = out_result["before"]
    _STATE["last"] = out_result["after"]
    lines = [f"새 파일: {out_result['path']}",
             f"자동 수정 {len(out_result['auto'])}개" + (": " + ", ".join(out_result["auto"][:12]) if out_result["auto"] else ""),
             report.compare_text(out_result["before"], out_result["after"])]
    if out_result["skipped"]:
        lines.append("건너뜀: " + "; ".join(out_result["skipped"][:5]))
    if out_result["after"].findings:
        lines.extend(report.finding_lines(out_result["after"], limit=12))
    lines.append("한계: " + " · ".join(report.LIMITATIONS[:3]))
    return "\n".join(lines)


@mcp.tool()
@safe
def compare_audits() -> str:
    """이전 기준선과 마지막 audit 을 비교 — 해결·새로 생김·남음."""
    _need_something()
    if _STATE.get("last") is None:
        _STATE["last"] = audit_mod.audit_project(_PROJECT)
    if _STATE.get("baseline") is None:
        return "이전 기준선이 없습니다 — 첫 audit 입니다. " + _STATE["last"].summary_line()
    return report.compare_text(_STATE["baseline"], _STATE["last"])


@mcp.tool()
@safe
def find_in_project(query: str, limit: int = 20) -> str:
    """불러온 파일들에서 문자열을 찾는다 (대소문자 무시, 파일:줄)."""
    _need_something()
    if not query:
        raise ValueError("찾을 문자열을 주세요")
    needle = query.lower()
    hits: list[str] = []
    for lf in _PROJECT.files:
        for number, line in enumerate(lf.text.splitlines(), start=1):
            if needle in line.lower():
                hits.append(f"{lf.rel}:{number}: {line.strip()[:120]}")
                if len(hits) >= limit:
                    break
        if len(hits) >= limit:
            break
    return "\n".join(hits) if hits else "찾지 못했습니다"


@mcp.tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 목록과 개수. area: parse·yaml11·play·become·task·module·idempotency·secret·handler·dependency·config·sensitive."""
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
    if _PROJECT.has_anything():
        result = audit_mod.audit_project(_PROJECT)
        text += "\n\n" + report.header(_PROJECT) + "\n" + result.summary_line()
    return text


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
