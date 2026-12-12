"""공격 문자열 — 후보를 만들어 재 보고, 실제로 느려진 것만 보고한다."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from regex_guard import ast, risk, witness  # noqa: E402


def parsed(pattern: str):
    return ast.parse(pattern, 0)


def test_attack_strings_end_with_something_that_fails():
    texts = witness.attack_strings(parsed(r"(a+)+$"))
    assert any(text.endswith("!") or text.endswith("#") for text in texts)


def test_attack_strings_include_prefix():
    texts = witness.attack_strings(parsed(r"\Aabc(a+)+$"))
    assert any(text.startswith("abc") for text in texts)


def test_attack_strings_are_unique():
    texts = witness.attack_strings(parsed(r"([a-z]+)*$"))
    assert len(texts) == len(set(texts))


def test_attack_strings_with_candidate_uses_loop():
    candidate = risk.candidates(parsed(r"([a-z]+)*$"))[0]
    texts = witness.attack_strings(parsed(r"([a-z]+)*$"), candidate)
    assert any(set(text[:-1]) <= set("abcdefghijklmnopqrstuvwxyz!") for text in texts)


def test_worst_detects_exponential():
    curve = witness.worst(parsed(r"(a+)+$"), timeout=0.1)
    assert curve.cls in ("timeout", "exponential")
    assert len(curve.witness) >= 8


def test_worst_is_quiet_for_anchored_linear():
    curve = witness.worst(parsed(r"\A[a-z]+\Z"), timeout=0.1)
    assert curve.cls in ("fast", "linear")


def test_worst_records_runs():
    curve = witness.worst(parsed(r"(a+)+$"), timeout=0.08)
    assert curve.runs and curve.runs[0].length > 0


def test_worst_for_invalid_pattern_returns_curve():
    curve = witness.worst(parsed("("), timeout=0.05)
    assert curve.cls in ("error", "unknown", "fast")


def test_resize_keeps_length():
    assert len(witness._resize("aaaa!", 10)) == 10
    assert len(witness._resize("aaaa!", 3)) == 3


def test_resize_keeps_killer_at_end():
    resized = witness._resize("aaaa!", 12)
    assert resized.endswith("!") and resized[:-1] == "a" * 11


def test_describe_fast_and_slow():
    fast = witness.worst(parsed(r"\A[a-z]+\Z"), timeout=0.08)
    assert "측정된 폭발" in witness.describe(fast) or "빠" in witness.describe(fast)
    slow = witness.worst(parsed(r"(a+)+$"), timeout=0.08)
    assert witness.describe(slow)


def test_probe_limit():
    probes = witness.probe(parsed(r"(a+)+$"), timeout=0.03, limit=4)
    assert len(probes) <= 4


def test_killers_avoid_loop_characters():
    for killer in witness._killers(ast.CharSet.text("abc")):
        assert killer not in "abc"


def test_relevant_chars_prefers_loop():
    candidate = risk.candidates(parsed(r"(\d+)+"))[0]
    chars = witness._relevant_chars(candidate, parsed(r"(\d+)+"))
    assert chars[0] in "0123456789"
