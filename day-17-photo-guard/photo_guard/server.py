"""MCP 배선 — 열두 툴. 읽기는 파일에서, 지우기는 새 파일에만.

    python -m photo_guard.server

    {"mcpServers": {"photo-guard": {
      "command": "python", "args": ["-m", "photo_guard.server"],
      "env": {"PHOTO_GUARD_DIR": "/path/to/photos"}}}}

`PHOTO_GUARD_DIR` 를 주면 상대 경로가 그 폴더 안으로 제한된다.
"""

from __future__ import annotations

import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import report as reportmod
from . import rules as rulesmod
from .audit import audit
from .model import Photo, PhotoError, load
from .report import LIMITS
from .store import Store
from .strip import apply, compare_photos as compare_impl, plan

OVERVIEW_TEXT = """photo-guard — 사진을 보내기 전에 '무엇을 같이 보내는지' 잰다.

1. open_photo 로 한 장을 읽습니다 → ref.
2. check_photo 는 규칙 48종을 돌려 점수·판정(통과/주의/보류)을 냅니다.
   find_problems 는 걸린 것만, where_and_when 은 좌표와 촬영 시각,
   thumbnail_report 는 EXIF 안의 작은 사본이 본 사진과 같은 장면인지를 보여 줍니다.
3. strip_plan 은 무엇을 지우고 무엇을 남길지 미리 보여 주고(dry run),
   apply_strip 은 새 파일에 진짜로 지웁니다.
4. compare_photos 로 전/후를 같은 규칙으로 다시 재서 남은 것이 0인지 확인합니다.

이 도구가 서는 자리
· 화면에 안 보이는 것이 파일에는 있습니다 — 위경도·기기 일련번호·소유자 이름·편집 이력,
  그리고 파일 하나에 든 두 번째 사진(EXIF 썸네일)까지.
· 그래서 세는 것: EXIF·XMP·확장 XMP·IPTC·PNG 글 칸·JPEG 주석, 그 안의 위치·사람·기기·시간.
· 지우는 것은 메타데이터 칸뿐입니다. 픽셀은 건드리지 않고(회전 보정은 예외, 그 사실을 적습니다),
  색에 필요한 ICC·Adobe 칸은 남깁니다.

""" + LIMITS

mcp = MCPServer(
    name="photo-guard",
    title="photo-guard",
    version="0.1.0",
    instructions=(
        "사진을 보내기 전에 파일에 남은 것을 잽니다. open_photo 로 읽고 check_photo 로 규칙 48종을 돌린 뒤, "
        "where_and_when·thumbnail_report 로 무엇이 남았는지 확인하고, strip_plan 으로 지울 칸을 확인한 다음 "
        "apply_strip 으로 새 파일에 지웁니다. HEIC·MakerNote 안쪽·화면 속 글자는 판정하지 않습니다."
    ),
)

STORE = Store()


def _root() -> Path | None:
    root = os.environ.get("PHOTO_GUARD_DIR")
    return Path(root).expanduser() if root else None


def _path(value: str) -> str:
    root = _root()
    p = Path(value).expanduser()
    if root is not None and not p.is_absolute():
        p = root / p
        resolved = p.resolve()
        if root.resolve() not in resolved.parents and resolved != root.resolve():
            raise PhotoError(f"{value} 는 PHOTO_GUARD_DIR 밖입니다")
    return str(p)


def _fail(exc: Exception) -> str:
    return f"오류: {exc}"


def _get(ref: str) -> Photo:
    return STORE.get(ref).photo


@mcp.tool()
def open_photo(path: str) -> str:
    """사진 한 장을 읽고 ref 를 돌려줍니다. 원본은 쓰지 않습니다."""
    try:
        photo = load(_path(path))
    except (PhotoError, OSError) as exc:
        return _fail(exc)
    ref = STORE.put(photo, origin=path)
    lines = [f"ref {ref} — {reportmod.header(photo)}"]
    if photo.notes:
        lines += [f"  · {n}" for n in photo.notes]
    return "\n".join(lines)


@mcp.tool()
def check_photo(ref: str, severity: str = "info") -> str:
    """규칙 48종으로 점수·판정(통과/주의/보류)을 냅니다. severity=block|warn|info."""
    try:
        photo = _get(ref)
    except KeyError as exc:
        return _fail(exc)
    return reportmod.render_audit(audit(photo), severity=severity)


@mcp.tool()
def find_problems(ref: str, severity: str = "block") -> str:
    """걸린 규칙만 보여 줍니다 (기본: 막음 등급)."""
    try:
        photo = _get(ref)
    except KeyError as exc:
        return _fail(exc)
    a = audit(photo)
    if not a.findings:
        return f"{photo.filename()} — 걸린 규칙이 없습니다 (점수 {a.score}, 판정 {a.verdict})"
    return reportmod.render_audit(a, severity=severity)


@mcp.tool()
def where_and_when(ref: str) -> str:
    """위경도(도분초)·고도·방향·GPS 시각과 촬영 시각을 보여 줍니다."""
    try:
        photo = _get(ref)
    except KeyError as exc:
        return _fail(exc)
    return reportmod.render_location(photo)


@mcp.tool()
def device_report(ref: str) -> str:
    """기종·소프트웨어·일련번호·소유자·MakerNote 크기."""
    try:
        photo = _get(ref)
    except KeyError as exc:
        return _fail(exc)
    return reportmod.render_device(photo)


@mcp.tool()
def thumbnail_report(ref: str) -> str:
    """EXIF 안의 썸네일이 있는지, 본 사진과 같은 장면인지."""
    try:
        photo = _get(ref)
    except KeyError as exc:
        return _fail(exc)
    return reportmod.render_thumbnail(photo)


@mcp.tool()
def list_fields(ref: str, limit: int = 60) -> str:
    """메타데이터 필드를 출처·이름·값으로 나열합니다."""
    try:
        photo = _get(ref)
    except KeyError as exc:
        return _fail(exc)
    return reportmod.render_fields(photo, limit=limit)


@mcp.tool()
def strip_plan(ref: str, keep_icc: bool = True, repair_orientation: bool = True,
               only: str = "") -> str:
    """무엇을 지우고 무엇을 남길지 미리 보여 줍니다 (dry run). only='exif' 는 EXIF 만."""
    try:
        photo = _get(ref)
        p = plan(photo, keep_icc=keep_icc, repair_orientation=repair_orientation, only=only)
    except (KeyError, PhotoError) as exc:
        return _fail(exc)
    return reportmod.render_plan(p)


@mcp.tool()
def apply_strip(ref: str, out_path: str, keep_icc: bool = True,
                repair_orientation: bool = True, only: str = "") -> str:
    """새 파일에 지우기를 적용하고, 다시 읽어 남은 것과 픽셀을 확인합니다."""
    try:
        photo = _get(ref)
        result = apply(photo, _path(out_path), keep_icc=keep_icc,
                       repair_orientation=repair_orientation, only=only)
        new_ref = STORE.put(result.after, origin=result.out_path)
    except (KeyError, PhotoError, OSError) as exc:
        return _fail(exc)
    text = reportmod.render_strip(result)
    return f"{text}\n\n새 ref: {new_ref} (compare_photos 로 전/후를 다시 잴 수 있습니다)"


@mcp.tool()
def compare_photos(before_ref: str, after_ref: str) -> str:
    """지우기 전/후를 같은 규칙으로 다시 재서 비교합니다."""
    try:
        before = _get(before_ref)
        after = _get(after_ref)
    except KeyError as exc:
        return _fail(exc)
    d = compare_impl(before, after)
    if d["pixel_same"]:
        pixel = "동일(회전 보정 후 · 재인코딩)" if d["orientation_before"] != 1 else "동일"
    else:
        pixel = f"평균 차이 {d['pixel_mean']}/255"
    lines = [
        f"{before.filename()} → {after.filename()}",
        f"점수 {d['before_score']} → {d['after_score']} · 판정 {d['before_verdict']} → {d['after_verdict']}",
        f"막음 {d['before_counts']['block']} → {d['after_counts']['block']} · "
        f"주의 {d['before_counts']['warn']} → {d['after_counts']['warn']}",
        f"메타데이터 필드 {d['before_fields']} → {d['after_fields']}",
        f"크기 {d['before_size']:,}B → {d['after_size']:,}B",
        f"위경도 {' + '.join(d['gps_before']) or '없음'} → {' + '.join(d['gps_after']) or '없음'}",
        f"픽셀 {pixel}",
        (f"주의 — Orientation={d['orientation_before']} 표시가 사라졌는데 픽셀은 그대로입니다 (사진이 눕습니다)"
         if d["upright_lost"] else "방향 표시 유지/보정됨"),
        f"사라진 규칙 {', '.join(d['lost_rules']) or '없음'} · 새로 걸린 규칙 {', '.join(d['new_rules']) or '없음'}",
    ]
    return "\n".join(lines)


@mcp.tool()
def rule_catalog(domain: str = "") -> str:
    """규칙 48종의 뜻·문제 아닌 때·고치는 방법."""
    rows = [r for r in rulesmod.catalog_rows() if not domain or r["domain"] == domain]
    if not rows:
        return f"'{domain}' 영역의 규칙이 없습니다. 영역: {', '.join(rulesmod.DOMAINS.values())}"
    lines = [f"규칙 {len(rows)}종" + (f" ({domain})" if domain else "")]
    for r in rows:
        lines.append(f"[{r['severity']}] {r['id']} ({r['domain']}) — {r['title']}")
        lines.append(f"    왜: {r['lesson']}")
        lines.append(f"    문제 아닌 때: {r['fine_when']}")
        lines.append(f"    고치기: {r['fix']}")
    return "\n".join(lines)


@mcp.tool()
def overview() -> str:
    """이 서버가 서는 자리와 하지 않는 것."""
    return OVERVIEW_TEXT


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
