"""고치기 — 기계적으로 고칠 수 있는 것만 새 파일에 정규화하고 스스로 다시 잰다.

원본은 절대 덮어쓰지 않는다. 정규화 사본은 BOM 제거 · CRLF · 75옥텟 접기 · 빈 줄 제거 ·
대문자 이름 · UTC(Z) 값의 TZID 제거 · DATE 값의 TZID 제거 · DTEND 가 있으면 DURATION 제거 ·
VERSION/PRODID 보충 만 한다. 일정의 의미(시각·반복·참석자)는 바꾸지 않으며,
전/후 회차 지문(첫 회차·오프셋·개수)이 같은지 확인한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import rules as rules_mod
from .audit import Audit, audit_file
from .model import Component, Property
from .parser import parse_bytes

AUTO_RULES = {
    "bare-lf", "bare-cr", "bom-present", "line-over-75-octets", "blank-line", "name-lowercase",
    "tzid-with-z", "tzid-on-date", "dtend-and-duration", "missing-version", "missing-prodid",
}
REFUSE_CODES = ("no-vcalendar", "invalid-utf8", "content-line-malformed", "component-unclosed",
                "component-mismatch", "stray-end", "nested-vcalendar")
DATETIME_PROPS = {"DTSTART", "DTEND", "DTSTAMP", "RECURRENCE-ID", "DUE", "CREATED", "LAST-MODIFIED",
                  "COMPLETED", "EXDATE", "RDATE"}
QUOTE_CHARS = set(':;,')


@dataclass
class FixResult:
    out_path: str
    before_score: int
    after_score: int
    before_verdict: str
    after_verdict: str
    resolved: list[str] = field(default_factory=list)
    remaining: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    preserved: bool = True
    before_fingerprint: list[str] = field(default_factory=list)
    after_fingerprint: list[str] = field(default_factory=list)
    bytes_before: int = 0
    bytes_after: int = 0
    lines_before: int = 0
    lines_after: int = 0
    notes: list[str] = field(default_factory=list)


def fingerprint(audit: Audit) -> list[str]:
    """일정마다 첫 회차(현지·UTC)와 오프셋 집합·400일 회차 수 — 의미가 같으면 같다."""
    out: list[str] = []
    for ev in audit.events:
        pr = audit.probes.get(ev.index)
        first = ev.dtstart.iso() if ev.dtstart is not None else "?"
        rule_txt = ev.rrules[0].raw if ev.rrules else ""
        out.append("|".join([
            ev.uid or "-", ev.summary or "-", ev.kind, first,
            (ev.dtend.iso() if ev.dtend is not None else "-"),
            (ev.status or "-"), rule_txt,
            str(pr.count if pr else 0),
            ",".join(str(o) for o in (pr.offsets if pr else [])),
            pr.first_utc if pr and pr.first_utc else "-",
        ]))
    return sorted(out)


def _fold(line: str, limit: int = 75) -> list[str]:
    """UTF-8 옥텟 기준 75옥텟 접기 (첫 줄 75, 이어지는 줄은 공백+74)."""
    raw = line.encode("utf-8")
    if len(raw) <= limit:
        return [line]
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    cap = limit
    for ch in line:
        b = len(ch.encode("utf-8"))
        if size + b > cap and current:
            chunks.append("".join(current))
            current = [" "]  # 이어지는 줄 표시
            size = 1
            cap = limit
        current.append(ch)
        size += b
    if current:
        chunks.append("".join(current))
    return chunks


def _param_value(v: str) -> str:
    if v == "" or any(ch in QUOTE_CHARS for ch in v) or v[0] == " " or v[-1] == " ":
        return '"' + v.replace('"', "") + '"'
    return v


def _serialize_prop(p: Property) -> str:
    params = "".join(f";{k}={','.join(_param_value(x) for x in vals)}" for k, vals in p.params)
    return f"{p.name}{params}:{p.value}"


def _clean_prop(p: Property, siblings: list[Property]) -> Property | None:
    val_strip = p.value.strip()
    params: list[tuple[str, list[str]]] = []
    for k, vals in p.params:
        key = k.upper()
        if key == "TZID" and p.name in DATETIME_PROPS:
            # Z 가 붙은 UTC 값 · DATE 값에는 TZID 를 붙일 수 없다
            if val_strip.upper().endswith("Z") or (len(val_strip) == 8 and val_strip.isdigit()):
                continue
        params.append((key, list(vals)))
    if p.name == "DURATION" and any(s.name == "DTEND" for s in siblings):
        return None
    return Property(name=p.name.upper(), params=params, value=p.value, line=p.line)


def _rebuild(comp: Component) -> list[str]:
    lines: list[str] = [f"BEGIN:{comp.name}"]
    props = list(comp.props)
    if comp.name == "VCALENDAR":
        names = {p.name for p in props}
        injected: list[Property] = []
        if "VERSION" not in names:
            injected.append(Property("VERSION", [], "2.0"))
        if "PRODID" not in names:
            injected.append(Property("PRODID", [], "-//ics-guard//normalize 1.0//KO"))
        props = injected + props
    for p in props:
        cleaned = _clean_prop(p, props)
        if cleaned is None:
            continue
        lines.extend(_fold(_serialize_prop(cleaned)))
    for child in comp.children:
        lines.extend(_rebuild(child))
    lines.append(f"END:{comp.name}")
    return lines


def normalize(raw: bytes) -> tuple[bytes, list[str]]:
    """원본 바이트 → 정규화 사본 바이트. 구조가 깨진 파일은 거부한다."""
    parsed = parse_bytes(raw)
    refusals = [c for c in REFUSE_CODES if parsed.has_issue(c)]
    if refusals:
        raise ValueError("정규화할 수 없습니다 — 먼저 고쳐야 할 구조 문제: " + ", ".join(sorted(set(refusals))))
    lines: list[str] = []
    for root in parsed.roots:
        lines.extend(_rebuild(root))
    data = ("\r\n".join(lines) + "\r\n").encode("utf-8")
    notes = [
        "줄바꿈 CRLF · BOM 제거 · 75옥텟 접기 · 빈 줄 제거 · 속성 이름 대문자",
        "UTC(Z)·DATE 값의 TZID 제거 · DTEND 가 있으면 DURATION 제거 · VERSION/PRODID 없으면 보충",
        "시각·반복 규칙·참석자 값은 바꾸지 않습니다",
    ]
    return data, notes


def fix_plan(audit: Audit) -> list[tuple[str, bool, str]]:
    """(규칙 id, 자동 가능 여부, 할 일) 목록."""
    order = {rules_mod.BLOCK: 0, rules_mod.WARN: 1, rules_mod.INFO: 2}
    rows: list[tuple[str, bool, str]] = []
    for f in sorted(audit.findings, key=lambda x: (order[x.severity], x.group, x.id)):
        auto = f.id in AUTO_RULES
        rows.append((f.id, auto, f.rule.advice))
    return rows


def write_fixed_calendar(audit: Audit, out_path: str | Path) -> FixResult:
    out = Path(out_path)
    if out.exists():
        raise FileExistsError(f"{out} 가 이미 있습니다 — 새 이름을 주세요 (원본 덮어쓰기 거부)")
    if audit.path and Path(audit.path).resolve() == out.resolve():
        raise ValueError("원본 덮어쓰기 거부 — 다른 경로를 주세요")
    if out.suffix.lower() != ".ics":
        raise ValueError("출력은 .ics 로 주세요")
    data, notes = normalize(audit.parsed.raw)
    out.write_bytes(data)
    after = audit_file(out)
    before_ids = [f.id for f in audit.findings]
    after_ids = [f.id for f in after.findings]
    fp_before = fingerprint(audit)
    fp_after = fingerprint(after)
    return FixResult(
        out_path=str(out), before_score=audit.score, after_score=after.score,
        before_verdict=audit.verdict, after_verdict=after.verdict,
        resolved=[r for r in before_ids if r not in after_ids],
        remaining=after_ids,
        added=[r for r in after_ids if r not in before_ids],
        preserved=fp_before == fp_after, before_fingerprint=fp_before, after_fingerprint=fp_after,
        bytes_before=len(audit.parsed.raw), bytes_after=len(data),
        lines_before=audit.parsed.stats.logical_lines, lines_after=after.parsed.stats.logical_lines,
        notes=notes)


def compare_audits(before: Audit, after: Audit) -> dict:
    b = [f.id for f in before.findings]
    a = [f.id for f in after.findings]
    fp_b = fingerprint(before)
    fp_a = fingerprint(after)
    return {
        "before_score": before.score, "after_score": after.score,
        "before_verdict": before.verdict, "after_verdict": after.verdict,
        "resolved": [r for r in b if r not in a],
        "added": [r for r in a if r not in b],
        "kept": [r for r in a if r in b],
        "preserved": fp_b == fp_a,
        "before_fingerprint": fp_b, "after_fingerprint": fp_a,
    }
