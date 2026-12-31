"""MCP 배선 — 스물넷 툴. DNS 마스터 존 파일을 내보내기 전에 읽고 잰다.

    python -m zone_guard.server

    {"mcpServers": {"zone-guard": {
      "command": "python", "args": ["-m", "zone_guard.server"],
      "env": {"ZONE_GUARD_DIR": "/path/to/zones"}}}}

`ZONE_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않는다.
네트워크를 쓰지 않고, 아무것도 실행하지 않으며, 원본은 건드리지 않는다 — 새 파일만 쓴다.
"""

from __future__ import annotations

import functools
import json
import os
from datetime import datetime
from pathlib import Path

from . import names
from . import report
from .audit import audit_zone, compare_audits as compare_audits_mod, summarize
from .diff import diff_zones as diff_zones_mod
from .fix import plan_fixes as plan_fixes_mod, write_fixed as write_fixed_mod
from .rdata import parse_ttl_value
from .rule_defs import AREA_ORDER, BLOCK, HOLD, NOTE, RULES, RULE_COUNT, WARN
from .zone import Zone, load_file, load_text as load_text_mod

try:
    from mcp.server.mcpserver import MCPServer
except Exception as exc:  # pragma: no cover
    raise SystemExit("mcp 패키지가 필요합니다: pip install 'mcp>=2.3,<3'") from exc

TOOL_COUNT = 24

mcp = MCPServer(
    name="zone-guard",
    title="zone-guard",
    version="0.2.0",
    instructions=(
        "DNS 마스터 존 파일(RFC 1035)을 내보내기 전에 읽고 잽니다. 읽기 전용 · 네트워크 없음 · 실행 없음. "
        "load_zone(파일) 또는 load_text(텍스트)로 존을 모읍니다(순수 BOM: origin 인자 · $ORIGIN · SOA owner 순). "
        "stats·records_report·mail_report·dnssec_report·delegation_report·ttl_report·name_report 로 살펴보고, "
        f"audit 는 점수·판정과 걸린 규칙 {RULE_COUNT}종을, release_gate 는 통과/주의/보류 판정만, findings 는 영역·심각도별 목록을 봅니다. "
        "audit_file 은 경로의 존 파일 하나만 검사합니다. plan_fixes·write_fixed 는 뜻이 보존되는 수정만 새 파일에 쓰고 다시 채점하며, "
        "compare_audits·compare_zones 로 전/후를 비교하고 diff_zones 로 레코드 차이를 봅니다. "
        "check_name·check_ttl 은 이름·TTL 하나를 읽습니다. $INCLUDE·$GENERATE 는 따라가지 않고 확인(hold)으로 남깁니다."
    ),
)

_ZONE: Zone | None = None
_STATE: dict = {"last": None, "prev": None, "compare": None}


def safe(fn):
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, FileNotFoundError, FileExistsError, KeyError, OSError) as exc:
            return f"오류: {exc}"
    return inner


def _root() -> Path | None:
    root = os.environ.get("ZONE_GUARD_DIR")
    return Path(root).expanduser().resolve() if root else None


def _inside(path: str | Path) -> Path:
    root = _root()
    candidate = Path(path).expanduser()
    if root and not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if root:
        try:
            resolved.relative_to(root)
        except ValueError:
            raise ValueError(f"{path} 는 ZONE_GUARD_DIR 밖입니다")
    return resolved


def _need_zone() -> Zone:
    if _ZONE is None:
        raise ValueError("먼저 존을 불러오세요 (load_zone · load_text)")
    return _ZONE


def _opened(label: str, zone: Zone) -> str:
    result = audit_zone(zone)
    _STATE["prev"] = None
    _STATE["last"] = result
    lines = [f"열었습니다 — {label}", report.header(zone, result), result.summary_line(), ""]
    lines.extend(report.finding_lines(result, limit=4))
    return "\n".join(lines)


# --------------------------------------------------------------------------- 불러오기


@mcp.tool()
@safe
def reset() -> str:
    """불러온 존을 지운다."""
    global _ZONE
    _ZONE = None
    _STATE.update({"last": None, "prev": None, "compare": None})
    return "초기화했습니다 — 존 없음"


@mcp.tool()
@safe
def load_zone(path: str, origin: str = "") -> str:
    """존 파일 하나를 읽는다. origin 은 선택(없으면 $ORIGIN·SOA owner)."""
    global _ZONE
    resolved = _inside(path)
    _ZONE = load_file(resolved, origin=origin or None)
    return _opened(str(resolved), _ZONE)


@mcp.tool()
@safe
def load_text(text: str, name: str = "inline.zone", origin: str = "") -> str:
    """존 파일 텍스트를 읽는다."""
    global _ZONE
    if not text or not text.strip():
        raise ValueError("빈 텍스트입니다")
    _ZONE = load_text_mod(text, name=name, origin=origin or None)
    return _opened(name, _ZONE)


# --------------------------------------------------------------------------- 보기


@mcp.tool()
@safe
def stats() -> str:
    """존 규모 — 레코드·이름·RRset·타입 분포·TTL 범위."""
    zone = _need_zone()
    result = audit_zone(zone)
    s = dict(result.stats)
    s["zone"] = zone.name
    s["header"] = report.header(zone, result)
    s["verdict"] = result.verdict
    s["score"] = result.score
    return json.dumps(s, ensure_ascii=False, indent=2)


@mcp.tool()
@safe
def records_report(type: str = "", limit: int = 20) -> str:
    """레코드 목록 — 줄·owner·TTL·타입·RDATA (type 으로 거른다)."""
    zone = _need_zone()
    recs = [r for r in zone.records if not type or r.rtype == type.upper()]
    lines = [f"{r.line:5} {r.owner:40} {r.ttl!s:>8} {r.rtype:10} {r.rdata_text[:70]}"
             for r in recs[:limit]]
    if len(recs) > limit:
        lines.append(f"… 나머지 {len(recs) - limit}개")
    if not lines:
        return "해당 레코드가 없습니다"
    return "\n".join(lines) + f"\n레코드 {len(recs)}개"


def _area_report(areas: dict[str, str], limit: int) -> str:
    zone = _need_zone()
    result = _STATE.get("last") or audit_zone(zone)
    if _STATE.get("last") is None:
        result = audit_zone(zone)
    subset = [f for f in result.findings if f.area in areas]
    lines = [result.summary_line(), f"이 영역 지적 {len(subset)}건"]
    lines.extend(report.finding_lines(summarize(subset, None), limit=limit))
    return "\n".join(lines)


@mcp.tool()
@safe
def mail_report(limit: int = 20) -> str:
    """메일 영역 — MX·SPF·DMARC 규칙에 걸린 것."""
    return _area_report({"txt", "mx"}, limit)


@mcp.tool()
@safe
def dnssec_report(limit: int = 20) -> str:
    """DNSSEC 영역 — DS·DNSKEY·RRSIG·NSEC3PARAM 규칙에 걸린 것."""
    return _area_report({"dnssec"}, limit)


@mcp.tool()
@safe
def delegation_report(limit: int = 20) -> str:
    """NS·위임·글루 영역 규칙에 걸린 것."""
    return _area_report({"ns", "deleg"}, limit)


@mcp.tool()
@safe
def ttl_report(limit: int = 20) -> str:
    """TTL·SOA 시계 영역 규칙에 걸린 것."""
    return _area_report({"ttl", "soa"}, limit)


@mcp.tool()
@safe
def name_report(limit: int = 20) -> str:
    """이름 영역 규칙에 걸린 것."""
    return _area_report({"name"}, limit)


# --------------------------------------------------------------------------- 채점


@mcp.tool()
@safe
def audit(limit: int = 10, grouped: bool = False) -> str:
    """점수·판정과 걸린 규칙. grouped=True 면 규칙별로 묶어 보여 준다."""
    zone = _need_zone()
    result = audit_zone(zone)
    _STATE["last"] = result
    lines = [report.header(zone, result), result.summary_line(), ""]
    if grouped:
        lines.extend(report.grouped_lines(result, limit=limit))
    else:
        lines.extend(report.finding_lines(result, limit=limit))
    return "\n".join(lines)


@mcp.tool()
@safe
def release_gate() -> str:
    """내보내기 판정만 — PASS / WARN / FAIL 과 막는 규칙·남은 주의."""
    zone = _need_zone()
    result = audit_zone(zone)
    _STATE["last"] = result
    label = {"pass": "PASS", "warn": "WARN", "hold": "FAIL"}[result.verdict]
    lines = [f"RELEASE GATE: {label} · 점수 {result.score}/100 · "
             f"막음 {result.counts[BLOCK]} · 주의 {result.counts[WARN]} · "
             f"참고 {result.counts[NOTE]} · 확인 {result.counts[HOLD]}"]
    blockers = [f for f in result.findings if f.severity in (BLOCK, HOLD)]
    warns = [f for f in result.findings if f.severity == WARN]
    for f in blockers[:10]:
        lines.append("  막음 " + report.finding_line(f).strip())
    if len(blockers) > 10:
        lines.append(f"  … 막음 외 {len(blockers) - 10}건")
    for f in warns[:5]:
        lines.append("  주의 " + report.finding_line(f).strip())
    if len(warns) > 5:
        lines.append(f"  … 주의 외 {len(warns) - 5}건")
    return "\n".join(lines)


@mcp.tool()
@safe
def findings(area: str = "", severity: str = "", limit: int = 20, offset: int = 0) -> str:
    """걸린 것 목록 — area(file·syntax·name·ttl·soa·ns·deleg·cname·addr·mx·txt·caa·srv·ptr·dnssec·hygiene)·severity 로 거른다."""
    zone = _need_zone()
    if area and area not in AREA_ORDER:
        raise ValueError(f"그런 영역이 없습니다: {area} — {', '.join(AREA_ORDER)}")
    if severity and severity not in (BLOCK, WARN, NOTE, HOLD):
        raise ValueError(f"심각도는 {BLOCK}·{WARN}·{NOTE}·{HOLD}")
    result = audit_zone(zone)
    found = [f for f in result.findings
             if (not area or f.area == area) and (not severity or f.severity == severity)]
    found = found[offset:offset + limit] if limit else found[offset:]
    if not found:
        return "걸린 것이 없습니다"
    lines = [report.finding_line(f) for f in found]
    return "\n".join(lines)


@mcp.tool()
@safe
def audit_file(path: str, origin: str = "") -> str:
    """경로의 존 파일 하나만 검사한다 (불러온 존은 그대로 둔다)."""
    p = _inside(path)
    zone = load_file(p, origin=origin or None)
    result = audit_zone(zone)
    lines = [report.header(zone, result), result.summary_line()]
    lines.extend(report.finding_lines(result, limit=20))
    return "\n".join(lines)


@mcp.tool()
@safe
def compare_audits() -> str:
    """직전 audit 과 지금 audit 을 견준다 (write_fixed 뒤에 쓰면 전/후 비교)."""
    prev, last = _STATE.get("prev"), _STATE.get("last")
    if prev is None or last is None:
        raise ValueError("비교할 전/후 audit 이 없습니다 — write_fixed 뒤에 부르세요")
    return "\n".join(report.compare_lines(compare_audits_mod(prev, last)))


@mcp.tool()
@safe
def compare_zones(before: str, after: str) -> str:
    """두 존 파일의 audit 을 견준다 — 해결 규칙·새 규칙·점수."""
    b = audit_zone(load_file(_inside(before)))
    a = audit_zone(load_file(_inside(after)))
    return "\n".join(report.compare_lines(compare_audits_mod(b, a)))


@mcp.tool()
@safe
def plan_fixes() -> str:
    """고칠 수 있는 것만 미리 보여 준다 (파일은 쓰지 않는다)."""
    zone = _need_zone()
    fixes = plan_fixes_mod(zone)
    if not fixes:
        return "자동으로 고칠 것이 없습니다"
    lines = [f"자동 수정 {len(fixes)}건:"]
    for f in fixes:
        where = f"line {f.line} {f.owner or ''}".strip()
        lines.append(f"  [{f.rule}] {RULES[f.rule].title} ({where})")
    return "\n".join(lines)


@mcp.tool()
@safe
def write_fixed(out_path: str) -> str:
    """고칠 수 있는 것만 새 파일에 쓰고 다시 채점해 전/후를 비교한다 (원본 불변)."""
    zone = _need_zone()
    before = audit_zone(zone)
    out = _inside(out_path)
    info = write_fixed_mod(zone, out)
    after = audit_zone(load_file(out))
    cmp = compare_audits_mod(before, after)
    _STATE["prev"] = before
    _STATE["last"] = after
    _STATE["compare"] = cmp
    lines = [f"새 파일에 썼습니다 — {out} · 레코드 {info['records_in']} → {info['records_out']} · "
             f"자동 적용 {info['actions']}건"]
    lines.extend(report.compare_lines(cmp))
    return "\n".join(lines)


@mcp.tool()
@safe
def diff_zones(base: str, current: str) -> str:
    """기준 존과 새 존의 레코드 차이 — 추가·삭제·TTL·SOA serial."""
    d = diff_zones_mod(load_file(_inside(base)), load_file(_inside(current)))
    lines = [d.summary_line()]
    for item in d.added[:12]:
        lines.append(f"  + {item[0]} {item[1]} {item[2][:60]}")
    for item in d.removed[:12]:
        lines.append(f"  - {item[0]} {item[1]} {item[2][:60]}")
    for t in d.ttl_changed[:12]:
        lines.append(f"  ~ {t['owner']} {t['type']}: TTL {t['from']} → {t['to']}")
    return "\n".join(lines)


# --------------------------------------------------------------------------- 한 조각 읽기


@mcp.tool()
@safe
def check_name(value: str, origin: str = "") -> str:
    """도메인 이름 하나를 읽는다 — 절대 이름·라벨·와이어 길이·문법 문제."""
    base = names.normalize_absolute(origin) if origin else None
    if base is None and (value == "@" or not names.is_absolute(value)):
        raise ValueError("상대 이름에는 origin 이 필요합니다")
    resolved = names.to_absolute(value, base) if (value == "@" or not names.is_absolute(value)) \
        else names.normalize_absolute(value)
    issues = names.validate_name(resolved)
    lines = [f"입력 '{value}' → {resolved} · 라벨 {names.label_count(resolved)}개 · "
             f"와이어 {sum(len(x) + 1 for x in names.labels_of(resolved)) + 1}옥텟"]
    if not issues:
        lines.append("이름 문법: 문제 없음")
    for rule, detail in issues:
        lines.append(f"{rule}: {detail}")
    return "\n".join(lines)


@mcp.tool()
@safe
def check_ttl(value: str) -> str:
    """TTL 표기 하나를 읽는다 — 초와 시간."""
    seconds = parse_ttl_value(value)
    if seconds is None:
        return f"오류: '{value}' 는 TTL 표기가 아니다 (3600 · 1h · 1w2d)"
    return f"'{value}' = {seconds}초 ({seconds / 3600:.2f}시간)"


# --------------------------------------------------------------------------- 카탈로그


@mcp.tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 목록과 개수. area: file·syntax·name·ttl·soa·ns·deleg·cname·addr·mx·txt·caa·srv·ptr·dnssec·hygiene."""
    if area and area not in AREA_ORDER:
        raise ValueError(f"그런 영역이 없습니다: {area} — {', '.join(AREA_ORDER)}")
    return "\n".join(report.catalog_lines(area or None))


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나의 제목·영역·심각도·자동수정 여부."""
    if rule not in RULES:
        raise ValueError(f"그런 규칙이 없습니다: {rule}")
    return "\n".join(report.explain_lines(rule))


@mcp.tool()
@safe
def overview() -> str:
    """이 서버가 무엇을 하고 무엇을 하지 않는지."""
    text = "\n".join(report.overview_lines())
    if _ZONE is not None:
        result = audit_zone(_ZONE)
        text += "\n\n" + report.header(_ZONE, result) + "\n" + result.summary_line()
    return text


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
