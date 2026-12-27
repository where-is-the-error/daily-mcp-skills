"""기간 표기 — Prometheus model.Duration 과 Go duration."""

from __future__ import annotations

import pytest

from alert_guard.duration import DurationError, format_duration, parse_duration, parse_go_duration


@pytest.mark.parametrize("text, seconds", [
    ("0", 0.0), ("5m", 300.0), ("30s", 30.0), ("500ms", 0.5), ("1h", 3600.0),
    ("1h30m", 5400.0), ("1d", 86400.0), ("1w", 604800.0), ("2w3d", 2 * 604800 + 3 * 86400),
    ("1y", 365 * 86400.0), ("1y2w3d4h5m6s7ms", 365 * 86400 + 2 * 604800 + 3 * 86400 + 4 * 3600 + 5 * 60 + 6 + 0.007),
    (" 15s ", 15.0), ("+5m", 300.0),
])
def test_parse_duration_ok(text, seconds):
    assert parse_duration(text) == pytest.approx(seconds)


@pytest.mark.parametrize("text", ["", "5", "m", "1x", "1m1m", "30m1h", "1.5m", "-5m", "1s1d", "5minutes"])
def test_parse_duration_rejects(text):
    with pytest.raises(DurationError):
        parse_duration(text)


def test_parse_duration_negative_allowed_for_offset():
    assert parse_duration("-5m", allow_negative=True) == -300.0


def test_parse_duration_non_string():
    with pytest.raises(DurationError):
        parse_duration(300)  # type: ignore[arg-type]


@pytest.mark.parametrize("seconds, text", [
    (0.0, "0s"), (300.0, "5m"), (5400.0, "1h30m"), (86400.0, "1d"), (90061.0, "1d1h1m1s"),
])
def test_format_duration(seconds, text):
    assert format_duration(seconds) == text


def test_format_negative():
    assert format_duration(-60) == "-1m"


@pytest.mark.parametrize("text, seconds", [
    ("1.5h", 5400.0), ("500us", 0.0005), ("250ms", 0.25), ("2h45m", 9900.0), ("0", 0.0),
])
def test_parse_go_duration(text, seconds):
    assert parse_go_duration(text) == pytest.approx(seconds)


@pytest.mark.parametrize("text", ["1d", "5", "", "abc"])
def test_parse_go_duration_rejects(text):
    with pytest.raises(DurationError):
        parse_go_duration(text)
