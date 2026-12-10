"""감사 — 번역률이 아니라 '이대로 배포해도 되는가'를 잰다."""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from . import icu, placeholders, rules as rulebook
from .model import AuditResult, Catalog, Finding, Message, Translation, display_width
from .plural import (ORDER, categories_for_indices, extra_categories, index_map,
                     integer_categories, is_known, missing_categories, required_categories)

_PLURAL_KINDS = {"plural", "selectordinal"}
_ISSUE_RULE = {
    "printf-count": "placeholder-count",
    "printf-type": "placeholder-type",
    "printf-escape": "placeholder-count",
    "printf-name": "placeholder-name",
    "printf-index": "placeholder-index",
    "brace-missing": "placeholder-missing",
    "brace-extra": "placeholder-extra",
    "brace-count": "placeholder-count",
    "icu-broken": "icu-syntax",
    "icu-arg-missing": "icu-arg-missing",
    "icu-arg-extra": "icu-arg-extra",
    "icu-arg-type": "icu-arg-type",
    "icu-select-keys": "icu-select-keys",
    "icu-plural-exact": "icu-plural-exact",
    "html-missing": "html-missing",
    "html-extra": "html-extra",
    "html-unbalanced": "html-unbalanced",
    "url-missing": "url-missing",
    "email-missing": "email-missing",
    "newline": "newline-count",
    "leading-space": "leading-space",
    "trailing-space": "trailing-space",
    "control-char": "control-char",
    "ellipsis": "ellipsis-style",
    "punctuation": "punctuation-end",
}


class _Collector:
    def __init__(self) -> None:
        self.findings: list[Finding] = []
        self._seen: set[tuple] = set()

    def add(self, rule: str, locale: str, key: str, detail: str, fix: str = "",
            severity: str = "", data: dict | None = None) -> None:
        level = severity or rulebook.severity(rule)
        signature = (rule, locale, key, detail, level)
        if signature in self._seen:
            return
        self._seen.add(signature)
        self.findings.append(Finding(rule=rule, severity=level, locale=locale, key=key,
                                     detail=detail, fix=fix or (rulebook.rule(rule).fix
                                                               if rulebook.rule(rule) else ""),
                                     data=data or {}))


def source_text(message: Message) -> str:
    return message.source if message.source is not None else message.key


def _has_plural(message: Message, translation: Translation | None = None) -> bool:
    if message.source_plural:
        return True
    if message.source and icu.has_plural(message.source):
        return True
    if translation and translation.plural:
        return True
    if translation and translation.text and icu.has_plural(translation.text):
        return True
    return False


def _target_categories(translation: Translation, locale: str = "") -> tuple[bool, set[str]]:
    if translation.plural:
        if translation.plural_kind == "index":
            from .plural import categories_for_indices
            mapped = categories_for_indices(locale, len(translation.plural))
            return True, set(mapped) if mapped else set(translation.plural)
        return True, set(translation.plural)
    if translation.text and icu.looks_icu(translation.text):
        try:
            found = icu.structure(translation.text)
        except icu.IcuError:
            return False, set()
        for name, arg_type in found.args.items():
            if arg_type in _PLURAL_KINDS:
                return True, set(found.options.get(name, []))
    return False, set()


def audit(catalog: Catalog, glossary: dict | None = None, budgets: dict | None = None) -> AuditResult:
    out = _Collector()
    glossary = glossary if glossary is not None else catalog.glossary
    budgets = budgets if budgets is not None else catalog.budgets

    if not catalog.messages:
        out.add("messages-empty", "", "", "메시지 0개")

    for info in catalog.files:
        if info.error:
            out.add("parse-error", ",".join(info.locales), info.rel, info.error)
        if info.bom:
            out.add("bom", ",".join(info.locales), info.rel, "BOM 있음")
        if info.crlf:
            out.add("crlf", ",".join(info.locales), info.rel, "CRLF 줄바꿈")
        if info.encoding not in ("utf-8", "utf-8-sig"):
            out.add("encoding-fallback", ",".join(info.locales), info.rel, info.encoding)
        if info.fmt == "po":
            forms = info.extra.get("plural_forms")
            actual = info.extra.get("max_forms") or 0
            locale = info.locales[0] if info.locales else ""
            if forms and actual and forms != actual:
                out.add("po-header-plural-mismatch", locale, info.rel,
                        f"nplurals={forms} vs 실제 항목 형식 {actual}개")
            if info.extra.get("obsolete"):
                out.add("po-obsolete", locale, info.rel,
                        f"obsolete {info.extra['obsolete']}개")
            if info.extra.get("malformed"):
                out.add("po-malformed", locale, info.rel,
                        f"읽지 못한 항목 {info.extra['malformed']}개")

    for key, locale in catalog.duplicates:
        out.add("duplicate-key", locale, key, "같은 키가 두 파일/두 번에 있음")

    source = catalog.source_locale
    locales = catalog.translation_locales()
    for message in catalog.messages.values():
        if not message.key.strip():
            out.add("key-empty", "", message.key, "키가 빈 문자열")
        if not source_text(message).strip() and message.key.strip():
            out.add("source-empty", source, message.key, "원문이 비어 있음")
        if message.source is None and not catalog.source_from_msgid:
            out.add("source-missing", source, message.key, "소스 카탈로그에 이 키가 없음")

    stats_locales: dict[str, dict] = {}
    per_locale_targets: dict[str, list[tuple[Message, Translation]]] = defaultdict(list)

    for locale in locales:
        if not is_known(locale):
            out.add("plural-unknown-locale", locale, "", f"{locale} — CLDR 복수형 표에 없음")
        total = 0
        present = missing = empty = same = 0
        for message in catalog.messages.values():
            if not message.key.strip():
                continue
            if message.metadata.get("shouldTranslate") is False:
                continue
            total += 1
            translation = message.get(locale)
            source_value = source_text(message)
            if translation is None:
                missing += 1
                out.add("missing-key", locale, message.key, "번역 없음")
                continue
            if "fuzzy" in translation.flags:
                out.add("po-fuzzy", locale, message.key, "fuzzy")
            state = (translation.state or "").lower()
            if state == "new":
                out.add("state-new", locale, message.key, "상태 new — 소스가 출하됨")
            elif state in ("needs_review", "needsreview"):
                out.add("state-needs-review", locale, message.key, "상태 needs_review")
            elif state in ("stale",):
                out.add("state-stale", locale, message.key, "상태 stale")
            if message.metadata.get("extractionState") == "stale":
                out.add("state-stale", locale, message.key, "extractionState stale")
            if not translation.present or translation.is_empty:
                empty += 1
                rule = "po-untranslated" if message.origin == "po" else "empty-translation"
                detail = "msgstr 비어 있음" if rule == "po-untranslated" else "값이 비어 있음"
                if translation.text is not None and translation.text and not translation.text.strip():
                    rule, detail = "whitespace-translation", "공백만 있음"
                out.add(rule, locale, message.key, detail)
                if translation.plural or message.source_plural:
                    _check_plural(out, message, locale, translation, source_value)
                continue
            present += 1
            per_locale_targets[locale].append((message, translation))

            merged = translation.merged_text()
            if merged.strip() == source_value.strip() and len(source_value.strip()) > 1 \
                    and not translation.plural:
                same += 1
                out.add("untranslated-identical", locale, message.key, "원문과 같음")

            _check_structure(out, message, locale, translation, source_value, catalog)
            _check_plural(out, message, locale, translation, source_value)

        coverage = (present / total) if total else 0.0
        if total >= 10 and coverage < 0.8:
            out.add("untranslated-ratio", locale, "",
                    f"번역 {present:,}/{total:,} ({coverage:.0%})")
        stats_locales[locale] = {"keys": total, "present": present, "missing": missing,
                                 "empty": empty, "same": same, "coverage": round(coverage, 4)}

    _check_orphans(out, catalog, source, locales)
    _check_glossary(out, catalog, glossary, locales)
    _check_length(out, catalog, budgets, locales)
    _check_consistency(out, per_locale_targets)
    _check_identical_across(out, catalog, locales)

    counts = Counter(f.severity for f in out.findings)
    block_points = min(60, 6 * counts.get("block", 0))
    warn_points = min(25, 2 * counts.get("warn", 0))
    # 참고(info)는 감점하지 않는다 — 브랜드명처럼 원문과 같은 번역이 정상인 경우가 많다
    score = max(0, 100 - block_points - warn_points)
    verdict = "보류" if counts.get("block") else ("주의" if counts.get("warn") else "통과")

    stats = {
        "keys": len(catalog.messages),
        "locales": stats_locales,
        "source": source,
        "files": len(catalog.files),
        "formats": sorted(set(catalog.formats)),
        "rules": rulebook.stats()["total"],
        "plural": {locale: required_categories(locale) or [] for locale in locales},
        "blocks": counts.get("block", 0),
        "warns": counts.get("warn", 0),
        "infos": counts.get("info", 0),
        "by_rule": dict(Counter(f.rule for f in out.findings)),
        "by_area": dict(Counter(rulebook.RULES[f.rule].area for f in out.findings
                                if f.rule in rulebook.RULES)),
    }
    return AuditResult(catalog=catalog, findings=out.findings, score=score, verdict=verdict,
                       stats=stats)


def _check_structure(out: _Collector, message: Message, locale: str, translation: Translation,
                     source_value: str, catalog: Catalog) -> None:
    pairs: list[tuple[str, str]] = []
    if translation.plural:
        source_branches = message.metadata.get("source_branches") or {}
        if translation.plural_kind == "index":
            mapped = index_map(locale, len(translation.plural))
            for index, value in translation.plural.items():
                category = mapped.get(str(index), "")
                reference = message.source if category == "one" and message.source \
                    else (message.source_plural or source_value)
                pairs.append((reference, value))
        else:
            for category, value in translation.plural.items():
                reference = (source_branches.get(category) or source_branches.get("other")
                             or message.source_plural or source_value)
                pairs.append((reference, value))
    elif translation.text is not None:
        if message.source and icu.looks_icu(message.source) and icu.looks_icu(translation.text):
            source_branches = icu.branch_texts(message.source)
            target_branches = icu.branch_texts(translation.text)
            shared = sorted(set(source_branches) & set(target_branches))
            for argument in shared:
                for category, branch in target_branches[argument].items():
                    reference = source_branches[argument].get(category) \
                        or source_branches[argument].get("other")
                    if reference is not None:
                        pairs.append((reference, branch))
        if not pairs:
            pairs.append((message.source_plural or source_value, translation.text))
    seen: set[str] = set()
    for reference, branch in pairs:
        if not (reference or "").strip() or not (branch or "").strip():
            continue
        for issue in placeholders.diff(reference, branch):
            rule_id = _ISSUE_RULE.get(issue.kind)
            if not rule_id or rule_id in seen:
                continue
            seen.add(rule_id)
            out.add(rule_id, locale, message.key, issue.detail, severity=issue.severity)


def _check_plural(out: _Collector, message: Message, locale: str, translation: Translation,
                  source_value: str) -> None:
    source_plural = bool(message.source_plural) or (
        bool(source_value) and icu.has_plural(source_value))
    target_plural, categories = _target_categories(translation, locale)
    if not source_plural and not target_plural:
        return
    if source_plural and not target_plural:
        required = required_categories(locale)
        if required == ["other"]:
            return  # 한국어·일본어·중국어는 단수형 하나로 충분하다
        out.add("plural-flat-target", locale, message.key, "원문은 복수형, 번역은 단수")
        return
    if target_plural and not source_plural:
        out.add("plural-invented", locale, message.key, "원문은 단수, 번역에 복수형")
        return

    if translation.plural_kind == "index":
        required = integer_categories(locale)
        count = len(translation.plural)
        if required:
            if count < len(required):
                out.add("plural-forms-short", locale, message.key,
                        f"형식 {count}개 < {locale} 범주 {len(required)}개 "
                        f"({', '.join(required)})")
        for index, value in translation.plural.items():
            if not value.strip():
                out.add("plural-form-empty", locale, message.key, f"msgstr[{index}] 빔")
        return

    exact = {cat for cat in categories if cat.startswith("=")}
    plain = {cat for cat in categories if not cat.startswith("=")}
    unknown = plain - set(ORDER)
    if unknown:
        out.add("plural-unknown-category", locale, message.key,
                "모르는 범주: " + ", ".join(sorted(unknown)))
    if "other" not in plain:
        out.add("plural-missing-other", locale, message.key, "other 범주 없음")
    for category in missing_categories(locale, plain):
        if category == "other":
            continue
        out.add("plural-missing-category", locale, message.key,
                f"{locale} 에 필요한 '{category}' 범주 없음")
    extra = extra_categories(locale, plain)
    if extra:
        out.add("plural-extra-category", locale, message.key,
                "쓰지 않는 범주: " + ", ".join(extra))


def _check_orphans(out: _Collector, catalog: Catalog, source: str, locales: list[str]) -> None:
    if catalog.source_from_msgid or source not in catalog.locales:
        return
    for message in catalog.messages.values():
        if message.get(source) is not None:
            continue
        if message.origin == "po" and message.source is not None:
            continue  # gettext 는 msgid 가 원문이다
        others = [locale for locale in locales if message.get(locale) is not None]
        if others:
            out.add("orphan-key", ",".join(others[:3]), message.key,
                    f"소스({source})에 없음")


def _term_pattern(term: str) -> re.Pattern:
    if re.fullmatch(r"[\x00-\x7f]+", term):
        # 한국어 조사가 붙어도(Mochi에) 경계로 본다 — ASCII 단어 문자만 경계로 센다
        return re.compile(r"(?<![A-Za-z0-9_])" + re.escape(term) + r"(?:s|es)?(?![A-Za-z0-9_])",
                          re.I)
    return re.compile(re.escape(term), re.I)


def _check_glossary(out: _Collector, catalog: Catalog, glossary: dict | None,
                    locales: list[str]) -> None:
    if not glossary:
        return
    terms = [t for t in glossary.get("terms", []) if isinstance(t, dict) and t.get("term")]
    if not terms:
        return
    for message in catalog.messages.values():
        source_value = source_text(message)
        if not source_value:
            continue
        for term in terms:
            pattern = _term_pattern(term["term"])
            if not pattern.search(source_value):
                continue
            severity = term.get("severity", "warn")
            keep = bool(term.get("do_not_translate"))
            for locale in locales:
                translation = message.get(locale)
                if translation is None or not translation.present:
                    continue
                text = translation.merged_text()
                if not text:
                    continue
                if keep:
                    if not pattern.search(text):
                        out.add("glossary-do-not-translate", locale, message.key,
                                f"'{term['term']}' 가 번역문에 없음", severity="block")
                    continue
                allowed = (term.get("translations") or {}).get(locale)
                if allowed is None:
                    allowed = (term.get("translations") or {}).get(locale.split("-")[0])
                if allowed:
                    choices = [allowed] if isinstance(allowed, str) else list(allowed)
                    if choices and not any(choice and choice in text for choice in choices):
                        out.add("glossary-missing", locale, message.key,
                                f"'{term['term']}' → {', '.join(choices)} 중 없음",
                                severity=severity)
                forbidden = (term.get("forbidden") or {}).get(locale) or \
                            (term.get("forbidden") or {}).get(locale.split("-")[0])
                if forbidden:
                    choices = [forbidden] if isinstance(forbidden, str) else list(forbidden)
                    hits = [choice for choice in choices if choice and choice in text]
                    if hits:
                        out.add("glossary-forbidden", locale, message.key,
                                f"금지 역어: {', '.join(hits)}", severity="block")


def _budget_for(budgets: dict, key: str, locale: str) -> tuple[int | None, str]:
    default = budgets.get("default")
    entry = (budgets.get("keys") or {}).get(key)
    severity = budgets.get("severity", "warn")
    if entry is None:
        return (int(default) if default else None), severity
    if isinstance(entry, int):
        return entry, severity
    if isinstance(entry, dict):
        if locale in entry:
            return int(entry[locale]), entry.get("severity", severity)
        language = locale.split("-")[0]
        if language in entry:
            return int(entry[language]), entry.get("severity", severity)
        if "default" in entry:
            return int(entry["default"]), entry.get("severity", severity)
        if "severity" in entry:
            severity = entry["severity"]
    return (int(default) if default else None), severity


def _check_length(out: _Collector, catalog: Catalog, budgets: dict | None,
                  locales: list[str]) -> None:
    if not budgets:
        return
    for message in catalog.messages.values():
        for locale in locales:
            translation = message.get(locale)
            if translation is None or not translation.present:
                continue
            text = translation.merged_text()
            if not text:
                continue
            limit, severity = _budget_for(budgets, message.key, locale)
            if limit is None:
                continue
            width = display_width(text)
            if width <= limit:
                continue
            rule_id = "length-over-budget-block" if severity == "block" else "length-over-budget"
            out.add(rule_id, locale, message.key, f"{width} > 예산 {limit} (폭 기준)")


def _normalized(text: str) -> str:
    return re.sub(r"[\s.!?。！？…]+$", "", text.strip())


def _check_consistency(out: _Collector, per_locale: dict[str, list[tuple[Message, Translation]]]) -> None:
    for locale, items in per_locale.items():
        groups: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for message, translation in items:
            source_value = source_text(message).strip()
            text = translation.merged_text().strip()
            if len(source_value) < 4 or len(text) < 2 or translation.plural:
                continue
            groups[source_value].append((message.key, text))
        for source_value, pairs in groups.items():
            variants: dict[str, list[str]] = defaultdict(list)
            for key, text in pairs:
                variants[_normalized(text)].append(key)
            if len(variants) < 2:
                continue
            sample = " / ".join(f"'{text}'" for text in list(variants)[:2])
            keys = ", ".join(key for key, _ in pairs[:2])
            out.add("inconsistent-translation", locale, pairs[0][0],
                    f"'{source_value}' → {sample} ({keys})")


def _check_identical_across(out: _Collector, catalog: Catalog, locales: list[str]) -> None:
    for message in catalog.messages.values():
        source_value = source_text(message)
        texts: dict[str, list[str]] = defaultdict(list)
        for locale in locales:
            translation = message.get(locale)
            if translation is None or not translation.present:
                continue
            text = translation.merged_text().strip()
            if len(text) >= 12 and text != source_value.strip() and not translation.plural:
                texts[text].append(locale)
        for text, found in texts.items():
            if len(found) >= 3:
                out.add("identical-across-locales", ",".join(found), message.key,
                        f"{len(found)}개 언어가 같은 문장")


def compare(before: AuditResult, after: AuditResult) -> dict:
    def keyed(result: AuditResult) -> dict[tuple, int]:
        out: dict[tuple, int] = defaultdict(int)
        for finding in result.findings:
            out[(finding.rule, finding.locale)] += 1
        return out

    old, new = keyed(before), keyed(after)
    resolved = {k: v - new.get(k, 0) for k, v in old.items() if v > new.get(k, 0)}
    appeared = {k: v - old.get(k, 0) for k, v in new.items() if v > old.get(k, 0)}
    lost = []
    for key, message in before.catalog.messages.items():
        for locale, translation in message.translations.items():
            if not translation.present:
                continue
            now = after.catalog.messages.get(key)
            now_translation = now.get(locale) if now else None
            if now_translation is None or not now_translation.present \
                    or now_translation.merged_text() != translation.merged_text():
                lost.append((key, locale))
    return {"before": before, "after": after, "resolved": resolved, "appeared": appeared,
            "lost": lost, "score": (before.score, after.score)}
