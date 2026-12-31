import base64

import pytest

from helpers import DS_KNOWN, ED25519_KEY, small_rsa_key
from zone_guard.rdata import (TYPE_CODES, canonical_type, parse_rdata, parse_ttl_value,
                              quote_bytes, quote_string, type_number)


def parse(rtype, tokens, origin="example.com.", quoted=None):
    return parse_rdata(rtype, tokens, origin, quoted)


def rules(res):
    return [r for r, _ in res.issues]


def test_ttl_values():
    assert parse_ttl_value("3600") == 3600
    assert parse_ttl_value("1h") == 3600
    assert parse_ttl_value("1h30m") == 5400
    assert parse_ttl_value("1w2d") == 777600
    assert parse_ttl_value("4H") == 14400
    assert parse_ttl_value("abc") is None
    assert parse_ttl_value("1h30") is None


def test_type_table():
    assert canonical_type("a") == "A"
    assert canonical_type("aaaa") == "AAAA"
    assert canonical_type("TYPE1234") == "TYPE1234"
    assert canonical_type("NOPE") is None
    assert type_number("AAAA") == 28
    assert type_number("TYPE1234") == 1234
    assert TYPE_CODES["CAA"] == 257
    assert TYPE_CODES["DSYNC"] == 66


def test_soa_parse():
    res = parse("SOA", ["ns1", "hostmaster", "1", "2h", "900", "2w", "600"])
    assert res.ok and not res.issues
    assert res.data["mname"] == "ns1.example.com."
    assert res.data["rname"] == "hostmaster.example.com."
    assert res.data["refresh"] == 7200 and res.data["expire"] == 1209600
    assert res.text == "ns1.example.com. hostmaster.example.com. 1 7200 900 1209600 600"
    assert res.name_tokens == ["ns1", "hostmaster"]


def test_soa_arity_and_number_errors():
    res = parse("SOA", ["ns1", "hostmaster", "1"])
    assert "syntax-rdata-arity" in rules(res) and not res.ok
    res = parse("SOA", ["ns1", "hostmaster", "x", "2h", "900", "2w", "600"])
    assert "syntax-number-invalid" in rules(res)
    res = parse("SOA", ["ns1", "hostmaster", "5000000000", "2h", "900", "2w", "600"])
    assert "syntax-number-invalid" in rules(res)


def test_ns_and_cname_resolution():
    res = parse("NS", ["ns1"], origin="example.com.")
    assert res.data["target"] == "ns1.example.com." and res.text == "ns1.example.com."
    res = parse("CNAME", ["@", ], origin="example.com.")
    assert res.data["target"] == "example.com."
    res = parse("CNAME", ["a", "b"])
    assert "syntax-rdata-arity" in rules(res)


def test_a_aaaa_keep_text():
    assert parse("A", ["203.0.113.1"]).text == "203.0.113.1"
    res = parse("AAAA", ["2001:DB8::1"])
    assert res.data["ip"] == "2001:DB8::1"


def test_mx_parse_and_range():
    res = parse("MX", ["10", "mail"])
    assert res.data["pref"] == 10 and res.data["exchange"] == "mail.example.com."
    res = parse("MX", ["70000", "mail"])
    assert "syntax-number-invalid" in rules(res)
    res = parse("MX", ["10", "."])
    assert res.data["exchange"] == "."


def test_txt_bytes_and_escapes():
    res = parse("TXT", ["hello world", "a\\032b", "\\195\\169"], quoted=[True, False, True])
    assert res.data["strings"] == ["hello world", "a b", "é"]
    assert res.data["lengths"] == [11, 3, 2]
    assert res.text == '"hello world" "a b" "\\195\\169"'
    res = parse("TXT", ["a" * 256])
    assert res.data["lengths"] == [256]
    assert "syntax-rdata-arity" in rules(parse("TXT", []))


def test_quote_bytes_and_string():
    assert quote_bytes(b"a\"b\\c") == '"a\\"b\\\\c"'
    assert quote_bytes(b"\x00\xff") == '"\\000\\255"'
    assert quote_string("é") == '"\\195\\169"'


def test_caa_parse():
    res = parse("CAA", ["0", "issue", "letsencrypt.org"], quoted=[False, False, True])
    assert res.data["flags"] == 0 and res.data["tag"] == "issue"
    assert res.data["value"] == "letsencrypt.org" and res.data["value_quoted"] is True
    assert res.text == '0 issue "letsencrypt.org"'
    res = parse("CAA", ["300", "issue", "x"])
    assert "syntax-number-invalid" in rules(res)


def test_srv_parse():
    res = parse("SRV", ["10", "5", "443", "www"])
    assert res.data["target"] == "www.example.com."
    assert res.text == "10 5 443 www.example.com."
    res = parse("SRV", ["10", "5", "99999", "www"])
    assert "syntax-number-invalid" in rules(res)


def test_ds_parse_and_mnemonics():
    res = parse("DS", DS_KNOWN.split())
    assert res.data["key_tag"] == 12345 and res.data["alg"] == 13
    assert res.data["digest_type"] == 2 and len(res.data["digest"]) == 64
    res = parse("DS", ["12345", "ECDSAP256SHA256", "SHA-256", "AB" * 32])
    assert res.data["alg"] == 13 and res.data["digest_type"] == 2
    res = parse("DS", ["12345", "13", "2", "ab" * 16, "cd" * 16])   # 여러 토막 digest
    assert len(res.data["digest"]) == 64
    res = parse("DS", ["12345", "13", "2"])
    assert "syntax-rdata-arity" in rules(res)


def test_dnskey_parse_and_mnemonic():
    res = parse("DNSKEY", ["257", "3", "13", ED25519_KEY])
    assert res.data["flags"] == 257 and res.data["alg"] == 13
    res = parse("DNSKEY", ["257", "3", "ED25519", ED25519_KEY[:10], ED25519_KEY[10:]])
    assert res.data["alg"] == 15 and res.data["key"] == ED25519_KEY
    res = parse("DNSKEY", ["257", "3"])
    assert "syntax-rdata-arity" in rules(res)


def test_rrsig_parse():
    res = parse("RRSIG", ["SOA", "RSASHA256", "2", "3600", "20270101000000",
                          "20261220000000", "12345", "example.com.", "AAAA", "BBBB"])
    assert res.data["type_covered"] == "SOA" and res.data["alg"] == 8
    assert res.data["signature"] == "AAAABBBB"
    assert res.data["signer"] == "example.com."
    res = parse("RRSIG", ["NOPE", "8", "2", "3600", "20270101000000",
                          "20261220000000", "12345", "example.com.", "AAAA"])
    assert "syntax-type-unknown" in rules(res)


def test_nsec_and_nsec3():
    res = parse("NSEC", ["next", "A", "MX", "RRSIG", "NSEC"])
    assert res.data["next"] == "next.example.com."
    assert res.data["types"] == ["A", "MX", "RRSIG", "NSEC"]
    res = parse("NSEC", ["next", "NOPE"])
    assert "syntax-type-unknown" in rules(res)
    res = parse("NSEC3", ["1", "0", "12", "aabb", "ABC", "A", "NS"])
    assert res.data["iterations"] == 12 and res.data["types"] == ["A", "NS"]
    res = parse("NSEC3", ["1", "0", "12", "-", "ABC"])   # 빈 비트맵 허용
    assert res.ok and res.data["types"] == []


def test_nsec3param_and_zonemd():
    res = parse("NSEC3PARAM", ["1", "0", "12", "-"])
    assert res.data["iterations"] == 12
    res = parse("ZONEMD", ["2026123002", "1", "1", "AB" * 48])
    assert len(res.data["digest"]) == 96
    res = parse("ZONEMD", ["2026123002", "1", "1", "AB" * 10, "CD" * 10])  # 토막 digest
    assert len(res.data["digest"]) == 40


def test_tlsa_sshfp():
    res = parse("TLSA", ["3", "1", "1", "ab" * 32])
    assert res.data["usage"] == 3 and res.data["matching"] == 1
    res = parse("SSHFP", ["4", "2", "ab" * 32])
    assert res.data["alg"] == 4 and res.data["fp_type"] == 2


def test_unchecked_and_unknown():
    res = parse("HINFO", ["CPU", "OS"])
    assert res.checked is False and res.text == "CPU OS"
    res = parse("APL", [])
    assert res.checked is False and res.ok
    res = parse("TYPE1234", ["\\#", "0"])
    assert res.checked is False


def test_rsa_small_key_parse():
    raw = base64.b64decode(small_rsa_key())
    assert raw[0] == 3 and len(raw) == 4 + 64   # exp 길이 1바이트 + exp 3바이트 + 512비트 modulus
