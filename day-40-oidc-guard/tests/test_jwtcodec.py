"""JWT 읽기 — 검증 없이 칸·base64url·JSON·중복 키를 읽는다."""

from __future__ import annotations

import json

import pytest

from oidc_guard import jwtcodec as J
import testkit as T


def test_parse_valid_token():
    tok = J.encode_token({"alg": "RS256", "typ": "JWT", "kid": "k1"}, {"sub": "u"}, T.sign_rs())
    p = J.parse_token(tok)
    assert p.kind == "jws" and p.error is None
    assert p.header == {"alg": "RS256", "typ": "JWT", "kid": "k1"}
    assert p.payload == {"sub": "u"}
    assert p.alg() == "RS256" and p.kid() == "k1" and p.typ() == "JWT"
    assert len(p.signature) == 256
    assert p.signing_input == f"{tok.split('.')[0]}.{tok.split('.')[1]}".encode()


def test_parse_empty_and_whitespace():
    assert J.parse_token("").error == "parse-empty"
    assert J.parse_token("   ").error == "parse-empty"
    tok = J.encode_token({"alg": "RS256"}, {"a": 1}, T.sign_rs())
    p = J.parse_token("  " + tok + "\n")
    assert "whitespace" in p.notice_codes() and p.error is None


def test_bearer_prefix_stripped_and_noted():
    tok = J.encode_token({"alg": "RS256"}, {"a": 1}, T.sign_rs())
    p = J.parse_token("Bearer " + tok)
    assert "bearer_prefix" in p.notice_codes()
    assert p.header == {"alg": "RS256"}
    p2 = J.parse_token("bearer   " + tok)
    assert "bearer_prefix" in p2.notice_codes()


def test_non_ascii_inside_token_with_nbsp():
    tok = J.encode_token({"alg": "RS256"}, {"a": 1}, T.sign_rs())
    p = J.parse_token(tok.replace(".", "\u00a0.", 1))
    assert "non_ascii" in p.notice_codes() and "whitespace" in p.notice_codes()
    assert p.error is None


def test_non_ascii_breaks_b64url():
    p = J.parse_token("ééé.aaaa.bbbb")
    assert "non_ascii" in p.notice_codes()
    assert p.error == "parse-b64url-invalid"


def test_token_format_errors():
    assert J.parse_token("a.b").error == "parse-token-format"
    assert J.parse_token("a.b.c.d").error == "parse-token-format"
    good_h = J.b64url_encode(b'{"alg":"RS256"}')
    assert J.parse_token(f"{good_h}..sig").error == "parse-token-format"


def test_jwe_five_segments():
    p = J.parse_token("a.b.c.d.e")
    assert p.kind == "jwe" and p.error is None


def test_b64url_invalid_chars_and_length():
    assert J.parse_token("a+b.c.d").error == "parse-b64url-invalid"
    assert J.parse_token("abcde.a.b").error == "parse-b64url-invalid"   # 길이 % 4 == 1
    with pytest.raises(ValueError):
        J.b64url_decode("a+b")


def test_b64url_padding_noted():
    tok = J.encode_token({"alg": "RS256"}, {"a": 1}, T.sign_rs())
    h, py, s = tok.split(".")
    p = J.parse_token(f"{h}=.{py}.{s}")
    assert "padding" in p.notice_codes() and p.error is None


def test_b64url_roundtrip():
    data = bytes(range(256))
    assert J.b64url_decode(J.b64url_encode(data)) == data
    assert "=" not in J.b64url_encode(data)


def test_json_invalid_and_not_object():
    p = J.parse_token(f"{J.b64url_encode(b'not json')}.{J.b64url_encode(b'{}')}.AAAA")
    assert p.error == "parse-json-invalid"
    p2 = J.parse_token(f"{J.b64url_encode(b'[1]')}.{J.b64url_encode(b'{}')}.AAAA")
    assert p2.error == "parse-json-not-object"
    p3 = J.parse_token(f"{J.b64url_encode(b'{}')}.{J.b64url_encode(b'\"s\"')}.AAAA")
    assert p3.error == "parse-json-not-object"


def test_json_duplicate_key_detected_and_last_wins():
    h = J.b64url_encode(b'{"alg":"RS256","alg":"HS256","kid":"k"}')
    p = J.parse_token(f"{h}.{J.b64url_encode(b'{\"a\":1,\"a\":2}')}.AAAA")
    assert p.header_dups == ["alg"] and p.payload_dups == ["a"]
    assert p.header["alg"] == "HS256"          # 마지막 값이 이긴다
    assert p.payload["a"] == 2


def test_json_constant_rejected():
    p = J.parse_token(f"{J.b64url_encode(b'{\"a\":NaN}')}.{J.b64url_encode(b'{}')}.AAAA")
    assert p.error == "parse-json-invalid"


def test_json_non_utf8():
    p = J.parse_token(f"{J.b64url_encode(b'\xff\xfe')}.{J.b64url_encode(b'{}')}.AAAA")
    assert p.error == "parse-json-invalid"


def test_empty_signature_noted():
    tok = J.encode_token({"alg": "RS256"}, {"a": 1}, T.sign_rs())
    p = J.parse_token(".".join(tok.split(".")[:2]) + ".")
    assert "signature_empty" in p.notice_codes() and p.signature == b"" and p.error is None


def test_segment_too_large_noted():
    tok = J.encode_token({"alg": "RS256"}, {"pad": "x" * 9000}, T.sign_rs())
    p = J.parse_token(tok)
    assert "segment_too_large" in p.notice_codes()


def test_unsigned_helper():
    tok = J.encode_unsigned({"alg": "none"}, {"sub": "u"})
    p = J.parse_token(tok)
    assert p.header["alg"] == "none" and p.signature == b"" and "signature_empty" in p.notice_codes()


def test_guess_kind():
    at = J.encode_token({"alg": "RS256", "typ": "at+jwt"}, {"sub": "u"}, T.sign_rs())
    assert J.guess_kind(J.parse_token(at)) == "access_token"
    idt = J.encode_token({"alg": "RS256", "typ": "JWT"}, {"nonce": "n"}, T.sign_rs())
    assert J.guess_kind(J.parse_token(idt)) == "id_token"
    other = J.encode_token({"alg": "RS256"}, {"sub": "u"}, T.sign_rs())
    assert J.guess_kind(J.parse_token(other)) == "token"


def test_raw_json_keeps_original_text():
    h = J.b64url_encode(b'{"alg":"RS256","alg":"RS256"}')
    tok = f"{h}.{J.b64url_encode(b'{}')}.AAAA"
    assert J.raw_json(tok, "header").count("alg") == 2


def test_alg_sets_are_consistent():
    assert set(J.SUPPORTED_ALGS) <= set(J.JWS_ALGS)
    assert "none" in J.JWS_ALGS and "none" not in J.SUPPORTED_ALGS
    assert set(J.ALG_KTY) == set(J.JWS_ALGS)
    assert "ES256K" in J.JWS_ALGS and "ES256K" not in J.SUPPORTED_ALGS
