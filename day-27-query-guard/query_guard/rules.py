"""규칙 목록 — 문법이 아니라 **결과**를 본다.

모든 규칙은 `(Context) -> Iterable[dict]` 이고, dict 는 `message`·`evidence`·`table` 을 담는다.
규칙은 '인덱스를 타라'고 말하지 않는다. '이 조건은 인덱스를 못 쓴다', '이 정렬은 temp B-tree
를 쓴다' 처럼 **계획에서 확인되는 사실**을 말하고, 고치는 법은 `fix` 에 적는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from . import advise, predict as PR
from . import query as Q
from .catalog import Catalog, Index, Table
from .plan import Plan

AREAS = ["접근", "조건", "정렬", "조인", "타입", "인덱스", "문장"]
WEIGHTS = {"block": 10, "warn": 3, "info": 1}


@dataclass(frozen=True)
class Rule:
    id: str
    area: str
    severity: str
    title: str
    why: str
    fix: str
    ok_when: str


@dataclass
class Context:
    name: str
    sql: str
    statement: Q.Statement
    catalog: Catalog
    plan: Plan
    prediction: PR.Prediction
    diffs: list[dict[str, Any]]
    candidates: list[advise.Candidate] = field(default_factory=list)
    error: str | None = None
    options: dict[str, Any] = field(default_factory=dict)

    @property
    def select(self) -> Q.Select | None:
        return self.statement.select

    def table(self, alias: str) -> Table | None:
        entry = self.prediction.get(alias)
        return self.catalog.table(entry.table) if entry else None

    def entry(self, alias: str) -> PR.TablePrediction | None:
        return self.prediction.get(alias)

    def entries(self):
        return self.prediction.tables.items()

    def constraints(self, **filters) -> list[PR.Constraint]:
        out = []
        for entry in self.prediction.tables.values():
            for constraint in entry.constraints:
                if all(getattr(constraint, key) == value for key, value in filters.items()):
                    out.append(constraint)
        return out

    def candidate_for(self, table: str) -> advise.Candidate | None:
        for candidate in self.candidates:
            if candidate.table.lower() == table.lower():
                return candidate
        return None


RULES: dict[str, Rule] = {}
_CHECKS: list[tuple[str, Callable[[Context], Iterable[dict]]]] = []


def rule(rule_id: str, area: str, severity: str, title: str, why: str, fix: str,
         ok_when: str) -> Callable:
    def decorate(fn: Callable[[Context], Iterable[dict]]):
        if rule_id in RULES:
            raise ValueError(f"규칙 id 중복: {rule_id}")
        if area not in AREAS:
            raise ValueError(f"알 수 없는 영역: {area}")
        if severity not in WEIGHTS:
            raise ValueError(f"알 수 없는 심각도: {severity}")
        RULES[rule_id] = Rule(rule_id, area, severity, title, why, fix, ok_when)
        _CHECKS.append((rule_id, fn))
        return fn
    return decorate


def check(ctx: Context) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    seen: set[tuple] = set()
    for rule_id, fn in _CHECKS:
        meta = RULES[rule_id]
        for raw in fn(ctx):
            key = (rule_id, raw.get("table", ""), raw.get("message", ""))
            if key in seen:
                continue
            seen.add(key)
            findings.append({
                "rule": rule_id,
                "area": meta.area,
                "severity": meta.severity,
                "title": meta.title,
                "message": raw.get("message", ""),
                "evidence": raw.get("evidence", ""),
                "table": raw.get("table", ""),
                "fix": raw.get("fix", meta.fix),
                "query": ctx.name,
            })
    order = {"block": 0, "warn": 1, "info": 2}
    findings.sort(key=lambda f: (order[f["severity"]], f["area"], f["rule"]))
    return findings


def score(findings: list[dict[str, Any]]) -> int:
    """참고(info)는 점수에서 빼지 않는다 — 읽을 거리이지 걸린 것이 아니다."""
    total = sum(WEIGHTS[f["severity"]] for f in findings if f["severity"] != "info")
    return max(0, 100 - total)


def verdict(findings: list[dict[str, Any]]) -> str:
    if any(f["severity"] == "block" for f in findings):
        return "보류"
    if any(f["severity"] == "warn" for f in findings):
        return "주의"
    return "통과"


# --------------------------------------------------------------------------- 도우미

def _rows(table: Table) -> int:
    return table.rows if table.rows is not None else 0


def _effective_rows(ctx: "Context", table: Table) -> int | None:
    """행 수 — 데이터 없는 스키마만 있으면 가정값(assume_rows)."""
    if table.rows:
        return table.rows
    if ctx.catalog.assume_rows:
        return ctx.catalog.assume_rows
    return table.rows


def _rows_text(table: Table) -> str:
    from .catalog import format_rows
    return format_rows(table.rows, table.rows_exact) if table.rows is not None else "행 수 모름"


def _rows_label(ctx: "Context", table: Table) -> str:
    from .catalog import format_rows
    if table.rows:
        return format_rows(table.rows, table.rows_exact)
    if ctx.catalog.assume_rows:
        return f"~{ctx.catalog.assume_rows:,}행(가정)"
    return _rows_text(table)


def _index_on(table: Table, column: str) -> Index | None:
    lowered = column.lower()
    for index in table.indexes:
        if index.columns and index.columns[0].lower() == lowered:
            return index
    alias = table.rowid_alias
    if alias is not None and alias.name.lower() == lowered:
        return Index(name="INTEGER PRIMARY KEY", table=table.name, columns=[alias.name],
                     rowid=True, origin="pk")
    return None


def _wrapping(node: Any) -> tuple[str, str] | None:
    """컬럼을 감싼 것 — ('func', 이름) ('cast', 타입) ('arith', 연산자)."""
    if isinstance(node, Q.Column) or node is None:
        return None
    if isinstance(node, Q.Collate):
        return None
    if isinstance(node, Q.Func):
        return "func", node.name.lower()
    if isinstance(node, Q.Cast):
        return "cast", node.type
    if isinstance(node, Q.Unary):
        return "arith", node.op
    if isinstance(node, Q.Binary):
        return "arith", node.op
    return None


def _is_date_column(column) -> bool:
    name = column.name.lower()
    if name == "at" or name.endswith(("_at", "_date", "_time")):
        return True
    return any(part in name for part in ("date", "time", "created", "updated", "deleted"))


def _first_access(ctx: Context, alias: str) -> str:
    table = ctx.table(alias)
    if table is None:
        return ""
    access = ctx.plan.primary(table.name)
    return access.detail if access else "계획 없음"


def _plan_or_prediction_temp(ctx: Context, name: str) -> bool:
    return ctx.plan.has_temp(name)


def _sql_preview(ctx: Context, limit: int = 72) -> str:
    body = "\n".join(line for line in ctx.sql.splitlines()
                      if not line.strip().startswith("--"))
    text = " ".join(body.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


# --------------------------------------------------------------------------- 접근

@rule("access-full-scan", "접근", "block",
      "걸러야 하는데 처음부터 끝까지 읽는다",
      "조건이 있는데도 그 조건으로 인덱스를 좁히지 못하면 SQLite 는 테이블 전체를 훑는다. "
      "행이 늘수록 시간이 행 수에 비례한다.",
      "조건 컬럼에 인덱스를 만들거나, 컬럼을 감싼 함수·연산을 걷어내라.",
      "테이블이 작아 스캔이 더 빠르거나, 조건이 결과의 대부분을 고르는 경우.")
def _access_full_scan(ctx: Context):
    if ctx.error or ctx.statement.kind != "select":
        return
    select = ctx.select
    for alias, entry in ctx.entries():
        table = ctx.table(alias)
        if table is None or table.is_view or entry.access != "scan":
            continue
        if select is None or select.where is None:
            continue
        rows = _effective_rows(ctx, table)
        if rows is not None and rows < 1000:
            continue
        actual = ctx.plan.primary(table.name)
        if actual is not None and actual.uses_index:
            continue
        candidate = ctx.candidate_for(table.name)
        fix = f"후보: {candidate.ddl()}" if candidate else ""
        yield dict(table=alias,
                   message=f"{alias}({_rows_label(ctx, table)})에 조건이 있는데 전체 스캔이다",
                   evidence=f"실측: {actual.detail if actual else '계획 없음'}",
                   fix=fix)


@rule("access-missing-index", "접근", "block",
      "조건이 걸린 컬럼에 인덱스가 없다",
      "등식·범위 조건이 걸린 컬럼이 인덱스의 첫 칸이 아니면 그 조건으로는 좁히지 못한다.",
      "후보 인덱스를 만들고 `EXPLAIN QUERY PLAN` 이 SEARCH 로 바뀌는지 확인하라.",
      "조건이 거의 모든 행을 고르거나, 컬럼 값이 두세 가지뿐일 때.")
def _access_missing_index(ctx: Context):
    if ctx.error or ctx.statement.kind != "select":
        return
    for alias, entry in ctx.entries():
        table = ctx.table(alias)
        if table is None or table.is_view:
            continue
        if entry.access in ("index", "rowid"):
            continue
        rows = _effective_rows(ctx, table)
        if rows is not None and rows < 1000:
            continue
        for constraint in entry.constraints:
            if not constraint.sargable or constraint.source == "using":
                continue
            if constraint.kind not in (PR.EQ, PR.RANGE, PR.IN, PR.ISNULL,
                                       PR.PREFIX_GLOB, PR.PREFIX_LIKE):
                continue
            if _index_on(table, constraint.column) is not None:
                continue
            candidate = ctx.candidate_for(table.name)
            yield dict(table=alias,
                       message=f"{alias}.{constraint.column} 에 조건이 있는데 그 컬럼으로 시작하는 인덱스가 없다",
                       evidence=f"조건 `{constraint.text}` · 인덱스 {len(table.indexes)}개",
                       fix=f"후보: {candidate.ddl()}" if candidate else "")


@rule("access-leftmost-prefix", "접근", "warn",
      "복합 인덱스의 앞 칸을 건너뛰었다",
      "인덱스는 (앞 칸, 다음 칸 …) 순서로만 쓸 수 있다. 두 번째 칸만으로는 그 인덱스를 못 쓴다.",
      "앞 칸을 함께 조건에 넣거나, 그 칸만으로 시작하는 인덱스를 따로 만들어라.",
      "앞 칸이 등식으로 이미 고정돼 있거나, 스캔이 더 싼 작은 테이블일 때.")
def _access_leftmost_prefix(ctx: Context):
    if ctx.error or ctx.statement.kind != "select":
        return
    for alias, entry in ctx.entries():
        table = ctx.table(alias)
        if table is None or table.is_view:
            continue
        for index in table.indexes:
            if len(index.columns) < 2:
                continue
            leading = index.columns[0]
            has_leading = any(c.column.lower() == leading.lower() and c.sargable
                              for c in entry.constraints)
            if has_leading:
                continue
            later = [c for c in entry.constraints if c.sargable and c.column.lower()
                     in {col.lower() for col in index.columns[1:]}]
            if not later:
                continue
            yield dict(table=alias,
                       message=f"인덱스 {index.name}({', '.join(index.columns)}) 의 앞 칸 {leading} 에 조건이 없다",
                       evidence=f"조건은 {later[0].column} 뿐 — 실측: {_first_access(ctx, alias)}")


@rule("access-range-before-equality", "접근", "warn",
      "범위 뒤의 등식은 인덱스에서 못 쓴다",
      "복합 인덱스에서 앞 칸에 범위(>, <, BETWEEN)가 오면 뒤 칸은 정렬·탐색에 쓰이지 못한다.",
      "등식 칸을 앞에 두도록 인덱스 순서를 바꾸거나 등식 컬럼만 따로 인덱스로 만들어라.",
      "범위가 한쪽으로 열려 있어 뒤 칸을 거의 쓰지 않는 경우.")
def _access_range_before_equality(ctx: Context):
    if ctx.error or ctx.statement.kind != "select":
        return
    for alias, entry in ctx.entries():
        table = ctx.table(alias)
        if table is None or table.is_view:
            continue
        for index in table.indexes:
            for position, column in enumerate(index.columns[:-1]):
                earlier = [c for c in entry.constraints
                           if c.column.lower() == column.lower() and c.kind == PR.RANGE]
                if not earlier:
                    continue
                blocked = [c for c in entry.constraints if c.sargable and c.kind == PR.EQ
                           and c.column.lower() in {col.lower() for col in index.columns[position + 1:]}]
                if blocked:
                    yield dict(table=alias,
                               message=f"{index.name}: {column} 에 범위가 있어 뒤 칸 {blocked[0].column} 의 등식이 묻힌다",
                               evidence=f"실측: {_first_access(ctx, alias)}")
                    break


@rule("access-join-key-no-index", "접근", "block",
      "조인 키에 인덱스가 없다",
      "바깥 테이블의 행마다 안쪽 테이블을 훑는다. 1만 × 1만이면 1억 번 비교한다.",
      "안쪽 테이블의 조인 키에 인덱스를 만들어라(양쪽에 걸면 계획이 더 자유롭다).",
      "안쪽 테이블이 아주 작거나, 조인 결과가 한두 행일 때.")
def _access_join_key_no_index(ctx: Context):
    if ctx.error or ctx.statement.kind != "select":
        return
    for alias, entry in ctx.entries():
        table = ctx.table(alias)
        if table is None or table.is_view:
            continue
        for constraint in entry.constraints:
            if constraint.source not in ("join", "using"):
                continue
            if _index_on(table, constraint.column) is not None:
                continue
            if table.rowid_alias is not None and constraint.column.lower() == table.rowid_alias.name.lower():
                continue
            rows = _effective_rows(ctx, table)
            if rows is not None and rows < 500:
                continue
            yield dict(table=alias,
                       message=f"조인 키 {alias}.{constraint.column} 에 인덱스가 없다",
                       evidence=f"{constraint.text} · {_rows_label(ctx, table)} · 실측: {_first_access(ctx, alias)}")


@rule("access-join-no-predicate", "접근", "block",
      "조인 조건 없이 두 테이블을 붙였다",
      "ON·WHERE 로 이어 주지 않으면 모든 행의 짝을 만든다(곱).",
      "JOIN ... ON 으로 키를 이어라.",
      "일부러 순서쌍을 만드는 경우(작은 테이블).")
def _access_join_no_predicate(ctx: Context):
    if ctx.error or ctx.statement.kind != "select":
        return
    select = ctx.select
    if select is None or len(ctx.prediction.tables) < 2:
        return
    linked: set[frozenset[str]] = set()
    for expr in [select.where] + [join.on for item in select.from_items for join in item.joins]:
        for node in Q.walk(expr):
            if isinstance(node, Q.Binary) and node.op in ("=", "==", "IS"):
                left = Q.bare_column(node.left)
                right = Q.bare_column(node.right)
                if left is not None and right is not None:
                    mapping = PR.alias_map(select)
                    left_alias = PR.resolve(left, mapping)
                    right_alias = PR.resolve(right, mapping)
                    if left_alias and right_alias and left_alias != right_alias:
                        linked.add(frozenset((left_alias.lower(), right_alias.lower())))
    aliases = [alias for alias in ctx.prediction.tables]
    for index, left in enumerate(aliases):
        for right in aliases[index + 1:]:
            if frozenset((left.lower(), right.lower())) not in linked:
                yield dict(table=left,
                           message=f"{left} 와 {right} 를 잇는 조건이 없다 — 곱집합",
                           evidence=f"테이블 {len(aliases)}개")


@rule("access-automatic-index", "접근", "warn",
      "SQLite 가 실행 중에 인덱스를 만들었다",
      "자동 인덱스는 계획 단계에서 만들어지지만, 그때까지의 스캔은 그대로다. 그리고 문장마다 다시 만든다.",
      "같은 컬럼으로 인덱스를 미리 만들어라.",
      "한 번뿐인 분석 쿼리.")
def _access_automatic(ctx: Context):
    for access in ctx.plan.accesses:
        if access.automatic:
            yield dict(table=access.table,
                       message=f"{access.table} 에 자동 인덱스가 붙었다 — 미리 만들 인덱스의 신호",
                       evidence=access.detail)


@rule("access-index-not-used", "접근", "warn",
      "인덱스가 있는데 계획이 쓰지 않았다",
      "정적 예측은 인덱스를 탈 수 있다고 봤지만 실측 계획은 스캔을 골랐다. 통계·비용·조인 순서 때문이다.",
      "`ANALYZE` 로 통계를 만들고, 조건의 선택도를 확인하라.",
      "테이블이 작거나, 조건이 대부분의 행을 고르는 경우(스캔이 더 싸다).")
def _access_index_not_used(ctx: Context):
    for diff in ctx.diffs:
        entry = ctx.entry(diff["alias"])
        filtered = entry is not None and any(c.sargable and c.source == "where"
                                             for c in entry.constraints)
        if diff.get("agree") is False and filtered and diff.get("predicted") in ("index", "rowid") \
                and "scan" in str(diff.get("actual", "")):
            yield dict(table=diff["alias"],
                       message=f"{diff['alias']} — 예측은 인덱스, 실측은 스캔",
                       evidence=diff.get("note", ""))


@rule("access-skip-scan", "접근", "info",
      "앞 칸을 건너뛰고 인덱스를 썼다(skip-scan)",
      "통계(ANALYZE)로 앞 칸의 값이 몇 가지뿐임을 알면 SQLite 는 앞 칸을 건너뛰며 인덱스를 쓴다. "
      "계획에 `ANY` 가 보이는 것이 그 표시다.",
      "통계가 낡으면 이 경로가 사라진다. 필요하면 앞 칸 조건을 함께 주거나 인덱스 순서를 바꿔라.",
      "통계가 있고 앞 칸의 종류가 적을 때(예: 도시 10가지).")
def _access_skip_scan(ctx: Context):
    hits = [access for access in ctx.plan.accesses
            if any("ANY" in term.upper() for term in access.terms)]
    for access in hits:
        yield dict(table=access.table,
                   message=f"{access.table} — 앞 칸을 건너뛰며 인덱스를 쓴다(skip-scan)",
                   evidence=access.detail)


@rule("access-covering-index", "접근", "info",
      "읽는 컬럼이 전부 인덱스 안에 있다",
      "테이블 본문을 읽지 않고 인덱스만 읽는 '커버링' 접근이다. `SELECT *` 로 바꾸면 사라진다.",
      "필요한 컬럼만 골라라 — 그대로 두면 이점이 유지된다.",
      "항상 좋은 것은 아니다: 인덱스가 커지면 스캔할 페이지도 늘어난다.")
def _access_covering(ctx: Context):
    for alias, entry in ctx.entries():
        if not entry.covering:
            continue
        access = ctx.plan.primary(entry.table)
        if access is None or not access.covering:
            continue
        yield dict(table=alias, message=f"{alias} 는 인덱스만 읽는다(커버링)",
                   evidence=access.detail)


@rule("access-count-full-scan", "접근", "warn",
      "COUNT(*) 가 테이블을 끝까지 읽는다",
      "WHERE 가 없는 COUNT(*) 는 전체 행을 세야 한다. 큰 테이블에서는 따로 세어 두거나 근사치를 쓴다.",
      "조건을 붙이거나, 미리 센 값을 캐시하라. InnoDB 계열처럼 통계로 대신할 수도 있다.",
      "정확한 수가 필요하고 행이 적을 때.")
def _access_count_scan(ctx: Context):
    select = ctx.select
    if select is None or ctx.statement.kind != "select" or select.where is not None:
        return
    if len(select.columns) != 1:
        return
    expr = select.columns[0][0]
    if not (isinstance(expr, Q.Func) and expr.name.lower() == "count"):
        return
    for alias, entry in ctx.entries():
        table = ctx.table(alias)
        rows = _effective_rows(ctx, table) if table is not None else None
        if table is None or rows is None or rows < 1000:
            continue
        yield dict(table=alias, message=f"COUNT(*) — {_rows_label(ctx, table)}를 센다",
                   evidence=_first_access(ctx, alias))


@rule("access-multi-index-or", "접근", "info",
      "OR 를 인덱스 두 개로 나눠 훑었다",
      "양쪽 갈래가 모두 인덱스로 좁혀지면 SQLite 는 MULTI-INDEX OR 로 합친다.",
      "그대로 두어도 된다 — 한 갈래라도 인덱스가 없으면 전체 스캔이 된다.",
      "갈래가 많아지면 오히려 느려질 수 있다.")
def _access_multi_or(ctx: Context):
    if not ctx.plan.multi_index_or:
        return
    indexes = [a.index for a in ctx.plan.accesses if a.index]
    yield dict(table="", message="OR 를 인덱스로 나눠 훑는다(MULTI-INDEX OR)",
               evidence=f"인덱스: {', '.join(sorted(set(indexes)))}")


@rule("access-order-scan", "접근", "info",
      "정렬 때문에 인덱스를 앞에서부터 훑는다",
      "조건으로 좁히지 못해도 ORDER BY 순서가 인덱스와 같으면 temp 정렬을 피하려고 인덱스를 훑는다.",
      "정렬 컬럼에 조건도 함께 걸면 탐색으로 바뀐다.",
      "읽는 범위가 넓으면 스캔보다 느릴 수 있다.")
def _access_order_scan(ctx: Context):
    if ctx.select is None or not ctx.select.order_by:
        return
    for alias, entry in ctx.entries():
        if entry.access != "scan_index" or entry.covering:
            continue
        yield dict(table=alias, message=f"{alias} 는 정렬 순서로 인덱스를 훑는다",
                   evidence=_first_access(ctx, alias))


@rule("access-rowid-seek", "접근", "info",
      "rowid(INTEGER PRIMARY KEY)로 바로 찾았다",
      "INTEGER PRIMARY KEY 는 별도 인덱스 없이 rowid 로 찾는다.",
      "그대로 둔다.",
      "복합 키·WITHOUT ROWID 테이블에는 해당 없음.")
def _access_rowid(ctx: Context):
    for alias, entry in ctx.entries():
        if entry.access == "rowid":
            yield dict(table=alias, message=f"{alias} 는 rowid 로 한 행을 찾는다",
                       evidence=_first_access(ctx, alias))


@rule("access-unfiltered-table", "접근", "warn",
      "조건 없이 큰 테이블을 읽는다",
      "WHERE 가 없으면 인덱스도 쓸 일이 없다. 응답 크기와 시간이 테이블 크기를 따라간다.",
      "조건과 LIMIT 를 붙여라.",
      "전체 내보내기·집계처럼 정말 전부 필요할 때.")
def _access_unfiltered(ctx: Context):
    select = ctx.select
    if select is None or ctx.statement.kind != "select" or select.where is not None:
        return
    if len(ctx.prediction.tables) != 1:
        return
    if len(select.from_items) > 1 or any(item.joins or item.subquery for item in select.from_items):
        return
    if select.group_by:
        return
    for expr, _alias in select.columns:
        for node in Q.walk(expr):
            if isinstance(node, Q.Func) and node.name.lower() in (
                    "count", "sum", "avg", "min", "max", "total", "group_concat"):
                return
    alias, entry = next(iter(ctx.entries()))
    table = ctx.table(alias)
    rows = _effective_rows(ctx, table) if table is not None else None
    if table is None or rows is None or rows < 1000:
        return
    if select.limit is not None:
        return
    yield dict(table=alias, message=f"WHERE 없이 {alias}({_rows_label(ctx, table)})를 읽는다",
               evidence=_first_access(ctx, alias))


# --------------------------------------------------------------------------- 조건

@rule("pred-function-on-column", "조건", "block",
      "컬럼에 함수를 씌워 인덱스를 죽였다",
      "인덱스는 컬럼 값으로 정렬돼 있다. `date(col)`, `substr(col)`, `length(col)` 처럼 값을 바꾸면 인덱스로 찾을 수 없다.",
      "범위 조건으로 바꾸거나(예: `col >= '2024-01-01' AND col < '2024-02-01'`), 표현식 인덱스를 써라.",
      "표현식 인덱스가 그 함수와 똑같이 정의돼 있을 때.")
def _pred_function(ctx: Context):
    for entry in ctx.prediction.tables.values():
        for constraint in entry.constraints:
            wrapped = _wrapping(constraint.node)
            if wrapped and wrapped[0] == "func":
                yield dict(table=entry.alias,
                           message=f"`{wrapped[1]}()` 안의 컬럼은 인덱스를 못 쓴다",
                           evidence=f"조건 `{constraint.text}` · 실측: {_first_access(ctx, entry.alias)}")


@rule("pred-cast-column", "조건", "block",
      "CAST 한 컬럼은 인덱스를 못 쓴다",
      "`CAST(col AS TEXT)` 는 값을 비교 시점에 바꾼다. 인덱스의 정렬과 달라진다.",
      "같은 타입으로 비교하거나, 표현식 인덱스를 만들어라.",
      "인덱스도 CAST 식으로 만들어 둔 경우.")
def _pred_cast(ctx: Context):
    for entry in ctx.prediction.tables.values():
        for constraint in entry.constraints:
            wrapped = _wrapping(constraint.node)
            if wrapped and wrapped[0] == "cast":
                yield dict(table=entry.alias,
                           message=f"CAST(... AS {wrapped[1]}) 한 컬럼에 조건이 걸렸다",
                           evidence=f"조건 `{constraint.text}`")


@rule("pred-arithmetic-on-column", "조건", "block",
      "컬럼에 연산을 붙여 인덱스를 죽였다",
      "`col + 0`, `col * 2` 처럼 컬럼을 식으로 바꾸면 인덱스 순서와 무관해진다.",
      "연산을 값 쪽으로 옮겨라(`col = 5` 는 `col + 0 = 5` 와 같은 결과지만 인덱스를 탄다).",
      "표현식 인덱스가 같은 식으로 정의돼 있을 때.")
def _pred_arithmetic(ctx: Context):
    for entry in ctx.prediction.tables.values():
        for constraint in entry.constraints:
            wrapped = _wrapping(constraint.node)
            if wrapped and wrapped[0] == "arith":
                yield dict(table=entry.alias,
                           message=f"컬럼에 `{wrapped[1]}` 연산이 붙어 인덱스를 못 쓴다",
                           evidence=f"조건 `{constraint.text}`")


@rule("pred-leading-wildcard", "조건", "block",
      "앞이 열린 LIKE/GLOB 은 인덱스를 못 쓴다",
      "`%`·`_`(또는 `*`·`?`)로 시작하면 어디서 시작하는지 몰라 인덱스의 앞자리를 정할 수 없다.",
      "접두 검색으로 바꾸거나, 전문 검색(FTS5)을 써라.",
      "행이 적어 스캔이 싼 경우.")
def _pred_leading_wildcard(ctx: Context):
    for entry in ctx.prediction.tables.values():
        for constraint in entry.constraints:
            if constraint.kind in (PR.PREFIX_LIKE, PR.PREFIX_GLOB) and not constraint.sargable:
                if "선행" in constraint.reason:
                    yield dict(table=entry.alias,
                               message="패턴이 와일드카드로 시작해 인덱스를 못 쓴다",
                               evidence=f"`{constraint.text}`")


@rule("pred-like-case-insensitive", "조건", "warn",
      "LIKE 는 대소문자를 무시해서 BINARY 인덱스를 못 쓴다",
      "SQLite 의 LIKE 는 기본으로 ASCII 대소문자를 무시한다. 그래서 `LIKE 'Abc%'` 는 BINARY 인덱스로 범위를 잡을 수 없다. "
      "GLOB 은 대소문자를 구분하므로 인덱스를 탄다.",
      "대소문자를 구분해도 되면 `GLOB 'Abc*'` 로 바꾸고, 무시해야 하면 `COLLATE NOCASE` 인덱스를 만들어라.",
      "`PRAGMA case_sensitive_like=ON` 이거나, 컬럼/인덱스가 NOCASE 일 때.")
def _pred_like_case(ctx: Context):
    for entry in ctx.prediction.tables.values():
        table = ctx.table(entry.alias)
        if table is None:
            continue
        for constraint in entry.constraints:
            if constraint.kind != PR.PREFIX_LIKE or not constraint.sargable:
                continue
            column = table.column(constraint.column)
            if column is None:
                continue
            nocase = any(index.columns and index.columns[0].lower() == constraint.column.lower()
                         and index.collations and index.collations[0] == "NOCASE"
                         for index in table.indexes)
            if nocase:
                continue
            yield dict(table=entry.alias,
                       message=f"{entry.alias}.{constraint.column} LIKE 접두는 BINARY 인덱스로 못 좁힌다",
                       evidence=f"`{constraint.text}` · 실측: {_first_access(ctx, entry.alias)}")


@rule("pred-like-escape", "조건", "warn",
      "ESCAPE 가 붙으면 LIKE 최적화가 꺼진다",
      "`LIKE ... ESCAPE` 는 SQLite 가 인덱스 범위로 바꾸지 못한다.",
      "이스케이프가 필요 없는 패턴인지 확인하거나, GLOB 으로 바꿔라.",
      "정말 이스케이프가 필요하고 행이 적을 때.")
def _pred_like_escape(ctx: Context):
    for entry in ctx.prediction.tables.values():
        for constraint in entry.constraints:
            if constraint.kind == PR.PREFIX_LIKE and "ESCAPE" in constraint.reason:
                yield dict(table=entry.alias, message="LIKE ... ESCAPE 는 인덱스를 못 쓴다",
                           evidence=f"`{constraint.text}`")


@rule("pred-collate-mismatch", "조건", "warn",
      "COLLATE 가 인덱스와 다르다",
      "조건의 정렬 규칙이 인덱스의 정렬 규칙과 다르면 그 인덱스로 범위를 못 잡는다.",
      "인덱스를 같은 COLLATE 로 만들거나, 조건의 COLLATE 를 빼라.",
      "인덱스가 같은 COLLATE 로 정의돼 있을 때.")
def _pred_collate(ctx: Context):
    for entry in ctx.prediction.tables.values():
        table = ctx.table(entry.alias)
        if table is None:
            continue
        for constraint in entry.constraints:
            if not isinstance(constraint.node, Q.Collate):
                continue
            collation = constraint.node.collation
            index = _index_on(table, constraint.column)
            if index is None:
                continue
            index_collation = index.collations[0] if index.collations else "BINARY"
            if index_collation != collation:
                yield dict(table=entry.alias,
                           message=f"{constraint.column} 는 COLLATE {collation} 인데 인덱스는 {index_collation}",
                           evidence=f"`{constraint.text}`")


@rule("pred-not-equal", "조건", "warn",
      "`!=`·`<>` 는 인덱스로 좁히지 못한다",
      "'같지 않은 것'은 인덱스에서 연속된 구간이 아니다. SQLite 는 스캔한다.",
      "`<`/`>` 두 갈래로 나누거나, 값 목록(IN)으로 바꿔라.",
      "행이 적거나 결과가 대부분일 때.")
def _pred_not_equal(ctx: Context):
    for entry in ctx.prediction.tables.values():
        for constraint in entry.constraints:
            if constraint.kind in ("not_eq",) and not isinstance(constraint.node, Q.InList):
                yield dict(table=entry.alias, message="`!=` 조건은 인덱스를 못 쓴다",
                           evidence=f"`{constraint.text}`")


@rule("pred-not-in", "조건", "warn",
      "NOT IN 은 인덱스를 못 쓴다",
      "`NOT IN` 은 목록 밖 전체를 뜻한다. 인덱스의 연속 구간으로 바꿀 수 없다.",
      "`NOT EXISTS` 로 바꾸거나, 값 목록이 작으면 범위 조건으로 바꿔라.",
      "행이 적을 때.")
def _pred_not_in(ctx: Context):
    for entry in ctx.prediction.tables.values():
        for constraint in entry.constraints:
            if constraint.kind == "not_eq" and isinstance(constraint.node, Q.InList) \
                    and constraint.node.negated:
                yield dict(table=entry.alias, message="NOT IN 은 인덱스를 못 쓴다",
                           evidence=f"`{constraint.text}`")


@rule("pred-is-not-null", "조건", "info",
      "IS NOT NULL 은 인덱스로 좁히지 못한다",
      "NULL 이 아닌 값은 인덱스의 거의 전부일 수 있다. SQLite 는 스캔을 고른다.",
      "`IS NULL` 쪽을 먼저 세거나, 부분 인덱스(`WHERE col IS NOT NULL`)를 써라.",
      "NULL 이 거의 없어 스캔이 맞을 때.")
def _pred_is_not_null(ctx: Context):
    for entry in ctx.prediction.tables.values():
        for constraint in entry.constraints:
            if constraint.kind == "is_not_null":
                yield dict(table=entry.alias, message="IS NOT NULL 은 인덱스를 못 쓴다",
                           evidence=f"`{constraint.text}`")


@rule("pred-or-unindexed-branch", "조건", "block",
      "OR 의 한 갈래가 인덱스를 못 타서 전체가 스캔이 된다",
      "OR 는 모든 갈래가 각자 인덱스로 좁혀질 때만 MULTI-INDEX OR 로 처리된다. 하나라도 안 되면 전체 스캔.",
      "그 갈래의 컬럼에 인덱스를 만들거나, 쿼리를 UNION ALL 로 나눠라.",
      "양쪽 갈래 모두 인덱스가 있을 때.")
def _pred_or_unindexed(ctx: Context):
    for entry in ctx.prediction.tables.values():
        for note in entry.notes:
            if "OR 갈래" in note:
                yield dict(table=entry.alias, message="OR 갈래 중 하나가 인덱스를 못 타 전체 스캔이다",
                           evidence=note)


@rule("pred-in-list-large", "조건", "warn",
      "IN 목록이 너무 길다",
      "IN 목록은 인덱스를 타더라도 값마다 탐색한다. 수백 개면 파싱·탐색 비용이 커진다.",
      "임시 테이블·조인으로 바꾸거나, 범위 조건으로 바꿔라.",
      "목록이 수십 개 이하일 때.")
def _pred_in_large(ctx: Context):
    for entry in ctx.prediction.tables.values():
        for constraint in entry.constraints:
            node = constraint.node
            if isinstance(node, Q.InList) and len(node.items) >= 100:
                yield dict(table=entry.alias,
                           message=f"IN 목록이 {len(node.items)}개다",
                           evidence=f"`{constraint.text[:60]}…`")


@rule("pred-null-equality", "조건", "block",
      "`= NULL` 은 아무것도 찾지 못한다",
      "NULL 과의 비교는 참도 거짓도 아니다. `col = NULL` 은 항상 빈 결과다.",
      "`IS NULL` / `IS NOT NULL` 로 바꿔라.",
      "없다 — 의도한 것이라면 `IS NULL` 이 맞다.")
def _pred_null_equality(ctx: Context):
    select = ctx.select
    if select is None:
        return
    for node in Q.walk(select.where):
        if isinstance(node, Q.Binary) and node.op in ("=", "==", "!=", "<>"):
            for side in (node.left, node.right):
                if isinstance(side, Q.Literal) and side.kind == "null":
                    yield dict(table="", message=f"`{Q.expr_text(node)}` 는 NULL 과 비교한다",
                               evidence="NULL = NULL 도 참이 아니다")


@rule("pred-string-number", "조건", "warn",
      "TEXT 컬럼을 숫자와 비교했다",
      "TEXT 선호도 컬럼은 숫자를 글자로 바꿔 비교한다. `'005'` 는 숫자 5 와 같지 않다.",
      "컬럼에 맞는 타입으로 비교하거나, 저장 형식을 통일하라.",
      "값이 숫자로만 저장돼 있고 앞자리 0 이 없을 때.")
def _pred_string_number(ctx: Context):
    for entry in ctx.prediction.tables.values():
        table = ctx.table(entry.alias)
        if table is None:
            continue
        for constraint in entry.constraints:
            column = table.column(constraint.column)
            if column is None or column.affinity != "TEXT":
                continue
            if isinstance(constraint.value, (int, float)) and not isinstance(constraint.value, bool):
                yield dict(table=entry.alias,
                           message=f"TEXT 컬럼 {constraint.column} 를 숫자 {constraint.value} 와 비교한다",
                           evidence=f"`{constraint.text}` — SQLite 가 숫자를 글자로 바꿔 비교한다")


@rule("pred-number-string", "조건", "info",
      "숫자 컬럼을 문자열과 비교했다",
      "SQLite 는 컬럼 선호도에 맞춰 값을 바꿔 비교한다. 결과는 맞지만 인덱스·정렬에는 영향이 있을 수 있다.",
      "숫자는 숫자로 넘겨라(바인딩 파라미터도 타입을 지켜라).",
      "값이 확실히 숫자 문자열일 때.")
def _pred_number_string(ctx: Context):
    for entry in ctx.prediction.tables.values():
        table = ctx.table(entry.alias)
        if table is None:
            continue
        for constraint in entry.constraints:
            column = table.column(constraint.column)
            if column is None or column.affinity not in ("INTEGER", "REAL"):
                continue
            if isinstance(constraint.value, str):
                yield dict(table=entry.alias,
                           message=f"{column.affinity} 컬럼 {constraint.column} 를 문자열로 비교한다",
                           evidence=f"`{constraint.text}`")


@rule("pred-tautology", "조건", "info",
      "늘 참인 조건이 있다",
      "`1=1` 같은 조건은 계획에 영향을 주지 않는다. 동적 SQL 조립의 흔적일 뿐이다.",
      "그대로 두어도 되지만, 조건 조립을 정리하면 계획이 읽힌다.",
      "동적 WHERE 조립에서 흔히 쓴다.")
def _pred_tautology(ctx: Context):
    select = ctx.select
    if select is None:
        return
    for node in Q.walk(select.where):
        if isinstance(node, Q.Binary) and node.op in ("=", "=="):
            left, right = Q.literal_value(node.left), Q.literal_value(node.right)
            if left[0] and right[0] and left[1] == right[1]:
                yield dict(table="", message=f"늘 참인 조건 `{Q.expr_text(node)}`",
                           evidence="계획에 영향 없음")


@rule("pred-regexp", "조건", "block",
      "REGEXP 는 기본으로 없을 수 있다",
      "SQLite 는 REGEXP 함수를 기본 제공하지 않는다. 드라이버가 등록하지 않았으면 실행 오류다.",
      "`GLOB` 으로 바꾸거나, 애플리케이션에서 등록하라.",
      "드라이버가 REGEXP 를 등록해 둔 경우.")
def _pred_regexp(ctx: Context):
    select = ctx.select
    if select is None:
        return
    for node in Q.walk_select(select):
        if isinstance(node, Q.Like) and node.op == "REGEXP":
            yield dict(table="", message="REGEXP 조건이 있다", evidence=Q.expr_text(node))
        if isinstance(node, Q.Func) and node.name.lower() in ("regexp", "regexp_like"):
            yield dict(table="", message="REGEXP 함수를 쓴다", evidence=Q.expr_text(node))


@rule("pred-date-format", "조건", "warn",
      "날짜 문자열의 형식이 비교 대상과 다르다",
      "TEXT 날짜는 사전순으로 비교된다. `2024-1-5` 는 `2024-01-05` 와 다른 위치에 정렬된다.",
      "`YYYY-MM-DD` 처럼 자리수를 고정해 저장·비교하라.",
      "저장 형식이 이미 고정폭일 때.")
def _pred_date_format(ctx: Context):
    for entry in ctx.prediction.tables.values():
        table = ctx.table(entry.alias)
        if table is None:
            continue
        for constraint in entry.constraints:
            column = table.column(constraint.column)
            if column is None or column.affinity != "TEXT" or not _is_date_column(column):
                continue
            value = constraint.value
            if isinstance(value, str) and len(value) == 10 and value[4] == "-" and value[7] == "-":
                continue
            if isinstance(value, str) and len(value) >= 10 and ":" in value:
                continue
            if constraint.kind in (PR.EQ, PR.RANGE):
                yield dict(table=entry.alias,
                           message=f"날짜 컬럼 {constraint.column} 를 `{value}` 와 비교한다",
                           evidence=f"`{constraint.text}` — 자리수가 다르면 사전순 비교가 어긋난다")


@rule("pred-subquery-in", "조건", "info",
      "IN (SELECT …) 는 목록 서브쿼리로 한 번에 처리된다",
      "상관되지 않은 IN 서브쿼리는 LIST SUBQUERY 로 한 번 실행돼 임시 목록이 된다.",
      "그대로 둔다. 다만 목록이 크면 조인으로 바꾸는 편이 낫다.",
      "목록이 아주 클 때는 조인이 유리하다.")
def _pred_subquery_in(ctx: Context):
    select = ctx.select
    if select is None:
        return
    for node in Q.walk_select(select):
        if isinstance(node, Q.InSelect) and not node.negated:
            yield dict(table="", message="IN (SELECT …) — 목록 서브쿼리",
                       evidence=Q.expr_text(node))


@rule("pred-exists", "조건", "info",
      "EXISTS 상관 서브쿼리",
      "바깥 행마다 서브쿼리를 실행한다(계획에 CORRELATED 로 나온다). 안쪽 조인 키에 인덱스가 있어야 빠르다.",
      "안쪽 조인 키에 인덱스가 있는지 확인하라. 없으면 EXISTS 가 행 수만큼 스캔한다.",
      "안쪽 키에 인덱스가 있을 때.")
def _pred_exists(ctx: Context):
    select = ctx.select
    if select is None:
        return
    found = [node for node in Q.walk_select(select) if isinstance(node, Q.ExistsExpr)]
    if not found:
        return
    correlated = any(name == "CORRELATED SCALAR SUBQUERY" for name, _ in ctx.plan.subqueries)
    yield dict(table="", message="EXISTS 서브쿼리가 있다",
               evidence="계획: " + (", ".join(name for name, _ in ctx.plan.subqueries) or "서브쿼리 없음"))


@rule("pred-between", "조건", "info",
      "BETWEEN 은 범위 탐색으로 처리된다",
      "`BETWEEN a AND b` 는 인덱스 범위(>= a AND <= b)로 바뀐다.",
      "그대로 둔다.",
      "항상.")
def _pred_between(ctx: Context):
    select = ctx.select
    if select is None:
        return
    for node in Q.walk_select(select):
        if isinstance(node, Q.Between) and not node.negated:
            yield dict(table="", message=f"BETWEEN 범위 — `{Q.expr_text(node)}`",
                       evidence="범위 탐색으로 처리된다")


@rule("pred-is-null-index", "조건", "info",
      "IS NULL 은 인덱스로 찾을 수 있다",
      "NULL 은 인덱스에 함께 저장된다. `col IS NULL` 은 등식처럼 좁혀진다.",
      "그대로 둔다. NULL 이 많다면 부분 인덱스도 고려할 수 있다.",
      "항상.")
def _pred_is_null(ctx: Context):
    for entry in ctx.prediction.tables.values():
        if any(c.kind == "isnull" for c in entry.constraints):
            yield dict(table=entry.alias, message="IS NULL 조건은 인덱스로 좁힌다",
                       evidence=_first_access(ctx, entry.alias))


# --------------------------------------------------------------------------- 정렬

@rule("sort-temp-btree", "정렬", "warn",
      "정렬에 temp B-tree 를 쓴다",
      "인덱스 순서와 ORDER BY 가 맞지 않으면 결과를 모아 정렬한다. 행이 많을수록 메모리·시간이 든다.",
      "ORDER BY 컬럼 순서대로 인덱스를 만들거나, 정렬 컬럼에 조건을 걸어 인덱스를 타게 하라.",
      "정렬 대상이 적거나 LIMIT 이 작을 때.")
def _sort_temp(ctx: Context):
    if not (_plan_or_prediction_temp(ctx, "ORDER BY") or ctx.prediction.temp_sort):
        return
    detail = "; ".join(ctx.prediction.temp_detail) or "실측: USE TEMP B-TREE FOR ORDER BY"
    yield dict(table="", message="ORDER BY 에 temp B-tree 가 붙는다", evidence=detail)


@rule("sort-mixed-direction", "정렬", "warn",
      "ASC/DESC 가 섞여 마지막 항만 따로 정렬한다",
      "인덱스는 한 방향으로만 읽을 수 있다. 방향이 섞이면 마지막 항부터 temp 정렬이 붙는다.",
      "방향을 통일하거나, 방향이 같은 컬럼끼리 인덱스를 나눠라.",
      "정렬 대상이 적을 때.")
def _sort_mixed(ctx: Context):
    if not _plan_or_prediction_temp(ctx, "LAST TERM"):
        return
    yield dict(table="", message="ORDER BY 방향이 섞여 마지막 항을 따로 정렬한다",
               evidence="실측: USE TEMP B-TREE FOR LAST TERM OF ORDER BY")


@rule("sort-expression", "정렬", "warn",
      "ORDER BY 가 식이다",
      "식으로 정렬하면 인덱스 순서를 쓸 수 없고, 행마다 식을 계산한다.",
      "식을 컬럼으로 바꾸거나, 표현식 인덱스를 만들어라.",
      "정렬 대상이 적을 때.")
def _sort_expression(ctx: Context):
    select = ctx.select
    if select is None:
        return
    for term in select.order_by:
        if not isinstance(term.expr, (Q.Column,)) and not isinstance(term.expr, Q.Literal):
            yield dict(table="", message=f"ORDER BY 식 `{Q.expr_text(term.expr)}`",
                       evidence="인덱스 순서를 쓸 수 없다")


@rule("sort-limit-without-order", "정렬", "warn",
      "LIMIT 만 있고 ORDER BY 가 없다",
      "어떤 행이 잘릴지 보장되지 않는다. 실행할 때마다 결과가 달라질 수 있다.",
      "ORDER BY 를 붙여라.",
      "순서가 상관없는 표본 추출일 때.")
def _sort_limit_no_order(ctx: Context):
    select = ctx.select
    if select is None or select.limit is None or select.order_by:
        return
    yield dict(table="", message="LIMIT 만 있고 ORDER BY 가 없다 — 잘릴 행이 정해지지 않는다",
               evidence="같은 쿼리도 다른 행을 돌려줄 수 있다")


@rule("sort-random", "정렬", "warn",
      "ORDER BY RANDOM() 은 전체를 정렬한다",
      "모든 행에 난수를 붙여 정렬한다. 큰 테이블에서는 매우 느리다.",
      "무작위 표본이 필요하면 rowid 범위로 뽑아라(`WHERE rowid >= abs(random()) % (SELECT max(rowid) …)`).",
      "행이 아주 적을 때.")
def _sort_random(ctx: Context):
    select = ctx.select
    if select is None:
        return
    for term in select.order_by:
        for node in Q.walk(term.expr):
            if isinstance(node, Q.Func) and node.name.lower() in ("random", "randomblob"):
                yield dict(table="", message="ORDER BY RANDOM()", evidence="전체 행에 난수를 붙여 정렬한다")


@rule("sort-deep-offset", "정렬", "warn",
      "OFFSET 이 깊다",
      "OFFSET 은 앞의 행을 버리면서 읽는다. 10만 건을 건너뛰면 10만 건을 읽는다.",
      "키 기반 페이지네이션(`WHERE id > 마지막id ORDER BY id LIMIT n`)으로 바꿔라.",
      "깊은 페이지를 실제로 열지 않을 때.")
def _sort_deep_offset(ctx: Context):
    select = ctx.select
    if select is None or select.offset is None:
        return
    literal, value = Q.literal_value(select.offset)
    if literal and isinstance(value, int) and value >= 1000:
        yield dict(table="", message=f"OFFSET {value:,} — 앞의 행을 버리면서 읽는다",
                   evidence="키 기반 페이지네이션을 고려")


@rule("sort-null-first", "정렬", "info",
      "ASC 정렬에서 NULL 이 먼저 온다",
      "SQLite 는 NULL 을 가장 작은 값으로 본다. 첫 페이지가 NULL 로 채워질 수 있다.",
      "`ORDER BY col IS NULL, col` 또는 `NULLS LAST` 를 써라.",
      "NULL 이 없는 컬럼일 때.")
def _sort_null_first(ctx: Context):
    select = ctx.select
    if select is None:
        return
    for term in select.order_by:
        if isinstance(term.expr, Q.Column) and not term.desc:
            table = None
            for entry in ctx.prediction.tables.values():
                candidate = ctx.table(entry.alias)
                if candidate and candidate.column(term.expr.name):
                    table = candidate
                    break
            if table is None:
                continue
            column = table.column(term.expr.name)
            if column is not None and not column.notnull and not column.pk:
                yield dict(table=table.name,
                           message=f"{term.expr.name} ASC — NULL 이 먼저 온다",
                           evidence="NULL 은 가장 작은 값으로 정렬된다")


@rule("sort-temp-group", "정렬", "warn",
      "GROUP BY 에 temp B-tree 를 쓴다",
      "묶는 컬럼 순서가 인덱스와 다르면 결과를 모아 묶는다.",
      "GROUP BY 컬럼 순서대로 인덱스를 만들어라.",
      "묶는 그룹이 적을 때.")
def _sort_temp_group(ctx: Context):
    if not (_plan_or_prediction_temp(ctx, "GROUP BY") or ctx.prediction.temp_group):
        return
    yield dict(table="", message="GROUP BY 에 temp B-tree 가 붙는다",
               evidence="실측: USE TEMP B-TREE FOR GROUP BY")


@rule("sort-temp-distinct", "정렬", "warn",
      "DISTINCT 에 temp B-tree 를 쓴다",
      "중복 제거를 인덱스로 못 하면 결과를 모아 정렬한다.",
      "DISTINCT 컬럼이 인덱스 앞자리와 같게 만들어라.",
      "결과가 적을 때.")
def _sort_temp_distinct(ctx: Context):
    if not _plan_or_prediction_temp(ctx, "DISTINCT"):
        return
    yield dict(table="", message="DISTINCT 에 temp B-tree 가 붙는다",
               evidence="실측: USE TEMP B-TREE FOR DISTINCT")


@rule("sort-no-limit", "정렬", "info",
      "정렬하는데 LIMIT 이 없다",
      "정렬 결과를 전부 돌려준다. 앱이 첫 페이지만 필요하다면 LIMIT 을 붙여라.",
      "LIMIT 을 붙이면 정렬 비용과 전송량이 함께 줄어든다.",
      "전부 필요할 때.")
def _sort_no_limit(ctx: Context):
    select = ctx.select
    if select is None or not select.order_by or select.limit is not None:
        return
    for alias, entry in ctx.entries():
        table = ctx.table(alias)
        rows = _effective_rows(ctx, table) if table is not None else None
        if table is not None and rows is not None and rows >= 1000:
            yield dict(table=alias, message="ORDER BY 하는데 LIMIT 이 없다",
                       evidence=_rows_label(ctx, table))


# --------------------------------------------------------------------------- 조인

@rule("join-comma", "조인", "info",
      "쉼표 조인을 썼다",
      "`FROM a, b WHERE a.id = b.id` 는 오래된 조인 표기다. 조건을 빠뜨리면 곱집합이 된다.",
      "`JOIN ... ON` 으로 바꿔라.",
      "가독성만 문제이고 조건이 맞을 때.")
def _join_comma(ctx: Context):
    select = ctx.select
    if select is None or len(select.from_items) < 2:
        return
    yield dict(table="", message=f"쉼표로 {len(select.from_items)}개 테이블을 붙였다",
               evidence="JOIN ... ON 표기를 권한다")


@rule("join-left-filter", "조인", "block",
      "LEFT JOIN 오른쪽에 WHERE 조건을 걸었다",
      "WHERE 는 조인 뒤에 적용된다. 오른쪽 컬럼에 조건을 걸면 일치하지 않는 행이 걸러져 INNER JOIN 이 된다.",
      "조건을 ON 절로 옮기거나, INNER JOIN 을 써라.",
      "정말 INNER JOIN 을 원했을 때.")
def _join_left_filter(ctx: Context):
    select = ctx.select
    if select is None or select.where is None:
        return
    for item in select.from_items:
        for join in item.joins:
            if join.join_type != "left":
                continue
            right = join.alias or join.table
            if not right:
                continue
            for node in Q.walk(select.where):
                if isinstance(node, Q.Column) and node.table and node.table.lower() == right.lower():
                    yield dict(table=right,
                               message=f"LEFT JOIN {right} 에 WHERE 조건이 걸렸다 — INNER 가 된다",
                               evidence=f"WHERE `{Q.expr_text(select.where)}`")
                    break


@rule("join-inequality", "조인", "warn",
      "부등호로 조인했다",
      "`a.x < b.y` 같은 조인은 인덱스 범위로 바뀌지 않는다. 중첩 루프로 모든 짝을 본다.",
      "등식 키를 찾거나, 범위 조인임을 감수하고 행 수를 줄여라.",
      "양쪽이 아주 작을 때.")
def _join_inequality(ctx: Context):
    for entry in ctx.prediction.tables.values():
        for constraint in entry.constraints:
            if constraint.source == "join" and constraint.kind == "not_eq":
                yield dict(table=entry.alias, message="부등호 조인 조건",
                           evidence=f"`{constraint.text}`")


@rule("join-function-key", "조인", "block",
      "조인 키에 함수를 씌웠다",
      "`ON lower(a.email) = lower(b.email)` 은 양쪽 인덱스를 모두 못 쓴다.",
      "정규화된 값을 따로 저장하거나, 표현식 인덱스를 만들어라.",
      "양쪽 다 표현식 인덱스가 있을 때.")
def _join_function_key(ctx: Context):
    for entry in ctx.prediction.tables.values():
        for constraint in entry.constraints:
            if constraint.source != "join":
                continue
            wrapped = _wrapping(constraint.node)
            if wrapped:
                yield dict(table=entry.alias,
                           message=f"조인 키를 `{wrapped[1]}` 로 감쌌다",
                           evidence=f"`{constraint.text}`")


@rule("join-using-no-index", "조인", "warn",
      "USING 컬럼에 인덱스가 없다",
      "USING 은 양쪽 컬럼을 등식으로 잇는다. 안쪽에 인덱스가 없으면 행마다 스캔한다.",
      "USING 컬럼에 인덱스를 만들어라.",
      "안쪽 테이블이 아주 작을 때.")
def _join_using_no_index(ctx: Context):
    for entry in ctx.prediction.tables.values():
        table = ctx.table(entry.alias)
        if table is None:
            continue
        for constraint in entry.constraints:
            if constraint.source == "using" and _index_on(table, constraint.column) is None:
                yield dict(table=entry.alias,
                           message=f"USING({constraint.column}) 인데 인덱스가 없다",
                           evidence=_rows_label(ctx, table))


@rule("join-correlated-subquery", "조인", "warn",
      "상관 서브쿼리가 행마다 실행된다",
      "바깥 행마다 안쪽을 다시 계산한다. 안쪽 조인 키의 인덱스가 없으면 행 수만큼 스캔한다.",
      "조인으로 바꾸거나, 안쪽 키에 인덱스를 만들어라.",
      "바깥 행이 적을 때.")
def _join_correlated(ctx: Context):
    names = [name for name, _ in ctx.plan.subqueries]
    if "CORRELATED SCALAR SUBQUERY" in names or "CORRELATED LIST SUBQUERY" in names:
        yield dict(table="", message="상관 서브쿼리 — 바깥 행마다 실행된다",
                   evidence="실측: " + ", ".join(names))


@rule("join-many-tables", "조인", "info",
      "테이블을 다섯 개 이상 붙였다",
      "조인 순서의 경우의 수가 커지고, 조건 하나가 빠지면 곱집합이 된다.",
      "조인 순서를 확인하고, 중간 결과를 줄이는 조건을 먼저 걸어라.",
      "정말 필요한 조인일 때.")
def _join_many(ctx: Context):
    if len(ctx.prediction.tables) >= 5:
        yield dict(table="", message=f"테이블 {len(ctx.prediction.tables)}개 조인",
                   evidence=", ".join(ctx.prediction.tables))


@rule("join-outer-table", "조인", "info",
      "계획이 고른 바깥 테이블",
      "SQLite 는 통계와 비용으로 조인 순서를 정한다. 첫 접근이 바깥 루프다.",
      "바깥이 예상과 다르면 `ANALYZE` 로 통계를 갱신하거나 인덱스로 유도하라.",
      "항상.")
def _join_outer(ctx: Context):
    if len(ctx.prediction.tables) < 2:
        return
    accesses = [a for a in ctx.plan.accesses if not a.subquery]
    if len(accesses) < 2:
        return
    first = accesses[0]
    yield dict(table=first.table, message=f"바깥 루프: {first.table}",
               evidence=" → ".join(f"{a.table}({a.kind})" for a in accesses[:4]))


# --------------------------------------------------------------------------- 타입

@rule("type-real-equality", "타입", "warn",
      "REAL 을 등식으로 비교했다",
      "부동소수는 저장·계산에서 미세하게 달라진다. `0.1 + 0.2 = 0.3` 은 거짓이다.",
      "범위(± 허용오차)로 비교하거나, 정수 스케일로 저장하라.",
      "값이 정확히 표현되는 소수일 때.")
def _type_real_equality(ctx: Context):
    for entry in ctx.prediction.tables.values():
        table = ctx.table(entry.alias)
        if table is None:
            continue
        for constraint in entry.constraints:
            column = table.column(constraint.column)
            if column is None or column.affinity != "REAL":
                continue
            if constraint.kind == PR.EQ and isinstance(constraint.value, float):
                yield dict(table=entry.alias,
                           message=f"REAL 컬럼 {constraint.column} = {constraint.value}",
                           evidence="부동소수 등식은 어긋날 수 있다")


@rule("type-leading-zero", "타입", "warn",
      "앞자리 0 이 있는 코드를 비교한다",
      "`'005'` 는 TEXT 로 저장돼 있으면 숫자 5 와 다르다. 우편번호·사번에서 자주 어긋난다.",
      "TEXT 로 저장했다면 문자열로만 비교하고, 인덱스도 TEXT 로 만들어라.",
      "값이 숫자로 저장돼 있을 때.")
def _type_leading_zero(ctx: Context):
    for entry in ctx.prediction.tables.values():
        table = ctx.table(entry.alias)
        if table is None:
            continue
        for constraint in entry.constraints:
            column = table.column(constraint.column)
            if column is None or column.affinity != "TEXT":
                continue
            value = constraint.value
            if isinstance(value, str) and len(value) > 1 and value[0] == "0" and value.isdigit():
                yield dict(table=entry.alias,
                           message=f"{constraint.column} = '{value}' — 앞자리 0 이 있는 코드",
                           evidence="숫자로 비교하면 '005' 와 5 가 어긋난다")


@rule("type-date-text", "타입", "info",
      "날짜를 TEXT 로 저장했다",
      "TEXT 날짜는 사전순 비교로 동작한다. 형식이 고정폭이면 범위 조건과 인덱스가 잘 맞는다.",
      "`YYYY-MM-DD HH:MM:SS` 처럼 고정폭으로 저장하라. 필요하면 Unix epoch 정수도 좋다.",
      "형식이 고정폭일 때.")
def _type_date_text(ctx: Context):
    for alias, entry in ctx.entries():
        table = ctx.table(alias)
        if table is None:
            continue
        for constraint in entry.constraints:
            column = table.column(constraint.column)
            if column is not None and column.affinity == "TEXT" and _is_date_column(column):
                yield dict(table=alias, message=f"{constraint.column} 는 TEXT 날짜다",
                           evidence="사전순 비교 — 형식이 고정폭이어야 한다")
                break


@rule("type-boolean-index", "타입", "info",
      "0/1 컬럼에 인덱스를 만들었다",
      "값이 두 가지면 인덱스로 절반을 고르는 셈이라 테이블 스캔보다 나을 게 없다.",
      "다른 컬럼과 묶은 복합 인덱스로 바꿔라.",
      "복합 인덱스의 뒤 칸일 때.")
def _type_boolean_index(ctx: Context):
    for alias, entry in ctx.entries():
        table = ctx.table(alias)
        if table is None:
            continue
        for index in table.indexes:
            if len(index.columns) != 1:
                continue
            column = table.column(index.columns[0])
            if column is None:
                continue
            name = column.name.lower()
            if column.type.upper().startswith("BOOL") or name.startswith(("is_", "has_")) \
                    or name in ("flag", "active", "enabled", "deleted"):
                yield dict(table=alias, message=f"0/1 성격 컬럼 {column.name} 에 단일 인덱스",
                           evidence=f"인덱스 {index.name}")


# --------------------------------------------------------------------------- 인덱스

@rule("idx-duplicate", "인덱스", "warn",
      "같은 컬럼으로 인덱스가 두 개다",
      "쓰기마다 두 인덱스를 갱신한다. 읽기에 이점이 없다.",
      "하나를 지워라.",
      "UNIQUE 와 일반 인덱스를 의도적으로 나눈 경우(보통은 불필요).")
def _idx_duplicate(ctx: Context):
    seen: dict[tuple, Index] = {}
    for alias, entry in ctx.entries():
        table = ctx.table(alias)
        if table is None:
            continue
        for index in table.indexes:
            key = (table.name.lower(), tuple(c.lower() for c in index.columns),
                   tuple(index.collations))
            if key in seen:
                yield dict(table=alias,
                           message=f"{index.name} 와 {seen[key].name} 가 같은 컬럼이다",
                           evidence=", ".join(index.columns))
            else:
                seen[key] = index


@rule("idx-redundant-prefix", "인덱스", "warn",
      "다른 인덱스의 앞부분과 같은 인덱스다",
      "`(a, b)` 인덱스가 있으면 `(a)` 인덱스는 같은 탐색을 한다. 쓰기 비용만 늘어난다.",
      "앞자리만 있는 인덱스를 지워라.",
      "UNIQUE 제약을 유지해야 할 때.")
def _idx_redundant(ctx: Context):
    for alias, entry in ctx.entries():
        table = ctx.table(alias)
        if table is None:
            continue
        for index in table.indexes:
            for other in table.indexes:
                if index is other or len(index.columns) >= len(other.columns):
                    continue
                if [c.lower() for c in other.columns[:len(index.columns)]] == \
                        [c.lower() for c in index.columns] and not index.unique:
                    yield dict(table=alias,
                               message=f"{index.name}({', '.join(index.columns)}) 는 {other.name} 의 앞자리",
                               evidence="쓰기 비용만 늘어난다")


@rule("idx-no-stats", "인덱스", "info",
      "통계가 없다(ANALYZE 안 함)",
      "통계가 없으면 SQLite 는 기본 가정으로 비용을 계산한다. 조인 순서·인덱스 선택이 최적이 아닐 수 있다.",
      "`ANALYZE` 를 한 번 돌려 `sqlite_stat1` 을 만들어라.",
      "데이터가 자주 바뀌어 통계가 금방 낡을 때는 주기적으로 돌려라.")
def _idx_no_stats(ctx: Context):
    if ctx.catalog.has_stats or not ctx.options.get("first_query"):
        return
    if not ctx.catalog.tables:
        return
    yield dict(table="", message="sqlite_stat1 이 없다 — 계획이 기본 가정으로 계산된다",
               evidence=f"테이블 {len(ctx.catalog.tables)}개 · `ANALYZE` 한 번")


@rule("idx-too-many", "인덱스", "info",
      "한 테이블에 인덱스가 많다",
      "인덱스마다 INSERT·UPDATE 비용과 저장 공간이 든다.",
      "정말 쓰이는 인덱스만 남겨라.",
      "쓰기보다 읽기가 압도적으로 많을 때.")
def _idx_too_many(ctx: Context):
    for alias, entry in ctx.entries():
        table = ctx.table(alias)
        if table is None or len(table.indexes) < 5:
            continue
        yield dict(table=alias, message=f"{alias} 에 인덱스 {len(table.indexes)}개",
                   evidence=", ".join(i.name for i in table.indexes))


@rule("idx-partial", "인덱스", "info",
      "부분 인덱스가 있다",
      "부분 인덱스는 WHERE 조건이 쿼리에 그대로 있을 때만 쓰인다.",
      "쿼리 조건이 부분 인덱스의 WHERE 와 맞는지 확인하라.",
      "조건이 맞을 때(작고 빠르다).")
def _idx_partial(ctx: Context):
    for alias, entry in ctx.entries():
        table = ctx.table(alias)
        if table is None:
            continue
        for index in table.indexes:
            if index.partial:
                yield dict(table=alias, message=f"부분 인덱스 {index.name}",
                           evidence=index.sql[:80])


@rule("idx-expression", "인덱스", "info",
      "표현식 인덱스가 있다",
      "표현식 인덱스는 쿼리의 식이 **글자까지 같아야** 쓰인다.",
      "쿼리의 식을 인덱스 정의와 똑같이 맞춰라.",
      "식이 같을 때.")
def _idx_expression(ctx: Context):
    for alias, entry in ctx.entries():
        table = ctx.table(alias)
        if table is None:
            continue
        for index in table.indexes:
            if any(column.startswith("<expr:") for column in index.columns):
                yield dict(table=alias, message=f"표현식 인덱스 {index.name}",
                           evidence=index.sql[:80])


# --------------------------------------------------------------------------- 문장

@rule("stmt-select-star", "문장", "info",
      "SELECT * 로 전부 읽는다",
      "필요 없는 컬럼까지 읽고, 커버링 인덱스를 못 쓰게 만든다.",
      "필요한 컬럼만 적어라.",
      "정말 모든 컬럼이 필요할 때.")
def _stmt_select_star(ctx: Context):
    select = ctx.select
    if select is None:
        return
    for expr, _alias in select.columns:
        if isinstance(expr, Q.Star):
            yield dict(table="", message="SELECT *", evidence="커버링 인덱스를 못 쓴다")


@rule("stmt-mutation", "문장", "block",
      "읽기 전용 게이트에 쓰기 문장이 있다",
      "이 게이트는 계획을 읽기만 한다. 실행하면 데이터가 바뀌는 문장은 따로 다뤄야 한다.",
      "쓰기 문장은 마이그레이션 도구에서 실행하고, 여기서는 SELECT 만 검사하라.",
      "없다 — 쓰기 문장은 이 게이트의 범위 밖이다.")
def _stmt_mutation(ctx: Context):
    if ctx.statement.kind in ("insert", "update", "delete"):
        yield dict(table=", ".join(ctx.statement.tables),
                   message=f"{ctx.statement.verb} 문장 — 이 게이트는 실행하지 않는다",
                   evidence=_sql_preview(ctx))


@rule("stmt-no-where", "문장", "block",
      "WHERE 없는 UPDATE/DELETE",
      "조건이 없으면 테이블 전체가 바뀐다. 되돌릴 수 없다.",
      "WHERE 를 붙이고, 먼저 같은 조건의 SELECT 로 행 수를 확인하라.",
      "정말 전체를 바꾸려는 경우(백업 후).")
def _stmt_no_where(ctx: Context):
    if ctx.statement.kind not in ("update", "delete"):
        return
    if ctx.statement.select is not None and ctx.statement.select.where is not None:
        return
    yield dict(table=", ".join(ctx.statement.tables),
               message=f"WHERE 없는 {ctx.statement.verb}",
               evidence=_sql_preview(ctx))


@rule("stmt-union", "문장", "warn",
      "UNION 은 중복을 제거한다",
      "중복 제거를 위해 정렬·비교가 붙는다. 중복이 없다면 UNION ALL 이 훨씬 싸다.",
      "`UNION ALL` 로 바꿔라.",
      "중복 제거가 목적일 때.")
def _stmt_union(ctx: Context):
    select = ctx.select
    if select is None:
        return
    for op, _other in select.compounds:
        if op == "UNION":
            yield dict(table="", message="UNION — 중복 제거 비용", evidence="UNION ALL 을 고려")


@rule("stmt-ddl", "문장", "info",
      "DDL 문장이 섞여 있다",
      "인덱스·테이블 정의는 쿼리 파일과 분리해 두면 게이트가 계획만 본다.",
      "`indexes.sql` 로 옮겨 계획에 반영되게 하라.",
      "의도한 DDL 일 때.")
def _stmt_ddl(ctx: Context):
    if ctx.statement.kind != "other":
        return
    verb = ctx.statement.verb.upper()
    if verb in ("CREATE", "DROP", "ALTER", "ATTACH", "DETACH", "VACUUM", "ANALYZE",
                "BEGIN", "COMMIT", "ROLLBACK"):
        yield dict(table="", message=f"{verb} 문장", evidence=_sql_preview(ctx))


@rule("stmt-pragma", "문장", "info",
      "PRAGMA 가 있다",
      "PRAGMA 는 연결 설정을 바꾼다. 계획에 영향을 주는 것(case_sensitive_like 등)도 있다.",
      "계획에 영향을 주는 PRAGMA 는 측정 조건으로 명시하라.",
      "읽기 전용 PRAGMA 일 때.")
def _stmt_pragma(ctx: Context):
    if ctx.statement.verb.upper() == "PRAGMA":
        yield dict(table="", message="PRAGMA 문장", evidence=_sql_preview(ctx))


@rule("stmt-unbounded", "문장", "info",
      "LIMIT 없이 큰 테이블을 읽는다",
      "앱이 전부를 필요로 하지 않는다면 전송량이 낭비된다.",
      "LIMIT 을 붙여라.",
      "전체가 필요할 때.")
def _stmt_unbounded(ctx: Context):
    select = ctx.select
    if select is None or select.limit is not None:
        return
    for alias, entry in ctx.entries():
        table = ctx.table(alias)
        rows = _effective_rows(ctx, table) if table is not None else None
        if table is not None and rows is not None and rows >= 1000:
            yield dict(table=alias, message="LIMIT 없이 큰 테이블을 읽는다",
                       evidence=_rows_label(ctx, table))
            return


@rule("stmt-parse-error", "문장", "warn",
      "해석하지 못한 SQL 이다",
      "이 도구는 모든 SQL 을 읽지 않는다. 읽지 못한 문장은 '문제 없음'이 아니라 '모름'이다.",
      "지원하는 형태로 나누거나, `EXPLAIN QUERY PLAN` 만 따로 확인하라.",
      "문장이 이 도구의 범위 밖일 때.")
def _stmt_parse_error(ctx: Context):
    if ctx.error:
        yield dict(table="", message="SQL 을 해석하지 못했다", evidence=ctx.error)


@rule("stmt-plan-error", "문장", "block",
      "계획을 얻지 못했다",
      "SQLite 가 문장의 계획을 만들지 못했다. 테이블·컬럼 이름이나 문법이 맞지 않는다.",
      "이름·문법을 확인하라. 이 상태로는 실행도 되지 않는다.",
      "없다.")
def _stmt_plan_error(ctx: Context):
    if ctx.plan.error and not ctx.error:
        yield dict(table="", message="SQLite 가 계획을 만들지 못했다", evidence=ctx.plan.error)


@rule("stmt-cte", "문장", "info",
      "CTE(WITH)를 썼다",
      "CTE 는 인라인 뷰처럼 계획에 펼쳐진다. MATERIALIZED 힌트로 고정할 수도 있다.",
      "CTE 안쪽에도 같은 규칙이 적용되는지 확인하라.",
      "항상.")
def _stmt_cte(ctx: Context):
    select = ctx.select
    if select is None or not select.ctes:
        return
    yield dict(table="", message=f"CTE {len(select.ctes)}개: {', '.join(select.ctes)}",
               evidence="계획에 펼쳐진다")


@rule("stmt-nondeterministic", "문장", "info",
      "조건에 난수·현재 시각이 있다",
      "같은 쿼리가 실행 시점마다 다른 계획·결과를 낼 수 있다. 재현이 어렵다.",
      "값을 파라미터로 넘겨 재현 가능하게 하라.",
      "의도한 경우(무작위·현재 시각).")
def _stmt_nondeterministic(ctx: Context):
    select = ctx.select
    if select is None:
        return
    for node in Q.walk_select(select):
        if isinstance(node, Q.Func) and node.name.lower() in ("random", "randomblob"):
            yield dict(table="", message=f"{node.name}() 가 쿼리에 있다",
                       evidence="실행마다 결과가 달라진다")
