"""자동 수정 — 뜻이 그대로인 것만 새 파일에 쓴다.

사실을 지어내지 않고 기계적으로 정해지는 것만 고친다:
  BOM 제거 · Effect 대소문자(allow→Allow) · 액션 앞뒤 공백 · 서비스 접두사 소문자 ·
  액션 이름 정본 대소문자(s3:getobject→s3:GetObject) · 같은 문장의 중복 액션·리소스 제거 ·
  조건 연산자 대소문자.
고친 뒤 **뜻 지문**(문장별 효과·펼친 액션 집합·리소스·주체·조건)을 전후로 비교해
같을 때만 쓴다. 원본은 건드리지 않고 `--out` 이 이미 있으면 거부한다.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .actions import ActionDB, get_db, parse_pattern
from .audit import AuditComparison, AuditResult, audit_policy, compare_audits
from .conditions import parse_operator
from .jsonpos import JsonPosError
from .policy import PolicyDoc, expand_actions_of, load_text

VARIABLE_RE = re.compile(r"\$\{[^}]*\}")


@dataclass
class FixChange:
    rule: str
    detail: str
    line: int | None = None
    stmt: int | None = None


@dataclass
class FixPlan:
    changes: list[FixChange] = field(default_factory=list)
    new_text: str | None = None
    meaning_preserved: bool = True
    reason: str = ""
    before_fingerprint_len: int = 0
    after_fingerprint_len: int = 0


@dataclass
class FixResult:
    path: str
    changes: list[FixChange]
    before: AuditResult
    after: AuditResult
    comparison: AuditComparison
    fixed_doc: PolicyDoc


def _dump(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def meaning_fingerprint(doc: PolicyDoc, db: ActionDB) -> list[Any]:
    """문장 하나하나의 뜻 — 효과·펼친 액션 집합·리소스·주체·조건."""
    rows: list[Any] = []
    for st in doc.statements:
        plain = st.plain()
        if not isinstance(plain, dict):
            rows.append(("raw", json.dumps(plain, sort_keys=True, ensure_ascii=False, default=str)))
            continue
        effect = str(plain.get("Effect", "")).strip().lower()
        if "NotAction" in plain:
            ak = "NotAction"
        elif "Action" in plain:
            ak = "Action"
        else:
            ak = ""
        if db.list:
            actions = tuple(sorted(expand_actions_of(st, db)))
        else:
            actions = tuple(sorted(a.strip().lower() for a in st.action_values()))
        if "NotResource" in plain:
            rk = "NotResource"
        elif "Resource" in plain:
            rk = "Resource"
        else:
            rk = ""
        resources = tuple(sorted({r.strip() for r in st.resource_values()}))
        principal = json.dumps(
            {"P": plain.get("Principal")} if "Principal" in plain else
            ({"NP": plain.get("NotPrincipal")} if "NotPrincipal" in plain else None),
            sort_keys=True, ensure_ascii=False, default=str,
        )
        cond = plain.get("Condition")
        cond_norm: Any = None
        if isinstance(cond, dict):
            cond_norm = []
            for op, block in cond.items():
                info = parse_operator(op)
                op_key = info.canonical.lower() if info.valid else op.strip().lower()
                if isinstance(block, dict):
                    for key, value in block.items():
                        cond_norm.append((op_key, key, json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)))
                else:
                    cond_norm.append((op_key, json.dumps(block, sort_keys=True, ensure_ascii=False, default=str)))
            cond_norm.sort(key=lambda x: json.dumps(x, ensure_ascii=False))
            cond_norm = tuple(cond_norm)
        elif cond is not None:
            cond_norm = json.dumps(cond, sort_keys=True, ensure_ascii=False, default=str)
        rows.append((effect, ak, actions, rk, resources, principal, cond_norm))
    return sorted(rows, key=lambda r: json.dumps(r, ensure_ascii=False, default=str))


def _fix_action_value(value: Any, changes: list[FixChange], line: int | None, idx: int,
                      db: ActionDB) -> Any:
    single = isinstance(value, str)
    if single:
        items: list[Any] = [value]
    elif isinstance(value, list):
        items = list(value)
    else:
        return value
    out: list[Any] = []
    seen: set[str] = set()
    changed = False
    for item in items:
        if not isinstance(item, str):
            out.append(item)
            continue
        text = item
        if text != text.strip():
            text = text.strip()
            changes.append(FixChange("act-whitespace", f"{item!r} → {text!r}", line, idx))
            changed = True
        pat = parse_pattern(text)
        if pat.valid and not pat.is_all:
            service, action = pat.service, pat.action
            service_fixed = text.split(":", 1)[0].lower() if ":" in text else pat.service
            if service_fixed != text.split(":", 1)[0]:
                changes.append(FixChange("act-service-case", f"{text} → {service_fixed}:{action}", line, idx))
                changed = True
                text = f"{service_fixed}:{action}"
            if not pat.has_wildcard and db.list:
                entry = db.lookup(f"{service}:{action}")
                if entry and entry.name != text and not (
                        len(action) == len(entry.action) and action.lower() == entry.action.lower()
                        and action[1:] == entry.action[1:]):
                    changes.append(FixChange("act-action-case", f"{text} → {entry.name}", line, idx))
                    text = entry.name
                    changed = True
        key = text.lower()
        if key in seen:
            changes.append(FixChange("act-duplicate", f"{text!r} 중복 제거", line, idx))
            changed = True
            continue
        seen.add(key)
        out.append(text)
    if not changed:
        return value
    if single and len(out) == 1:
        return out[0]
    return out


def _fix_resource_value(value: Any, changes: list[FixChange], line: int | None, idx: int) -> Any:
    single = isinstance(value, str)
    if single:
        items: list[Any] = [value]
    elif isinstance(value, list):
        items = list(value)
    else:
        return value
    out: list[Any] = []
    seen: set[str] = set()
    changed = False
    for item in items:
        if not isinstance(item, str):
            out.append(item)
            continue
        text = item
        if text != text.strip():
            text = text.strip()
            changes.append(FixChange("res-whitespace", f"{item!r} → {text!r}", line, idx))
            changed = True
        key = VARIABLE_RE.sub("X", text)
        if key in seen:
            changes.append(FixChange("res-duplicate", f"{text!r} 중복 제거", line, idx))
            changed = True
            continue
        seen.add(key)
        out.append(text)
    if not changed:
        return value
    if single and len(out) == 1:
        return out[0]
    return out


def _fix_condition_operators(cond: Any, changes: list[FixChange], line: int | None, idx: int) -> Any:
    if not isinstance(cond, dict):
        return cond
    new_cond: dict[str, Any] = {}
    changed = False
    for op, block in cond.items():
        info = parse_operator(op)
        target = op
        if info.valid and not info.case_ok and info.canonical not in cond:
            target = info.canonical
            changes.append(FixChange("cond-operator-case", f"{op} → {target}", line, idx))
            changed = True
        new_cond[target] = block
    return new_cond if changed else cond


def plan_fixes(doc: PolicyDoc, db: ActionDB | None = None) -> FixPlan:
    database = db if db is not None else get_db()
    if doc.parse_error is not None:
        raise ValueError(f"JSON 이 깨져 있어 고칠 수 없다: {doc.parse_error}")
    if doc.root is None or doc.root.kind != "object":
        raise ValueError("최상위가 JSON 객체가 아니어서 고칠 수 없다")
    data = copy.deepcopy(doc.root.to_plain())
    changes: list[FixChange] = []
    if doc.had_bom:
        changes.append(FixChange("doc-bom", "앞의 UTF-8 BOM 제거", 1))

    raw_statements = data.get("Statement")
    if isinstance(raw_statements, list):
        stmt_list: list[Any] = raw_statements
    elif isinstance(raw_statements, dict):
        stmt_list = [raw_statements]
    else:
        stmt_list = []

    for i, stmt in enumerate(stmt_list):
        if not isinstance(stmt, dict):
            continue
        line = stmt_list_line = doc.statements[i].line if i < len(doc.statements) else None
        eff = stmt.get("Effect")
        if isinstance(eff, str) and eff not in ("Allow", "Deny") \
                and eff.strip().lower() in ("allow", "deny"):
            canon = eff.strip().capitalize()
            changes.append(FixChange("stmt-effect-case", f"{eff!r} → {canon!r}", stmt_list_line, i))
            stmt["Effect"] = canon
        for key in ("Action", "NotAction"):
            if key in stmt:
                stmt[key] = _fix_action_value(stmt[key], changes, line, i, database)
        for key in ("Resource", "NotResource"):
            if key in stmt:
                stmt[key] = _fix_resource_value(stmt[key], changes, line, i)
        if "Condition" in stmt:
            stmt["Condition"] = _fix_condition_operators(stmt["Condition"], changes, line, i)

    plan = FixPlan(changes=changes)
    before_fp = meaning_fingerprint(doc, database)
    plan.before_fingerprint_len = len(before_fp)
    if not changes:
        plan.new_text = None
        plan.after_fingerprint_len = len(before_fp)
        return plan
    new_text = _dump(data)
    try:
        fixed_doc = load_text(new_text, name=doc.name, kind=doc.kind_declared, context=doc.context_resolved)
    except (JsonPosError, ValueError) as exc:  # pragma: no cover - 방어
        plan.meaning_preserved = False
        plan.reason = f"고친 문서를 다시 읽지 못했다: {exc}"
        return plan
    after_fp = meaning_fingerprint(fixed_doc, database)
    plan.after_fingerprint_len = len(after_fp)
    if after_fp != before_fp:
        plan.meaning_preserved = False
        plan.reason = "고친 문서의 뜻 지문이 달라졌다 — 쓰지 않는다"
        return plan
    plan.new_text = new_text
    return plan


def write_fixed(doc: PolicyDoc, out_path: str | Path, db: ActionDB | None = None) -> FixResult:
    database = db if db is not None else get_db()
    out = Path(out_path).expanduser()
    if out.exists():
        raise FileExistsError(f"출력 파일이 이미 있습니다: {out}")
    if out.is_dir():
        raise ValueError(f"출력 경로가 폴더입니다: {out}")
    plan = plan_fixes(doc, database)
    if not plan.meaning_preserved:
        raise ValueError(plan.reason)
    if plan.new_text is None:
        text = _dump(doc.root.to_plain())
    else:
        text = plan.new_text
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    fixed_doc = load_text(text, name=out.name, kind=doc.kind_declared, context=doc.context_resolved)
    before = audit_policy(doc, database)
    after = audit_policy(fixed_doc, database)
    return FixResult(
        path=str(out), changes=plan.changes, before=before, after=after,
        comparison=compare_audits(before, after), fixed_doc=fixed_doc,
    )
