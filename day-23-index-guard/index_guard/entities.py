"""JSON-LD 검사 — '무엇으로 이해되는가'를 어휘와 대조하고, 검색이 요구하는 칸을 센다.

어휘 판정은 schema.org 공식 배포본이 하고(타입·속성·폐기), 리치 결과 필수 칸은 Google 문서를
표로 옮겼다. 표에 없는 타입은 '모른다'고 남기지 않고 **어휘 검사만** 한다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .vocab import Vocabulary, plain_type

KEYWORDS = {"@context", "@type", "@id", "@graph", "@language", "@value", "@list", "@set", "@vocab"}
DATE_PROPS = {"datePublished", "dateModified", "uploadDate", "startDate", "endDate", "datePosted",
              "dateCreated", "validFrom", "validThrough", "expires"}
OBJECT_PROPS = {"offers", "author", "publisher", "image", "address", "mainEntity", "itemListElement",
                "aggregateRating", "location", "organizer", "brand", "review", "itemReviewed",
                "potentialAction", "isPartOf", "about", "creator"}
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?$")
ENTITY_LEFT = re.compile(r"&[a-zA-Z]+;|&#\d+;")
TAG_LEFT = re.compile(r"<[a-zA-Z/][^>]*>")

# Google 리치 결과 — 타입별 필수 칸(상속 타입은 체인으로 따라간다)
REQUIRED: dict[str, list[str]] = {
    "Article": ["headline", "image", "datePublished", "author"],
    "Product": ["name", "image"],
    "BreadcrumbList": ["itemListElement"],
    "FAQPage": ["mainEntity"],
    "Recipe": ["name", "image", "recipeIngredient", "recipeInstructions"],
    "VideoObject": ["name", "thumbnailUrl", "uploadDate"],
    "Event": ["name", "startDate", "location"],
    "Organization": ["name", "url"],
    "WebSite": ["name", "url"],
    "JobPosting": ["title", "description", "datePosted", "hiringOrganization", "jobLocation"],
    "HowTo": ["name", "step"],
    "Course": ["name", "description", "provider"],
    "Review": ["itemReviewed", "reviewRating", "author"],
    "ItemList": ["itemListElement"],
    "SoftwareApplication": ["name", "offers"],
}
ONE_OF: dict[str, list[tuple[str, ...]]] = {
    "Product": [("offers", "review", "aggregateRating")],
}


@dataclass
class Problem:
    code: str
    path: str
    detail: str
    severity: str = "warn"   # block | warn | info
    fix: str = ""


def _context_problems(context, vocab: Vocabulary) -> list[Problem]:
    if context is None:
        return [Problem("jsonld-no-context", "블록", "@context 가 없습니다",
                        "warn", "`\"@context\": \"https://schema.org\"` 를 넣는다")]
    if not isinstance(context, str):
        return []
    text = context.strip().rstrip("/")
    if text not in ("https://schema.org", "http://schema.org", "schema.org"):
        return [Problem("jsonld-foreign-context", "블록",
                        f"@context 가 schema.org 가 아닙니다: {context}",
                        "warn", "어휘를 섞으면 검색이 속성을 읽지 못한다")]
    if text == "http://schema.org":
        return [Problem("jsonld-http-context", "블록",
                        "@context 가 http 입니다 (동작하지만 https 권장)", "info",
                        "`https://schema.org` 로 바꾼다")]
    return []


def block_context_problems(payload, vocab: Vocabulary, inherited=None) -> list[Problem]:
    """블록 단위 — @context 가 schema.org 인가. `@graph` 는 부모 문맥을 물려받는다."""
    problems: list[Problem] = []
    items = payload if isinstance(payload, list) else [payload]
    for item in items:
        if not isinstance(item, dict):
            continue
        context = item.get("@context", inherited)
        has_graph = "@graph" in item
        if "@type" not in item and not has_graph:
            continue
        problems.extend(_context_problems(context, vocab))
        if has_graph:
            problems.extend(block_context_problems(item["@graph"], vocab, context))
    return problems


def validate_entity(entity: dict, vocab: Vocabulary) -> list[Problem]:
    problems: list[Problem] = []
    raw_types = entity.get("@type")
    types = raw_types if isinstance(raw_types, list) else [raw_types]
    types = [plain_type(t) for t in types if isinstance(t, str)]
    if not types:
        problems.append(Problem("jsonld-no-type", "블록", "@type 이 없습니다", "block",
                                "`\"@type\": \"Article\"` 처럼 하나 적는다"))
        return problems

    for name in types:
        if not vocab.has_type(name):
            suggestion = vocab.suggest_type(name)
            hint = f" — 혹시 {', '.join(suggestion)}?" if suggestion else ""
            problems.append(Problem("jsonld-unknown-type", name,
                                    f"schema.org 에 없는 타입입니다{hint}", "block",
                                    "타입 이름을 고친다"))
            continue
        superseded = vocab.superseded_by(name)
        if superseded:
            problems.append(Problem("jsonld-deprecated-type", name,
                                    f"폐기된 타입입니다 — {superseded} 로 바뀌었습니다", "warn",
                                    f"`@type` 을 {superseded} 로"))
        problems.extend(_property_problems(entity, name, vocab))

    problems.extend(_required_problems(entity, types, vocab))
    problems.extend(_value_problems(entity, types, vocab))
    return problems


def _property_problems(entity: dict, type_name: str, vocab: Vocabulary) -> list[Problem]:
    problems: list[Problem] = []
    for key, value in entity.items():
        if key in KEYWORDS:
            continue
        path = f"{type_name}.{key}"
        if not vocab.has_property(key):
            suggestion = vocab.suggest_property(key, type_name)
            hint = f" — 혹시 {', '.join(suggestion)}?" if suggestion else ""
            problems.append(Problem("jsonld-unknown-property", path,
                                    f"schema.org 에 없는 속성입니다{hint}", "warn",
                                    "속성 이름을 고친다"))
            continue
        superseded = vocab.property_superseded_by(key)
        if superseded:
            problems.append(Problem("jsonld-deprecated-property", path,
                                    f"폐기된 속성입니다 — {superseded} 로 바뀌었습니다", "info",
                                    f"`{superseded}` 로"))
        if not vocab.defined_on(type_name, key):
            owners = ", ".join((vocab.properties[key].get("domains") or [])[:3])
            problems.append(Problem("jsonld-property-not-for-type", path,
                                    f"{key} 는 {type_name} 에 정의되어 있지 않습니다 (정의: {owners})",
                                    "warn", "속성을 지우거나 맞는 타입으로 옮긴다"))
        if value is None:
            problems.append(Problem("jsonld-null-value", path,
                                    "값이 null 입니다 — 검색은 없는 것으로 읽습니다", "info",
                                    "값을 채우거나 속성을 지운다"))
    return problems


def _required_problems(entity: dict, types: list[str], vocab: Vocabulary) -> list[Problem]:
    problems: list[Problem] = []
    seen: set[str] = set()
    applied: set[str] = set()
    for name in types:
        for ancestor in vocab.chain(name):
            if ancestor in seen or ancestor not in REQUIRED:
                continue
            seen.add(ancestor)
            applied.add(ancestor)
            missing = [prop for prop in REQUIRED[ancestor] if _missing(entity, prop)]
            if missing:
                problems.append(Problem("jsonld-required-missing", f"{name}",
                                        f"리치 결과 필수 칸이 비었습니다: {', '.join(missing)}", "block",
                                        f"Google {ancestor} 필수 항목"))
        for ancestor in vocab.chain(name):
            for group in ONE_OF.get(ancestor, []):
                if ancestor in applied and not any(not _missing(entity, prop) for prop in group):
                    problems.append(Problem("jsonld-required-one-of", name,
                                            f"{' · '.join(group)} 중 하나가 있어야 합니다", "block",
                                            f"Google {ancestor} 필수 항목"))
    return problems


def _missing(entity: dict, prop: str) -> bool:
    value = entity.get(prop)
    if value is None:
        return True
    if isinstance(value, str) and not value.strip():
        return True
    if isinstance(value, (list, dict)) and not value:
        return True
    return False


def _value_problems(entity: dict, types: list[str], vocab: Vocabulary) -> list[Problem]:
    problems: list[Problem] = []
    for key, value in entity.items():
        if key in KEYWORDS:
            continue
        path = f"{types[0]}.{key}"
        if key in DATE_PROPS and isinstance(value, str) and value:
            if not ISO.match(value.strip()):
                problems.append(Problem("jsonld-date-format", path,
                                        f"ISO 8601 이 아닙니다: {value!r}", "warn",
                                        "`2026-12-09` 또는 `2026-12-09T10:00:00+09:00`"))
        if key in ("image", "thumbnailUrl", "url", "logo") and isinstance(value, str):
            if not value.startswith(("http://", "https://")):
                problems.append(Problem("jsonld-url-not-absolute", path,
                                        f"절대 URL 이 아닙니다: {value!r}", "warn",
                                        "https:// 부터 시작하는 주소"))
        if key == "sameAs":
            values = value if isinstance(value, list) else [value]
            for item in values:
                if isinstance(item, str) and not item.startswith(("http://", "https://")):
                    problems.append(Problem("jsonld-sameas-relative", path,
                                            f"sameAs 가 절대 URL 이 아닙니다: {item!r}", "info",
                                            "프로필 주소를 전체 URL 로"))
        if key == "offers" and isinstance(value, dict):
            problems.extend(_offer_problems(value, path, vocab))
        if isinstance(value, str) and key not in ("@id",):
            if ENTITY_LEFT.search(value):
                problems.append(Problem("jsonld-html-entity", path,
                                        f"HTML 엔티티가 그대로 남았습니다: {ENTITY_LEFT.search(value).group(0)}",
                                        "info", "본문을 그대로 넣지 말고 디코드한 텍스트를 쓴다"))
            if TAG_LEFT.search(value):
                problems.append(Problem("jsonld-html-tag", path,
                                        "값 안에 HTML 태그가 있습니다", "info",
                                        "텍스트만 넣는다"))
            if key in OBJECT_PROPS and key not in ("author", "publisher"):
                pass
        if key in OBJECT_PROPS and isinstance(value, list):
            for index, item in enumerate(value):
                if isinstance(item, dict):
                    problems.extend(_nested_problems(item, f"{path}[{index}]", vocab))
        elif key in OBJECT_PROPS and isinstance(value, dict):
            problems.extend(_nested_problems(value, path, vocab))
    return problems


def _nested_problems(node: dict, path: str, vocab: Vocabulary) -> list[Problem]:
    problems: list[Problem] = []
    if "@type" not in node and "@id" not in node:
        problems.append(Problem("jsonld-nested-typeless", path,
                                "객체인데 @type 이 없습니다 — 검색이 무엇인지 모릅니다", "warn",
                                "`\"@type\": \"Organization\"` 처럼 적는다"))
    for key, value in node.items():
        if key in KEYWORDS:
            continue
        if value is None:
            problems.append(Problem("jsonld-null-value", f"{path}.{key}",
                                    "값이 null 입니다 — 검색은 없는 것으로 읽습니다", "info",
                                    "값을 채우거나 속성을 지운다"))
        if key in ("width", "height") and isinstance(value, str) and value.strip():
            if not re.fullmatch(r"\d+", value.strip()):
                problems.append(Problem("jsonld-size-not-number", f"{path}.{key}",
                                        f"{key} 는 숫자입니다: {value!r}", "info",
                                        "`\"width\": 800` (단위 없이)"))
    return problems


def _offer_problems(offer: dict, path: str, vocab: Vocabulary) -> list[Problem]:
    problems: list[Problem] = []
    price = offer.get("price")
    if isinstance(price, str) and price.strip() and not re.fullmatch(r"\d+(\.\d+)?", price.strip()):
        problems.append(Problem("jsonld-price-not-number", f"{path}.price",
                                f"가격이 숫자가 아닙니다: {price!r}", "warn",
                                "`\"price\": \"12900\"` + `priceCurrency` — 통화·쉼표는 뺀다"))
    if "priceCurrency" not in offer:
        problems.append(Problem("jsonld-currency-missing", f"{path}.priceCurrency",
                                "priceCurrency 가 없습니다", "warn", "`\"priceCurrency\": \"KRW\"`"))
    availability = offer.get("availability")
    if isinstance(availability, str) and availability and not availability.startswith(("http", "schema:")):
        problems.append(Problem("jsonld-availability-format", f"{path}.availability",
                                f"availability 는 URL 입니다: {availability!r}", "info",
                                "`https://schema.org/InStock`"))
    return problems


def page_problems(page, vocab: Vocabulary) -> list[Problem]:
    """페이지 하나의 엔티티 전체 — 중복 @id · 고아 참조 · 블록 문맥."""
    problems: list[Problem] = []
    for text in page.ld_blocks:
        try:
            import json
            payload = json.loads(text)
        except Exception:
            continue
        problems.extend(block_context_problems(payload, vocab))
    for entity in page.entities:
        problems.extend(validate_entity(entity, vocab))

    defined: dict[str, dict] = {}
    referenced: list[tuple[str, str]] = []
    for entity in page.entities:
        ident = entity.get("@id")
        if isinstance(ident, str) and ident:
            defined.setdefault(ident, entity)
        for key, value in _walk(entity):
            if isinstance(value, dict) and set(value) <= {"@id"} and isinstance(value.get("@id"), str):
                referenced.append((value["@id"], key))
    for ident, where in referenced:
        if ident not in defined and ident not in _self_ids(page):
            problems.append(Problem("jsonld-id-orphan", where,
                                    f"`@id` {ident} 를 참조하지만 그 객체가 이 페이지에 없습니다", "warn",
                                    "참조한 객체를 같은 @graph 에 넣는다"))
    headlines: dict[str, set[str]] = {}
    for entity in page.entities:
        ident = entity.get("@id")
        if isinstance(ident, str) and ident:
            label = entity.get("headline") or entity.get("name")
            if isinstance(label, str):
                headlines.setdefault(ident, set()).add(label.strip())
    for ident, labels in headlines.items():
        if len(labels) > 1:
            problems.append(Problem("jsonld-id-conflict", ident,
                                    f"같은 @id 에 다른 이름이 {len(labels)}개 붙었습니다", "warn",
                                    "한 객체로 합친다"))
    return problems


def _self_ids(page) -> set[str]:
    """페이지 자신을 가리키는 @id — `mainEntityOfPage` 는 자기 주소를 참조하는 게 정상이다."""
    out = {page.url, page.url.rstrip("/"), page.url + "/"}
    if page.canonical:
        out |= {page.canonical, page.canonical.rstrip("/"), page.canonical + "/"}
    return out


def _walk(node, path: str = ""):
    if isinstance(node, dict):
        for key, value in node.items():
            if key in KEYWORDS:
                continue
            yield key, value
            yield from _walk(value, key)
    elif isinstance(node, list):
        for item in node:
            yield from _walk(item, path)


def entity_types(page) -> list[str]:
    out: list[str] = []
    for entity in page.entities:
        raw = entity.get("@type")
        for name in (raw if isinstance(raw, list) else [raw]):
            if isinstance(name, str):
                name = plain_type(name)
                if name not in out:
                    out.append(name)
    return out
