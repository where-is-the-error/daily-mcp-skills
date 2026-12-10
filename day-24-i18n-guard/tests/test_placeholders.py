"""자리표시자·태그·URL·공백 — 구조 비교."""

from __future__ import annotations

import pytest

from i18n_guard import placeholders as ph


def kinds(source: str, target: str) -> list[str]:
    return [issue.kind for issue in ph.diff(source, target)]


def test_same_simple():
    assert kinds("Hello {name}", "안녕하세요 {name}님") == []


def test_brace_missing_and_extra():
    assert "brace-missing" in kinds("Hello {name}", "안녕하세요")
    assert "brace-extra" in kinds("Hello", "안녕 {name}")


def test_brace_rename_is_missing_and_extra():
    found = set(kinds("Hello {name}", "안녕 {nmae}"))
    assert {"brace-missing", "brace-extra"} <= found


def test_positional_braces_count():
    assert "brace-count" in kinds("{} of {}", "{} 중")


def test_python_named_printf():
    assert kinds("%(name)s has %(count)d", "%(count)d개를 %(name)s님이") == []


def test_printf_reorder_with_positions_is_ok():
    assert kinds("Hi %s, %2$d items", "안녕 %2$s, %1$d개") == []


def test_printf_source_sequential_target_positional_is_ok():
    assert kinds("cannot use '%s' at '%s'", "cannot use '%2$s' at '%1$s'") == []


def test_printf_type_change():
    assert "printf-type" in kinds("You have %d notes", "노트 %s개")


def test_printf_count_change():
    assert "printf-count" in kinds("Hi %s, %d items", "안녕 %s")


def test_printf_all_lost():
    assert "printf-count" in kinds("Deleted %s", "삭제했습니다")


def test_printf_named_change():
    assert "printf-name" in kinds("%(name)s", "%(nmae)s")


def test_printf_literal_percent():
    assert "printf-escape" in kinds("100%% sure %s", "100% 확실 %s")


def test_percent_sign_in_text_is_not_a_placeholder():
    assert kinds("100% sure", "100% 확실") == []
    assert kinds("50% off", "50% 할인") == []


def test_apple_format_type():
    assert "printf-count" in kinds("Delete \"%@\"?", "삭제할까요?")
    assert "printf-type" in kinds("You have %@ notes", "노트 %lld개")
    assert kinds("You have %lld notes", "노트 %lld개") == []


def test_apple_positional_ok():
    assert kinds("%@ (%@)", "%1$@ (%2$@)") == []


def test_apple_substitutions_count():
    assert kinds("%#@arg1@, %#@arg2@", "%lld installed, %lld failed") == []
    assert "printf-count" in kinds("%#@arg1@, %#@arg2@", "%lld installed")


def test_icu_argument_missing():
    assert "icu-arg-missing" in kinds("{name} {count, plural, other{#개}}",
                                      "{count, plural, other{#개}}")


def test_icu_argument_extra():
    assert "icu-arg-extra" in kinds("Hi", "{name, select, a{x} other{y}}")


def test_icu_type_change():
    assert "icu-arg-type" in kinds("{n, plural, other{x}}", "{n, select, other{x}}")


def test_icu_select_keys():
    assert "icu-select-keys" in kinds(
        "{g, select, male{He} other{They}}", "{g, select, man{He} other{They}}")


def test_icu_exact_category_lost():
    assert "icu-plural-exact" in kinds(
        "{n, plural, =0{none} other{#}}", "{n, plural, other{#}}")


def test_html_paired():
    assert kinds("<b>Hi</b> <a href=\"{url}\">x</a>", "<b>안녕</b> <a href=\"{url}\">x</a>") == []


def test_html_missing():
    assert "html-missing" in kinds("<b>Hi</b> <a href=\"{url}\">x</a>", "<b>안녕</b> 링크")


def test_html_extra():
    assert "html-extra" in kinds("Hi", "<b>안녕</b>")


def test_html_unbalanced():
    assert "html-unbalanced" in kinds("<b>Hi</b>", "<b>안녕")


def test_angle_metavariables_are_not_tags():
    assert kinds("git describe --dirty[=<mark>]", "git describe --dirty[=<Markierung>]") == []
    assert kinds("git cat-file [<rev>:<path|tree-ish>]", "git cat-file [<Commit>:<Pfad|Commit>]") == []
    assert kinds("git revert -m <parent-number>", "git revert -m <Nummer des Elterncommits>") == []


def test_url_and_email():
    assert "url-missing" in kinds("Read https://example.com", "읽어 보세요")
    assert "email-missing" in kinds("Mail a@b.com", "메일")


def test_newlines():
    assert "newline" in kinds("Line\nTwo", "Line Two")


def test_leading_trailing_space():
    assert "leading-space" in kinds(" See", "See")
    assert "trailing-space" in kinds("See ", "See")


def test_control_char():
    assert "control-char" in kinds("Hi", "Hi\u200b")


def test_nbsp_is_allowed():
    assert kinds("Architecture:", "Architecture\u00a0:") == []


def test_ellipsis():
    assert "ellipsis" in kinds("Wait…", "기다려...")


def test_colon():
    assert "punctuation" in kinds("Name:", "이름")
    assert kinds("Name", "이름") == []


def test_signature_fields():
    sig = ph.extract("Hi {name}, see https://e.com or a@b.com\n")
    assert sig.braces == {"name"}
    assert sig.urls == 1
    assert sig.emails == 1
    assert sig.newlines == 1


def test_empty_target_no_issues():
    assert ph.diff("Hi {name}", "") == []


@pytest.mark.parametrize("source,target,expected", [
    ("%s", "%s", False),
    ("%s %d", "%d %s", True),
    ("%@", "%lld", True),
    ("%1$@", "%1$@", False),
])
def test_printf_matrix(source, target, expected):
    assert ("printf-type" in kinds(source, target)) is expected
