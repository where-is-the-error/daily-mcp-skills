"""MCP 배선 — 열여덟 툴. 원본은 읽기만 하고, apply_plan 만 새 폴더에 쓴다.

    python -m i18n_guard.server

    {"mcpServers": {"i18n-guard": {
      "command": "python", "args": ["-m", "i18n_guard.server"],
      "env": {"I18N_GUARD_DIR": "/path/to/locales"}}}}

`I18N_GUARD_DIR` 를 주면 경로가 그 폴더 안으로 제한된다. 네트워크를 쓰지 않는다.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import report, rules as rulebook
from .audit import audit, compare
from .fix import apply_plan as run_apply
from .fix import build_plan
from .loader import load_catalog

mcp = MCPServer(
    name="i18n-guard",
    title="i18n-guard",
    version="0.1.0",
    instructions=(
        "번역 파일을 배포하기 전에 잽니다. open_catalog 로 폴더를 열고 release_gate 로 "
        "점수·판정(통과/주의/보류)을 냅니다. 번역률이 아니라 String Catalog 상태(new/fuzzy), "
        "자리표시자·ICU·복수형 구조, 용어집, UI 길이를 봅니다. fix_plan 은 빠진 키만 "
        "원문으로 채우는 계획을, apply_plan 은 새 폴더에 적용한 뒤 기존 번역 손실 0을 확인합니다."
    ),
)

_STATE: dict[str, object] = {}


def safe(fn):
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, FileNotFoundError, KeyError, OSError) as exc:
            return f"오류: {exc}"
    return inner


def _root() -> Path | None:
    root = os.environ.get("I18N_GUARD_DIR")
    return Path(root).expanduser().resolve() if root else None


def _resolve(path: str) -> str:
    root = _root()
    candidate = Path(path).expanduser()
    if root and not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if root:
        try:
            resolved.relative_to(root)
        except ValueError:
            raise ValueError(f"{path} 는 I18N_GUARD_DIR 밖입니다")
    if not resolved.exists():
        raise FileNotFoundError(str(resolved))
    return str(resolved)


def _output(path: str) -> str:
    root = _root()
    candidate = Path(path).expanduser()
    if root and not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if root:
        try:
            resolved.relative_to(root)
        except ValueError:
            raise ValueError(f"{path} 는 I18N_GUARD_DIR 밖입니다")
    return str(resolved)


def _open(path: str, source: str = "", glossary: str = "", budgets: str = ""):
    catalog = load_catalog(_resolve(path), source=source,
                           glossary=_resolve(glossary) if glossary else "",
                           budgets=_resolve(budgets) if budgets else "")
    _STATE["catalog"] = catalog
    _STATE.pop("audit", None)
    return catalog


def _catalog():
    catalog = _STATE.get("catalog")
    if catalog is None:
        raise ValueError("먼저 open_catalog 로 번역 폴더를 여세요")
    return catalog


def _audit():
    catalog = _catalog()
    if _STATE.get("audit") is None or _STATE.get("audit_for") is not catalog:
        _STATE["audit"] = audit(catalog)
        _STATE["audit_for"] = catalog
    return _STATE["audit"]


@mcp.tool()
@safe
def open_catalog(path: str, source: str = "", glossary: str = "", budgets: str = "") -> str:
    """번역 폴더를 연다. glossary/budgets 는 JSON 경로(선택). 이후 툴은 path 생략 가능."""
    catalog = _open(path, source, glossary, budgets)
    summary = catalog.summary()
    lines = [f"열었습니다: {summary['root']}",
             f"소스 {summary['source']} · 로케일 {summary['locales']} "
             f"({', '.join(catalog.locales)})",
             f"메시지 {summary['messages']:,}개 · 파일 {summary['files']}개 · "
             f"형식 {', '.join(summary['formats'])}"]
    if catalog.glossary:
        lines.append(f"용어집 {len(catalog.glossary.get('terms', []))}개 항목")
    if catalog.budgets:
        lines.append("길이 예산 적용")
    for note in catalog.notes[:5]:
        lines.append(f"  · {note}")
    return "\n".join(lines)


@mcp.tool()
@safe
def release_gate(path: str = "", limit: int = 12) -> str:
    """점수·판정·영향별 요약. path 를 주면 그 폴더를 연다."""
    if path:
        _open(path)
    return report.render_summary(_audit(), limit=limit)


@mcp.tool()
@safe
def list_locales() -> str:
    """로케일별 번역·누락·빈 값·원문과 같은 값·번역률."""
    return report.render_locales(_audit())


@mcp.tool()
@safe
def find_problems(severity: str = "", rule: str = "", locale: str = "", key: str = "",
                  limit: int = 50) -> str:
    """발견을 심각도(block/warn/info)·규칙·로케일·키로 걸러 한 줄씩."""
    result = _audit()
    items = result.filtered(severity=severity, rule=rule, locale=locale, key=key)
    return report.render_findings(result, items, limit=limit)


@mcp.tool()
@safe
def inspect_key(key: str) -> str:
    """키 하나의 원문·로케일별 번역·상태·발견."""
    return report.render_key(_audit(), key)


@mcp.tool()
@safe
def state_report() -> str:
    """String Catalog new/needs_review/stale, gettext fuzzy/untranslated/obsolete."""
    return report.render_states(_audit())


@mcp.tool()
@safe
def placeholder_report() -> str:
    """자리표시자·ICU·HTML·URL·줄바꿈·공백 문제만."""
    return report.render_placeholders(_audit())


@mcp.tool()
@safe
def plural_report() -> str:
    """로케일별 CLDR 복수형 범주와 복수형 문제."""
    return report.render_plural(_audit())


@mcp.tool()
@safe
def glossary_report() -> str:
    """용어집과 어긋난 번역."""
    return report.render_glossary(_audit())


@mcp.tool()
@safe
def length_report() -> str:
    """UI 길이 예산을 넘은 번역."""
    return report.render_length(_audit())


@mcp.tool()
@safe
def consistency_report() -> str:
    """같은 원문을 다르게 번역, 여러 언어가 같은 문장."""
    return report.render_consistency(_audit())


@mcp.tool()
@safe
def fix_plan(limit: int = 20) -> str:
    """빠진 키 추가 계획 + 손으로 고칠 규칙 목록."""
    return report.render_fix_plan(build_plan(_catalog()), limit=limit)


@mcp.tool()
@safe
def apply_plan(out: str, limit: int = 20) -> str:
    """새 폴더에 '빠진 키'만 원문으로 추가하고, 다시 감사해 손실 0을 확인한다."""
    result = run_apply(_catalog(), _output(out))
    text = report.render_apply(result)
    if limit and len(result.plan) > limit:
        text += f"\n계획 {len(result.plan):,}건 중 {limit}건만 표시했다."
    return text


@mcp.tool()
@safe
def compare_catalogs(before: str, after: str) -> str:
    """고치기 전/후 폴더 — 점수·해결된 규칙·잃은 번역."""
    first = audit(load_catalog(_resolve(before)))
    second = audit(load_catalog(_resolve(after), source=first.catalog.source_locale))
    return report.render_compare(compare(first, second))


@mcp.tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 목록 — 영역(커버리지/상태/구조/복수형/용어/길이/형식/일관성)별."""
    return report.render_rules(area)


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나의 뜻·이유·고치는 법."""
    return report.render_rule(rule)


@mcp.tool()
@safe
def overview() -> str:
    """카탈로그 요약과 이 도구가 모르는 것."""
    return report.render_overview(_catalog(), _audit())


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
