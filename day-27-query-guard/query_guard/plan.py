"""실제 실행계획 — `EXPLAIN QUERY PLAN` 을 읽어 표·인덱스 접근으로 푼다.

이 파일의 값은 **추론이 아니라 SQLite 가 말한 것**이다. 규칙 엔진은 이 값과 자기가 예측한
값을 나란히 놓고, 어긋나면 어긋났다고 적는다.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any

TEMP_SORTS = {
    "ORDER BY": "ORDER BY",
    "GROUP BY": "GROUP BY",
    "LAST TERM OF ORDER BY": "LAST TERM",
    "DISTINCT": "DISTINCT",
}

_SUBQUERY = re.compile(
    r"^(CO-ROUTINE|MATERIALIZE|CORRELATED SCALAR SUBQUERY|CORRELATED LIST SUBQUERY|"
    r"SCALAR SUBQUERY|LIST SUBQUERY|SUBQUERY)\s+(\S+)")


@dataclass
class Node:
    id: int
    parent: int
    detail: str
    depth: int = 0


@dataclass
class Access:
    """한 테이블에 대한 접근 한 줄."""
    table: str
    verb: str                    # SCAN | SEARCH
    index: str | None = None
    covering: bool = False
    automatic: bool = False
    rowid_primary: bool = False
    primary_key: bool = False
    terms: list[str] = field(default_factory=list)
    detail: str = ""
    node_id: int = -1
    subquery: bool = False

    @property
    def kind(self) -> str:
        if self.rowid_primary:
            return "search_rowid"
        if self.verb == "SEARCH":
            return "search_index" if self.index else "search"
        if self.index:
            return "scan_covering" if self.covering else "scan_index"
        return "scan"

    @property
    def uses_index(self) -> bool:
        return self.verb == "SEARCH" and bool(self.index or self.rowid_primary or self.primary_key)


@dataclass
class Plan:
    sql: str
    rows: list[tuple[int, int, int, str]] = field(default_factory=list)
    nodes: list[Node] = field(default_factory=list)
    accesses: list[Access] = field(default_factory=list)
    temps: list[str] = field(default_factory=list)
    subqueries: list[tuple[str, str]] = field(default_factory=list)
    multi_index_or: bool = False
    bloom: list[str] = field(default_factory=list)
    error: str | None = None
    elapsed_ms: float | None = None
    rows_returned: int | None = None

    # -- 조회 ---------------------------------------------------------------
    def for_table(self, name: str) -> list[Access]:
        lowered = name.lower()
        return [a for a in self.accesses if a.table.lower() == lowered]

    def primary(self, name: str) -> Access | None:
        found = [a for a in self.for_table(name) if not a.subquery]
        return found[0] if found else None

    def index_names(self) -> list[str]:
        return sorted({a.index for a in self.accesses if a.index})

    def has_temp(self, name: str) -> bool:
        return name in self.temps

    def summary(self) -> dict[str, Any]:
        return {
            "accesses": [{"table": a.table, "kind": a.kind, "index": a.index,
                          "automatic": a.automatic, "terms": a.terms} for a in self.accesses],
            "temps": self.temps,
            "multi_index_or": self.multi_index_or,
            "subqueries": [name for name, _ in self.subqueries],
            "error": self.error,
        }

    def render(self) -> str:
        if self.error:
            return f"계획을 얻지 못했습니다: {self.error}"
        lines = []
        for node in self.nodes:
            lines.append("  " * node.depth + node.detail)
        return "\n".join(lines)


def _parse_using(rest: str) -> dict[str, Any]:
    info: dict[str, Any] = {"index": None, "covering": False, "automatic": False,
                            "rowid": False, "pk": False, "terms": []}
    # "… (a=? AND b>?) LEFT-JOIN" 처럼 뒤에 표시가 붙는다
    rest = re.sub(r"\s+(LEFT-JOIN|RIGHT-JOIN|FULL-JOIN|LEFT-JOIN)\s*$", "", rest, flags=re.I)
    matches = list(re.finditer(r"\(([^()]*)\)", rest))
    if matches:
        raw = matches[-1].group(1)
        info["terms"] = [part.strip() for part in raw.split(" AND ") if part.strip()]
        rest = (rest[:matches[-1].start()] + rest[matches[-1].end():]).strip()
    rest = rest.strip()
    if rest.upper().startswith("INTEGER PRIMARY KEY"):
        info["rowid"] = True
        return info
    if rest.upper().startswith("PRIMARY KEY"):
        info["pk"] = True
        return info
    if "AUTOMATIC" in rest.upper():
        info["automatic"] = True
    if "COVERING" in rest.upper():
        info["covering"] = True
    name = re.sub(r"^(AUTOMATIC\s+)?(COVERING\s+)?INDEX\s+", "", rest, flags=re.I).strip()
    info["index"] = name or None
    return info


_IN_OPERATOR = re.compile(
    r"^USING\s+(?P<how>ROWID|(?:COVERING\s+)?INDEX\s+\S+)\s+(?P<verb>SEARCH|SCAN)\s+"
    r"ON\s+TABLE\s+(?P<table>\S+)\s+FOR\s+IN-OPERATOR", re.IGNORECASE)


def parse_detail(detail: str) -> Access | None:
    upper = detail.upper()
    in_op = _IN_OPERATOR.match(detail)
    if in_op:
        how = in_op.group("how")
        rowid = how.upper() == "ROWID"
        index = None if rowid else how.split()[-1]
        return Access(table=in_op.group("table"), verb=in_op.group("verb").upper(),
                      index=index, rowid_primary=rowid,
                      covering="COVERING" in how.upper(), detail=detail)
    if not (upper.startswith("SCAN ") or upper.startswith("SEARCH ")):
        return None
    verb, rest = detail.split(" ", 1)
    if upper.startswith("SCAN CONSTANT ROW") or upper.startswith("SCAN SUBQUERY"):
        return None
    if " USING " in rest.upper():
        split_at = rest.upper().index(" USING ")
        table, using = rest[:split_at], rest[split_at + 7:]
    else:
        table, using = rest, ""
    table = table.strip()
    if not table or table.upper() in ("CONSTANT ROW",):
        return None
    parsed = _parse_using(using) if using else {"index": None, "covering": False,
                                                "automatic": False, "rowid": False,
                                                "pk": False, "terms": []}
    return Access(table=table, verb=verb.upper(), index=parsed["index"],
                  covering=parsed["covering"], automatic=parsed["automatic"],
                  rowid_primary=parsed["rowid"], primary_key=parsed["pk"],
                  terms=parsed["terms"], detail=detail)


def read_plan(conn: sqlite3.Connection, sql: str,
              params: tuple | dict = ()) -> Plan:
    plan = Plan(sql=sql)
    try:
        plan.rows = [tuple(row) for row in
                     conn.execute("EXPLAIN QUERY PLAN " + sql, params).fetchall()]
    except sqlite3.Error as exc:
        plan.error = str(exc)
        return plan
    depths: dict[int, int] = {}
    inside: dict[int, bool] = {}
    for row in plan.rows:
        node_id, parent, _unused, detail = row[0], row[1], row[2], row[3]
        depth = 0 if parent == 0 else depths.get(parent, 0) + 1
        depths[node_id] = depth
        upper = detail.upper()
        nested = inside.get(parent, False) or any(
            upper.startswith(prefix) for prefix in
            ("CO-ROUTINE", "MATERIALIZE", "SUBQUERY", "SCALAR SUBQUERY", "LIST SUBQUERY",
             "CORRELATED SCALAR SUBQUERY", "CORRELATED LIST SUBQUERY"))
        inside[node_id] = nested
        plan.nodes.append(Node(id=node_id, parent=parent, detail=detail, depth=depth))
        access = parse_detail(detail)
        if access is not None:
            access.node_id = node_id
            access.subquery = nested
            plan.accesses.append(access)
        text = detail.upper()
        for key, label in TEMP_SORTS.items():
            if text.startswith("USE TEMP B-TREE FOR " + key):
                plan.temps.append(label)
        if text.startswith("MULTI-INDEX OR"):
            plan.multi_index_or = True
        match = _SUBQUERY.match(detail)
        if match:
            plan.subqueries.append((match.group(1), match.group(2)))
        if text.startswith("BLOOM FILTER ON "):
            plan.bloom.append(detail)
    return plan


def check_sql(conn: sqlite3.Connection, sql: str) -> str | None:
    """계획을 얻을 수 있는 문장인가 — 오류 메시지 또는 None."""
    try:
        conn.execute("EXPLAIN QUERY PLAN " + sql)
    except sqlite3.Error as exc:
        return str(exc)
    return None
