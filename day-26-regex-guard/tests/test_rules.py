"""규칙 75종 — 규칙마다 '걸리는 예'와 '안 걸리는 예'를 함께 둔다."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from regex_guard import ast, measure, risk, rules  # noqa: E402
from regex_guard.model import PatternUnit  # noqa: E402


def unit(pattern: str, where: str = "search", flags: int = 0, name: str = "t", note: str = "") -> PatternUnit:
    return PatternUnit(name=name, pattern=pattern, where=where, flags=flags, note=note)


def fired(pattern: str, where: str = "search", flags: int = 0, name: str = "t",
          note: str = "", measured=None) -> set[str]:
    parsed = ast.parse(pattern, flags)
    candidates = risk.candidates(parsed) if parsed.ok else []
    return {f.rule for f in rules.evaluate(parsed, unit(pattern, where, flags, name, note),
                                           candidates, measured)}


def curve(cls: str, slope: float = 0.0) -> measure.Curve:
    return measure.Curve(runs=[measure.Run(length=16, seconds=0.001, status="ok")],
                         cls=cls, slope=slope, peak=0.001, witness="a" * 16)


# ── 카탈로그 ────────────────────────────────────────────────────────────────
def test_catalog_size_and_unique_ids():
    assert len(rules.RULES) == 75
    assert len({rule.id for rule in rules.RULES}) == 75


def test_catalog_areas():
    assert set(rules.counts()) == set(rules.AREAS)
    assert sum(row["total"] for row in rules.counts().values()) == 75


def test_catalog_severity_values():
    assert {rule.severity for rule in rules.RULES} <= {"block", "warn", "info"}


def test_every_rule_has_reason_and_fix():
    for rule in rules.RULES:
        assert rule.title and rule.why and rule.fix, rule.id


def test_catalog_filtering():
    assert all(rule.area == "앵커" for rule in rules.catalog(area="앵커"))
    assert all(rule.severity == "block" for rule in rules.catalog(severity="block"))


def test_explain_lookup():
    assert rules.RULES_BY_ID["backtrack-nested-repeat"].area == "반복"


# ── 문법 ────────────────────────────────────────────────────────────────────
def test_syntax_invalid():
    assert "syntax-invalid" in fired("(a", "search")


def test_syntax_warning():
    assert "syntax-warning" in fired("[[]", "search")


def test_syntax_empty_pattern():
    assert "syntax-empty-pattern" in fired("", "search")


def test_syntax_atomic_version():
    assert "syntax-atomic-version" in fired("(?>a)b", "search")


def test_syntax_verbose_hash():
    assert "syntax-verbose-hash" in fired("a#b", "search", re.VERBOSE)


def test_syntax_locale_str():
    assert "syntax-locale-str" in fired("a", "search", re.LOCALE)


def test_syntax_global_flag_middle():
    assert "syntax-global-flag-middle" in fired("a(?i)b", "search")


def test_syntax_long_lookbehind():
    assert "syntax-long-lookbehind" in fired(r"(?<=.{200})a", "search")


def test_syntax_rules_quiet_on_plain_pattern():
    assert fired(r"\A[a-z]+\Z", "fullmatch") == set()


# ── 앵커 ────────────────────────────────────────────────────────────────────
def test_anchor_dollar_newline():
    assert "anchor-dollar-newline" in fired("^[a-z]+$", "match")


def test_anchor_dollar_newline_not_for_end_string():
    assert "anchor-dollar-newline" not in fired(r"\A[a-z]+\Z", "match")


def test_anchor_prefix_passes():
    assert "anchor-prefix-passes" in fired("[a-z]+", "match")


def test_anchor_prefix_not_for_fullmatch():
    assert "anchor-prefix-passes" not in fired("[a-z]+", "fullmatch")


def test_anchor_end_only():
    assert "anchor-end-only" in fired("[a-z]+$", "search")


def test_anchor_multiline_caret():
    assert "anchor-multiline-caret" in fired("^a$", "search", re.MULTILINE)


def test_anchor_word_boundary():
    assert "anchor-word-boundary" in fired(r"\bword\b", "search")


def test_anchor_end_not_last():
    assert "anchor-end-not-last" in fired("^a$b", "search")


def test_anchor_caret_in_class():
    assert "anchor-caret-in-class" in fired("[a^b]", "search")


def test_anchor_lookaround_only():
    assert "anchor-lookaround-only" in fired("(?=^a)b", "search")


def test_anchor_clean_pattern():
    assert fired(r"\A[a-z]+\Z", "fullmatch") == set()


# ── 문자부류 ────────────────────────────────────────────────────────────────
def test_charclass_dot_newline():
    assert "charclass-dot-newline" in fired("a.b", "search")


def test_charclass_dot_with_dotall_is_quiet():
    assert "charclass-dot-newline" not in fired("a.b", "search", re.DOTALL)


def test_charclass_negated_newline():
    assert "charclass-negated-newline" in fired(r"[^>]+", "search")


def test_charclass_crlf():
    assert "charclass-crlf" in fired(r"[^;\n]*", "search")
    assert "charclass-crlf" not in fired(r"[^;\r\n]*", "search")


def test_charclass_unicode_digit():
    assert "charclass-unicode-digit" in fired(r"\d+", "search")


def test_charclass_ascii_digit_is_quiet():
    assert "charclass-unicode-digit" not in fired("[0-9]+", "search")


def test_charclass_unicode_word():
    assert "charclass-unicode-word" in fired(r"\w+", "search")


def test_charclass_unicode_space():
    assert "charclass-unicode-space" in fired(r"\s+", "search")


def test_charclass_ignorecase_fold():
    assert "charclass-ignorecase-fold" in fired("k", "search", re.IGNORECASE)


def test_charclass_ignorecase_ascii_is_quiet():
    assert "charclass-ignorecase-fold" not in fired("k", "search", re.IGNORECASE | re.ASCII)


def test_charclass_case_complement():
    assert "charclass-case-complement" in fired("[A-Z]+", "search")


def test_charclass_posix_class():
    assert "charclass-posix-class" in fired("[[:alpha:]]", "search")


def test_charclass_redundant_ascii_word():
    assert "charclass-redundant-ascii-word" in fired("[a-zA-Z0-9_]+", "search")


def test_charclass_clean():
    assert fired(r"\A[A-Za-z0-9_-]{3,16}\Z", "fullmatch") == set()


# ── 반복 ────────────────────────────────────────────────────────────────────
def test_backtrack_nested_repeat():
    assert "backtrack-nested-repeat" in fired(r"(a+)+")


def test_backtrack_ambiguous_alternation():
    assert "backtrack-ambiguous-alternation" in fired(r"(a|aa)+$")


def test_backtrack_nullable_repeat():
    assert "backtrack-nullable-repeat" in fired(r"(\s?)*")


def test_backtrack_adjacent_repeat():
    assert "backtrack-adjacent-repeat" in fired(r"\d+\d+")


def test_backtrack_optional_chain():
    assert "backtrack-optional-chain" in fired("a?a?a?a?a?b")


def test_backtrack_huge_bounded():
    assert "backtrack-huge-bounded-repeat" in fired(r"(a{1,1000}){1,1000}")


def test_backtrack_backref_repeat():
    assert "backtrack-backref-repeat" in fired(r"(\w+)\1+")


def test_backtrack_dotstar_gap():
    assert "backtrack-dotstar-gap" in fired(r".*\.com")


def test_backtrack_no_length_cap_needs_candidate():
    assert "backtrack-no-length-cap" in fired(r"(a+)+")
    assert "backtrack-no-length-cap" not in fired(r"[a-z]+")


@pytest.mark.parametrize("cls,rule", [
    ("timeout", "backtrack-measured-timeout"),
    ("exponential", "backtrack-measured-exponential"),
    ("quadratic", "backtrack-measured-quadratic"),
    ("superlinear", "backtrack-measured-superlinear"),
])
def test_backtrack_measured_rules(cls, rule):
    assert rule in fired(r"[a-z]+", measured=curve(cls, 2.0))


def test_backtrack_measured_fast_is_quiet():
    assert "backtrack-measured-timeout" not in fired(r"[a-z]+", measured=curve("fast"))


# ── 캡처 ────────────────────────────────────────────────────────────────────
def test_group_capture_in_lookaround():
    assert "group-capture-in-lookaround" in fired("(?=(a))b")


def test_group_capture_in_repeat():
    assert "group-capture-in-repeat" in fired(r"(\w+\s?)+")


def test_group_ref_unmatched_empty():
    assert "group-ref-unmatched-empty" in fired(r"(a)?\1")


def test_group_backref_ignores_case():
    assert "group-backref-ignores-case" in fired(r"([a-z])\1", flags=re.IGNORECASE)


def test_group_many_unnamed():
    assert "group-many-unnamed" in fired(r"((((((((((a))))))))))")


def test_group_unused_capture():
    assert "group-unused-capture" in fired("(abc)")


def test_group_unused_capture_quiet_with_backref():
    assert "group-unused-capture" not in fired(r"(a)\1")


def test_group_named_mixed():
    assert "group-named-mixed" in fired(r"(?P<x>a)\1")


# ── 유니코드 ────────────────────────────────────────────────────────────────
def test_unicode_nfd_mismatch():
    assert "unicode-nfd-mismatch" in fired("가", "fullmatch")


def test_unicode_combining_mark():
    assert "unicode-combining-mark" in fired(r"[가-힣]")


def test_unicode_zero_width():
    assert "unicode-zero-width" in fired(".*")


def test_unicode_surrogate():
    assert "unicode-surrogate" in fired(r"[\ud800-\udfff]")


def test_unicode_emoji_length():
    assert "unicode-emoji-length" in fired(r".{1,5}")


def test_unicode_casefold_turkish():
    assert "unicode-casefold-turkish" in fired("i", flags=re.IGNORECASE)


def test_unicode_clean_ascii():
    assert not {rule for rule in fired(r"\A[0-9]{4}\Z", "fullmatch")} & {
        "unicode-nfd-mismatch", "unicode-zero-width", "unicode-surrogate"}


# ── 이스케이프 ──────────────────────────────────────────────────────────────
def test_escape_double_escaped():
    assert "escape-double-escaped" in fired("\\\\d")


def test_escape_unsupported():
    assert "escape-unsupported" in fired(r"\p{L}")


def test_escape_backspace_class():
    assert "escape-backspace-class" in fired(r"[\b]")


def test_escape_unescaped_dot():
    assert "escape-unescaped-dot" in fired(r"\d+.\d+")


def test_escape_slash():
    assert "escape-slash" in fired(r"a\/b")


def test_escape_nonraw_literal():
    assert "escape-nonraw-literal" in fired("a", note="non-raw 문자열")


def test_escape_octal():
    assert "escape-octal" in fired(r"\01")


def test_escape_anchor_char():
    assert "escape-anchor-char" in fired(r"a\^b")


# ── 의도 ────────────────────────────────────────────────────────────────────
def test_intent_email():
    assert "intent-email" in fired(r"[A-Za-z0-9]+@[A-Za-z0-9]+\.[A-Za-z]{2,}")


def test_intent_url():
    assert "intent-url" in fired(r"https?://[a-z.]+")


def test_intent_phone():
    assert "intent-phone" in fired(r"\d{3}-\d{4}")


def test_intent_html_strip():
    assert "intent-html-strip" in fired(r"<[^>]+>")


def test_intent_password_by_name():
    assert "intent-password" in fired(r".{8,}", name="password_rule")


def test_intent_empty_passes():
    assert "intent-empty-passes" in fired("a*", "fullmatch")


def test_intent_trim_by_regex():
    assert "intent-trim-by-regex" in fired(r"^\s*|\s*$")


def test_intent_no_timeout_with_candidate():
    assert "intent-no-timeout" in fired(r"(a+)+")


# ── 비용 ────────────────────────────────────────────────────────────────────
def test_cost_long_pattern():
    assert "cost-long-pattern" in fired("a" * 501)


def test_cost_many_alternatives():
    pattern = "|".join(f"aa{i}" for i in range(45))
    assert "cost-many-alternatives" in fired(pattern)


def test_cost_unicode_class():
    assert "cost-unicode-class" in fired(r"\w+")


def test_cost_compile_slow(monkeypatch):
    monkeypatch.setattr(rules, "_compile_seconds", lambda unit: 0.02)
    assert "cost-compile-slow" in fired(r"[a-z]+")


# ── 점수·판정 ────────────────────────────────────────────────────────────────
def test_score_full_when_clean():
    assert rules.score([]) == 100


def test_score_counts_unique_rules():
    one = rules.Finding("backtrack-nested-repeat", "warn", "반복", "a", "d")
    two = rules.Finding("backtrack-nested-repeat", "warn", "반복", "b", "d")
    assert rules.score([one]) == rules.score([one, two])
    assert rules.score([one]) < 100


def test_score_caps_each_severity():
    findings = [rules.Finding(f"x{i}", "warn", "반복", "a", "d") for i in range(40)]
    assert rules.score(findings) == 75  # warn 상한 -25


def test_verdict_pass_warn_hold():
    assert rules.verdict([]) == "통과"
    assert rules.verdict([rules.Finding("x", "warn", "반복", "a", "d")]) == "주의"
    assert rules.verdict([rules.Finding("x", "block", "반복", "a", "d")]) == "보류"


def test_verdict_hold_on_parse_error_and_error_source():
    assert rules.verdict([], parsed_errors=1) == "보류"
    assert rules.verdict([], unreadable=1) == "보류"
    assert rules.verdict([], measured_block=True) == "보류"


def test_verdict_info_only_is_pass():
    assert rules.verdict([rules.Finding("x", "info", "비용", "a", "d")]) == "통과"
