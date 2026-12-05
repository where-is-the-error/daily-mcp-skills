"""MCP 배선 — 열여섯 툴. 읽기는 파일에서, 고치기는 새 파일에만.

    python -m docker_guard.server

    {"mcpServers": {"docker-guard": {
      "command": "python", "args": ["-m", "docker_guard.server"],
      "env": {"DOCKER_GUARD_DIR": "/path/to/repo"}}}}

`DOCKER_GUARD_DIR` 를 주면 상대 경로가 그 폴더 안으로 제한된다.
"""

from __future__ import annotations

import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import fix as fixmod
from . import report as reportmod
from . import rules as rulesmod
from .audit import audit_context, audit_dockerfile, audit_image, compare
from .dockerfile import parse_file
from .model import GuardError
from .store import Store

OVERVIEW_TEXT = """docker-guard — 빌드하기 전에 '이 이미지가 무엇을 담게 되는지' 잰다.

1. open_dockerfile 로 Dockerfile 하나를 읽습니다 (context 를 함께 주면 컨텍스트까지).
   open_context 는 폴더가 데몬으로 무엇을 보내는지, open_image 는 docker save tar 를 읽습니다.
2. check 는 규칙 %d종을 돌려 점수·판정(통과/주의/보류)을 냅니다.
   find_problems 는 걸린 것만, context_report 는 보내지는 파일, secret_report 는 비밀 후보(값은 숨김),
   layer_report 는 레이어와 '지웠지만 남은 파일', image_config 는 이미지 설정을 보여 줍니다.
3. fix_plan 은 뜻이 안 바뀌는 것(패키지 관리자 플래그)만 골라 보여 주고,
   apply_fix 는 새 파일에 적용한 뒤 같은 규칙으로 다시 재서 비교합니다.
   write_dockerignore 는 지금 폴더에 실제로 걸리는 패턴만으로 .dockerignore 후보를 만듭니다.
4. compare_reports 로 전/후를 나란히 봅니다.

이 도구가 서는 자리
· 이미지는 한 번 만들어지면 지운 파일도 안에 남습니다. 빌드 전에 '무엇이 들어갈지'를 보는 자리가 없습니다.
· 그래서 세는 것: 기반 이미지(태그·다이제스트·EOL)·사용자(root)·비밀(ARG·ENV·명령·파일·레이어)·
  컨텍스트(.dockerignore·.git·부산물)·설치(apt·pip·curl)·레이어(다른 RUN 에서 지운 것)·실행(CMD·시그널).
· 고치는 것은 패키지 관리자 플래그와 .dockerignore 뿐입니다. USER·비밀은 사람이 판단합니다.

""" % len(rulesmod.CATALOG) + reportmod.LIMITS

mcp = MCPServer(
    name="docker-guard",
    title="docker-guard",
    version="0.1.0",
    instructions=(
        "빌드하기 전에 Dockerfile·빌드 컨텍스트·이미지 tar 를 재서 이 이미지가 무엇을 담는지 확인합니다. "
        "open_dockerfile/open_context/open_image 로 열고 check 로 규칙을 돌린 뒤, "
        "context_report·secret_report·layer_report 로 근거를 보고, fix_plan → apply_fix 로 새 파일에 고칩니다. "
        "빌드·실행·네트워크는 하지 않고, 비밀값은 출력하지 않습니다."
    ),
)

STORE = Store()


def _root() -> Path | None:
    root = os.environ.get("DOCKER_GUARD_DIR")
    return Path(root).expanduser() if root else None


def _path(value: str) -> str:
    root = _root()
    p = Path(value).expanduser()
    if root is not None and not p.is_absolute():
        p = root / p
        resolved = p.resolve()
        if root.resolve() not in resolved.parents and resolved != root.resolve():
            raise GuardError(f"{value} 는 DOCKER_GUARD_DIR 밖입니다")
    return str(p)


def _fail(exc: Exception) -> str:
    return f"오류: {exc}"


@mcp.tool()
def open_dockerfile(path: str, context: str = "") -> str:
    """Dockerfile 하나를 읽고 ref 를 돌려줍니다. context 를 주면 그 폴더가 보내지는 것까지 읽습니다."""
    try:
        df_ref, df = STORE.open_dockerfile(_path(path), _path(context) if context else None)
    except (GuardError, OSError) as exc:
        return _fail(exc)
    audit = audit_dockerfile(df, df.context)
    return f"ref {df_ref} — {reportmod.header(audit)}"


@mcp.tool()
def open_context(path: str) -> str:
    """폴더를 훑어 `docker build .` 이 무엇을 보내는지 셉니다 (.dockerignore 적용)."""
    try:
        ref, ctx = STORE.open_context(_path(path))
    except (GuardError, OSError) as exc:
        return _fail(exc)
    return f"ref {ref} — {reportmod.header(audit_context(ctx))}"


@mcp.tool()
def open_image(path: str) -> str:
    """docker save tar / OCI 레이아웃 이미지를 읽고 ref 를 돌려줍니다."""
    try:
        ref, img = STORE.open_image(_path(path))
    except (GuardError, OSError, ValueError) as exc:
        return _fail(exc)
    return f"ref {ref} — {reportmod.header(audit_image(img))}"


def _audit(ref: str):
    item = STORE.get(ref)
    from .model import Context, Dockerfile, Image
    if isinstance(item, Dockerfile):
        return audit_dockerfile(item, item.context)
    if isinstance(item, Image):
        return audit_image(item)
    if isinstance(item, Context):
        return audit_context(item)
    raise KeyError(f"{ref} 를 검사할 수 없습니다")


@mcp.tool()
def check(ref: str, severity: str = "info") -> str:
    """규칙 58종으로 점수·판정(통과/주의/보류)을 냅니다. severity=block|warn|info."""
    try:
        return reportmod.render_audit(_audit(ref), severity=severity)
    except KeyError as exc:
        return _fail(exc)


@mcp.tool()
def find_problems(ref: str) -> str:
    """걸린 규칙만 보여 줍니다."""
    try:
        return reportmod.render_findings(_audit(ref))
    except KeyError as exc:
        return _fail(exc)


@mcp.tool()
def context_report(ref: str) -> str:
    """보내지는 파일·가장 큰 파일·비밀 이름 파일·부산물·후보 .dockerignore 효과."""
    try:
        ctx = STORE.get_context(ref)
    except KeyError as exc:
        return _fail(exc)
    return reportmod.render_context(ctx)


@mcp.tool()
def secret_report(ref: str) -> str:
    """비밀 후보 — 이름·자리·줄만. 값은 출력하지 않습니다."""
    try:
        return reportmod.render_secrets(_audit(ref))
    except KeyError as exc:
        return _fail(exc)


@mcp.tool()
def layer_report(ref: str) -> str:
    """레이어별 크기·파일 수·created_by, 그리고 지웠지만 앞 레이어에 남은 파일."""
    try:
        img = STORE.get_image(ref)
    except KeyError as exc:
        return _fail(exc)
    return reportmod.render_layers(img)


@mcp.tool()
def image_config(ref: str) -> str:
    """이미지 config — User·Entrypoint·Cmd·Env(비밀은 값 숨김)."""
    try:
        img = STORE.get_image(ref)
    except KeyError as exc:
        return _fail(exc)
    return reportmod.render_image_config(img)


@mcp.tool()
def fix_plan(ref: str) -> str:
    """자동으로 바꿀 수 있는 것과, 사람이 판단해야 하는 것을 나눠 보여 줍니다."""
    try:
        df = STORE.get_dockerfile(ref)
    except KeyError as exc:
        return _fail(exc)
    changes = fixmod.plan(df)
    lines = [f"{df.filename()} — 자동으로 바꿀 것 {len(changes)}개"]
    for change in changes:
        lines.append(f"  · {change.rule_id} (줄 {change.line})")
        lines.append(f"    - {change.before}")
        lines.append(f"    + {change.after}")
    if not changes:
        lines.append("  (없음)")
    manual = fixmod.manual_suggestions(df)
    if manual:
        lines += ["", f"사람이 판단할 것 {len(manual)}개"]
        lines += [f"  · {item}" for item in manual[:20]]
    return "\n".join(lines)


@mcp.tool()
def apply_fix(ref: str, out_path: str, only: str = "") -> str:
    """새 파일에 고치기를 적용하고, 다시 읽어 점수와 '잃은 것'을 확인합니다."""
    try:
        df = STORE.get_dockerfile(ref)
    except KeyError as exc:
        return _fail(exc)
    only_list = [x.strip() for x in only.split(",") if x.strip()] or None
    try:
        result = fixmod.apply_file(df.path, _path(out_path), only=only_list)
    except (GuardError, OSError) as exc:
        return _fail(exc)
    new_ref = STORE.put("df", parse_file(str(result.out_path)))
    return f"{result.render()}\n\n새 ref: {new_ref}"


@mcp.tool()
def write_dockerignore(ref: str, out_path: str) -> str:
    """지금 컨텍스트에 실제로 걸리는 패턴만으로 .dockerignore 후보를 만듭니다."""
    try:
        ctx = STORE.get_context(ref)
    except KeyError as exc:
        return _fail(exc)
    try:
        stats = fixmod.write_dockerignore(ctx, _path(out_path))
    except (GuardError, OSError) as exc:
        return _fail(exc)
    return (f"{stats['path']} 에 썼습니다 — 패턴 {len(stats['patterns'])}개\n"
            f"파일 {stats['files_before']} → {stats['files_after']} · "
            f"{stats['bytes_before'] / 1024:.0f}KB → {stats['bytes_after'] / 1024:.0f}KB\n"
            f"비밀 이름 파일 남음 {stats['secrets_left']}개")


@mcp.tool()
def compare_reports(before_ref: str, after_ref: str) -> str:
    """고치기 전/후를 같은 규칙으로 다시 재서 비교합니다."""
    try:
        return reportmod.render_compare(compare(_audit(before_ref), _audit(after_ref)))
    except KeyError as exc:
        return _fail(exc)


@mcp.tool()
def rule_catalog(area: str = "") -> str:
    """규칙 58종의 뜻·고치는 방법 (area: 기반·사용자·비밀·컨텍스트·설치·레이어·실행·이미지)."""
    return reportmod.render_catalog(area=area)


@mcp.tool()
def explain_rule(rule_id: str) -> str:
    """규칙 하나의 뜻·왜 문제인지·고치는 방법."""
    rule = rulesmod.BY_ID.get(rule_id)
    if rule is None:
        return f"오류: {rule_id} 라는 규칙이 없습니다"
    return reportmod.render_rule(rule)


@mcp.tool()
def overview() -> str:
    """이 서버가 무엇을 하고 무엇을 못 하는지, 툴 목록."""
    tools = ("open_dockerfile · open_context · open_image · check · find_problems · context_report · "
             "secret_report · layer_report · image_config · fix_plan · apply_fix · write_dockerignore · "
             "compare_reports · rule_catalog · explain_rule · overview")
    return OVERVIEW_TEXT + f"\n툴 {len(tools.split(' · '))}개: {tools}\n규칙 {len(rulesmod.CATALOG)}종"


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
