"""Validate executable GraphQL documents against a schema model.

This follows the GraphQL specification's validation rules closely enough to
agree with graphql-core on ordinary operation documents. Field conflicts are
checked with a simplified overlapping-fields rule (mutually exclusive object
parents may differ). Every finding carries a rule id from ``rule_defs``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import ast as A
from . import schema as S
from .finding import Finding, make_finding

# Rules that mirror graphql-core's `validate()` errors. The cross-check tool
# compares "any SPEC ruling" with "graphql-core reported an error".
SPEC_RULES = {
    "op-unknown-root", "op-duplicate-name", "op-unknown-field", "op-unknown-arg",
    "op-missing-required-arg", "op-duplicate-arg", "op-leaf-with-selection",
    "op-composite-without-selection", "op-union-direct-field", "op-unknown-directive",
    "op-directive-location", "op-directive-arg-unknown", "op-directive-arg-missing",
    "op-directive-not-repeatable", "op-value-type-mismatch", "op-input-field-unknown",
    "op-input-field-required", "op-input-field-duplicate", "op-duplicate-variable",
    "op-variable-unknown-type", "op-variable-non-input", "op-variable-default-mismatch",
    "op-variable-undefined", "op-variable-type-mismatch", "op-variable-unused",
    "op-fragment-duplicate", "op-fragment-unknown", "op-fragment-type-unknown",
    "op-fragment-not-composite", "op-fragment-cycle", "op-fragment-unused",
    "op-fragment-impossible-spread", "op-not-executable-definition", "op-field-conflict",
}

OP_LOCATIONS = {"query": "QUERY", "mutation": "MUTATION", "subscription": "SUBSCRIPTION"}
PASCAL = re.compile(r"^[A-Z][A-Za-z0-9_]*$")


def _variable_usage_allowed(var_type, var_has_default: bool, loc_type, loc_has_default: bool) -> bool:
    if S.is_non_null(loc_type) and not S.is_non_null(var_type):
        if not var_has_default and not loc_has_default:
            return False
        return _types_compatible(var_type, S.strip_non_null(loc_type))
    return _types_compatible(var_type, loc_type)


def _types_compatible(variable_type, location_type) -> bool:
    if S.is_non_null(location_type):
        if S.is_non_null(variable_type):
            return _types_compatible(variable_type.type, location_type.type)
        return False
    if S.is_non_null(variable_type):
        return _types_compatible(variable_type.type, location_type)
    if S.is_list_type(location_type):
        if S.is_list_type(variable_type):
            return _types_compatible(location_type_inner(variable_type), location_type_inner(location_type))
        return False
    if S.is_list_type(variable_type):
        return False
    return S.named_type(variable_type) == S.named_type(location_type)


def location_type_inner(node):
    """`[T]` (or `[T]!` stripped) → T."""
    node = S.strip_non_null(node)
    return node.type if isinstance(node, A.ListType) else node


def render_value(value) -> str:
    """A compact, stable rendering used to compare argument values."""
    if isinstance(value, A.Variable):
        return f"${value.name}"
    if isinstance(value, A.IntValue):
        return value.raw or str(value.value)
    if isinstance(value, A.FloatValue):
        return value.raw or str(value.value)
    if isinstance(value, A.StringValue):
        escaped = value.value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return f'"{escaped}"'
    if isinstance(value, A.BooleanValue):
        return "true" if value.value else "false"
    if isinstance(value, A.NullValue):
        return "null"
    if isinstance(value, A.EnumValue):
        return value.value
    if isinstance(value, A.ListValue):
        return "[" + ",".join(render_value(v) for v in value.values) + "]"
    if isinstance(value, A.ObjectValue):
        return "{" + ",".join(f"{f.name}:{render_value(f.value)}" for f in value.fields) + "}"
    return "?"


def args_signature(field: A.Field) -> tuple:
    return tuple(sorted((arg.name, render_value(arg.value)) for arg in field.arguments))


@dataclass
class _FieldEntry:
    field: A.Field
    field_def: S.FieldInfo | None
    parent: str | None
    parent_kind: str | None
    possible: frozenset[str]


class DocValidator:
    def __init__(self, doc: A.Document, schema: S.SchemaModel, file: str, policy=None,
                 fragment_pool: dict | None = None, global_used_fragments: set[str] | None = None,
                 fragment_owners: dict[str, str] | None = None):
        self.doc = doc
        self.schema = schema
        self.file = file
        self.policy = policy
        self.findings: list[Finding] = []
        self.fragments: dict[str, A.FragmentDefinition] = dict(fragment_pool or {})
        self.fragment_owners: dict[str, str] = dict(fragment_owners or {})
        self.global_used_fragments = set(global_used_fragments or set())
        self.fragment_list: list[A.FragmentDefinition] = []
        self.fragment_reported: set[tuple] = set()
        self.conflict_seen: set[tuple] = set()
        self._conflict_budget = 50_000
        self.ops: list[A.OperationDefinition] = []
        self.allow_anonymous = bool(getattr(policy, "allow_anonymous_operations", False))
        self.allow_introspection = bool(getattr(policy, "allow_introspection", False))
        # per-operation state
        self.op_name = ""
        self.var_defs: dict[str, A.VariableDefinition] = {}
        self.var_usages: list[tuple] = []
        self.current_fragments: set[str] = set()
        self.fragment_file_ctx: str | None = None

    # -- finding helper -----------------------------------------------------
    def add(self, rule: str, message: str, pos: A.Pos | None = None, *, op: str | None = None,
            fragment_site: bool = False) -> None:
        op_name = self.op_name if op is None else op
        use_file = self.file
        if fragment_site:
            key = (rule, message, pos.line if pos else 0, pos.col if pos else 0)
            if key in self.fragment_reported:
                return
            self.fragment_reported.add(key)
            if self.fragment_file_ctx:
                use_file = self.fragment_file_ctx
        self.findings.append(make_finding(rule, message, file=use_file,
                                          line=pos.line if pos else 1, col=pos.col if pos else 1,
                                          op=op_name))

    # -- entry point --------------------------------------------------------
    def run(self) -> list[Finding]:
        # SDL definitions inside an operation document are not executable
        for definition in self.doc.definitions:
            if not isinstance(definition, (A.OperationDefinition, A.FragmentDefinition)):
                name = getattr(definition, "name", None) or type(definition).__name__
                self.add("op-not-executable-definition",
                         f"'{name}' 정의는 실행 문서에 올 수 없습니다 (SDL 정의)",
                         getattr(definition, "pos", None), op="")
        self.ops = self.doc.operations()
        self.fragment_list = self.doc.fragments()
        owned: list[A.FragmentDefinition] = []
        for frag in self.fragment_list:
            existing = self.fragments.get(frag.name)
            if existing is not None:
                owner = self.fragment_owners.get(frag.name, self.file)
                if owner == self.file:
                    self.add("op-fragment-duplicate", f"fragment {frag.name} 가 두 번 정의되었습니다",
                             frag.pos, op="")
                    continue
                # defined in another file of the same bundle: keep the pool copy
                continue
            self.fragments[frag.name] = frag
            self.fragment_owners[frag.name] = self.file
            owned.append(frag)
        all_frags = list(self.fragments.values())
        # each fragment's own file checks its type condition and cycles (reported once)
        self._check_fragment_types(owned)
        self._check_fragment_cycles(all_frags)
        self._check_operation_names()
        # which fragments are referenced anywhere in the bundle or this document
        used_fragments: set[str] = set(self.global_used_fragments)
        for op in self.ops:
            spreads = self._fragment_spreads_in(op.selection_set)
            used_fragments |= spreads | self._reachable_fragments(spreads)
        for frag in owned:
            if frag.name not in used_fragments:
                self.add("op-fragment-unused", f"fragment {frag.name} 를 어떤 작업에서도 펼치지 않습니다",
                         frag.pos, op="")
        # validate own fragments that nothing uses, so their errors still show
        for frag in owned:
            if frag.name not in used_fragments:
                self._validate_fragment_standalone(frag)
        for op in self.ops:
            self._validate_operation(op)
        return self.findings

    # -- global checks ------------------------------------------------------
    def _check_fragment_types(self, fragments: list[A.FragmentDefinition]) -> None:
        for frag in fragments:
            self.fragment_file_ctx = self.fragment_owners.get(frag.name, self.file)
            t = self.schema.get_type(frag.type_condition)
            if t is None:
                self.add("op-fragment-type-unknown",
                         f"fragment {frag.name} on {frag.type_condition} — 스키마에 없는 타입입니다",
                         frag.pos, op="", fragment_site=True)
            elif not self.schema.is_composite(frag.type_condition):
                self.add("op-fragment-not-composite",
                         f"fragment {frag.name} on {frag.type_condition} — {S.KIND_KO.get(t.kind, t.kind)} 타입에는 fragment 를 붙일 수 없습니다",
                         frag.pos, op="", fragment_site=True)
            self._validate_directives(frag.directives, {"FRAGMENT_DEFINITION"}, op="",
                                      owner=f"fragment {frag.name}", fragment_site=True)
        self.fragment_file_ctx = None

    def _spreads(self, selection_set) -> list[A.FragmentSpread]:
        out: list[A.FragmentSpread] = []
        if selection_set is None:
            return out
        for sel in selection_set.selections:
            if isinstance(sel, A.FragmentSpread):
                out.append(sel)
            elif isinstance(sel, A.InlineFragment):
                out.extend(self._spreads(sel.selection_set))
            elif isinstance(sel, A.Field):
                out.extend(self._spreads(sel.selection_set))
        return out

    def _fragment_spreads_in(self, selection_set) -> set[str]:
        return {s.name for s in self._spreads(selection_set)}

    def _reachable_fragments(self, names: set[str]) -> set[str]:
        out: set[str] = set()
        stack = list(names)
        while stack:
            name = stack.pop()
            frag = self.fragments.get(name)
            if frag is None:
                continue
            for spread in self._spreads(frag.selection_set):
                if spread.name not in out:
                    out.add(spread.name)
                    stack.append(spread.name)
        return out

    def _check_fragment_cycles(self, fragments: list[A.FragmentDefinition]) -> None:
        state: dict[str, int] = {}
        stack: list[str] = []
        reported: set[str] = set()

        def dfs(name: str) -> None:
            frag = self.fragments.get(name)
            if frag is None:
                return
            state[name] = 1
            stack.append(name)
            for spread in self._spreads(frag.selection_set):
                nxt = spread.name
                if nxt not in self.fragments:
                    continue
                if state.get(nxt) == 1:
                    cycle = stack[stack.index(nxt):]
                    for member in cycle:
                        if member in reported:
                            continue
                        if self.fragment_owners.get(member, self.file) != self.file:
                            continue
                        reported.add(member)
                        self.fragment_file_ctx = self.fragment_owners.get(member, self.file)
                        self.add("op-fragment-cycle",
                                 f"fragment {member} 가 순환합니다: {' → '.join(cycle + [nxt])}",
                                 self.fragments[member].pos, op="", fragment_site=True)
                    self.fragment_file_ctx = None
                elif state.get(nxt, 0) == 0:
                    dfs(nxt)
            stack.pop()
            state[name] = 2

        for frag in fragments:
            if state.get(frag.name, 0) == 0:
                dfs(frag.name)

    def _check_operation_names(self) -> None:
        seen: set[str] = set()
        for op in self.ops:
            if op.name is None:
                if not self.allow_anonymous:
                    self.add("op-anonymous", "이름 없는 작업입니다 — 작업에 이름을 붙이세요", op.pos, op="")
                continue
            if op.name in seen:
                self.add("op-duplicate-name", f"작업 이름 {op.name} 가 두 번 나옵니다", op.pos, op=op.name)
            seen.add(op.name)

    # -- value checking -----------------------------------------------------
    def _scalar_accepts(self, scalar: str, value) -> bool:
        if isinstance(value, A.Variable):
            return True
        info = self.schema.get_type(scalar)
        if info is not None and not info.builtin and scalar not in S.BUILTIN_SCALARS:
            return True  # custom scalar coercion is server-defined
        if scalar == "Int":
            return isinstance(value, A.IntValue)
        if scalar == "Float":
            return isinstance(value, (A.IntValue, A.FloatValue))
        if scalar == "String":
            return isinstance(value, A.StringValue)
        if scalar == "Boolean":
            return isinstance(value, A.BooleanValue)
        if scalar == "ID":
            return isinstance(value, (A.StringValue, A.IntValue))
        return True

    def _check_value(self, value, type_node, *, loc_has_default: bool, owner: str,
                     fragment_site: bool = False) -> None:
        if isinstance(value, A.Variable):
            # keep the full expected type (including NonNull) for variable compatibility
            self.var_usages.append((value.name, type_node, loc_has_default, value.pos, fragment_site))
            return
        if isinstance(type_node, A.NonNullType):
            if isinstance(value, A.NullValue):
                self.add("op-value-type-mismatch",
                         f"{owner} — NonNull 타입 {S.type_str(type_node)} 자리에 null 을 쓸 수 없습니다",
                         value.pos, fragment_site=fragment_site)
                return
            self._check_value(value, type_node.type, loc_has_default=loc_has_default, owner=owner,
                              fragment_site=fragment_site)
            return
        if isinstance(value, A.NullValue):
            return
        if isinstance(type_node, A.ListType):
            if isinstance(value, A.ListValue):
                for item in value.values:
                    self._check_value(item, type_node.type, loc_has_default=False, owner=owner,
                                      fragment_site=fragment_site)
            else:
                # GraphQL input coercion: a single value is coerced to a one-item list
                self._check_value(value, type_node.type, loc_has_default=False, owner=owner,
                                  fragment_site=fragment_site)
            return
        base = S.named_type(type_node)
        kind = self.schema.kind(base)
        if kind is None:
            return
        if kind == S.SCALAR:
            if isinstance(value, (A.ListValue, A.ObjectValue)):
                self.add("op-value-type-mismatch", f"{owner} — 스칼라 {base} 에 리스트/객체 리터럴은 올 수 없습니다",
                         value.pos, fragment_site=fragment_site)
            elif not self._scalar_accepts(base, value):
                self.add("op-value-type-mismatch",
                         f"{owner} — {base} 타입 자리에 {self._value_desc(value)} 가 왔습니다",
                         value.pos, fragment_site=fragment_site)
            return
        if kind == S.ENUM:
            info = self.schema.get_type(base)
            if not isinstance(value, A.EnumValue):
                self.add("op-value-type-mismatch",
                         f"{owner} — enum {base} 에는 이름 리터럴이 와야 합니다 (문자열·숫자 불가)",
                         value.pos, fragment_site=fragment_site)
                return
            ev = info.enum_values.get(value.value) if info else None
            if ev is None:
                self.add("op-value-type-mismatch",
                         f"{owner} — enum {base} 에 없는 값 {value.value}",
                         value.pos, fragment_site=fragment_site)
            elif ev.deprecated:
                self.add("op-deprecated-enum",
                         f"{owner} — enum {base}.{value.value} 는 @deprecated 되었습니다",
                         value.pos, fragment_site=fragment_site)
            return
        if kind == S.INPUT_OBJECT:
            info = self.schema.get_type(base)
            if not isinstance(value, A.ObjectValue):
                self.add("op-value-type-mismatch",
                         f"{owner} — input {base} 에는 객체 리터럴이 와야 합니다",
                         value.pos, fragment_site=fragment_site)
                return
            seen: set[str] = set()
            for field in value.fields:
                if field.name in seen:
                    self.add("op-input-field-duplicate", f"{owner} — input {base} 에 필드 {field.name} 가 두 번 있습니다",
                             field.pos, fragment_site=fragment_site)
                seen.add(field.name)
                fi = info.fields.get(field.name) if info else None
                if fi is None:
                    self.add("op-input-field-unknown", f"{owner} — input {base} 에 없는 필드 {field.name}",
                             field.pos, fragment_site=fragment_site)
                    continue
                if fi.deprecated:
                    self.add("op-deprecated-arg", f"{owner} — input {base}.{field.name} 는 @deprecated 되었습니다",
                             field.pos, fragment_site=fragment_site)
                self._check_value(field.value, fi.type, loc_has_default=fi.has_default,
                                  owner=f"{owner}.{field.name}", fragment_site=fragment_site)
            if info is not None:
                for fname in info.field_order:
                    fi = info.fields[fname]
                    if isinstance(fi.type, A.NonNullType) and not fi.has_default and fname not in seen:
                        self.add("op-input-field-required",
                                 f"{owner} — input {base} 의 필수 필드 {fname} 가 빠졌습니다",
                                 value.pos, fragment_site=fragment_site)
            return
        self.add("op-value-type-mismatch", f"{owner} — {base} 는 input 위치에 쓸 수 없는 타입입니다",
                 value.pos, fragment_site=fragment_site)

    @staticmethod
    def _value_desc(value) -> str:
        if isinstance(value, A.IntValue):
            return f"정수 {value.raw}"
        if isinstance(value, A.FloatValue):
            return f"실수 {value.raw}"
        if isinstance(value, A.StringValue):
            return "문자열"
        if isinstance(value, A.BooleanValue):
            return "불리언"
        if isinstance(value, A.EnumValue):
            return f"이름 {value.value}"
        if isinstance(value, A.ListValue):
            return "리스트"
        if isinstance(value, A.ObjectValue):
            return "객체"
        return "값"

    # -- directives ---------------------------------------------------------
    def _validate_directives(self, directives: list[A.Directive], locations: set[str], *, op: str,
                             owner: str, fragment_site: bool = False) -> None:
        counts: dict[str, int] = {}
        for d in directives:
            counts[d.name] = counts.get(d.name, 0) + 1
        reported_multi: set[str] = set()
        for d in directives:
            info = self.schema.directives.get(d.name)
            if info is None:
                self.add("op-unknown-directive", f"{owner} — @{d.name} 는 스키마에 정의되지 않은 디렉티브입니다",
                         d.pos, op=op, fragment_site=fragment_site)
                continue
            if not (locations & set(info.locations)):
                self.add("op-directive-location",
                         f"{owner} — @{d.name} 는 {'/'.join(sorted(locations))} 위치에 쓸 수 없습니다",
                         d.pos, op=op, fragment_site=fragment_site)
            if counts[d.name] > 1 and not info.repeatable and d.name not in reported_multi:
                reported_multi.add(d.name)
                self.add("op-directive-not-repeatable",
                         f"{owner} — @{d.name} 는 반복할 수 없는데 {counts[d.name]}번 썼습니다",
                         d.pos, op=op, fragment_site=fragment_site)
            seen_args: set[str] = set()
            for arg in d.arguments:
                if arg.name in seen_args:
                    self.add("op-duplicate-arg", f"{owner} @{d.name}({arg.name}) — 인자를 두 번 썼습니다",
                             arg.pos, op=op, fragment_site=fragment_site)
                seen_args.add(arg.name)
                ainfo = info.args.get(arg.name)
                if ainfo is None:
                    self.add("op-directive-arg-unknown", f"{owner} — @{d.name} 에 없는 인자 {arg.name}",
                             arg.pos, op=op, fragment_site=fragment_site)
                    continue
                self._check_value(arg.value, ainfo.type, loc_has_default=ainfo.has_default,
                                  owner=f"{owner} @{d.name}({arg.name})", fragment_site=fragment_site)
            for aname in info.arg_order:
                ainfo = info.args[aname]
                if isinstance(ainfo.type, A.NonNullType) and not ainfo.has_default and aname not in seen_args:
                    self.add("op-directive-arg-missing",
                             f"{owner} — @{d.name} 의 필수 인자 {aname} 가 빠졌습니다",
                             d.pos, op=op, fragment_site=fragment_site)

    # -- operations ---------------------------------------------------------
    def _validate_operation(self, op: A.OperationDefinition) -> None:
        self.op_name = op.name or "(익명)"
        self.var_defs = {}
        self.var_usages = []
        self.current_fragments = set()
        root_name = self.schema.root_type(op.operation)
        if op.name and not PASCAL.match(op.name):
            self.add("op-operation-name-style",
                     f"{op.operation} {op.name} — 작업 이름은 목적을 나타내는 PascalCase 를 권합니다",
                     op.pos, op=self.op_name)
        referenced = self._variables_referenced(op)
        for var in op.variables:
            if var.name in self.var_defs:
                self.add("op-duplicate-variable", f"${var.name} — 변수를 두 번 선언했습니다", var.pos)
            else:
                self.var_defs[var.name] = var
            base = S.named_type(var.type)
            kind = self.schema.kind(base)
            if kind is None:
                self.add("op-variable-unknown-type", f"${var.name}: {S.type_str(var.type)} — 스키마에 없는 타입 {base}",
                         var.pos)
            elif not self.schema.is_input_type(base):
                self.add("op-variable-non-input",
                         f"${var.name}: {S.type_str(var.type)} — 변수에는 input 타입만 쓸 수 있습니다", var.pos)
            elif var.default_value is not None:
                before = len(self.findings)
                self._check_value(var.default_value, var.type, loc_has_default=False,
                                  owner=f"${var.name} 기본값")
                extra = self.findings[before:]
                del self.findings[before:]
                for f in extra:
                    self.findings.append(make_finding(
                        "op-variable-default-mismatch",
                        f"${var.name}: {S.type_str(var.type)} 기본값 — {f.message}", file=self.file,
                        line=var.pos.line if var.pos else 1, col=var.pos.col if var.pos else 1,
                        op=self.op_name))
            self._validate_directives(var.directives, {"VARIABLE_DEFINITION"}, op=self.op_name,
                                      owner=f"${var.name}")
        self._validate_directives(op.directives, {OP_LOCATIONS.get(op.operation, "QUERY")},
                                  op=self.op_name, owner=f"{op.operation} {op.name or ''}".strip())
        for name in referenced:
            if name not in self.var_defs:
                self.add("op-variable-undefined", f"${name} — 선언되지 않은 변수입니다", op.pos)
        for name, var in self.var_defs.items():
            if name not in referenced:
                self.add("op-variable-unused", f"${name} — 선언했지만 쓰지 않았습니다", var.pos)
        if root_name is None:
            self.add("op-unknown-root",
                     f"{op.operation} — 이 스키마에는 {op.operation} 루트 타입이 없습니다", op.pos)
            self._walk_selection_set(op.selection_set, None)
        else:
            self._walk_selection_set(op.selection_set, root_name)
        # variable type compatibility
        reported: set[tuple] = set()
        for name, loc_type, loc_has_default, pos, fragment_site in self.var_usages:
            var = self.var_defs.get(name)
            if var is None:
                continue
            var_has_default = var.default_value is not None
            if not _variable_usage_allowed(var.type, var_has_default, loc_type, loc_has_default):
                key = (name, S.type_str(loc_type), pos.line if pos else 0, pos.col if pos else 0)
                if key in reported:
                    continue
                reported.add(key)
                self.add("op-variable-type-mismatch",
                         f"${name}: {S.type_str(var.type)} 는 {S.type_str(loc_type)} 자리에 쓸 수 없습니다"
                         + ("" if var_has_default else " (기본값이 없습니다)"),
                         pos, fragment_site=fragment_site)
        # overlapping fields (simplified)
        if root_name is not None:
            self._check_conflicts(op.selection_set, root_name)

    def _variables_referenced(self, op: A.OperationDefinition) -> set[str]:
        names: set[str] = set()
        frags: set[str] = set()

        def scan_value(value):
            if isinstance(value, A.Variable):
                names.add(value.name)
            elif isinstance(value, A.ListValue):
                for v in value.values:
                    scan_value(v)
            elif isinstance(value, A.ObjectValue):
                for f in value.fields:
                    scan_value(f.value)

        def scan_directives(directives):
            for d in directives:
                for arg in d.arguments:
                    scan_value(arg.value)

        def scan_set(sel_set):
            if sel_set is None:
                return
            for sel in sel_set.selections:
                if isinstance(sel, A.Field):
                    for arg in sel.arguments:
                        scan_value(arg.value)
                    scan_directives(sel.directives)
                    scan_set(sel.selection_set)
                elif isinstance(sel, A.InlineFragment):
                    scan_directives(sel.directives)
                    scan_set(sel.selection_set)
                elif isinstance(sel, A.FragmentSpread):
                    scan_directives(sel.directives)
                    frags.add(sel.name)

        scan_directives(op.directives)
        scan_set(op.selection_set)
        all_frags = set(frags) | self._reachable_fragments(frags)
        for fname in all_frags:
            frag = self.fragments.get(fname)
            if frag is None:
                continue
            scan_directives(frag.directives)
            scan_set(frag.selection_set)
        return names

    # -- walking selection sets --------------------------------------------
    def _walk_selection_set(self, sel_set: A.SelectionSet | None, type_name: str | None,
                            *, fragment_site: bool = False) -> None:
        if sel_set is None:
            return
        for sel in sel_set.selections:
            if isinstance(sel, A.Field):
                self._walk_field(sel, type_name, fragment_site=fragment_site)
            elif isinstance(sel, A.InlineFragment):
                self._validate_directives(sel.directives, {"INLINE_FRAGMENT"}, op=self.op_name,
                                          owner="... on", fragment_site=fragment_site)
                target = type_name
                if sel.type_condition is not None:
                    t = self.schema.get_type(sel.type_condition)
                    if t is None:
                        self.add("op-fragment-type-unknown",
                                 f"... on {sel.type_condition} — 스키마에 없는 타입입니다", sel.pos,
                                 fragment_site=fragment_site)
                    elif not self.schema.is_composite(sel.type_condition):
                        self.add("op-fragment-not-composite",
                                 f"... on {sel.type_condition} — 복합 타입이 아닙니다", sel.pos,
                                 fragment_site=fragment_site)
                    else:
                        if type_name is not None and not self.schema.types_overlap(type_name, sel.type_condition):
                            self.add("op-fragment-impossible-spread",
                                     f"... on {sel.type_condition} 는 여기 타입 {type_name} 에서 펼칠 수 없습니다",
                                     sel.pos, fragment_site=fragment_site)
                        target = sel.type_condition
                self._walk_selection_set(sel.selection_set, target, fragment_site=fragment_site)
            elif isinstance(sel, A.FragmentSpread):
                self._validate_directives(sel.directives, {"FRAGMENT_SPREAD"}, op=self.op_name,
                                          owner=f"... {sel.name}", fragment_site=fragment_site)
                frag = self.fragments.get(sel.name)
                if frag is None:
                    self.add("op-fragment-unknown", f"... {sel.name} — 정의되지 않은 fragment 입니다",
                             sel.pos, fragment_site=fragment_site)
                    continue
                if sel.name in self.current_fragments:
                    continue  # cycle already reported
                if (type_name is not None and frag.type_condition in self.schema.types
                        and self.schema.is_composite(frag.type_condition)
                        and self.schema.is_composite(type_name)
                        and not self.schema.types_overlap(type_name, frag.type_condition)):
                    self.add("op-fragment-impossible-spread",
                             f"fragment {sel.name} (on {frag.type_condition}) 는 여기 타입 {type_name} 에서 펼칠 수 없습니다",
                             sel.pos, fragment_site=fragment_site)
                if frag.type_condition in self.schema.types and self.schema.is_composite(frag.type_condition):
                    self.current_fragments.add(sel.name)
                    previous_ctx = self.fragment_file_ctx
                    self.fragment_file_ctx = self.fragment_owners.get(sel.name, self.file)
                    self._walk_selection_set(frag.selection_set, frag.type_condition, fragment_site=True)
                    self.fragment_file_ctx = previous_ctx
                    self.current_fragments.discard(sel.name)

    def _pseudo_meta_field(self, name: str) -> S.FieldInfo | None:
        if name == "__schema":
            return S.FieldInfo(name="__schema", type=A.NonNullType(type=A.NamedType("__Schema")))
        if name == "__type":
            return S.FieldInfo(
                name="__type", type=A.NamedType("__Type"),
                args={"name": S.InputValueInfo(name="name", type=A.NonNullType(type=A.NamedType("String")))},
                arg_order=["name"])
        return None

    def _resolve_field_def(self, field: A.Field, type_name: str | None) -> S.FieldInfo | None:
        if type_name is None:
            return None
        if field.name == "__typename" and self.schema.is_composite(type_name):
            return S.FieldInfo(name="__typename", type=A.NonNullType(type=A.NamedType("String")))
        if type_name == self.schema.root_type("query") and field.name in ("__schema", "__type"):
            return self._pseudo_meta_field(field.name)
        if not self.schema.is_composite(type_name):
            return None
        if self.schema.kind(type_name) == S.UNION:
            return None
        return self.schema.find_field(type_name, field.name)

    def _walk_field(self, field: A.Field, type_name: str | None, *, fragment_site: bool = False) -> None:
        if type_name is not None and not self.schema.is_composite(type_name):
            type_name = None
        # __typename is available on every composite type
        if field.name == "__typename" and type_name is not None:
            if field.arguments:
                self.add("op-unknown-arg", f"{type_name}.__typename — 인자를 받지 않습니다", field.pos,
                         fragment_site=fragment_site)
            self._validate_directives(field.directives, {"FIELD"}, op=self.op_name,
                                      owner="__typename", fragment_site=fragment_site)
            if field.selection_set is not None:
                self.add("op-leaf-with-selection", "__typename 은 스칼라 필드라 하위 선택을 가질 수 없습니다",
                         field.pos, fragment_site=fragment_site)
            return

        field_def: S.FieldInfo | None = None
        if type_name is not None and self.schema.kind(type_name) == S.UNION:
            self.add("op-union-direct-field",
                     f"{type_name} 는 유니온이라 {field.name} 를 직접 고를 수 없습니다 — ... on Type {{ {field.name} }}",
                     field.pos, fragment_site=fragment_site)
            self._validate_directives(field.directives, {"FIELD"}, op=self.op_name,
                                      owner=field.name, fragment_site=fragment_site)
            self._walk_selection_set(field.selection_set, None, fragment_site=fragment_site)
            return
        field_def = self._resolve_field_def(field, type_name)

        if field_def is None:
            if type_name is not None:
                self.add("op-unknown-field",
                         f"{type_name} 에는 {field.name} 필드가 없습니다", field.pos,
                         fragment_site=fragment_site)
            self._validate_directives(field.directives, {"FIELD"}, op=self.op_name,
                                      owner=field.name, fragment_site=fragment_site)
            self._walk_selection_set(field.selection_set, None, fragment_site=fragment_site)
            return

        # arguments
        seen_args: set[str] = set()
        for arg in field.arguments:
            if arg.name in seen_args:
                self.add("op-duplicate-arg", f"{type_name}.{field.name}({arg.name}) — 인자를 두 번 썼습니다",
                         arg.pos, fragment_site=fragment_site)
            seen_args.add(arg.name)
            ainfo = field_def.args.get(arg.name)
            if ainfo is None:
                self.add("op-unknown-arg", f"{type_name}.{field.name} 에 없는 인자: {arg.name}",
                         arg.pos, fragment_site=fragment_site)
                continue
            if ainfo.deprecated:
                self.add("op-deprecated-arg", f"{type_name}.{field.name}({arg.name}) 는 @deprecated 되었습니다",
                         arg.pos, fragment_site=fragment_site)
            if isinstance(arg.value, A.StringValue):
                self.add("op-literal-arg",
                         f"{type_name}.{field.name}({arg.name}: \"{arg.value.value}\") — 동적 값은 변수로 넘기세요",
                         arg.pos, fragment_site=fragment_site)
            self._check_value(arg.value, ainfo.type, loc_has_default=ainfo.has_default,
                              owner=f"{type_name}.{field.name}({arg.name})", fragment_site=fragment_site)
        for aname in field_def.arg_order:
            ainfo = field_def.args[aname]
            if isinstance(ainfo.type, A.NonNullType) and not ainfo.has_default and aname not in seen_args:
                self.add("op-missing-required-arg",
                         f"{type_name}.{field.name} — 필수 인자 {aname}: {S.type_str(ainfo.type)} 가 빠졌습니다",
                         field.pos, fragment_site=fragment_site)

        if field_def.deprecated:
            self.add("op-deprecated-field",
                     f"{type_name}.{field.name} 는 @deprecated 되었습니다"
                     + (f" — {field_def.deprecated_reason}" if field_def.deprecated_reason else ""),
                     field.pos, fragment_site=fragment_site)

        self._validate_directives(field.directives, {"FIELD"}, op=self.op_name,
                                  owner=f"{type_name}.{field.name}", fragment_site=fragment_site)

        base = S.named_type(field_def.type)
        kind = self.schema.kind(base)
        if kind in (S.OBJECT, S.INTERFACE, S.UNION):
            if field.selection_set is None:
                self.add("op-composite-without-selection",
                         f"{type_name}.{field.name}: {S.type_str(field_def.type)} — 하위 선택 {{ ... }} 이 필요합니다",
                         field.pos, fragment_site=fragment_site)
            else:
                self._walk_selection_set(field.selection_set, base, fragment_site=fragment_site)
        else:
            if field.selection_set is not None:
                self.add("op-leaf-with-selection",
                         f"{type_name}.{field.name}: {S.type_str(field_def.type)} — 스칼라/enum 필드에는 하위 선택을 쓸 수 없습니다",
                         field.pos, fragment_site=fragment_site)
                self._walk_selection_set(field.selection_set, None, fragment_site=fragment_site)

    # -- overlapping fields (simplified FieldsInSetCanMerge) ----------------
    def _possible(self, type_name: str | None) -> frozenset[str]:
        if type_name is None:
            return frozenset()
        return frozenset(self.schema.possible_types(type_name))

    def _collect_entries(self, sel_set: A.SelectionSet | None, parent: str | None,
                         possible: frozenset[str], visited: frozenset[str] = frozenset()) -> list[_FieldEntry]:
        out: list[_FieldEntry] = []
        if sel_set is None:
            return out
        parent_kind = self.schema.kind(parent) if parent else None
        for sel in sel_set.selections:
            if isinstance(sel, A.Field):
                out.append(_FieldEntry(field=sel, field_def=self._resolve_field_def(sel, parent),
                                       parent=parent, parent_kind=parent_kind, possible=possible))
            elif isinstance(sel, A.InlineFragment):
                target = parent
                poss = possible
                if sel.type_condition is not None and sel.type_condition in self.schema.types:
                    target = sel.type_condition
                    poss = possible & self._possible(sel.type_condition) if possible else self._possible(sel.type_condition)
                out.extend(self._collect_entries(sel.selection_set, target, poss, visited))
            elif isinstance(sel, A.FragmentSpread):
                if sel.name in visited:
                    continue
                frag = self.fragments.get(sel.name)
                if frag is None or frag.type_condition not in self.schema.types:
                    continue
                poss = possible & self._possible(frag.type_condition) if possible else self._possible(frag.type_condition)
                out.extend(self._collect_entries(frag.selection_set, frag.type_condition, poss,
                                                 visited | {sel.name}))
        return out

    @staticmethod
    def _mutually_exclusive(a: _FieldEntry, b: _FieldEntry) -> bool:
        return (a.parent_kind == S.OBJECT and b.parent_kind == S.OBJECT and a.parent != b.parent)

    def _types_conflict(self, t1, t2) -> tuple[bool, str]:
        """graphql-core's do_types_conflict: list/non-null shape and leaf names must match."""
        if S.type_signature(t1) == S.type_signature(t2):
            return False, ""
        if S.is_list_type(t1):
            if S.is_list_type(t2):
                return self._types_conflict(location_type_inner(t1), location_type_inner(t2))
            return True, f"리스트 모양이 다릅니다 ({S.type_str(t1)} vs {S.type_str(t2)})"
        if S.is_list_type(t2):
            return True, f"리스트 모양이 다릅니다 ({S.type_str(t1)} vs {S.type_str(t2)})"
        if S.is_non_null(t1):
            if S.is_non_null(t2):
                return self._types_conflict(t1.type, t2.type)
            return True, f"NonNull 차이 ({S.type_str(t1)} vs {S.type_str(t2)})"
        if S.is_non_null(t2):
            return True, f"NonNull 차이 ({S.type_str(t1)} vs {S.type_str(t2)})"
        base_a, base_b = S.named_type(t1), S.named_type(t2)
        kind_a, kind_b = self.schema.kind(base_a), self.schema.kind(base_b)
        leaf_a = kind_a in (S.SCALAR, S.ENUM)
        leaf_b = kind_b in (S.SCALAR, S.ENUM)
        if leaf_a or leaf_b:
            return True, f"반환 타입이 {S.type_str(t1)} 와 {S.type_str(t2)} 로 다릅니다"
        return False, ""

    def _check_entries(self, entries: list[_FieldEntry], exclusive: bool = False) -> None:
        groups: dict[str, list[_FieldEntry]] = {}
        for entry in entries:
            key = entry.field.alias or entry.field.name
            groups.setdefault(key, []).append(entry)
        for resp, group in groups.items():
            for i in range(len(group)):
                for j in range(i + 1, len(group)):
                    a, b = group[i], group[j]
                    excl = exclusive or self._mutually_exclusive(a, b)
                    self._conflict_budget -= 1
                    if self._conflict_budget < 0:
                        return
                    reasons: list[str] = []
                    if a.field_def is not None and b.field_def is not None:
                        conflict, detail = self._types_conflict(a.field_def.type, b.field_def.type)
                        if conflict:
                            reasons.append(detail)
                    if not excl:
                        if a.field.name != b.field.name:
                            reasons.append(f"필드가 {a.field.name} 와 {b.field.name} 로 다릅니다")
                        elif args_signature(a.field) != args_signature(b.field):
                            reasons.append("인자가 다릅니다")
                    if reasons:
                        key = (resp, a.field.pos.start if a.field.pos else 0, b.field.pos.start if b.field.pos else 0)
                        if key not in self.conflict_seen:
                            self.conflict_seen.add(key)
                            self.add("op-field-conflict",
                                     f"응답 이름 '{resp}' — " + "; ".join(reasons), b.field.pos)
                    # merged sub-fields are compared too (shape always; names/args unless exclusive)
                    if (a.field_def is not None and b.field_def is not None
                            and a.field.selection_set is not None and b.field.selection_set is not None):
                        base_a = S.named_type(a.field_def.type)
                        base_b = S.named_type(b.field_def.type)
                        if self.schema.is_composite(base_a) and self.schema.is_composite(base_b):
                            children = []
                            children.extend(self._collect_entries(a.field.selection_set, base_a,
                                                                  self._possible(base_a)))
                            children.extend(self._collect_entries(b.field.selection_set, base_b,
                                                                  self._possible(base_b)))
                            self._check_entries(children, exclusive=excl)
            for entry in group:
                fd = entry.field_def
                if (len(group) == 1 and fd is not None and entry.field.selection_set is not None):
                    base = S.named_type(fd.type)
                    if self.schema.is_composite(base):
                        children = self._collect_entries(entry.field.selection_set, base, self._possible(base))
                        self._check_entries(children, exclusive=exclusive)

    def _check_conflicts(self, sel_set: A.SelectionSet | None, root_type: str) -> None:
        if sel_set is None:
            return
        self._conflict_budget = 50_000
        entries = self._collect_entries(sel_set, root_type, self._possible(root_type))
        self._check_entries(entries)

    # -- fragments that no operation uses ----------------------------------
    def _validate_fragment_standalone(self, frag: A.FragmentDefinition) -> None:
        self.op_name = ""
        self.var_defs = {}
        self.var_usages = []
        self.current_fragments = {frag.name}
        t = self.schema.get_type(frag.type_condition)
        if t is not None and self.schema.is_composite(frag.type_condition):
            previous_ctx = self.fragment_file_ctx
            self.fragment_file_ctx = self.fragment_owners.get(frag.name, self.file)
            self._walk_selection_set(frag.selection_set, frag.type_condition, fragment_site=True)
            self.fragment_file_ctx = previous_ctx


def validate_document(doc: A.Document, schema: S.SchemaModel, file: str = "", policy=None,
                      fragment_pool: dict | None = None, global_used_fragments: set[str] | None = None,
                      fragment_owners: dict[str, str] | None = None) -> list[Finding]:
    return DocValidator(doc, schema, file, policy=policy, fragment_pool=fragment_pool,
                        global_used_fragments=global_used_fragments,
                        fragment_owners=fragment_owners).run()
