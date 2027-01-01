"""두 정책 문서의 차이 — 문장을 뜻으로 묶어 더해진 것·빠진 것을 센다."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from .policy import PolicyDoc


@dataclass
class DiffResult:
    base_name: str
    current_name: str
    version_base: str | None
    version_current: str | None
    size_base: int
    size_current: int
    statements_base: int
    statements_current: int
    added: list[dict[str, Any]] = field(default_factory=list)
    removed: list[dict[str, Any]] = field(default_factory=list)
    unchanged: int = 0


def _norm(value: Any) -> Any:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return sorted((_norm(v) for v in value), key=lambda x: json.dumps(x, sort_keys=True, ensure_ascii=False))
    if isinstance(value, dict):
        return {k: _norm(v) for k, v in sorted(value.items())}
    return value


def statement_view(plain: dict[str, Any]) -> dict[str, Any]:
    """문장 하나를 뜻이 같은 모양으로 — 액션·리소스·조건의 순서·공백을 없앤다."""
    if not isinstance(plain, dict):
        return {"raw": plain}
    out: dict[str, Any] = {}
    if "Effect" in plain and isinstance(plain["Effect"], str):
        out["Effect"] = plain["Effect"].strip()
    else:
        out["Effect"] = plain.get("Effect")
    for key in ("Action", "NotAction", "Resource", "NotResource"):
        if key in plain:
            value = plain[key]
            items = value if isinstance(value, list) else [value]
            out[key] = sorted(str(v).strip() for v in items if isinstance(v, str)) or [str(v) for v in items]
    for key in ("Principal", "NotPrincipal", "Condition"):
        if key in plain:
            out[key] = _norm(plain[key])
    if "Sid" in plain:
        out["Sid"] = plain["Sid"]
    return out


def _signature(view: dict[str, Any]) -> str:
    core = {k: v for k, v in view.items() if k != "Sid"}
    return json.dumps(core, sort_keys=True, ensure_ascii=False, default=str)


def diff_documents(base: PolicyDoc, current: PolicyDoc) -> DiffResult:
    base_views = [statement_view(s.plain()) for s in base.statements]
    cur_views = [statement_view(s.plain()) for s in current.statements]
    base_sigs = Counter(_signature(v) for v in base_views)
    cur_sigs = Counter(_signature(v) for v in cur_views)

    added: list[dict[str, Any]] = []
    remaining = Counter(cur_sigs)
    for sig in base_sigs:
        remaining[sig] -= min(base_sigs[sig], remaining.get(sig, 0))
    for view in cur_views:
        sig = _signature(view)
        if remaining.get(sig, 0) > 0:
            added.append(view)
            remaining[sig] -= 1

    removed: list[dict[str, Any]] = []
    remaining_base = Counter(base_sigs)
    for sig in cur_sigs:
        remaining_base[sig] -= min(cur_sigs[sig], remaining_base.get(sig, 0))
    for view in base_views:
        sig = _signature(view)
        if remaining_base.get(sig, 0) > 0:
            removed.append(view)
            remaining_base[sig] -= 1

    shared = sum((base_sigs & cur_sigs).values())
    return DiffResult(
        base_name=base.name, current_name=current.name,
        version_base=base.version, version_current=current.version,
        size_base=base.size_chars, size_current=current.size_chars,
        statements_base=len(base.statements), statements_current=len(current.statements),
        added=added, removed=removed, unchanged=shared,
    )


def describe_statement(view: dict[str, Any]) -> str:
    if "raw" in view:
        return json.dumps(view["raw"], ensure_ascii=False)
    effect = view.get("Effect")
    ak = "NotAction" if "NotAction" in view else "Action"
    actions = view.get(ak, [])
    if len(actions) > 3:
        action_text = ", ".join(str(a) for a in actions[:3]) + f" 외 {len(actions) - 3}개"
    else:
        action_text = ", ".join(str(a) for a in actions)
    rk = "NotResource" if "NotResource" in view else "Resource"
    resources = view.get(rk, [])
    if len(resources) > 2:
        res_text = ", ".join(str(r) for r in resources[:2]) + f" 외 {len(resources) - 2}개"
    else:
        res_text = ", ".join(str(r) for r in resources)
    princ = view.get("Principal", view.get("NotPrincipal"))
    bits = [str(effect), f"{ak} {action_text}"]
    if resources:
        bits.append(f"{rk} {res_text}")
    if princ is not None:
        bits.append("Principal " + json.dumps(princ, ensure_ascii=False, default=str)[:60])
    if "Condition" in view:
        bits.append("Condition " + json.dumps(view["Condition"], ensure_ascii=False, default=str)[:60])
    return " · ".join(bits)


def diff_lines(result: DiffResult) -> list[str]:
    lines = [
        f"{result.base_name} → {result.current_name}",
        f"Version {result.version_base} → {result.version_current} · "
        f"크기 {result.size_base:,} → {result.size_current:,}자 · "
        f"문장 {result.statements_base} → {result.statements_current} (그대로 {result.unchanged})",
        f"추가 {len(result.added)}문장 · 삭제 {len(result.removed)}문장",
    ]
    for view in result.added[:20]:
        lines.append(f"  + {describe_statement(view)}")
    if len(result.added) > 20:
        lines.append(f"  … 추가 외 {len(result.added) - 20}문장")
    for view in result.removed[:20]:
        lines.append(f"  - {describe_statement(view)}")
    if len(result.removed) > 20:
        lines.append(f"  … 삭제 외 {len(result.removed) - 20}문장")
    return lines
