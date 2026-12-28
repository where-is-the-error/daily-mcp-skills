"""Depth, static cost, aliases, list limits and list nesting for operations.

Cost model (inspired by Apollo Router demand control's static_estimated):
  · every field costs 1
  · a list-like field multiplies its own + children cost by the list size
    (the slicing argument's literal or variable default; otherwise
    policy.default_list_size, and a note says the size was assumed)
  · Relay Connection children ``edges``/``nodes`` do not multiply again:
    the connection field's own slicing argument already paid for the list
  · fragments are expanded where they are spread; inline fragments add no depth
  · depth counts field levels (root field = 1)
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import ast as A
from . import schema as S
from .finding import Finding, make_finding

SLICING_ARGS = ("first", "last", "limit", "take", "size", "pageSize", "perPage", "count", "top")


@dataclass
class OperationMetrics:
    name: str
    kind: str
    file: str
    line: int
    depth: int = 0
    complexity: int = 0
    aliases: int = 0
    root_fields: int = 0
    max_list_value: int | None = None
    list_nesting: int = 0
    fields: int = 0
    introspection: bool = False
    findings: list[Finding] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "name": self.name, "kind": self.kind, "file": self.file, "line": self.line,
            "depth": self.depth, "complexity": self.complexity, "aliases": self.aliases,
            "root_fields": self.root_fields, "max_list_value": self.max_list_value,
            "list_nesting": self.list_nesting, "fields": self.fields,
            "introspection": self.introspection,
        }


def _resolve_field_def(schema: S.SchemaModel, field: A.Field, parent: str | None) -> S.FieldInfo | None:
    if parent is None:
        return None
    if field.name == "__typename" and schema.is_composite(parent):
        return S.FieldInfo(name="__typename", type=A.NonNullType(type=A.NamedType("String")))
    if parent == schema.root_type("query"):
        if field.name == "__schema":
            return S.FieldInfo(name="__schema", type=A.NonNullType(type=A.NamedType("__Schema")))
        if field.name == "__type":
            return S.FieldInfo(name="__type", type=A.NamedType("__Type"),
                               args={"name": S.InputValueInfo(name="name", type=A.NonNullType(type=A.NamedType("String")))},
                               arg_order=["name"])
    if schema.kind(parent) == S.UNION:
        return None
    return schema.find_field(parent, field.name)


class MetricsAnalyzer:
    def __init__(self, op: A.OperationDefinition, fragments: dict[str, A.FragmentDefinition],
                 schema: S.SchemaModel, policy, file: str):
        self.op = op
        self.fragments = fragments
        self.schema = schema
        self.policy = policy
        self.file = file
        self.op_name = op.name or "(익명)"
        self.var_defaults: dict[str, A.IntValue | None] = {}
        for var in op.variables:
            if isinstance(var.default_value, A.IntValue):
                self.var_defaults[var.name] = var.default_value
            else:
                self.var_defaults[var.name] = None
        self.var_types = {var.name: var.type for var in op.variables}
        self.depth = 0
        self.aliases = 0
        self.root_fields = 0
        self.fields = 0
        self.max_list_value: int | None = None
        self.max_list_nesting = 0
        self.introspection = False
        self.findings: list[Finding] = []
        self._slicing_variable_noted = False
        self._deep_nesting_noted = False
        self._introspection_noted = False
        self._visited_fragments: set[str] = set()

    def add(self, rule: str, message: str, pos: A.Pos | None) -> None:
        self.findings.append(make_finding(rule, message, file=self.file,
                                          line=pos.line if pos else self.op.pos.line if self.op.pos else 1,
                                          col=pos.col if pos else self.op.pos.col if self.op.pos else 1,
                                          op=self.op_name))

    def run(self) -> OperationMetrics:
        root = self.schema.root_type(self.op.operation)
        if root is not None:
            cost, _ = self._visit(self.op.selection_set, root, level=0, list_depth=0, path="")
        else:
            cost = 0
        complexity = int(round(cost))
        self._check_alias_overload(self.op.selection_set)
        p = self.policy
        if self.depth > p.max_depth:
            self.add("cost-depth-exceeded",
                     f"깊이 {self.depth} > max_depth {p.max_depth}", self.op.pos)
        if complexity > p.max_complexity:
            self.add("cost-complexity-exceeded",
                     f"정적 추정 비용 {complexity} > max_complexity {p.max_complexity}", self.op.pos)
        if self.aliases > p.max_aliases:
            self.add("cost-aliases-exceeded",
                     f"별칭 {self.aliases}개 > max_aliases {p.max_aliases}", self.op.pos)
        if self.root_fields > p.max_root_fields:
            self.add("cost-root-fields-exceeded",
                     f"루트 필드 {self.root_fields}개 > max_root_fields {p.max_root_fields}", self.op.pos)
        return OperationMetrics(
            name=self.op_name, kind=self.op.operation, file=self.file,
            line=self.op.pos.line if self.op.pos else 1,
            depth=self.depth, complexity=complexity, aliases=self.aliases,
            root_fields=self.root_fields, max_list_value=self.max_list_value,
            list_nesting=self.max_list_nesting, fields=self.fields,
            introspection=self.introspection, findings=list(self.findings),
        )

    # -- slicing value ------------------------------------------------------
    def _slicing_value(self, field: A.Field) -> tuple[str | None, int | None, A.Argument | None]:
        for arg in field.arguments:
            if arg.name in SLICING_ARGS:
                value = arg.value
                if isinstance(value, A.IntValue):
                    return arg.name, value.value, arg
                if isinstance(value, A.Variable):
                    default = self.var_defaults.get(value.name)
                    if default is not None:
                        return arg.name, default.value, arg
                    return arg.name, None, arg
                return arg.name, None, arg
        return None, None, None

    def _visit(self, sel_set: A.SelectionSet | None, parent: str | None, *, level: int,
               list_depth: int, path: str) -> tuple[float, int]:
        if sel_set is None:
            return 0.0, level
        total = 0.0
        max_depth = self.depth
        for sel in sel_set.selections:
            if isinstance(sel, A.Field):
                total += self._visit_field(sel, parent, level=level, list_depth=list_depth, path=path)
            elif isinstance(sel, A.InlineFragment):
                target = sel.type_condition if (sel.type_condition and sel.type_condition in self.schema.types) else parent
                sub_cost, sub_depth = self._visit(sel.selection_set, target, level=level,
                                                  list_depth=list_depth, path=path)
                total += sub_cost
                max_depth = max(max_depth, sub_depth)
            elif isinstance(sel, A.FragmentSpread):
                frag = self.fragments.get(sel.name)
                if frag is None or sel.name in self._visited_fragments:
                    continue
                target = frag.type_condition if frag.type_condition in self.schema.types else parent
                self._visited_fragments.add(sel.name)
                sub_cost, sub_depth = self._visit(frag.selection_set, target, level=level,
                                                  list_depth=list_depth, path=path)
                self._visited_fragments.discard(sel.name)
                total += sub_cost
                max_depth = max(max_depth, sub_depth)
        return total, max_depth

    def _visit_field(self, field: A.Field, parent: str | None, *, level: int,
                     list_depth: int, path: str) -> float:
        self.fields += 1
        new_level = level + 1
        self.depth = max(self.depth, new_level)
        if field.alias is not None:
            self.aliases += 1
        if level == 0 and field.name != "__typename":
            self.root_fields += 1
        if field.name in ("__schema", "__type"):
            if not self.introspection:
                self.introspection = True
                if not self.policy.allow_introspection and not self._introspection_noted:
                    self._introspection_noted = True
                    self.add("cost-introspection",
                             f"{parent}.{field.name} — introspection 쿼리 (정책이 금지: allow_introspection=false)",
                             field.pos)
            self.introspection = True

        field_def = _resolve_field_def(self.schema, field, parent)
        full_path = f"{path}.{field.name}" if path else field.name
        if field_def is None:
            # unknown field: count it and keep walking children without types
            children = self._visit(field.selection_set, None, level=new_level,
                                   list_depth=list_depth, path=full_path)
            return 1.0 + children[0]

        named = S.named_type(field_def.type)
        returns_list = S.is_list_type(field_def.type)
        is_connection = named.endswith("Connection")
        slicing_name, slicing_value, slicing_arg = self._slicing_value(field)
        parent_is_connection = bool(parent and (parent.endswith("Connection") or parent.endswith("Edge")))
        connection_child_list = (parent_is_connection and field.name in ("edges", "nodes") and slicing_name is None)

        # limit checks on the slicing value
        if slicing_name is not None:
            if slicing_value is None:
                if not self._slicing_variable_noted:
                    self._slicing_variable_noted = True
                    self.add("cost-slicing-variable",
                             f"{parent}.{field.name}({slicing_name}) — 기본값 없는 변수라 default_list_size {self.policy.default_list_size} 로 추정했습니다",
                             field.pos)
            else:
                if self.max_list_value is None or slicing_value > self.max_list_value:
                    self.max_list_value = slicing_value
                if slicing_value > self.policy.max_list_limit:
                    self.add("cost-list-limit-exceeded",
                             f"{parent}.{field.name}({slicing_name}: {slicing_value}) > max_list_limit {self.policy.max_list_limit}",
                             field.pos)
                if slicing_value <= 0:
                    self.add("cost-list-limit-invalid",
                             f"{parent}.{field.name}({slicing_name}: {slicing_value}) — 1 이상이어야 합니다",
                             field.pos)

        list_like = False
        mult = 1
        if connection_child_list:
            mult = 1
        elif slicing_name is not None:
            list_like = True
            mult = slicing_value if slicing_value is not None else self.policy.default_list_size
        elif returns_list:
            list_like = True
            mult = self.policy.default_list_size
        elif is_connection:
            list_like = True
            mult = self.policy.default_list_size

        if list_like and slicing_name is None and self.policy.require_slicing:
            why = "Connection" if is_connection else "목록"
            self.add("cost-list-no-slicing-in-query",
                     f"{parent}.{field.name} — {why} 필드를 슬라이싱 인자(first/last/limit) 없이 조회합니다 (default_list_size {self.policy.default_list_size} 로 추정)",
                     field.pos)

        next_list_depth = list_depth + (1 if (list_like and mult > 1) else 0)
        self.max_list_nesting = max(self.max_list_nesting, next_list_depth)
        if next_list_depth >= 2 and not self._deep_nesting_noted:
            self._deep_nesting_noted = True
            self.add("cost-deep-list-nesting",
                     f"{full_path} — 목록 안의 목록({next_list_depth}단). 배수가 곱해져 비용이 급증하고 리졸버 N+1 이 생기기 쉽습니다",
                     field.pos)

        kind = self.schema.kind(named)
        child_cost = 0.0
        if kind in (S.OBJECT, S.INTERFACE, S.UNION) and field.selection_set is not None:
            child_cost, _ = self._visit(field.selection_set, named, level=new_level,
                                        list_depth=next_list_depth, path=full_path)
        elif field.selection_set is not None:
            child_cost, _ = self._visit(field.selection_set, None, level=new_level,
                                        list_depth=next_list_depth, path=full_path)
        return mult * (1.0 + child_cost)

    def _check_alias_overload(self, sel_set: A.SelectionSet | None) -> None:
        if sel_set is None:
            return
        # direct fields of this selection set (inline fragments are their own set)
        by_name: dict[str, set[str]] = {}
        for sel in sel_set.selections:
            if isinstance(sel, A.Field) and sel.alias is not None:
                by_name.setdefault(sel.name, set()).add(sel.alias)
            elif isinstance(sel, A.InlineFragment):
                self._check_alias_overload(sel.selection_set)
            elif isinstance(sel, A.Field):
                self._check_alias_overload(sel.selection_set)
        for name, aliases in by_name.items():
            if len(aliases) >= 3:
                # find first aliased field of this name for the position
                pos = None
                for sel in sel_set.selections:
                    if isinstance(sel, A.Field) and sel.name == name and sel.alias:
                        pos = sel.pos
                        break
                self.add("cost-alias-overload",
                         f"{name} — 한 선택 집합에서 별칭 {len(aliases)}개로 반복합니다 ({', '.join(sorted(aliases)[:5])}…)",
                         pos)


def analyze_operation(op: A.OperationDefinition, fragments: dict[str, A.FragmentDefinition],
                      schema: S.SchemaModel, policy, file: str) -> OperationMetrics:
    return MetricsAnalyzer(op, fragments, schema, policy, file).run()
