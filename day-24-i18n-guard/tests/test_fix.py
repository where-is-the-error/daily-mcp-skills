"""고치기 — 빠진 키만 추가, 기존 번역 불변, 손실 0."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import dump
from i18n_guard.audit import audit
from i18n_guard.fix import apply_plan, build_plan
from i18n_guard.loader import load_catalog


def additions(plan):
    return [action for action in plan if action.kind == "add"]


def test_plan_on_example(broken_catalog):
    plan = build_plan(broken_catalog)
    adds = additions(plan)
    assert {action.key for action in adds} == {"Sync failed", "sync.status"}
    assert all(action.locale == "de" for action in adds)
    manual = [action for action in plan if action.kind == "manual"]
    assert any(action.rule == "source-missing" for action in manual)


def test_plan_skips_do_not_translate(make_catalog):
    catalog = make_catalog({
        "ios/Localizable.xcstrings": dump({"sourceLanguage": "en", "strings": {
            "Mochi Pro": {"shouldTranslate": False, "localizations": {
                "en": {"stringUnit": {"state": "translated", "value": "Mochi Pro"}}}}}})})
    assert additions(build_plan(catalog)) == []


def test_plan_skips_missing_source(make_catalog):
    catalog = make_catalog({"en.json": dump({"a": "A"}), "ko.json": dump({"a": "가", "b": "나"})})
    assert all(action.key != "b" for action in additions(build_plan(catalog)))


def test_apply_json(broken_catalog, tmp_path):
    before = {path: path.read_bytes() for path in broken_catalog.root.rglob("*") if path.is_file()}
    result = apply_plan(broken_catalog, tmp_path / "out")
    assert result.added == 2
    assert result.lost == []
    assert result.errors == []
    after = json.loads((tmp_path / "out/messages/de.json").read_text(encoding="utf-8"))
    assert after["Sync failed"] == "Sync failed"
    assert after["sync.status"] == "Synced {time}"
    assert after["home.title"] == "Deine Notizen"
    for path, content in before.items():
        assert path.read_bytes() == content
    catalog = load_catalog(tmp_path / "out")
    assert audit(catalog).score >= 32


def test_apply_fixed_is_noop(fixed_catalog, tmp_path):
    result = apply_plan(fixed_catalog, tmp_path / "out")
    assert result.added == 0
    assert result.lost == []
    assert result.score_after == 100


def test_apply_refuses_inside_root(broken_catalog):
    with pytest.raises(ValueError):
        apply_plan(broken_catalog, broken_catalog.root / "inside")


def test_apply_xcstrings(make_catalog, tmp_path):
    catalog = make_catalog({"ios/Localizable.xcstrings": dump({"sourceLanguage": "en", "strings": {
        "Hi": {"localizations": {"en": {"stringUnit": {"state": "translated", "value": "Hi"}}}},
        "Bye": {"localizations": {
            "en": {"stringUnit": {"state": "translated", "value": "Bye"}},
            "ko": {"stringUnit": {"state": "translated", "value": "안녕"}}}}}})})
    result = apply_plan(catalog, tmp_path / "out")
    assert result.added == 1
    data = json.loads((tmp_path / "out/ios/Localizable.xcstrings").read_text(encoding="utf-8"))
    assert data["strings"]["Hi"]["localizations"]["ko"]["stringUnit"]["state"] == "new"
    assert data["strings"]["Hi"]["localizations"]["ko"]["stringUnit"]["value"] == "Hi"
    assert data["strings"]["Bye"]["localizations"]["ko"]["stringUnit"]["value"] == "안녕"


def test_apply_po(make_catalog, tmp_path):
    de = ('msgid ""\nmsgstr "Language: de\\nPlural-Forms: nplurals=2; plural=(n!=1);\\n"\n\n'
          'msgid "A"\nmsgstr "A-de"\n')
    ko = ('msgid ""\nmsgstr "Language: ko\\nPlural-Forms: nplurals=1; plural=0;\\n"\n\n'
          'msgid "A"\nmsgstr "가"\n\nmsgid "B"\nmsgstr "나"\n')
    catalog = make_catalog({"po/de.po": de, "po/ko.po": ko})
    result = apply_plan(catalog, tmp_path / "out")
    assert result.added == 1
    text = (tmp_path / "out/po/de.po").read_text(encoding="utf-8")
    assert 'msgid "B"' in text and 'msgstr ""' in text
    assert "A-de" in text
    assert result.lost == []


def test_apply_arb(make_catalog, tmp_path):
    catalog = make_catalog({
        "l10n/app_en.arb": dump({"@@locale": "en", "hello": "Hello"}),
        "l10n/app_ko.arb": dump({"@@locale": "ko", "other": "다른"})})
    result = apply_plan(catalog, tmp_path / "out")
    assert result.added == 1
    data = json.loads((tmp_path / "out/l10n/app_ko.arb").read_text(encoding="utf-8"))
    assert data["hello"] == "Hello"
    assert data["other"] == "다른"


def test_apply_strings(make_catalog, tmp_path):
    catalog = make_catalog({
        "en.lproj/Localizable.strings": '"hello" = "Hello";\n',
        "ko.lproj/Localizable.strings": '"other" = "다른";\n'})
    result = apply_plan(catalog, tmp_path / "out")
    assert result.added == 1
    text = (tmp_path / "out/ko.lproj/Localizable.strings").read_text(encoding="utf-8")
    assert '"hello" = "Hello";' in text and "다른" in text


def test_plan_lists_parse_error_as_manual(make_catalog):
    catalog = make_catalog({"en.json": dump({"a": "A"}), "ko.json": "{broken"})
    plan = build_plan(catalog)
    assert any(action.rule == "parse-error" for action in plan if action.kind == "manual")
