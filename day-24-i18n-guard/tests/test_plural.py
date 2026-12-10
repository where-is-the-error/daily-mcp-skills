"""CLDR 표·로케일 코드·gettext 복수형 인덱스."""

from __future__ import annotations

import pytest

from i18n_guard import plural


@pytest.mark.parametrize("locale,expected", [
    ("ko", ["other"]),
    ("ko-KR", ["other"]),
    ("ja", ["other"]),
    ("zh-Hans", ["other"]),
    ("en", ["one", "other"]),
    ("de", ["one", "other"]),
    ("fr", ["one", "other"]),
    ("pl", ["one", "few", "many", "other"]),
    ("ru", ["one", "few", "many", "other"]),
    ("cs", ["one", "few", "other"]),
    ("ar", ["zero", "one", "two", "few", "many", "other"]),
    ("be", ["one", "few", "many", "other"]),
    ("he", ["one", "two", "other"]),
])
def test_required_categories(locale, expected):
    assert plural.required_categories(locale) == expected


def test_unknown_language_is_none():
    assert plural.required_categories("xx-YY") is None
    assert plural.is_known("xx-YY") is False


@pytest.mark.parametrize("raw,normalized", [
    ("ko_KR", "ko-KR"),
    ("ko_KR.UTF-8", "ko-KR"),
    ("zh_Hans", "zh-Hans"),
    ("zh-hans", "zh-Hans"),
    ("pt-br", "pt-BR"),
    ("en", "en"),
    ("EN_us", "en-US"),
    ("", ""),
])
def test_normalize_locale(raw, normalized):
    assert plural.normalize_locale(raw) == normalized


def test_language_of():
    assert plural.language_of("zh-Hans") == "zh"
    assert plural.language_of("pt_BR.UTF-8") == "pt"


def test_categories_for_indices():
    assert plural.categories_for_indices("pl", 3) == ["one", "few", "many"]
    assert plural.categories_for_indices("pl", 2) is None
    assert plural.categories_for_indices("ko", 1) == ["other"]
    assert plural.categories_for_indices("xx", 2) is None


def test_index_map():
    assert plural.index_map("ar", 6) == {"0": "zero", "1": "one", "2": "two",
                                        "3": "few", "4": "many", "5": "other"}
    assert plural.index_map("pl", 2) == {}


@pytest.mark.parametrize("header,count", [
    ("nplurals=3; plural=(n==1 ? 0 : 1);", 3),
    ("nplurals = 1 ; plural=0;", 1),
    ("", None),
    ("plural=(n != 1);", None),
])
def test_po_plural_count(header, count):
    assert plural.po_plural_count(header) == count


def test_missing_and_extra_categories():
    assert plural.missing_categories("pl", {"one", "few"}) == ["many", "other"]
    assert plural.missing_categories("xx", set()) == []
    assert plural.extra_categories("ko", {"one", "other"}) == ["one"]
    assert plural.extra_categories("pl", {"one", "few", "many"}) == []


def test_table_integrity():
    data = plural.table()
    assert data["order"] == plural.ORDER
    assert data["languages"]["ko"] == ["other"]
    for language, categories in data["languages"].items():
        assert categories, language
        assert set(categories) <= set(plural.ORDER), language
        assert "other" in plural.required_categories(language), language
