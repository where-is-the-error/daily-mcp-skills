"""명령줄 — `query-guard check examples/before`.

    query-guard check examples/before          # 점수·판정·걸린 것
    query-guard check examples/after --json    # 기계가 읽는 형태
    query-guard rules --area 조건
    query-guard plan --db shop.db --query "SELECT …"
    query-guard index examples/before --query latest-orders
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from . import advise, audit as auditmod, catalog as C, plan as P, predict as PR
from . import query as Q, report, rules

FAIL_ON = {"block": 2, "warn": 1, "never": 0}


def _load_target(target: str, options: dict | None = None):
    path = Path(target).expanduser()
    if path.is_dir():
        result = auditmod.audit_workspace(path, options)
        conn, catalog = C.load_schema(result.schema_sql)
        if result.indexes_sql:
            conn.executescript(result.indexes_sql)
        return result, conn, catalog, "workspace"
    conn, catalog = C.open_database(path)
    return None, conn, catalog, "database"


def _read_queries(args) -> str:
    if args.query:
        return args.query
    if args.file:
        return Path(args.file).expanduser().read_text(encoding="utf-8")
    return sys.stdin.read()


def cmd_check(args) -> int:
    if Path(args.target).is_dir():
        result = auditmod.audit_workspace(args.target)
        conn = None
    else:
        conn, catalog = C.open_database(args.target)
        text = _read_queries(args)
        result = auditmod.audit_script(text, conn, catalog, source=args.target)
        conn.close()
    if args.json:
        print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))
    else:
        print(report.render_summary(result, limit=args.limit))
        if args.queries:
            print("")
            print(report.render_queries(result))
    return FAIL_ON[args.fail_on] if result.verdict != "통과" else 0


def cmd_queries(args) -> int:
    result = auditmod.audit_workspace(args.target)
    print(report.render_queries(result))
    return 0


def cmd_query(args) -> int:
    result = auditmod.audit_workspace(args.target)
    match = next((q for q in result.queries if q.name == args.name), None)
    if match is None:
        print(f"쿼리를 찾지 못했습니다: {args.name}", file=sys.stderr)
        return 1
    print(report.render_query(match, findings_limit=args.limit))
    return 0


def cmd_plan(args) -> int:
    if args.db:
        conn, catalog = C.open_database(args.db)
    else:
        result, conn, catalog, _kind = _load_target(args.target or ".")
        del result
    sql = _read_queries(args).strip()
    statement = Q.parse(sql)
    plan = P.read_plan(conn, sql)
    prediction = None
    diffs = None
    if statement.kind == "select" and statement.select is not None:
        prediction = PR.predict(statement.select, catalog)
        diffs = PR.compare(prediction, plan)
    print(report.render_plan(plan, prediction, diffs))
    conn.close()
    return 0


def cmd_tables(args) -> int:
    _r, conn, catalog, _kind = _load_target(args.target)
    print(report.render_tables(catalog))
    conn.close()
    return 0


def cmd_table(args) -> int:
    _r, conn, catalog, _kind = _load_target(args.target)
    table = catalog.table(args.name)
    if table is None:
        print(f"테이블을 찾지 못했습니다: {args.name}", file=sys.stderr)
        return 1
    print(report.render_table(table))
    conn.close()
    return 0


def cmd_rules(args) -> int:
    print(report.render_rules(args.area))
    return 0


def cmd_explain(args) -> int:
    print(report.render_rule(args.rule))
    return 0


def cmd_index(args) -> int:
    result = auditmod.audit_workspace(args.target)
    if args.query:
        items = [q for q in result.queries if q.name == args.query]
    else:
        items = [q for q in result.queries if q.candidates]
    if not items:
        print("인덱스 후보가 있는 쿼리가 없습니다.")
        return 0
    for query in items:
        print(f"[{query.name}] {query.verdict} · {query.score}/100")
        print(report.render_candidates(query.candidates))
        if args.measure and query.candidates:
            conn, _catalog = C.load_schema(result.schema_sql)
            if result.indexes_sql:
                conn.executescript(result.indexes_sql)
            for candidate in query.candidates[: args.top]:
                measurement = advise.measure(conn, query.sql, candidate.ddl(), repeats=args.repeats)
                print(f"  측정 {report.render_measurement(measurement)}")
            conn.close()
        print("")
    return 0


def cmd_measure(args) -> int:
    conn, catalog = C.open_database(args.db)
    statement = Q.parse(args.query)
    prediction = PR.predict(statement.select, catalog) if statement.select else None
    ddl = args.ddl
    if not ddl and prediction is not None and statement.select is not None:
        candidates = advise.build(catalog, prediction, statement.select)
        ddl = candidates[0].ddl() if candidates else ""
    if not ddl:
        print("적용할 인덱스 DDL 이 없습니다. --ddl 로 지정하세요.", file=sys.stderr)
        return 1
    measurement = advise.measure(conn, args.query, ddl, repeats=args.repeats)
    print(report.render_measurement(measurement))
    conn.close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="query-guard",
                                     description="쿼리를 붙이기 전에 — 이 쿼리가 실제로 무엇을 읽는지")
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="폴더(schema.sql+queries.sql) 또는 DB+쿼리를 검사")
    p_check.add_argument("target")
    p_check.add_argument("--query", help="DB 모드에서 검사할 SQL")
    p_check.add_argument("--file", help="DB 모드에서 읽을 SQL 파일")
    p_check.add_argument("--json", action="store_true")
    p_check.add_argument("--limit", type=int, default=8)
    p_check.add_argument("--queries", action="store_true", help="쿼리별 한 줄 요약도")
    p_check.add_argument("--fail-on", choices=list(FAIL_ON), default="block")
    p_check.set_defaults(func=cmd_check)

    p_queries = sub.add_parser("queries", help="쿼리별 점수·판정")
    p_queries.add_argument("target")
    p_queries.set_defaults(func=cmd_queries)

    p_query = sub.add_parser("query", help="쿼리 하나 자세히")
    p_query.add_argument("target")
    p_query.add_argument("name")
    p_query.add_argument("--limit", type=int, default=30)
    p_query.set_defaults(func=cmd_query)

    p_plan = sub.add_parser("plan", help="EXPLAIN QUERY PLAN + 예측 대 실측")
    p_plan.add_argument("target", nargs="?", default=".")
    p_plan.add_argument("--db")
    p_plan.add_argument("--query")
    p_plan.add_argument("--file")
    p_plan.set_defaults(func=cmd_plan)

    p_tables = sub.add_parser("tables", help="테이블·인덱스 목록")
    p_tables.add_argument("target")
    p_tables.set_defaults(func=cmd_tables)

    p_table = sub.add_parser("table", help="테이블 하나")
    p_table.add_argument("target")
    p_table.add_argument("name")
    p_table.set_defaults(func=cmd_table)

    p_rules = sub.add_parser("rules", help="규칙 목록")
    p_rules.add_argument("--area", default="")
    p_rules.set_defaults(func=cmd_rules)

    p_explain = sub.add_parser("explain", help="규칙 하나 설명")
    p_explain.add_argument("rule")
    p_explain.set_defaults(func=cmd_explain)

    p_index = sub.add_parser("index", help="인덱스 후보")
    p_index.add_argument("target")
    p_index.add_argument("--query", default="")
    p_index.add_argument("--measure", action="store_true")
    p_index.add_argument("--top", type=int, default=2)
    p_index.add_argument("--repeats", type=int, default=3)
    p_index.set_defaults(func=cmd_index)

    p_measure = sub.add_parser("measure", help="인덱스를 메모리 사본에서 만들고 전/후를 잰다")
    p_measure.add_argument("db")
    p_measure.add_argument("--query", required=True)
    p_measure.add_argument("--ddl", default="")
    p_measure.add_argument("--repeats", type=int, default=3)
    p_measure.set_defaults(func=cmd_measure)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except (FileNotFoundError, C.CatalogError, Q.ParseError, sqlite3.Error) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
