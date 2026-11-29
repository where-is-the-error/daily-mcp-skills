"""조작 찾기 — 이름·경로·요약·설명에서 말로 찾는다."""

from __future__ import annotations

from . import sizing
from .types import Operation, Shield


def search(shield: Shield, query: str, limit: int = 10) -> list[Operation]:
    query = query.strip().lower()
    if not query:
        return []
    terms = [t for t in query.replace("/", " ").split() if t]
    scored: list[tuple[float, Operation]] = []
    for op in shield.operations:
        haystack = " ".join([op.operation_id, op.path, op.summary, op.description, " ".join(op.tags)]).lower()
        hits = sum(1 for term in terms if term in haystack)
        if hits == 0:
            continue
        score = hits / len(terms)
        if query in op.operation_id.lower():
            score += 0.5
        if query in op.path.lower():
            score += 0.3
        if op.is_read():
            score += 0.05
        scored.append((score, op))
    scored.sort(key=lambda pair: (-pair[0], pair[1].path, pair[1].method))
    return [op for _, op in scored[: max(1, min(limit, 50))]]


def best_match(shield: Shield, query: str) -> Operation | None:
    found = search(shield, query, limit=1)
    return found[0] if found else None


def operation_line(op: Operation) -> str:
    params = len(op.params) + (len(op.body.properties) if op.body else 0)
    return (f"{op.operation_id} — {op.method.upper()} {op.path} · 인자 {params}개"
            + (f" · {op.summary[:90]}" if op.summary else ""))
