"""글리프 — cmap 이 가리키는 번호가 **실제로 무엇을 그리는지**.

`cmap` 에 글자가 있어도 그 글리프가 비어 있으면 화면에는 아무것도(또는 공백만) 나온다.
그래서 `loca`(글리프 위치 표)와 `glyf`(실제 윤곽)를 읽어 **빈 글리프**를 찾는다.

CFF(OTF)와 WOFF2 의 변형된 glyf 는 윤곽을 풀지 않는다 — 그 경우 검사는 '판정하지 않음'이며,
`available=False` 와 이유를 함께 돌려준다. 모르는 것을 통과로 바꾸지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .binary import FontError, need, u16


@dataclass
class GlyphSpace:
    num_glyphs: int
    available: bool
    reason: str = ""
    empty: set[int] = field(default_factory=set)
    unreadable: set[int] = field(default_factory=set)

    def is_empty(self, gid: int) -> bool | None:
        if not self.available:
            return None
        if gid in self.empty:
            return True
        if gid in self.unreadable:
            return None
        return False


def loca_offsets(container, head, maxp) -> list[int]:
    loca = container.tables.get("loca")
    if loca is None:
        raise FontError("loca 표가 없습니다")
    count = maxp.num_glyphs + 1
    if head.index_to_loc_format == 0:
        need(loca, 0, count * 2, "loca(short)")
        return [u16(loca, 2 * index) * 2 for index in range(count)]
    need(loca, 0, count * 4, "loca(long)")
    return [int.from_bytes(loca[4 * index:4 * index + 4], "big") for index in range(count)]


def read_glyph_space(container, head, maxp) -> GlyphSpace:
    if "glyf" in container.transformed or "loca" in container.transformed:
        return GlyphSpace(maxp.num_glyphs, False, "WOFF2 변형 glyf 는 풀지 않습니다")
    glyf = container.tables.get("glyf")
    if glyf is None:
        if "CFF " in container.tables or "CFF2" in container.tables:
            return GlyphSpace(maxp.num_glyphs, False, "CFF 윤곽은 읽지 않습니다")
        return GlyphSpace(maxp.num_glyphs, False, "glyf 표가 없습니다")
    try:
        offsets = loca_offsets(container, head, maxp)
    except FontError as exc:
        return GlyphSpace(maxp.num_glyphs, False, str(exc))
    space = GlyphSpace(maxp.num_glyphs, True)
    for gid in range(maxp.num_glyphs):
        start, end = offsets[gid], offsets[gid + 1]
        if end < start or end > len(glyf):
            space.unreadable.add(gid)
            continue
        if end == start:
            space.empty.add(gid)
            continue
        if end - start < 10:
            space.unreadable.add(gid)
            continue
        try:
            contours = int.from_bytes(glyf[start:start + 2], "big", signed=True)
        except Exception:  # pragma: no cover - 방어
            space.unreadable.add(gid)
            continue
        if contours == 0:
            space.empty.add(gid)
    return space


DIGITS = tuple(range(0x30, 0x3A))


def advance_notes(advances: list[int], mapping: dict[int, int]) -> dict:
    """매핑된 글자 중 폭이 0 인 것, 숫자 폭이 고른지."""
    zero = sorted(code for code, gid in mapping.items()
                  if gid and gid < len(advances) and advances[gid] == 0 and code >= 0x20)
    digit_widths = sorted({advances[mapping[code]] for code in DIGITS
                           if code in mapping and mapping[code] < len(advances)
                           and mapping[code] != 0})
    return {
        "zero_width_chars": zero,
        "digit_widths": digit_widths,
        "digits_tabular": len(digit_widths) <= 1,
    }
