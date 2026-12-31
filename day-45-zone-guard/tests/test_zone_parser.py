from helpers import BASE, soa_zone
from zone_guard import names
from zone_guard.zone import load_text, parse_zone


def issues(zone):
    return [f.rule for f in zone.issues]


def test_simple_parse_origin_and_apex():
    z = load_text(BASE)
    assert z.origin == "example.com." and z.apex == "example.com."
    assert z.default_ttl == 3600 and z.has_ttl_directive and z.has_origin_directive
    assert len(z.records) == 5
    soa = z.records[0]
    assert soa.rtype == "SOA" and soa.owner == "example.com." and soa.ttl == 3600
    assert soa.data["mname"] == "ns1.example.com."
    assert z.records[3].owner == "ns1.example.com." and z.records[3].data["ip"] == "203.0.113.10"


def test_owner_inheritance_on_indented_line():
    z = load_text("$ORIGIN example.com.\n$TTL 60\nwww IN A 1.2.3.4\n    IN A 1.2.3.5\n")
    assert [r.owner for r in z.records] == ["www.example.com.", "www.example.com."]
    assert [r.rdata_text for r in z.records] == ["1.2.3.4", "1.2.3.5"]


def test_ttl_and_class_any_order():
    z = load_text("$ORIGIN example.com.\n$TTL 60\na IN 300 A 1.2.3.4\nb 300 IN A 1.2.3.5\nc 300 A 1.2.3.6\n")
    assert [r.ttl for r in z.records] == [300, 300, 300]
    assert all(r.cls == "IN" for r in z.records)


def test_lowercase_type_and_class_canonicalised():
    z = load_text("$ORIGIN example.com.\n$TTL 60\na in a 1.2.3.4\n")
    assert z.records[0].rtype == "A" and z.records[0].cls == "IN"
    assert z.records[0].type_raw == "a" and z.records[0].cls_raw == "in"


def test_default_ttl_used_when_omitted():
    z = load_text("$ORIGIN example.com.\n$TTL 120\na IN A 1.2.3.4\n")
    assert z.records[0].ttl == 120 and not z.records[0].ttl_explicit


def test_last_explicit_ttl_inherited_without_dollar_ttl():
    from helpers import lint
    z = load_text("$ORIGIN example.com.\na 300 IN A 1.2.3.4\nb IN A 1.2.3.5\n")
    assert z.records[1].ttl == 300 and z.records[1].ttl_inherited
    assert "ttl-implicit-inherit" in {f.rule for f in lint(z)}


def test_missing_ttl_falls_back_to_soa_minimum_once():
    z = load_text("$ORIGIN example.com.\n@ IN SOA ns1.example.com. hostmaster.example.com. "
                  "2026123001 7200 900 1209600 600\nwww IN A 1.2.3.4\n")
    assert [f.rule for f in z.issues if f.rule == "ttl-missing-no-default"] == ["ttl-missing-no-default"]
    assert all(r.ttl == 600 for r in z.records)
    assert all(r.ttl_assumed for r in z.records)


def test_two_pass_origin_from_soa_owner():
    # $ORIGIN 도 origin 인자도 없음 — SOA owner(example.)를 origin 으로 다시 읽는다
    z = load_text("example. 3600 IN SOA ns1.example. hostmaster.example. 1 7200 900 1209600 600\n"
                  "example. 3600 IN NS ns1\nwww 3600 IN A 203.0.113.1\n")
    assert z.origin == "example." and z.apex == "example."
    assert names.is_under("www.example.", "example.")
    assert z.records[2].owner == "www.example."
    assert z.explicit_origin == "example."


def test_explicit_origin_argument_wins():
    z = parse_zone("sub 60 IN A 1.2.3.4\n", origin="example.com.")
    assert z.origin == "example.com." and z.records[0].owner == "sub.example.com."
    assert "file-no-origin-directive" not in issues(z)


def test_origin_directive_change_noted():
    z = load_text("$ORIGIN example.com.\n$TTL 60\na IN A 1.2.3.4\n$ORIGIN sub.example.com.\nb IN A 1.2.3.5\n")
    assert z.records[1].owner == "b.sub.example.com."
    assert "file-origin-redefined" in issues(z)
    assert z.apex == "example.com."


def test_soa_owner_is_apex_unless_origin_given():
    text = ("$ORIGIN example.com.\n$TTL 60\nsub IN SOA ns1.example.com. hostmaster.example.com. "
            "1 7200 900 1209600 600\n")
    z = load_text(text)
    assert z.apex == "sub.example.com."          # SOA owner 가 apex (RFC 1034)
    z2 = parse_zone(text, origin="example.com.")   # origin 인자를 주면 그 origin 이 apex — SOA 가 apex 밖
    assert z2.apex == "example.com." and z2.records[0].owner == "sub.example.com."
    assert any(f.rule == "soa-not-apex" for f in __import__("zone_guard.lint", fromlist=["lint_zone"])
               .lint_zone(z2))


def test_directive_errors():
    z = load_text("$ORIGIN\n$TTL\n$TTL abc\n$WHAT x\n$INCLUDE a.zone\n$GENERATE 1-2 h$ A 1.2.3.$\n")
    got = issues(z)
    for rule in ("file-origin-arg-count", "file-ttl-arg-count", "file-ttl-invalid",
                 "file-directive-unknown", "file-include-hold", "file-generate-hold"):
        assert rule in got
    assert z.has_include and z.has_generate


def test_origin_relative_is_resolved_and_warned():
    z = load_text("$ORIGIN example.com.\n$ORIGIN sub\n$TTL 60\nx IN A 1.2.3.4\n")
    assert "file-origin-not-absolute" in issues(z)
    assert z.records[0].owner == "x.sub.example.com."


def test_unknown_type_skipped():
    z = load_text("$ORIGIN example.com.\n$TTL 60\nx IN NOPE 1\ny IN A 1.2.3.4\n")
    assert len(z.records) == 1 and z.records[0].owner == "y.example.com."
    assert "syntax-type-unknown" in issues(z)


def test_rdata_missing_skips_record():
    z = load_text("$ORIGIN example.com.\n$TTL 60\nx IN A\n")
    assert z.records == [] and "syntax-rdata-missing" in issues(z)


def test_empty_zone_flagged():
    z = load_text("; comments only\n")
    assert z.records == [] and "file-empty" in issues(z)


def test_apex_class_and_record_line_numbers():
    z = load_text(BASE)
    assert [r.line for r in z.records] == [3, 4, 5, 6, 7]
    rec = z.records[0]
    assert rec.key() == ("example.com.", "SOA", rec.rdata_text)


def test_duplicate_records_kept():
    z = load_text("$ORIGIN example.com.\n$TTL 60\na IN A 1.2.3.4\na IN A 1.2.3.4\n")
    assert len(z.records) == 2


def test_has_syntax_errors_guard():
    clean = load_text(soa_zone())
    assert not clean.has_syntax_errors()
    bad = load_text("$ORIGIN example.com.\n$TTL 60\nx IN A 1.2.3.4 5.6.7.8\n")
    assert bad.has_syntax_errors()
