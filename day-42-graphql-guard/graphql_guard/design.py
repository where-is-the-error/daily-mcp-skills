"""Schema design rules (Apollo graphql-schema guidance) and reachability."""

from __future__ import annotations

import re

from . import ast as A
from . import schema as S
from .finding import Finding, make_finding
from .metrics import SLICING_ARGS

CAMEL = re.compile(r"^[a-z][A-Za-z0-9]*$")
PASCAL = re.compile(r"^[A-Z][A-Za-z0-9]*$")
UPPER_SNAKE = re.compile(r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*$")
PAGEINFO_FIELDS = ("hasNextPage", "hasPreviousPage", "startCursor", "endCursor")


def _desc_present(text: str | None) -> bool:
    return bool(text and text.strip())


def _has_list(node) -> bool:
    if isinstance(node, A.ListType):
        return True
    if isinstance(node, (A.NonNullType,)):
        return _has_list(node.type)
    return False


def _is_list_return(node) -> bool:
    node = S.strip_non_null(node)
    return isinstance(node, A.ListType)


def _list_is_strict(node) -> bool:
    """[Type!]! — NonNull list of NonNull items."""
    if not isinstance(node, A.NonNullType):
        return False
    inner = node.type
    if not isinstance(inner, A.ListType):
        return False
    return isinstance(inner.type, A.NonNullType)


def _slicing_arg(field: S.FieldInfo) -> str | None:
    for name in field.arg_order:
        if name in SLICING_ARGS:
            return name
    return None


def design_findings(schema: S.SchemaModel) -> list[Finding]:
    out: list[Finding] = []

    def add(rule: str, message: str, *, file: str = "schema.graphql", pos=None) -> None:
        out.append(make_finding(rule, message, file=file,
                                line=pos.line if pos else 1, col=pos.col if pos else 1))

    mutation_root = schema.roots.get("mutation")
    for t in schema.user_types():
        file = t.file
        # naming
        if t.kind == S.ENUM:
            if not PASCAL.match(t.name):
                add("design-enum-name-style", f"enum {t.name} — PascalCase 가 아닙니다", file=file, pos=t.pos)
        elif not PASCAL.match(t.name):
            add("design-type-name-style", f"{S.KIND_KO.get(t.kind, t.kind)} {t.name} — PascalCase 가 아닙니다",
                file=file, pos=t.pos)
        if not _desc_present(t.description):
            add("design-type-no-description", f"{S.KIND_KO.get(t.kind, t.kind)} {t.name} — 설명(description)이 없습니다",
                file=file, pos=t.pos)

        if t.kind in (S.OBJECT, S.INTERFACE):
            if t.name.endswith("Connection"):
                if "edges" not in t.fields:
                    add("design-connection-no-edges", f"{t.name} — Connection 타입에 edges 가 없습니다",
                        file=file, pos=t.pos)
                if "pageInfo" not in t.fields:
                    add("design-connection-no-pageinfo", f"{t.name} — Connection 타입에 pageInfo 가 없습니다",
                        file=file, pos=t.pos)
            if t.name == "PageInfo" or t.name.endswith("PageInfo"):
                missing = [f for f in PAGEINFO_FIELDS if f not in t.fields]
                if missing:
                    add("design-pageinfo-missing-fields",
                        f"{t.name} — PageInfo 필수 필드가 빠졌습니다: {', '.join(missing)}", file=file, pos=t.pos)

            for fname in t.field_order:
                f = t.fields[fname]
                fpos = f.pos
                if not _desc_present(f.description):
                    add("design-field-no-description", f"{t.name}.{fname} — 설명이 없습니다", file=file, pos=fpos)
                if not CAMEL.match(fname):
                    add("design-field-name-style", f"{t.name}.{fname} — lowerCamelCase 가 아닙니다", file=file, pos=fpos)
                if _has_list(f.type) and not _list_is_strict(f.type):
                    add("design-list-nullability",
                        f"{t.name}.{fname}: {S.type_str(f.type)} — 리스트는 [Type!]! 꼴이어야 합니다", file=file, pos=fpos)
                if _is_list_return(f.type) and _slicing_arg(f) is None:
                    connection_list = t.name.endswith("Connection") and fname in ("edges", "nodes")
                    if not connection_list:
                        add("design-list-no-pagination",
                            f"{t.name}.{fname}: {S.type_str(f.type)} — 목록 필드에 first/last/limit 같은 페이지네이션 인자가 없습니다",
                            file=file, pos=fpos)
                if fname == "id":
                    base = S.named_type(f.type)
                    if base != "ID" or not S.is_non_null(f.type):
                        add("design-id-field-type", f"{t.name}.id: {S.type_str(f.type)} — id 필드는 ID! 로 두세요",
                            file=file, pos=fpos)
                if f.deprecated and not (f.deprecated_reason or "").strip():
                    add("design-deprecated-no-reason", f"{t.name}.{fname} — @deprecated 에 reason 이 없습니다",
                        file=file, pos=fpos)
                for aname in f.arg_order:
                    arg = f.args[aname]
                    if not _desc_present(arg.description):
                        add("design-arg-no-description", f"{t.name}.{fname}({aname}) — 인자 설명이 없습니다",
                            file=file, pos=arg.pos)
                    if not CAMEL.match(aname):
                        add("design-arg-name-style", f"{t.name}.{fname}({aname}) — lowerCamelCase 가 아닙니다",
                            file=file, pos=arg.pos)
                    if arg.deprecated and not (arg.deprecated_reason or "").strip():
                        add("design-deprecated-no-reason",
                            f"{t.name}.{fname}({aname}) — @deprecated 에 reason 이 없습니다", file=file, pos=arg.pos)
                if t.name == mutation_root:
                    if len(f.arg_order) != 1 or f.arg_order[0] != "input":
                        add("design-mutation-single-input",
                            f"{t.name}.{fname} — 단일 input 인자 패턴(mutation(input: XxxInput!))이 아닙니다",
                            file=file, pos=fpos)
                    ret_kind = schema.kind(S.named_type(f.type))
                    if ret_kind in (S.SCALAR, S.ENUM):
                        add("design-mutation-return-scalar",
                            f"{t.name}.{fname}: {S.type_str(f.type)} — 뮤테이션이 스칼라/enum 만 돌려줍니다",
                            file=file, pos=fpos)

        elif t.kind == S.INPUT_OBJECT:
            for fname in t.field_order:
                f = t.fields[fname]
                if not _desc_present(f.description):
                    add("design-input-field-no-description", f"{t.name}.{fname} — 설명이 없습니다",
                        file=file, pos=f.pos)
                if not CAMEL.match(fname):
                    add("design-input-field-name-style", f"{t.name}.{fname} — lowerCamelCase 가 아닙니다",
                        file=file, pos=f.pos)
                if getattr(f, "deprecated", False) and not (getattr(f, "deprecated_reason", None) or "").strip():
                    add("design-deprecated-no-reason", f"{t.name}.{fname} — @deprecated 에 reason 이 없습니다",
                        file=file, pos=f.pos)

        elif t.kind == S.ENUM:
            for vname in t.enum_order:
                v = t.enum_values[vname]
                if not UPPER_SNAKE.match(vname):
                    add("design-enum-value-style", f"{t.name}.{vname} — UPPER_SNAKE_CASE 가 아닙니다",
                        file=file, pos=v.pos)
                if not _desc_present(v.description):
                    add("design-enum-value-no-description", f"{t.name}.{vname} — 설명이 없습니다",
                        file=file, pos=v.pos)
                if v.deprecated and not (v.deprecated_reason or "").strip():
                    add("design-deprecated-no-reason", f"{t.name}.{vname} — @deprecated 에 reason 이 없습니다",
                        file=file, pos=v.pos)

    # reachability from the root operation types
    reachable: set[str] = set()
    stack = [schema.roots[op] for op in ("query", "mutation", "subscription") if schema.roots.get(op)]
    while stack:
        name = stack.pop()
        if name in reachable or name not in schema.types:
            continue
        info = schema.types[name]
        if info.builtin or name.startswith("__"):
            continue
        reachable.add(name)
        if info.kind in (S.OBJECT, S.INTERFACE):
            for f in info.fields.values():
                stack.append(S.named_type(f.type))
                for arg in f.args.values():
                    stack.append(S.named_type(arg.type))
            if info.kind == S.INTERFACE:
                stack.extend(schema.possible_types(name))
        elif info.kind == S.UNION:
            stack.extend(info.union_types)
        elif info.kind == S.INPUT_OBJECT:
            for f in info.fields.values():
                stack.append(S.named_type(f.type))
    for t in schema.user_types():
        if t.name not in reachable:
            add("design-unused-type", f"{t.name} — 루트에서 필드·인자·인터페이스·유니온을 따라가도 닿지 않습니다",
                file=t.file, pos=t.pos)
    return out


def unused_types(schema: S.SchemaModel) -> list[str]:
    findings = design_findings(schema)
    out = []
    for f in findings:
        if f.rule == "design-unused-type":
            out.append(f.message.split(" — ")[0])
    return out
