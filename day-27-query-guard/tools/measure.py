#!/usr/bin/env python3
"""Day 27 실측 — 공개 데이터(Chinook)와 합성 30만 행에서 예측·계획·시간을 잰다.

    python3 tools/measure.py                 # 전체 (Chinook 자동 내려받기)
    python3 tools/measure.py --quick         # 합성 행 수를 줄여 빠르게
    python3 tools/measure.py --db work/chinook.db

측정 코퍼스는 저장소에 넣지 않는다(.gitignore: work/). 결과만 work/measure-report.json 에 남긴다.

① 예측 대 실측 — 공개 DB(Chinook 11테이블·15,998행) 40쿼리에서 정적 예측과
   `EXPLAIN QUERY PLAN` 이 같은 접근을 골랐는지 센다.
② LIKE vs GLOB — 같은 접두 검색의 행 수와 시간. LIKE 는 대소문자를 무시한다.
③ 합성 30만 행 — 인덱스 전/후 중앙값 시간, 결과 행 수가 같은지.
④ 인덱스 쓰기 비용 — 같은 5만 행 INSERT 를 인덱스 0개/4개에서.
"""

from __future__ import annotations

import argparse
import json
import random
import sqlite3
import statistics
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from query_guard import advise, audit as auditmod, catalog as C, plan as P, predict as PR, query as Q

CHINOOK_URL = ("https://raw.githubusercontent.com/lerocha/chinook-database/master/"
               "ChinookDatabase/DataSources/Chinook_Sqlite.sqlite")
WORK = ROOT / "work"

CHINOOK_QUERIES = [
    ("track-by-name", "SELECT * FROM Track WHERE Name = 'Balls to the Wall'"),
    ("track-like-prefix", "SELECT * FROM Track WHERE Name LIKE 'Balls%'"),
    ("track-glob-prefix", "SELECT * FROM Track WHERE Name GLOB 'Balls*'"),
    ("track-like-contains", "SELECT * FROM Track WHERE Name LIKE '%Love%'"),
    ("invoice-by-date", "SELECT * FROM Invoice WHERE InvoiceDate >= '2010-01-01' AND InvoiceDate < '2011-01-01'"),
    ("invoice-by-date-fn", "SELECT * FROM Invoice WHERE strftime('%Y', InvoiceDate) = '2010'"),
    ("invoice-by-customer", "SELECT * FROM Invoice WHERE CustomerId = 5"),
    ("invoice-total-range", "SELECT * FROM Invoice WHERE Total > 10"),
    ("invoice-order-date", "SELECT * FROM Invoice ORDER BY InvoiceDate DESC LIMIT 10"),
    ("invoice-order-total", "SELECT * FROM Invoice ORDER BY Total DESC LIMIT 10"),
    ("invoice-group-customer", "SELECT CustomerId, COUNT(*) FROM Invoice GROUP BY CustomerId"),
    ("invoice-group-total", "SELECT Total, COUNT(*) FROM Invoice GROUP BY Total"),
    ("track-by-album", "SELECT * FROM Track WHERE AlbumId = 10"),
    ("track-by-genre", "SELECT * FROM Track WHERE GenreId = 1"),
    ("track-order-name", "SELECT Name FROM Track ORDER BY Name LIMIT 20"),
    ("track-distinct-composer", "SELECT DISTINCT Composer FROM Track"),
    ("track-null-composer", "SELECT * FROM Track WHERE Composer IS NULL"),
    ("track-in-albums", "SELECT * FROM Track WHERE AlbumId IN (1, 2, 3)"),
    ("track-in-subquery", "SELECT * FROM Track WHERE AlbumId IN (SELECT AlbumId FROM Track WHERE GenreId = 1)"),
    ("invoice-or", "SELECT * FROM Invoice WHERE CustomerId = 5 OR BillingCountry = 'Brazil'"),
    ("invoice-not", "SELECT * FROM Invoice WHERE BillingCountry != 'USA'"),
    ("invoice-cast", "SELECT * FROM Invoice WHERE CAST(CustomerId AS TEXT) = '5'"),
    ("invoice-arith", "SELECT * FROM Invoice WHERE CustomerId + 0 = 5"),
    ("join-invoice-customer", "SELECT c.FirstName, i.Total FROM Invoice i JOIN Customer c ON c.CustomerId = i.CustomerId"),
    ("join-invoice-customer-filtered",
     "SELECT c.FirstName, i.Total FROM Customer c JOIN Invoice i ON i.CustomerId = c.CustomerId "
     "WHERE c.Country = 'Brazil'"),
    ("join-track-album", "SELECT t.Name, a.Title FROM Track t JOIN Album a ON a.AlbumId = t.AlbumId"),
    ("join-three", "SELECT t.Name, a.Title, ar.Name FROM Track t JOIN Album a ON a.AlbumId = t.AlbumId "
                   "JOIN Artist ar ON ar.ArtistId = a.ArtistId"),
    ("join-without-predicate", "SELECT * FROM Invoice, Customer"),
    ("join-left", "SELECT c.CustomerId, i.InvoiceId FROM Customer c LEFT JOIN Invoice i ON i.CustomerId = c.CustomerId"),
    ("join-left-filter", "SELECT c.CustomerId, i.InvoiceId FROM Customer c LEFT JOIN Invoice i "
                         "ON i.CustomerId = c.CustomerId WHERE i.Total > 10"),
    ("invoice-price", "SELECT * FROM InvoiceLine WHERE UnitPrice = 0.99"),
    ("invoice-price-range", "SELECT * FROM InvoiceLine WHERE UnitPrice BETWEEN 0.5 AND 1.0"),
    ("invoice-line-count", "SELECT COUNT(*) FROM InvoiceLine"),
    ("invoice-line-join", "SELECT il.InvoiceLineId, t.Name FROM InvoiceLine il JOIN Track t "
                          "ON t.TrackId = il.TrackId"),
    ("playlist-join", "SELECT pt.PlaylistId, t.Name FROM PlaylistTrack pt JOIN Track t ON t.TrackId = pt.TrackId"),
    ("customer-email", "SELECT * FROM Customer WHERE Email = 'luisg@embraer.com.br'"),
    ("customer-order", "SELECT * FROM Customer ORDER BY LastName LIMIT 5"),
    ("customer-like", "SELECT * FROM Customer WHERE LastName LIKE 'Silva%'"),
    ("employee-join", "SELECT e.FirstName, m.FirstName FROM Employee e JOIN Employee m ON m.EmployeeId = e.ReportsTo"),
    ("invoice-deep-offset", "SELECT * FROM Invoice ORDER BY InvoiceId LIMIT 10 OFFSET 200"),
    ("track-count-album", "SELECT AlbumId, COUNT(*) FROM Track GROUP BY AlbumId HAVING COUNT(*) > 20"),
]

INDEX_DDL = {
    "Track": "CREATE INDEX IF NOT EXISTS ix_track_name ON Track(Name);",
    "Invoice": "CREATE INDEX IF NOT EXISTS ix_invoice_date ON Invoice(InvoiceDate);",
    "Customer": "CREATE INDEX IF NOT EXISTS ix_customer_last ON Customer(LastName);",
    "InvoiceLine": "CREATE INDEX IF NOT EXISTS ix_line_price ON InvoiceLine(UnitPrice);",
}


def find_chinook(explicit: str | None) -> Path | None:
    if explicit:
        path = Path(explicit).expanduser()
        return path if path.exists() else None
    WORK.mkdir(exist_ok=True)
    target = WORK / "chinook.db"
    if target.exists():
        return target
    try:
        print(f"Chinook 내려받기: {CHINOOK_URL}")
        urllib.request.urlretrieve(CHINOOK_URL, target)
        return target if target.exists() else None
    except Exception as exc:                       # pragma: no cover - 네트워크
        print(f"내려받기 실패: {exc}")
        return None


# --------------------------------------------------------------------------- ①

def measure_prediction(db_path: Path) -> dict:
    conn, catalog = C.open_database(db_path)
    rows = []
    agree = total = 0
    for name, sql in CHINOOK_QUERIES:
        statement = Q.parse(sql)
        prediction = PR.predict(statement.select, catalog) if statement.select else PR.Prediction()
        plan = P.read_plan(conn, sql)
        diffs = PR.compare(prediction, plan)
        counted = [diff for diff in diffs if diff["agree"] is not None]
        matched = [diff for diff in counted if diff["agree"]]
        agree += len(matched)
        total += len(counted)
        result = auditmod.audit_query(name, sql, conn, catalog, {"first_query": False})
        rows.append({
            "name": name,
            "sql": sql,
            "score": result.score,
            "verdict": result.verdict,
            "predicted": {alias: entry.access for alias, entry in prediction.tables.items()},
            "actual": [access.detail for access in plan.accesses],
            "diffs": diffs,
            "mismatch": [diff for diff in counted if not diff["agree"]],
            "temps": plan.temps,
            "rules": sorted({finding["rule"] for finding in result.findings}),
        })
    conn.close()
    mismatches = [(row["name"], diff) for row in rows for diff in row["mismatch"]]
    causes: dict[str, int] = {}
    for _name, diff in mismatches:
        causes[diff.get("cause", "other")] = causes.get(diff.get("cause", "other"), 0) + 1
    return {
        "db": str(db_path),
        "queries": len(rows),
        "tables": len(catalog.tables),
        "agree": agree,
        "total": total,
        "rate": round(agree / total, 4) if total else None,
        "by_cause": causes,
        "missed_paths": sum(1 for _n, d in mismatches if d.get("cause") == "missed-path"),
        "mismatches": [{"query": name, **diff} for name, diff in mismatches],
        "rows": rows,
    }


# --------------------------------------------------------------------------- ②

def measure_like_vs_glob(source: sqlite3.Connection, repeats: int = 3) -> dict:
    conn = C.clone_to_memory(source)
    conn.execute("CREATE INDEX IF NOT EXISTS ix_track_name ON Track(Name)")
    def counts(sql: str) -> int:
        return len(conn.execute(sql).fetchall())

    def timed(sql: str) -> float:
        samples = []
        for _ in range(repeats):
            started = time.perf_counter()
            conn.execute(sql).fetchall()
            samples.append((time.perf_counter() - started) * 1000)
        return statistics.median(samples)

    out = {"repeats": repeats, "cases": []}
    cases = [
        ("LIKE 'A%'", "SELECT * FROM Track WHERE Name LIKE 'A%'"),
        ("GLOB 'A*'", "SELECT * FROM Track WHERE Name GLOB 'A*'"),
        ("GLOB 'a*'", "SELECT * FROM Track WHERE Name GLOB 'a*'"),
        ("LIKE '%a%'", "SELECT * FROM Track WHERE Name LIKE '%a%'"),
    ]
    for label, sql in cases:
        out["cases"].append({"label": label, "rows": counts(sql), "ms": round(timed(sql), 4),
                             "plan": [row[3] for row in conn.execute("EXPLAIN QUERY PLAN " + sql)]})
    out["like_matches_more"] = out["cases"][0]["rows"] > out["cases"][2]["rows"]
    conn.close()
    return out


# --------------------------------------------------------------------------- ③

SYNTH_SCHEMA = """
CREATE TABLE events (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL,
  kind TEXT NOT NULL,
  created_at TEXT NOT NULL,
  city TEXT NOT NULL,
  score INTEGER NOT NULL,
  amount REAL NOT NULL,
  note TEXT
);
CREATE TABLE users (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  city TEXT NOT NULL
);
"""

SYNTH_INDEXES = [
    "CREATE INDEX ix_events_created ON events(created_at);",
    "CREATE INDEX ix_events_city_score ON events(city, score);",
    "CREATE INDEX ix_events_kind_created ON events(kind, created_at);",
    "CREATE INDEX ix_events_amount ON events(amount);",
    "CREATE INDEX ix_events_user ON events(user_id);",
]

SYNTH_QUERIES = [
    ("date-range", "SELECT id FROM events WHERE created_at >= '2026-03-01' AND created_at < '2026-04-01'"),
    ("date-function", "SELECT id FROM events WHERE date(created_at) = '2026-03-01'"),
    ("like-prefix", "SELECT id FROM events WHERE created_at LIKE '2026-03-%'"),
    ("glob-prefix", "SELECT id FROM events WHERE created_at GLOB '2026-03-*'"),
    ("leftmost-miss", "SELECT id FROM events WHERE score = 42"),
    ("composite-hit", "SELECT id FROM events WHERE city = 'c7' AND score = 42"),
    ("sort-limit", "SELECT id, amount FROM events ORDER BY amount DESC LIMIT 20"),
    ("kind-order", "SELECT id FROM events WHERE kind = 'click' ORDER BY created_at DESC LIMIT 20"),
    ("join-user", "SELECT u.name, e.id FROM users u JOIN events e ON e.user_id = u.id WHERE u.city = 'c3'"),
    ("count-kind", "SELECT COUNT(*) FROM events WHERE kind = 'click'"),
]


def build_synth(rows: int, seed: int = 27) -> sqlite3.Connection:
    rng = random.Random(seed)
    conn = sqlite3.connect(":memory:")
    conn.executescript(SYNTH_SCHEMA)
    kinds = ("click", "view", "buy")
    conn.executemany(
        "INSERT INTO events(user_id, kind, created_at, city, score, amount, note) VALUES(?,?,?,?,?,?,?)",
        [(i % 20000 + 1, kinds[i % 3], f"2026-{i % 12 + 1:02d}-{(i // 12) % 28 + 1:02d}", f"c{i % 10}",
          rng.randrange(100), round(rng.random() * 100, 2), f"n{i % 97}") for i in range(rows)])
    conn.executemany("INSERT INTO users(id, name, city) VALUES(?,?,?)",
                     [(i + 1, f"user{i+1:05d}", f"c{i % 10}") for i in range(20000)])
    conn.commit()
    return conn


def measure_synth(rows: int, repeats: int = 3) -> dict:
    conn = build_synth(rows)
    catalog = C.read_catalog(conn, path="synthetic")
    base_plans = {name: [row[3] for row in conn.execute("EXPLAIN QUERY PLAN " + sql)]
                  for name, sql in SYNTH_QUERIES}
    base_rows = {name: len(conn.execute(sql).fetchall()) for name, sql in SYNTH_QUERIES}

    before = {}
    for name, sql in SYNTH_QUERIES:
        samples = []
        for _ in range(repeats):
            started = time.perf_counter()
            conn.execute(sql).fetchall()
            samples.append((time.perf_counter() - started) * 1000)
        before[name] = statistics.median(samples)

    for ddl in SYNTH_INDEXES:
        conn.execute(ddl)
    conn.execute("ANALYZE")

    after = {}
    after_rows = {}
    after_plans = {}
    for name, sql in SYNTH_QUERIES:
        samples = []
        for _ in range(repeats):
            started = time.perf_counter()
            data = conn.execute(sql).fetchall()
            samples.append((time.perf_counter() - started) * 1000)
        after[name] = statistics.median(samples)
        after_rows[name] = len(data)
        after_plans[name] = [row[3] for row in conn.execute("EXPLAIN QUERY PLAN " + sql)]

    # 후보: 인덱스 없이 같은 쿼리를 돌릴 때 도구가 내는 DDL
    fresh = build_synth(rows)
    fresh_catalog = C.read_catalog(fresh, path="synthetic")
    suggestions = {}
    for name, sql in SYNTH_QUERIES:
        statement = Q.parse(sql)
        prediction = PR.predict(statement.select, fresh_catalog) if statement.select else PR.Prediction()
        candidates = advise.build(fresh_catalog, prediction, statement.select) if statement.select else []
        suggestions[name] = [candidate.as_dict() for candidate in candidates]

    rows_equal = all(base_rows[name] == after_rows[name] for name, _sql in SYNTH_QUERIES)
    total_before = sum(before.values())
    total_after = sum(after.values())

    # 인덱스 하나가 정말 그 쿼리를 바꾸는지 — date-function 은 NOT NULL 컬럼이라 그대로 스캔일 수 있다
    detail = []
    for name, sql in SYNTH_QUERIES:
        detail.append({
            "name": name,
            "sql": sql,
            "before_ms": round(before[name], 3),
            "after_ms": round(after[name], 3),
            "speedup": round(before[name] / after[name], 2) if after[name] else None,
            "rows": base_rows[name],
            "rows_equal": base_rows[name] == after_rows[name],
            "plan_before": base_plans[name],
            "plan_after": after_plans[name],
            "suggested": suggestions[name],
        })
    fresh.close()
    conn.close()
    return {"rows": rows, "repeats": repeats, "indexes": SYNTH_INDEXES, "queries": detail,
            "total_before_ms": round(total_before, 3), "total_after_ms": round(total_after, 3),
            "rows_equal": rows_equal,
            "speedup": round(total_before / total_after, 2) if total_after else None}


# --------------------------------------------------------------------------- ④

def measure_write_cost(rows: int = 100000, indexes: int = 4) -> dict:
    """같은 INSERT 를 인덱스 0개/4개에서 — SQL 안에서 넣어 파이썬 오버헤드를 뺀다."""

    def insert_time(count: int, count_indexes: int) -> tuple[float, int]:
        conn = sqlite3.connect(":memory:")
        conn.executescript(SYNTH_SCHEMA)
        for position in range(count_indexes):
            column = ("created_at", "city, score", "kind, created_at", "amount")[position]
            conn.execute(f"CREATE INDEX ix_w{position} ON events({column})")
        started = time.perf_counter()
        conn.execute(
            "INSERT INTO events(user_id, kind, created_at, city, score, amount, note) "
            "WITH RECURSIVE seq(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM seq WHERE n < ?) "
            "SELECT n % 20000 + 1, 'click', '2026-01-01', 'c1', n % 100, 1.5, 'n' FROM seq",
            (count,))
        conn.commit()
        elapsed = (time.perf_counter() - started) * 1000
        page = conn.execute("PRAGMA page_size").fetchone()[0]
        size = conn.execute("PRAGMA page_count").fetchone()[0] * page
        conn.close()
        return elapsed, size

    with_index, size_with = insert_time(rows, indexes)
    without_index, size_without = insert_time(rows, 0)
    return {"rows": rows, "indexes": indexes,
            "ms_with_index": round(with_index, 1), "ms_without_index": round(without_index, 1),
            "ratio": round(with_index / without_index, 2) if without_index else None,
            "bytes_with_index": size_with, "bytes_without_index": size_without,
            "size_ratio": round(size_with / size_without, 2) if size_without else None}


# --------------------------------------------------------------------------- main

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", help="Chinook SQLite 경로")
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--rows", type=int, default=300000)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()

    WORK.mkdir(exist_ok=True)
    report: dict = {"version": 1, "sqlite": sqlite3.sqlite_version}

    db_path = find_chinook(args.db)
    if db_path is not None:
        print(f"\n① 예측 대 실측 — Chinook {db_path}")
        report["chinook"] = measure_prediction(db_path)
        chinook = report["chinook"]
        print(f"  쿼리 {chinook['queries']} · 테이블 {chinook['tables']} · "
              f"예측 일치 {chinook['agree']}/{chinook['total']} ({chinook['rate']:.1%}) · "
              f"원인 {chinook['by_cause']} · 놓친 경로 {chinook['missed_paths']}")
        for mismatch in chinook["mismatches"][:8]:
            print(f"  ✗ {mismatch['query']}: 예측 {mismatch['predicted']} · 실측 {mismatch['actual']}"
                  f" ({mismatch.get('cause','')})")

        conn, _catalog = C.open_database(db_path)
        print("\n② LIKE vs GLOB")
        try:
            conn.execute("CREATE INDEX ix_track_name ON Track(Name)")
        except sqlite3.Error:
            pass
        like = measure_like_vs_glob(conn, repeats=args.repeats)
        report["like_vs_glob"] = like
        for case in like["cases"]:
            print(f"  {case['label']:<12} {case['rows']:>5}행 {case['ms']:>8.2f}ms  {case['plan'][-1]}")
        conn.close()
    else:
        print("Chinook 없이 진행합니다(합성만)")

    print(f"\n③ 합성 {args.rows:,}행 — 인덱스 전/후")
    synth = measure_synth(args.rows, repeats=args.repeats)
    report["synthetic"] = synth
    for row in synth["queries"]:
        print(f"  {row['name']:<14} {row['before_ms']:>9.2f}ms → {row['after_ms']:>8.2f}ms "
              f"({row['speedup']:>5.1f}×)  {row['rows']:>7}행  {row['plan_after'][-1][:60]}")
    print(f"  합계 {synth['total_before_ms']:,.1f}ms → {synth['total_after_ms']:,.1f}ms "
          f"({synth['speedup']:.1f}×) · 결과 행 같음: {synth['rows_equal']}")

    print("\n④ 인덱스 쓰기 비용")
    write = measure_write_cost(rows=30000 if args.quick else 100000)
    report["write_cost"] = write
    print(f"  INSERT {write['rows']:,}행: 인덱스 없음 {write['ms_without_index']}ms · "
          f"인덱스 {write['indexes']}개 {write['ms_with_index']}ms ({write['ratio']}×) · "
          f"크기 {write['bytes_without_index']:,}B → {write['bytes_with_index']:,}B "
          f"({write['size_ratio']}×)")

    out = WORK / "measure-report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n저장: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
