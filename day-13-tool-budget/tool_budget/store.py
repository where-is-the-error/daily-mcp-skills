"""작업 기억 — 한 프로세스 안에서만. 파일로 남기지 않고 밖으로 보내지 않는다."""

from __future__ import annotations

from .types import CheckResult, Plan, Shield


class Store:
    def __init__(self) -> None:
        self._specs: dict[str, Shield] = {}
        self._plans: dict[str, Plan] = {}
        self._checks: dict[str, CheckResult] = {}
        self._counters = {"s": 0, "p": 0, "r": 0}

    def _next(self, prefix: str) -> str:
        self._counters[prefix] += 1
        return f"{prefix}-{self._counters[prefix]}"

    def add_spec(self, shield: Shield) -> str:
        ref = self._next("s")
        self._specs[ref] = shield
        return ref

    def add_plan(self, plan: Plan) -> str:
        ref = self._next("p")
        self._plans[ref] = plan
        return ref

    def add_check(self, result: CheckResult) -> str:
        ref = self._next("r")
        self._checks[ref] = result
        return ref

    def spec(self, ref: str) -> Shield:
        if ref not in self._specs:
            raise KeyError(f"스펙 ref 가 없습니다: {ref} (read_spec 로 먼저 읽으세요)")
        return self._specs[ref]

    def plan(self, ref: str) -> Plan:
        if ref not in self._plans:
            raise KeyError(f"계획 ref 가 없습니다: {ref} (plan_surface 로 먼저 만드세요)")
        return self._plans[ref]

    def check(self, ref: str) -> CheckResult:
        if ref not in self._checks:
            raise KeyError(f"검사 ref 가 없습니다: {ref} (spec_check 로 먼저 검사하세요)")
        return self._checks[ref]

    def clear(self) -> None:
        self._specs.clear()
        self._plans.clear()
        self._checks.clear()
        self._counters = {"s": 0, "p": 0, "r": 0}

    def counts(self) -> dict[str, int]:
        return {"specs": len(self._specs), "plans": len(self._plans), "checks": len(self._checks)}


STORE = Store()
