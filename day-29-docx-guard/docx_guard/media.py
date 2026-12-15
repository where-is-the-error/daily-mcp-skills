"""사진·첨부 — 파일 안에 남은 그림.

그림을 지워도 `word/media/` 의 파일은 남는다. 남은 그림은 파일 크기와 함께
**지운 장면**을 품고 있다. 그리고 사진 자체에 촬영 기기·위치가 들어 있을 수 있다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import pii, rules
from .model import Finding
from .package import Package

MEDIA_PREFIX = "word/media/"
VECTOR = (".emf", ".wmf")
RASTER = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".webp")
PERSONAL_NAME = re.compile(r"^[가-힣]{2,4}[_\-\s]")


@dataclass
class MediaScan:
    files: dict[str, int] = field(default_factory=dict)
    referenced: set[str] = field(default_factory=set)
    orphans: list[str] = field(default_factory=list)
    exif: dict[str, list[str]] = field(default_factory=dict)
    huge: list[str] = field(default_factory=list)
    vectors: list[str] = field(default_factory=list)
    personal: list[str] = field(default_factory=list)

    @property
    def total_bytes(self) -> int:
        return sum(self.files.values())

    @property
    def orphan_bytes(self) -> int:
        return sum(self.files.get(name, 0) for name in self.orphans)

    def as_dict(self) -> dict:
        return {
            "files": len(self.files),
            "bytes": self.total_bytes,
            "referenced": len(self.referenced),
            "orphans": list(self.orphans),
            "orphan_bytes": self.orphan_bytes,
            "exif": {name: list(marks) for name, marks in self.exif.items()},
            "huge": list(self.huge),
            "vectors": list(self.vectors),
            "personal": list(self.personal),
        }


def _exif_markers(raw: bytes) -> list[str]:
    marks: list[str] = []
    if b"Exif\x00\x00" in raw:
        marks.append("Exif")
    if b"eXIf" in raw:
        marks.append("eXIf")
    if b"<x:xmpmeta" in raw:
        marks.append("XMP")
    if b"GPS" in raw[:65536] and marks:
        marks.append("GPS?")
    return marks


def scan(package: Package) -> MediaScan:
    result = MediaScan()
    for name in package.names():
        if name.startswith(MEDIA_PREFIX):
            result.files[name] = package.size_of(name)
    for rel in package.all_rels():
        if rel.resolved and rel.resolved in result.files:
            result.referenced.add(rel.resolved)
    result.orphans = sorted(name for name in result.files if name not in result.referenced)
    for name, size in result.files.items():
        lower = name.lower()
        if size > 5 * 1024 * 1024:
            result.huge.append(name)
        if lower.endswith(VECTOR):
            result.vectors.append(name)
        filename = name.rsplit("/", 1)[-1]
        if PERSONAL_NAME.match(filename) or pii.filename_hits(filename):
            result.personal.append(filename)
        raw = package.data.get(name, b"")
        if raw and lower.endswith((".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp")):
            marks = _exif_markers(raw)
            if marks:
                result.exif[name] = marks
    return result


def report(package: Package, scan_result: MediaScan | None = None
           ) -> tuple[list[Finding], MediaScan]:
    scan_result = scan_result or scan(package)
    found: list[Finding] = []
    subject = package.path.name

    if scan_result.orphans:
        found.append(rules.finding(
            "media-orphan", subject,
            f"본문에서 쓰지 않는 그림 {len(scan_result.orphans)}개 "
            f"({scan_result.orphan_bytes / 1024:.0f}KB)",
            " / ".join(scan_result.orphans[:2]),
        ))
    if scan_result.exif:
        found.append(rules.finding(
            "media-exif", subject, f"촬영 정보가 남은 사진 {len(scan_result.exif)}개",
            " / ".join(f"{name.rsplit('/', 1)[-1]}({'+'.join(marks)})"
                       for name, marks in list(scan_result.exif.items())[:2]),
        ))
    if scan_result.huge:
        found.append(rules.finding("media-huge", subject,
                                   f"5MB 넘는 그림 {len(scan_result.huge)}개",
                                   scan_result.huge[0]))
    if scan_result.vectors:
        found.append(rules.finding("media-emf", subject,
                                   f"EMF/WMF 그림 {len(scan_result.vectors)}개",
                                   scan_result.vectors[0]))
    if scan_result.personal:
        found.append(rules.finding("media-name-personal", subject,
                                   f"사람 이름이 든 그림 파일 이름 {len(scan_result.personal)}개",
                                   " / ".join(scan_result.personal[:2])))
    return found, scan_result
