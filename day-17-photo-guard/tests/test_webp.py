"""WebP — RIFF 칸과 VP8X 깃발까지 같이 고쳐야 읽는 쪽이 깨지지 않는다."""

from __future__ import annotations

import struct

import pytest

import photo_factory as factory

from photo_guard import webp as webpmod


def test_parse_chunks(webp_path):
    w = webpmod.parse(webp_path.read_bytes())
    fourccs = [c.fourcc for c in w.chunks]
    assert "EXIF" in fourccs and "XMP " in fourccs
    assert w.width == 800 and w.height == 600


def test_dimensions_from_vp8_lossy():
    data = factory.webp_with_chunks([])
    w = webpmod.parse(data)
    assert (w.width, w.height) == (800, 600)


def test_dimensions_from_vp8x():
    vp8x = bytes([0x08]) + b"\x00\x00\x00" + (319).to_bytes(3, "little") + (239).to_bytes(3, "little")
    data = factory.webp_with_chunks([("VP8X", vp8x)])
    w = webpmod.parse(data)
    assert (w.width, w.height) == (320, 240)


def test_build_removes_exif_and_xmp(webp_path):
    data = webp_path.read_bytes()
    w = webpmod.parse(data)
    out = webpmod.build(w)
    w2 = webpmod.parse(out)
    assert not w2.of("EXIF") and not w2.of("XMP ")
    # RIFF 크기가 새 내용과 맞아야 한다
    assert int.from_bytes(out[4:8], "little") == len(out) - 8


def test_build_clears_vp8x_flags():
    vp8x = bytes([webpmod.VP8X_EXIF | webpmod.VP8X_XMP | 0x10]) + b"\x00\x00\x00" \
           + (9).to_bytes(3, "little") + (9).to_bytes(3, "little")
    data = factory.webp_with_chunks([("VP8X", vp8x), ("EXIF", b"II*\x00"),
                                     ("XMP ", b"<x/>")])
    out = webpmod.build(webpmod.parse(data))
    w = webpmod.parse(out)
    assert w.flags() & (webpmod.VP8X_EXIF | webpmod.VP8X_XMP) == 0
    assert w.flags() & 0x10  # 알파 깃발은 남는다


def test_pixels_untouched(webp_path):
    data = webp_path.read_bytes()
    w = webpmod.parse(data)
    out = webpmod.build(w)
    assert webpmod.parse(out).of("VP8 ")[0].data == w.of("VP8 ")[0].data


def test_bad_header_is_rejected():
    with pytest.raises(webpmod.WebpError):
        webpmod.parse(b"RIFF\x00\x00\x00\x00XXXX")


def test_truncated_chunk_is_rejected():
    body = b"WEBP" + b"VP8 " + struct.pack("<I", 100) + b"short"
    data = b"RIFF" + struct.pack("<I", len(body)) + body
    with pytest.raises(webpmod.WebpError):
        webpmod.parse(data)


def test_odd_sized_chunk_is_padded():
    data = factory.webp_with_chunks([("XMP ", b"abc")])
    w = webpmod.parse(data)
    out = webpmod.build(w)
    assert len(out) % 2 == 0


def test_inventory_sorted(webp_path):
    w = webpmod.parse(webp_path.read_bytes())
    sizes = [s for _, s in w.inventory()]
    assert sizes == sorted(sizes, reverse=True)
