"""정적 예측 — 인덱스가 있으면 SQLite 가 **탈 것인가**.

규칙 엔진은 여기서 나온 예측과 `plan.py` 의 실측을 나란히 놓는다. 예측이 틀리면 틀렸다고
적는 것이 이 도구의 태도다(README 의 '예측 vs 실측' 표). 예측은 '비용'이 아니라 '접근
경로'만 말한다 — 행이 몇 개인지는 통계가 없으면 모른다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from . import query as Q
from .catalog import Catalog, Index, Table
from .plan import Plan

EQ, RANGE, IN, ISNULL, PREFIX_GLOB, PREFIX_LIKE = "eq", "range", "in", "isnull", "glob", "like"
NOT_SARGABLE = {"not_eq", "is_not_null", "opaque"}


@dataclass
class Constraint:
    alias: str
    column: str
    kind: str                 # eq | range | in | isnull | glob | like | not_eq | is_not_null | opaque
    sargable: bool
    text: str = ""
    reason: str = ""          # 못 쓰는 이유
    value: Any = None
    source: str = "where"     # where | join | using
    branch: int | None = None  # OR 갈래 번호
    node: Any = None           # 조건의 왼쪽(컬럼 쪽) 식 — 감싼 함수·CAST 를 보려고

    def key(self) -> tuple:
        return (self.alias.lower(), self.column.lower(), self.kind)


@dataclass
class TablePrediction:
    alias: str
    table: str
    access: str = "scan"          # rowid | index | scan_index | scan | unknown
    index: str | None = None
    terms: list[str] = field(default_factory=list)
    covering: bool = False
    sort_ok: bool | None = None
    sort_detail: str = ""
    temp_sort: bool = False
    temp_group: bool = False
    constraints: list[Constraint] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def coarse(self) -> str:
        if self.access in ("rowid", "index"):
            return "seek"
        return self.access


@dataclass
class Prediction:
    tables: dict[str, TablePrediction] = field(default_factory=dict)
    temp_sort: bool = False
    temp_group: bool = False
    temp_detail: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    parsed: bool = True

    def get(self, alias: str) -> TablePrediction | None:
        for key, value in self.tables.items():
            if key.lower() == alias.lower():
                return value
        return None

    def summary(self) -> dict[str, Any]:
        return {alias: {"access": p.access, "index": p.index, "terms": p.terms,
                        "covering": p.covering, "temp_sort": p.temp_sort,
                        "temp_group": p.temp_group}
                for alias, p in self.tables.items()}


# --------------------------------------------------------------------------- 별칭

def alias_map(select: Q.Select) -> dict[str, tuple[str, str]]:
    """이름(테이블·별칭) → (테이블, 별칭)."""
    mapping: dict[str, tuple[str, str]] = {}
    for item in select.from_items:
        alias = item.alias or item.table or "<subquery>"
        for name in filter(None, [item.table, item.alias]):
            mapping[name.lower()] = (item.table or "<subquery>", alias)
        for join in item.joins:
            join_alias = join.alias or join.table or "<subquery>"
            for name in filter(None, [join.table, join.alias]):
                mapping[name.lower()] = (join.table or "<subquery>", join_alias)
    return mapping


def resolve(column: Q.Column, mapping: dict[str, tuple[str, str]],
            default_alias: str | None = None) -> str | None:
    if column.table:
        found = mapping.get(column.table.lower())
        if found:
            return found[1]
        return column.table
    if default_alias:
        return default_alias
    if len(mapping) == 1:
        return next(iter(mapping.values()))[1]
    return None


def _alias_of(item: Q.FromItem) -> str:
    return item.alias or item.table or "<subquery>"


# --------------------------------------------------------------------------- 조건

def classify(expr: Q.Expr, mapping: dict[str, tuple[str, str]],
             source: str = "where", branch: int | None = None) -> list[Constraint]:
    """한 조건에서 (별칭, 컬럼, 종류) 를 뽑는다."""
    out: list[Constraint] = []

    def add(raw: Q.Expr, kind: str, sargable: bool, reason: str = "", value: Any = None,
            node: Q.Expr | None = None):
        column = Q.bare_column(raw) or _inner_column(raw)
        if column is None:
            return
        alias = resolve(column, mapping)
        if alias is None:
            return
        out.append(Constraint(alias=alias, column=column.name, kind=kind, sargable=sargable,
                              text=Q.expr_text(expr), reason=reason, value=value,
                              source=source, branch=branch, node=node if node is not None else raw))

    if isinstance(expr, Q.Binary):
        op = expr.op
        if op in Q.COMPARISONS:
            left_is_col = _is_columnish(expr.left)
            right_is_col = _is_columnish(expr.right)
            if left_is_col and right_is_col:
                # 조인 조건 — 양쪽 모두에게 제약이 된다
                for side in (expr.left, expr.right):
                    column = Q.bare_column(side)
                    alias = resolve(column, mapping) if column else None
                    if alias:
                        out.append(Constraint(alias=alias, column=column.name,
                                              kind=EQ if op in ("=", "==") else "not_eq",
                                              sargable=op in ("=", "=="), text=Q.expr_text(expr),
                                              reason="" if op in ("=", "==") else "부등호 조인",
                                              source=source, branch=branch))
                return out
            columnish = expr.left if left_is_col else expr.right
            valueish = expr.right if left_is_col else expr.left
            literal, value = Q.literal_value(valueish)
            if not left_is_col and not right_is_col:
                left_literal, left_value = Q.literal_value(expr.left)
                right_literal, right_value = Q.literal_value(expr.right)
                if left_literal != right_literal:      # 한쪽만 리터럴
                    wrapped = expr.right if left_literal else expr.left
                    if _wraps_column(wrapped):
                        add(wrapped, "opaque", sargable=False,
                            reason="함수·식과 리터럴 비교",
                            value=right_value if left_literal else left_value)
                        return out
                for side in (expr.left, expr.right):   # 양쪽 다 식(함수 조인 키)
                    if _wraps_column(side):
                        add(side, "opaque", sargable=False, reason="함수로 감싼 조인 키",
                            node=side)
                        for constraint in out[-1:]:
                            constraint.source = source
                return out
            if literal:
                kind = EQ if op in ("=", "==") else ("not_eq" if op in ("!=", "<>") else RANGE)
                add(columnish, kind, sargable=(kind != "not_eq"),
                    reason="`!=` 는 범위로 좁히지 못한다" if kind == "not_eq" else "", value=value)
                return out
            if isinstance(valueish, Q.Param):
                add(columnish, EQ if op in ("=", "==") else RANGE, sargable=True)
                return out
            if _is_columnish(valueish):
                return out
            # 함수·식과 비교 — 인덱스를 못 쓴다
            add(columnish, "opaque", sargable=False, reason="비교 대상이 식이다")
            return out
        if op in Q.COMPARISONS:
            return out
        if op == "AND":
            out.extend(classify(expr.left, mapping, source, branch))
            out.extend(classify(expr.right, mapping, source, branch))
            return out
        if op == "OR":
            branches = Q.disjoin(expr)
            for number, part in enumerate(branches):
                out.extend(classify(part, mapping, source, number))
            return out
        if op in ("IS", "IS NOT"):
            return out
        # 산술식 자체 — 컬럼을 함수처럼 감싼 조건은 따로 표시
        for side in (expr.left, expr.right):
            if _wraps_column(side):
                add(side, "opaque", sargable=False, reason=f"`{op}` 식 안의 컬럼")
        return out

    if isinstance(expr, Q.Between):
        if expr.negated:
            add(expr.expr, "not_eq", sargable=False, reason="NOT BETWEEN")
        else:
            add(expr.expr, RANGE, sargable=True, value=None)
        return out
    if isinstance(expr, Q.InList):
        if expr.negated:
            add(expr.expr, "not_eq", sargable=False,
                reason="NOT IN 은 범위로 풀리지 않는다", node=expr)
        else:
            add(expr.expr, IN, sargable=True, node=expr)
        return out
    if isinstance(expr, Q.InSelect):
        if expr.negated:
            add(expr.expr, "not_eq", sargable=False, reason="NOT IN (SELECT …)", node=expr)
        else:
            add(expr.expr, IN, sargable=True, node=expr)
        return out
    if isinstance(expr, Q.IsNull):
        if expr.negated:
            add(expr.expr, "is_not_null", sargable=False, reason="IS NOT NULL 은 인덱스로 좁히지 못한다")
        else:
            add(expr.expr, ISNULL, sargable=True)
        return out
    if isinstance(expr, Q.Like):
        literal, value = Q.literal_value(expr.pattern)
        if not literal or not isinstance(value, str):
            add(expr.expr, "opaque", sargable=False, reason="패턴이 리터럴이 아니다")
            return out
        if expr.negated:
            add(expr.expr, "not_eq", sargable=False, reason="NOT LIKE")
            return out
        if expr.op == "LIKE":
            if expr.escape is not None:
                add(expr.expr, PREFIX_LIKE, sargable=False,
                    reason="ESCAPE 가 붙으면 LIKE 최적화가 꺼진다")
            elif value.startswith("%") or value.startswith("_"):
                add(expr.expr, PREFIX_LIKE, sargable=False, reason="선행 와일드카드")
            else:
                add(expr.expr, PREFIX_LIKE, sargable=True, value=value)
        elif expr.op == "GLOB":
            if value.startswith("*") or value.startswith("?"):
                add(expr.expr, PREFIX_GLOB, sargable=False, reason="선행 와일드카드")
            else:
                add(expr.expr, PREFIX_GLOB, sargable=True, value=value)
        else:
            add(expr.expr, "opaque", sargable=False, reason=f"{expr.op} 는 인덱스를 못 쓴다")
        return out
    if isinstance(expr, Q.Unary) and expr.op == "NOT":
        inner = expr.expr
        for item in classify(inner, mapping, source, branch):
            item.sargable = False
            item.reason = item.reason or "NOT 으로 감쌌다"
            out.append(item)
        return out
    if isinstance(expr, Q.Func):
        # WHERE length(name) > 3 처럼 함수만 있는 조건
        for arg in expr.args:
            if _wraps_column(arg):
                add(arg, "opaque", sargable=False, reason=f"{expr.name}() 안의 컬럼")
        return out
    if isinstance(expr, Q.Cast):
        add(expr, "opaque", sargable=False, reason="CAST 안의 컬럼")
        return out
    if isinstance(expr, Q.Collate):
        return classify(expr.expr, mapping, source, branch)
    if isinstance(expr, Q.SubqueryExpr):
        return out
    if _wraps_column(expr):
        add(expr, "opaque", sargable=False, reason="식을 씌운 컬럼")
    return out


def _inner_column(expr: Q.Expr) -> Q.Column | None:
    """식을 감싼 컬럼 — `date(col)`, `CAST(col …)`, `col + 0` 안의 컬럼."""
    for node in Q.walk(expr):
        if isinstance(node, Q.Column):
            return node
    return None


def _is_columnish(expr: Q.Expr) -> bool:
    return isinstance(expr, (Q.Column,)) or (isinstance(expr, Q.Collate) and _is_columnish(expr.expr))


def _wraps_column(expr: Q.Expr) -> bool:
    """컬럼을 함수·CAST·산술로 감쌌는가."""
    if isinstance(expr, Q.Column):
        return False
    if isinstance(expr, Q.Literal) or isinstance(expr, Q.Param):
        return False
    for node in Q.walk(expr):
        if isinstance(node, Q.Column):
            return True
    return False


# --------------------------------------------------------------------------- 인덱스

def _constraints_for(constraints: list[Constraint], alias: str, column: str) -> list[Constraint]:
    return [c for c in constraints
            if c.alias.lower() == alias.lower() and c.column.lower() == column.lower()]


def _index_columns(table: Table, index: Index) -> tuple[list[str], list[str], list[bool]]:
    if index.rowid:
        alias = table.rowid_alias
        return ([alias.name] if alias else []), ["BINARY"], [False]
    return index.columns, index.collations, index.desc


def _wanted_collation(constraint: Constraint) -> str:
    if isinstance(constraint.node, Q.Collate):
        return constraint.node.collation.upper()
    return "BINARY"


def _usable(constraint: Constraint, collation: str) -> tuple[bool, str, bool]:
    """이 인덱스 칸에 이 조건을 쓸 수 있나. (쓸 수 있나, 이유, 정렬규칙까지 맞나)"""
    have = (collation or "BINARY").upper()
    wanted = _wanted_collation(constraint)
    if constraint.kind in (EQ, IN, ISNULL, RANGE, PREFIX_GLOB):
        if not constraint.sargable:
            return False, constraint.reason, False
        if constraint.kind == PREFIX_GLOB and have != wanted:
            return False, "GLOB 은 대소문자를 구분한다 — 정렬 규칙이 다른 인덱스로는 못 쓴다", False
        return True, "", have == wanted
    if constraint.kind == PREFIX_LIKE:
        if not constraint.sargable:
            return False, constraint.reason, False
        if have != "NOCASE":
            return False, "LIKE 는 대소문자를 무시한다 — BINARY 인덱스로는 못 좁힌다", False
        return True, "", True
    return False, constraint.reason, False


def choose_index(table: Table, constraints: list[Constraint], alias: str) -> tuple[Index | None,
                                                                                   list[str], str]:
    """가장 많은 앞자리를 쓰는 인덱스. (인덱스, 쓴 칸, 이유)"""
    best: tuple[int, int, int, Index | None] = (-1, -1, -1, None)
    best_terms: list[str] = []
    best_reason = ""
    candidates: list[Index] = list(table.indexes)
    if table.rowid_alias is not None:
        candidates.append(Index(name="INTEGER PRIMARY KEY", table=table.name,
                                columns=[table.rowid_alias.name], collations=["BINARY"],
                                desc=[False], origin="pk", rowid=True))
    for index in candidates:
        columns, collations, _ = _index_columns(table, index)
        used: list[str] = []
        eq_count = 0
        exact_count = 0
        reason = ""
        for position, column in enumerate(columns):
            found = _constraints_for(constraints, alias, column)
            usable = []
            for constraint in found:
                ok, why, exact = _usable(constraint, collations[position])
                if ok:
                    usable.append(constraint)
                    exact_count += 1 if exact else 0
                elif why and not reason:
                    reason = why
            if not usable:
                if found and not reason:
                    reason = found[0].reason or "이 칸에 쓸 수 있는 조건이 없다"
                break
            kinds = {c.kind for c in usable}
            used.append(f"{column}={','.join(sorted(kinds))}")
            if kinds & {EQ, IN, ISNULL}:
                eq_count += 1
                continue
            break     # 범위·접두 — 뒤 칸은 못 쓴다
        score = (eq_count, exact_count, len(used))
        if len(used) and score > (best[0], best[1], best[2]):
            best = (eq_count, exact_count, len(used), index)
            best_terms = used
            best_reason = reason
        elif not len(used) and best[3] is None and reason and not best_reason:
            best_reason = reason
    return best[3], best_terms, best_reason


def _sort_columns(select: Q.Select) -> list[tuple[str, bool]] | None:
    """ORDER BY 가 전부 '별칭 없는 컬럼' 이면 (컬럼, 내림차순) 목록."""
    terms: list[tuple[str, bool]] = []
    for term in select.order_by:
        if isinstance(term.expr, Q.Column) and not term.expr.table:
            terms.append((term.expr.name, term.desc))
        elif isinstance(term.expr, Q.Column):
            terms.append((term.expr.name, term.desc))
        elif isinstance(term.expr, Q.Literal):
            return None      # ORDER BY 1 같은 순번
        else:
            return None
    return terms


def _order_uses_index(table: Table, index: Index, constraints: list[Constraint], alias: str,
                      select: Q.Select) -> tuple[bool | None, str, bool]:
    """(정렬이 인덱스 순서로 되나, 설명, 마지막 항만 temp 인가)."""
    terms = _sort_columns(select)
    if not select.order_by:
        return True, "정렬 없음", False
    if terms is None:
        return False, "ORDER BY 가 식·순번이라 인덱스 순서를 못 쓴다", False
    columns, _collations, desc = _index_columns(table, index)
    position = 0
    # WHERE 등식으로 고정된 앞 칸은 건너뛴다
    while position < len(columns):
        found = _constraints_for(constraints, alias, columns[position])
        if any(c.sargable and c.kind in (EQ, IN, ISNULL) for c in found):
            position += 1
            continue
        break
    if position >= len(columns):
        return True, "WHERE 로 고정된 칸뿐이라 정렬이 필요 없다", False
    if any(c.kind == RANGE and c.sargable for c in
           _constraints_for(constraints, alias, columns[position])):
        # 범위 칸으로 정렬할 때만 인덱스 순서를 쓸 수 있다
        if terms[0][0].lower() != columns[position].lower():
            return False, f"{columns[position]} 범위 조건 뒤라 인덱스 순서로 정렬할 수 없다", False
    directions = []
    for name, is_desc in terms:
        if position >= len(columns) or columns[position].lower() != name.lower():
            return False, f"ORDER BY {name} 이 인덱스 다음 칸({columns[position] if position < len(columns) else '없음'})과 다르다", False
        directions.append(is_desc != (desc[position] if position < len(desc) else False))
        position += 1
    if len(set(directions)) > 1:
        return False, "ASC/DESC 가 섞여 마지막 항만 temp 정렬", True
    return True, "인덱스 순서 그대로", False


def _group_uses_index(table: Table, index: Index, constraints: list[Constraint], alias: str,
                      select: Q.Select) -> bool | None:
    if not select.group_by:
        return None
    columns, _c, _d = _index_columns(table, index)
    names = [expr.name for expr in select.group_by if isinstance(expr, Q.Column)]
    if len(names) != len(select.group_by):
        return False
    position = 0
    while position < len(columns):
        found = _constraints_for(constraints, alias, columns[position])
        if any(c.sargable and c.kind in (EQ, IN, ISNULL) for c in found):
            position += 1
            continue
        break
    for name in names:
        if position >= len(columns) or columns[position].lower() != name.lower():
            return False
        position += 1
    return True


AGGREGATES = {"count", "sum", "avg", "min", "max", "total", "group_concat", "string_agg"}


def referenced_columns(select: Q.Select, alias: str, table: Table, mapping) -> set[str] | None:
    """이 별칭에서 읽는 컬럼들. `SELECT *` 가 있으면 알 수 없다(None).

    `count(*)` 의 `*` 는 컬럼을 읽는 것이 아니므로 세지 않는다.
    """
    names: set[str] = set()
    unknown = False

    def visit(expr: Q.Expr | None) -> None:
        nonlocal unknown
        if expr is None:
            return
        if isinstance(expr, Q.Star):
            if expr.table is None:
                unknown = True
            elif expr.table.lower() in (alias.lower(), table.name.lower()):
                unknown = True
            return
        if isinstance(expr, Q.Column):
            owner = resolve(expr, mapping)
            if owner is not None and owner.lower() == alias.lower():
                names.add(expr.name)
            return
        if isinstance(expr, Q.Func):
            if expr.name.lower() in AGGREGATES:
                for arg in expr.args:
                    if not isinstance(arg, Q.Star):
                        visit(arg)
                return
            for arg in expr.args:
                visit(arg)
            return
        if isinstance(expr, Q.Binary):
            visit(expr.left)
            visit(expr.right)
            return
        if isinstance(expr, Q.Unary):
            visit(expr.expr)
            return
        if isinstance(expr, (Q.Collate, Q.Cast)):
            visit(expr.expr)
            return
        if isinstance(expr, Q.Between):
            visit(expr.expr)
            visit(expr.low)
            visit(expr.high)
            return
        if isinstance(expr, (Q.InList, Q.InSelect)):
            visit(expr.expr)
            if isinstance(expr, Q.InList):
                for item in expr.items:
                    visit(item)
            return
        if isinstance(expr, Q.IsNull):
            visit(expr.expr)
            return
        if isinstance(expr, Q.Like):
            visit(expr.expr)
            visit(expr.pattern)
            return
        if isinstance(expr, Q.Case):
            visit(expr.base)
            for cond, value in expr.whens:
                visit(cond)
                visit(value)
            visit(expr.otherwise)
            return
        if isinstance(expr, (Q.SubqueryExpr, Q.ExistsExpr)):
            return
        for child in Q.walk(expr):
            if isinstance(child, Q.Column):
                owner = resolve(child, mapping)
                if owner is not None and owner.lower() == alias.lower():
                    names.add(child.name)

    for expr, _alias in select.columns:
        visit(expr)
    for item in select.from_items:
        for join in item.joins:
            visit(join.on)
    visit(select.where)
    for expr in select.group_by:
        visit(expr)
    visit(select.having)
    for term in select.order_by:
        visit(term.expr)
    for op, other in select.compounds:
        other_names = referenced_columns(other, alias, table, mapping)
        if other_names is None:
            unknown = True
        else:
            names |= other_names
    if unknown:
        return None
    return names


# --------------------------------------------------------------------------- 예측

def targets(select: Q.Select) -> list[tuple[str, str]]:
    """분석할 (별칭, 테이블) — 조인 대상 포함, 순서 유지."""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for item in select.from_items:
        pairs = []
        if item.table:
            pairs.append((_alias_of(item), item.table))
        for join in item.joins:
            if join.table:
                pairs.append((join.alias or join.table, join.table))
        for alias, table in pairs:
            if alias.lower() in seen:
                continue
            seen.add(alias.lower())
            out.append((alias, table))
    return out


def _branch_serviceable(table: Table, constraints: list[Constraint], alias: str,
                        branch: int) -> bool:
    branch_cons = [c for c in constraints if c.branch == branch]
    if not branch_cons:
        return False
    index, terms, _reason = choose_index(table, branch_cons, alias)
    return index is not None and bool(terms)


def predict(select: Q.Select, catalog: Catalog) -> Prediction:
    prediction = Prediction()
    mapping = alias_map(select)
    if not mapping:
        return prediction

    constraints: list[Constraint] = []
    constraints.extend(classify(select.where, mapping, "where"))
    for item in select.from_items:
        for join in item.joins:
            if join.on is not None:
                constraints.extend(classify(join.on, mapping, "join"))
            for column in join.using:
                left = _alias_of(item)
                right = join.alias or join.table
                if right:
                    constraints.append(Constraint(alias=left, column=column, kind=EQ,
                                                  sargable=True, text=f"USING({column})",
                                                  source="using"))
                    constraints.append(Constraint(alias=right, column=column, kind=EQ,
                                                  sargable=True, text=f"USING({column})",
                                                  source="using"))
    constraints.extend(classify(select.having, mapping, "having"))

    for alias, table_name in targets(select):
        table = catalog.table(table_name)
        if table is None:
            prediction.tables[alias] = TablePrediction(alias=alias, table=table_name,
                                                       access="unknown")
            prediction.notes.append(f"{table_name} 스키마를 모른다")
            continue
        if table.is_view:
            prediction.tables[alias] = TablePrediction(alias=alias, table=table.name,
                                                       access="unknown")
            continue
        own = [c for c in constraints if c.alias.lower() == alias.lower()]
        entry = TablePrediction(alias=alias, table=table.name, constraints=own)

        # OR: 모든 갈래가 인덱스로 좁혀져야 OR 전체가 인덱스를 쓴다
        all_branches = sorted({c.branch for c in constraints if c.branch is not None})
        branches = sorted({c.branch for c in own if c.branch is not None})
        if branches:
            if len(branches) != len(all_branches) or not all(
                    _branch_serviceable(table, own, alias, branch) for branch in all_branches):
                own = [c for c in own if c.branch is None]
                entry.constraints = own
                entry.notes.append("OR 갈래 중 인덱스로 좁히지 못하는 갈래가 있어 전체가 스캔이다")

        index, terms, reason = choose_index(table, own, alias)
        if index is not None and terms:
            entry.access = "rowid" if index.rowid else "index"
            entry.index = "rowid" if index.rowid else index.name
            entry.terms = terms
            entry.covering = _is_covering(table, index, select, alias, mapping)
        else:
            entry.notes.append(reason or "쓸 수 있는 조건이 없다")
            order_index = None
            for candidate in table.indexes:
                ok_sort, _detail, _last = _order_uses_index(table, candidate, own, alias, select)
                if ok_sort is True and select.order_by:
                    order_index = candidate
                    break
            group_index = None
            if select.group_by and len(targets(select)) == 1:
                for candidate in table.indexes:
                    if _group_uses_index(table, candidate, own, alias, select) is True:
                        group_index = candidate
                        break
            cover_index = _covering_index(table, select, alias, mapping)
            chosen = order_index or group_index or cover_index
            if chosen is not None:
                entry.access = "scan_index"
                entry.index = chosen.name
                entry.covering = _is_covering(table, chosen, select, alias, mapping)
            else:
                entry.access = "scan"
                entry.index = None

        # 정렬 예측
        if not select.order_by:
            entry.sort_ok, entry.sort_detail, entry.temp_sort = True, "정렬 없음", False
        else:
            used_index = None
            if entry.index and entry.index != "rowid":
                used_index = next((i for i in table.indexes if i.name == entry.index), None)
            elif entry.access == "rowid" and table.rowid_alias is not None:
                used_index = Index(name="INTEGER PRIMARY KEY", table=table.name,
                                   columns=[table.rowid_alias.name], collations=["BINARY"],
                                   desc=[False], origin="pk", rowid=True)
            elif table.rowid_alias is not None:
                # 스캔이어도 rowid 순서로 읽으면 정렬은 공짜다
                rowid_index = Index(name="INTEGER PRIMARY KEY", table=table.name,
                                    columns=[table.rowid_alias.name], collations=["BINARY"],
                                    desc=[False], origin="pk", rowid=True)
                ok_rowid, detail_rowid, _ = _order_uses_index(
                    table, rowid_index, own, alias, select)
                if ok_rowid is True:
                    used_index = None
                    entry.sort_ok, entry.sort_detail, entry.temp_sort = True, detail_rowid, False
                    prediction.tables[alias] = entry
                    continue
            if used_index is not None:
                ok_sort, detail, _last = _order_uses_index(table, used_index, own, alias, select)
            else:
                ok_sort, detail = False, "정렬을 인덱스 순서로 하지 못한다"
            entry.sort_ok, entry.sort_detail = ok_sort, detail
            entry.temp_sort = bool(ok_sort is not True)
        prediction.tables[alias] = entry

    if select.order_by:
        temp = [entry for entry in prediction.tables.values() if entry.temp_sort]
        prediction.temp_sort = bool(temp)
        prediction.temp_detail.extend(f"{entry.alias}: {entry.sort_detail}" for entry in temp)
    if select.group_by:
        if len(prediction.tables) == 1:
            alias, entry = next(iter(prediction.tables.items()))
            table = catalog.table(entry.table)
            if table is not None and not table.is_view:
                group_ok = False
                for candidate in table.indexes:
                    if _group_uses_index(table, candidate, entry.constraints, alias, select) is True:
                        group_ok = True
                        break
                prediction.temp_group = not group_ok
        else:
            prediction.temp_group = None      # 조인 뒤 묶기는 판단하지 않는다
    if select.distinct:
        prediction.temp_detail.append("DISTINCT — 인덱스로 중복 제거가 되는지 따로 본다")
    return prediction


def _covering_index(table: Table, select: Q.Select, alias: str, mapping) -> Index | None:
    used = referenced_columns(select, alias, table, mapping)
    if used is None:
        return None
    for index in table.indexes:
        columns = {c.lower() for c in index.columns}
        if table.rowid_alias is not None:
            columns.add("rowid")
            columns.add(table.rowid_alias.name.lower())
        if used <= columns:
            return index
    return None


def _is_covering(table: Table, index: Index, select: Q.Select, alias: str, mapping) -> bool:
    columns, _c, _d = _index_columns(table, index)
    used = referenced_columns(select, alias, table, mapping)
    if used is None:
        return False
    allowed = {c.lower() for c in columns}
    if table.rowid_alias is not None:
        allowed.add("rowid")
        allowed.add(table.rowid_alias.name.lower())
    return used <= allowed


def compare(prediction: Prediction, plan: Plan) -> list[dict[str, Any]]:
    """예측과 실측을 별칭별로 맞춰 본다."""
    results: list[dict[str, Any]] = []
    used_ids: set[int] = set()
    actuals = [a for a in plan.accesses if not a.subquery]
    for alias, entry in prediction.tables.items():
        candidates = [a for a in actuals if a.table.lower() in (entry.table.lower(), alias.lower())]
        if not candidates:
            results.append({"alias": alias, "table": entry.table, "predicted": entry.access,
                            "actual": "없음", "agree": None,
                            "note": "계획에 이 테이블이 없다"})
            continue
        predicted = entry.coarse
        agrees = []
        notes = []
        for actual in candidates:
            used_ids.add(id(actual))
            actual_coarse = {"search_rowid": "seek", "search_index": "seek", "search": "seek",
                             "scan_index": "scan_index", "scan_covering": "scan_index",
                             "scan": "scan"}.get(actual.kind, actual.kind)
            agree = predicted == actual_coarse
            note = ""
            cause = ""
            if agree and predicted == "seek" and entry.index and entry.index != "rowid":
                if actual.index and actual.index.lower() != entry.index.lower():
                    agree = False
                    note = f"다른 인덱스를 골랐다: 예측 {entry.index} · 실측 {actual.index}"
            if not agree:
                note = note or f"예측 {entry.access} · 실측 {actual.detail}"
                joined = any(c.source in ("join", "using") for c in entry.constraints)
                if predicted == "seek" and actual_coarse in ("scan", "scan_index") and joined:
                    cause = "join-order"
                    note = "조인 순서 — 이 별칭이 바깥 루프로 스캔됐다(인덱스는 쓸 수 있다)"
                elif predicted == "scan" and actual_coarse in ("seek", "scan_index"):
                    cause = "missed-path"
            agrees.append(agree)
            notes.append(note)
            if cause:
                break
        if plan.multi_index_or and predicted == "seek" and all(a.kind == "search_index" for a in candidates):
            agrees = [True] * len(agrees)
            notes = [""] * len(notes)
        actual_kinds = " · ".join(sorted({a.kind for a in candidates}))
        index_names = ", ".join(sorted({a.index for a in candidates if a.index})) or "-"
        results.append({"alias": alias, "table": entry.table, "predicted": entry.access,
                        "actual": actual_kinds, "actual_index": index_names,
                        "actual_detail": candidates[0].detail,
                        "agree": any(agrees), "note": next((n for n in notes if n), ""),
                        "cause": "" if any(agrees) else (cause or "other")})
    for access in actuals:
        if id(access) in used_ids:
            continue
        results.append({"alias": access.table, "table": access.table,
                        "predicted": "없음", "actual": access.kind,
                        "actual_index": access.index, "actual_detail": access.detail,
                        "agree": None, "note": "예측에 없는 접근 — 조인으로 생긴 접근"})
    return results
