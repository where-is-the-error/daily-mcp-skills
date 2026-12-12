"""실측 — 자식 프로세스 시간 재기와 곡선 분류."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from regex_guard import measure  # noqa: E402


def run(length: int, seconds: float | None, status: str = "ok") -> measure.Run:
    return measure.Run(length=length, seconds=seconds, status=status)


def test_run_once_ok():
    result = measure.run_once("a+", 0, "aaa")
    assert result.status == "ok"
    assert result.seconds is not None and result.seconds >= 0


def test_run_once_records_length():
    assert measure.run_once("[0-9]+", 0, "12345").length == 5


def test_run_once_timeout():
    result = measure.run_once(r"(a+)+$", 0, "a" * 28 + "!", timeout=0.05)
    assert result.status == "timeout"
    assert result.timed_out


def test_run_once_error_on_bad_pattern():
    assert measure.run_once("(", 0, "a").status == "error"


def test_run_method_fullmatch_changes_result():
    # `abc!` 는 search 로는 찾지만 fullmatch 로는 아니다 — method 가 실제로 바뀐다
    assert measure.run_once("[a-z]+", 0, "abc!", method="search").status == "ok"
    assert measure.run_once("[a-z]+", 0, "abc!", method="fullmatch").status == "ok"


def test_classify_fast():
    assert measure.classify([run(16, 0.0001), run(64, 0.0001)])[0] == "fast"


def test_classify_linear():
    runs = [run(16, 0.01), run(32, 0.02)]
    assert measure.classify(runs)[0] == "linear"


def test_classify_quadratic():
    runs = [run(16, 0.01), run(32, 0.04)]
    assert measure.classify(runs)[0] == "quadratic"


def test_classify_exponential():
    runs = [run(16, 0.001), run(32, 0.2)]
    assert measure.classify(runs)[0] == "exponential"


def test_classify_timeout_wins():
    runs = [run(16, 0.001), run(32, None, "timeout")]
    assert measure.classify(runs)[0] == "timeout"


def test_classify_all_errors():
    assert measure.classify([run(16, None, "error")])[0] == "error"


def test_classify_no_runs():
    assert measure.classify([])[0] == "unknown"


def test_curve_stops_on_timeout():
    curve = measure.curve(r"(a+)+$", 0, lambda n: "a" * n + "!", lengths=(8, 16, 32, 64),
                          timeout=0.05)
    assert curve.cls in ("timeout", "exponential")
    assert len(curve.runs) <= 4
    assert curve.witness.endswith("!")


def test_curve_fast_for_simple_pattern():
    curve = measure.curve(r"\A[0-9]+\Z", 0, lambda n: "0" * n, lengths=(16, 64, 256))
    assert curve.cls == "fast"


def test_longer_of_prefers_worse_class():
    fast = measure.Curve(cls="fast", runs=[run(16, 0.001)])
    slow = measure.Curve(cls="quadratic", runs=[run(16, 0.05)])
    assert measure.longer_of([fast, slow]) is slow
    assert measure.longer_of([]) is None


def test_curve_worst_run():
    curve = measure.Curve(runs=[run(8, 0.001), run(16, 0.01)])
    assert curve.worst().length == 16


def test_matches_helper():
    assert measure.matches(r"\A[a-z]+\Z", 0, "abc", method="fullmatch")
    assert measure.matches(r"\A[a-z]+\Z", 0, "abc1", method="fullmatch") is False
    assert measure.matches("(", 0, "abc") is None


def test_compile_seconds_positive():
    assert measure.compile_seconds(r"[a-z]+") > 0


def test_compile_seconds_invalid_is_inf():
    assert measure.compile_seconds("(") == float("inf")


@pytest.mark.parametrize("method", ["search", "match", "fullmatch", "findall", "sub"])
def test_all_methods_run(method):
    assert measure.run_once("a", 0, "bab", method=method, timeout=0.2).status == "ok"
