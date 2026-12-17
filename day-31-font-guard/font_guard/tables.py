"""표 하나하나의 뜻 — head · hhea · maxp · OS/2 · post · fvar · GSUB/GPOS.

값을 그대로 옮기되, **길이가 모자란 표는 0 으로 채우지 않고** `FontError` 로 멈춘다.
없어도 되는 표(OS/2 · post · fvar)는 `None` 으로 남겨, 규칙 쪽이 "없다"와 "0 이다"를
구별할 수 있게 한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .binary import FontError, fixed, i16, need, tag, u16, u32

FS_TYPE_BITS = (
    (0x0001, "저작권자의 허락 없이 설치 금지"),
    (0x0002, "설치 가능한 임베드만"),
    (0x0004, "미리보기·인쇄 임베드만"),
    (0x0008, "편집 가능 임베드"),
    (0x0100, "비트맵만 임베드"),
)

FS_SELECTION_BITS = {
    0: "ITALIC",
    1: "UNDERSCORE",
    2: "NEGATIVE",
    3: "OUTLINED",
    4: "STRIKEOUT",
    5: "BOLD",
    6: "REGULAR",
    7: "USE_TYPO_METRICS",
    8: "WWS",
    9: "OBLIQUE",
}


@dataclass
class Head:
    version: float
    revision: float
    magic_ok: bool
    flags: int
    units_per_em: int
    created: int
    modified: int
    x_min: int
    y_min: int
    x_max: int
    y_max: int
    mac_style: int
    lowest_rec_ppem: int
    index_to_loc_format: int
    glyph_data_format: int

    @property
    def bbox(self) -> tuple[int, int, int, int]:
        return (self.x_min, self.y_min, self.x_max, self.y_max)


@dataclass
class Hhea:
    version: float
    ascender: int
    descender: int
    line_gap: int
    advance_width_max: int
    number_of_hmetrics: int


@dataclass
class Maxp:
    version: float
    num_glyphs: int


@dataclass
class OS2:
    version: int
    x_avg_char_width: int
    weight_class: int
    width_class: int
    fs_type: int
    vendor_id: str
    fs_selection: int
    first_char: int
    last_char: int
    typo_ascender: int
    typo_descender: int
    typo_line_gap: int
    win_ascent: int
    win_descent: int
    code_page_range: tuple[int, int]
    panose: tuple[int, ...]
    x_height: int | None
    cap_height: int | None

    @property
    def fs_type_bits(self) -> list[str]:
        return [text for bit, text in FS_TYPE_BITS if self.fs_type & bit]

    @property
    def fs_selection_names(self) -> list[str]:
        return [name for bit, name in FS_SELECTION_BITS.items() if self.fs_selection & (1 << bit)]


@dataclass
class Post:
    version: float
    italic_angle: float
    underline_position: int
    underline_thickness: int
    is_fixed_pitch: bool


@dataclass
class Axis:
    tag: str
    min_value: float
    default_value: float
    max_value: float
    flags: int
    name_id: int


@dataclass
class Fvar:
    axes: list[Axis] = field(default_factory=list)
    instance_count: int = 0

    def axis(self, name: str) -> Axis | None:
        for axis in self.axes:
            if axis.tag == name:
                return axis
        return None


def parse_head(data: bytes) -> Head:
    need(data, 0, 54, "head 표")
    return Head(
        version=fixed(data, 0),
        revision=fixed(data, 4),
        magic_ok=u32(data, 12) == 0x5F0F3CF5,
        flags=u16(data, 16),
        units_per_em=u16(data, 18),
        created=int.from_bytes(data[20:28], "big", signed=True),
        modified=int.from_bytes(data[28:36], "big", signed=True),
        x_min=i16(data, 36),
        y_min=i16(data, 38),
        x_max=i16(data, 40),
        y_max=i16(data, 42),
        mac_style=u16(data, 44),
        lowest_rec_ppem=u16(data, 46),
        index_to_loc_format=i16(data, 50),
        glyph_data_format=i16(data, 52),
    )


def parse_hhea(data: bytes) -> Hhea:
    need(data, 0, 36, "hhea 표")
    return Hhea(
        version=fixed(data, 0),
        ascender=i16(data, 4),
        descender=i16(data, 6),
        line_gap=i16(data, 8),
        advance_width_max=u16(data, 10),
        number_of_hmetrics=u16(data, 34),
    )


def parse_maxp(data: bytes) -> Maxp:
    need(data, 0, 6, "maxp 표")
    return Maxp(version=fixed(data, 0), num_glyphs=u16(data, 4))


def parse_os2(data: bytes) -> OS2:
    need(data, 0, 78, "OS/2 표")
    version = u16(data, 0)
    x_height = i16(data, 86) if version >= 2 and len(data) >= 90 else None
    cap_height = i16(data, 88) if version >= 2 and len(data) >= 92 else None
    return OS2(
        version=version,
        x_avg_char_width=i16(data, 2),
        weight_class=u16(data, 4),
        width_class=u16(data, 6),
        fs_type=u16(data, 8),
        vendor_id=data[58:62].decode("latin-1").replace("\x00", "").strip(),
        fs_selection=u16(data, 62),
        first_char=u16(data, 64),
        last_char=u16(data, 66),
        typo_ascender=i16(data, 68),
        typo_descender=i16(data, 70),
        typo_line_gap=i16(data, 72),
        win_ascent=u16(data, 74),
        win_descent=u16(data, 76),
        code_page_range=(u32(data, 78) if len(data) >= 82 else 0,
                         u32(data, 82) if len(data) >= 86 else 0),
        panose=tuple(data[32:42]),
        x_height=x_height,
        cap_height=cap_height,
    )


def parse_post(data: bytes) -> Post:
    need(data, 0, 16, "post 표")
    return Post(
        version=fixed(data, 0),
        italic_angle=fixed(data, 4),
        underline_position=i16(data, 8),
        underline_thickness=i16(data, 10),
        is_fixed_pitch=u32(data, 12) != 0,
    )


def parse_fvar(data: bytes) -> Fvar:
    need(data, 0, 16, "fvar 표")
    axis_offset = u16(data, 4)
    axis_count = u16(data, 8)
    axis_size = u16(data, 10)
    instance_count = u16(data, 12)
    if axis_size < 20:
        raise FontError(f"fvar 축 크기가 이상합니다 ({axis_size})")
    axes = []
    for index in range(axis_count):
        base = axis_offset + index * axis_size
        need(data, base, 20, "fvar 축")
        axes.append(Axis(
            tag=tag(data, base),
            min_value=fixed(data, base + 4),
            default_value=fixed(data, base + 8),
            max_value=fixed(data, base + 12),
            flags=u16(data, base + 16),
            name_id=u16(data, base + 18),
        ))
    return Fvar(axes=axes, instance_count=instance_count)


def _feature_tags(table: bytes) -> list[str]:
    """GSUB/GPOS 의 FeatureList 에 있는 4바이트 태그만."""
    need(table, 0, 10, "레이아웃 표")
    feature_offset = u16(table, 6)
    if feature_offset == 0 or feature_offset + 2 > len(table):
        return []
    count = u16(table, feature_offset)
    if count > 1000:
        return []
    tags = []
    for index in range(count):
        base = feature_offset + 2 + index * 6
        if base + 6 > len(table):
            break
        tags.append(tag(table, base))
    return sorted(set(tags))


def parse_features(container) -> dict[str, list[str]]:
    out = {}
    for name in ("GSUB", "GPOS"):
        body = container.tables.get(name)
        if body:
            out[name] = _feature_tags(body)
    return out


def parse_advances(container, hhea: Hhea, maxp: Maxp) -> list[int]:
    """hmtx 의 advanceWidth 를 글리프 수만큼 늘려 놓는다(뒤쪽은 마지막 값 반복)."""
    data = container.tables.get("hmtx")
    if not data:
        raise FontError("hmtx 표가 없습니다")
    count = hhea.number_of_hmetrics
    if count == 0:
        return [0] * maxp.num_glyphs
    need(data, 0, count * 4, "hmtx 표")
    widths = [u16(data, 4 * index) for index in range(count)]
    if len(widths) >= maxp.num_glyphs:
        return widths[:maxp.num_glyphs]
    return widths + [widths[-1]] * (maxp.num_glyphs - len(widths))
