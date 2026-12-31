"""tools/ — 코퍼스 실측과 dnspython 대조 스크립트의 정규화·집계."""

import json

import pytest

dns = pytest.importorskip("dns")

import corpus_probe  # noqa: E402
import crosscheck  # noqa: E402

from zone_guard.zone import load_text  # noqa: E402


def test_norm_rdata_ipv6_and_dnskey():
    assert crosscheck.norm_rdata("AAAA", "2001:0DB8::1") == "2001:db8::1"
    assert crosscheck.norm_rdata("DNSKEY", "257 3 13 AA AA") == "257313aaaa"  # 공백 제거
    assert crosscheck.norm_rdata("DS", "12345 13 2 AB CD") == "12345 13 2 abcd"


def test_norm_rdata_nsec_bitmap_sorted():
    a = crosscheck.norm_rdata("NSEC", "next.example. A MX RRSIG NSEC")
    b = crosscheck.norm_rdata("NSEC", "next.example. NSEC RRSIG MX A")
    assert a == b
    c = crosscheck.norm_rdata("NSEC3", "1 1 12 aabbccdd NEXT SOA MX DNSKEY")
    d = crosscheck.norm_rdata("NSEC3", "1 1 12 aabbccdd NEXT DNSKEY MX SOA")
    assert c == d


def test_norm_rdata_txt_bytes_equal():
    a = crosscheck.norm_rdata("TXT", '"gl\\195\\169in"')
    b = crosscheck.norm_rdata("TXT", '"gléin"'.encode("utf-8").decode("utf-8"))
    assert a == b
    assert crosscheck.norm_rdata("TXT", '"a" "b"') == crosscheck.norm_rdata("TXT", '"ab"')


def test_owner_norm_escaped_octet_equals_literal():
    assert crosscheck.owner_norm("\\035leading.example.") == crosscheck.owner_norm("#leading.example.")


def test_rtype_norm_maps_type_number():
    assert crosscheck.rtype_norm("TYPE10") == "NULL"
    assert crosscheck.rtype_norm("TYPE1234") == "TYPE1234"


def test_classify_error():
    exc = SyntaxError("<string>:1: unknown rdatatype 'FOO'")
    assert crosscheck.classify_error(exc) == "unknown_rdatatype"
    assert crosscheck.classify_error(SyntaxError("<string>:1: bad")) .startswith("syntax:")


def test_crosscheck_on_tiny_corpus(tmp_path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "a.zone").write_text(
        "$ORIGIN example.com.\n$TTL 3600\n"
        "@ IN SOA ns1.example.com. hostmaster.example.com. 1 7200 900 1209600 600\n"
        "@ IN NS ns1.example.com.\nns1 IN A 203.0.113.10\n"
        "@ IN TXT \"hello\"\nwww IN CNAME ns1.example.com.\nwww2 IN CNAME www.example.com.example.com.\n",
        encoding="utf-8")
    (corpus / "b.zone").write_text(
        "$ORIGIN example.com.\n$TTL 3600\n"
        "@ IN SOA ns1.example.com. hostmaster.example.com. 1 7200 900 1209600 600\n"
        "@ IN NS ns1.example.com.\nns1 IN A 203.0.113.10\n",
        encoding="utf-8")
    out = tmp_path / "crosscheck.json"
    assert crosscheck.main(["--corpus", str(corpus), "--out", str(out)]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["files"] == 2 and data["dns_python_parsed"] == 2
    assert data["files_exact_agree"] == 2 and data["records_matched"] == data["records_in_dnspython_parsed_files"]
    assert data["ttl_match_pct"] == 100.0


def test_corpus_probe_on_tiny_corpus(tmp_path):
    corpus = tmp_path / "corpus"
    (corpus / "one").mkdir(parents=True)
    (corpus / "one" / "a.zone").write_text(
        "$ORIGIN example.com.\n$TTL 3600\n"
        "@ IN SOA ns1.example.com. hostmaster.example.com. 1 7200 900 1209600 600\n"
        "@ IN NS ns1.example.com.\nns1 IN A 10.0.0.1\n", encoding="utf-8")
    (corpus / "root.zone").write_text(
        ". 3600 IN SOA a.root-servers.net. nstld.verisign-grs.com. 1 1800 900 604800 86400\n"
        ". 3600 IN NS a.root-servers.net.\na.root-servers.net. 3600 IN A 198.41.0.4\n", encoding="utf-8")
    out = tmp_path / "report.json"
    assert corpus_probe.main(["--corpus", str(corpus), "--out", str(out)]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert set(data["groups"]) == {"one", "root"}
    assert data["groups"]["one"]["files"] == 1 and data["groups"]["one"]["records"] == 3
    assert data["groups"]["one"]["crashes"] == 0
    assert data["groups"]["one"]["verdicts"].get("hold") == 1 or data["groups"]["one"]["verdicts"].get("warn") == 1


def test_load_text_matches_crosscheck_norm_expectation():
    z = load_text("$ORIGIN example.com.\n$TTL 3600\nwww IN AAAA 2001:0DB8::1\n")
    assert crosscheck.norm_rdata("AAAA", z.records[0].rdata_text) == "2001:db8::1"
