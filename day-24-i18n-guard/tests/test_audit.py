"""감사 규칙 — 커버리지·상태·구조·복수형·용어·길이·일관성·점수."""

from __future__ import annotations

import json

import pytest

from conftest import dump
from i18n_guard.audit import audit, compare
from i18n_guard.loader import load_catalog


def rules(result) -> set[str]:
    return {finding.rule for finding in result.findings}


def one(result, rule):
    return [finding for finding in result.findings if finding.rule == rule]


# ------------------------------------------------------------------ 커버리지


def test_missing_key(make_catalog):
    catalog = make_catalog({"en.json": dump({"a": "A"}), "de.json": dump({})})
    result = audit(catalog)
    assert "missing-key" in rules(result)
    assert result.verdict == "보류"


def test_empty_and_whitespace(make_catalog):
    catalog = make_catalog({"en.json": dump({"a": "A", "b": "B"}),
                            "de.json": dump({"a": "", "b": "  "})})
    result = audit(catalog)
    assert "empty-translation" in rules(result)
    assert "whitespace-translation" in rules(result)


def test_untranslated_ratio(make_catalog):
    source = {f"k{i}": f"Text {i}" for i in range(10)}
    target = {f"k{i}": f"Ziel {i}" for i in range(3)}
    catalog = make_catalog({"en.json": dump(source), "de.json": dump(target)})
    result = audit(catalog)
    assert any("번역" in finding.detail for finding in one(result, "untranslated-ratio"))


def test_orphan_and_source_missing(make_catalog):
    catalog = make_catalog({"en.json": dump({"a": "A"}), "de.json": dump({"a": "A-de", "b": "B-de"})})
    result = audit(catalog)
    assert "orphan-key" in rules(result)
    assert "source-missing" in rules(result)


def test_source_empty(make_catalog):
    catalog = make_catalog({"en.json": dump({"a": ""}), "de.json": dump({"a": "A"})})
    assert "source-empty" in rules(audit(catalog))


def test_key_empty(make_catalog):
    catalog = make_catalog({"en.json": dump({"": ""}), "de.json": dump({"": ""})})
    result = audit(catalog)
    assert one(result, "key-empty")[0].severity == "info"


def test_messages_empty(tmp_path):
    (tmp_path / "x").mkdir()
    catalog = load_catalog(tmp_path / "x")
    assert "messages-empty" in rules(audit(catalog))


# ---------------------------------------------------------------------- 상태


def xc(strings, source="en"):
    return dump({"sourceLanguage": source, "version": "1.0", "strings": strings})


def test_state_new(make_catalog):
    catalog = make_catalog({"ios/Localizable.xcstrings": xc({
        "Hi": {"localizations": {
            "en": {"stringUnit": {"state": "translated", "value": "Hi"}},
            "ko": {"stringUnit": {"state": "new", "value": "Hi"}}}}})})
    result = audit(catalog)
    assert one(result, "state-new")[0].severity == "block"


def test_state_needs_review_and_stale(make_catalog):
    catalog = make_catalog({"ios/Localizable.xcstrings": xc({
        "A": {"localizations": {
            "en": {"stringUnit": {"state": "translated", "value": "A"}},
            "ko": {"stringUnit": {"state": "needs_review", "value": "가"}}}},
        "B": {"localizations": {
            "en": {"stringUnit": {"state": "translated", "value": "B"}},
            "ko": {"stringUnit": {"state": "stale", "value": "나"}}}}})})
    result = audit(catalog)
    assert one(result, "state-needs-review")[0].severity == "warn"
    assert one(result, "state-stale")[0].severity == "info"


def test_po_fuzzy_untranslated(make_catalog):
    text = ('msgid ""\nmsgstr "Language: ko\\nPlural-Forms: nplurals=1; plural=0;\\n"\n\n'
            '#, fuzzy\nmsgid "A"\nmsgstr "가"\n\nmsgid "B"\nmsgstr ""\n')
    catalog = make_catalog({"po/ko.po": text})
    result = audit(catalog)
    assert "po-fuzzy" in rules(result)
    assert "po-untranslated" in rules(result)


def test_po_header_mismatch(make_catalog):
    text = ('msgid ""\nmsgstr "Language: pl\\nPlural-Forms: nplurals=2; plural=(n!=1);\\n"\n\n'
            'msgid "%d file"\nmsgid_plural "%d files"\n'
            'msgstr[0] "%d plik"\nmsgstr[1] "%d pliki"\nmsgstr[2] "%d plików"\n')
    catalog = make_catalog({"po/pl.po": text})
    assert "po-header-plural-mismatch" in rules(audit(catalog))


def test_should_translate_false_is_skipped(make_catalog):
    catalog = make_catalog({"ios/Localizable.xcstrings": xc({
        "Mochi Pro": {"shouldTranslate": False, "localizations": {
            "en": {"stringUnit": {"state": "translated", "value": "Mochi Pro"}}}}})})
    assert "missing-key" not in rules(audit(catalog))


# ---------------------------------------------------------------------- 구조


def test_placeholder_missing(make_catalog):
    catalog = make_catalog({"en.json": dump({"a": "Hi {name}"}),
                            "de.json": dump({"a": "Hallo"} )})
    assert "placeholder-missing" in rules(audit(catalog))


def test_html_and_url(make_catalog):
    catalog = make_catalog({
        "en.json": dump({"a": "See <a href=\"{url}\">help</a>"}),
        "de.json": dump({"a": "Siehe Hilfe"})})
    found = rules(audit(catalog))
    assert "html-missing" in found and "placeholder-missing" in found


def test_newline_space_control(make_catalog):
    catalog = make_catalog({
        "en.json": dump({"a": "Line\nTwo", "b": "See ", "c": "Hi"}),
        "de.json": dump({"a": "Zeile Zwei", "b": "Siehe", "c": "Hi\u200b"})})
    found = rules(audit(catalog))
    assert {"newline-count", "trailing-space", "control-char"} <= found


def test_untranslated_identical(make_catalog):
    catalog = make_catalog({"en.json": dump({"a": "Cancel"}), "de.json": dump({"a": "Cancel"})})
    assert "untranslated-identical" in rules(audit(catalog))


# -------------------------------------------------------------------- 복수형


def test_plural_forms_short_and_empty(make_catalog):
    text = ('msgid ""\nmsgstr "Language: de\\nPlural-Forms: nplurals=2; plural=(n!=1);\\n"\n\n'
            'msgid "%d file"\nmsgid_plural "%d files"\nmsgstr[0] ""\n')
    catalog = make_catalog({"po/de.po": text})
    found = rules(audit(catalog))
    assert "plural-forms-short" in found
    assert "plural-form-empty" in found


def test_plural_missing_other(make_catalog):
    catalog = make_catalog({
        "en.json": dump({"a": "{n, plural, one{# item} other{# items}}"}),
        "de.json": dump({"a": "{n, plural, one{# Ding}}"})})
    assert "plural-missing-other" in rules(audit(catalog))


def test_plural_missing_category_for_russian(make_catalog):
    catalog = make_catalog({
        "en.json": dump({"a": "{n, plural, one{# item} other{# items}}"}),
        "ru.json": dump({"a": "{n, plural, one{# вещь} other{# вещей}}"})})
    result = audit(catalog)
    assert "plural-missing-category" in rules(result)


def test_plural_extra_category(make_catalog):
    catalog = make_catalog({
        "en.json": dump({"a": "{n, plural, one{# item} other{# items}}"}),
        "ko.json": dump({"a": "{n, plural, one{#개} other{#개}}"})})
    assert "plural-extra-category" in rules(audit(catalog))


def test_plural_flat_target_and_korean_exemption(make_catalog):
    source = {"a": "{n, plural, one{# item} other{# items}}"}
    de = make_catalog({"en.json": dump(source), "de.json": dump({"a": "{n} Dinge"})})
    assert "plural-flat-target" in rules(audit(de))
    ko = make_catalog({"en.json": dump(source), "ko.json": dump({"a": "{n}개"})})
    assert "plural-flat-target" not in rules(audit(ko))


def test_plural_invented(make_catalog):
    catalog = make_catalog({
        "en.json": dump({"a": "{n} items"}),
        "de.json": dump({"a": "{n, plural, other{# Dinge}}"})})
    assert "plural-invented" in rules(audit(catalog))


def test_plural_unknown_locale(make_catalog):
    catalog = make_catalog({"en.json": dump({"a": "A"}), "xx.json": dump({"a": "B"})})
    assert "plural-unknown-locale" in rules(audit(catalog))


# ---------------------------------------------------------------------- 용어


def test_glossary_missing_forbidden(make_catalog, glossary):
    catalog = make_catalog({"en.json": dump({"a": "Delete note"}),
                            "ko.json": dump({"a": "메모 삭제"})})
    result = audit(catalog, glossary=glossary)
    assert "glossary-missing" in rules(result)
    assert "glossary-forbidden" in rules(result)


def test_glossary_plural_suffix_and_particle(make_catalog, glossary):
    catalog = make_catalog({"en.json": dump({"a": "Your notes", "b": "Welcome to Mochi"}),
                            "ko.json": dump({"a": "내 노트", "b": "Mochi에 오신 것을 환영합니다"})})
    result = audit(catalog, glossary=glossary)
    assert "glossary-missing" not in rules(result)
    assert "glossary-do-not-translate" not in rules(result)


def test_glossary_do_not_translate(make_catalog, glossary):
    catalog = make_catalog({"en.json": dump({"a": "Mochi Pro"}),
                            "de.json": dump({"a": "Profi-Version"})})
    assert "glossary-do-not-translate" in rules(audit(catalog, glossary=glossary))


def test_glossary_absent_skips(make_catalog):
    catalog = make_catalog({"en.json": dump({"a": "note"}), "ko.json": dump({"a": "메모"})})
    assert not any(rule.startswith("glossary") for rule in rules(audit(catalog)))


# ---------------------------------------------------------------------- 길이


def test_length_budget_key_and_locale(make_catalog):
    catalog = make_catalog({"en.json": dump({"a": "Upgrade now"}),
                            "ko.json": dump({"a": "지금 바로 업그레이드하세요"})})
    budgets = {"default": 80, "keys": {"a": {"ko": 6}}}
    result = audit(catalog, budgets=budgets)
    assert one(result, "length-over-budget")


def test_length_budget_block_severity(make_catalog):
    catalog = make_catalog({"en.json": dump({"a": "Upgrade now"}),
                            "ko.json": dump({"a": "지금 바로 업그레이드하세요"})})
    budgets = {"keys": {"a": {"ko": 6, "severity": "block"}}}
    assert one(audit(catalog, budgets=budgets), "length-over-budget-block")[0].severity == "block"


def test_length_budget_absent_skips(make_catalog):
    catalog = make_catalog({"en.json": dump({"a": "Upgrade now"}),
                            "ko.json": dump({"a": "지금 바로 업그레이드하세요"})})
    assert not any(rule.startswith("length") for rule in rules(audit(catalog)))


# ------------------------------------------------------------------- 일관성


def test_inconsistent_translation(make_catalog):
    catalog = make_catalog({"en.json": dump({"a": "Delete note", "b": "Delete note"}),
                            "ko.json": dump({"a": "노트 삭제", "b": "메모 삭제"})})
    assert "inconsistent-translation" in rules(audit(catalog))


def test_identical_across_locales(make_catalog):
    catalog = make_catalog({
        "en.json": dump({"a": "Hello"}),
        "de.json": dump({"a": "Welcome to our application"}),
        "fr.json": dump({"a": "Welcome to our application"}),
        "ko.json": dump({"a": "Welcome to our application"})})
    assert "identical-across-locales" in rules(audit(catalog))


# ---------------------------------------------------------------------- 점수


def test_info_does_not_deduct(make_catalog):
    catalog = make_catalog({"en.json": dump({"a": "PRO"}), "ko.json": dump({"a": "PRO"})})
    result = audit(catalog)
    assert result.score == 100
    assert result.verdict == "통과"
    assert result.counts()["info"] > 0


def test_warn_deducts_and_verdict(make_catalog):
    catalog = make_catalog({"en.json": dump({"a": "Upgrade now"}),
                            "ko.json": dump({"a": "지금 바로 업그레이드하세요"})})
    result = audit(catalog, budgets={"keys": {"a": {"ko": 6}}})
    assert result.verdict == "주의"
    assert result.score == 98


def test_block_cap(make_catalog):
    files = {"en.json": dump({f"k{i}": f"Text {i}" for i in range(20)}), "de.json": dump({})}
    result = audit(make_catalog(files))
    assert result.score <= 40  # 막음 20건 × 6 = 120 → 60 감점 상한 (경고 1건 추가)
    assert result.verdict == "보류"


# --------------------------------------------------------------------- 예제


def test_broken_example(broken_audit):
    assert broken_audit.verdict == "보류"
    assert broken_audit.score < 50
    found = rules(broken_audit)
    assert {"state-new", "plural-missing-other", "po-fuzzy", "plural-forms-short",
            "glossary-forbidden", "html-missing"} <= found


def test_fixed_example(fixed_audit):
    assert fixed_audit.verdict == "통과"
    assert fixed_audit.score == 100
    assert fixed_audit.counts()["block"] == 0
    assert fixed_audit.counts()["warn"] == 0


def test_compare_broken_fixed(broken_audit, fixed_audit):
    difference = compare(broken_audit, fixed_audit)
    assert difference["score"] == (broken_audit.score, 100)
    assert difference["resolved"]
    assert difference["lost"]  # 고친 예제는 문장을 바꿨으므로 '바뀐 번역'이 있다


# ------------------------------------------------------------------- 형식


def test_bom_crlf_encoding(make_catalog):
    catalog = make_catalog({
        "en.json": dump({"a": "A"}).encode("utf-8"),
        "de.json": b"\xef\xbb\xbf" + dump({"a": "A-de"}).replace("\n", "\r\n").encode("utf-8"),
    })
    found = rules(audit(catalog))
    assert "bom" in found and "crlf" in found


def test_duplicate_key(make_catalog):
    catalog = make_catalog({"a/en.json": dump({"x": "X"}), "b/en.json": dump({"x": "Y"}),
                            "ko.json": dump({"x": "엑스"})})
    assert "duplicate-key" in rules(audit(catalog))


def test_parse_error(make_catalog):
    catalog = make_catalog({"en.json": "{oops"})
    assert "parse-error" in rules(audit(catalog))
