"""PNG 칸 — 글 칸과 eXIf, 색 칸은 남긴다."""

from __future__ import annotations

import struct
import zlib

import pytest

import photo_factory as factory

from photo_guard import png as pngmod


def make_png(chunks):
    return factory.png_with_chunks(chunks)


def test_parse_size_and_chunks(png_path):
    png = pngmod.parse(png_path.read_bytes())
    assert png.width == 800 and png.height == 600
    assert png.chunks[0].type == "IHDR"
    assert png.chunks[-1].type == "IEND"


def test_text_items_read_text_chunks(png_path):
    png = pngmod.parse(png_path.read_bytes())
    rows = dict(png.text_items())
    assert "Author" in rows
    assert "Comment" in rows


def test_exif_chunk_is_exposed(png_path):
    png = pngmod.parse(png_path.read_bytes())
    assert png.exif_chunk()
    assert png.exif_chunk()[:2] in (b"II", b"MM")


def test_inventory_sums_chunks(png_path):
    png = pngmod.parse(png_path.read_bytes())
    tally = dict(png.inventory())
    assert "IHDR" in tally and tally["IDAT"] > 0


def test_build_drops_metadata_and_keeps_pixels(png_path):
    data = png_path.read_bytes()
    png = pngmod.parse(data)
    out = pngmod.build(png)
    png2 = pngmod.parse(out)
    types = [c.type for c in png2.chunks]
    assert "tEXt" not in types
    assert "eXIf" not in types
    assert "tIME" not in types
    assert "IDAT" in types
    assert png2.of("IDAT")[0].data == png.of("IDAT")[0].data


def test_build_keeps_named_metadata():
    png = pngmod.parse(make_png([("tEXt", b"A\x00b")]))
    out = pngmod.parse(pngmod.build(png, keep={"tEXt"}))
    assert out.of("tEXt")


def test_ztxt_is_decompressed():
    body = b"Comment\x00" + b"\x00" + zlib.compress("압축된 글".encode("utf-8"))
    png = pngmod.parse(make_png([("zTXt", body)]))
    rows = dict(png.text_items())
    assert rows["Comment"] == "압축된 글"


def test_itxt_is_read_with_language_tag():
    body = (b"Title\x00\x00\x00ko\x00\x00" + "제목".encode("utf-8"))
    png = pngmod.parse(make_png([("iTXt", body)]))
    rows = dict(png.text_items())
    assert rows["Title"] == "제목"


def test_itxt_compressed_flag():
    body = (b"Title\x00\x01\x00ko\x00\x00" + zlib.compress("제목".encode("utf-8")))
    png = pngmod.parse(make_png([("iTXt", body)]))
    assert dict(png.text_items())["Title"] == "제목"


def test_broken_ztxt_reports_failure_text():
    body = b"Comment\x00\x00" + b"not-zlib"
    png = pngmod.parse(make_png([("zTXt", body)]))
    assert dict(png.text_items())["Comment"] == "<압축 해제 실패>"


def test_color_chunks_are_left_alone():
    png = pngmod.parse(make_png([("gAMA", struct.pack(">I", 45455))]))
    out = pngmod.parse(pngmod.build(png))
    assert out.of("gAMA")


def test_bad_signature_is_rejected():
    with pytest.raises(pngmod.PngError):
        pngmod.parse(b"not a png at all")


def test_chunk_beyond_file_is_rejected(png_path):
    data = bytearray(png_path.read_bytes())
    struct.pack_into(">I", data, 8, 10_000)
    with pytest.raises(pngmod.PngError):
        pngmod.parse(bytes(data))


def test_missing_ihdr_is_rejected():
    body = b"\x00\x00\x00\x00IEND" + b"\x00\x00\x00\x00"
    with pytest.raises(pngmod.PngError):
        pngmod.parse(pngmod.SIGNATURE + body)


def test_is_png_helper():
    assert pngmod.is_png(pngmod.SIGNATURE + b"x")
    assert not pngmod.is_png(b"\xff\xd8")


def test_metadata_chunk_set_covers_text_and_exif():
    assert {"tEXt", "iTXt", "zTXt", "eXIf", "tIME"} <= pngmod.METADATA_CHUNKS
    assert "IDAT" not in pngmod.METADATA_CHUNKS
