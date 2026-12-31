"""자동 수정 — 뜻이 그대로인 것만 새 파일에 다시 쓴다 (원본 불변).

다시 쓰는 것은 존 전체를 정본 표기로 재출력하는 것:
  소문자 이름 · 대문자 타입/클래스 · TTL 초 숫자 · 절대 이름(끝 점) ·
  RFC 5952 IPv6 · 소문자 hex digest · 소문자 CAA tag · 따옴표 CAA 값 · 중복 레코드 제거
값을 지어내지 않는다 — 문법이 깨진 레코드·TTL 없는 레코드가 있으면 다시 쓰지 않는다.
"""

from __future__ import annotations

import ipaddress
from datetime import datetime
from pathlib import Path

from . import names
from .finding import Finding
from .lint import lint_zone
from .rdata import quote_bytes, quote_string
from .rule_defs import RULES
from .zone import Record, Zone, parse_zone


def plan_fixes(zone: Zone, now: datetime | None = None) -> list[Finding]:
    """고칠 수 있는 것 — RULES[...].fixable 규칙에 걸린 지적들."""
    return [f for f in lint_zone(zone, now=now) if RULES[f.rule].fixable]


def canonical_rdata_text(rec: Record) -> str:
    """레코드 하나의 RDATA 를 정본 표기로 (뜻은 같다)."""
    d = rec.data
    if rec.rtype == "AAAA" and d.get("ip") is not None:
        try:
            return str(ipaddress.IPv6Address(d["ip"]))
        except ValueError:
            return rec.rdata_text
    if rec.rtype in ("DS", "CDS") and d.get("digest"):
        digest = d["digest"]
        return f"{d.get('key_tag', 0)} {d.get('alg', 0)} {d.get('digest_type', 0)} {digest.lower()}"
    if rec.rtype == "CAA" and "value" in d:
        raw = d.get("value_bytes") or str(d.get("value", "")).encode("utf-8")
        return f"{d.get('flags', 0)} {str(d.get('tag', '')).lower()} {quote_bytes(raw)}"
    return rec.rdata_text


def fixed_records(zone: Zone) -> tuple[list[Record], int]:
    """정본 RDATA 로 바꾸고 (owner, 타입, RDATA) 중복을 뺀 레코드 목록. 뺀 수를 함께."""
    out: list[Record] = []
    seen: set[tuple[str, str, str]] = set()
    dropped = 0
    for rec in zone.records:
        text = canonical_rdata_text(rec)
        key = (rec.owner, rec.rtype, text)
        if key in seen:
            dropped += 1
            continue
        seen.add(key)
        out.append(rec)
    return out, dropped


def render_zone(zone: Zone, records: list[Record]) -> str:
    lines = [
        "; zone-guard fix — 정본 표기로 다시 쓴 사본입니다 (원본 파일은 그대로)",
        f"$ORIGIN {zone.apex}",
    ]
    if zone.default_ttl is not None:
        lines.append(f"$TTL {zone.default_ttl}")
    lines.append("")
    for rec in records:
        ttl = rec.ttl if rec.ttl is not None else 0
        lines.append(f"{rec.owner}\t{ttl}\t{rec.cls.upper()}\t{rec.rtype}\t{canonical_rdata_text(rec)}")
    return "\n".join(lines) + "\n"


def fingerprint(zone: Zone) -> set[tuple[str, str, int, str]]:
    out = set()
    for rec in zone.records:
        out.add((rec.owner, rec.rtype, rec.ttl if rec.ttl is not None else -1, rec.rdata_text))
    return out


def write_fixed(zone: Zone, out_path: str | Path, now: datetime | None = None) -> dict:
    """고칠 수 있는 것을 적용해 새 파일에 쓰고, 다시 읽어 뜻이 보존됐는지 확인한다."""
    fixes = plan_fixes(zone, now=now)
    if zone.has_syntax_errors():
        bad = [f for f in zone.issues if f.severity == "block" and f.rule.startswith("syntax-")]
        raise ValueError(f"문법이 깨진 줄이 {len(bad)}개 있어 다시 쓰지 않습니다 — 먼저 check 로 보고 고치세요")
    broken = [r for r in zone.records if r.broken]
    if broken:
        raise ValueError(f"해석하지 못한 레코드 {len(broken)}개가 있어 다시 쓰지 않습니다")
    no_ttl = [r for r in zone.records if r.ttl is None or r.ttl_assumed]
    if no_ttl:
        raise ValueError(f"TTL 이 없는 레코드 {len(no_ttl)}개 — TTL 을 지어내지 않습니다")
    if not zone.records:
        raise ValueError("레코드가 없습니다")

    records, dropped = fixed_records(zone)
    text = render_zone(zone, records)
    out = Path(out_path)
    if out.exists():
        raise FileExistsError(f"이미 있습니다: {out}")

    # 왕복 확인 — 다시 읽은 레코드가 고친 레코드와 (owner·타입·TTL·RDATA) 이 같아야 한다
    reparsed = parse_zone(text, name=out.name)
    expected = {(r.owner, r.rtype, r.ttl, canonical_rdata_text(r)) for r in records}
    actual = {(r.owner, r.rtype, r.ttl, r.rdata_text) for r in reparsed.records}
    if expected != actual:
        diff_n = len(expected ^ actual)
        raise ValueError(f"왕복 확인 실패 — 다시 읽은 레코드가 {diff_n}개 다릅니다")

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return {
        "path": str(out),
        "actions": len(fixes),
        "records_in": len(zone.records),
        "records_out": len(records),
        "duplicates_removed": dropped,
        "fix_rules": sorted({f.rule for f in fixes}),
    }
