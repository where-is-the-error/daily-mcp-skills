"""판정 — 사이트 하나를 세 층(발견·색인·이해)과 그 사이(연결)로 나눠 잰다.

점수는 100 에서 시작해 감점한다: block 12 · warn 4 · info 1. block 이 하나라도 있으면 '보류'.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import rules as rulebook
from .entities import page_problems, validate_entity
from .model import Page, Site, host_of, is_absolute, is_encoded, now_utc, path_of
from .robots import GOOGLEBOT, Robots
from .sitemap import MAX_BYTES, MAX_DEPTH, MAX_URLS
from .vocab import Vocabulary, load_vocab

ROBOTS_TOKENS = {
    "all", "noindex", "nofollow", "none", "index", "follow", "noarchive", "nosnippet",
    "notranslate", "noimageindex", "unavailable_after", "max-snippet", "max-image-preview",
    "max-video-preview",
}
ASSET_PROBES = ("/static/app.css", "/assets/main.js", "/_next/static/chunk.js",
                "/wp-content/themes/x/style.css")
PER_RULE_CAP = 20


@dataclass
class Finding:
    rule: str
    subject: str
    detail: str
    severity: str = ""
    fix: str = ""

    def __post_init__(self) -> None:
        meta = rulebook.RULES.get(self.rule)
        if not self.severity:
            self.severity = meta.severity if meta else "warn"
        if not self.fix and meta:
            self.fix = meta.fix

    @property
    def area(self) -> str:
        rule = rulebook.RULES.get(self.rule)
        return rule.area if rule else "-"

    @property
    def title(self) -> str:
        rule = rulebook.RULES.get(self.rule)
        return rule.title if rule else self.rule

    def weight(self) -> int:
        return rulebook.WEIGHT.get(self.severity, 1)


@dataclass
class Result:
    findings: list[Finding] = field(default_factory=list)
    score: int = 100
    verdict: str = "통과"
    summary: dict[str, int] = field(default_factory=dict)
    truncated: dict[str, int] = field(default_factory=dict)

    def by_area(self) -> dict[str, list[Finding]]:
        out: dict[str, list[Finding]] = {}
        for finding in self.findings:
            out.setdefault(finding.area, []).append(finding)
        return out

    def counts(self) -> dict[str, int]:
        out = {"block": 0, "warn": 0, "info": 0}
        for finding in self.findings:
            out[finding.severity] = out.get(finding.severity, 0) + 1
        return out

    def rules_hit(self) -> list[str]:
        seen = []
        for finding in self.findings:
            if finding.rule not in seen:
                seen.append(finding.rule)
        return seen

    def of(self, rule: str) -> list[Finding]:
        return [f for f in self.findings if f.rule == rule]


class _Collector:
    def __init__(self) -> None:
        self.findings: list[Finding] = []
        self.counts: dict[str, int] = {}

    def add(self, rule: str, subject: str, detail: str, severity: str | None = None) -> None:
        meta = rulebook.RULES.get(rule)
        resolved = severity or (meta.severity if meta else "warn")
        fix = meta.fix if meta else ""
        self.counts[rule] = self.counts.get(rule, 0) + 1
        if self.counts[rule] > PER_RULE_CAP:
            return
        self.findings.append(Finding(rule=rule, subject=subject, detail=detail,
                                     severity=resolved, fix=fix))

    def done(self) -> tuple[list[Finding], dict[str, int]]:
        truncated = {rule: count - PER_RULE_CAP for rule, count in self.counts.items()
                     if count > PER_RULE_CAP}
        return self.findings, truncated


# ---------------------------------------------------------------- 사이트맵

def _sitemap_checks(site: Site, col: _Collector, now: datetime) -> None:
    entries = site.sitemap_entries()
    for doc in site.sitemaps:
        if doc.kind == "html":
            col.add("sitemap-html", doc.rel, "본문이 HTML 로 시작합니다")
            continue
        if doc.kind in ("error", "root"):
            rule = "sitemap-root-unknown" if doc.kind == "root" else "sitemap-parse-error"
            col.add(rule, doc.rel, doc.error or "읽지 못했습니다")
            continue
        if doc.kind == "empty":
            col.add("sitemap-empty", doc.rel, "내용이 0바이트입니다")
            continue
        if len(doc.entries) > MAX_URLS:
            col.add("sitemap-too-many-urls", doc.rel, f"URL {len(doc.entries):,}개")
        if doc.size > MAX_BYTES:
            col.add("sitemap-too-large", doc.rel, f"압축 전 {doc.size / 1048576:.1f}MB")
        if doc.kind == "urlset" and not doc.entries:
            col.add("sitemap-empty", doc.rel, "urlset 에 <url> 이 없습니다")
        if doc.is_index:
            if not doc.children:
                col.add("sitemap-index-empty", doc.rel, "자식 사이트맵이 0개입니다")
            if len(doc.children) > MAX_URLS:
                col.add("sitemap-index-too-many-children", doc.rel, f"자식 {len(doc.children):,}개")
            for child in doc.children:
                if not child.loaded:
                    col.add("sitemap-index-child-missing", doc.rel, f"자식을 읽지 못했습니다: {child.loc}")
                elif _is_index_loc(site, child.loc):
                    col.add("sitemap-index-depth", child.loc, "인덱스가 인덱스를 가리킵니다")
            if doc.depth > MAX_DEPTH:
                col.add("sitemap-index-depth", doc.rel, f"깊이 {doc.depth}")

    seen: dict[str, int] = {}
    for entry in entries:
        if not is_absolute(entry.loc):
            col.add("sitemap-loc-relative", entry.loc, "스킴이나 호스트가 없습니다")
        elif not is_encoded(entry.loc):
            col.add("sitemap-loc-unencoded", entry.loc, "공백·비ASCII·| 가 그대로입니다")
        if entry.raw_lastmod is not None:
            if entry.lastmod_issue == "bad-format":
                col.add("sitemap-lastmod-format", entry.loc, f"읽지 못했습니다: {entry.raw_lastmod!r}")
            elif entry.lastmod_issue == "empty":
                col.add("sitemap-lastmod-format", entry.loc, "빈 <lastmod>")
            if entry.lastmod and entry.lastmod > now.replace(microsecond=0):
                col.add("sitemap-lastmod-future", entry.loc, f"{entry.lastmod.isoformat()} 는 미래입니다")
        else:
            col.add("sitemap-lastmod-missing", entry.loc, "lastmod 가 없습니다")
        seen[entry.url] = seen.get(entry.url, 0) + 1
        for hreflang, href in entry.alternates:
            if not is_absolute(href):
                col.add("sitemap-alternate-not-absolute", entry.loc, f"{hreflang} → {href}")
        if entry.alternates and not any(href.strip() == entry.loc.strip() for _, href in entry.alternates):
            col.add("sitemap-alternate-no-self", entry.loc, "alternate 가 자기 자신을 포함하지 않습니다")

    for url, count in seen.items():
        if count > 1:
            col.add("sitemap-duplicate-loc", url, f"{count}번 적혔습니다")

    if len(entries) >= 3:
        stamps = {e.lastmod for e in entries if e.lastmod}
        if len(stamps) == 1 and len(entries) == sum(1 for e in entries if e.lastmod):
            col.add("sitemap-lastmod-same", "사이트맵 전체",
                    f"모든 URL 이 같은 시각입니다: {next(iter(stamps)).isoformat()}")

    hints = [e for e in entries if e.priority or e.changefreq]
    if hints:
        col.add("sitemap-ignored-hints", "사이트맵 전체",
                f"{len(hints)}개 URL 에 priority·changefreq")

    hosts = {host_of(e.loc) for e in entries if is_absolute(e.loc)}
    site_host = site.host
    others = sorted(h for h in hosts if h != site_host)
    if others:
        col.add("sitemap-host-mixed", "사이트맵 전체", f"다른 호스트: {', '.join(others[:4])}")
    schemes = {e.loc.split(":", 1)[0].lower() for e in entries if is_absolute(e.loc)}
    if {"http", "https"} <= schemes:
        col.add("sitemap-scheme-mixed", "사이트맵 전체", "http 와 https 가 함께 있습니다")

    paths = {path_of(e.loc, with_query=False) for e in entries if is_absolute(e.loc)}
    for path in sorted(paths):
        if path != "/" and not path.endswith("/") and f"{path}/" in paths:
            col.add("sitemap-slash-both", path, "끝 슬래시가 있는 판과 없는 판이 함께 있습니다")

    if entries and site.robots_text is not None:
        robots = Robots(site.robots_text)
        if not robots.sitemaps:
            col.add("sitemap-not-in-robots", "robots.txt", "`Sitemap:` 줄이 없습니다")


def _is_index_loc(site: Site, loc: str) -> bool:
    name = loc.rstrip("/").rsplit("/", 1)[-1]
    for doc in site.sitemaps:
        if doc.rel.rsplit("/", 1)[-1] == name and doc.is_index:
            return True
    return False


# ---------------------------------------------------------------- robots

def _robots_checks(site: Site, col: _Collector) -> None:
    text = site.robots_text
    if text is None:
        return
    robots = Robots(text)
    stripped = text.lstrip("\ufeff \t\r\n").lower()
    if stripped.startswith("<!doctype html") or stripped.startswith("<html"):
        col.add("robots-not-plain-text", "robots.txt", "본문이 HTML 입니다")
        return
    if not robots.groups:
        col.add("robots-allow-all", "robots.txt", "그룹이 없습니다")
    elif robots.rule_count() == 0:
        col.add("robots-allow-all", "robots.txt", "Allow·Disallow 규칙이 없습니다")
    else:
        decision = robots.check("/index-guard-probe")
        if not decision.allowed and not robots.check("/", GOOGLEBOT).allowed:
            col.add("robots-disallow-all", "robots.txt",
                    f"`{decision.pattern}` 가 모든 경로를 막습니다")
    for key, line in robots.empty_rules:
        col.add("robots-empty-disallow", f"robots.txt:{line}", f"`{key}:` 값이 비었습니다 — 전부 허용")
    for key, line in robots.unknown_directives:
        col.add("robots-unknown-directive", f"robots.txt:{line}", f"`{key}` 는 표준 지시자가 아닙니다")
    delays = [g.crawl_delay for g in robots.groups if g.crawl_delay]
    if delays:
        col.add("robots-crawl-delay", "robots.txt", f"Crawl-delay: {', '.join(sorted(set(delays)))}")

    seen: set[str] = set()
    for entry in site.sitemap_entries():
        if entry.url in seen:
            continue
        seen.add(entry.url)
        decision = robots.check(entry.loc, GOOGLEBOT)
        if not decision.allowed:
            col.add("robots-blocks-sitemap-url", entry.loc,
                    f"`{decision.pattern}` ({decision.line}번째 줄)")

    for probe in ASSET_PROBES:
        decision = robots.check(probe, GOOGLEBOT)
        if not decision.allowed:
            col.add("robots-blocks-assets", probe, f"`{decision.pattern}` 가 막습니다")
            break


# ---------------------------------------------------------------- 페이지

def _page_checks(site: Site, col: _Collector) -> None:
    titles: dict[str, list[str]] = {}
    for page in site.pages:
        if page.noindex() and site.is_listed(page.url):
            col.add("meta-noindex-listed", page.url, "noindex 인데 사이트맵에 있습니다")
        if "nofollow" in page.robots_tokens() or "none" in page.robots_tokens():
            col.add("meta-nofollow", page.url, "meta robots 에 nofollow")
        for token in sorted(page.robots_tokens()):
            head = token.split(":", 1)[0]
            if head not in ROBOTS_TOKENS:
                col.add("meta-token-unknown", page.url, f"`{token}`")

        if not page.canonicals:
            col.add("canonical-missing", page.url, "canonical 링크가 없습니다")
        elif len(page.canonicals) > 1:
            col.add("canonical-multiple", page.url, f"canonical {len(page.canonicals)}개")
        elif not is_absolute(page.canonicals[0]):
            col.add("canonical-relative", page.url, f"상대 경로: {page.canonicals[0]}")
        if page.canonicals and page.og_url and \
                page.canonicals[0].strip() != page.og_url.strip():
            col.add("canonical-conflict-og", page.url,
                    f"canonical {page.canonicals[0]} ↔ og:url {page.og_url}")

        if not page.title:
            col.add("title-missing", page.rel, "<title> 이 비었습니다")
        else:
            titles.setdefault(page.title.strip().lower(), []).append(page.url)
        if not page.description:
            col.add("description-missing", page.url, "meta description 이 없습니다")

    for title, urls in titles.items():
        if len(urls) > 1:
            col.add("title-duplicate", urls[0], f"같은 제목 {len(urls)}개: {', '.join(urls[1:3])}")


# ---------------------------------------------------------------- 엔티티

def _entity_checks(site: Site, col: _Collector, vocab: Vocabulary) -> None:
    for page in site.pages:
        for error in page.ld_errors:
            col.add("jsonld-parse-error", page.rel, error)
        if not page.ld_blocks:
            col.add("jsonld-none", page.url, "application/ld+json 블록이 없습니다")
            continue
        for problem in page_problems(page, vocab):
            col.add(problem.code, page.url, f"{problem.path} · {problem.detail}")


# ---------------------------------------------------------------- 연결

def _cross_checks(site: Site, col: _Collector) -> None:
    listed = {}
    for entry in site.sitemap_entries():
        listed.setdefault(entry.url, entry)
    for page in site.pages:
        candidates = site.entries_for(page.url) or site.entries_for_loose(page.url)
        entry = candidates[0] if candidates else None
        if entry is None:
            col.add("cross-page-not-listed", page.url, "어떤 사이트맵에도 없습니다")
            continue
        canonical = page.canonical
        if canonical and is_absolute(canonical):
            from .model import normalize

            if normalize(canonical) != entry.url:
                col.add("cross-sitemap-not-canonical", page.url,
                        f"사이트맵 {entry.loc} ↔ canonical {canonical}")
        for entity in page.entities:
            url = entity.get("url")
            if isinstance(url, str) and is_absolute(url) and canonical and \
                    url.strip() != canonical.strip():
                col.add("cross-entity-url-mismatch", page.url, f"{url} ↔ {canonical}")
            main = entity.get("mainEntityOfPage")
            if isinstance(main, dict) and isinstance(main.get("@id"), str) and canonical and \
                    main["@id"].strip() != canonical.strip():
                col.add("cross-mainpage-mismatch", page.url, f"{main['@id']} ↔ {canonical}")
            published = entity.get("datePublished")
            if isinstance(published, str) and entry.lastmod is not None:
                from .model import parse_w3c

                moment, _ = parse_w3c(published)
                if moment and entry.lastmod < moment:
                    col.add("cross-lastmod-before-published", page.url,
                            f"lastmod {entry.lastmod.date()} < datePublished {moment.date()}")


# ---------------------------------------------------------------- 합치기

def audit_site(site: Site, now: datetime | None = None, vocab: Vocabulary | None = None) -> Result:
    moment = (now or now_utc()).astimezone(timezone.utc)
    vocabulary = vocab or load_vocab()
    col = _Collector()
    _sitemap_checks(site, col, moment)
    _robots_checks(site, col)
    _page_checks(site, col)
    _entity_checks(site, col, vocabulary)
    _cross_checks(site, col)
    findings, truncated = col.done()
    merged = Result(findings=findings, summary=site.summary(), truncated=truncated)
    merged.score = max(0, 100 - sum(f.weight() for f in findings))
    counts = merged.counts()
    if counts["block"]:
        merged.verdict = "보류"
    elif merged.score < 90:
        merged.verdict = "주의"
    else:
        merged.verdict = "통과"
    return merged


def compare(old: Result, new: Result) -> dict[str, object]:
    old_rules = set(old.rules_hit())
    new_rules = set(new.rules_hit())
    return {
        "before": old,
        "after": new,
        "resolved": sorted(old_rules - new_rules),
        "introduced": sorted(new_rules - old_rules),
        "kept": sorted(old_rules & new_rules),
        "delta": new.score - old.score,
    }


def resolve(site: Site, url: str, user_agent: str = GOOGLEBOT,
            vocab: Vocabulary | None = None) -> dict[str, object]:
    """URL 하나 — 발견 → 색인 → 이해를 순서대로 지나간다."""
    from .model import normalize

    vocabulary = vocab or load_vocab()
    key = normalize(url)
    entries = site.entries_for(key)
    page = site.page_for(key)
    robots = Robots(site.robots_text) if site.robots_text is not None else Robots(None, status=404)
    decision = robots.check(url, user_agent)
    steps: list[dict[str, object]] = []
    blocked = False
    noindex = False

    steps.append({
        "layer": "발견",
        "ok": bool(entries),
        "detail": (f"사이트맵 {entries[0].sitemap} · lastmod "
                   f"{entries[0].raw_lastmod or '없음'}") if entries else "사이트맵에 없습니다 — 링크로만 발견",
    })
    steps.append({
        "layer": "색인",
        "ok": decision.allowed,
        "detail": str(decision),
    })
    blocked = not decision.allowed
    if page is not None:
        noindex = page.noindex()
        steps.append({
            "layer": "색인(meta)",
            "ok": not noindex,
            "detail": ("noindex — 색인되지 않습니다" if noindex
                       else ("meta robots: " + ", ".join(page.meta_robots) if page.meta_robots
                             else "meta robots 없음 — 색인 허용")),
        })
        canonical = page.canonical
        if canonical and normalize(canonical) != key:
            steps.append({"layer": "색인(canonical)", "ok": False,
                          "detail": f"다른 주소를 정식으로 가리킵니다: {canonical}"})
        entities = []
        for entity in page.entities:
            raw = entity.get("@type")
            names = raw if isinstance(raw, list) else [raw]
            entities.append({"types": [str(n) for n in names if n],
                             "id": entity.get("@id"),
                             "problems": len(page_problems_for(entity, vocabulary))})
        steps.append({
            "layer": "이해",
            "ok": bool(entities),
            "detail": (", ".join(sorted({t for e in entities for t in e["types"]})) or "타입 없음")
                      if entities else "JSON-LD 없음 — 검색은 제목·본문만 봅니다",
        })
    else:
        entities = []
        steps.append({"layer": "이해", "ok": False, "detail": "이 URL 의 HTML 사본이 없습니다"})

    if blocked:
        verdict = "색인 불가 — robots 가 막습니다"
    elif noindex:
        verdict = "색인 불가 — meta noindex"
    elif page is None and not entries:
        verdict = "발견되지 않음"
    elif page is not None and page.canonical and normalize(page.canonical) != key:
        verdict = "다른 주소로 색인"
    elif page is not None and not page.entities:
        verdict = "색인 가능 · 구조화 데이터 없음"
    else:
        verdict = "색인 가능"
    return {"url": key, "verdict": verdict, "steps": steps, "robots": str(decision),
            "sitemap": [{"file": e.sitemap, "lastmod": e.raw_lastmod} for e in entries],
            "entities": entities, "page": page}


def page_problems_for(entity: dict, vocab: Vocabulary):
    return validate_entity(entity, vocab)
