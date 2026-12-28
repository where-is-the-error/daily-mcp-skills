"""Breaking-change diff between a baseline schema and the new schema.

Classification follows the covariant-output / contravariant-input rule:
  · output (fields): NonNull → nullable is breaking; nullable → NonNull is compatible
  · input (arguments, input fields): nullable → NonNull is breaking unless a default
    value exists; NonNull → nullable is compatible
  · adding a field/type is compatible; removing one is breaking
  · adding a required argument/input field is breaking
  · enum values / union members: removed is breaking, added is dangerous
"""

from __future__ import annotations

from dataclasses import dataclass

from . import ast as A
from . import schema as S
from .validate import location_type_inner, render_value

BREAKING = "breaking"
DANGEROUS = "dangerous"
COMPATIBLE = "compatible"
KIND_KO = {BREAKING: "breaking", DANGEROUS: "dangerous", COMPATIBLE: "compatible"}


@dataclass
class Change:
    rule: str
    kind: str
    target: str
    message: str
    line: int = 1
    col: int = 1

    def to_dict(self) -> dict:
        return {"rule": self.rule, "kind": self.kind, "target": self.target, "message": self.message,
                "line": self.line, "col": self.col}


def compare_output(old, new, schema: S.SchemaModel | None = None) -> tuple[str, str]:
    """Return (status, detail); status: same · compatible · breaking."""
    if S.type_signature(old) == S.type_signature(new):
        return "same", ""
    old_nn, new_nn = S.is_non_null(old), S.is_non_null(new)
    if old_nn and new_nn:
        return compare_output(old.type, new.type, schema)
    if old_nn and not new_nn:
        status, detail = compare_output(old.type, new, schema)
        if status == "breaking":
            return status, detail
        return "breaking", f"NonNull → nullable ({S.type_str(old)} → {S.type_str(new)})"
    if new_nn and not old_nn:
        status, detail = compare_output(old, new.type, schema)
        if status == "breaking":
            return status, detail
        return "compatible", f"nullable → NonNull ({S.type_str(old)} → {S.type_str(new)})"
    old_list, new_list = S.is_list_type(old), S.is_list_type(new)
    if old_list and new_list:
        return compare_output(location_type_inner(old), location_type_inner(new), schema)
    if old_list != new_list:
        return "breaking", f"리스트 모양 변경 ({S.type_str(old)} → {S.type_str(new)})"
    # both named
    old_name, new_name = S.named_type(old), S.named_type(new)
    if old_name == new_name:
        return "same", ""
    if (schema is not None and schema.is_abstract(old_name) and schema.kind(new_name) == S.OBJECT
            and new_name in schema.possible_types(old_name)):
        return "compatible", f"추상 타입을 구현 타입으로 좁힘 ({S.type_str(old)} → {S.type_str(new)})"
    return "breaking", f"타입 변경 ({S.type_str(old)} → {S.type_str(new)})"


def compare_input(old, new) -> tuple[str, str]:
    """Return (status, detail); status: same · compatible · tightened · changed."""
    if S.type_signature(old) == S.type_signature(new):
        return "same", ""
    old_nn, new_nn = S.is_non_null(old), S.is_non_null(new)
    if old_nn and new_nn:
        return compare_input(old.type, new.type)
    if old_nn and not new_nn:
        status, detail = compare_input(old.type, new)
        if status == "same":
            return "compatible", f"NonNull → nullable ({S.type_str(old)} → {S.type_str(new)})"
        return status, detail
    if new_nn and not old_nn:
        status, detail = compare_input(old, new.type)
        if status == "same":
            return "tightened", f"nullable → NonNull ({S.type_str(old)} → {S.type_str(new)})"
        return status, detail
    old_list, new_list = S.is_list_type(old), S.is_list_type(new)
    if old_list and new_list:
        return compare_input(location_type_inner(old), location_type_inner(new))
    if old_list != new_list:
        return "changed", f"리스트 모양 변경 ({S.type_str(old)} → {S.type_str(new)})"
    return "changed", f"타입 변경 ({S.type_str(old)} → {S.type_str(new)})"


def compare_schemas(base: S.SchemaModel, new: S.SchemaModel) -> list[Change]:
    changes: list[Change] = []

    def add(rule: str, kind: str, target: str, message: str, pos=None) -> None:
        changes.append(Change(rule=rule, kind=kind, target=target, message=message,
                              line=pos.line if pos else 1, col=pos.col if pos else 1))

    # roots
    for op in ("query", "mutation", "subscription"):
        b, n = base.roots.get(op), new.roots.get(op)
        if b == n:
            continue
        if b is None:
            add("diff-compatible-change", COMPATIBLE, f"schema.{op}", f"{op} 루트 추가: {n}")
        else:
            add("diff-root-changed", BREAKING, f"schema.{op}",
                f"{op} 루트 변경: {b} → {n or '없음'}")

    def compare_arg_lists(owner: str, old_args: dict, old_order: list, new_args: dict, new_order: list,
                          pos=None) -> None:
        for aname in old_order:
            ba = old_args[aname]
            na = new_args.get(aname)
            target = f"{owner}({aname})"
            if na is None:
                add("diff-arg-removed", BREAKING, target, f"{target} 인자 삭제", pos)
                continue
            status, detail = compare_input(ba.type, na.type)
            if status == "changed":
                add("diff-arg-type-changed", BREAKING, target, f"{target}: {detail}", pos)
            elif status == "tightened":
                if not na.has_default:
                    add("diff-arg-made-required", BREAKING, target,
                        f"{target} 가 필수가 되었습니다: {detail} (기본값 없음)", pos)
                else:
                    add("diff-compatible-change", COMPATIBLE, target,
                        f"{target}: {detail} + 기본값 있음", pos)
            elif status == "compatible":
                add("diff-compatible-change", COMPATIBLE, target, f"{target}: {detail}", pos)
            if status in ("changed", "tightened"):
                continue
            if ba.has_default and not na.has_default:
                add("diff-default-removed", DANGEROUS, target, f"{target} 기본값 삭제", pos)
            elif not ba.has_default and na.has_default:
                add("diff-compatible-change", COMPATIBLE, target, f"{target} 기본값 추가", pos)
            elif ba.has_default and na.has_default and render_value(ba.default) != render_value(na.default):
                add("diff-default-removed", DANGEROUS, target,
                    f"{target} 기본값 변경: {render_value(ba.default)} → {render_value(na.default)}", pos)
        for aname in new_order:
            if aname in old_args:
                continue
            na = new_args[aname]
            target = f"{owner}({aname})"
            if isinstance(na.type, A.NonNullType) and not na.has_default:
                add("diff-required-arg-added", BREAKING, target, f"{target} 필수 인자 추가: {S.type_str(na.type)}", pos)
            else:
                add("diff-compatible-change", COMPATIBLE, target, f"{target} 인자 추가: {S.type_str(na.type)}", pos)

    for t in base.user_types():
        nt = new.types.get(t.name)
        if nt is None or nt.builtin:
            add("diff-type-removed", BREAKING, t.name, f"타입 {t.name} 삭제", t.pos)
            continue
        if nt.kind != t.kind:
            add("diff-type-kind-changed", BREAKING, t.name,
                f"타입 {t.name} 종류 변경: {S.KIND_KO.get(t.kind, t.kind)} → {S.KIND_KO.get(nt.kind, nt.kind)}", nt.pos)
            continue

        if t.kind in (S.OBJECT, S.INTERFACE):
            for fname in t.field_order:
                bf = t.fields[fname]
                nf = nt.fields.get(fname)
                target = f"{t.name}.{fname}"
                if nf is None:
                    add("diff-field-removed", BREAKING, target, f"{target} 삭제", bf.pos)
                    continue
                status, detail = compare_output(bf.type, nf.type, new)
                if status == "breaking":
                    rule = "diff-output-made-nullable" if detail.startswith("NonNull → nullable") else "diff-field-type-changed"
                    add(rule, BREAKING, target, f"{target}: {detail}", nf.pos)
                elif status == "compatible":
                    add("diff-compatible-change", COMPATIBLE, target, f"{target}: {detail}", nf.pos)
                if not bf.deprecated and nf.deprecated:
                    add("diff-field-deprecated", COMPATIBLE, target,
                        f"{target} 가 @deprecated 되었습니다" + (f" — {nf.deprecated_reason}" if nf.deprecated_reason else ""),
                        nf.pos)
                elif bf.deprecated and not nf.deprecated:
                    add("diff-compatible-change", COMPATIBLE, target, f"{target} @deprecated 해제", nf.pos)
                compare_arg_lists(target, bf.args, bf.arg_order, nf.args, nf.arg_order, nf.pos)
            for fname in nt.field_order:
                if fname not in t.fields:
                    add("diff-compatible-change", COMPATIBLE, f"{t.name}.{fname}",
                        f"{t.name}.{fname} 필드 추가: {S.type_str(nt.fields[fname].type)}", nt.fields[fname].pos)
            removed_ifaces = [i for i in t.interfaces if i not in nt.interfaces]
            for i in removed_ifaces:
                add("diff-interface-removed", BREAKING, f"{t.name} implements {i}",
                    f"{t.name} 에서 인터페이스 {i} 제거", nt.pos)
            for i in nt.interfaces:
                if i not in t.interfaces:
                    add("diff-compatible-change", COMPATIBLE, f"{t.name} implements {i}",
                        f"{t.name} 에 인터페이스 {i} 추가", nt.pos)

        elif t.kind == S.INPUT_OBJECT:
            for fname in t.field_order:
                bf = t.fields[fname]
                nf = nt.fields.get(fname)
                target = f"{t.name}.{fname}"
                if nf is None:
                    add("diff-input-field-removed", BREAKING, target, f"{target} 삭제", bf.pos)
                    continue
                status, detail = compare_input(bf.type, nf.type)
                if status == "changed":
                    add("diff-input-field-type-changed", BREAKING, target, f"{target}: {detail}", nf.pos)
                elif status == "tightened":
                    if not nf.has_default:
                        add("diff-input-field-made-required", BREAKING, target,
                            f"{target} 가 필수가 되었습니다: {detail} (기본값 없음)", nf.pos)
                    else:
                        add("diff-compatible-change", COMPATIBLE, target, f"{target}: {detail} + 기본값 있음", nf.pos)
                elif status == "compatible":
                    add("diff-compatible-change", COMPATIBLE, target, f"{target}: {detail}", nf.pos)
                if status in ("changed", "tightened"):
                    continue
                if bf.has_default and not nf.has_default:
                    add("diff-default-removed", DANGEROUS, target, f"{target} 기본값 삭제", nf.pos)
                elif not bf.has_default and nf.has_default:
                    add("diff-compatible-change", COMPATIBLE, target, f"{target} 기본값 추가", nf.pos)
                elif bf.has_default and nf.has_default and render_value(bf.default) != render_value(nf.default):
                    add("diff-default-removed", DANGEROUS, target,
                        f"{target} 기본값 변경: {render_value(bf.default)} → {render_value(nf.default)}", nf.pos)
            for fname in nt.field_order:
                if fname in t.fields:
                    continue
                nf = nt.fields[fname]
                target = f"{t.name}.{fname}"
                if isinstance(nf.type, A.NonNullType) and not nf.has_default:
                    add("diff-required-input-field-added", BREAKING, target,
                        f"{target} 필수 input 필드 추가: {S.type_str(nf.type)}", nf.pos)
                else:
                    add("diff-compatible-change", COMPATIBLE, target,
                        f"{target} input 필드 추가: {S.type_str(nf.type)}", nf.pos)

        elif t.kind == S.ENUM:
            for vname in t.enum_order:
                if vname not in nt.enum_values:
                    add("diff-enum-value-removed", BREAKING, f"{t.name}.{vname}", f"{t.name}.{vname} enum 값 삭제",
                        t.enum_values[vname].pos)
            for vname in nt.enum_order:
                if vname not in t.enum_values:
                    add("diff-enum-value-added", DANGEROUS, f"{t.name}.{vname}",
                        f"{t.name}.{vname} enum 값 추가", nt.enum_values[vname].pos)

        elif t.kind == S.UNION:
            for member in t.union_types:
                if member not in nt.union_types:
                    add("diff-union-member-removed", BREAKING, f"{t.name} | {member}",
                        f"유니온 {t.name} 에서 {member} 제거", nt.pos)
            for member in nt.union_types:
                if member not in t.union_types:
                    add("diff-union-member-added", DANGEROUS, f"{t.name} | {member}",
                        f"유니온 {t.name} 에 {member} 추가", nt.pos)

    # added types
    for nt in new.user_types():
        if nt.name not in base.types:
            add("diff-compatible-change", COMPATIBLE, nt.name,
                f"타입 {nt.name} 추가 ({S.KIND_KO.get(nt.kind, nt.kind)})", nt.pos)

    # directives (user-defined only)
    for d in base.directives.values():
        if d.builtin:
            continue
        nd = new.directives.get(d.name)
        if nd is None or nd.builtin:
            add("diff-directive-removed", BREAKING, f"@{d.name}", f"디렉티브 @{d.name} 삭제", d.pos)
            continue
        for loc in d.locations:
            if loc not in nd.locations:
                add("diff-directive-location-removed", BREAKING, f"@{d.name} on {loc}",
                    f"@{d.name} 의 허용 위치 {loc} 삭제", nd.pos)
        for loc in nd.locations:
            if loc not in d.locations:
                add("diff-compatible-change", COMPATIBLE, f"@{d.name} on {loc}",
                    f"@{d.name} 에 허용 위치 {loc} 추가", nd.pos)
        compare_arg_lists(f"@{d.name}", d.args, d.arg_order, nd.args, nd.arg_order, nd.pos)
    for nd in new.directives.values():
        if nd.builtin or nd.name in base.directives:
            continue
        add("diff-compatible-change", COMPATIBLE, f"@{nd.name}", f"디렉티브 @{nd.name} 추가", nd.pos)

    return changes
