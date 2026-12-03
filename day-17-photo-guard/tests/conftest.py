"""테스트용 사진 — 모두 가짜 정보(홍길동·37.5,126.8)로 만든 합성 이미지다."""

from __future__ import annotations

import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import photo_factory as factory  # noqa: E402

from photo_guard import exif as exifmod  # noqa: E402
from photo_guard.model import Photo, load  # noqa: E402


@pytest.fixture(scope="session")
def img_dir(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("photos")
    factory.make_gps_jpeg(d / "home-gps.jpg")
    factory.make_gps_jpeg(d / "same-thumb.jpg", thumb_mode="same")
    factory.make_gps_jpeg(d / "no-thumb.jpg", thumb_mode="none")
    factory.make_clean_jpeg(d / "clean.jpg")
    factory.make_png(d / "screenshot.png")
    factory.make_webp(d / "chatshare.webp")
    factory.make_xmp_only_jpeg(d / "xmp-only.jpg")
    factory.make_extended_xmp_jpeg(d / "ext-xmp.jpg")
    return d


@pytest.fixture
def gps_path(img_dir) -> Path:
    return img_dir / "home-gps.jpg"


@pytest.fixture
def same_thumb_path(img_dir) -> Path:
    return img_dir / "same-thumb.jpg"


@pytest.fixture
def no_thumb_path(img_dir) -> Path:
    return img_dir / "no-thumb.jpg"


@pytest.fixture
def clean_path(img_dir) -> Path:
    return img_dir / "clean.jpg"


@pytest.fixture
def png_path(img_dir) -> Path:
    return img_dir / "screenshot.png"


@pytest.fixture
def webp_path(img_dir) -> Path:
    return img_dir / "chatshare.webp"


@pytest.fixture
def xmp_only_path(img_dir) -> Path:
    return img_dir / "xmp-only.jpg"


@pytest.fixture
def ext_xmp_path(img_dir) -> Path:
    return img_dir / "ext-xmp.jpg"


@pytest.fixture
def gps_photo(gps_path) -> Photo:
    return load(gps_path)


def big_endian_exif() -> bytes:
    """MM(빅엔디언) EXIF — 같은 값을 반대 바이트 순서로 담는다."""
    def entry(tag, typ, count, value4):
        return struct.pack(">HHI", tag, typ, count) + value4

    ascii_off = 8 + 2 + 12 * 2 + 4
    data = b"Canon\x00"
    ifd = struct.pack(">H", 2)
    ifd += entry(0x010F, 2, len(data), struct.pack(">I", ascii_off))
    ifd += entry(0x0112, 3, 1, struct.pack(">H", 6) + b"\x00\x00")
    ifd += struct.pack(">I", 0)
    return b"MM\x00*" + struct.pack(">I", 8) + ifd + data


def photo_stub(**kwargs) -> Photo:
    """규칙 하나만 시험할 때 쓰는 최소 Photo."""
    base = dict(path="stub.jpg", data=b"", fmt="JPEG", size=1000, width=100, height=80)
    base.update(kwargs)
    return Photo(**base)


def exif_from(spec: dict, exif: dict | None = None, gps: dict | None = None,
              thumbnail: bytes | None = None) -> exifmod.ExifData:
    raw = factory.build_exif(spec, exif, gps, thumbnail)
    return exifmod.parse(raw)
