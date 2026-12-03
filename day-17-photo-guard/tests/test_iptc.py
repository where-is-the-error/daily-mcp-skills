"""IPTC(APP13) — 사진 밖에 적힌 도시·촬영자."""

from __future__ import annotations

import struct

import photo_factory as factory

from photo_guard import iptc as iptcmod


def test_parse_city_byline_and_caption():
    data = iptcmod.parse_app13(factory.iptc_app13())
    assert data is not None
    assert data.get("City") == "서울"
    assert data.get("SubLocation") == "고척동"
    assert data.get("By-line") == "홍길동"
    assert data.get("CaptionAbstract") == "집 앞에서 찍은 사진"


def test_keywords_are_listed_separately():
    data = iptcmod.parse_app13(factory.iptc_app13(keywords=("집", "가족", "주말")))
    assert data.keywords == ["집", "가족", "주말"]


def test_sensitive_fields_are_filtered():
    data = iptcmod.parse_app13(factory.iptc_app13())
    sensitive = data.sensitive()
    assert "City" in sensitive
    assert "By-line" in sensitive


def test_utf8_marker_is_honoured():
    data = iptcmod.parse_app13(factory.iptc_app13(city="부산"))
    assert data.get("City") == "부산"


def test_parse_without_iptc_resource_returns_empty():
    payload = b"Photoshop 3.0\x00" + b"8BIM" + struct.pack(">H", 0x03ED) + b"\x00\x00" \
              + struct.pack(">I", 4) + b"abcd" + b"\x00" * 0
    data = iptcmod.parse_app13(payload)
    assert data is not None
    assert data.records == {}
    assert 0x03ED in data.resources


def test_non_photoshop_payload_returns_none():
    assert iptcmod.parse_app13(b"JFIF\x00") is None


def test_truncated_record_does_not_crash():
    iim = b"\x1c\x02\x5a\x00\x40" + b"short"
    assert iptcmod.parse_iim(iim).records == {}


def test_coded_character_set_not_treated_as_value():
    data = iptcmod.parse_app13(factory.iptc_app13())
    assert "CodedCharacterSet" not in data.records


def test_iim_unknown_dataset_is_skipped():
    iim = b"\x1c\x02\xff\x00\x02hi"
    assert iptcmod.parse_iim(iim).records == {}


def test_decode_falls_back_to_cp949():
    # UTF-8 표시가 없고 CP949 로 적힌 값
    iim = b"\x1c\x02\x5a\x00\x04" + "서울".encode("cp949")
    assert iptcmod.parse_iim(iim).get("City") == "서울"
