"""지우기 — 계획(dry run) → 새 파일에 적용 → 다시 재서 확인.

원본은 절대 덮어쓰지 않는다. 같은 경로를 주면 거부한다. 남기는 것과 지우는 것을
이름으로 보여 주고(ICC·Adobe 는 색 때문에 남긴다), 적용 뒤에는 새 파일을 다시 읽어
'남은 메타데이터 0'과 '픽셀 동일'을 스스로 확인한다.

`only="exif"` 는 일부러 'EXIF 만 지우는' 흔한 방법을 재현하기 위한 것이다 —
XMP 에 같은 좌표가 남는 것을 보여 주는 데 쓴다.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path

from . import jpeg as jpegmod
from . import pixels as pixelmod
from . import png as pngmod
from . import webp as webpmod
from .audit import audit
from .model import Photo, PhotoError, load

KEEP_JPEG = {"JFIF", "ICC", "Adobe"}
DROP_JPEG = {"EXIF", "XMP", "XMP-EXT", "IPTC", "COM", "APP1", "APP12", "Ducky", "APP13", "APP15"}


@dataclass
class Action:
    what: str
    count: int
    bytes: int
    note: str = ""


@dataclass
class Plan:
    photo: Photo
    actions: list[Action] = field(default_factory=list)
    keeps: list[str] = field(default_factory=list)
    only: str = ""
    repair_orientation: bool = True
    reencode: bool = False
    total_bytes: int = 0

    def summary(self) -> str:
        return " · ".join(f"{a.what} {a.count}개" for a in self.actions) or "지울 것 없음"


def plan(photo: Photo, *, keep_icc: bool = True, repair_orientation: bool = True,
         only: str = "") -> Plan:
    p = Plan(photo=photo, only=only, repair_orientation=repair_orientation)
    if photo.fmt == "JPEG" and photo.jpeg is not None:
        if only == "exif":
            targets = [s for s in photo.jpeg.segments if s.label() == "EXIF"]
            groups = {"EXIF": targets}
        else:
            groups = {}
            for seg in photo.jpeg.segments:
                label = seg.label()
                if seg.kind() == "metadata":
                    groups.setdefault(label, []).append(seg)
            if not keep_icc:
                groups.setdefault("ICC", []).extend(photo.jpeg.of("ICC"))
        for label, segs in groups.items():
            if not segs:
                continue
            p.actions.append(Action(label, len(segs), sum(s.size for s in segs),
                                    "색 프로파일" if label == "ICC" else "메타데이터"))
        for seg in photo.jpeg.segments:
            label = seg.label()
            if seg.kind() == "color" or label in KEEP_JPEG:
                if label not in p.keeps:
                    p.keeps.append(label)
            if label == "ICC" and keep_icc and label not in p.keeps:
                p.keeps.append(label)
    elif photo.fmt == "PNG" and photo.png is not None:
        groups = {}
        for chunk in photo.png.chunks:
            if chunk.type in pngmod.METADATA_CHUNKS:
                groups.setdefault(chunk.type, []).append(chunk)
        for label, chunks in groups.items():
            p.actions.append(Action(label, len(chunks), sum(c.size() for c in chunks), "PNG 메타데이터"))
        p.keeps = [c.type for c in photo.png.chunks if c.type in pngmod.COLOR_CHUNKS]
    elif photo.fmt == "WEBP" and photo.webp is not None:
        groups = {}
        for chunk in photo.webp.chunks:
            if chunk.fourcc in ("EXIF", "XMP "):
                groups.setdefault(chunk.fourcc.strip(), []).append(chunk)
        for label, chunks in groups.items():
            p.actions.append(Action(label, len(chunks), sum(c.size() for c in chunks), "WebP 메타데이터"))
        p.keeps = [c.fourcc for c in photo.webp.chunks if c.fourcc == "ICCP"]
    else:
        raise PhotoError(f"{photo.fmt} 형식은 지우기를 지원하지 않습니다 (판정 보류)")
    p.total_bytes = sum(a.bytes for a in p.actions)
    p.reencode = bool(repair_orientation and photo.orientation() != 1 and photo.fmt == "JPEG")
    return p


@dataclass
class StripResult:
    out_path: str
    before: object
    after: object
    written: int
    removed_bytes: int  # 실제로 지운 메타데이터 바이트
    reencoded: bool
    pixel_note: str
    pixel_same: bool
    removed: list[Action]
    upright_lost: bool = False

    def lines(self) -> list[str]:
        out = [
            f"저장: {self.out_path}",
            f"지운 칸 {sum(a.count for a in self.removed)}개 · 메타데이터 {self.removed_bytes:,}B",
            f"크기 {self.before.size:,}B → {self.written:,}B"
            + (f" (재인코딩으로 +{self.written - self.before.size:,}B)" if self.written > self.before.size else ""),
            self.pixel_note,
        ]
        return out


def _strip_jpeg(photo: Photo, p: Plan) -> bytes:
    assert photo.jpeg is not None
    keep = {"JFIF", "ICC", "Adobe"}
    if not p.repair_orientation and photo.orientation() != 1:
        # 표시를 지우면 눕는다 — 그 사실은 verify 쪽에서 '사진이 달라짐'으로 드러난다
        pass
    if p.only == "exif":
        segs = [s for s in photo.jpeg.segments if s.label() != "EXIF"]
    else:
        segs = [s for s in photo.jpeg.segments
                if s.kind() == "image" or s.label() in keep]
    out = bytearray(b"\xFF\xD8")
    for seg in segs:
        if seg.marker == jpegmod.SOS:
            continue
        if seg.marker in jpegmod.STANDALONE:
            out += bytes([0xFF, seg.marker])
        else:
            out += bytes([0xFF, seg.marker]) + (len(seg.payload) + 2).to_bytes(2, "big") + seg.payload
    out += photo.jpeg.tail
    return bytes(out)


def _strip_png(photo: Photo, p: Plan) -> bytes:
    assert photo.png is not None
    return pngmod.build(photo.png)


def _strip_webp(photo: Photo, p: Plan) -> bytes:
    assert photo.webp is not None
    return webpmod.build(photo.webp)


def apply(photo: Photo, out_path: str | Path, *, keep_icc: bool = True,
          repair_orientation: bool = True, only: str = "") -> StripResult:
    p = plan(photo, keep_icc=keep_icc, repair_orientation=repair_orientation, only=only)
    out = Path(out_path)
    src = Path(photo.path).resolve()
    if out.resolve() == src:
        raise PhotoError("원본 경로에는 쓰지 않습니다 — 새 파일 이름을 주세요")
    if out.exists():
        raise PhotoError(f"이미 있는 파일입니다: {out} — 덮어쓰지 않습니다")
    if photo.fmt == "JPEG":
        data = _strip_jpeg(photo, p)
    elif photo.fmt == "PNG":
        data = _strip_png(photo, p)
    elif photo.fmt == "WEBP":
        data = _strip_webp(photo, p)
    else:
        raise PhotoError(f"{photo.fmt} 형식은 지우기를 지원하지 않습니다")
    reencoded = False
    if repair_orientation and photo.orientation() != 1:
        data = pixelmod.transpose(data, photo.orientation())
        reencoded = True
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    after = load(out)
    if reencoded:
        diff = pixelmod.compare_oriented(photo, data)
        pixel_same = diff.mean_abs <= 1.0
        pixel_note = (f"회전 보정으로 다시 인코딩 — 보이는 사진 기준 픽셀 평균 차이 "
                      f"{diff.mean_abs:.2f}/255 (품질 95, 완전 동일 아님)")
    else:
        diff = pixelmod.compare(photo.data, data)
        pixel_same = diff.same
        pixel_note = "픽셀 동일 — 다시 인코딩하지 않았습니다" if diff.same else diff.line()
    upright_lost = (not reencoded and photo.orientation() != 1)
    return StripResult(
        out_path=str(out), before=photo, after=after, written=len(data),
        removed_bytes=sum(a.bytes for a in p.actions), reencoded=reencoded,
        pixel_note=pixel_note, pixel_same=pixel_same,
        removed=[a for a in p.actions if a.count], upright_lost=upright_lost,
    )


def compare_photos(before: Photo, after: Photo) -> dict:
    """전/후를 같은 규칙으로 다시 잰다."""
    a = audit(before)
    b = audit(after)
    raw = pixelmod.compare(before.data, after.data)
    diff = pixelmod.compare_oriented(before, after.data)
    upright_lost = (before.orientation() != 1 and after.orientation() == 1 and raw.same)
    return {
        "before_score": a.score, "after_score": b.score,
        "before_verdict": a.verdict, "after_verdict": b.verdict,
        "before_counts": a.counts(), "after_counts": b.counts(),
        "before_fields": before.field_count(), "after_fields": after.field_count(),
        "before_size": before.size, "after_size": after.size,
        "gps_before": before.gps_sources(), "gps_after": after.gps_sources(),
        "pixel_same": diff.same, "pixel_mean": round(diff.mean_abs, 2),
        "raw_same": raw.same, "orientation_before": before.orientation(),
        "orientation_after": after.orientation(), "upright_lost": upright_lost,
        "lost_rules": sorted(set(a.triggered()) - set(b.triggered())),
        "new_rules": sorted(set(b.triggered()) - set(a.triggered())),
    }
