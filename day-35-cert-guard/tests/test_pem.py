"""PEM 울타리 읽기와 쓰기."""

from __future__ import annotations

import base64

from cert_guard.pem import encode_pem, parse_pem


def codes(doc) -> list[str]:
    return [i.code for i in doc.issues]


def test_empty():
    doc = parse_pem(b"")
    assert doc.blocks == [] and "pem-empty" in codes(doc)


def test_no_certificate_plain_text():
    doc = parse_pem("안녕하세요 인증서입니다\n")
    assert "pem-no-certificate" in codes(doc)


def test_encode_roundtrip():
    der = b"\x30" + bytes(range(200))
    text = encode_pem(der)
    assert text.startswith("-----BEGIN CERTIFICATE-----\n")
    assert text.endswith("-----END CERTIFICATE-----\n")
    assert all(len(line) <= 64 for line in text.splitlines()[1:-1])
    doc = parse_pem(text)
    assert len(doc.blocks) == 1 and doc.blocks[0].der == der and doc.issues == []


def test_invalid_base64():
    text = "-----BEGIN CERTIFICATE-----\n@@@not base64@@@\n-----END CERTIFICATE-----\n"
    doc = parse_pem(text)
    assert "pem-invalid-base64" in codes(doc)
    assert doc.blocks[0].der is None and doc.blocks[0].error


def test_mismatched_label():
    text = "-----BEGIN CERTIFICATE-----\nMAA=\n-----END PRIVATE KEY-----\n"
    doc = parse_pem(text)
    assert "pem-mismatched-label" in codes(doc)


def test_unclosed_block():
    doc = parse_pem("-----BEGIN CERTIFICATE-----\nMAA=\n")
    assert "pem-unclosed-block" in codes(doc)
    assert doc.blocks[0].end_label == "" and doc.blocks[0].der is None


def test_begin_inside_open_block():
    text = ("-----BEGIN CERTIFICATE-----\nMAA=\n-----BEGIN CERTIFICATE-----\nMAA=\n"
            "-----END CERTIFICATE-----\n")
    doc = parse_pem(text)
    assert "pem-unclosed-block" in codes(doc)
    assert len(doc.blocks) == 2 and doc.blocks[1].der == b"\x30\x00"


def test_empty_block():
    doc = parse_pem("-----BEGIN CERTIFICATE-----\n-----END CERTIFICATE-----\n")
    assert "pem-empty-block" in codes(doc)


def test_private_key_and_unexpected_label():
    key = base64.b64encode(b"\x30\x05junk").decode()
    cert = base64.b64encode(b"\x30\x00").decode()
    text = (f"-----BEGIN PRIVATE KEY-----\n{key}\n-----END PRIVATE KEY-----\n"
            f"-----BEGIN X509 CRL-----\n{cert}\n-----END X509 CRL-----\n"
            f"-----BEGIN CERTIFICATE-----\n{cert}\n-----END CERTIFICATE-----\n")
    doc = parse_pem(text)
    got = codes(doc)
    assert "private-key-in-bundle" in got and "pem-unexpected-label" in got
    assert doc.blocks[0].is_private_key and doc.blocks[1].label == "X509 CRL"
    assert doc.cert_blocks()[0].label == "CERTIFICATE"


def test_only_private_key_is_no_certificate():
    key = base64.b64encode(b"\x30\x05junk").decode()
    doc = parse_pem(f"-----BEGIN PRIVATE KEY-----\n{key}\n-----END PRIVATE KEY-----\n")
    got = codes(doc)
    assert "private-key-in-bundle" in got and "pem-no-certificate" in got


def test_leading_and_trailing_text():
    cert = base64.b64encode(b"\x30\x00").decode()
    text = f"머리말입니다\n-----BEGIN CERTIFICATE-----\n{cert}\n-----END CERTIFICATE-----\n꼬리말 {100}자\n"
    doc = parse_pem(text)
    got = codes(doc)
    assert "pem-leading-text" in got and "pem-trailing-garbage" in got
    assert doc.stats.leading_text and doc.stats.trailing_text and doc.stats.trailing_bytes > 0


def test_crlf_bom_no_newline():
    cert = base64.b64encode(b"\x30\x00").decode()
    text = f"-----BEGIN CERTIFICATE-----\r\n{cert}\r\n-----END CERTIFICATE-----"
    doc = parse_pem(b"\xef\xbb\xbf" + text.encode())
    got = codes(doc)
    assert "pem-crlf" in got and "pem-bom" in got and "pem-no-trailing-newline" in got
    assert doc.stats.has_bom and doc.stats.crlf_lines == 2
    assert doc.blocks[0].der == b"\x30\x00"


def test_der_input_detected():
    der = b"\x30\x03\x02\x01\x01"
    doc = parse_pem(der)
    assert doc.stats.der_input and doc.der_candidate == der and doc.blocks == []
    # 텍스트가 DER 처럼 보이는 것과 진짜 바이트
    doc2 = parse_pem(b"\x30\x82\x01\x00" + b"\xff\xfe" * 10)
    assert doc2.stats.der_input


def test_blank_lines_and_max_line():
    cert = base64.b64encode(b"\x30\x00").decode()
    block = f"-----BEGIN CERTIFICATE-----\n{cert}\n-----END CERTIFICATE-----\n"
    doc = parse_pem(block + "\n" + block)
    assert doc.stats.blank_lines_between == 1
    assert doc.stats.max_line_len == 27
    assert len(doc.blocks) == 2
