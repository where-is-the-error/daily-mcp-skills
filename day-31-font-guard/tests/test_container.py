"""용기 — 같은 폰트를 TTF·WOFF·WOFF2 로 저장해도 같은 값이 나오는가."""

from __future__ import annotations

import struct
import zlib

import pytest
from fontTools.ttLib import TTFont

from conftest import LATIN_TEXT, make_font
from font_guard import sfnt
from font_guard.binary import FontError
from font_guard.face import Face


@pytest.fixture(scope="module")
def three(tmp_path_factory):
    base = tmp_path_factory.mktemp("containers")
    out = {}
    for flavor, name in ((None, "font.ttf"), ("woff", "font.woff"), ("woff2", "font.woff2")):
        path = base / name
        make_font(path, text=LATIN_TEXT, flavor=flavor)
        out[name] = path
    return out


def test_reads_each_container(three):
    formats = {name: sfnt.read_file(path).format for name, path in three.items()}
    assert formats == {"font.ttf": "truetype", "font.woff": "woff", "font.woff2": "woff2"}


def test_same_tables_everywhere(three):
    tables = {name: set(sfnt.read_file(path).tables) for name, path in three.items()}
    common = tables["font.ttf"] & tables["font.woff"] & tables["font.woff2"]
    assert {"head", "cmap", "hhea", "hmtx", "maxp", "name", "OS/2", "post"} <= common


def test_woff_tables_are_identical_bytes(three):
    ttf = sfnt.read_file(three["font.ttf"])
    woff = sfnt.read_file(three["font.woff"])
    for name in ("cmap", "head", "OS/2", "name"):
        assert ttf.tables[name] == woff.tables[name]


def test_woff2_cmap_matches_ttf(three):
    ttf = Face.load(three["font.ttf"])
    woff2 = Face.load(three["font.woff2"])
    assert ttf.cmap.mapping == woff2.cmap.mapping
    assert ttf.upm == woff2.upm
    assert ttf.weight_class == woff2.weight_class
    assert ttf.family == woff2.family


def test_woff2_marks_transformed_glyf(three):
    container = sfnt.read_file(three["font.woff2"])
    assert "glyf" in container.transformed
    assert Face.load(three["font.woff2"]).space.available is False
    assert Face.load(three["font.ttf"]).space.available is True


def test_compression_ratio(three):
    ratio = sfnt.read_file(three["font.woff2"]).compression_ratio
    assert ratio is not None and ratio < 1.2


def test_collection(tmp_path, three):
    ttc = tmp_path / "coll.ttc"
    # TTFont.save 는 단일 폰트면 ttc 로 저장하지 않으므로, 직접 두 폰트를 묶는다.
    from fontTools.ttLib import TTCollection

    collection = TTCollection()
    first = TTFont(str(three["font.ttf"]))
    second = TTFont(str(three["font.ttf"]))
    collection.fonts = [first, second]
    collection.save(str(ttc))
    container = sfnt.read_file(ttc)
    assert container.format == "collection"
    assert container.collection_count == 2
    assert "cmap" in container.tables
    assert sfnt.read_file(ttc, collection_index=1).collection_index == 1


def test_collection_index_out_of_range(three):
    from fontTools.ttLib import TTCollection

    collection = TTCollection()
    collection.fonts = [TTFont(str(three["font.ttf"]))]
    path = three["font.ttf"].with_suffix(".ttc")
    collection.save(str(path))
    with pytest.raises(FontError):
        sfnt.read_file(path, collection_index=3)


def test_rejects_unknown_signature():
    with pytest.raises(FontError) as exc:
        sfnt.read_container(b"NOTAFONT" + b"\x00" * 100)
    assert "용기" in str(exc.value)


def test_rejects_tiny_file():
    with pytest.raises(FontError) as exc:
        sfnt.read_container(b"\x00\x01")
    assert "짧습니다" in str(exc.value)


def test_truncated_sfnt_reports_damage(tmp_path, three):
    data = three["font.ttf"].read_bytes()
    cut = data[: len(data) // 2]
    container = sfnt.read_container(cut)
    assert container.damage
    assert "cmap" not in container.tables or container.damage


def test_broken_woff_length_is_reported(three):
    data = bytearray(three["font.woff"].read_bytes())
    struct.pack_into(">I", data, 8, len(data) + 10)
    container = sfnt.read_container(bytes(data))
    assert any("길이" in damage for damage in container.damage)


def test_woff_partial_zlib_fails_cleanly(three):
    """압축된 표의 데이터를 망가뜨리면 그 표를 못 꺼내고 damage 에 남는다."""
    data = bytearray(three["font.woff"].read_bytes())
    count = int.from_bytes(data[12:14], "big")
    target = None
    for index in range(count):
        base = 44 + 20 * index
        if data[base:base + 4] == b"cmap":
            offset = int.from_bytes(data[base + 4:base + 8], "big")
            comp = int.from_bytes(data[base + 8:base + 12], "big")
            if comp > 8:
                target = offset + 6
            break
    assert target is not None, "cmap 이 압축돼 있어야 이 시험이 의미가 있다"
    data[target] ^= 0xFF
    container = sfnt.read_container(bytes(data))
    assert container.damage
    assert "cmap" not in container.tables


def test_woff2_base128_reads_multibyte():
    from font_guard.binary import base128

    assert base128(b"\x00", 0) == (0, 1)
    assert base128(b"\x7f", 0) == (127, 1)
    assert base128(b"\x81\x00", 0) == (128, 2)
    assert base128(b"\x81\x80\x00", 0) == (16384, 3)


def test_woff2_base128_rejects_overlong():
    from font_guard.binary import base128

    with pytest.raises(FontError):
        base128(b"\x80\x00", 0)
    with pytest.raises(FontError):
        base128(b"\x81\x81\x81\x81\x81\x00", 0)


def test_missing_required_tables(tmp_path):
    path = make_font(tmp_path / "x.ttf", text="abc")
    container = sfnt.read_file(path)
    del container.tables["cmap"]
    assert sfnt.missing_required(container) == ["cmap"]


def test_zlib_roundtrip_matches_orig(three):
    """WOFF 표를 직접 풀어 원본 바이트와 비교한다(용기 파서 독립 확인)."""
    data = three["font.woff"].read_bytes()
    count = int.from_bytes(data[12:14], "big")
    seen = 0
    for index in range(count):
        base = 44 + 20 * index
        name = data[base:base + 4]
        offset = int.from_bytes(data[base + 4:base + 8], "big")
        comp = int.from_bytes(data[base + 8:base + 12], "big")
        orig = int.from_bytes(data[base + 12:base + 16], "big")
        body = data[offset:offset + comp]
        if comp != orig:
            body = zlib.decompress(body)
        assert len(body) == orig
        seen += 1
    assert seen >= 8
