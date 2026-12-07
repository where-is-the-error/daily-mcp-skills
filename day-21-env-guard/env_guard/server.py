"""MCP 배선 — 열세 툴. 읽기는 파일에서, 내보내기는 새 파일에만.

    python -m env_guard.server

    {"mcpServers": {"env-guard": {
      "command": "python", "args": ["-m", "env_guard.server"],
      "env": {"ENV_GUARD_DIR": "/path/to/repo"}}}}

`ENV_GUARD_DIR` 를 주면 경로가 그 폴더 안으로 제한된다.
비밀 저장소 API 를 부르지 않고, `.env` 의 값을 출력하지 않는다.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import keys as keysmod
from . import report
from .audit import audit, compare
from .model import EXAMPLE, STORE
from .project import load_project
from .rules import RULES, all_findings

LIMITS = """이 도구가 서는 자리와 모르는 것
· 코드는 정규식으로 훑습니다 — 컴파일러가 아닙니다. `os.environ[name]` 같은 동적 키는 '없다'고 하지 않고 따로 알립니다.
· 앱을 띄우지 않습니다. 런타임에 값이 실제로 채워지는지는 모릅니다.
· 비밀 저장소 API 를 부르지 않습니다. 키 이름 목록 파일(값 없는)만 읽습니다.
· k8s 에 적용하지 않고, 매니페스트에 적힌 것만 봅니다. 저장소 밖에서 만드는 Secret 은 '모른다'고 말합니다.
· `.env` 의 값은 보고서에 나가지 않습니다 — 비밀처럼 보이는 값은 길이만 남기고 가립니다."""


mcp = MCPServer(
    name="env-guard",
    title="env-guard",
    version="0.1.0",
    instructions=(
        "배포 전에 환경변수 계약을 잽니다. open_project 로 폴더를 열고, check 로 점수·판정(통과/주의/보류)을 냅니다. "
        "key_matrix 는 키 × 층, key_detail 은 키 하나의 모든 자리, store_compare 는 비밀 저장소의 키 이름과 "
        "견본을 견줍니다. export_example 은 코드가 읽는 키로 .env.example 초안을 새 파일에만 씁니다. "
        "값은 출력하지 않고 마스킹하며, 저장소 API 를 호출하지 않습니다."
    ),
)

_STATE: dict[str, object] = {}


def safe(fn):
    """도구가 예외로 죽지 않고 '오류:' 로 답하게 한다."""
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, FileNotFoundError, KeyError, OSError) as exc:
            return f"오류: {exc}"
    return inner


def _root() -> Path | None:
    root = os.environ.get("ENV_GUARD_DIR")
    return Path(root).expanduser() if root else None


def _resolve(path: str) -> str:
    root = _root()
    p = Path(path).expanduser()
    if root and not p.is_absolute():
        p = root / p
    if root:
        try:
            p.resolve().relative_to(root.resolve())
        except ValueError:
            raise ValueError(f"{path} 는 ENV_GUARD_DIR 밖입니다")
    if not p.exists():
        raise FileNotFoundError(str(p))
    return str(p)


def _out_path(value: str, root: str) -> Path:
    """출력 경로 — 아직 없는 파일이어야 하므로 존재 검사를 하지 않는다."""
    p = Path(value).expanduser()
    if not p.is_absolute():
        p = Path(root) / p
    limit = _root()
    if limit:
        try:
            p.resolve().relative_to(limit.resolve())
        except ValueError:
            raise ValueError(f"{value} 는 ENV_GUARD_DIR 밖입니다")
    return p


def _project(path: str = "", store: str = "", env: str = ""):
    if path:
        return load_project(_resolve(path), store=_resolve(store) if store else None, env=env or None)
    cached = _STATE.get("project")
    if cached is None:
        raise ValueError("먼저 open_project 로 폴더를 여세요 (또는 path 를 주세요)")
    if env and getattr(cached, "git", {}).get("target_env") != env:
        cached.git["target_env"] = env
    return cached


@mcp.tool()
@safe
def open_project(path: str, store: str = "", env: str = "") -> str:
    """폴더(또는 파일)를 열어 층·키·읽는 자리를 센다. 이후 툴은 path 를 생략할 수 있다."""
    proj = load_project(_resolve(path), store=_resolve(store) if store else None, env=env or None)
    _STATE["project"] = proj
    lines = [report.render_layers(proj), "",
             f"코드가 읽는 키 {len(proj.used_keys())}개 · 필수 {sum(1 for u in proj.usages if u.access == 'hard')}곳",
             f"견본 키 {len(proj.doc_keys())}개 · 저장소 키 {len([e for l in proj.layers if l.kind == STORE for e in l.entries])}개"]
    return "\n".join(lines)


@mcp.tool()
@safe
def check(path: str = "", store: str = "", env: str = "", limit: int = 30, matrix: bool = False) -> str:
    """규칙 53종으로 점수·판정(통과/주의/보류)과 고칠 순서를 낸다."""
    result = audit(_project(path, store, env))
    return report.render(result, limit=limit, show_matrix=matrix)


@mcp.tool()
@safe
def find_findings(path: str = "", severity: str = "warn") -> str:
    """심각도 이상의 문제만 나열한다 (block > warn > info)."""
    order = {"block": 0, "warn": 1, "info": 2}
    limit = order.get(severity, 1)
    items = [f for f in all_findings(_project(path)) if order.get(f.severity, 3) <= limit]
    if not items:
        return "해당 심각도의 문제가 없습니다."
    return "\n".join(f"{report.SYMBOL.get(f.severity, '·')} {f.rule} {f.path}:{f.line} — {f.message}" for f in items)


@mcp.tool()
@safe
def key_matrix(path: str = "") -> str:
    """키 × 층(문서·로컬·compose·ConfigMap·Secret·워크로드·Dockerfile·저장소·코드) 행렬."""
    return report.render_matrix(audit(_project(path)))


@mcp.tool()
@safe
def key_detail(key: str, path: str = "") -> str:
    """키 하나가 어느 층 어느 줄에 있는지, 어떤 규칙에 걸렸는지. 값은 가린다."""
    return report.render_key(_project(path), key)


@mcp.tool()
@safe
def required_keys(path: str = "") -> str:
    """기본값 없이 읽는 키 — 없으면 앱이 죽는 자리."""
    result = audit(_project(path))
    return "\n".join(result.required) or "필수(기본값 없이 읽는) 키가 없습니다."


@mcp.tool()
@safe
def unused_keys(path: str = "") -> str:
    """견본에만 있고 코드가 읽지 않는 키."""
    result = audit(_project(path))
    return "\n".join(result.unused) or "읽히지 않는 견본 키가 없습니다."


@mcp.tool()
@safe
def store_compare(path: str = "", env: str = "") -> str:
    """비밀 저장소의 키 이름 목록과 견본·코드를 견준다 (값은 읽지 않는다)."""
    proj = _project(path, env=env)
    stores = [l for l in proj.layers if l.kind == STORE]
    if not stores:
        return "저장소 목록이 없습니다 — open_project 의 store 인자나 env-guard.store.json 이 필요합니다."
    lines = [report.render_store(proj), ""]
    for f in all_findings(proj):
        if f.rule.startswith("store-") or f.rule in ("declared-key-missing-in-store",):
            lines.append(f"{report.SYMBOL.get(f.severity, '·')} {f.rule} — {f.message}")
    return "\n".join(lines)


@mcp.tool()
@safe
def export_example(path: str = "", out_path: str = ".env.example", force: bool = False) -> str:
    """코드가 읽는 키로 .env.example 초안을 만든다. 있는 파일은 force 없이 덮지 않는다."""
    proj = _project(path)
    out = _out_path(out_path, proj.root)
    if out.exists() and not force:
        return f"{out} 가 이미 있습니다 — 덮어쓰지 않았습니다."
    keys = sorted(k for k in proj.used_keys() if not k.startswith("__"))
    if not keys:
        return "코드에서 읽는 키를 찾지 못했습니다."
    out.write_text(report.render_export(keys), encoding="utf-8")
    return f"{out} 에 키 {len(keys)}개를 썼습니다 (값은 비어 있음)."


@mcp.tool()
@safe
def compare_projects(before: str, after: str, store: str = "", env: str = "") -> str:
    """고치기 전/후 폴더를 견줘 점수와 해결·신규 항목을 낸다."""
    b = audit(load_project(_resolve(before), store=_resolve(store) if store else None, env=env or None))
    a = audit(load_project(_resolve(after), store=_resolve(store) if store else None, env=env or None))
    return report.render_compare(compare(b, a))


@mcp.tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 53종 (문법·계약·비밀·배포·저장소)."""
    return report.render_rules(area)


@mcp.tool()
@safe
def explain_rule(rule_id: str) -> str:
    """규칙 하나의 왜·고치기·근거."""
    return report.render_rule(rule_id)


@mcp.tool()
@safe
def overview() -> str:
    """이 서버가 무엇을 하고 무엇을 모르는지."""
    text = (
        "env-guard — 배포 전에, 이 앱이 무엇을 채워야 뜨는지 센다.\n\n"
        "1. open_project 로 폴더를 엽니다 (.env·.env.example·compose·k8s·Dockerfile·워크플로·소스).\n"
        "2. check 가 규칙 %d종으로 점수·판정을 냅니다. key_matrix 는 키 × 층, key_detail 은 키 하나.\n"
        "3. store_compare 는 비밀 저장소의 '키 이름'과 견본을 견줍니다 (값은 읽지 않습니다).\n"
        "4. export_example 은 코드가 읽는 키로 .env.example 초안을 새 파일에 씁니다.\n\n"
    ) % len(RULES)
    return text + LIMITS


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
