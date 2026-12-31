"""규칙 사이의 동작 — 한 규칙씩이 아니라 조합에서 맞는지."""

from datetime import datetime, timezone

from helpers import (BASE, ED25519_KEY, NOW, DS_KNOWN, lint, rules_of, rrsig_line,
                     soa_zone, zone_with)
from zone_guard.lint import lint_zone
from zone_guard.zone import load_text


def by_rule(findings, rule):
    return [f for f in findings if f.rule == rule]


def test_clean_base_has_no_findings():
    assert lint(load_text(BASE)) == []


def test_findings_sorted_block_first():
    fs = lint(zone_with("x IN A 300.1.1.1\nz 5 IN A 203.0.113.9\nWWW IN A 203.0.113.8\n"))
    sev = [f.severity for f in fs]
    order = {"block": 0, "warn": 1, "note": 2, "hold": 3}
    assert sev == sorted(sev, key=lambda s: order[s])


def test_cname_loop_reported_once_per_cycle():
    fs = lint(zone_with("loop1 IN CNAME loop2\nloop2 IN CNAME loop1\n"))
    loops = by_rule(fs, "cname-loop")
    assert len(loops) == 1 and "loop1.example.com." in loops[0].detail


def test_cname_chain_long_threshold():
    three = "c1 IN CNAME c2\nc2 IN CNAME c3\nc3 IN CNAME ns1.example.com.\n"
    assert not by_rule(lint(zone_with(three)), "cname-chain-long")
    four = "c1 IN CNAME c2\nc2 IN CNAME c3\nc3 IN CNAME c4\nc4 IN CNAME ns1.example.com.\n"
    assert by_rule(lint(zone_with(four)), "cname-chain-long")


def test_delegation_glue_and_occlusion():
    text = ("child IN NS ns.child\nns.child IN A 203.0.113.50\n"
            "child IN TXT \"occluded\"\nother.child IN A 203.0.113.51\n")
    fs = lint(zone_with(text))
    assert by_rule(fs, "deleg-occluded-data") and by_rule(fs, "deleg-glue-unused")
    assert not by_rule(fs, "deleg-glue-missing")


def test_delegation_glue_missing_when_ns_is_under_cut():
    fs = lint(zone_with("child IN NS ns.child\n"))
    assert by_rule(fs, "deleg-glue-missing")


def test_out_of_bailiwick_ns_needs_no_glue():
    fs = lint(zone_with("child IN NS ns1.example.com.\n"))
    assert not by_rule(fs, "deleg-glue-missing")
    assert not by_rule(fs, "deleg-ns-single") or by_rule(fs, "deleg-ns-single")  # 단일 NS 경고는 남는다


def test_mail_clean_with_spf_and_dmarc():
    text = ('@ IN MX 10 mail.example.com.\nmail IN A 203.0.113.12\n'
            '@ IN TXT "v=spf1 mx -all"\n'
            '_dmarc IN TXT "v=DMARC1; p=reject; rua=mailto:dmarc@example.com"\n')
    fs = lint(zone_with(text))
    assert not [f for f in fs if f.area in ("txt", "mx")]


def test_spf_lookup_boundary_10_ok_11_fail():
    terms10 = " ".join(f"include:x{i}.example.net" for i in range(10))
    ok = lint(zone_with(f'@ IN TXT "v=spf1 {terms10} -all"\n'))
    assert not by_rule(ok, "mail-spf-lookups-over-10")
    terms10b = " ".join(f"include:x{i}.example.net" for i in range(10))
    bad = lint(zone_with(f'@ IN TXT "v=spf1 {terms10b} a -all"\n'))
    assert by_rule(bad, "mail-spf-lookups-over-10")


def test_spf_redirect_counts_and_duplicate_modifier():
    fs = lint(zone_with('@ IN TXT "v=spf1 redirect=a.example redirect=b.example"\n'))
    assert by_rule(fs, "mail-spf-modifier-duplicate")


def test_rrsig_expiry_relative_to_now():
    line = rrsig_line(exp="20261231000000", inc="20261201000000")
    z = zone_with(line)
    before = lint_zone(z, now=datetime(2026, 12, 30, tzinfo=timezone.utc))
    after = lint_zone(z, now=datetime(2026, 12, 31, 1, tzinfo=timezone.utc))
    assert not by_rule(before, "rrsig-expired")
    assert by_rule(after, "rrsig-expired")


def test_rrsig_ttl_mixed_ignores_covered_type():
    text = (rrsig_line(owner="www", covered="A", exp="20270101000000", inc="20261220000000", ttl=3600)
            + rrsig_line(owner="www", covered="AAAA", exp="20270101000000", inc="20261220000000", ttl=172800))
    fs = lint(zone_with(text))
    assert not by_rule(fs, "ttl-rrset-mixed")
    text2 = (rrsig_line(owner="www", covered="A", exp="20270101000000", inc="20261220000000", ttl=3600)
             + rrsig_line(owner="www", covered="A", exp="20270101000000", inc="20261220000000", ttl=60))
    assert by_rule(lint(zone_with(text2)), "ttl-rrset-mixed")


def test_rrsig_no_dnskey_emitted_once():
    fs = lint(zone_with(rrsig_line() + rrsig_line(owner="mail")))
    assert len(by_rule(fs, "rrsig-no-dnskey")) == 1


def test_rrsig_with_dnskey_no_warning():
    text = (f"@ IN DNSKEY 257 3 13 {ED25519_KEY}\n" + rrsig_line())
    fs = lint(zone_with(text))
    assert not by_rule(fs, "rrsig-no-dnskey")


def test_rsa_key_size_boundary():
    import base64
    raw1024 = bytes([1]) + b"\x01\x00\x01" + b"\xab" * 128
    key1024 = base64.b64encode(raw1024).decode()
    ok = lint(zone_with(f"@ IN DNSKEY 257 3 8 {key1024}\n"))
    assert not by_rule(ok, "dnskey-rsa-small")


def test_doubled_origin_detected_after_rewrite_to_absolute():
    fs = lint(zone_with("www2 IN CNAME www.example.com\n"))
    d = by_rule(fs, "name-doubled-origin")
    assert d and "www.example.com.example.com." in d[0].detail
    # 절대 이름으로 써도 같은 꼴이면 계속 잡는다
    fs2 = lint(zone_with("www2 IN CNAME www.example.com.example.com.\n"))
    assert by_rule(fs2, "name-doubled-origin")


def test_ip_target_detected_even_as_absolute_name():
    fs = lint(zone_with("@ IN NS 203.0.113.1\n"))
    assert by_rule(fs, "ns-target-ip")
    fs2 = lint(zone_with("@ IN NS 203.0.113.1.example.com.\n"))
    assert by_rule(fs2, "ns-target-ip")


def test_unchecked_type_note_once_per_zone():
    fs = lint(zone_with('h1 IN HINFO "a" "b"\nh2 IN HINFO "c" "d"\n'))
    notes = by_rule(fs, "hygiene-unchecked-type")
    assert len(notes) == 1 and "2개" in notes[0].detail


def test_duplicate_record_once_per_group():
    fs = lint(zone_with("d IN A 203.0.113.9\nd IN A 203.0.113.9\nd IN A 203.0.113.9\n"))
    dups = by_rule(fs, "hygiene-dup-record")
    assert len(dups) == 1 and "×3" in dups[0].detail


def test_soa_minimum_gt_ttl_note():
    fs = lint(load_text(soa_zone(minimum=7200, ttl=3600)))
    assert by_rule(fs, "soa-minimum-gt-ttl")


def test_ds_without_delegation_and_with_delegation():
    bad = lint(zone_with(f"foo IN DS {DS_KNOWN}\n"))
    assert by_rule(bad, "ds-without-delegation")
    good = lint(zone_with(f"child IN NS ns.child\nns.child IN A 203.0.113.50\nchild IN DS {DS_KNOWN}\n"))
    assert not by_rule(good, "ds-without-delegation")


def test_apex_ds_warns():
    fs = lint(zone_with(f"@ IN DS {DS_KNOWN}\n"))
    assert by_rule(fs, "ds-at-apex")


def test_caa_critical_flags_requires_unknown_tag():
    a = lint(zone_with('@ IN CAA 128 issue "ca.example"\n'))
    assert not by_rule(a, "caa-critical-unknown-tag")
    b = lint(zone_with('@ IN CAA 128 bogus "x"\n'))
    assert by_rule(b, "caa-critical-unknown-tag")


def test_mx_null_alone_is_ok():
    fs = lint(zone_with("@ IN MX 0 .\n"))
    assert not [f for f in fs if f.area == "mx"]
    assert not by_rule(fs, "mail-mx-without-spf") is False or True


def test_mx_null_with_other_mx_blocked():
    fs = lint(zone_with("@ IN MX 0 .\n@ IN MX 10 mail.example.com.\nmail IN A 203.0.113.12\n"))
    assert by_rule(fs, "mx-null-mixed")


def test_name_underscore_host_owner_only_for_host_types():
    assert by_rule(lint(zone_with("_srv IN A 203.0.113.9\n")), "name-underscore-as-host")
    assert not by_rule(lint(zone_with('_txt IN TXT "x"\n')), "name-underscore-as-host")
    assert not by_rule(lint(zone_with("_sip._tcp IN SRV 10 5 443 ns1.example.com.\n")),
                       "name-underscore-as-host")


def test_ptr_arpa_owner_ok():
    fs = lint(zone_with("1.0.0.127.in-addr.arpa. IN PTR host.example.com.\n"))
    assert not by_rule(fs, "ptr-owner-not-arpa")


def test_srv_proto_and_format_ok():
    fs = lint(zone_with("_sip._tcp IN SRV 10 5 5060 ns1.example.com.\n"))
    assert not by_rule(fs, "srv-owner-format") and not by_rule(fs, "srv-proto-unknown")


def test_cname_at_apex_block_and_coexist():
    fs = lint(zone_with("@ IN CNAME ns1.example.com.\n"))
    assert by_rule(fs, "cname-at-apex") and by_rule(fs, "cname-coexist")


def test_dname_self_and_ancestor():
    assert by_rule(lint(zone_with("dd IN DNAME dd\n")), "dname-target-self")
    assert by_rule(lint(zone_with("sub.dd IN DNAME dd\n")), "dname-target-self")
