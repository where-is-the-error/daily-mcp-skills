"""형식별 읽기 — po · xcstrings · json · arb · strings · 로케일 이름."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import dump, po_file
from i18n_guard.loader import load_catalog
from i18n_guard.parsers import (locale_from_name, parse_arb, parse_json, parse_po, parse_strings,
                                parse_xcstrings, read_text, unescape_po, escape_po)


# ------------------------------------------------------------------------- po


def test_po_basic():
    text = po_file("ko", ['msgid "Hello"\nmsgstr "안녕하세요"'], "nplurals=1; plural=0;")
    bundle = parse_po(text, "ko")
    assert bundle.fmt == "po"
    assert bundle.locale == "ko"
    entry = bundle.messages["Hello"]
    assert entry.source == "Hello"
    assert entry.get("ko").text == "안녕하세요"
    assert entry.get("ko").present is True


def test_po_context_key():
    text = po_file("de", ['msgctxt "menu"\nmsgid "Open"\nmsgstr "Öffnen"'])
    bundle = parse_po(text, "de")
    assert "menu\u0004Open" in bundle.messages
    assert bundle.messages["menu\u0004Open"].context == "menu"


def test_po_plural_forms():
    text = po_file("pl", ['msgid "%d file"\nmsgid_plural "%d files"\n'
                          'msgstr[0] "%d plik"\nmsgstr[1] "%d pliki"\nmsgstr[2] "%d plików"'],
                   "nplurals=3; plural=(n==1 ? 0 : 1);")
    bundle = parse_po(text, "pl")
    translation = bundle.messages["%d file"].get("pl")
    assert translation.plural == {"0": "%d plik", "1": "%d pliki", "2": "%d plików"}
    assert translation.present is True
    assert bundle.stats["plural_forms"] == 3


def test_po_untranslated_and_fuzzy():
    text = po_file("ko", ['msgid "Empty"\nmsgstr ""', '#, fuzzy\nmsgid "Fuzzy"\nmsgstr "흐림"'])
    bundle = parse_po(text, "ko")
    assert bundle.messages["Empty"].get("ko").present is False
    assert "fuzzy" in bundle.messages["Fuzzy"].get("ko").flags
    assert bundle.stats["fuzzy"] == 1
    assert bundle.stats["untranslated"] == 1


def test_po_obsolete_is_counted_not_added():
    text = po_file("de", ['msgid "Live"\nmsgstr "Lebt"', '#~ msgid "Gone"\n#~ msgstr "Weg"'])
    bundle = parse_po(text, "de")
    assert "Live" in bundle.messages
    assert "Gone" not in bundle.messages
    assert bundle.stats["obsolete"] == 1


def test_po_multiline_and_escapes():
    text = po_file("ko", ['msgid "Line one\\n"\n"Line two \\"quoted\\""\n'
                          'msgstr "첫 줄\\n"\n"둘째 줄 \\"인용\\""'])
    bundle = parse_po(text, "ko")
    source = 'Line one\nLine two "quoted"'
    assert source in bundle.messages
    assert bundle.messages[source].get("ko").text == '첫 줄\n둘째 줄 "인용"'


def test_po_malformed_line_is_counted():
    text = po_file("ko", ['msgid "A"\nmsgstr "가"', "this is not po"])
    bundle = parse_po(text, "ko")
    assert bundle.stats["malformed"] == 1


def test_po_without_plural_header_note():
    text = po_file("ko", ['msgid "%d file"\nmsgid_plural "%d files"\nmsgstr[0] "%d개"'])
    bundle = parse_po(text, "ko")
    assert any("Plural-Forms" in note for note in bundle.notes)


@pytest.mark.parametrize("raw,decoded", [
    ("a\\nb", "a\nb"),
    ("a\\tb", "a\tb"),
    ("a\\\"b", 'a"b'),
    ("a\\\\b", "a\\b"),
    ("\\x41", "A"),
    ("\\101", "A"),
    ("\\u0041", "A"),
])
def test_unescape_po(raw, decoded):
    assert unescape_po(raw) == decoded


def test_escape_po_roundtrip():
    text = 'a\nb\t"c"\\d'
    assert unescape_po(escape_po(text)) == text


# ------------------------------------------------------------------ xcstrings


def test_xcstrings_states_and_source():
    data = {
        "sourceLanguage": "en",
        "version": "1.0",
        "strings": {
            "Hello": {
                "localizations": {
                    "en": {"stringUnit": {"state": "translated", "value": "Hello there"}},
                    "ko": {"stringUnit": {"state": "new", "value": "Hello there"}},
                }
            }
        },
    }
    bundle = parse_xcstrings(dump(data))
    message = bundle.messages["Hello"]
    assert message.source == "Hello there"
    assert message.get("ko").state == "new"
    assert bundle.source_locale == "en"


def test_xcstrings_plural_variations():
    data = {
        "sourceLanguage": "en",
        "strings": {
            "You have %lld notes": {
                "localizations": {
                    "en": {"variations": {"plural": {
                        "one": {"stringUnit": {"state": "translated", "value": "You have 1 note"}},
                        "other": {"stringUnit": {"state": "translated", "value": "You have %lld notes"}}}}},
                    "de": {"variations": {"plural": {
                        "one": {"stringUnit": {"state": "translated", "value": "Du hast 1 Notiz"}},
                        "other": {"stringUnit": {"state": "translated", "value": "Du hast %lld Notizen"}}}}},
                }
            }
        },
    }
    bundle = parse_xcstrings(dump(data))
    message = bundle.messages["You have %lld notes"]
    assert message.get("de").plural_kind == "category"
    assert set(message.get("de").plural) == {"one", "other"}
    assert message.source_plural == "You have %lld notes"
    assert message.metadata["source_branches"]["one"] == "You have 1 note"


def test_xcstrings_device_variation_note():
    data = {"sourceLanguage": "en", "strings": {"Hi": {"localizations": {"en": {
        "variations": {"device": {"iphone": {"stringUnit": {"state": "translated", "value": "Hi"}}}}}}}}}
    bundle = parse_xcstrings(dump(data))
    assert bundle.messages["Hi"].get("en").note == "device"
    assert any("device" in note for note in bundle.notes)


def test_xcstrings_should_translate_false():
    data = {"sourceLanguage": "en", "strings": {"Mochi Pro": {
        "shouldTranslate": False,
        "localizations": {"en": {"stringUnit": {"state": "translated", "value": "Mochi Pro"}}}}}}
    bundle = parse_xcstrings(dump(data))
    assert bundle.messages["Mochi Pro"].metadata["shouldTranslate"] is False


def test_xcstrings_source_key_when_no_en_localization():
    data = {"sourceLanguage": "en", "strings": {"Settings": {
        "localizations": {"ko": {"stringUnit": {"state": "translated", "value": "설정"}}}}}}
    bundle = parse_xcstrings(dump(data))
    message = bundle.messages["Settings"]
    assert message.source == "Settings"
    assert message.get("en").present is True


def test_xcstrings_bad_json():
    bundle = parse_xcstrings("{oops")
    assert "JSON" in bundle.error


def test_xcstrings_missing_strings():
    bundle = parse_xcstrings('{"version": "1.0"}')
    assert "strings" in bundle.error


# ------------------------------------------------------------------------ json


def test_json_nested_flatten():
    bundle = parse_json(dump({"a": {"b": "x", "c": {"d": "y"}}}), "en")
    assert set(bundle.messages) == {"a.b", "a.c.d"}
    assert bundle.messages["a.b"].source == "x"


def test_json_duplicate_keys():
    bundle = parse_json('{"a": "x", "a": "y"}', "en")
    assert bundle.duplicates == ["a"]


def test_json_nested_duplicate_keys():
    bundle = parse_json('{"a": {"b": "x", "b": "y"}}', "en")
    assert "a.b" in bundle.duplicates


def test_json_non_string_values():
    bundle = parse_json(dump({"count": 3, "flag": True, "list": ["a", "b"]}), "en")
    assert bundle.messages["count"].get("en").text == "3"
    assert bundle.stats["non_strings"] == 3


def test_json_bad_json():
    assert "JSON" in parse_json("{oops", "en").error


def test_json_top_level_array():
    assert "객체" in parse_json("[]", "en").error


def test_json_source_only_for_en():
    assert parse_json(dump({"a": "x"}), "de").messages["a"].source is None


# ------------------------------------------------------------------------- arb


def test_arb_locale_and_metadata():
    text = dump({"@@locale": "ko", "@title": {"description": "t"}, "title": "제목"})
    bundle = parse_arb(text, "ko")
    assert bundle.locale == "ko"
    assert bundle.messages["title"].get("ko").text == "제목"
    assert bundle.messages["title"].metadata["description"] == "t"


def test_arb_without_locale_uses_hint():
    bundle = parse_arb(dump({"title": "Titel"}), "de")
    assert bundle.locale == "de"
    assert "@@locale" in bundle.notes[0]


def test_arb_bad_json():
    assert "JSON" in parse_arb("{oops", "de").error


# ---------------------------------------------------------------------- strings


def test_strings_parse():
    text = '/* comment */\n"greeting" = "Hello \\"you\\"";\n"empty" = "";\n'
    bundle = parse_strings(text, "ko-KR")
    assert bundle.messages["greeting"].get("ko-KR").text == 'Hello "you"'
    assert bundle.messages["empty"].get("ko-KR").present is False


# ----------------------------------------------------------------- 로케일 이름


@pytest.mark.parametrize("path,locale", [
    ("app_ko.arb", "ko"),
    ("material_zh_Hans.arb", "zh-Hans"),
    ("next-de.json", "de"),
    ("git-ko.po", "ko"),
    ("django-zh_Hans.po", "zh-Hans"),
    ("en.json", "en"),
    ("pt-BR.json", "pt-BR"),
    ("ko.lproj/Localizable.strings", "ko"),
    ("locales/ko/LC_MESSAGES/django.po", "ko"),
])
def test_locale_from_name(path, locale):
    assert locale_from_name(Path(path)) == locale


# --------------------------------------------------------------------- read


def test_read_text_bom(tmp_path):
    path = tmp_path / "a.json"
    path.write_bytes(b"\xef\xbb\xbf{}")
    text, encoding, bom = read_text(path)
    assert text == "{}" and encoding == "utf-8-sig" and bom is True


def test_read_text_cp949(tmp_path):
    path = tmp_path / "a.json"
    path.write_bytes('{"a": "한글"}'.encode("cp949"))
    text, encoding, bom = read_text(path)
    assert "한글" in text and encoding == "cp949" and bom is False


# -------------------------------------------------------------------- loader


def test_loader_mixed_formats(make_catalog):
    catalog = make_catalog({
        "messages/en.json": dump({"a": "A"}),
        "messages/ko.json": dump({"a": "가"}),
        "ios/Localizable.xcstrings": dump({"sourceLanguage": "en", "strings": {
            "B": {"localizations": {"en": {"stringUnit": {"state": "translated", "value": "B"}},
                                     "ko": {"stringUnit": {"state": "translated", "value": "나"}}}}}}),
    })
    assert set(catalog.messages) == {"a", "B"}
    assert set(catalog.formats) == {"json", "xcstrings"}
    assert "ko" in catalog.locales


def test_loader_skips_unknown_files(make_catalog):
    catalog = make_catalog({"messages/en.json": dump({"a": "A"}), "notes.txt": "ignore"})
    assert [info.fmt for info in catalog.files] == ["json"]


def test_loader_bad_json_note(make_catalog):
    catalog = make_catalog({"en.json": "{oops"})
    assert any("JSON" in note for note in catalog.notes)


def test_loader_duplicates(make_catalog):
    catalog = make_catalog({"a/en.json": dump({"a": "A"}), "b/en.json": dump({"a": "A2"})})
    assert catalog.duplicates == [("a", "en")]


def test_loader_glossary_and_budgets(tmp_path, make_catalog):
    glossary = tmp_path / "g.json"
    glossary.write_text(dump({"terms": [{"term": "x"}]}), encoding="utf-8")
    budgets = tmp_path / "b.json"
    budgets.write_text(dump({"default": 10}), encoding="utf-8")
    base = tmp_path / "case"
    base.mkdir()
    (base / "en.json").write_text(dump({"a": "A"}), encoding="utf-8")
    catalog = load_catalog(base, glossary=str(glossary), budgets=str(budgets))
    assert catalog.glossary["terms"][0]["term"] == "x"
    assert catalog.budgets["default"] == 10
