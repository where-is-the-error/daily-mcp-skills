"""사람이 읽는 보고서. 값은 마스킹을 지나서만 나간다."""

from __future__ import annotations

import json

from . import keys as K
from .audit import Audit, COLUMNS, keys_by_area
from .model import EXAMPLE, LOCAL, STORE
from .rules import RULES

SYMBOL = {"block": "■", "warn": "▲", "info": "·"}
STORE_VALUE_NOT_RENDERED = "<값은 표시하지 않음>"


def header(audit: Audit) -> list[str]:
    proj = audit.project
    layers = len(proj.layers)
    declared = len(proj.declared_keys())
    return [
        f"env-guard — {proj.root or '(여러 파일)'}",
        f"층 {layers} · 선언된 키 {declared} · 코드가 읽는 자리 {len(proj.usages)} · 오브젝트 참조 {len(proj.refs)}",
    ]


def render(audit: Audit, limit: int = 30, show_matrix: bool = False, show_plan: bool = True) -> str:
    proj = audit.project
    out = header(audit)
    out.append("")
    out.append(f"점수 {audit.score}/100 · 판정 {audit.verdict} · 규칙 {len(RULES)}종 확인")
    out.append(f"막음 {audit.counts['block']} · 주의 {audit.counts['warn']} · 참고 {audit.counts['info']}")
    out.append("")
    if not audit.findings:
        out.append("걸린 것이 없습니다.")
    else:
        shown = 0
        for area, items in keys_by_area(audit.findings).items():
            out.append(f"■ {area}")
            for f in items:
                if shown >= limit:
                    break
                rule = RULES.get(f.rule)
                where = (f"{f.path}:{f.line}" if f.line else f.path) if f.path else ""
                out.append(f"  {SYMBOL.get(f.severity, '·')} {f.rule}  {where}")
                out.append(f"     {f.message}")
                if rule:
                    out.append(f"     → {rule.fix}")
                shown += 1
            out.append("")
        if len(audit.findings) > limit:
            out.append(f"… 외 {len(audit.findings) - limit}건 (--limit 로 더 볼 수 있습니다)")
            out.append("")
    if show_plan and audit.fix_plan:
        out.append("고칠 순서")
        for i, f in enumerate(audit.fix_plan, 1):
            where = (f"{f.path}:{f.line}" if f.line else f.path) if f.path else f.layer
            out.append(f"  {i}. [{f.rule}] {where} {f.message}")
        out.append("")
    if show_matrix:
        out.append(render_matrix(audit))
    if audit.missing:
        out.append("문서에 없는 키: " + ", ".join(audit.missing[:12]) + (" …" if len(audit.missing) > 12 else ""))
    if audit.unused:
        out.append("읽히지 않는 견본 키: " + ", ".join(audit.unused[:12]) + (" …" if len(audit.unused) > 12 else ""))
    return "\n".join(out).rstrip() + "\n"


def _width(text: str) -> int:
    """한글·한자·전각 기호는 터미널에서 두 칸이다."""
    import unicodedata
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - _width(text))


def render_matrix(audit: Audit) -> str:
    labels = [label for label, _ in COLUMNS]
    head = ["키"] + labels + ["코드"]
    widths = [max([_width(head[0])] + [_width(k) for k in audit.matrix])]
    for label in head[1:]:
        widths.append(max(_width(label), 2))
    rows = ["  ".join(_pad(h, w) for h, w in zip(head, widths))]
    rows.append("  ".join("-" * w for w in widths))
    for key in sorted(audit.matrix):
        row = audit.matrix[key]
        cells = [_pad(key, widths[0])]
        for label, w in zip(labels + ["코드"], widths[1:]):
            cells.append(_pad(row.get(label, "·"), w))
        rows.append("  ".join(cells))
    return "\n".join(rows)


def render_json(audit: Audit) -> str:
    return json.dumps(to_dict(audit), ensure_ascii=False, indent=2)


def to_dict(audit: Audit) -> dict:
    proj = audit.project
    return {
        "root": proj.root,
        "score": audit.score,
        "verdict": audit.verdict,
        "counts": audit.counts,
        "layers": [{"name": l.name, "kind": l.kind, "path": l.path, "keys": len(l.entries),
                    "meta": _safe_meta(l.meta)} for l in proj.layers],
        "usages": [{"key": u.key, "path": u.path, "line": u.line, "language": u.language,
                    "access": u.access, "default": K.mask_value(u.default, u.key) if u.default else None,
                    "scope": u.scope} for u in proj.usages],
        "refs": [{"kind": r.kind, "name": r.name, "key": r.key, "env": r.env, "path": r.path, "line": r.line}
                 for r in proj.refs],
        "findings": [{"rule": f.rule, "severity": f.severity, "message": f.message, "path": f.path,
                      "line": f.line, "key": f.key, "layer": f.layer, "area": RULES[f.rule].area if f.rule in RULES else ""}
                     for f in audit.findings],
        "required": audit.required,
        "missing": audit.missing,
        "unused": audit.unused,
        "matrix": audit.matrix,
        "git": {k: v for k, v in proj.git.items() if k != "tracked"},
    }


def _safe_meta(meta: dict) -> dict:
    out = {}
    for k, v in meta.items():
        if k in ("expansions", "duplicates"):
            out[k] = v
        elif isinstance(v, (str, int, float, bool)) or v is None:
            out[k] = v
        elif isinstance(v, list):
            out[k] = [x for x in v if isinstance(x, (str, int, float, bool))]
        elif isinstance(v, set):
            out[k] = sorted(v)
    return out


def render_key(proj, key: str) -> str:
    norm = K.normalize(key)
    matches = [k for k in proj.declared_keys() | proj.used_keys() if K.normalize(k) == norm]
    if not matches:
        return f"`{key}` 를 어느 층에서도 찾지 못했습니다."
    out = [f"키 {matches[0]}"]
    for layer in proj.layers:
        for e in layer.entries:
            if e.key in matches:
                val = K.mask_value(e.value, e.key)
                flags = f" [{', '.join(sorted(e.flags))}]" if e.flags else ""
                out.append(f"  {layer.kind:<10} {layer.path}:{e.line}  {val}{flags}")
    for u in proj.usages:
        if u.key in matches:
            default = f" 기본값={K.mask_value(u.default, u.key)}" if u.default is not None else ""
            out.append(f"  코드       {u.path}:{u.line}  {u.language} {u.access}{default}")
    from .rules import all_findings
    hits = [f for f in all_findings(proj) if f.key in matches]
    if hits:
        out.append("걸린 규칙")
        for f in hits:
            out.append(f"  {SYMBOL.get(f.severity, '·')} {f.rule} — {f.message}")
    return "\n".join(out)


def render_store(proj) -> str:
    stores = [l for l in proj.layers if l.kind == STORE]
    if not stores:
        return "저장소 목록이 없습니다 (--store 또는 env-guard.store.json)."
    out = []
    for layer in stores:
        src = layer.meta.get("sources") or []
        out.append(f"{layer.path} — 키 {len(layer.entries)}개")
        for s in src:
            bits = [f"{k}={v}" for k, v in s.items() if v]
            if bits:
                out.append("  " + " · ".join(bits))
        if layer.meta.get("has_values"):
            out.append("  ■ 값이 들어 있습니다 — 이 도구는 값을 읽지 않고 이름만 봅니다.")
        out.append("  " + ", ".join(e.key for e in layer.entries[:40]))
    return "\n".join(out)


def render_layers(proj) -> str:
    if not proj.layers:
        return "읽은 층이 없습니다."
    out = [f"{proj.root} — 파일 {len(proj.files)} · 층 {len(proj.layers)}"]
    for layer in proj.layers:
        extra = []
        if layer.meta.get("env_files"):
            extra.append("env_file " + ", ".join(x["file"] for x in layer.meta["env_files"]))
        if layer.meta.get("has_values"):
            extra.append("값 포함")
        if layer.meta.get("parse_error"):
            extra.append("읽기 실패")
        suffix = ("  (" + "; ".join(extra) + ")") if extra else ""
        out.append(f"  {layer.kind:<10} {layer.path:<34} 키 {len(layer.entries):<3}{suffix}")
    return "\n".join(out)


def render_rules(area: str = "") -> str:
    ids = [r for r in RULES.values() if not area or r.area == area]
    out = [f"규칙 {len(RULES)}종" + (f" · {area}" if area else "")]
    current = None
    for r in ids:
        if r.area != current:
            current = r.area
            out.append("")
            out.append(f"■ {current}")
        out.append(f"  {SYMBOL[r.severity]} {r.id:<34} {r.title}")
    return "\n".join(out)


def render_rule(rule_id: str) -> str:
    r = RULES.get(rule_id)
    if r is None:
        near = [x for x in RULES if rule_id.lower() in x.lower()]
        return f"`{rule_id}` 는 없는 규칙입니다." + (f" 비슷한 것: {', '.join(near)}" if near else "")
    lines = [f"{r.id} · {r.area} · {r.severity} — {r.title}", "",
             f"왜: {r.why}", f"고치기: {r.fix}"]
    if r.ref:
        lines.append(f"근거: {r.ref}")
    return "\n".join(lines)


def render_compare(result: dict) -> str:
    b, a = result["before"], result["after"]
    out = [
        "고치기 전 → 후",
        f"  점수    {b['score']:>3} → {a['score']:>3}",
        f"  판정    {b['verdict']} → {a['verdict']}",
        f"  막음    {b['block']:>3} → {a['block']:>3}",
        f"  주의    {b['warn']:>3} → {a['warn']:>3}",
        f"  참고    {b['info']:>3} → {a['info']:>3}",
    ]
    if result["fixed"]:
        out.append("")
        out.append("해결된 것")
        for f in result["fixed"][:20]:
            out.append(f"  ✓ [{f.rule}] {f.key or f.path}")
    if result["added"]:
        out.append("")
        out.append("새로 생긴 것")
        for f in result["added"][:20]:
            out.append(f"  ! [{f.rule}] {f.key or f.path}")
    return "\n".join(out)


def render_export(keys: list[str], title: str = ".env.example") -> str:
    lines = [f"# {title} — env-guard 가 코드에서 뽑은 키 목록",
             "# 값을 채우기 전에 형식을 확인하세요. 비밀 값은 여기에 쓰지 않습니다.", ""]
    for k in keys:
        secret = K.is_strict_secret_name(k) or K.is_loosely_secret_name(k)
        if K.public_prefix(k):
            lines.append(f"# 주의: {K.public_prefix(k)} 접두사 — 브라우저 번들에 들어갑니다")
        lines.append(f"{k}=" + ("  # 비밀: 값은 저장소/배포에서 주입" if secret else ""))
    return "\n".join(lines) + "\n"
