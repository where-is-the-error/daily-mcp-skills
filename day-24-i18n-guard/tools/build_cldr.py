#!/usr/bin/env python3
"""CLDR 복수형 범주 표를 만든다 — Babel 의 CLDR 데이터에서.

    pip install babel
    python3 tools/build_cldr.py

`i18n_guard/data/plural_categories.json` 을 다시 쓴다. 표는 **정수 0~999** 를
CLDR 규칙에 넣어 나온 범주만 담는다(소수에만 쓰는 many/other 는 빠진다 —
gettext 의 nplurals 와 비교하려면 그쪽이 맞다). 언어 단위 표 + 지역/문자 변형
중 언어와 달라지는 것만 `locales` 에 남긴다.
"""

from __future__ import annotations

import json
from pathlib import Path

from babel.core import Locale
from babel.localedata import locale_identifiers

ORDER = ["zero", "one", "two", "few", "many", "other"]
OUT = Path(__file__).resolve().parent.parent / "i18n_guard" / "data" / "plural_categories.json"


INTEGERS = list(range(1000))
FULL = INTEGERS + [0.5, 1.5, 2.5, 1000000, 2000000]


def categories(locale: str, sample=INTEGERS) -> list[str]:
    parsed = Locale.parse(locale)
    seen = {parsed.plural_form(n) for n in sample}
    return [c for c in ORDER if c in seen]


def main() -> int:
    identifiers = list(locale_identifiers())
    languages: dict[str, list[str]] = {}
    languages_full: dict[str, list[str]] = {}
    for identifier in identifiers:
        language = identifier.split("_")[0]
        if language not in languages:
            languages[language] = categories(language)
            languages_full[language] = categories(language, FULL)

    overrides: dict[str, list[str]] = {}
    for identifier in identifiers:
        language = identifier.split("_")[0]
        found = categories(identifier)
        if found != languages[language]:
            overrides[identifier.replace("_", "-")] = found

    payload = {
        "source": "Babel 2.19.0 (CLDR)",
        "sample": "integers 0..999",
        "order": ORDER,
        "languages": dict(sorted(languages.items())),
        "languages_full": dict(sorted(languages_full.items())),
        "locales": dict(sorted(overrides.items())),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{OUT} — 언어 {len(languages)} · 변형 {len(overrides)} · {OUT.stat().st_size:,}바이트")
    for probe in ("ko", "en", "pl", "ar", "ru", "fr", "pt-PT"):
        print(" ", probe, payload["locales"].get(probe) or payload["languages"].get(probe.split("-")[0]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
