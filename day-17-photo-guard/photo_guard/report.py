"""보고서 — 화면에 그대로 붙일 수 있는 글. 숫자는 재서 넣는다."""

from __future__ import annotations

from . import rules as rulesmod
from .audit import Audit
from .model import Photo

LIMITS = """이 도구가 하지 않는 것
  · HEIC/AVIF·TIFF 는 읽지 않습니다(보류) — 아이폰 기본 형식이라 이 도구의 가장 큰 구멍입니다.
  · MakerNote 안을 해석하지 않습니다 — 제조사 전용 칸이라 '무엇이 들었는지' 모른 채 지웁니다.
  · 화면 캡처 이미지 안의 글자(OCR)는 읽지 않습니다.
  · 이미 인터넷에 올라간 사본·썸네일 캐시는 되돌리지 못합니다.
  · 좌표가 진짜 그 장소인지 검증하지 않습니다(적힌 값을 그대로 읽습니다).
  · 사진의 '얼굴'은 판정하지 않습니다 — 사람이 보면 아는 것은 이 도구도 압니다.
"""

SEV_LABEL = {"block": "막음", "warn": "주의", "info": "참고"}


def header(photo: Photo) -> str:
    bits = [f"{photo.filename()} — {photo.fmt} · {photo.size:,}B"]
    if photo.width:
        bits.append(f"{photo.width}×{photo.height} ({photo.megapixels()}MP)")
    bits.append(f"메타데이터 필드 {photo.field_count()}개")
    lines = [" · ".join(bits)]
    loc = photo.location()
    when = photo.taken_at()
    extras = []
    if loc:
        extras.append(f"위치 {loc[0]:.5f},{loc[1]:.5f} ({loc[2]})")
    if when:
        extras.append(f"촬영 {when}")
    if photo.maker():
        extras.append(photo.maker())
    if extras:
        lines.append(" · ".join(extras))
    return "\n".join(lines)


def render_audit(a: Audit, severity: str = "info", limit: int = 40) -> str:
    counts = a.counts()
    lines = [header(a.photo), ""]
    lines.append(f"점수 {a.score}/100 · 판정 {a.verdict} · 규칙 {len(rulesmod.CATALOG)}종 확인")
    lines.append(f"막음 {counts['block']} · 주의 {counts['warn']} · 참고 {counts['info']}")
    if a.by_domain():
        lines.append("영역: " + " · ".join(f"{d} {n}" for d, n in a.by_domain()))
    lines.append("")
    picked = [f for f in a.findings
              if severity == "info" or
              (severity == "warn" and f.severity in ("block", "warn")) or
              (severity == "block" and f.severity == "block")]
    if not picked:
        lines.append("걸린 규칙이 없습니다." if severity == "info" else
                     f"{SEV_LABEL.get(severity, severity)} 등급으로 걸린 규칙이 없습니다.")
    for sev in ("block", "warn", "info"):
        group = [f for f in picked if f.severity == sev]
        if not group:
            continue
        lines.append(f"[{SEV_LABEL[sev]}]")
        for f in group[:limit]:
            lines.append(f"  [{f.rule.domain}] {f.rule.id} — {f.rule.title}")
            lines.append(f"      {f.detail}" + (f" · 샘플 '{f.sample}'" if f.sample else ""))
            lines.append(f"      → {f.rule.lesson} ({f.rule.fix})")
        if len(group) > limit:
            lines.append(f"  … {len(group) - limit}건 더")
    lines.append("")
    lines.append(LIMITS.strip())
    return "\n".join(lines)


def render_fields(photo: Photo, limit: int = 60) -> str:
    rows = photo.fields(limit=limit)
    lines = [header(photo), ""]
    if not rows:
        lines.append("메타데이터 필드가 없습니다.")
    for row in rows:
        group = f" [{row.group}]" if row.group else ""
        lines.append(f"{row.source}{group} · {row.name} = {row.short(60)}")
    return "\n".join(lines)


def render_location(photo: Photo) -> str:
    lines = [header(photo), ""]
    loc = photo.location()
    if loc is None:
        lines.append("위경도가 없습니다.")
    else:
        lat, lon, source = loc
        from .exif import _fmt_dms
        lines.append(f"좌표 {lat:.6f}, {lon:.6f} ({source})")
        lines.append(f"     {_fmt_dms(lat, 'N', 'S')} {_fmt_dms(lon, 'E', 'W')}")
        lines.append("     지도 링크를 만들지 않습니다 — 좌표는 좌표로만 다룹니다.")
    exif_loc = photo.exif_location()
    if exif_loc:
        if exif_loc.altitude is not None:
            lines.append(f"고도 {exif_loc.altitude:.1f}m")
        if exif_loc.direction is not None:
            lines.append(f"방향 {exif_loc.direction:.0f}°")
        if exif_loc.date_stamp or exif_loc.time_stamp:
            lines.append(f"GPS 시각 {exif_loc.date_stamp} {exif_loc.time_stamp} (UTC)")
    if photo.xmp_location() and not exif_loc:
        lines.append("(XMP 에만 있는 좌표입니다)")
    return "\n".join(lines)


def render_device(photo: Photo) -> str:
    rows: list[str] = []
    if photo.maker():
        rows.append(f"기종 {photo.maker()}")
    if photo.software():
        rows.append(f"소프트웨어 {photo.software()}")
    for name, value in photo.serials().items():
        rows.append(f"{name} = {value}")
    if photo.exif:
        for name in ("HostComputer", "LensModel", "ImageUniqueID"):
            value = photo.exif.str(name)
            if value:
                rows.append(f"{name} = {value}")
        if photo.exif.get("MakerNote") is not None:
            rows.append(f"MakerNote = {len(photo.exif.get('MakerNote').raw or b''):,}B (해석하지 않음)")
    if photo.xmp:
        for name in ("CreatorTool", "Lens", "OwnerName"):
            value = photo.xmp.get(name)
            if value:
                rows.append(f"XMP:{name} = {value}")
    lines = [header(photo), ""]
    lines += rows or ["기기 정보가 없습니다."]
    return "\n".join(lines)


def render_thumbnail(photo: Photo) -> str:
    lines = [header(photo), ""]
    thumb = photo.thumbnail()
    if not thumb:
        lines.append("EXIF 안의 썸네일이 없습니다.")
        return "\n".join(lines)
    lines.append(f"썸네일 {len(thumb):,}B · {photo.exif.thumbnail_mime if photo.exif else ''}")
    from .rules import _thumb_differs
    differs, diff, why = _thumb_differs(photo)
    lines.append(f"본 사진과 비교: {'다른 장면' if differs else '같은 장면'} · {why}")
    if differs:
        lines.append("→ 자르거나 가린 뒤에도 썸네일은 그 전 장면을 보여 줍니다.")
    else:
        lines.append("→ 같은 장면이라도, 파일 하나에 사진이 두 장 들어 있다는 사실은 그대로입니다.")
    return "\n".join(lines)


def render_plan(p: "object") -> str:
    from .strip import Plan
    assert isinstance(p, Plan)
    photo = p.photo
    lines = [header(photo), ""]
    if p.only == "exif":
        lines.append("모드: EXIF 만 지우기 (흔한 방법을 일부러 재현)")
    if not p.actions:
        lines.append("지울 칸이 없습니다.")
    for action in p.actions:
        lines.append(f"  · {action.what} {action.count}개 · {action.bytes:,}B — {action.note}")
    if p.keeps:
        lines.append(f"남김: {', '.join(p.keeps)} (색에 필요)")
    if p.reencode:
        lines.append("회전 보정: 픽셀을 돌려 저장합니다 — 다시 인코딩(품질 95), 완전 동일 아님")
    lines.append(f"지울 바이트 합계 {p.total_bytes:,}B / {photo.size:,}B")
    lines.append("원본은 그대로 둡니다 — 새 파일 이름을 주세요.")
    return "\n".join(lines)


def render_strip(result: "object") -> str:
    from .audit import audit
    from .strip import StripResult
    assert isinstance(result, StripResult)
    before = result.before
    after = result.after
    a = audit(before)
    b = audit(after)
    lines = [header(before), ""]
    lines += result.lines()
    lines.append("")
    lines.append("전 → 후")
    lines.append(f"점수 {a.score} → {b.score} · 판정 {a.verdict} → {b.verdict}")
    lines.append(f"막음 {a.counts()['block']} → {b.counts()['block']} · "
                 f"주의 {a.counts()['warn']} → {b.counts()['warn']}")
    lines.append(f"메타데이터 필드 {before.field_count()} → {after.field_count()}")
    lines.append(f"위경도 {'있음' if before.location() else '없음'} → "
                 f"{'있음' if after.location() else '없음'}")
    if result.upright_lost:
        lines.append(f"주의 — 회전 표시(Orientation={before.orientation()})를 지웠는데 픽셀은 돌리지 않았습니다. "
                     "보는 프로그램에 따라 사진이 눕습니다.")
    elif result.reencoded:
        lines.append("회전 보정: 픽셀을 돌려 다시 인코딩했습니다(품질 95) — 위의 픽셀 차이 참고")
    elif result.pixel_same:
        lines.append("픽셀 동일 — 사진은 그대로, 설명만 사라졌습니다")
    else:
        lines.append(result.pixel_note)
    return "\n".join(lines)
