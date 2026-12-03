"""MCP 배선 — 열세 툴. 읽기는 파일에서, 고치기는 새 파일에만.

    python -m ci_guard.server

    {"mcpServers": {"ci-guard": {
      "command": "python", "args": ["-m", "ci_guard.server"],
      "env": {"CI_GUARD_DIR": "/path/to/repo"}}}}

`CI_GUARD_DIR` 를 주면 상대 경로가 그 폴더 안으로 제한된다.
"""

from __future__ import annotations

import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import fix as fixmod
from . import refs as refsmod
from . import report as reportmod
from . import rules as rulesmod
from .audit import audit, compare
from .model import Workflow, WorkflowError
from .parse import parse_file
from .store import Store

OVERVIEW_TEXT = """ci-guard — 워크플로를 올리기 전에 '이 워크플로가 무엇을 할 수 있는지' 잰다.

1. open_workflow 로 워크플로 파일 하나를 읽습니다 → ref.
2. check_workflow 는 규칙 58종을 돌려 점수·판정(통과/주의/보류)을 냅니다.
   find_problems 는 걸린 것만, job_report 는 잡마다 권한·환경·시크릿,
   uses_report 는 부르는 액션이 SHA 로 고정됐는지, injection_report 는 셸에 닿는 남의 값,
   secret_report 는 시크릿이 지나는 자리를 보여 줍니다.
3. fix_plan 은 기계적으로 바꿔도 뜻이 안 바뀌는 것만 골라 보여 주고(dry run),
   apply_fix 는 새 파일에 적용한 뒤 같은 규칙으로 다시 재서 비교합니다.
4. compare_workflows 로 전/후를 나란히 봅니다.

이 도구가 서는 자리
· 워크플로는 '내 토큰으로 도는 코드'입니다. 화면에는 잘 도는데 권한·시크릿·공급망이 열려 있을 수 있습니다.
· 그래서 세는 것: 트리거(누가 깨우나)·권한(GITHUB_TOKEN 이 무엇을 하나)·공급(액션을 얼마나 고정했나)·
  주입(남의 글자가 셸로 가나)·시크릿·산출물·러너.
· 고치는 것은 권한을 줄이는 두 가지뿐입니다. 액션 SHA 는 확인 없이 지어내지 않습니다.

""" + reportmod.LIMITS

mcp = MCPServer(
    name="ci-guard",
    title="ci-guard",
    version="0.1.0",
    instructions=(
        "워크플로를 올리기 전에 권한·시크릿·공급망·주입을 잽니다. open_workflow 로 읽고 "
        "check_workflow 로 규칙 58종을 돌린 뒤, injection_report·uses_report·secret_report 로 "
        "무엇이 열려 있는지 확인하고, fix_plan 으로 바꿀 것을 확인한 다음 apply_fix 로 새 파일에 씁니다. "
        "워크플로를 실행하지 않고, 액션 안쪽 코드와 태그의 실제 SHA 는 확인하지 않습니다."
    ),
)

STORE = Store()


def _root() -> Path | None:
    root = os.environ.get("CI_GUARD_DIR")
    return Path(root).expanduser() if root else None


def _path(value: str) -> str:
    root = _root()
    p = Path(value).expanduser()
    if root is not None and not p.is_absolute():
        p = root / p
        resolved = p.resolve()
        if root.resolve() not in resolved.parents and resolved != root.resolve():
            raise WorkflowError(f"{value} 는 CI_GUARD_DIR 밖입니다")
    return str(p)


def _fail(exc: Exception) -> str:
    return f"오류: {exc}"


def _get(ref: str) -> Workflow:
    return STORE.get(ref)


@mcp.tool()
def open_workflow(path: str) -> str:
    """워크플로 파일 하나를 읽고 ref 를 돌려줍니다. 원본은 쓰지 않습니다."""
    try:
        workflow = parse_file(_path(path))
    except (WorkflowError, OSError) as exc:
        return _fail(exc)
    ref = STORE.put(workflow)
    lines = [f"ref {ref} — {reportmod.header(audit(workflow))}"]
    if workflow.parse_error:
        lines.append(f"  읽지 못했습니다: {workflow.parse_error}")
    return "\n".join(lines)


@mcp.tool()
def check_workflow(ref: str, severity: str = "info") -> str:
    """규칙 58종으로 점수·판정(통과/주의/보류)을 냅니다. severity=block|warn|info."""
    try:
        workflow = _get(ref)
    except KeyError as exc:
        return _fail(exc)
    return reportmod.render_audit(audit(workflow), severity=severity)


@mcp.tool()
def find_problems(ref: str, severity: str = "block") -> str:
    """걸린 규칙만 보여 줍니다 (기본: 막음 등급)."""
    try:
        workflow = _get(ref)
    except KeyError as exc:
        return _fail(exc)
    result = audit(workflow)
    if not result.findings:
        return f"{workflow.filename()} — 걸린 규칙이 없습니다 (점수 {result.score}, 판정 {result.verdict})"
    return reportmod.render_audit(result, severity=severity)


@mcp.tool()
def job_report(ref: str) -> str:
    """잡마다 실행 환경·권한·시간 제한·시크릿·단계."""
    try:
        return reportmod.render_jobs(audit(_get(ref)))
    except KeyError as exc:
        return _fail(exc)


@mcp.tool()
def uses_report(ref: str) -> str:
    """부르는 액션과 고정 방식(SHA·태그·브랜치), 고정 안 된 것 수."""
    try:
        return reportmod.render_uses(audit(_get(ref)))
    except KeyError as exc:
        return _fail(exc)


@mcp.tool()
def injection_report(ref: str) -> str:
    """run 안의 ${{ }} 자리 — 출처 분류와 따옴표 상태, 그 줄."""
    try:
        return reportmod.render_injection(audit(_get(ref)))
    except KeyError as exc:
        return _fail(exc)


@mcp.tool()
def secret_report(ref: str) -> str:
    """secrets.NAME 이 적힌 자리와 트리거에 따른 위험."""
    try:
        return reportmod.render_secrets(audit(_get(ref)))
    except KeyError as exc:
        return _fail(exc)


@mcp.tool()
def rule_catalog(domain: str = "") -> str:
    """규칙 58종의 뜻·문제 아닌 때·고치는 방법."""
    return reportmod.render_catalog(domain=domain)


@mcp.tool()
def explain_rule(rule_id: str) -> str:
    """규칙 하나의 뜻·문제 아닌 때·고치는 방법."""
    rule = rulesmod.BY_ID.get(rule_id)
    if rule is None:
        return f"오류: {rule_id} 라는 규칙이 없습니다"
    return reportmod.render_rule(rule)


@mcp.tool()
def fix_plan(ref: str) -> str:
    """자동으로 바꿀 수 있는 것(권한)과, 사람이 확인해야 하는 것(SHA)을 나눠 보여 줍니다."""
    try:
        workflow = _get(ref)
    except KeyError as exc:
        return _fail(exc)
    return fixmod.render_plan(fixmod.plan(workflow))


@mcp.tool()
def apply_fix(ref: str, out_path: str, only: str = "") -> str:
    """새 파일에 고치기를 적용하고, 다시 읽어 잡 구성과 점수를 확인합니다."""
    try:
        workflow = _get(ref)
    except KeyError as exc:
        return _fail(exc)
    only_list = [x.strip() for x in only.split(",") if x.strip()] or None
    try:
        result = fixmod.apply_file(workflow.path, _path(out_path), only=only_list)
    except (fixmod.FixError, OSError, WorkflowError) as exc:
        return _fail(exc)
    new_ref = STORE.put(parse_file(str(result.out_path)))
    return f"{result.render()}\n\n새 ref: {new_ref}"


@mcp.tool()
def compare_workflows(before_ref: str, after_ref: str) -> str:
    """고치기 전/후를 같은 규칙으로 다시 재서 비교합니다."""
    try:
        before = audit(_get(before_ref))
        after = audit(_get(after_ref))
    except KeyError as exc:
        return _fail(exc)
    return reportmod.render_compare(before, after)


@mcp.tool()
def overview() -> str:
    """이 서버가 무엇을 하고 무엇을 못 하는지, 툴 목록."""
    tools = ("open_workflow · check_workflow · find_problems · job_report · uses_report · "
             "injection_report · secret_report · rule_catalog · explain_rule · "
             "fix_plan · apply_fix · compare_workflows · overview")
    return OVERVIEW_TEXT + f"\n툴 {len(tools.split(' · '))}개: {tools}\n규칙 {len(rulesmod.CATALOG)}종"


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
