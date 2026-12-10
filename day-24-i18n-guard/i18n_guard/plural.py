"""CLDR 복수형 범주 — 표는 data/plural_categories.json (tools/build_cldr.py 로 생성)."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data" / "plural_categories.json"
ORDER = ["zero", "one", "two", "few", "many", "other"]


@lru_cache(maxsize=1)
def table() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


def normalize_locale(locale: str) -> str:
    """ko_KR.UTF-8 · zh_Hans · pt-br → ko-KR · zh-Hans · pt-BR."""
    text = (locale or "").strip().split(".")[0].replace("_", "-")
    if not text:
        return ""
    parts = [p for p in text.split("-") if p]
    out = [parts[0].lower()]
    for part in parts[1:]:
        if len(part) == 4 and part.isalpha():
            out.append(part.title())
        elif len(part) == 2 and part.isalpha():
            out.append(part.upper())
        elif len(part) == 3 and part.isdigit():
            out.append(part)
        else:
            out.append(part)
    return "-".join(out)


def language_of(locale: str) -> str:
    return normalize_locale(locale).split("-")[0]


def integer_categories(locale: str) -> list[str] | None:
    """그 언어에서 정수 개수(0~999)에 실제로 쓰는 CLDR 범주 — gettext 개수와 비교할 때."""
    data = table()
    normalized = normalize_locale(locale)
    if normalized in data["locales"]:
        return list(data["locales"][normalized])
    language = language_of(normalized)
    found = data["languages"].get(language)
    return list(found) if found else None


def full_categories(locale: str) -> list[str] | None:
    """소수·백만까지 넣었을 때의 CLDR 범주 — gettext 가 4형식을 쓰는 언어(pl·ru)를 읽을 때."""
    data = table()
    normalized = normalize_locale(locale)
    if normalized in data["locales"]:
        return list(data["locales"][normalized])
    language = language_of(normalized)
    found = (data.get("languages_full") or {}).get(language)
    return list(found) if found else None


def required_categories(locale: str) -> list[str] | None:
    """ICU/문자열 카탈로그에 있어야 하는 범주 — ICU 는 other 가 반드시 필요하다."""
    categories = integer_categories(locale)
    if categories is None:
        return None
    if "other" not in categories:
        categories.append("other")
    return categories


def categories_for_indices(locale: str, count: int) -> list[str] | None:
    """gettext 처럼 msgstr[0..n-1] 을 CLDR 순서로 읽는다. 개수가 맞을 때만.

    폴란드어·러시아어는 소수까지 넣은 4형식 gettext 가 흔해서 full 을 먼저 본다.
    """
    for categories in (full_categories(locale), integer_categories(locale)):
        if categories and len(categories) == count:
            return categories
    return None


def index_map(locale: str, count: int) -> dict[str, str]:
    """'0'→'one' 처럼. 개수가 다르면 빈 표(보고서가 개수 차이를 말한다)."""
    categories = categories_for_indices(locale, count)
    if not categories:
        return {}
    return {str(i): cat for i, cat in enumerate(categories)}


def po_plural_count(plural_forms: str) -> int | None:
    """'Plural-Forms: nplurals=3; plural=(n==1 ? 0 : 1);' → 3."""
    match = re.search(r"nplurals\s*=\s*(\d+)", plural_forms or "")
    return int(match.group(1)) if match else None


def missing_categories(locale: str, present: set[str]) -> list[str]:
    """정수에 필요한데 빠진 범주. other 는 ICU 에서도 반드시 있어야 한다."""
    required = required_categories(locale)
    if required is None:
        return []
    return [c for c in required if c not in present]


def extra_categories(locale: str, present: set[str]) -> list[str]:
    required = required_categories(locale) or []
    known = set(ORDER)
    return [c for c in ORDER if c in present and c not in required and c in known]


def is_known(locale: str) -> bool:
    return required_categories(locale) is not None
