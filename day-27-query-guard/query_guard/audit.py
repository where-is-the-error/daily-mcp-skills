"""감사 실행 — 스키마·쿼리 파일·(선택) 인덱스 파일을 한 번에 엮는다.

폴더를 주면 `schema.sql` 로 메모리 DB 를 만들고 `queries.sql` 을 훑는다. `indexes.sql` 이 있으면
'이 인덱스를 만든 뒤'의 계획으로 본다(그래서 examples/after 는 100점이 된다). 실제 DB 파일을
주면 그 파일을 **읽기 전용**으로 열어 같은 검사를 한다.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from . import advise, catalog as C, plan as P, predict as PR, query as Q, rules

QUERY_FILES = ("queries.sql",)
SCHEMA_FILES = ("schema.sql", "schema.ddl")
INDEX_FILES = ("indexes.sql",)


@dataclass
class QueryResult:
    name: str
    sql: str
    findings: list[dict[str, Any]]
    score: int
    verdict: str
    plan: P.Plan
    prediction: PR.Prediction | None
    diffs: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    candidates: list[advise.Candidate] = field(default_factory=list)
    statement: Q.Statement | None = None

    def counts(self) -> dict[str, int]:
        out = {"block": 0, "warn": 0, "info": 0}
        for finding in self.findings:
            out[finding["severity"]] = out.get(finding["severity"], 0) + 1
        return out

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "sql": self.sql,
            "score": self.score,
            "verdict": self.verdict,
            "counts": self.counts(),
            "findings": self.findings,
            "diffs": self.diffs,
            "candidates": [c.as_dict() for c in self.candidates],
            "plan": self.plan.summary(),
            "error": self.error,
            "prediction": self.prediction.summary() if self.prediction else {},
        }


@dataclass
class Audit:
    source: str
    catalog: C.Catalog
    queries: list[QueryResult]
    schema_sql: str = ""
    indexes_sql: str = ""
    options: dict[str, Any] = field(default_factory=dict)

    @property
    def findings(self) -> list[dict[str, Any]]:
        return [finding for query in self.queries for finding in query.findings]

    def counts(self) -> dict[str, int]:
        out = {"block": 0, "warn": 0, "info": 0}
        for finding in self.findings:
            out[finding["severity"]] = out.get(finding["severity"], 0) + 1
        return out

    @property
    def score(self) -> int:
        if not self.queries:
            return 100
        total = sum(query.score for query in self.queries)
        return round(total / len(self.queries))

    @property
    def verdict(self) -> str:
        return rules.verdict(self.findings)

    def worst(self, limit: int = 5) -> list[QueryResult]:
        order = {"보류": 0, "주의": 1, "통과": 2}
        return sorted(self.queries, key=lambda q: (order.get(q.verdict, 3), q.score))[:limit]

    def by_rule(self) -> dict[str, list[dict[str, Any]]]:
        out: dict[str, list[dict[str, Any]]] = {}
        for finding in self.findings:
            out.setdefault(finding["rule"], []).append(finding)
        return out

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "score": self.score,
            "verdict": self.verdict,
            "counts": self.counts(),
            "catalog": self.catalog.summary(),
            "queries": [q.as_dict() for q in self.queries],
        }


# --------------------------------------------------------------------------- 나누기

def _split_statements(text: str) -> list[tuple[int, str]]:
    """따옴표·주석·괄호를 지키며 문장 단위로 자른다."""
    chunks: list[tuple[int, str]] = []
    start = 0
    i, n = 0, len(text)
    quote: str | None = None
    line_comment = False
    block_comment = False
    depth = 0
    while i < n:
        ch = text[i]
        pair = text[i:i + 2]
        if line_comment:
            if ch == "\n":
                line_comment = False
            i += 1
            continue
        if block_comment:
            if pair == "*/":
                block_comment = False
                i += 2
                continue
            i += 1
            continue
        if quote:
            if ch == quote:
                if quote == "'" and text[i:i + 2] == "''":
                    i += 2
                    continue
                quote = None
            i += 1
            continue
        if pair == "--":
            line_comment = True
            i += 2
            continue
        if pair == "/*":
            block_comment = True
            i += 2
            continue
        if ch in ("'", '"', "`"):
            quote = ch
            i += 1
            continue
        if ch == "[":
            quote = "]"
            i += 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif ch == ";" and depth == 0:
            chunks.append((start, text[start:i]))
            start = i + 1
        i += 1
    chunks.append((start, text[start:]))
    return chunks


_NAME = re.compile(r"^\s*--\s*(?:name|query|q)\s*[:\-]\s*(.+?)\s*$", re.IGNORECASE)


def split_queries(text: str, prefix: str = "") -> list[tuple[str, str]]:
    """`-- name: 표지` 주석으로 이름을 붙이고, 없으면 q01 부터 센다."""
    out: list[tuple[str, str]] = []
    counter = 0
    for _offset, chunk in _split_statements(text):
        body = chunk.strip()
        if not body:
            continue
        name = ""
        lines = body.splitlines()
        for line in lines[:4]:
            match = _NAME.match(line)
            if match:
                name = match.group(1).strip()
                break
        # 주석만 있는 덩어리는 건너뛴다
        stripped = "\n".join(line for line in lines
                             if not line.strip().startswith("--")).strip()
        if not stripped:
            continue
        counter += 1
        out.append((name or f"{prefix}q{counter:02d}", body))
    return out


# --------------------------------------------------------------------------- 실행

def audit_query(name: str, sql: str, conn: sqlite3.Connection, catalog: C.Catalog,
                options: dict[str, Any] | None = None) -> QueryResult:
    options = options or {}
    error = None
    statement: Q.Statement
    try:
        statement = Q.parse(sql)
    except Q.ParseError as exc:
        error = str(exc)
        statement = Q.Statement(kind="other", raw=sql, verb="?")
    prediction = PR.Prediction()
    plan = P.Plan(sql=sql)
    diffs: list[dict[str, Any]] = []
    candidates: list[advise.Candidate] = []
    if statement.kind in ("select", "insert", "update", "delete"):
        plan = P.read_plan(conn, sql)
        if statement.kind == "select" and statement.select is not None:
            prediction = PR.predict(statement.select, catalog)
            diffs = PR.compare(prediction, plan)
            candidates = advise.build(catalog, prediction, statement.select)
    context = rules.Context(name=name, sql=sql, statement=statement, catalog=catalog,
                            plan=plan, prediction=prediction, diffs=diffs,
                            candidates=candidates, error=error, options=options)
    findings = rules.check(context)
    if plan.error and not error:
        findings.insert(0, {
            "rule": "stmt-plan-error", "area": "문장", "severity": "block",
            "title": "계획을 얻지 못했다", "message": "SQLite 가 이 문장의 계획을 만들지 못했다",
            "evidence": plan.error, "table": "", "query": name,
            "fix": "문법·테이블·컬럼 이름을 확인하라.",
        })
    return QueryResult(name=name, sql=sql, findings=findings,
                       score=rules.score(findings), verdict=rules.verdict(findings),
                       plan=plan, prediction=prediction, diffs=diffs, error=error,
                       candidates=candidates, statement=statement)


def _apply_indexes(conn: sqlite3.Connection, sql_text: str) -> None:
    if sql_text.strip():
        conn.executescript(sql_text)


def audit_script(text: str, conn: sqlite3.Connection, catalog: C.Catalog,
                 source: str = "inline", options: dict[str, Any] | None = None) -> Audit:
    queries = []
    for name, sql in split_queries(text):
        query_options = dict(options or {})
        query_options["first_query"] = not queries
        queries.append(audit_query(name, sql, conn, catalog, query_options))
    return Audit(source=source, catalog=catalog, queries=queries, options=options or {})


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def audit_workspace(path: str | Path, options: dict[str, Any] | None = None) -> Audit:
    root = Path(path).expanduser()
    if not root.is_dir():
        raise FileNotFoundError(f"폴더가 아닙니다: {root}")
    schema_path = next((root / name for name in SCHEMA_FILES if (root / name).exists()), None)
    if schema_path is None:
        raise FileNotFoundError(f"schema.sql 이 없습니다: {root}")
    indexes_path = next((root / name for name in INDEX_FILES if (root / name).exists()), None)
    schema_sql = read_text(schema_path)
    indexes_sql = read_text(indexes_path) if indexes_path else ""
    conn, catalog = C.load_schema(schema_sql)
    _apply_indexes(conn, indexes_sql)
    assume = catalog.assume_rows
    catalog = C.read_catalog(conn, path=str(root))
    catalog.assume_rows = assume

    query_paths = [root / name for name in QUERY_FILES if (root / name).exists()]
    if not query_paths:
        query_paths = sorted(p for p in root.glob("*.sql")
                             if p.name not in SCHEMA_FILES + INDEX_FILES)
    if not query_paths:
        raise FileNotFoundError(f"쿼리 파일이 없습니다: {root}")
    queries: list[QueryResult] = []
    for query_path in query_paths:
        prefix = "" if len(query_paths) == 1 else query_path.stem + "·"
        for name, sql in split_queries(read_text(query_path), prefix=prefix):
            query_options = dict(options or {})
            query_options["first_query"] = not queries
            queries.append(audit_query(name, sql, conn, catalog, query_options))
    audit = Audit(source=str(root), catalog=catalog, queries=queries,
                  schema_sql=schema_sql, indexes_sql=indexes_sql, options=options or {})
    conn.close()
    return audit


def audit_database(db_path: str | Path, sql_text: str,
                   options: dict[str, Any] | None = None) -> Audit:
    conn, catalog = C.open_database(db_path)
    try:
        audit = audit_script(sql_text, conn, catalog, source=str(db_path), options=options)
    finally:
        conn.close()
    return audit


def audit_connection(conn: sqlite3.Connection, catalog: C.Catalog, sql_text: str,
                     source: str = "query", options: dict[str, Any] | None = None) -> Audit:
    return audit_script(sql_text, conn, catalog, source=source, options=options)
