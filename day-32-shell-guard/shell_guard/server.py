"""MCP 배선 — 열아홉 툴. 스크립트는 읽기만 하고, 고친 결과만 새 파일로 쓴다.

    python -m shell_guard.server

    {"mcpServers": {"shell-guard": {
      "command": "python", "args": ["-m", "shell_guard.server"],
      "env": {"SHELL_GUARD_DIR": "/path/to/scripts"}}}}

`SHELL_GUARD_DIR` 를 주면 경로가 그 폴더 밖으로 나가지 않는다.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import report
from . import rules as rules_mod
from .workspace import Workspace

mcp = MCPServer(
    name="shell-guard",
    title="shell-guard",
    version="0.1.0",
    instructions=(
        "셸 스크립트를 실행하기 전에 읽습니다. open_script 로 파일을, open_snippet 으로 한 줄을 "
        "열고 audit_script 로 점수·판정(통과/주의/보류)을 봅니다. list_commands 는 셸 문자열이 "
        "아니라 argv 로 무엇이 실행되는지, argv_preview 는 변수 값을 넣었을 때 인자가 몇 개가 "
        "되는지 보여 줍니다. danger_report·quote_report·flow_report·cleanup_report·"
        "port_report·contract_report·secret_report 는 영역별입니다. fix_plan 은 자동으로 고칠 "
        "것과 사람이 판단할 것을 나누고, write_fixed_script 는 고친 스크립트를 새 파일로 써서 "
        "스스로 다시 잽니다(원본 덮어쓰기 거부). 판정하지 못한 것은 통과로 바꾸지 않습니다."
    ),
)

_STATE: dict[str, Workspace] = {}


def safe(fn):
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, FileNotFoundError, KeyError, OSError) as exc:
            return f"오류: {exc}"
    return inner


def _root() -> Path | None:
    root = os.environ.get("SHELL_GUARD_DIR")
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
            raise ValueError(f"{path} 는 SHELL_GUARD_DIR 밖입니다")
    if not resolved.exists():
        raise FileNotFoundError(str(resolved))
    if resolved.is_dir():
        raise ValueError(f"{path} 는 폴더입니다 — 파일을 주세요")
    return resolved


def _ws(name: str = "default") -> Workspace:
    if name not in _STATE:
        _STATE[name] = Workspace()
    return _STATE[name]


@mcp.tool()
@safe
def open_script(path: str, session: str = "default") -> str:
    """셸 스크립트 하나를 연다. 줄 수·명령 수·셔뱅·셸 요구를 요약한다."""
    resolved = _resolve(path)
    workspace = _ws(session)
    workspace.open_file(str(resolved))
    audit = workspace.audit
    lines = [f"열었습니다 — {resolved.name}",
             report.header(audit),
             f"함수 {len(audit.script.functions)}개 · 히어독 {len(audit.script.heredocs)}개 · "
             f"set {', '.join(flag.flag for flag in audit.script.set_flags) or '없음'}"]
    if audit.script.errors:
        lines.append("읽기 오류: " + "; ".join(audit.script.errors))
    return "\n".join(lines)


@mcp.tool()
@safe
def open_snippet(text: str, session: str = "default") -> str:
    """한 줄(또는 붙여 넣은 조각)을 연다 — 실행 전에 묻는 용도."""
    workspace = _ws(session)
    workspace.open_text(text, "(조각)")
    audit = workspace.audit
    return "\n".join([report.header(audit), report.summary(audit)])


@mcp.tool()
@safe
def script_report(session: str = "default") -> str:
    """연 스크립트의 요약 — 점수·판정·영역별 개수."""
    workspace = _ws(session)
    audit = workspace.audit
    return "\n".join([report.header(audit), report.summary(audit), "",
                      report.area_table(audit)])


@mcp.tool()
@safe
def list_commands(session: str = "default", limit: int = 60) -> str:
    """줄마다 실제로 실행되는 argv — 셸 문자열이 아니라 인자 배열로."""
    workspace = _ws(session)
    rows = []
    for seg in workspace.audit.script.segments:
        if seg.is_control or not seg.argv:
            continue
        command, args = seg.effective()
        rows.append(f"{seg.line:>3}  {command or '(할당)'} "
                    + " ".join(word.raw for word in args))
        if len(rows) >= limit:
            break
    return "\n".join(rows) or "명령이 없습니다."


@mcp.tool()
@safe
def argv_preview(values: str = "", session: str = "default") -> str:
    """변수 값을 넣었을 때 인자가 몇 개가 되는지 — 값은 JSON `{"DIR": "/tmp/a b"}`."""
    workspace = _ws(session)
    if values:
        workspace.set_values_json(values)
    return workspace.argv()


@mcp.tool()
@safe
def audit_script(limit: int = 6, session: str = "default") -> str:
    """점수·판정과 영역별 걸린 것."""
    workspace = _ws(session)
    audit = workspace.audit
    return "\n".join([report.summary(audit), "", report.findings(audit, None, limit),
                      "", report.LIMITS])


@mcp.tool()
@safe
def danger_report(limit: int = 8, session: str = "default") -> str:
    """지우고 여는 것 — rm -rf·curl|sh·eval·dd·chmod 777."""
    return report.findings(_ws(session).audit, ["danger"], limit)


@mcp.tool()
@safe
def quote_report(limit: int = 8, session: str = "default") -> str:
    """인용 — 이 단어가 몇 개의 인자가 되는가."""
    return report.findings(_ws(session).audit, ["quote"], limit)


@mcp.tool()
@safe
def flow_report(limit: int = 8, session: str = "default") -> str:
    """흐름 — set -e 가 꺼지는 자리, 파이프와 서브셸."""
    return report.findings(_ws(session).audit, ["flow"], limit)


@mcp.tool()
@safe
def cleanup_report(limit: int = 8, session: str = "default") -> str:
    """정리 — 실패했을 때 남는 것, trap."""
    return report.findings(_ws(session).audit, ["cleanup"], limit)


@mcp.tool()
@safe
def port_report(limit: int = 8, session: str = "default") -> str:
    """이식성 — 어느 기계에서 깨지는가."""
    return report.findings(_ws(session).audit, ["port"], limit)


@mcp.tool()
@safe
def contract_report(limit: int = 8, session: str = "default") -> str:
    """모양 — --help·종료 코드·스트림."""
    return report.findings(_ws(session).audit, ["contract"], limit)


@mcp.tool()
@safe
def secret_report(limit: int = 8, session: str = "default") -> str:
    """비밀 — 값이 어디로 새는가."""
    return report.findings(_ws(session).audit, ["secret"], limit)


@mcp.tool()
@safe
def fix_plan(session: str = "default") -> str:
    """자동으로 고칠 것과 사람이 판단할 것."""
    workspace = _ws(session)
    result = workspace.prepared
    lines = [f"자동 {len(result.changes)}곳 · 규칙 {result.auto_count}종",
             f"사람이 판단 {len(result.manual)}종: " + (", ".join(result.manual) or "없음")]
    for change in result.changes:
        lines.append(f"  {change.line}행 {rules_mod.RULES[change.rule].title}")
        lines.append(f"    전 {change.before.strip()}")
        lines.append(f"    후 {change.after.strip()}")
    return "\n".join(lines)


@mcp.tool()
@safe
def write_fixed_script(output: str, session: str = "default") -> str:
    """고친 스크립트를 새 파일로 쓰고, 그 파일을 다시 재서 전/후를 보여 준다."""
    workspace = _ws(session)
    target = workspace.write_fixed(output)
    comparison = workspace.compare_with(str(target))
    return "\n".join([f"썼습니다 — {target}", report.compare_report(comparison),
                      "", report.LIMITS])


@mcp.tool()
@safe
def compare_scripts(other: str, session: str = "default") -> str:
    """다른 파일과 비교 — 해결된 규칙·남은 규칙·사라진 줄."""
    workspace = _ws(session)
    comparison = workspace.compare_with(str(_resolve(other)))
    return report.compare_report(comparison)


@mcp.tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 목록. area 는 head·quote·danger·flow·cleanup·port·contract·secret."""
    return report.catalog(area)


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나의 뜻·괜찮은 때·고치는 법."""
    return report.explain(rule)


@mcp.tool()
@safe
def overview() -> str:
    """이 서버가 무엇을 하고 무엇을 하지 않는지."""
    return overview_text()


def overview_text() -> str:
    return (
        "shell-guard — 셸 스크립트를 실행하기 전에 '실제로 무엇을 하는지'를 재는 MCP.\n"
        f"규칙 {len(rules_mod.RULES)}종({len(rules_mod.AREA_ORDER)}영역) · 툴 19개 · "
        "POSIX 셸 토크나이저로 인용·확장·연산자를 직접 읽는다.\n"
        "점수: 막음 -25 · 주의 -8 · 참고 0 · 판정: 막음이 있으면 보류.\n"
        "고치는 것은 셔뱅·set·인용·read -r·local 분리·mktemp trap 뿐이고, 나머지는 사람이 판단합니다.\n"
        "한계: 실행해 보지 않습니다. 변수 값·글롭이 맞는 파일·네트워크·권한·source 안쪽은 "
        "판정하지 않습니다."
    )


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
