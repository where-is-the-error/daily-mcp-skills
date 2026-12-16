"""MCP 배선 — 열여덟 툴. 원본을 고치지 않고, `scrub_track` 만 새 파일을 쓴다.

    python -m gpx_guard.server

    {"mcpServers": {"gpx-guard": {
      "command": "python", "args": ["-m", "gpx_guard.server"],
      "env": {"GPX_GUARD_DIR": "/path/to/workspace"}}}}

`GPX_GUARD_DIR` 를 주면 경로가 그 폴더 밖으로 나가지 않는다. `scrub_track` 은
**원본이 아닌 다른 경로**에만 쓰고, 쓴 파일을 스스로 다시 읽어 잰다.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import bundle, cluster as cluster_mod, gpx as gpx_mod, measure as measure_mod
from . import geo, metadata, privacy, quality, report, routine, rules, scrub

mcp = MCPServer(
    name="gpx-guard",
    title="gpx-guard",
    version="0.1.0",
    instructions=(
        "GPX 를 공개하기 전에 무엇이 드러나는지 읽습니다. open_track 으로 파일을 열고 "
        "track_report 로 점수·판정(통과/주의/보류)을 봅니다. privacy_report 는 시작·끝·"
        "왕복·머묾을, routine_report 는 시각 습관을, metadata_report 는 작성자·기기·생체 "
        "값을 봅니다. scan_folder 는 여러 파일이 같은 칸에서 시작하는지(집이 좁혀지는지)를 "
        "보고, scrub_track 은 위치를 지운 새 파일을 써서 스스로 다시 잽니다. 원본은 고치지 "
        "않고, 읽지 못한 파일은 통과로 바꾸지 않습니다."
    ),
)

_STATE: dict[str, object] = {}


def safe(fn):
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, FileNotFoundError, KeyError, OSError) as exc:
            return f"오류: {exc}"
    return inner


def _root() -> Path | None:
    root = os.environ.get("GPX_GUARD_DIR")
    return Path(root).expanduser().resolve() if root else None


def _resolve(path: str, must_exist: bool = True) -> Path:
    root = _root()
    candidate = Path(path).expanduser()
    if root and not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if root:
        try:
            resolved.relative_to(root)
        except ValueError:
            raise ValueError(f"{path} 는 GPX_GUARD_DIR 밖입니다")
    if must_exist and not resolved.exists():
        raise FileNotFoundError(str(resolved))
    return resolved


def _parse_home(home: str) -> tuple[float, float] | None:
    if not home:
        return None
    try:
        lat, lon = (float(part) for part in home.replace(" ", "").split(","))
    except ValueError:
        raise ValueError("home 은 '위도,경도' 형식입니다")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("home 범위가 이상합니다")
    return lat, lon


def _audit() -> bundle.Audit:
    audit = _STATE.get("audit")
    if audit is None:
        raise ValueError("먼저 open_track 으로 파일을 여세요")
    return audit  # type: ignore[return-value]


@mcp.tool()
@safe
def open_track(path: str, home: str = "", tz: str = "") -> str:
    """GPX 를 열고 요약한다 — 점·거리·판정. home 은 '위도,경도', tz 는 'Asia/Seoul'."""
    target = _resolve(path)
    audit = bundle.audit_file(target, home=_parse_home(home), tz=tz or None)
    _STATE["audit"] = audit
    if not audit.readable:
        return f"열지 못했습니다: {audit.name}\n" + report.render_brief(audit)
    return f"열었습니다: {audit.name}\n" + report.render_brief(audit) + "\n" + report.render_measure(audit)


@mcp.tool()
@safe
def track_report(limit: int = 8) -> str:
    """연 파일의 전체 보고 — 점수·판정과 영역별 걸린 것, 한계."""
    return report.render_summary(_audit(), limit=limit)


@mcp.tool()
@safe
def measure_track() -> str:
    """거리·걸린 시간·움직인 시간·속도·오르내림. 단위와 문턱을 함께 말한다."""
    return report.render_measure(_audit())


@mcp.tool()
@safe
def privacy_report() -> str:
    """시작·끝·왕복·출발 전 머묾·중간 재방문 — 이 파일이 어디를 가리키는가."""
    audit = _audit()
    return report.render_place(audit) + "\n\n" + report.render_area(audit, "priv", limit=12)


@mcp.tool()
@safe
def routine_report() -> str:
    """시각 습관 — 시작 요일·시각, 시간대를 아는지."""
    audit = _audit()
    lines = [report.render_area(audit, "rout", limit=8)]
    if audit.routine and audit.routine.start:
        lines.append("")
        lines.append(f"시작 {audit.routine.start_local:%Y-%m-%d %H:%M} · "
                     f"{audit.routine.weekday}요일 {audit.routine.hour}시 "
                     f"({'지역 시각' if audit.tz else '파일 시각'})")
    return "\n".join(lines)


@mcp.tool()
@safe
def metadata_report() -> str:
    """작성자·앱·기기·생체 값 — 좌표 밖에서 사람을 가리키는 것."""
    audit = _audit()
    return (report.render_area(audit, "meta", limit=10) + "\n\n"
            + report.render_area(audit, "sens", limit=10))


@mcp.tool()
@safe
def quality_report() -> str:
    """점이 물리적으로 말이 되는가 — 속도 튐·중복·시각 역행·고도 튐·정확도."""
    audit = _audit()
    lines = [report.render_area(audit, "qual", limit=12)]
    if audit.quality:
        lines.append("")
        lines.append(f"속도 상한 {audit.quality.speed_limit:.0f}m/s "
                     f"({audit.quality.speed_basis}) · 쌍 {len(audit.quality.pairs):,}개")
    return "\n".join(lines)


@mcp.tool()
@safe
def text_report() -> str:
    """이름·설명·메모·경유지 이름에 적힌 것 — 집·직장·연락처·링크."""
    audit = _audit()
    return (report.render_area(audit, "text", limit=10) + "\n\n"
            + report.render_area(audit, "way", limit=10))


@mcp.tool()
@safe
def find_text(term: str) -> str:
    """글자 안에서 말을 찾는다(대소문자 무시). 값은 숫자를 가려 보여 준다."""
    audit = _audit()
    needle = term.strip().lower()
    if not needle:
        raise ValueError("찾을 말을 주세요")
    hits = [(where, value) for where, value in audit.gpx.text_fields()
            if needle in value.lower()]
    if not hits:
        return f"'{term}' 를 찾지 못했습니다 (글자 필드 {len(audit.gpx.text_fields())}개 확인)"
    lines = [f"'{term}' — {len(hits)}곳"]
    for where, value in hits[:12]:
        lines.append(f"· {where}: {privacy.masked(value)}")
    return "\n".join(lines)


@mcp.tool()
@safe
def scan_folder(path: str, home: str = "", tz: str = "") -> str:
    """폴더의 GPX 전부 — 같은 칸에서 시작하는지, 같은 요일·시각인지."""
    scan = bundle.scan(_resolve(path), home=_parse_home(home), tz=tz or None)
    _STATE["scan"] = scan
    return report.render_scan(scan, limit=12)


@mcp.tool()
@safe
def home_candidates() -> str:
    """여러 파일의 시작·끝을 모아 집 후보를 좁힌다 — 몇 m 안까지 좁혀지는가."""
    scan = _STATE.get("scan")
    if scan is None:
        raise ValueError("먼저 scan_folder 로 여러 파일을 보세요")
    candidates = cluster_mod.Candidates(scan.clusters).ranked()
    if not candidates:
        return "같은 칸에서 시작·종료한 묶음이 없습니다 — 집 후보를 좁힐 수 없습니다"
    lines = [f"집 후보 {len(candidates)}곳 (같은 100m 칸에 2개 이상)"]
    for item in candidates[:6]:
        lines.append(f"· 칸 {item['key']} — 파일 {item['files']}개 · 흩어짐 "
                     f"{item['spread_m']:.0f}m · {item['precision']} 수준")
        lines.append(f"  {', '.join(item['names'][:5])}")
    lines.append("")
    lines.append("무게중심 좌표는 출력하지 않습니다 — 100m 칸까지만 말합니다. "
                 "그 칸이 곧 '어느 골목인지'이기 때문입니다.")
    return "\n".join(lines)


@mcp.tool()
@safe
def cluster_report() -> str:
    """여러 파일의 시작·끝 묶음과 습관 패턴."""
    scan = _STATE.get("scan")
    if scan is None:
        raise ValueError("먼저 scan_folder 로 여러 파일을 보세요")
    lines = [report.render_scan(scan, limit=3)]
    if scan.patterns:
        lines.append("")
        lines.append(f"시작 시각이 있는 파일 {len(scan.patterns.entries)}개 · "
                     f"가장 잦은 때 {scan.patterns.buckets.most_common(3)}")
    return "\n".join(lines)


@mcp.tool()
@safe
def compare_tracks(other: str) -> str:
    """연 파일과 다른 파일을 나란히 — 거리·시작 칸·시각."""
    audit = _audit()
    second = bundle.audit_file(_resolve(other), home=audit.home, tz=audit.tz or None)
    rows = []
    for label, item in (("A", audit), ("B", second)):
        m = item.measurement
        rows.append(f"{label} {item.name}: 점 {m.points:,} · "
                    f"{geo.pretty_distance(m.distance)} · "
                    f"{item.score}/100 {item.verdict}")
    same = (audit.gpx.points and second.gpx.points
            and geo.grid_key(audit.gpx.points[0].lat, audit.gpx.points[0].lon)
            == geo.grid_key(second.gpx.points[0].lat, second.gpx.points[0].lon))
    rows.append(f"시작 칸 {'같음 — 두 기록은 같은 자리에서 시작했다' if same else '다름'}")
    return "\n".join(rows)


@mcp.tool()
@safe
def scrub_track(output: str, radius: float = 500.0, home: str = "",
                strip_time: bool = False, strip_ele: bool = False,
                simplify: float = 0.0) -> str:
    """위치를 지운 새 GPX 를 쓰고, 쓴 파일을 다시 읽어 잰다. 원본은 건드리지 않는다."""
    audit = _audit()
    target = _resolve(output, must_exist=False)
    cleaned = scrub.clean_and_verify(
        audit.path, target, radius=radius, home=_parse_home(home) or audit.home,
        strip_time=strip_time, strip_ele=strip_ele,
        simplify_tolerance=simplify or None, tz=audit.tz or None)
    _STATE["clean"] = cleaned
    return report.render_clean(cleaned) + f"\n→ {target}"


@mcp.tool()
@safe
def verify_scrub() -> str:
    """방금 쓴 파일을 다시 재 결과 — 사라진 규칙과 남은 규칙."""
    cleaned = _STATE.get("clean")
    if cleaned is None:
        raise ValueError("먼저 scrub_track 으로 고친 파일을 만드세요")
    lines = [report.render_clean(cleaned)]
    lines.append("")
    lines.append("남은 것")
    lines.append(report.render_findings(cleaned.after.sorted(), limit=10))
    return "\n".join(lines)


@mcp.tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 목록 — 영역(fmt·mea·qual·priv·meta·text·sens·way·rout·multi)별."""
    return rules.catalog_text(area or None)


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나 — 왜, 어떻게 고치나, 걸리지 않은 파일은 어떤 모양인가."""
    spec = rules.get(rule)
    return (f"[{spec.rule}] {spec.title}\n"
            f"심각도 {spec.severity} · 영역 {spec.area}\n"
            f"왜 — {spec.why}\n"
            f"고치기 — {spec.fix}\n"
            f"기준 — {spec.ok}")


@mcp.tool()
@safe
def overview() -> str:
    """이 도구가 무엇을 보고 무엇을 보지 않는지."""
    from collections import Counter

    counts = Counter(rule.area for rule in rules.all_rules())
    return "\n".join([
        "gpx-guard — GPX 를 올리기 전에 읽는다",
        f"규칙 {len(rules.all_rules())}종 · 툴 18개 · 영역 {len(rules.AREA_ORDER)}개",
        "영역 — " + ", ".join(f"{rules.AREA_TITLE[area].split(' — ')[0]}({counts[area]})"
                              for area in rules.AREA_ORDER),
        "",
        "읽는 것 — 시작·끝·왕복·머묾 · 시각 습관 · 작성자·앱·기기 · 심박·파워 · "
        "이름·설명·경유지 · 속도 튐·중복·고도 튐 · 여러 파일의 공통 시작 칸",
        "하지 않는 것 — 좌표를 주소로 바꾸기 · 지도에 그리기 · 원본 수정 · "
        "이미 올린 사본 지우기",
        "",
        "한계 — " + bundle.LIMITS,
    ])


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
