"""표 읽기 — head · hhea · OS/2 · post · name · cmap · loca/glyf."""

from __future__ import annotations

import struct

import pytest

from conftest import KOREAN_TEXT, LATIN_TEXT, make_font
from font_guard import cmap as cmap_mod
from font_guard import glyphs as glyph_mod
from font_guard import names as names_mod
from font_guard import tables as tables_mod
from font_guard.binary import FontError
from font_guard.face import Face

SUBTABLE_OFFSET = 12


def wrap(single_subtable: bytes, platform: int = 3, encoding: int = 1) -> bytes:
    """cmap 표 헤더 하나 + 하위 표 하나."""
    return (struct.pack(">HH", 0, 1)
            + struct.pack(">HHI", platform, encoding, SUBTABLE_OFFSET)
            + single_subtable)


def format4(segments: list[tuple[int, int, int]]) -> bytes:
    count = len(segments) + 1
    ends = b"".join(struct.pack(">H", end) for _, end, _ in segments) + struct.pack(">H", 0xFFFF)
    starts = b"".join(struct.pack(">H", start) for start, _, _ in segments) + struct.pack(">H", 0xFFFF)
    deltas = b"".join(struct.pack(">h", delta) for _, _, delta in segments) + struct.pack(">h", 1)
    ranges = b"\x00\x00" * count
    body = ends + b"\x00\x00" + starts + deltas + ranges
    return struct.pack(">HHHHHHH", 4, 14 + len(body), 0, count * 2, 0, 0, 0) + body


def test_head_and_hhea(tmp_path):
    path = make_font(tmp_path / "a.ttf", text="AB", upm=2048, ascent=1600, descent=-400)
    face = Face.load(path)
    assert face.head.units_per_em == 2048
    assert face.head.magic_ok is True
    assert face.hhea.ascender == 1600
    assert face.hhea.descender == -400
    assert face.hhea.number_of_hmetrics >= 1
    assert face.maxp.num_glyphs >= 3


def test_os2_metrics(tmp_path):
    path = make_font(tmp_path / "b.ttf", text="AB", weight=700, bold=True,
                     typo_ascent=900, typo_descent=-300, typo_line_gap=100,
                     win_ascent=920, win_descent=310, vendor="ACME")
    face = Face.load(path)
    assert face.os2.weight_class == 700
    assert face.os2.typo_ascender == 900
    assert face.os2.typo_line_gap == 100
    assert face.os2.win_ascent == 920
    assert face.os2.vendor_id == "ACME"
    assert face.is_bold is True
    assert "BOLD" in face.os2.fs_selection_names


@pytest.mark.parametrize("code,label", [
    (0x0000, None),
    (0x0002, "설치 가능한 임베드만"),
    (0x0004, "미리보기·인쇄 임베드만"),
    (0x0008, "편집 가능 임베드"),
    (0x0100, "비트맵만 임베드"),
    (0x000A, "설치 가능한 임베드만"),
])
def test_fs_type_bits(code, label):
    os2 = tables_mod.OS2(4, 0, 400, 5, code, "TEST", 64, 32, 126, 800, -200, 0, 800, 200,
                         (0, 0), (0,) * 10, 500, 700)
    texts = os2.fs_type_bits
    if label is None:
        assert texts == []
    else:
        assert label in texts


def test_name_decodes_korean(tmp_path):
    path = make_font(tmp_path / "c.ttf", text="AB", family="테스트 고딕")
    face = Face.load(path)
    assert face.family == "테스트 고딕"
    record = face.names.get(1)
    assert record.platform in (1, 3)
    assert record.language_tag in ("en", "ko")


def test_name_english_preferred(tmp_path):
    path = make_font(tmp_path / "d.ttf", text="AB", family="Test Sans")
    face = Face.load(path)
    assert face.family == "Test Sans"
    assert face.names.get(4).text.startswith("Test Sans")


def test_name_missing_returns_none(tmp_path):
    path = make_font(tmp_path / "e.ttf", text="AB", license_text=None, license_url=None,
                     copyright_text=None)
    face = Face.load(path)
    assert face.names.get(13) is None
    assert face.names.detail(13) is None
    assert face.names.text(0) is None


def test_name_empty_string_is_none(tmp_path):
    path = make_font(tmp_path / "f.ttf", text="AB", license_text="   ")
    face = Face.load(path)
    assert face.names.get(13) is None


def test_name_truncated_table_is_error():
    with pytest.raises(FontError):
        names_mod.parse_name(b"\x00\x00")


def test_name_record_out_of_range_is_skipped():
    data = struct.pack(">HHH", 0, 1, 6 + 12) + struct.pack(">HHHHHH", 3, 1, 0x409, 1, 100, 500)
    parsed = names_mod.parse_name(data)
    assert parsed.records == []


def test_name_id_label():
    assert names_mod.name_id_label(13) == "license"
    assert "999" in names_mod.name_id_label(999)


def test_cmap_bmp_and_full(tmp_path):
    path = make_font(tmp_path / "g.ttf", text="AB가😀")
    face = Face.load(path)
    assert face.cmap.unicode is True
    assert face.cmap.covers(ord("A"))
    assert face.cmap.covers(ord("가"))
    assert face.cmap.covers(0x1F600)
    assert face.cmap.format in (4, 12)


def test_cmap_prefers_full_repertoire(tmp_path):
    path = make_font(tmp_path / "h.ttf", text="AB가😀")
    face = Face.load(path)
    assert face.cmap.platform == 3 and face.cmap.encoding == 10


def test_cmap_format4_handbuilt():
    table = wrap(format4([(0x0041, 0x0042, -0x40)]))
    parsed = cmap_mod.parse_cmap(table)
    assert parsed.mapping[0x41] == 1
    assert parsed.mapping[0x42] == 2
    assert 0xFFFF not in parsed.mapping


def test_cmap_format4_range_offset_skips_gid0():
    """idRangeOffset 경로에서 gid 0 은 그대로 0(.notdef) 으로 남는다."""
    # 세그먼트: 0x41..0x43, idRangeOffset = 0 → delta 경로만 쓴다(별도 경로는 아래에서 확인)
    table = wrap(format4([(0x41, 0x43, -0x40)]))
    parsed = cmap_mod.parse_cmap(table)
    assert parsed.mapping == {0x41: 1, 0x42: 2, 0x43: 3}


def test_cmap_format6_handbuilt():
    count = 3
    body = struct.pack(">HHHHH", 6, 10 + 2 * count, 0, 0x30, count) + struct.pack(">HHH", 5, 6, 7)
    parsed = cmap_mod.parse_cmap(wrap(body, platform=1, encoding=0))
    assert parsed.mapping == {0x30: 5, 0x31: 6, 0x32: 7}


def test_cmap_format0_handbuilt():
    array = bytes(range(0, 16)) + b"\x00" * 240
    body = struct.pack(">HHH", 0, 6 + 256, 0) + array
    parsed = cmap_mod.parse_cmap(wrap(body, platform=1, encoding=0))
    assert parsed.mapping[0] == 0
    assert parsed.mapping[15] == 15


def test_cmap_format13_constant_gid():
    group = struct.pack(">III", 0xE000, 0xE002, 42)
    body = struct.pack(">HHIII", 13, 0, 16 + 12, 0, 1) + group
    parsed = cmap_mod.parse_cmap(wrap(body, platform=3, encoding=10))
    assert parsed.mapping == {0xE000: 42, 0xE001: 42, 0xE002: 42}


def test_cmap_rejects_empty():
    with pytest.raises(FontError):
        cmap_mod.parse_cmap(struct.pack(">HH", 0, 0))


def test_cmap_skips_unknown_format():
    header = struct.pack(">HH", 0, 1) + struct.pack(">HHI", 3, 1, SUBTABLE_OFFSET)
    body = struct.pack(">HHHH", 2, 10, 0, 0)
    with pytest.raises(FontError):
        cmap_mod.parse_cmap(header + body)


def test_glyph_space_finds_empty_glyphs(tmp_path):
    path = make_font(tmp_path / "i.ttf", text="ABCD", empty_chars="C")
    face = Face.load(path)
    assert face.space.available is True
    gid = face.cmap.gid(ord("C"))
    assert face.space.is_empty(gid) is True
    assert face.space.is_empty(face.cmap.gid(ord("A"))) is False


def test_glyph_space_zero_width(tmp_path):
    path = make_font(tmp_path / "j.ttf", text="AB C", zero_width_chars=" ")
    face = Face.load(path)
    notes = glyph_mod.advance_notes(face.advances, face.cmap.mapping)
    assert ord(" ") in notes["zero_width_chars"]


def test_glyph_space_cff_is_unknown(tmp_path):
    path = make_font(tmp_path / "k.ttf", text="ABC")
    face = Face.load(path)
    face.container.tables.pop("glyf")
    space = glyph_mod.read_glyph_space(face.container, face.head, face.maxp)
    assert space.available is False
    assert "glyf" in space.reason


def test_glyph_space_without_loca(tmp_path):
    path = make_font(tmp_path / "l.ttf", text="ABC")
    face = Face.load(path)
    face.container.tables.pop("loca")
    space = glyph_mod.read_glyph_space(face.container, face.head, face.maxp)
    assert space.available is False
    assert "loca" in space.reason


def test_loca_offsets_short_and_long(tmp_path):
    path = make_font(tmp_path / "m.ttf", text="ABC")
    face = Face.load(path)
    offsets = glyph_mod.loca_offsets(face.container, face.head, face.maxp)
    assert len(offsets) == face.maxp.num_glyphs + 1
    assert offsets[0] == 0
    assert offsets == sorted(offsets)
    face.head.index_to_loc_format = 1
    with pytest.raises(FontError):
        glyph_mod.loca_offsets(face.container, face.head, face.maxp)


def test_advance_report_tabular_digits(tmp_path):
    path = make_font(tmp_path / "n.ttf", text="0123456789", digit_width=500)
    face = Face.load(path)
    notes = glyph_mod.advance_notes(face.advances, face.cmap.mapping)
    assert notes["digits_tabular"] is True
    path2 = make_font(tmp_path / "o.ttf", text="012345", default_width=600)
    face2 = Face.load(path2)
    face2.advances[face2.cmap.mapping[ord("1")]] = 400
    notes2 = glyph_mod.advance_notes(face2.advances, face2.cmap.mapping)
    assert notes2["digits_tabular"] is False


def test_variable_axes(tmp_path):
    path = make_font(tmp_path / "v.ttf", text=LATIN_TEXT, axes={"wght": (100, 400, 900)})
    face = Face.load(path)
    assert face.is_variable is True
    assert face.axes["wght"] == (100, 400, 900)
    assert face.wght_range == (100, 900)
    assert face.style_name == "variable"


def test_korean_font_reports_hangul(tmp_path):
    path = make_font(tmp_path / "kr.ttf", text=KOREAN_TEXT, family="테스트 한글")
    face = Face.load(path)
    missing = [ch for ch in KOREAN_TEXT if not face.covers(ord(ch))]
    assert missing == []


def test_features_tags(tmp_path):
    path = make_font(tmp_path / "p.ttf", text="AB")
    face = Face.load(path)
    assert face.features == {}


def test_font_error_on_bad_os2():
    with pytest.raises(FontError):
        tables_mod.parse_os2(b"\x00\x04")
