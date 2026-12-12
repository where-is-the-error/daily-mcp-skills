"""실측 — 패턴이 입력 길이에 대해 어떻게 느려지는지 **진짜로 재 본다.**

정적 분석은 '위험 후보'를 말할 뿐이다. 폭발하는지는 엔진이 정한다. 그래서 후보 문자열을
자식 프로세스에 넣고 시간을 재며, 끝나지 않으면 그 자식만 죽인다. 부모 프로세스는
멈춘 패턴에 붙잡히지 않는다.

분류는 입력을 두 배로 늘릴 때 걸린 시간의 증가율(log-log 기울기)로 한다.
"""

from __future__ import annotations

import multiprocessing as mp
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable

DEFAULT_TIMEOUT = 0.25
METHODS = ("search", "match", "fullmatch", "findall", "sub")


@dataclass
class Run:
    length: int
    seconds: float | None
    status: str          # ok | timeout | error

    @property
    def timed_out(self) -> bool:
        return self.status == "timeout"


@dataclass
class Curve:
    runs: list[Run] = field(default_factory=list)
    cls: str = "unknown"        # fast | linear | superlinear | quadratic | exponential | timeout | error
    slope: float = 0.0
    peak: float = 0.0
    witness: str = ""
    method: str = "search"
    note: str = ""

    def worst(self) -> Run | None:
        timed = [r for r in self.runs if r.timed_out]
        if timed:
            return timed[0]
        done = [r for r in self.runs if r.status == "ok"]
        return max(done, key=lambda r: r.seconds or 0.0, default=None)


def _child(pattern: str, flags: int, text: str, method: str, conn) -> None:  # pragma: no cover
    try:
        compiled = re.compile(pattern, flags)
        start = time.perf_counter()
        if method == "search":
            compiled.search(text)
        elif method == "match":
            compiled.match(text)
        elif method == "fullmatch":
            compiled.fullmatch(text)
        elif method == "findall":
            compiled.findall(text)
        elif method == "sub":
            compiled.sub("", text)
        else:
            compiled.search(text)
        conn.send(("ok", time.perf_counter() - start))
    except Exception as exc:  # noqa: BLE001
        conn.send(("error", str(exc)))
    finally:
        conn.close()


def run_once(pattern: str, flags: int, text: str, timeout: float = DEFAULT_TIMEOUT,
             method: str = "search") -> Run:
    """자식 프로세스에서 한 번 매칭하고 시간을 잰다. 시간 초과면 그 프로세스만 죽인다."""
    ctx = mp.get_context("fork" if threading.active_count() == 1 else "spawn")
    parent, child = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_child, args=(pattern, flags, text, method, child), daemon=True)
    started = time.perf_counter()
    proc.start()
    child.close()
    result: tuple[str, object] | None = None
    try:
        if parent.poll(timeout):
            result = parent.recv()
    except EOFError:  # pragma: no cover - 자식이 죽음
        result = None
    if result is None:
        if proc.is_alive():
            proc.terminate()
            proc.join(0.5)
            parent.close()
            return Run(length=len(text), seconds=None, status="timeout")
        proc.join(0.5)
        parent.close()  # pragma: no cover - 방어
        return Run(length=len(text), seconds=None, status="timeout")
    proc.join(0.5)
    parent.close()
    status, value = result
    if status == "error":
        return Run(length=len(text), seconds=None, status="error")
    return Run(length=len(text), seconds=float(value), status="ok")


def _slope(runs: list[Run]) -> float:
    points = [(r.length, r.seconds) for r in runs if r.status == "ok" and r.seconds]
    if len(points) < 2:
        return 0.0
    use = points[-2:]
    (n1, t1), (n2, t2) = use
    if n1 <= 0 or n2 <= n1 or t1 <= 0 or t2 <= 0:
        return 0.0
    import math

    return math.log(t2 / t1) / math.log(n2 / n1)


def classify(runs: list[Run], fast_floor: float = 0.0008) -> tuple[str, float]:
    if any(r.status == "error" for r in runs if r.seconds is None and not r.timed_out):
        if all(r.status == "error" for r in runs):
            return "error", 0.0
    if any(r.timed_out for r in runs):
        return "timeout", 99.0
    times = [r.seconds or 0.0 for r in runs]
    if not times:
        return "unknown", 0.0
    if max(times) < fast_floor:
        return "fast", 0.0
    slope = _slope(runs)
    if slope >= 4.0:
        return "exponential", slope
    if slope >= 1.9:
        return "quadratic", slope
    if slope >= 1.25:
        return "superlinear", slope
    return "linear", slope


def curve(pattern: str, flags: int, maker: Callable[[int], str], lengths: Iterable[int] = (16, 64, 256, 1024),
          timeout: float = DEFAULT_TIMEOUT, method: str = "search") -> Curve:
    """길이를 늘려 가며 재고, 두 배마다 몇 배 느려지는지로 분류한다."""
    runs: list[Run] = []
    witness = ""
    for length in lengths:
        text = maker(length)
        run = run_once(pattern, flags, text, timeout=timeout, method=method)
        runs.append(run)
        witness = text
        if run.timed_out:
            break
        if run.status == "ok" and (run.seconds or 0) > timeout * 0.8:
            break
    cls, slope = classify(runs)
    peak = max((r.seconds or 0.0) for r in runs) if runs else 0.0
    return Curve(runs=runs, cls=cls, slope=slope, peak=peak, witness=witness, method=method)


def longer_of(curves: Iterable[Curve]) -> Curve | None:
    best: Curve | None = None
    rank = {"fast": 0, "linear": 1, "superlinear": 2, "quadratic": 3, "error": 4,
            "exponential": 5, "timeout": 6, "unknown": 0}
    for item in curves:
        if best is None or rank.get(item.cls, 0) > rank.get(best.cls, 0) or (
                rank.get(item.cls, 0) == rank.get(best.cls, 0) and item.peak > best.peak):
            best = item
    return best


def matches(pattern: str, flags: int, text: str, method: str = "search") -> bool | None:
    """짧은 입력에서 매칭 여부 — 동등성 검사용(자식 프로세스 없이)."""
    try:
        compiled = re.compile(pattern, flags)
    except re.error:  # pragma: no cover
        return None
    try:
        if method == "fullmatch":
            return compiled.fullmatch(text) is not None
        if method == "match":
            return compiled.match(text) is not None
        if method == "findall":
            return compiled.findall(text) != []
        return compiled.search(text) is not None
    except Exception:  # pragma: no cover
        return None


def compile_seconds(pattern: str, flags: int = 0, repeat: int = 3) -> float:
    best = float("inf")
    for _ in range(repeat):
        start = time.perf_counter()
        try:
            re.compile(pattern, flags)
        except re.error:  # pragma: no cover
            return float("inf")
        best = min(best, time.perf_counter() - start)
    return best
