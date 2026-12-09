"""출력 — 사람이 읽는 줄과, 그대로 붙일 수 있는 표."""

from __future__ import annotations

from . import rules as rulebook
from .audit import Result


def finding_line(finding) -> str:
    tag = {"block": "■", "warn": "▲", "info": "·"}.get(finding.severity, "·")
    return f"{tag} [{finding.area}] {finding.title} — {finding.subject}\n    {finding.detail}"


def render_summary(result: Result, limit: int = 12) -> str:
    counts = result.counts()
    lines = [f"점수 {result.score}/100 · 판정 {result.verdict}",
             f"발견 {len(result.findings)}건 (차단 {counts['block']} · 주의 {counts['warn']} · 참고 {counts['info']})"]
    summary = result.summary
    if summary:
        lines.append(f"사이트맵 {summary.get('sitemaps', 0)}개 · URL {summary.get('urls', 0):,}개 · "
                     f"페이지 {summary.get('pages', 0)}개 · 엔티티 {summary.get('entities', 0)}개")
    if not result.findings:
        lines.append("고칠 것이 없습니다 — 발견·색인·이해·연결 네 층이 맞습니다.")
        return "\n".join(lines)
    shown = 0
    for area, items in result.by_area().items():
        lines.append("")
        lines.append(f"[{area}] {len(items)}건")
        for finding in items:
            if shown >= limit:
                break
            lines.append(finding_line(finding))
            shown += 1
    remaining = len(result.findings) - shown
    if remaining > 0:
        lines.append(f"... 외 {remaining}건 (find_findings 로 전체)")
    if result.truncated:
        extra = ", ".join(f"{rule} {count}건" for rule, count in sorted(result.truncated.items()))
        lines.append(f"※ 규칙당 20건까지만 적었습니다 — 더 있음: {extra}")
    return "\n".join(lines)


def render_resolution(result: dict) -> str:
    lines = [f"{result['url']}", f"판정 {result['verdict']}"]
    for step in result["steps"]:
        mark = "○" if step["ok"] else "×"
        lines.append(f"  {mark} {step['layer']} — {step['detail']}")
    if result["sitemap"]:
        files = ", ".join(f"{item['file']}({item['lastmod'] or 'lastmod 없음'})" for item in result["sitemap"])
        lines.append(f"  사이트맵: {files}")
    page = result.get("page")
    if page is not None:
        lines.append(f"  canonical: {page.canonical or '없음'}")
        if page.title:
            lines.append(f"  title: {page.title[:70]}")
    if result["entities"]:
        for entity in result["entities"]:
            types = ", ".join(entity["types"]) or "(타입 없음)"
            lines.append(f"  엔티티 {types} · 문제 {entity['problems']}건")
    return "\n".join(lines)


def render_sitemaps(site) -> str:
    if not site.sitemaps:
        return "사이트맵 파일이 없습니다."
    lines = []
    for doc in site.sitemaps:
        kind = {"urlset": "URL 목록", "sitemapindex": "인덱스", "html": "HTML", "empty": "빈 파일",
                "error": "읽지 못함", "root": "루트 오류"}.get(doc.kind, doc.kind)
        size = f"{doc.size / 1024:.0f}KB" + (" (gzip)" if doc.gzip else "")
        stamp = ""
        if doc.entries:
            dates = sorted(e.lastmod for e in doc.entries if e.lastmod)
            if dates:
                stamp = f" · lastmod {dates[0].date()} ~ {dates[-1].date()}"
        lines.append(f"{doc.rel} — {kind} · URL {len(doc.entries):,}개 · 자식 {len(doc.children)}개 · "
                     f"{size} · 깊이 {doc.depth}{stamp}")
        if doc.error:
            lines.append(f"    ! {doc.error}")
    return "\n".join(lines)


def render_robots(site, url: str, user_agent: str) -> str:
    from .robots import GOOGLEBOT, Robots

    if site.robots_text is None:
        return "robots.txt 가 없습니다 — 전부 허용(404)."
    robots = Robots(site.robots_text)
    group = robots.group_for(user_agent)
    lines = [f"그룹 {len(robots.groups)}개 · 규칙 {robots.rule_count()}개 · Sitemap 줄 "
             f"{len(robots.sitemaps)}개"]
    if group:
        lines.append(f"{user_agent} 에 적용되는 그룹: {', '.join(group.agents)} "
                     f"(Crawl-delay {group.crawl_delay or '없음'})")
    else:
        lines.append(f"{user_agent} 에 적용되는 그룹이 없습니다 — 전부 허용")
    if url:
        decision = robots.check(url, user_agent)
        lines.append(f"{url} → {decision}")
    return "\n".join(lines)


def render_entities(site) -> str:
    if not site.pages:
        return "pages/ 폴더에 HTML 이 없습니다."
    lines = []
    for page in site.pages:
        types = []
        for entity in page.entities:
            raw = entity.get("@type")
            for name in (raw if isinstance(raw, list) else [raw]):
                if isinstance(name, str) and name not in types:
                    types.append(name)
        state = ", ".join(types) if types else ("JSON-LD 오류" if page.ld_errors else "JSON-LD 없음")
        lines.append(f"{page.url} — {state}")
        for error in page.ld_errors:
            lines.append(f"    ! {error}")
    return "\n".join(lines)


def render_cross(site) -> str:
    listed = {entry.url for entry in site.sitemap_entries()}
    rows = [("URL", "사이트맵", "canonical", "엔티티")]
    for page in site.pages:
        types = []
        for entity in page.entities:
            raw = entity.get("@type")
            for name in (raw if isinstance(raw, list) else [raw]):
                if isinstance(name, str) and name not in types:
                    types.append(name)
        rows.append((_label(page.url),
                     "○" if page.url_key in listed else "×",
                     "○" if page.canonical and page.canonical == page.url else ("≠" if page.canonical else "×"),
                     ",".join(types) or "×"))
    widths = [max(len(row[i]) for row in rows) for i in range(4)]
    lines = ["  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)) for row in rows]
    lines.append("")
    lines.append("○ 있음 · × 없음 · ≠ 다른 주소")
    return "\n".join(lines)


def _label(url: str) -> str:
    from .model import path_of

    path = path_of(url)
    return "/" if path == "/" else path.strip("/")


def render_compare(diff: dict) -> str:
    before: Result = diff["before"]
    after: Result = diff["after"]
    lines = [f"{before.score} → {after.score} ({diff['delta']:+d}) · "
             f"{before.verdict} → {after.verdict}",
             f"해결 {len(diff['resolved'])}개 · 남음 {len(diff['kept'])}개 · 새로 생김 {len(diff['introduced'])}개"]
    if diff["resolved"]:
        lines.append("해결: " + ", ".join(diff["resolved"]))
    if diff["kept"]:
        lines.append("남음: " + ", ".join(diff["kept"]))
    if diff["introduced"]:
        lines.append("새로 생김: " + ", ".join(diff["introduced"]))
    return "\n".join(lines)


def render_fix_plan(result: Result, limit: int = 10) -> str:
    order = {"block": 0, "warn": 1, "info": 2}
    findings = sorted(result.findings, key=lambda f: (order.get(f.severity, 3), -f.weight()))
    if not findings:
        return "고칠 것이 없습니다."
    lines = [f"고칠 순서 — {result.verdict} · {result.score}/100"]
    seen: set[str] = set()
    index = 0
    for finding in findings:
        if finding.rule in seen:
            continue
        seen.add(finding.rule)
        index += 1
        if index > limit:
            break
        rule = rulebook.RULES.get(finding.rule)
        lines.append(f"{index}. [{finding.severity}] {rule.title if rule else finding.rule}"
                     f" — {finding.subject}")
        lines.append(f"   {finding.fix or (rule.fix if rule else '')}")
    return "\n".join(lines)


def render_rules(area: str | None = None) -> str:
    rules = rulebook.by_area(area)
    lines = [f"규칙 {len(rules)}개" + (f" · {area}" if area else "")]
    current = None
    for rule in rules:
        if rule.area != current:
            current = rule.area
            lines.append("")
            lines.append(f"[{current}]")
        lines.append(f"  {rule.id:<34} {'■' if rule.severity == 'block' else '▲' if rule.severity == 'warn' else '·'} "
                     f"{rule.title}")
    return "\n".join(lines)


def render_rule(ident: str) -> str:
    rule = rulebook.RULES.get(ident)
    if rule is None:
        close = [r for r in rulebook.RULES if ident.lower() in r.lower()][:5]
        hint = f" — 비슷한 규칙: {', '.join(close)}" if close else ""
        return f"모르는 규칙입니다: {ident}{hint}"
    return (f"{rule.id} [{rule.area}] {rule.severity}\n"
            f"{rule.title}\n"
            f"왜: {rule.why}\n"
            f"고치기: {rule.fix}\n"
            f"감점: {rulebook.WEIGHT[rule.severity]}")


def render_overview(site, result: Result, vocab_stats: dict[str, int]) -> str:
    summary = result.summary
    return "\n".join([
        f"사이트 {site.root}",
        f"사이트맵 {summary.get('sitemaps', 0)}개 · URL {summary.get('urls', 0):,}개 · "
        f"페이지 {summary.get('pages', 0)}개 · 엔티티 {summary.get('entities', 0)}개",
        f"점수 {result.score}/100 · 판정 {result.verdict} · 발견 {len(result.findings)}건",
        f"규칙 {len(rulebook.RULES)}개 · 어휘 타입 {vocab_stats['types']} · 속성 {vocab_stats['properties']}",
        "",
        LIMITS,
    ])


LIMITS = """이 도구가 서는 자리와 모르는 것
· robots.txt 는 RFC 9309 와 Google 문서의 규칙으로 **계산**합니다. 실제 크롤러를 부르지 않습니다.
· 사이트맵은 로컬 사본을 읽습니다 — HTTP 상태 코드·리다이렉트·Content-Type 은 보지 않습니다.
· 구조화 데이터는 schema.org 공식 어휘와 Google 리치 결과 필수 칸으로만 판정합니다. 순위·품질은 모릅니다.
· 파일을 고치지 않습니다. 새 파일도 쓰지 않습니다. 고칠 자리만 보여 줍니다.
· 페이지 본문·이미지·스크립트 실행 결과는 읽지 않습니다. meta·link·JSON-LD 만 봅니다.
· Googlebot 이 아닌 크롤러(네이버·다음)의 규칙은 robots 그룹 이름으로만 흉내 냅니다."""
