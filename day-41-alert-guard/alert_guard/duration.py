"""Prometheus / Alertmanager 가 읽는 기간 표기 (model.Duration).

Prometheus 의 `model.ParseDuration` 은 `1y2w3d4h5m6s7ms` 처럼 큰 단위부터 차례로 오는
문자열을 읽는다. 단위 순서가 거꾸로거나 같은 단위가 두 번 오면 오류다. `0` 은 단독으로
쓰일 수 있고, 음수는 `-` 를 앞에 붙인다(offset). `time.ParseDuration` 의 `us`·`ns` 와
`1h30m` 같은 조합은 Alertmanager 일부 필드에서만 쓰이므로 `parse_go_duration` 을 따로 둔다.
"""

from __future__ import annotations

import re

DUR_UNITS: dict[str, float] = {
    "y": 365 * 24 * 3600.0,
    "w": 7 * 24 * 3600.0,
    "d": 24 * 3600.0,
    "h": 3600.0,
    "m": 60.0,
    "s": 1.0,
    "ms": 0.001,
}
UNIT_ORDER = ["y", "w", "d", "h", "m", "s", "ms"]
_PART = re.compile(r"(\d+)(ms|[ywdhms])")
_GO_PART = re.compile(r"(\d+(?:\.\d+)?)(ns|us|µs|μs|ms|s|m|h)")
_GO_UNITS = {"ns": 1e-9, "us": 1e-6, "µs": 1e-6, "μs": 1e-6, "ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}


class DurationError(ValueError):
    pass


def parse_duration(text: str, *, allow_negative: bool = False) -> float:
    """Prometheus `model.Duration` 문자열 → 초(float). 잘못되면 DurationError."""
    if not isinstance(text, str):
        raise DurationError(f"기간이 문자열이 아니다: {text!r}")
    raw = text.strip()
    if raw == "":
        raise DurationError("기간이 비어 있다")
    sign = 1.0
    body = raw
    if body[0] in "+-":
        if body[0] == "-":
            if not allow_negative:
                raise DurationError(f"음수 기간은 여기서 허용되지 않는다: {text!r}")
            sign = -1.0
        body = body[1:]
    if body == "0":
        return 0.0
    if not body:
        raise DurationError(f"기간이 비어 있다: {text!r}")
    pos = 0
    last_index = -1
    total = 0.0
    while pos < len(body):
        m = _PART.match(body, pos)
        if not m:
            raise DurationError(f"기간 형식을 알 수 없다: {text!r}")
        number, unit = int(m.group(1)), m.group(2)
        index = UNIT_ORDER.index(unit)
        if index <= last_index:
            raise DurationError(f"단위 순서가 잘못됐다(큰 단위부터, 같은 단위는 한 번): {text!r}")
        last_index = index
        total += number * DUR_UNITS[unit]
        pos = m.end()
    return sign * total


def format_duration(seconds: float) -> str:
    """초(float) → Prometheus 표기 (가장 큰 단위부터, 0 이면 '0s')."""
    if seconds == 0:
        return "0s"
    sign = "-" if seconds < 0 else ""
    remaining = abs(seconds)
    parts: list[str] = []
    for unit in UNIT_ORDER:
        factor = DUR_UNITS[unit]
        if remaining + 1e-12 >= factor:
            count = int(remaining // factor)
            if count:
                parts.append(f"{count}{unit}")
                remaining -= count * factor
    if not parts:
        return f"{sign}0s"
    return sign + "".join(parts)


def parse_go_duration(text: str) -> float:
    """Go `time.ParseDuration` — `us`·`ns` 와 소수(`1.5h`)까지. 초(float)."""
    if not isinstance(text, str):
        raise DurationError(f"기간이 문자열이 아니다: {text!r}")
    raw = text.strip()
    if raw == "":
        raise DurationError("기간이 비어 있다")
    if raw in ("0", "+0", "-0"):
        return 0.0
    sign = 1.0
    body = raw
    if body[0] in "+-":
        if body[0] == "-":
            sign = -1.0
        body = body[1:]
    pos = 0
    total = 0.0
    while pos < len(body):
        m = _GO_PART.match(body, pos)
        if not m:
            raise DurationError(f"Go 기간 형식을 알 수 없다: {text!r}")
        total += float(m.group(1)) * _GO_UNITS[m.group(2)]
        pos = m.end()
    return sign * total


def is_zero(seconds: float) -> bool:
    return abs(seconds) < 1e-9
