"""SPF — 문법, 조회 예산, IP 판정."""

from __future__ import annotations

import pytest

from conftest import rules_in, zone
from send_guard import spf as S


def test_parse_basic_terms():
    parsed = S.parse("v=spf1 ip4:203.0.113.0/24 include:_spf.example.com -all")
    assert [term.mechanism for term in parsed.terms] == ["ip4", "include", "all"]
    assert parsed.terms[0].cidr == 24
    assert parsed.all_term.action == "fail"
    assert parsed.terms[1].value == "_spf.example.com"


@pytest.mark.parametrize("token,action", [("+all", "pass"), ("-all", "fail"), ("~all", "softfail"),
                                          ("?all", "neutral")])
def test_qualifiers(token, action):
    assert S.parse(f"v=spf1 {token}").all_term.action == action


def test_qualifier_defaults_to_pass():
    parsed = S.parse("v=spf1 include:a.example")
    assert parsed.terms[0].qualifier == "+" and parsed.terms[0].action == "pass"


def test_mechanism_domain_and_dual_cidr():
    parsed = S.parse("v=spf1 a:www.example.com/24//64 mx/24 ptr:example.com")
    a, mx, ptr = parsed.terms
    assert a.value == "www.example.com" and a.cidr == 24
    assert mx.cidr == 24 and mx.value == ""
    assert ptr.value == "example.com"


def test_ip_terms_accept_address_and_cidr():
    parsed = S.parse("v=spf1 ip4:192.0.2.1 ip6:2001:db8::1/64 -all")
    assert parsed.terms[0].cidr == 32 and parsed.terms[0].value == "192.0.2.1"
    assert parsed.terms[1].cidr == 64


@pytest.mark.parametrize("record,needle", [
    ("v=spf1 ip4:1.2.3.256 -all", "IP 가 아니다"),
    ("v=spf1 ip4:1.2.3.4/33 -all", "범위 밖"),
    ("v=spf1 ip6:1.2.3.4 -all", "다른 버전"),
    ("v=spf1 include: -all", "도메인이 없다"),
    ("v=spf1 all:example.com", "값이 붙었다"),
    ("v=spf1 frobnicate:x -all", "모르는 메커니즘"),
    ("v=spf1 a:example.com/40", "범위 밖"),
])
def test_syntax_errors(record, needle):
    parsed = S.parse(record)
    assert any(needle in error for error in parsed.errors), parsed.errors


def test_bad_version_raises():
    with pytest.raises(S.SpfError):
        S.parse("v=spf2 ip4:1.2.3.4 -all")
    with pytest.raises(S.SpfError):
        S.parse("   ")


def test_duplicate_term_and_redirect_conflict():
    duplicate = S.parse("v=spf1 ip4:1.2.3.4 ip4:1.2.3.4 -all")
    assert any("중복" in error for error in duplicate.errors)
    conflict = S.parse("v=spf1 redirect=_spf.example.com ~all")
    assert any("redirect" in error for error in conflict.errors)
    assert conflict.modifiers["redirect"] == "_spf.example.com"


def test_unknown_modifier_kept():
    parsed = S.parse("v=spf1 ip4:1.2.3.4 exp=explain.example.com x-mod=1 -all")
    assert parsed.modifiers["exp"] == "explain.example.com"
    assert parsed.unknown_modifiers == ["x-mod=1"]


def test_budget_counts_include_chain():
    resolver = zone({
        "a.example": {"TXT": ["v=spf1 include:b.example include:c.example -all"]},
        "b.example": {"TXT": ["v=spf1 ip4:1.2.3.4 -all"]},
        "c.example": {"TXT": ["v=spf1 include:d.example -all"]},
        "d.example": {"TXT": ["v=spf1 ip4:5.6.7.8 -all"]},
    })
    budget = S.walk(S.parse(resolver.spf_records("a.example")[0]), "a.example", resolver)
    assert budget.lookups == 3  # include 2 + 중첩 include 1
    lines = budget.node_lines()
    assert "include:b.example (0회)" in lines and "include:c.example (1회)" in lines


def test_budget_over_ten():
    records = {"example.com": {"TXT": ["v=spf1 " + " ".join(
        f"include:s{i}.example.com" for i in range(11)) + " -all"]}}
    for index in range(11):
        records[f"s{index}.example.com"] = {"TXT": ["v=spf1 ip4:1.2.3.4 -all"]}
    budget = S.walk(S.parse(records["example.com"]["TXT"][0]), "example.com", zone(records))
    assert budget.lookups == 11 and budget.over


def test_budget_void_and_missing():
    resolver = zone({
        "example.com": {"TXT": ["v=spf1 a:none1.example a:none2.example a:none3.example "
                                "include:gone.example -all"]},
    })
    budget = S.walk(S.parse(resolver.spf_records("example.com")[0]), "example.com", resolver)
    assert budget.voids == 3 and budget.void_over
    assert budget.missing == ["gone.example"]


def test_budget_loop_detected():
    resolver = zone({
        "a.example": {"TXT": ["v=spf1 include:b.example -all"]},
        "b.example": {"TXT": ["v=spf1 include:a.example -all"]},
    })
    report = S.audit("a.example", resolver)
    assert "spf-include-loop" in rules_in(report)
    assert report.facts["loops"]


def test_evaluate_ip4_pass_and_fail():
    resolver = zone({
        "example.com": {"TXT": ["v=spf1 ip4:203.0.113.0/24 -all"]},
    })
    parsed = S.parse(resolver.spf_records("example.com")[0])
    inside = S.evaluate(parsed, "203.0.113.7", sender="", helo="", resolver=resolver,
                        domain="example.com")
    outside = S.evaluate(parsed, "198.51.100.7", sender="", helo="", resolver=resolver,
                         domain="example.com")
    assert inside.result == "pass"
    assert outside.result == "fail"


def test_evaluate_softfail_and_neutral():
    resolver = zone({"example.com": {"TXT": ["v=spf1 ip4:203.0.113.1 ~all"]}})
    parsed = S.parse(resolver.spf_records("example.com")[0])
    assert S.evaluate(parsed, "198.51.100.1", sender="", helo="", resolver=resolver,
                      domain="example.com").result == "softfail"
    neutral = S.parse("v=spf1 ip4:203.0.113.1 ?all")
    assert S.evaluate(neutral, "198.51.100.1", sender="", helo="", resolver=resolver,
                      domain="example.com").result == "neutral"


def test_evaluate_none_without_all():
    parsed = S.parse("v=spf1 ip4:203.0.113.1")
    result = S.evaluate(parsed, "198.51.100.1", sender="", helo="", resolver=zone({}),
                        domain="example.com")
    assert result.result == "none"


def test_evaluate_include_and_a_and_mx():
    resolver = zone({
        "example.com": {"TXT": ["v=spf1 include:_spf.example.com -all"] , "A": ["192.0.2.5"]},
        "_spf.example.com": {"TXT": ["v=spf1 ip4:203.0.113.9 -all"]},
        "byshop.example": {"TXT": ["v=spf1 a mx -all"], "A": ["192.0.2.5"],
                          "MX": ["10 mx.byshop.example"]},
        "mx.byshop.example": {"A": ["198.51.100.30"]},
    })
    included = S.parse(resolver.spf_records("example.com")[0])
    result = S.evaluate(included, "203.0.113.9", sender="", helo="", resolver=resolver,
                        domain="example.com")
    assert result.result == "pass" and result.path == ["_spf.example.com"]
    by_a = S.parse(resolver.spf_records("byshop.example")[0])
    assert S.evaluate(by_a, "192.0.2.5", sender="", helo="", resolver=resolver,
                      domain="byshop.example").result == "pass"
    by_mx = S.evaluate(by_a, "198.51.100.30", sender="", helo="", resolver=resolver,
                       domain="byshop.example")
    assert by_mx.result == "pass" and by_mx.term == "mx"


def test_evaluate_redirect():
    resolver = zone({
        "example.com": {"TXT": ["v=spf1 ip4:203.0.113.1 redirect=_spf.example.com"]},
        "_spf.example.com": {"TXT": ["v=spf1 ip4:198.51.100.5 -all"]},
    })
    parsed = S.parse(resolver.spf_records("example.com")[0])
    result = S.evaluate(parsed, "198.51.100.5", sender="", helo="", resolver=resolver,
                        domain="example.com")
    assert result.result == "pass" and result.term == "redirect=_spf.example.com"


def test_evaluate_bad_ip_is_permerror():
    result = S.evaluate(S.parse("v=spf1 -all"), "not-an-ip", sender="", helo="",
                        resolver=zone({}), domain="example.com")
    assert result.result == "permerror"


def test_audit_missing():
    report = S.audit("example.com", zone({"example.com": {"TXT": ["hello"]}}))
    assert rules_in(report) == ["spf-missing"]


def test_audit_multiple_records():
    report = S.audit("example.com", zone({
        "example.com": {"TXT": ["v=spf1 -all", "v=spf1 ip4:1.2.3.4 ~all"]}}))
    assert "spf-multiple" in rules_in(report)


@pytest.mark.parametrize("record,rule", [
    ("v=spf1 ip4:1.2.3.4 ~all", "spf-all-softfail"),
    ("v=spf1 ip4:1.2.3.4 ?all", "spf-all-neutral"),
    ("v=spf1 ip4:1.2.3.4", "spf-all-missing"),
    ("v=spf1 ptr -all", "spf-ptr"),
    ("v=spf1 exists:%{i}.example.com -all", "spf-macro"),
    ("v=spf1 ip4:1.2.3.4 x-foo=1 -all", "spf-unknown-modifier"),
    ("v=spf1 ip4:1.2.3.4 redirect=_spf.example.com -all", "spf-redirect-ignored"),
    ("v=spf1 ip4:1.2.3.4 ip4:1.2.3.4 -all", "spf-dup-term"),
])
def test_audit_rules(record, rule):
    report = S.audit("example.com", zone({
        "example.com": {"TXT": [record]},
        "_spf.example.com": {"TXT": ["v=spf1 -all"]},
    }))
    assert rule in rules_in(report)


def test_audit_clean_record_has_no_blocks():
    report = S.audit("example.com", zone({
        "example.com": {"TXT": ["v=spf1 ip4:203.0.113.0/24 -all"]}}))
    assert report.findings == []
    assert report.facts["lookups"] == 0


def test_audit_long_record():
    record = "v=spf1 " + " ".join(f"ip4:203.0.{index}.0/24" for index in range(30)) + " -all"
    report = S.audit("example.com", zone({"example.com": {"TXT": [record]}}))
    assert "spf-record-long" in rules_in(report)
    assert report.facts["octets"] > S.MAX_OCTETS


def test_audit_sender_ip():
    resolver = zone({"example.com": {"TXT": ["v=spf1 ip4:203.0.113.0/24 -all"]}})
    good = S.audit("example.com", resolver, sender_ip="203.0.113.5")
    bad = S.audit("example.com", resolver, sender_ip="198.51.100.5")
    assert good.facts["eval"]["result"] == "pass"
    assert "spf-sender-fail" not in rules_in(good)
    assert "spf-sender-fail" in rules_in(bad)


def test_summary_text():
    report = S.audit("example.com", zone({
        "example.com": {"TXT": ["v=spf1 include:_spf.example.com -all"]},
        "_spf.example.com": {"TXT": ["v=spf1 ip4:1.2.3.4 -all"]},
    }))
    assert S.summary(report).startswith("조회 1/10")
