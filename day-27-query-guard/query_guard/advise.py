"""인덱스 후보 — 조건에서 칸 순서를 만들고, **메모리 사본에서만** 만들어 잰다.

`supabase/index_advisor` 가 워크로드 통계로 후보를 뽑고 실제로 만들지 않는 태도를 가져왔다.
여기서는 후보를 `CREATE INDEX` 문으로 제안하고, 효과는 원본이 아니라 `backup()` 으로 뜬
메모리 사본에서 만든 뒤 재서 돌려준다(원본 파일은 열기만 한다).
"""

from __future__ import annotations

import sqlite3
import statistics
import time
from dataclasses import dataclass, field
from typing import Any

from . import predict as PR
from . import query as Q
from .catalog import Catalog, Table


@dataclass
class Candidate:
    table: str
    columns: list[str]
    kinds: list[str] = field(default_factory=list)
    reason: str = ""
    source: list[str] = field(default_factory=list)
    exists: str | None = None

    @property
    def name(self) -> str:
        raw = "idx_" + self.table + "_" + "_".join(self.columns)
        cleaned = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in raw.lower())
        return cleaned[:62]

    def ddl(self) -> str:
        columns = ", ".join(f'"{c}"' for c in self.columns)
        return f'CREATE INDEX IF NOT EXISTS "{self.name}" ON "{self.table}" ({columns});'

    def as_dict(self) -> dict[str, Any]:
        return {"table": self.table, "columns": self.columns, "name": self.name,
                "reason": self.reason, "exists": self.exists, "ddl": self.ddl()}


def _existing_prefix(table: Table, columns: list[str]) -> str | None:
    lowered = [c.lower() for c in columns]
    for index in table.indexes:
        have = [c.lower() for c in index.columns]
        if len(have) >= len(lowered) and have[:len(lowered)] == lowered:
            return index.name
        if len(lowered) > len(have) and lowered[:len(have)] == have:
            # 더 긴 후보가 기존 인덱스의 확장 — 앞자리는 이미 있다
            return index.name
    alias = table.rowid_alias
    if alias is not None and lowered == [alias.name.lower()]:
        return "INTEGER PRIMARY KEY"
    return None


def from_prediction(catalog: Catalog, prediction: PR.Prediction) -> list[Candidate]:
    """예측이 '스캔'이라고 한 테이블의 조건에서 후보를 만든다."""
    out: list[Candidate] = []
    for alias, entry in prediction.tables.items():
        table = catalog.table(entry.table)
        if table is None or table.is_view:
            continue
        if entry.access in ("index", "rowid"):
            # 이미 인덱스를 타지만 정렬·묶기까지 덮는 후보는 따로 볼 수 있다 — 지금은 건너뛴다
            continue
        equality: list[str] = []
        ranges: list[str] = []
        reasons: list[str] = []
        sources: list[str] = []
        for constraint in entry.constraints:
            if not constraint.sargable:
                continue
            if constraint.kind in (PR.EQ, PR.IN, PR.ISNULL):
                if constraint.column not in equality:
                    equality.append(constraint.column)
                    reasons.append(f"{constraint.column} 등식")
                    sources.append(constraint.text)
            elif constraint.kind == PR.RANGE:
                if constraint.column not in ranges:
                    ranges.append(constraint.column)
                    sources.append(constraint.text)
        columns = equality + ranges[:1]
        if not columns:
            continue
        exists = _existing_prefix(table, columns)
        if exists and exists != "INTEGER PRIMARY KEY":
            continue
        if exists == "INTEGER PRIMARY KEY" and len(columns) == 1:
            continue
        candidate = Candidate(table=table.name, columns=columns,
                              kinds=["eq"] * len(equality) + ["range"] * len(ranges[:1]),
                              reason=" · ".join(reasons + ([f"{ranges[0]} 범위"] if ranges else [])),
                              source=sources, exists=exists)
        if any(c.table == candidate.table and c.columns == candidate.columns and
               c.exists is None for c in out):
            continue
        out.append(candidate)
    return out


def from_sort(catalog: Catalog, prediction: PR.Prediction, select: Q.Select) -> list[Candidate]:
    """정렬·묶기만을 위해 인덱스를 만들 후보."""
    out: list[Candidate] = []
    if not select.order_by and not select.group_by:
        return out
    if len(prediction.tables) != 1:
        return out
    alias, entry = next(iter(prediction.tables.items()))
    table = catalog.table(entry.table)
    if table is None or table.is_view:
        return out
    names: list[str] = []
    for term in select.order_by:
        if not isinstance(term.expr, Q.Column):
            return out
        names.append(term.expr.name)
    for expr in select.group_by:
        if not isinstance(expr, Q.Column):
            return out
        if expr.name not in names:
            names.append(expr.name)
    if not names:
        return out
    eq = [c.column for c in entry.constraints if c.sargable and c.kind in (PR.EQ, PR.IN, PR.ISNULL)]
    columns = []
    for name in eq + names:
        if name not in columns:
            columns.append(name)
    exists = _existing_prefix(table, columns)
    if exists and exists != "INTEGER PRIMARY KEY":
        return out
    out.append(Candidate(table=table.name, columns=columns, kinds=["sort"] * len(columns),
                         reason="ORDER BY/GROUP BY 순서를 인덱스로", source=["정렬·묶기"]))
    return out


def build(catalog: Catalog, prediction: PR.Prediction, select: Q.Select) -> list[Candidate]:
    candidates = from_prediction(catalog, prediction)
    seen = {tuple(c.columns) + (c.table,) for c in candidates}
    for candidate in from_sort(catalog, prediction, select):
        key = tuple(candidate.columns) + (candidate.table,)
        if key not in seen:
            candidates.append(candidate)
            seen.add(key)
    return candidates


# --------------------------------------------------------------------------- 측정

@dataclass
class Measurement:
    ddl: str
    before_ms: float | None = None
    after_ms: float | None = None
    rows_before: int | None = None
    rows_after: int | None = None
    error: str | None = None
    plan_before: str = ""
    plan_after: str = ""
    repeats: int = 3

    @property
    def speedup(self) -> float | None:
        if self.before_ms and self.after_ms and self.after_ms > 0:
            return self.before_ms / self.after_ms
        return None

    @property
    def same_rows(self) -> bool:
        return self.rows_before is not None and self.rows_before == self.rows_after

    def as_dict(self) -> dict[str, Any]:
        return {"ddl": self.ddl, "before_ms": self.before_ms, "after_ms": self.after_ms,
                "speedup": self.speedup, "same_rows": self.same_rows,
                "rows_before": self.rows_before, "rows_after": self.rows_after,
                "repeats": self.repeats, "error": self.error}


def _time_query(conn: sqlite3.Connection, sql: str, repeats: int) -> tuple[float, int]:
    samples = []
    rows = None
    for _ in range(max(1, repeats)):
        started = time.perf_counter()
        cursor = conn.execute(sql)
        data = cursor.fetchall()
        samples.append((time.perf_counter() - started) * 1000.0)
        rows = len(data)
    return statistics.median(samples), int(rows or 0)


def measure(conn: sqlite3.Connection, sql: str, ddl: str, repeats: int = 3) -> Measurement:
    """원본 연결은 읽기 전용 — 메모리 사본에서 인덱스를 만들고 전/후를 잰다."""
    from .catalog import clone_to_memory

    result = Measurement(ddl=ddl, repeats=repeats)
    memory = None
    try:
        memory = clone_to_memory(conn)
        memory.execute("PRAGMA query_only=OFF")
        result.plan_before = "\n".join(row[3] for row in
                                       memory.execute("EXPLAIN QUERY PLAN " + sql).fetchall())
        result.before_ms, result.rows_before = _time_query(memory, sql, repeats)
        memory.executescript(ddl)
        try:
            memory.execute("ANALYZE")
        except sqlite3.Error:
            pass
        result.plan_after = "\n".join(row[3] for row in
                                      memory.execute("EXPLAIN QUERY PLAN " + sql).fetchall())
        result.after_ms, result.rows_after = _time_query(memory, sql, repeats)
    except sqlite3.Error as exc:
        result.error = str(exc)
    finally:
        if memory is not None:
            memory.close()
    return result


def measure_many(conn: sqlite3.Connection, queries: list[tuple[str, str]],
                 ddl: str, repeats: int = 3) -> list[Measurement]:
    """(이름, SQL) 목록에 같은 인덱스 하나를 적용해 전/후를 잰다."""
    return [measure(conn, sql, ddl, repeats) for _name, sql in queries]
