"""Safe auto-fixes, written only to new files.

What is fixed automatically (meaning-preserving or the declared harden):
  · remove unused variable definitions and their empty ``()``
  · remove unused fragment definitions
  · give anonymous operations a deterministic name
  · clamp slicing literals / variable defaults above policy.max_list_limit
  · add the default reason to ``@deprecated`` without arguments
Everything else stays in the harden plan for a person.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import ast as A
from .audit import AuditResult, audit_bundle, compare_audits
from .bundle import Bundle, OperationFile, load_bundle_dir
from .finding import BLOCK, HOLD, NOTE, WARN
from .metrics import SLICING_ARGS
from .parser import parse_document
from .policy import Policy
from .rule_defs import RULES, SEVERITY_KO

ALLOWED_SUFFIXES = {".graphql", ".gql", ".json"}
DEFAULT_DEPRECATED_REASON = "No longer supported"


@dataclass
class PlanItem:
    rule: str
    title: str
    severity: str
    auto: bool
    count: int
    hint: str


@dataclass
class FixOutcome:
    path: str
    changes: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    before: AuditResult | None = None
    after: AuditResult | None = None
    diff: dict | None = None


def harden_plan(result: AuditResult) -> list[PlanItem]:
    items: list[PlanItem] = []
    order = {BLOCK: 0, HOLD: 1, WARN: 2, NOTE: 3}
    for rule, count in result.by_rule.items():
        info = RULES.get(rule)
        if info is None:
            continue
        items.append(PlanItem(rule=rule, title=info.title, severity=info.severity,
                              auto=info.fixable, count=count, hint=info.hint))
    items.sort(key=lambda i: (0 if i.auto else 1, order.get(i.severity, 9), i.rule))
    return items


# --------------------------------------------------------------------------- edit helpers


def _apply_edits(text: str, edits: list[tuple[int, int, str]]) -> str:
    """Apply non-overlapping edits (start, end, replacement) from the end."""
    edits = sorted(edits, key=lambda e: (e[0], e[1]), reverse=True)
    result = text
    last_start = len(text) + 1
    for start, end, replacement in edits:
        if end > last_start:
            continue  # overlapping edit — skip the later one
        result = result[:start] + replacement + result[end:]
        last_start = start
    return result


def _paren_span(text: str, first_start: int, last_end: int) -> tuple[int, int] | None:
    left = text.rfind("(", 0, first_start)
    right = text.find(")", last_end)
    if left < 0 or right < 0:
        return None
    return left, right + 1


def _spreads_in(sel_set) -> set[str]:
    out: set[str] = set()
    if sel_set is None:
        return out
    for sel in sel_set.selections:
        if isinstance(sel, A.FragmentSpread):
            out.add(sel.name)
        elif isinstance(sel, A.InlineFragment):
            out |= _spreads_in(sel.selection_set)
        elif isinstance(sel, A.Field):
            out |= _spreads_in(sel.selection_set)
    return out


def _reachable(names: set[str], pool: dict) -> set[str]:
    out: set[str] = set()
    stack = list(names)
    while stack:
        name = stack.pop()
        frag = pool.get(name)
        if frag is None:
            continue
        for spread in _spreads_in(frag.selection_set):
            if spread not in out:
                out.add(spread)
                stack.append(spread)
    return out


def _variables_in(variables_scan) -> set[str]:
    names: set[str] = set()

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

    for item in variables_scan:
        if isinstance(item, A.Directive):
            scan_directives([item])
        elif isinstance(item, A.SelectionSet):
            scan_set(item)
    return names


def _referenced_variables(op: A.OperationDefinition, pool: dict) -> set[str]:
    names = _variables_in([op.selection_set])
    frags = _spreads_in(op.selection_set)
    frags |= _reachable(frags, pool)
    for fname in frags:
        frag = pool.get(fname)
        if frag is not None:
            names |= _variables_in([frag.selection_set])
    return names


def _pascal(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", " ", name).split()
    if not cleaned:
        return "Op"
    return "".join(part[:1].upper() + part[1:] for part in cleaned)


def _first_field_name(sel_set) -> str | None:
    if sel_set is None:
        return None
    for sel in sel_set.selections:
        if isinstance(sel, A.Field) and sel.name != "__typename":
            return sel.name
        if isinstance(sel, A.InlineFragment):
            found = _first_field_name(sel.selection_set)
            if found:
                return found
    return None


def fix_operation_document(name: str, text: str, doc: A.Document, pool: dict, policy: Policy,
                           global_used_fragments: set[str]) -> tuple[str, list[str]]:
    """Return (new_text, change descriptions) for one operation document."""
    changes: list[str] = []
    edits: list[tuple[int, int, str]] = []

    # 1) unused fragments (defined in this document, used nowhere in the bundle)
    own_fragments = doc.fragments()
    doc_spreads: set[str] = set()
    for op in doc.operations():
        doc_spreads |= _spreads_in(op.selection_set)
    used_here_or_global = set(global_used_fragments) | doc_spreads | _reachable(doc_spreads, pool)
    for frag in own_fragments:
        if frag.name not in used_here_or_global and frag.pos is not None:
            edits.append((frag.pos.start, frag.pos.end, ""))
            changes.append(f"{name}: 안 쓰는 fragment {frag.name} 삭제")

    # 2) per-operation fixes
    used_names: set[str] = set()
    for op in doc.operations():
        if op.name:
            used_names.add(op.name)
    for op in doc.operations():
        referenced = _referenced_variables(op, pool)
        unused_vars = [v for v in op.variables if v.name not in referenced]
        if unused_vars and len(unused_vars) == len(op.variables):
            span = _paren_span(text, op.variables[0].pos.start, op.variables[-1].pos.end)
            if span:
                edits.append((span[0], span[1], ""))
                changes.append(f"{name}: 안 쓰는 변수 {', '.join('$' + v.name for v in unused_vars)} 삭제")
        else:
            for var in unused_vars:
                if var.pos is not None:
                    edits.append((var.pos.start, var.pos.end, ""))
                    changes.append(f"{name}: 안 쓰는 변수 ${var.name} 삭제")

        # anonymous operation → deterministic name
        if op.name is None and op.name_insert is not None:
            root = _first_field_name(op.selection_set) or "op"
            prefix = {"query": "Query", "mutation": "Mutation", "subscription": "Subscription"}.get(op.operation, "Op")
            base_name = f"{prefix}{_pascal(root)}"
            new_name = base_name
            counter = 2
            while new_name in used_names:
                new_name = f"{base_name}{counter}"
                counter += 1
            used_names.add(new_name)
            if op.shorthand:
                edits.append((op.name_insert, op.name_insert, f"query {new_name} "))
            else:
                edits.append((op.name_insert, op.name_insert, f" {new_name}"))
            changes.append(f"{name}: 익명 {op.operation} 에 이름 {new_name} 추가")

        # clamp slicing literals and variable defaults
        slicing_vars: set[str] = set()
        max_limit = policy.max_list_limit

        def clamp_args(arguments: list[A.Argument]) -> None:
            for arg in arguments:
                if arg.name not in SLICING_ARGS:
                    continue
                value = arg.value
                if isinstance(value, A.IntValue) and value.value > max_limit and value.pos is not None:
                    edits.append((value.pos.start, value.pos.end, str(max_limit)))
                    changes.append(f"{name}: {arg.name}: {value.value} → {max_limit} (max_list_limit)")
                elif isinstance(value, A.Variable):
                    slicing_vars.add(value.name)

        def walk(sel_set) -> None:
            if sel_set is None:
                return
            for sel in sel_set.selections:
                if isinstance(sel, A.Field):
                    clamp_args(sel.arguments)
                    walk(sel.selection_set)
                elif isinstance(sel, A.InlineFragment):
                    walk(sel.selection_set)

        walk(op.selection_set)
        for fname in _spreads_in(op.selection_set) | _reachable(_spreads_in(op.selection_set), pool):
            frag = pool.get(fname)
            if frag is not None:
                walk(frag.selection_set)
        for var in op.variables:
            if var.name in slicing_vars and isinstance(var.default_value, A.IntValue):
                default = var.default_value
                if default.value > max_limit and default.pos is not None:
                    edits.append((default.pos.start, default.pos.end, str(max_limit)))
                    changes.append(f"{name}: 변수 ${var.name} 기본값 {default.value} → {max_limit} (max_list_limit)")

    new_text = _apply_edits(text, edits) if edits else text
    return new_text, changes


def _iter_sdl_input_values(definition):
    """Yield (owner_label, InputValueDefinition-like, directives) for @deprecated fixes."""
    if isinstance(definition, (A.ObjectTypeDefinition, A.InterfaceTypeDefinition)):
        for field in definition.fields:
            yield f"{definition.name}.{field.name}", field.directives
            for arg in field.arguments:
                yield f"{definition.name}.{field.name}({arg.name})", arg.directives
    elif isinstance(definition, A.InputObjectTypeDefinition):
        for field in definition.fields:
            yield f"{definition.name}.{field.name}", field.directives
    elif isinstance(definition, A.EnumTypeDefinition):
        for value in definition.values:
            yield f"{definition.name}.{value.name}", value.directives
    elif isinstance(definition, A.DirectiveDefinition):
        for arg in definition.arguments:
            yield f"@{definition.name}({arg.name})", arg.directives


def fix_schema_text(text: str) -> tuple[str, list[str]]:
    try:
        doc = parse_document(text, "schema.graphql")
    except Exception:
        return text, []
    changes: list[str] = []
    edits: list[tuple[int, int, str]] = []
    for definition in doc.definitions:
        for label, directives in _iter_sdl_input_values(definition):
            for directive in directives:
                if directive.name != "deprecated":
                    continue
                if directive.arguments:
                    has_reason = any(a.name == "reason" for a in directive.arguments)
                    if has_reason:
                        continue
                if directive.pos is None:
                    continue
                slice_text = text[directive.pos.start:directive.pos.end]
                if slice_text.strip() != "@deprecated":
                    continue
                edits.append((directive.pos.end, directive.pos.end,
                              f'(reason: "{DEFAULT_DEPRECATED_REASON}")'))
                changes.append(f"schema.graphql: {label} @deprecated 에 기본 reason 추가")
    if not edits:
        return text, []
    return _apply_edits(text, edits), changes


def fix_bundle(bundle: Bundle, out_dir: str | Path) -> FixOutcome:
    """Write auto-fixed copies into a new folder, then re-audit and compare."""
    out_path = Path(out_dir)
    if out_path.exists():
        if not out_path.is_dir() or any(out_path.iterdir()):
            raise FileExistsError(f"출력 폴더가 이미 있고 비어 있지 않습니다: {out_path}")
    before = audit_bundle(bundle)

    # shared fragment pool + global used set for unused-fragment decisions
    pool: dict[str, A.FragmentDefinition] = {}
    parsed: list[tuple[OperationFile, A.Document]] = []
    for op_file in bundle.operations:
        try:
            doc = parse_document(op_file.text, op_file.name)
        except Exception:
            continue
        parsed.append((op_file, doc))
        for frag in doc.fragments():
            pool.setdefault(frag.name, frag)
    used: set[str] = set()
    for _, doc in parsed:
        spreads: set[str] = set()
        for op in doc.operations():
            spreads |= _spreads_in(op.selection_set)
        used |= spreads | _reachable(spreads, pool)

    changes: list[str] = []
    new_schema_text = bundle.schema_text
    if bundle.schema_text is not None:
        new_schema_text, schema_changes = fix_schema_text(bundle.schema_text)
        changes.extend(schema_changes)
    new_ops: list[OperationFile] = []
    parsed_by_name = {op_file.name: doc for op_file, doc in parsed}
    for op_file in bundle.operations:
        doc = parsed_by_name.get(op_file.name)
        if doc is None:
            new_ops.append(OperationFile(name=op_file.name, text=op_file.text))
            continue
        new_text, op_changes = fix_operation_document(op_file.name, op_file.text, doc, pool,
                                                      before.policy, used)
        changes.extend(op_changes)
        new_ops.append(OperationFile(name=op_file.name, text=new_text))

    out_path.mkdir(parents=True, exist_ok=True)
    if new_schema_text is not None:
        (out_path / "schema.graphql").write_text(new_schema_text, encoding="utf-8")
    if new_ops:
        ops_dir = out_path / "operations"
        ops_dir.mkdir(parents=True, exist_ok=True)
        for op_file in new_ops:
            target = ops_dir / op_file.name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(op_file.text, encoding="utf-8")
    if bundle.baseline_text is not None:
        (out_path / "baseline.graphql").write_text(bundle.baseline_text, encoding="utf-8")
    if bundle.has_policy_file and bundle.policy_text is not None:
        (out_path / "policy.json").write_text(bundle.policy_text, encoding="utf-8")

    fixed = Bundle()
    load_bundle_dir(fixed, out_path)
    after = audit_bundle(fixed)
    diff = compare_audits(before, after)
    skipped = [f"{RULES[r].title} ({after.by_rule.get(r, 0)}건)"
               for r in sorted(after.by_rule)
               if not RULES[r].fixable and RULES[r].severity in (BLOCK, HOLD, WARN)]
    return FixOutcome(path=str(out_path), changes=changes, skipped=skipped,
                      before=before, after=after, diff=diff)


def verification_plan(bundle: Bundle) -> list[str]:
    """What a team should run outside this tool (we never execute these)."""
    return [
        "1. graphql-core·graphql-js 로 스키마·문서를 파싱·검증해 같은 결과인지 확인 (이 도구는 실행하지 않음)",
        "2. 서버의 실제 깊이·복잡도 제한(또는 Apollo Router demand control)을 enforce 전에 measure 모드로 비용 분포를 본다",
        "3. 리졸버의 N+1(DataLoader)과 실제 응답 크기는 코드·트레이싱으로 확인한다 — 이 도구는 정적으로만 추정한다",
        "4. 기준선 대비 breaking 변화는 클라이언트 팀과 함께 graphql-inspector·hive schema check 로 교차 확인한다",
        "5. 운영에서는 introspection 을 끄고(introspection: false), 지속 쿼리(persisted queries)나 한도를 함께 건다",
    ]
