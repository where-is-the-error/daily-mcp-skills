"""DER 리더 — TLV·OID·정수·비트열·문자열·시간·오류."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from cert_guard import der as D


def test_read_tlv_short_and_long():
    tlv = D.read_tlv(b"\x02\x01\x05")
    assert tlv.tag == 0x02 and tlv.tag_class == D.UNIVERSAL and tlv.number == 2
    assert tlv.value(b"\x02\x01\x05") == b"\x05"
    body = b"x" * 200
    raw = D.tlv_bytes(0x04, body)
    tlv = D.read_tlv(raw)
    assert tlv.length == 200 and tlv.value(raw) == body
    assert tlv.header == 3  # 04 81 c8


def test_read_tlv_constructed_and_children():
    inner = D.tlv_bytes(0x02, b"\x01") + D.tlv_bytes(0x02, b"\x02")
    raw = D.tlv_bytes(0x30, inner)
    tlv = D.read_tlv(raw)
    assert tlv.constructed and tlv.number == D.TAG_SEQUENCE
    kids = D.children(raw, tlv)
    assert [D.decode_integer(raw, k) for k in kids] == [1, 2]


def test_high_tag_number():
    raw = bytes([0x9F, 0x81, 0x01, 0x01, 0x00])
    tlv = D.read_tlv(raw)
    assert tlv.tag_class == D.CONTEXT and tlv.number == 0x81 and tlv.value(raw) == b"\x00"


def test_indefinite_length_rejected():
    with pytest.raises(D.DerError):
        D.read_tlv(b"\x30\x80\x00\x00")


def test_truncated_and_non_minimal_length():
    with pytest.raises(D.DerError):
        D.read_tlv(b"\x04\x05abc")
    with pytest.raises(D.DerError):
        D.read_tlv(b"\x04\x81\x03abc")  # 짧은 길이를 긴 형식으로


def test_errors_around_children():
    raw = D.tlv_bytes(0x30, b"\x02\x01\x05\x02\x02\x00")
    with pytest.raises(D.DerError):
        D.children(raw, D.read_tlv(raw))
    with pytest.raises(D.DerError):
        D.children(b"\x02\x01\x05", D.read_tlv(b"\x02\x01\x05"))
    with pytest.raises(D.DerError):
        D.read_tlv(b"")


def test_oid_roundtrip():
    for dotted in ("1.2.840.113549.1.1.11", "2.5.29.17", "1.3.6.1.4.1.11129.2.4.2", "0.9.2342.19200300.100.1.25"):
        value = D.encode_oid(dotted)
        raw = D.tlv_bytes(0x06, value)
        assert D.decode_oid(raw, D.read_tlv(raw))[0] == dotted
    # 잘린 OID · 빈 OID · 선행 0
    with pytest.raises(D.DerError):
        D.decode_oid(b"\x06\x02\x55\x86", D.read_tlv(b"\x06\x02\x55\x86"))
    with pytest.raises(D.DerError):
        D.decode_oid(b"\x06\x00", D.read_tlv(b"\x06\x00"))
    with pytest.raises(D.DerError):
        D.decode_oid(b"\x06\x02\x80\x01", D.read_tlv(b"\x06\x02\x80\x01"))


def test_integer_signed_and_canonical():
    for value, raw in [(0, b"\x00"), (127, b"\x7f"), (128, b"\x00\x80"), (-1, b"\xff"),
                       (-128, b"\x80"), (255, b"\x00\xff")]:
        buf = D.tlv_bytes(0x02, raw)
        assert D.decode_integer(buf, D.read_tlv(buf)) == value
    buf = b"\x02\x02\x00\x01"  # 불필요한 앞 00
    with pytest.raises(D.DerError):
        D.decode_integer(buf, D.read_tlv(buf))
    buf = b"\x02\x02\xff\x80"
    with pytest.raises(D.DerError):
        D.decode_integer(buf, D.read_tlv(buf))
    with pytest.raises(D.DerError):
        D.decode_integer(b"\x02\x00", D.read_tlv(b"\x02\x00"))


def test_boolean_and_bit_string():
    assert D.decode_boolean(b"\x01\x01\xff", D.read_tlv(b"\x01\x01\xff")) is True
    assert D.decode_boolean(b"\x01\x01\x00", D.read_tlv(b"\x01\x01\x00")) is False
    with pytest.raises(D.DerError):
        D.decode_boolean(b"\x01\x02\x00\x00", D.read_tlv(b"\x01\x02\x00\x00"))
    buf = D.tlv_bytes(0x03, b"\x01\xfe")
    bits, unused = D.decode_bit_string(buf, D.read_tlv(buf))
    assert bits == b"\xfe" and unused == 1
    bad = D.tlv_bytes(0x03, b"\x01\xff")  # 안 쓰는 비트가 0 이 아님
    with pytest.raises(D.DerError):
        D.decode_bit_string(bad, D.read_tlv(bad))
    bad2 = D.tlv_bytes(0x03, b"\x08\x00")
    with pytest.raises(D.DerError):
        D.decode_bit_string(bad2, D.read_tlv(bad2))


def test_strings():
    for raw, expected in [
        (D.tlv_bytes(0x0C, "한글".encode()), "한글"),
        (D.tlv_bytes(0x13, b"Example"), "Example"),
        (D.tlv_bytes(0x16, b"a@b.c"), "a@b.c"),
        (D.tlv_bytes(0x14, b"\xe9"), "é"),
        (D.tlv_bytes(0x1E, "가".encode("utf-16-be")), "가"),
        (D.tlv_bytes(0x1C, "가".encode("utf-32-be")), "가"),
        (D.tlv_bytes(0x12, b"123"), "123"),
        (D.tlv_bytes(0x1A, b"vis"), "vis"),
    ]:
        assert D.decode_string(raw, D.read_tlv(raw)) == expected
    with pytest.raises(D.DerError):
        D.decode_string(b"\x02\x01\x00", D.read_tlv(b"\x02\x01\x00"))


def test_time_utc_and_generalized():
    raw = D.tlv_bytes(0x17, b"261221000000Z")
    assert D.decode_time(raw, D.read_tlv(raw)) == datetime(2026, 12, 21, tzinfo=timezone.utc)
    raw = D.tlv_bytes(0x17, b"991231235959Z")
    assert D.decode_time(raw, D.read_tlv(raw)) == datetime(1999, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
    raw = D.tlv_bytes(0x18, b"20460101000000Z")
    assert D.decode_time(raw, D.read_tlv(raw)) == datetime(2046, 1, 1, tzinfo=timezone.utc)
    raw = D.tlv_bytes(0x18, b"20261221000000.5Z")
    assert D.decode_time(raw, D.read_tlv(raw)).microsecond == 500000
    raw = D.tlv_bytes(0x17, b"261221090000+0900")
    assert D.decode_time(raw, D.read_tlv(raw)) == datetime(2026, 12, 21, 0, 0, tzinfo=timezone.utc)
    with pytest.raises(D.DerError):
        D.decode_time(D.tlv_bytes(0x17, b"261300000000Z"), D.read_tlv(D.tlv_bytes(0x17, b"261300000000Z")))
    with pytest.raises(D.DerError):
        D.decode_time(b"\x02\x01\x01", D.read_tlv(b"\x02\x01\x01"))


def test_expect_and_only_child():
    tlv = D.read_tlv(b"\x30\x03\x02\x01\x01")
    with pytest.raises(D.DerError):
        D.expect(tlv, D.UNIVERSAL, D.TAG_SET)
    assert D.decode_integer(b"\x30\x03\x02\x01\x01", D.only_child(b"\x30\x03\x02\x01\x01", tlv)) == 1
    with pytest.raises(D.DerError):
        D.only_child(b"\x30\x06\x02\x01\x01\x02\x01\x02",
                     D.read_tlv(b"\x30\x06\x02\x01\x01\x02\x01\x02"))
