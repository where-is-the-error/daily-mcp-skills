"""MCP 배선 — 열일곱 툴. 읽기 전용: DB 파일은 `mode=ro` 로 열고, 인덱스는 메모리 사본에서만 만든다.

    python -m query_guard.server

    {"mcpServers": {"query-guard": {
      "command": "python", "args": ["-m", "query_guard.server"],
      "env": {"QUERY_GUARD_DIR": "/path/to/workspace"}}}}

`QUERY_GUARD_DIR` 를 주면 경로가 그 폴더 밖으로 나가지 않는다.
"""

from __future__ import annotations

import functools
import os
import sqlite3
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import advise, audit as auditmod, catalog as C, plan as P, predict as PR
from . import query as Q, report, rules

mcp = MCPServer(
    name="query-guard",
    title="query-guard",
    version="0.1.0",
    instructions=(
        "쿼리를 붙이기 전에 '이 쿼리가 실제로 무엇을 읽는지'를 봅니다. open_workspace 로 "
        "schema.sql+queries.sql 폴더를, open_database 로 실제 DB 파일을 읽기 전용으로 엽니다. "
        "release_gate 는 점수·판정(통과/주의/보류)을, check_query 는 한 쿼리의 걸린 것·실측 계획·"
        "예측 대 실측을 냅니다. 인덱스 후보는 suggest_indexes 로, 효과는 measure_index 가 "
        "메모리 사본에서만 만들어 전/후 시간과 행 수를 재서 돌려줍니다. 원본은 고치지 않습니다."
    ),
)

_STATE: dict[str, object] = {}


def safe(fn):
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, FileNotFoundError, KeyError, OSError, sqlite3.Error) as exc:
            return f"오류: {exc}"
    return inner


def _root() -> Path | None:
    root = os.environ.get("QUERY_GUARD_DIR")
    return Path(root).expanduser().resolve() if root else None


def _resolve(path: str) -> Path:
    root = _root()
    candidate = Path(path).expanduser()
    if root and not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if root:
        try:
            resolved.relative_to(root)
        except ValueError:
            raise ValueError(f"{path} 는 QUERY_GUARD_DIR 밖입니다")
    if not resolved.exists():
        raise FileNotFoundError(str(resolved))
    return resolved


def _state() -> tuple[sqlite3.Connection, C.Catalog, auditmod.Audit]:
    conn = _STATE.get("conn")
    catalog = _STATE.get("catalog")
    audit = _STATE.get("audit")
    if conn is None or catalog is None or audit is None:
        raise ValueError("먼저 open_workspace 또는 open_database 로 대상을 여세요")
    return conn, catalog, audit  # type: ignore[return-value]


def _reaudit(conn: sqlite3.Connection, catalog: C.Catalog, audit: auditmod.Audit) -> None:
    _STATE["audit"] = audit


@mcp.tool()
@safe
def open_workspace(path: str) -> str:
    """schema.sql + queries.sql(+indexes.sql) 폴더를 연다. 데이터는 넣지 않고 계획만 본다."""
    target = _resolve(path)
    audit = auditmod.audit_workspace(target, {"first_query": True})
    conn, catalog = C.load_schema(audit.schema_sql)
    if audit.indexes_sql:
        conn.executescript(audit.indexes_sql)
    _STATE.update({"conn": conn, "catalog": catalog, "audit": audit, "kind": "workspace",
                   "source": str(target)})
    _reaudit(conn, catalog, audit)
    summary = catalog.summary()
    return "\n".join([
        f"열었습니다: {target}",
        f"테이블 {summary['tables']} · 인덱스 {summary['indexes']} · 쿼리 {len(audit.queries)}개",
        f"점수 {audit.score}/100 · 판정 {audit.verdict}",
        "쿼리: " + ", ".join(q.name for q in audit.queries),
    ])


@mcp.tool()
@safe
def open_database(path: str, sql: str = "") -> str:
    """실제 SQLite 파일을 읽기 전용으로 연다. sql 을 주면 바로 검사한다."""
    target = _resolve(path)
    conn, catalog = C.open_database(target)
    queries = auditmod.split_queries(sql) if sql.strip() else []
    results = [auditmod.audit_query(name, text, conn, catalog, {"first_query": i == 0})
               for i, (name, text) in enumerate(queries)]
    audit = auditmod.Audit(source=str(target), catalog=catalog, queries=results)
    _STATE.update({"conn": conn, "catalog": catalog, "audit": audit, "kind": "database",
                   "source": str(target)})
    summary = catalog.summary()
    lines = [f"열었습니다(읽기 전용): {target}",
             f"테이블 {summary['tables']} · 인덱스 {summary['indexes']} · "
             f"행 {summary['rows']:,} · 통계 {'있음' if summary['stats'] else '없음'}"]
    for table in catalog.all_tables()[:12]:
        lines.append(f"  · {table.name} — {len(table.columns)}컬럼 · "
                     f"{C.format_rows(table.rows, table.rows_exact)}행 · 인덱스 {len(table.indexes)}개")
    if audit.queries:
        lines.append(f"검사한 쿼리 {len(audit.queries)}개 · 점수 {audit.score}/100 · 판정 {audit.verdict}")
    return "\n".join(lines)


@mcp.tool()
@safe
def list_tables() -> str:
    """테이블·뷰·인덱스·행 수 요약."""
    _conn, catalog, _audit = _state()
    return report.render_tables(catalog)


@mcp.tool()
@safe
def table_report(name: str = "") -> str:
    """테이블 하나의 컬럼·인덱스·rowid 별칭. 이름이 없으면 전체 요약."""
    _conn, catalog, _audit = _state()
    if not name:
        return report.render_tables(catalog)
    table = catalog.table(name)
    if table is None:
        return f"테이블을 찾지 못했습니다: {name}"
    return report.render_table(table)


@mcp.tool()
@safe
def list_queries() -> str:
    """쿼리별 점수·판정·첫 번째 걸린 것."""
    _conn, _catalog, audit = _state()
    return report.render_queries(audit)


@mcp.tool()
@safe
def release_gate(limit: int = 8) -> str:
    """점수·판정·막음/주의 요약. 판정: 통과 / 주의 / 보류."""
    _conn, _catalog, audit = _state()
    return report.render_summary(audit, limit=limit)


@mcp.tool()
@safe
def check_query(query: str, name: str = "", limit: int = 30) -> str:
    """쿼리 하나(이름 또는 SQL) — 걸린 것·실측 계획·예측 대 실측·인덱스 후보."""
    conn, catalog, audit = _state()
    target = next((q for q in audit.queries if q.name == query), None)
    if target is not None and "\n" not in query and " " not in query:
        return report.render_query(target, findings_limit=limit)
    result = auditmod.audit_query(name or "inline", query, conn, catalog, {"first_query": False})
    return report.render_query(result, findings_limit=limit)


@mcp.tool()
@safe
def explain_query(query: str) -> str:
    """EXPLAIN QUERY PLAN 원문을 트리로."""
    conn, _catalog, _audit = _state()
    plan = P.read_plan(conn, query)
    return report.render_plan(plan)


@mcp.tool()
@safe
def plan_report() -> str:
    """모든 쿼리의 계획과 예측 대 실측을 한 번에."""
    _conn, _catalog, audit = _state()
    lines = []
    agree = total = 0
    for query in audit.queries:
        for diff in query.diffs:
            if diff.get("agree") is None:
                continue
            total += 1
            agree += 1 if diff["agree"] else 0
        lines.append(f"[{query.name}] {query.verdict} · {query.score}/100")
        for access in query.plan.accesses[:6]:
            lines.append(f"  {access.detail}")
    if total:
        lines.append(f"예측 대 실측 일치 {agree}/{total} ({agree / total:.0%})")
    return "\n".join(lines) or "쿼리가 없습니다"


@mcp.tool()
@safe
def find_problems(severity: str = "", area: str = "", rule: str = "", query: str = "",
                  limit: int = 60) -> str:
    """걸린 것을 심각도·영역·규칙·쿼리로 걸러 한 줄씩."""
    _conn, _catalog, audit = _state()
    items = audit.findings
    if severity:
        items = [f for f in items if f["severity"] == severity]
    if area:
        items = [f for f in items if f["area"] == area]
    if rule:
        items = [f for f in items if f["rule"] == rule]
    if query:
        items = [f for f in items if f["query"] == query]
    if not items:
        return "해당하는 것이 없습니다"
    lines = []
    for finding in items[:limit]:
        lines.append(f"{report.MARK[finding['severity']]} [{finding['query']}] {finding['rule']} — {finding['message']}")
        if finding["evidence"]:
            lines.append(f"    증거 {finding['evidence']}")
    if len(items) > limit:
        lines.append(f"… 외 {len(items) - limit}개")
    return "\n".join(lines)


@mcp.tool()
@safe
def workload_report(limit: int = 12) -> str:
    """규칙별로 묶은 워크로드 — 어디를 먼저 고칠지."""
    _conn, _catalog, audit = _state()
    return report.render_workload(audit, limit=limit)


@mcp.tool()
@safe
def suggest_indexes(query: str = "", limit: int = 8) -> str:
    """쿼리(이름)의 인덱스 후보와 CREATE INDEX 문. 만들지는 않는다."""
    _conn, _catalog, audit = _state()
    items = [q for q in audit.queries if not query or q.name == query]
    if not items:
        return f"쿼리를 찾지 못했습니다: {query}"
    lines = []
    for item in items:
        if not item.candidates:
            continue
        lines.append(f"[{item.name}]")
        lines.append(report.render_candidates(item.candidates[:limit]))
    return "\n".join(lines) or "후보가 없습니다 — 이미 인덱스를 타거나 조건이 인덱스로 좁혀지지 않습니다"


@mcp.tool()
@safe
def measure_index(query: str, ddl: str = "", repeats: int = 3) -> str:
    """인덱스를 메모리 사본에서 만들고 전/후 시간·행 수를 잰다(원본은 그대로)."""
    conn, _catalog, audit = _state()
    target = next((q for q in audit.queries if q.name == query), None)
    sql = target.sql if target is not None else query
    statement = Q.parse(sql)
    if not statement.select:
        return "SELECT 문만 잽니다"
    candidates = advise.build(audit.catalog, PR.predict(statement.select, audit.catalog),
                              statement.select)
    statement_ddl = ddl or (candidates[0].ddl() if candidates else "")
    if not statement_ddl:
        return "적용할 인덱스 DDL 이 없습니다 — 후보가 없거나 ddl 을 주지 않았습니다"
    measurement = advise.measure(conn, sql, statement_ddl, repeats=max(1, min(repeats, 10)))
    return report.render_measurement(measurement)


@mcp.tool()
@safe
def compare_queries(before_sql: str, after_sql: str) -> str:
    """같은 일을 하는 두 쿼리 — 해결된 규칙과 계획 변화."""
    conn, catalog, _audit = _state()
    before = auditmod.audit_query("before", before_sql, conn, catalog, {"first_query": False})
    after = auditmod.audit_query("after", after_sql, conn, catalog, {"first_query": False})
    return report.render_compare(before, after)


@mcp.tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 목록 — 접근/조건/정렬/조인/타입/인덱스/문장."""
    return report.render_rules(area)


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나의 뜻·이유·고치는 법·괜찮을 때."""
    return report.render_rule(rule)


@mcp.tool()
@safe
def overview() -> str:
    """대상 요약과 이 도구가 모르는 것."""
    _conn, _catalog, audit = _state()
    return report.render_overview(audit)


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
