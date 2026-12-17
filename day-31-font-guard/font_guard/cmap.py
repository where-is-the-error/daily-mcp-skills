"""cmap — '이 글자'를 '어느 글리프'로 보낼지 정한 표.

브라우저는 이 표에 없는 글자를 그리지 못한다(두부 글자). 그래서 웹폰트 검사의 절반은
여기서 시작한다: **문자 → 글리프 번호**, 그리고 그 번호가 0(.notdef)인지 아닌지.

여러 하위 표가 있으면 유니코드 전체(포맷 12/13) → BMP(3/1, 0/3) 순으로 하나만 고른다.
고른 표가 무엇인지(`label`) 함께 남겨, "무엇을 기준으로 셌는지"를 숨기지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .binary import FontError, need, u16, u32

MAX_MAPPED = 300_000


@dataclass
class Subtable:
    platform: int
    encoding: int
    format: int
    count: int
    offset: int

    @property
    def label(self) -> str:
        return f"({self.platform},{self.encoding}) 포맷 {self.format}"


@dataclass
class CmapTable:
    subtables: list[Subtable] = field(default_factory=list)
    mapping: dict[int, int] = field(default_factory=dict)
    label: str = ""
    platform: int = -1
    encoding: int = -1
    format: int = -1
    unicode: bool = False

    @property
    def codepoints(self) -> set[int]:
        return set(self.mapping)

    def gid(self, codepoint: int) -> int | None:
        return self.mapping.get(codepoint)

    def covers(self, codepoint: int) -> bool:
        gid = self.mapping.get(codepoint)
        return gid is not None and gid != 0

    def summary(self) -> list[dict]:
        return [
            {"label": sub.label, "count": sub.count, "offset": sub.offset,
             "chosen": sub.label == self.label}
            for sub in self.subtables
        ]


def _parse_format0(data: bytes, offset: int) -> dict[int, int]:
    need(data, offset, 6, "cmap 포맷 0")
    return {code: data[offset + 6 + code] for code in range(256)}


def _parse_format4(data: bytes, offset: int) -> dict[int, int]:
    need(data, offset, 14, "cmap 포맷 4")
    seg_count = u16(data, offset + 6) // 2
    if seg_count == 0:
        return {}
    end_at = offset + 14
    start_at = end_at + seg_count * 2 + 2
    delta_at = start_at + seg_count * 2
    range_at = delta_at + seg_count * 2
    need(data, range_at, seg_count * 2, "cmap 포맷 4 idRangeOffset")
    mapping: dict[int, int] = {}
    for index in range(seg_count):
        end = u16(data, end_at + index * 2)
        start = u16(data, start_at + index * 2)
        if start > end:
            continue
        delta = u16(data, delta_at + index * 2)
        range_offset = u16(data, range_at + index * 2)
        for code in range(start, min(end, 0xFFFF) + 1):
            if code == 0xFFFF:
                continue
            if range_offset == 0:
                gid = (code + delta) & 0xFFFF
            else:
                address = range_at + index * 2 + range_offset + 2 * (code - start)
                if address + 2 > len(data) or address < 0:
                    continue
                gid = u16(data, address)
                if gid:
                    gid = (gid + delta) & 0xFFFF
            mapping[code] = gid
            if len(mapping) > MAX_MAPPED:
                raise FontError("cmap 매핑이 비현실적으로 많습니다")
    return mapping


def _parse_format6(data: bytes, offset: int) -> dict[int, int]:
    need(data, offset, 10, "cmap 포맷 6")
    first = u16(data, offset + 6)
    count = u16(data, offset + 8)
    need(data, offset + 10, count * 2, "cmap 포맷 6 배열")
    return {first + index: u16(data, offset + 10 + index * 2) for index in range(count)}


def _parse_format12(data: bytes, offset: int, constant: bool) -> dict[int, int]:
    need(data, offset, 16, "cmap 포맷 12/13")
    groups = u32(data, offset + 12)
    if groups > 100_000:
        raise FontError(f"cmap 그룹 수가 비현실적입니다 ({groups})")
    need(data, offset + 16, groups * 12, "cmap 그룹")
    mapping: dict[int, int] = {}
    for index in range(groups):
        base = offset + 16 + index * 12
        start = u32(data, base)
        end = u32(data, base + 4)
        gid_start = u32(data, base + 8)
        if start > end or end > 0x10FFFF:
            continue
        for code in range(start, end + 1):
            mapping[code] = gid_start if constant else gid_start + (code - start)
            if len(mapping) > MAX_MAPPED:
                raise FontError("cmap 매핑이 비현실적으로 많습니다")
    return mapping


def _read_subtable(data: bytes, offset: int) -> tuple[int, dict[int, int], int]:
    need(data, offset, 2, "cmap 하위 표")
    fmt = u16(data, offset)
    if fmt == 0:
        mapping = _parse_format0(data, offset)
    elif fmt == 4:
        mapping = _parse_format4(data, offset)
    elif fmt == 6:
        mapping = _parse_format6(data, offset)
    elif fmt == 12:
        mapping = _parse_format12(data, offset, constant=False)
    elif fmt == 13:
        mapping = _parse_format12(data, offset, constant=True)
    else:
        return fmt, {}, 0
    return fmt, mapping, len(mapping)


def _score(platform: int, encoding: int, fmt: int) -> int:
    if (platform, encoding) == (3, 10):
        base = 100
    elif platform == 0 and encoding in (4, 6):
        base = 96
    elif (platform, encoding) == (3, 1):
        base = 90
    elif platform == 0:
        base = 86
    elif platform == 3:
        base = 40
    elif platform == 1:
        base = 10
    else:
        base = 0
    full = 10 if fmt in (12, 13) else 0
    return base + full


def parse_cmap(data: bytes) -> CmapTable:
    need(data, 0, 4, "cmap 표")
    count = u16(data, 2)
    if count == 0:
        raise FontError("cmap 에 하위 표가 없습니다")
    table = CmapTable()
    best: tuple[int, int, int, dict[int, int]] | None = None
    for index in range(count):
        base = 4 + index * 8
        need(data, base, 8, "cmap 레코드")
        platform = u16(data, base)
        encoding = u16(data, base + 2)
        offset = u32(data, base + 4)
        if offset >= len(data):
            table.subtables.append(Subtable(platform, encoding, -1, 0, offset))
            continue
        try:
            fmt, mapping, size = _read_subtable(data, offset)
        except FontError:
            table.subtables.append(Subtable(platform, encoding, -2, 0, offset))
            continue
        table.subtables.append(Subtable(platform, encoding, fmt, size, offset))
        if not mapping:
            continue
        score = _score(platform, encoding, fmt)
        if best is None or score > best[0]:
            best = (score, platform, encoding, mapping, fmt)  # type: ignore[assignment]
    if best is None:
        raise FontError("cmap 에서 쓸 수 있는 유니코드 매핑을 찾지 못했습니다")
    _, platform, encoding, mapping, fmt = best
    table.mapping = mapping
    table.platform = platform
    table.encoding = encoding
    table.format = fmt
    table.label = f"({platform},{encoding}) 포맷 {fmt}"
    table.unicode = platform == 0 or (platform == 3 and encoding in (1, 10))
    return table
