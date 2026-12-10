"""ICU MessageFormat 최소 파서."""

from __future__ import annotations

import pytest

from i18n_guard import icu


def test_simple_argument():
    found = icu.structure("Hello {name}")
    assert found.args == {"name": "simple"}
    assert found.options == {}


def test_plural_categories():
    found = icu.structure("{count, plural, one{# item} other{# items}}")
    assert found.args == {"count": "plural"}
    assert found.options["count"] == ["one", "other"]
    assert found.offsets["count"] == 0


def test_plural_offset_and_exact():
    found = icu.structure("{n, plural, offset:1 =0{none} =1{you} other{# others}}")
    assert found.options["n"] == ["=0", "=1", "other"]
    assert found.offsets["n"] == 1


def test_select_options():
    found = icu.structure("{g, select, male{He} female{She} other{They}}")
    assert found.args["g"] == "select"
    assert found.options["g"] == ["male", "female", "other"]


def test_nested_message():
    found = icu.structure("{n, plural, other{{g, select, a{his} other{their}} items}}")
    assert set(found.args) == {"n", "g"}


def test_escaped_apostrophe():
    found = icu.structure("It''s {n} o''clock")
    assert found.args == {"n": "simple"}
    assert icu.branch_texts("It''s {n}") == {}


def test_branch_texts():
    branches = icu.branch_texts("{n, plural, one{# file} other{# files for {name}}}")
    assert branches["n"]["one"] == "# file"
    assert branches["n"]["other"] == "# files for {name}"


@pytest.mark.parametrize("text", ["{a", "{}", "{n, plural, one{x}", "{n, plural, }"])
def test_syntax_errors(text):
    with pytest.raises(icu.IcuError):
        icu.structure(text)


def test_empty_plural_is_error():
    with pytest.raises(icu.IcuError):
        icu.structure("{n, plural, }")


def test_duplicate_category_is_error():
    with pytest.raises(icu.IcuError):
        icu.structure("{n, plural, one{a} one{b} other{c}}")


def test_unknown_type_is_read_as_style():
    found = icu.structure("{d, ::yyyyMMdd}")
    assert found.args == {"d": "::yyyyMMdd"}


def test_has_plural_and_arguments():
    assert icu.has_plural("{n, plural, other{x}}") is True
    assert icu.has_plural("{n}") is False
    assert icu.has_plural("{a, select, x{y} other{z}}") is False
    assert icu.plural_arguments("{n, plural, other{x}} {g, select, a{x} other{y}}") == ["n"]


def test_has_plural_broken_is_false():
    assert icu.has_plural("{n, plural,") is False


def test_looks_icu():
    assert icu.looks_icu("{n, plural, other{x}}")
    assert not icu.looks_icu("Hello {name}")
    assert not icu.looks_icu("50% off")
