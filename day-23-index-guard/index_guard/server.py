"""MCP 배선 — 열다섯 툴. 읽기만 하고, 파일을 고치지 않는다.

    python -m index_guard.server

    {"mcpServers": {"index-guard": {
      "command": "python", "args": ["-m", "index_guard.server"],
      "env": {"INDEX_GUARD_DIR": "/path/to/site"}}}}

`INDEX_GUARD_DIR` 를 주면 경로가 그 폴더 안으로 제한된다. 이 서버는 네트워크를 쓰지 않고,
검색엔진에 아무것도 보내지 않는다 — 로컬 사본만 읽는다.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import report, rules as rulebook
from .audit import audit_site, compare, resolve
from .entities import page_problems
from .loader import load_site
from .page import collect_entities
from .vocab import load_vocab

mcp = MCPServer(
    name="index-guard",
    title="index-guard",
    version="0.1.0",
    instructions=(
        "올리기 전에 '검색이 이 글을 아는지' 잽니다. open_site 로 폴더를 열고, check 로 점수·판정"
        "(통과/주의/보류)을 냅니다. resolve_url 은 URL 하나가 발견(사이트맵)→허락(robots·meta)"
        "→이해(JSON-LD)를 어떻게 지나가는지 보여 줍니다. list_sitemaps·sitemap_stats·robots_test·"
        "list_entities·validate_entity·cross_check 로 층별로 보고, fix_plan 으로 고칠 순서를 냅니다. "
        "파일은 고치지 않습니다."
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
    root = os.environ.get("INDEX_GUARD_DIR")
    return Path(root).expanduser() if root else None


def _resolve(path: str) -> str:
    root = _root()
    candidate = Path(path).expanduser()
    if root and not candidate.is_absolute():
        candidate = root / candidate
    if root:
        try:
            candidate.resolve().relative_to(root.resolve())
        except ValueError:
            raise ValueError(f"{path} 는 INDEX_GUARD_DIR 밖입니다")
    if not candidate.exists():
        raise FileNotFoundError(str(candidate))
    return str(candidate)


def _open(path: str, host: str = ""):
    site = load_site(_resolve(path), host=host or None)
    _STATE["site"] = site
    _STATE.pop("audit", None)
    return site


def _site(host: str = ""):
    site = _STATE.get("site")
    if site is None:
        raise ValueError("먼저 open_site 로 사이트 폴더를 여세요 (또는 path 를 주세요)")
    return site


def _audit(site=None):
    site = site or _site()
    cached = _STATE.get("audit")
    if cached is None or _STATE.get("audit_site") is not site:
        cached = audit_site(site)
        _STATE["audit"] = cached
        _STATE["audit_site"] = site
    return cached


@mcp.tool()
@safe
def open_site(path: str, host: str = "") -> str:
    """사이트 폴더(사이트맵·robots.txt·pages/)를 연다. 이후 툴은 path 를 생략할 수 있다."""
    site = _open(path, host)
    summary = site.summary()
    lines = [f"열었습니다: {site.root}",
             f"호스트 {site.host}",
             f"사이트맵 {summary['sitemaps']}개 · URL {summary['urls']:,}개 · "
             f"페이지 {summary['pages']}개 · 엔티티 {summary['entities']}개"]
    if site.robots_text is None:
        lines.append("robots.txt 없음 — 전부 허용")
    else:
        lines.append(f"robots.txt {len(site.robots_text)}자")
    broken = [d.rel for d in site.sitemaps if d.kind in ("html", "error", "root")]
    if broken:
        lines.append(f"읽지 못한 사이트맵 {len(broken)}개: {', '.join(broken[:4])}")
    return "\n".join(lines)


@mcp.tool()
@safe
def check(path: str = "", host: str = "", limit: int = 12) -> str:
    """점수(0~100)·판정(통과/주의/보류)·발견을 낸다. path 를 주면 그 폴더를 연다."""
    if path:
        _open(path, host)
    return report.render_summary(_audit(), limit=limit)


@mcp.tool()
@safe
def find_findings(severity: str = "", rule: str = "", area: str = "", limit: int = 50) -> str:
    """발견을 severity(block/warn/info)·규칙 id·영역(발견/색인/이해/연결)으로 걸러 한 줄씩."""
    result = _audit()
    items = result.findings
    if severity:
        items = [f for f in items if f.severity == severity]
    if rule:
        items = [f for f in items if f.rule == rule]
    if area:
        items = [f for f in items if f.area == area]
    if not items:
        return "조건에 맞는 발견이 없습니다."
    lines = [report.finding_line(f) for f in items[: max(1, limit)]]
    if len(items) > limit:
        lines.append(f"... 외 {len(items) - limit}건")
    return "\n".join(lines)


@mcp.tool()
@safe
def resolve_url(url: str, user_agent: str = "Googlebot") -> str:
    """URL 하나가 발견→색인→이해를 어떻게 지나가는지, 어디서 멈추는지."""
    return report.render_resolution(resolve(_site(), url, user_agent=user_agent))


@mcp.tool()
@safe
def list_sitemaps() -> str:
    """사이트맵 파일별 종류·URL 수·자식·크기·lastmod 범위."""
    return report.render_sitemaps(_site())


@mcp.tool()
@safe
def sitemap_stats(limit: int = 8) -> str:
    """URL·lastmod·중복·호스트·스킴 요약."""
    site = _site()
    entries = site.sitemap_entries()
    urls = {e.url for e in entries}
    dates = [e.lastmod for e in entries if e.lastmod]
    lines = [f"URL {len(urls):,}개 (적힌 줄 {len(entries):,})",
             f"lastmod 있는 URL {len(dates):,}개",
             f"중복 {len(entries) - len(urls)}개"]
    if dates:
        lines.append(f"lastmod 범위 {min(dates).date()} ~ {max(dates).date()}")
    for doc in site.sitemaps:
        if doc.entries:
            lines.append(f"  {doc.rel}: {len(doc.entries):,}개")
        if len(lines) > limit + 6:
            break
    return "\n".join(lines)


@mcp.tool()
@safe
def robots_test(url: str = "", user_agent: str = "Googlebot") -> str:
    """robots.txt 에서 이 URL 을 허용하는지 — 어떤 규칙이, 몇 번째 줄에서 정했는지."""
    return report.render_robots(_site(), url, user_agent)


@mcp.tool()
@safe
def list_entities() -> str:
    """페이지별 JSON-LD 타입과 파싱 오류."""
    return report.render_entities(_site())


@mcp.tool()
@safe
def validate_entity(jsonld: str) -> str:
    """JSON-LD 한 덩이를 schema.org 어휘와 Google 필수 칸으로 검사한다."""
    entities, errors = collect_entities([jsonld])
    problems = page_problems(_Pseudo(entities, [jsonld]), load_vocab())
    lines = [f"엔티티 {len(entities)}개 · JSON 오류 {len(errors)}개 · 문제 {len(problems)}건"]
    for error in errors:
        lines.append(f"  ! {error}")
    for problem in problems:
        lines.append(f"  [{problem.severity}] {problem.code} — {problem.path}: {problem.detail}")
        if problem.fix:
            lines.append(f"      → {problem.fix}")
    return "\n".join(lines)


@mcp.tool()
@safe
def cross_check() -> str:
    """사이트맵 · canonical · 엔티티가 같은 주소를 가리키는지 표로."""
    return report.render_cross(_site())


@mcp.tool()
@safe
def fix_plan(limit: int = 10) -> str:
    """무거운 것부터 고칠 순서 — 규칙·자리·고치는 법."""
    return report.render_fix_plan(_audit(), limit=limit)


@mcp.tool()
@safe
def compare_sites(before: str, after: str, host: str = "") -> str:
    """고치기 전 폴더와 후 폴더를 견준다 — 점수·해결된 규칙."""
    old_site = _open(before, host)
    old = audit_site(old_site)
    new = audit_site(_open(after, host))
    _STATE["site"] = old_site
    return report.render_compare(compare(old, new))


@mcp.tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 목록 — 영역(발견/색인/이해/연결)별."""
    return report.render_rules(area or None)


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나의 뜻·이유·고치는 법·감점."""
    return report.render_rule(rule)


@mcp.tool()
@safe
def overview() -> str:
    """사이트 요약과 이 도구의 한계."""
    site = _site()
    return report.render_overview(site, _audit(), load_vocab().stats())


class _Pseudo:
    def __init__(self, entities, blocks):
        self.entities = entities
        self.ld_blocks = blocks


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
