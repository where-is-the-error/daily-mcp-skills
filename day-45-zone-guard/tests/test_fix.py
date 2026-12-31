import pytest

from helpers import EXAMPLES, lint, rules_of, zone_with
from zone_guard.audit import audit_zone
from zone_guard.fix import (canonical_rdata_text, fixed_records, plan_fixes, render_zone,
                            write_fixed)
from zone_guard.zone import load_file, load_text

BEFORE = EXAMPLES / "before" / "example.com.zone"
AFTER = EXAMPLES / "after" / "example.com.zone"


def test_plan_fixes_lists_only_fixable_rules():
    from zone_guard.rule_defs import RULES
    zone = load_file(BEFORE)
    fixes = plan_fixes(zone)
    assert fixes and all(RULES[f.rule].fixable for f in fixes)
    assert {f.rule for f in fixes} == {
        "ttl-unit-format", "addr-ipv6-noncanonical", "caa-value-unquoted",
        "ds-digest-uppercase", "hygiene-dup-record"}


def test_canonical_rdata_ipv6_caa_ds():
    z = zone_with("x IN AAAA 2001:0DB8:0000:0000:0000:0000:0000:0001\n"
                  "@ IN CAA 0 ISSUE doesnotmatter\n")
    recs = {r.rtype: r for r in z.records}
    ipv6 = next(r for r in z.records if r.rtype == "AAAA")
    assert canonical_rdata_text(ipv6) == "2001:db8::1"
    caa = next(r for r in z.records if r.rtype == "CAA")
    assert canonical_rdata_text(caa) == '0 issue "doesnotmatter"'
    ds_zone = zone_with("foo IN DS 12345 13 2 " + "AB" * 32 + "\n")
    ds = next(r for r in ds_zone.records if r.rtype == "DS")
    assert canonical_rdata_text(ds).endswith("ab" * 32)


def test_write_fixed_on_before(tmp_path):
    zone = load_file(BEFORE)
    before = audit_zone(zone)
    out = tmp_path / "fixed.zone"
    info = write_fixed(zone, out)
    assert info["actions"] == len(plan_fixes(zone)) == 7
    assert info["records_in"] == 57 and info["records_out"] == 54
    assert info["duplicates_removed"] == 3
    assert out.is_file()
    # 원본 불변
    assert BEFORE.read_text(encoding="utf-8").startswith("; Day 45 zone-guard — before")
    after = audit_zone(load_file(out))
    assert after.counts["block"] == before.counts["block"] == 22
    assert after.counts["warn"] == before.counts["warn"] - 4
    assert after.counts["note"] == before.counts["note"] - 4
    assert "hygiene-dup-record" not in rules_of(after.findings)
    assert "ttl-unit-format" not in rules_of(after.findings)
    assert "name-doubled-origin" in rules_of(after.findings)   # 뜻은 그대로라 남는다
    # 쓴 파일에는 정본 표기가 보인다
    text = out.read_text(encoding="utf-8")
    assert "2001:db8::1" in text and "2001:0DB8" not in text
    assert '"letsencrypt.org"' in text and "issue letsencrypt.org" not in text


def test_write_fixed_refuses_existing_file(tmp_path):
    zone = load_file(BEFORE)
    out = tmp_path / "fixed.zone"
    out.write_text("exists")
    with pytest.raises(FileExistsError):
        write_fixed(zone, out)


def test_write_fixed_refuses_syntax_errors(tmp_path):
    zone = load_text("$ORIGIN example.com.\n$TTL 60\nx IN A 1.2.3.4 5.6.7.8\n")
    with pytest.raises(ValueError):
        write_fixed(zone, tmp_path / "x.zone")


def test_write_fixed_refuses_missing_ttl(tmp_path):
    zone = load_text("$ORIGIN example.com.\n@ IN SOA ns1.example.com. h.example.com. 1 7200 900 1209600 600\n"
                     "www IN A 1.2.3.4\n")
    assert all(r.ttl_assumed for r in zone.records)
    with pytest.raises(ValueError):
        write_fixed(zone, tmp_path / "x.zone")


def test_write_fixed_refuses_empty_zone(tmp_path):
    zone = load_text("; only comment\n")
    with pytest.raises(ValueError):
        write_fixed(zone, tmp_path / "x.zone")


def test_clean_zone_fix_is_identity_roundtrip(tmp_path):
    zone = load_file(AFTER)
    info = write_fixed(zone, tmp_path / "same.zone")
    assert info["actions"] == 0 and info["records_out"] == info["records_in"]
    again = audit_zone(load_file(tmp_path / "same.zone"))
    assert again.score == 100 and again.verdict == "pass"


def test_render_zone_mentions_origin_and_ttl():
    zone = load_file(AFTER)
    recs, dropped = fixed_records(zone)
    text = render_zone(zone, recs)
    assert dropped == 0
    assert text.splitlines()[1] == "$ORIGIN example.com."
    assert text.splitlines()[2] == "$TTL 3600"
    assert "example.com.\t3600\tIN\tSOA\t" in text
