# query-guard

**인덱스가 있어도, LIKE 는 안 탄다.** 쿼리를 붙이기 전에 `빠르냐`가 아니라
**이 쿼리가 실제로 무엇을 읽는지**(테이블 전체인지, 인덱스 한 칸인지, temp 정렬인지)를
`EXPLAIN QUERY PLAN` 으로 확인하고, 인덱스 후보의 효과를 메모리 사본에서 재는 MCP 서버입니다.

```
$ query-guard check examples/before
점수 86/100 · 판정 보류 (막음 18 · 주의 9 · 참고 27) · 쿼리 15개
■ [latest-orders] orders(~10,000행(가정))에 조건이 있는데 전체 스캔이다
    증거 실측: SCAN orders
■ [latest-orders] orders.ordered_at 에 조건이 있는데 그 컬럼으로 시작하는 인덱스가 없다
▲ [latest-orders] ORDER BY 에 temp B-tree 가 붙는다
■ [orders-by-month] `strftime()` 안의 컬럼은 인덱스를 못 쓴다
■ [search-customer] customer(~10,000행(가정))에 조건이 있는데 전체 스캔이다
▲ [search-customer] customer.name LIKE 접두는 BINARY 인덱스로 못 좁힌다
■ [left-join-filter] LEFT JOIN o 에 WHERE 조건이 걸렸다 — INNER 가 된다
```

`Track` 3,503행에 `Name` 인덱스를 만들어도:

```text
LIKE 'A%'     199행   SCAN    0.40ms      ← 대소문자 무시 → BINARY 인덱스 못 씀
GLOB 'A*'     199행   SEARCH  0.26ms      ← 대소문자 구분 → 인덱스 범위
GLOB 'a*'       0행   SEARCH  0.00ms
LIKE '%a%'  2,421행   SCAN    2.84ms      ← 선행 와일드카드
```

30만 행에서 같은 접두 검색을 재면 **LIKE 25.19ms → 21.78ms (1.2×, 인덱스가 거의 못 도움)**,
**GLOB 25.18ms → 6.74ms (3.7×)** 입니다. 인덱스를 더 만드는 문제가 아니라 **조건의 모양** 문제입니다.

## 원본 2개

| 원본 | 라이선스 | 별 · 최근 푸시 (확인 2026-12-13) | 가져온 설계 |
|---|---|---|---|
| [call518/MCP-PostgreSQL-Ops](https://github.com/call518/MCP-PostgreSQL-Ops) — PostgreSQL DBA 진단 MCP | **MIT** | ★165 · 2026-12-12 | **읽기 전용으로, 근거(수치)와 함께 진단한다.** 임의 SQL 을 실행하지 않고 미리 정한 질의로 슬로우 쿼리·인덱스 사용률·관계를 따로 물어본다. 이 도구는 그 '따로 묻기'를 SQLite 계획·인덱스·정렬로 옮겼다. |
| [jparkerweb/mcp-sqlite](https://github.com/jparkerweb/mcp-sqlite) — SQLite MCP | **MIT** | ★131 · 2026-04-05 | **스키마와 쿼리를 각각의 도구로 나눠 노출한다.** `list_tables`·`get_table_schema`·`query` 처럼 한 번에 하나씩. 이 도구도 `list_tables`·`table_report`·`check_query` 로 나눴고, 쓰기 도구는 두지 않았다. |

두 원본의 **코드를 복사하지 않았습니다.** 위의 두 태도(읽기 전용 진단 · 스키마/쿼리 도구 분리)만
가져와, 어느 쪽도 하지 않던 **쿼리 출하 게이트**를 새로 만들었습니다. 원본 둘은 DB 에 붙어
질의를 실행하지만, 이 도구는 **계획을 읽고 인덱스를 제안만 하며**, 인덱스 효과는
`backup()` 으로 뜬 **메모리 사본**에서만 만들어 잽니다.

## 무엇을 보나 — 일곱 영역

| 영역 | 보는 것 | 예 |
|---|---|---|
| 접근 | SCAN/SEARCH·rowid·커버링·자동 인덱스·skip-scan | 인덱스 `(city,score)` 인데 `score` 만 조건 → 스캔 |
| 조건 | 인덱스를 못 쓰게 만드는 모양 | `date(col)=`, `col+0`, `LIKE 'a%'`, `!=`, `COLLATE` 불일치 |
| 정렬 | temp B-tree·방향·OFFSET | `ORDER BY amount` 인덱스 없음 → temp 정렬 |
| 조인 | 조인 키·LEFT JOIN 필터·상관 서브쿼리 | 조인 키에 인덱스 없음 · `LEFT JOIN` 오른쪽에 WHERE |
| 타입 | 선호도·날짜 문자열·앞자리 0 | TEXT `zip` 을 숫자 `15223` 과 비교 |
| 인덱스 | 중복·앞자리 중복·저선택도·부분·표현식 | `(x)` 와 `(x,y)` 가 함께 있음 |
| 문장 | SELECT \*·쓰기·UNION·LIMIT | `DELETE` 에 WHERE 없음 |

규칙 **76종** (막음 16 · 주의 31 · 참고 29) — 접근 15 · 조건 22 · 정렬 10 · 조인 8 · 타입 4 · 인덱스 6 · 문장 11.

## 설치

```bash
cd day-27-query-guard
pip install -e ".[dev]"          # mcp, pytest
query-guard rules                # 규칙 76종
query-guard check examples/before
```

MCP 클라이언트 설정:

```json
{"mcpServers": {"query-guard": {
  "command": "python", "args": ["-m", "query_guard.server"],
  "env": {"QUERY_GUARD_DIR": "/path/to/workspace"}}}}
```

## 쓰는 법

```bash
query-guard check examples/before              # 점수·판정·걸린 것 (보류 → exit 2)
query-guard check examples/after --json        # 기계가 읽는 형태 (통과 → exit 0)
query-guard queries examples/before            # 쿼리별 한 줄
query-guard query examples/before latest-orders
query-guard plan --db shop.db --query "SELECT …"
query-guard table examples/before orders       # 컬럼·인덱스·rowid 별칭
query-guard index examples/before --query latest-orders --measure
query-guard measure shop.db --query "SELECT …" [--ddl "CREATE INDEX …"]
```

폴더에 `schema.sql` 이 있으면 데이터 없이 **계획만** 봅니다(행 수는 `~10,000행(가정)`).
`indexes.sql` 이 있으면 '이 인덱스를 만든 뒤'의 계획으로 봅니다 — 그래서 `examples/after` 는
같은 쿼리로 **100/100 통과**입니다. 실제 DB 파일을 주면 `mode=ro` 로 열고 `PRAGMA query_only` 를 겁니다.

```
$ query-guard check examples/before
점수 86/100 · 판정 보류 (막음 18 · 주의 9 · 참고 27) · 쿼리 15개
$ query-guard check examples/after
점수 100/100 · 판정 통과 (막음 0 · 주의 0 · 참고 34) · 쿼리 14개
```

`before → after` 에서 바뀐 것: `strftime()` → 범위 조건, `LIKE 'kim%'` → `GLOB 'kim*'`,
`zip = 15223` → `zip = '15223'`, `OR` → `UNION ALL`, `LEFT JOIN` + WHERE → `INNER JOIN ... AND`,
`!=` → `IN`, `OFFSET 5000` → 키 기반 페이지, `= NULL` → `IS NULL`, `DELETE` 는 게이트에서 제외.
인덱스는 `indexes.sql` 로 7개를 더합니다(ordered_at·name·zip·city·product_id·price·email NOCASE) —
그래서 after 는 `인덱스 12개` 입니다.

## 툴 17개

`open_workspace` · `open_database` · `list_tables` · `table_report` · `list_queries` ·
`release_gate` · `check_query` · `explain_query` · `plan_report` · `find_problems` ·
`workload_report` · `suggest_indexes` · `measure_index` · `compare_queries` ·
`rule_catalog` · `explain_rule` · `overview`

`measure_index` 는 원본을 건드리지 않습니다. `backup()` 으로 메모리 사본을 뜨고, 거기서
`CREATE INDEX` → `ANALYZE` → 같은 쿼리를 3회 재서 **중앙값**과 **결과 행 수가 같은지**를 돌려줍니다.

## 실측

측정 환경: SQLite **3.46.1**, 파이썬 3.12, 전부 메모리(또는 읽기 전용 파일), 중앙값 3회.
측정 스크립트 `tools/measure.py` — 공개 코퍼스는 저장소에 넣지 않고 `work/`(gitignore)에만 둡니다.

### ① 예측 대 실측 — 공개 DB 41쿼리

[Chinook](https://github.com/lerocha/chinook-database)(MIT, 11테이블·15,998행)에 41개 쿼리를
던져, 정적 예측(어느 별칭이 인덱스를 탈 수 있나)과 `EXPLAIN QUERY PLAN` 의 실제 접근을 별칭별로 맞춰 봤습니다.

| 항목 | 값 |
|---|---|
| 별칭 판정 | **43 / 52 일치 (82.7%)** |
| 어긋난 9건의 원인 | **전부 조인 순서** — 예측은 '이 별칭은 인덱스를 쓸 수 있다'고 봤지만 SQLite 가 그 별칭을 바깥 루프로 골라 스캔 |
| 놓친 경로 (스캔이라 했는데 실제로는 탐색) | **0건** |

예: `Invoice i JOIN Customer c ON c.CustomerId = i.CustomerId` 에서 도구는 `i` 가
`IFK_InvoiceCustomerId` 를 탄다고 봤지만, SQLite 는 `c` 를 바깥으로 두고 `SCAN i` +
`SEARCH c USING INTEGER PRIMARY KEY` 를 골랐습니다. 둘 다 맞는 계획이고, 어느 쪽이 싼지는
통계·비용이 정합니다. **이 도구는 조인 순서를 예측하지 않는다**고 README 에 적고, 계획이 고른
바깥 테이블은 `join-outer-table` 로 알려 줍니다.

같은 41쿼리의 규칙 판정: **보류 14 · 주의 12 · 통과 15**. 가장 자주 걸린 것은
`stmt-select-star`(26) · `stmt-unbounded`(18) · `access-full-scan`(7) · `access-missing-index`(6) 입니다.

### ② LIKE vs GLOB — 같은 접두, 다른 계획

`Track.Name` 에 `ix_track_name` 을 만든 뒤(3,503행):

| 조건 | 행 | 시간 | 계획 |
|---|---|---|---|
| `LIKE 'A%'` | 199 | 0.40ms | `SCAN Track` |
| `GLOB 'A*'` | 199 | 0.26ms | `SEARCH Track USING INDEX ix_track_name` |
| `GLOB 'a*'` | 0 | 0.00ms | `SEARCH …` |
| `LIKE '%a%'` | 2,421 | 2.84ms | `SCAN Track` |

`LIKE 'A%'` 가 199행인데 `GLOB 'A*'` 도 199행입니다 — LIKE 는 소문자 `a` 로 시작하는 곡도
같이 잡기 때문입니다. **GLOB 'a*' 는 0행**이라, 두 조건이 같은 결과를 낸다고 가정하면 틀립니다.
인덱스를 타는 쪽은 대소문자를 구분하는 GLOB 입니다.

### ③ 인덱스 전/후 — 합성 30만 행

같은 쿼리를 인덱스 없이/5개 만든 뒤(그리고 `ANALYZE`) 재었습니다. 결과 행 수는 **전부 같았습니다**.

| 쿼리 | 전 | 후 | 배수 | 행 | 계획(후) |
|---|---|---|---|---|---|
| 날짜 범위 | 25.12ms | 6.74ms | 3.7× | 25,000 | `SEARCH … ix_events_created` |
| `date(created_at)=` | 27.53ms | 24.27ms | 1.1× | 893 | `SCAN … COVERING ix_events_created` |
| `LIKE '2026-03-%'` | 25.91ms | 21.78ms | 1.2× | 25,000 | `SCAN … COVERING` |
| `GLOB '2026-03-*'` | 25.18ms | 6.74ms | 3.7× | 25,000 | `SEARCH … ix_events_created` |
| `score=42` (앞 칸 건너뜀) | 14.05ms | 0.78ms | 18.1× | 2,925 | `SEARCH … ix_events_city_score (ANY)` |
| `city=? AND score=?` | 13.79ms | 0.09ms | 154.2× | 300 | `SEARCH … ix_events_city_score` |
| `ORDER BY amount LIMIT 20` | 19.50ms | 0.01ms | 2,124× | 20 | `SCAN … COVERING ix_events_amount` |
| `kind=? ORDER BY created_at` | 16.42ms | 0.01ms | 2,350× | 20 | `SEARCH … ix_events_kind_created` |
| 2만 명 조인 | 34.91ms | 15.30ms | 2.3× | 30,000 | `SEARCH e … ix_events_user` |
| `COUNT(*) WHERE kind=?` | 12.28ms | 2.93ms | 4.2× | 1 | `SEARCH … ix_events_kind_created` |
| **합계** | **214.7ms** | **78.6ms** | **2.7×** | | |

`score=42` 가 18.1× 인 것은 통계가 생기면서 SQLite 가 **skip-scan**(`ANY`)으로 앞 칸을
건너뛰었기 때문입니다. 통계가 없을 때 이 도구는 '앞 칸이 없으니 스캔'이라고 예측하고,
계획에 `ANY` 가 보이면 `access-skip-scan` 으로 알려 줍니다 — **통계가 예측을 바꾼다**는 증거입니다.

### ④ 인덱스의 값 — 쓰기와 크기

같은 10만 행 `INSERT` 를 SQL 안에서(파이썬 오버헤드 없이) 재었습니다.

| | 인덱스 0개 | 인덱스 4개 |
|---|---|---|
| INSERT | 32.3ms | **134.2ms (4.16×)** |
| 파일 크기 | 4,456,448B | **12,845,056B (2.88×)** |

읽기에서 2.7× 를 벌려면 쓰기에서 4.2× 를 내고 크기를 2.9배 씁니다. 그래서 이 도구는
인덱스를 **제안만 하고**, 후보마다 '이유'와 '측정 전/후'를 함께 보여 줍니다.

## 정직한 한계

- **비용은 재지 않습니다.** 계획(접근 경로)과 실제 시간(측정 시)만 봅니다. 통계가 없으면
  `~10,000행(가정)` 으로 규칙을 적용합니다.
- **SQLite 문법·계획만** 읽습니다. PostgreSQL·MySQL 의 계획·힌트는 다릅니다.
- **조인 순서는 예측하지 않습니다.** 별칭별 '인덱스를 쓸 수 있나'만 말하고, 실제 순서는
  계획을 그대로 보여 줍니다(예측 일치 82.7% 의 어긋남 9건이 전부 이 때문).
- **SQL 전부를 읽지 않습니다.** 지원하지 않는 문법은 `stmt-parse-error` 로 '모름'이라고 적습니다
  — '문제 없음'으로 세지 않습니다.
- **인덱스 효과는 메모리 사본**에서 잰 값입니다. 실제 디스크·동시성·캐시·쓰기 부하는 다릅니다.
- **동시성·락·트랜잭션**은 범위 밖입니다(Day 07 `migrate-guard` 의 영역).
- `ANALYZE` 후 skip-scan 처럼 **통계에 따라 계획이 달라집니다**. 이 도구는 통계 유무를
  `idx-no-stats` 로 알려 주지만, 통계를 대신 만들지는 않습니다.

## 파일 구조

```
day-27-query-guard/
  query_guard/
    query.py     SQL 토큰·AST·구문 해석 (지원 범위 밖은 ParseError)
    catalog.py   테이블·컬럼·인덱스·행 수 (mode=ro, PRAGMA query_only)
    plan.py      EXPLAIN QUERY PLAN → 접근/정렬/서브쿼리
    predict.py   정적 예측 (인덱스 후보 칸·정렬·커버링) + 예측 대 실측
    rules.py     규칙 76종
    advise.py    인덱스 후보 + 메모리 사본 측정
    audit.py     폴더/DB/인라인 감사
    report.py    출력
    cli.py       query-guard
    server.py    MCP 17툴
  examples/before|after/{schema.sql,queries.sql,indexes.sql}
  tests/         316 tests
  tools/measure.py
```

## 테스트

```bash
python -m pytest        # 316 passed
```

- 해석 45 · 카탈로그 26 · 계획 21 · 예측 47 · 규칙 85 · 후보/측정 14 · 감사 17 · 출력 23 · CLI 21 · MCP 17

## 라이선스

MIT. 원본 두 저장소도 MIT 이며, 코드를 복사하지 않고 설계만 참고했습니다.
`examples/*/schema.sql` 은 이 저장소를 위해 새로 쓴 것입니다. Chinook 은 측정에만 쓰고
저장소에 넣지 않습니다.
