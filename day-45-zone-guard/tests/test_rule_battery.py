"""규칙 배터리 — 규칙 176종마다 1:1로 걸리는 최소 입력 하나.

BASE 는 깨끗한 존이어야 하고(헤더 테스트), 각 케이스는 BASE 뒤에 붙이거나(FULL 은 통째로)
그 규칙 하나(이상)를 걸리게 한다. 규칙 정의와 케이스가 1:1 인지도 확인한다.
"""

from __future__ import annotations

import pytest

from helpers import (DS_DIGEST, DS_KNOWN, ED25519_KEY, RRSIG_B64, NOW, rules_of,
                     rrsig_line, small_rsa_key, soa_zone, zone_with)
from zone_guard.lint import lint_zone
from zone_guard.rule_defs import RULES
from zone_guard.zone import load_text

# --------------------------------------------------------------------------- BASE + 덧붙임


def _spf(n: int) -> str:
    terms = " ".join(f"include:x{i}.example.net" for i in range(n))
    return f'@ IN TXT "v=spf1 {terms} -all"\n'


def _key_line(owner: str = "@", flags: int = 257, proto: int = 3, alg: str = "13",
              key: str = ED25519_KEY) -> str:
    return f"{owner} IN DNSKEY {flags} {proto} {alg} {key}\n"


def _deleg(child: str = "child", ns: str = "ns.child", glue: bool = True, extra: str = "") -> str:
    lines = f"{child} IN NS {ns}\n"
    if glue:
        lines += f"{ns} IN A 203.0.113.50\n"
    return lines + extra


def _ds(owner: str, body: str = DS_KNOWN) -> str:
    return f"{owner} IN DS {body}\n"


CASES: list[tuple[str, str]] = [
    # ---- file
    ("file-include-hold", "$INCLUDE other.zone\n"),
    ("file-generate-hold", "$GENERATE 1-3 host$ A 203.0.113.$\n"),
    ("file-origin-not-absolute", "$ORIGIN sub\n"),
    ("file-origin-invalid", "$ORIGIN a..b.\n"),
    ("file-origin-arg-count", "$ORIGIN\n"),
    ("file-ttl-arg-count", "$TTL\n"),
    ("file-ttl-invalid", "$TTL abc\n"),
    ("file-directive-unknown", "$FOO bar\n"),
    ("file-ttl-redefined", "$TTL 7200\n"),
    ("file-origin-redefined", "$ORIGIN sub.example.com.\n"),
    # ---- syntax
    ("syntax-unterminated-quote", 'bad IN TXT "unterminated\n'),
    ("syntax-paren-unbalanced", 'bad IN TXT ( "a" "b"\n'),
    ("syntax-paren-nested", 'bad IN TXT ( ( "a" ) )\n'),
    ("syntax-stray-close-paren", 'bad IN TXT "a" )\n'),
    ("syntax-owner-name-invalid", '"" IN A 203.0.113.9\n'),
    ("syntax-type-unknown", "x IN NOPE 1\n"),
    ("syntax-type-case", "x IN a 203.0.113.9\n"),
    ("syntax-class-unknown", "x NONE A 203.0.113.9\n"),
    ("syntax-class-case", "x in A 203.0.113.9\n"),
    ("syntax-rdata-missing", "x IN A\n"),
    ("syntax-rdata-arity", "x IN A 203.0.113.9 203.0.113.8\n"),
    ("syntax-number-invalid", "_s._tcp IN SRV 70000 0 443 ns1.example.com.\n"),
    ("syntax-ttl-token", "x 3600x IN A 203.0.113.9\n"),
    # ---- name
    ("name-label-too-long", f"{'a' * 64} IN A 203.0.113.9\n"),
    ("name-too-long", ".".join(["a" * 60] * 5) + " IN A 203.0.113.9\n"),
    ("name-label-illegal-char", "bad$name IN A 203.0.113.9\n"),
    ("name-label-hyphen-edge", "-bad IN A 203.0.113.9\n"),
    ("name-uppercase", "WWW IN A 203.0.113.9\n"),
    ("name-empty-label", "a..b IN A 203.0.113.9\n"),
    ("name-wildcard-not-leftmost", "x.* IN A 203.0.113.9\n"),
    ("name-doubled-origin", "www2 IN CNAME www.example.com\n"),
    ("name-out-of-zone", "other.org. IN A 203.0.113.9\n"),
    ("name-underscore-as-host", "under_score IN A 203.0.113.9\n"),
    # ---- ttl
    ("ttl-rrset-mixed", "mxr 100 IN A 203.0.113.9\nmxr 200 IN A 203.0.113.8\n"),
    ("ttl-zero", "z 0 IN A 203.0.113.9\n"),
    ("ttl-too-low", "z 5 IN A 203.0.113.9\n"),
    ("ttl-too-high", "z 700000 IN A 203.0.113.9\n"),
    ("ttl-unit-format", "z 1h IN A 203.0.113.9\n"),
    ("ttl-overflow", "z 3000000000 IN A 203.0.113.9\n"),
    # ---- soa (extra 가 BASE 를 못 바꾸는 것은 FULL 로)
    ("soa-multiple", "sub IN SOA ns1.example.com. hostmaster.example.com. 2026123001 7200 900 1209600 600\n"),
    ("soa-mname-root", ""),  # FULL 로 대체
    ("soa-serial-zero", ""),
    ("soa-refresh-lt-retry", ""),
    ("soa-expire-le-retry", ""),
    ("soa-refresh-range", ""),
    ("soa-retry-range", ""),
    ("soa-expire-range", ""),
    ("soa-minimum-zero", ""),
    ("soa-minimum-gt-ttl", ""),
    # ---- ns
    ("ns-target-root", "@ IN NS .\n"),
    ("ns-target-ip", "@ IN NS 203.0.113.9\n"),
    ("ns-target-cname", "@ IN NS cname-ns.example.com.\ncname-ns IN CNAME ns1.example.com.\n"),
    ("ns-target-dangling", "@ IN NS ghost.example.com.\n"),
    # ---- deleg
    ("deleg-ns-single", "child IN NS ns.child\nns.child IN A 203.0.113.50\n"),
    ("deleg-glue-missing", "child IN NS ns.child\n"),
    ("deleg-glue-unused", "child IN NS ns.child\nns.child IN A 203.0.113.50\nother.child IN A 203.0.113.51\n"),
    ("deleg-occluded-data", "child IN NS ns.child\nns.child IN A 203.0.113.50\nchild IN TXT \"x\"\n"),
    ("deleg-nested-cut", "child IN NS ns.child\nns.child IN A 203.0.113.50\ndeep.child IN NS ns.deep.child\n"),
    # ---- cname
    ("cname-at-apex", "@ IN CNAME ns1.example.com.\n"),
    ("cname-coexist", "www IN CNAME ns1.example.com.\nwww IN A 203.0.113.9\n"),
    ("cname-multiple", "m IN CNAME ns1.example.com.\nm IN CNAME ns2.example.com.\n"),
    ("cname-self", "self IN CNAME self\n"),
    ("cname-loop", "loop1 IN CNAME loop2\nloop2 IN CNAME loop1\n"),
    ("cname-chain-long", "c1 IN CNAME c2\nc2 IN CNAME c3\nc3 IN CNAME c4\nc4 IN CNAME ns1.example.com.\n"),
    ("cname-dangling", "d IN CNAME nothere\n"),
    ("cname-target-cname", "a1 IN CNAME b1\nb1 IN CNAME ns1.example.com.\n"),
    ("cname-target-root", "x IN CNAME .\n"),
    ("cname-target-ip", "x IN CNAME 203.0.113.9\n"),
    ("dname-at-apex", "@ IN DNAME other.example.\n"),
    ("dname-cname-coexist", "d IN DNAME other.example.\nd IN CNAME ns1.example.com.\n"),
    ("dname-target-self", "dd IN DNAME dd\n"),
    # ---- addr
    ("addr-ipv4-invalid", "x IN A 300.1.1.1\n"),
    ("addr-ipv4-leading-zero", "x IN A 010.0.0.1\n"),
    ("addr-ipv6-invalid", "x IN AAAA 2001:zz::1\n"),
    ("addr-family-mismatch", "x IN A 2001:db8::1\n"),
    ("addr-ipv6-mapped", "x IN AAAA ::ffff:203.0.113.9\n"),
    ("addr-private", "x IN A 192.168.1.5\n"),
    ("addr-loopback", "x IN A 127.0.0.1\n"),
    ("addr-linklocal", "x IN A 169.254.10.1\n"),
    ("addr-cgnat", "x IN A 100.64.10.1\n"),
    ("addr-unspecified", "x IN A 0.0.0.0\n"),
    ("addr-multicast", "x IN A 224.0.0.1\n"),
    ("addr-broadcast", "x IN A 255.255.255.255\n"),
    ("addr-ipv6-noncanonical", "x IN AAAA 2001:0DB8::1\n"),
    # ---- mx
    ("mx-null-pref", "@ IN MX 10 .\n"),
    ("mx-null-mixed", "@ IN MX 0 .\n@ IN MX 10 mail.example.com.\n"),
    ("mx-exchange-cname", "@ IN MX 10 c.example.com.\nc IN CNAME ns1.example.com.\n"),
    ("mx-exchange-ip", "@ IN MX 10 203.0.113.9\n"),
    ("mx-exchange-dangling", "@ IN MX 10 ghost.example.com.\n"),
    # ---- txt / mail
    ("txt-string-too-long", f't IN TXT "{"a" * 256}"\n'),
    ("txt-empty-string", 't IN TXT ""\n'),
    ("mail-spf-multiple", '@ IN TXT "v=spf1 -all"\n@ IN TXT "v=spf1 -all"\n'),
    ("mail-spf-not-apex", 'sub IN TXT "v=spf1 -all"\n'),
    ("mail-spf-type-deprecated", '@ IN SPF "v=spf1 -all"\n'),
    ("mail-spf-version-invalid", '@ IN TXT "v=spf1x -all"\n'),
    ("mail-spf-all-missing", '@ IN TXT "v=spf1 ip4:203.0.113.0/24"\n'),
    ("mail-spf-all-plus", '@ IN TXT "v=spf1 +all"\n'),
    ("mail-spf-lookups-over-10", _spf(11)),
    ("mail-spf-mechanism-unknown", '@ IN TXT "v=spf1 bogus:x -all"\n'),
    ("mail-spf-modifier-duplicate", '@ IN TXT "v=spf1 redirect=a.example redirect=b.example"\n'),
    ("mail-spf-ptr-deprecated", '@ IN TXT "v=spf1 ptr -all"\n'),
    ("mail-mx-without-spf", "@ IN MX 10 mail.example.com.\nmail IN A 203.0.113.12\n"),
    ("mail-mx-without-dmarc", '@ IN MX 10 mail.example.com.\nmail IN A 203.0.113.12\n@ IN TXT "v=spf1 mx -all"\n'),
    ("mail-dmarc-cname", "_dmarc IN CNAME ns1.example.com.\n"),
    ("mail-dmarc-multiple", '_dmarc IN TXT "v=DMARC1; p=none"\n_dmarc IN TXT "v=DMARC1; p=reject"\n'),
    ("mail-dmarc-version-invalid", '_dmarc IN TXT "v=DMARC2; p=none"\n'),
    ("mail-dmarc-policy-invalid", '_dmarc IN TXT "v=DMARC1; p=maybe"\n'),
    ("mail-dmarc-pct-invalid", '_dmarc IN TXT "v=DMARC1; p=none; pct=101"\n'),
    ("mail-dmarc-rua-invalid", '_dmarc IN TXT "v=DMARC1; p=none; rua=dmarc@example.com"\n'),
    # ---- caa
    ("caa-flags-invalid", '@ IN CAA 3 issue "ca.example"\n'),
    ("caa-tag-unknown", '@ IN CAA 0 bogus "x"\n'),
    ("caa-tag-case", '@ IN CAA 0 ISSUE "ca.example"\n'),
    ("caa-value-empty", '@ IN CAA 0 issue ""\n'),
    ("caa-nonapex", 'sub IN CAA 0 issue "ca.example"\n'),
    ("caa-iodef-scheme", '@ IN CAA 0 iodef "security@example.com"\n'),
    ("caa-critical-unknown-tag", '@ IN CAA 128 bogus "x"\n'),
    ("caa-value-unquoted", "@ IN CAA 0 issue letsencrypt.org\n"),
    # ---- srv
    ("srv-owner-format", "_wrong IN SRV 10 5 443 ns1.example.com.\n"),
    ("srv-proto-unknown", "_sip._xyz IN SRV 10 5 443 ns1.example.com.\n"),
    ("srv-target-cname", "_sip._tcp IN SRV 10 5 443 alias.example.com.\nalias IN CNAME ns1.example.com.\n"),
    ("srv-target-dangling", "_sip._tcp IN SRV 10 5 443 ghost.example.com.\n"),
    ("srv-at-apex", "@ IN SRV 10 5 443 ns1.example.com.\n"),
    ("srv-target-root", "_sip._tcp IN SRV 0 0 0 .\n"),
    # ---- ptr
    ("ptr-owner-not-arpa", "host IN PTR ns1.example.com.\n"),
    ("ptr-target-cname", "ptr IN PTR alias.example.com.\nalias IN CNAME ns1.example.com.\n"),
    ("ptr-target-dangling", "ptr IN PTR ghost.example.com.\n"),
    ("ptr-at-apex", "@ IN PTR ns1.example.com.\n"),
    # ---- dnssec
    ("ds-digest-type-unknown", _ds("foo", "12345 13 9 AAAA")),
    ("ds-digest-length", _ds("foo", "12345 13 2 ABCD")),
    ("ds-digest-sha1", _ds("foo", "12345 13 1 " + "ab" * 20)),
    ("ds-digest-hex", _ds("foo", "12345 13 2 " + "zz" * 32)),
    ("ds-digest-uppercase", _ds("foo", "12345 13 2 " + "AB" * 32)),
    ("ds-alg-unknown", _ds("foo", "12345 200 2 " + DS_DIGEST)),
    ("ds-at-apex", _ds("@")),
    ("ds-without-delegation", _ds("foo")),
    ("dnskey-zone-flag-missing", _key_line(flags=0)),
    ("dnskey-protocol", _key_line(proto=2)),
    ("dnskey-alg-unknown", _key_line(alg="200")),
    ("dnskey-key-base64", _key_line(key="not-base64!!")),
    ("dnskey-at-nonapex", _key_line(owner="sub")),
    ("dnskey-rsa-small", _key_line(flags=257, alg="8", key=small_rsa_key())),
    ("dnskey-revoked", _key_line(flags=385)),
    ("rrsig-time-format", rrsig_line(exp="2027-01-01")),
    ("rrsig-expired", rrsig_line(exp="20200101000000", inc="20191220000000")),
    ("rrsig-inception-future", rrsig_line(exp="20280101000000", inc="20270101000000")),
    ("rrsig-window-invalid", rrsig_line(exp="20261220000000", inc="20261230000000")),
    ("rrsig-validity-long", rrsig_line(exp="20271231000000", inc="20261001000000")),
    ("rrsig-labels", rrsig_line(labels=5)),
    ("rrsig-signer", rrsig_line(signer="other.example.")),
    ("rrsig-orig-ttl", rrsig_line(orig_ttl=100, ttl=3600)),
    ("rrsig-alg-unknown", rrsig_line(alg="200")),
    ("rrsig-sig-base64", rrsig_line(sig="!!!notb64")),
    ("rrsig-no-dnskey", rrsig_line()),
    ("nsec3param-iterations", "@ IN NSEC3PARAM 1 0 150 -\n"),
    ("nsec3param-flags", "@ IN NSEC3PARAM 1 2 0 -\n"),
    ("nsec3param-salt", "@ IN NSEC3PARAM 1 0 0 abc\n"),
    ("nsec3param-hash-alg", "@ IN NSEC3PARAM 2 0 0 -\n"),
    ("nsec3param-at-nonapex", "sub IN NSEC3PARAM 1 0 0 -\n"),
    # ---- hygiene
    ("hygiene-dup-record", "dup IN A 203.0.113.9\ndup IN A 203.0.113.9\n"),
    ("hygiene-unchecked-type", 'h IN HINFO "CPU" "OS"\n'),
]

# --------------------------------------------------------------------------- 통째로 바꾸는 케이스

FULL: dict[str, str] = {
    "file-empty": "; 주석만 있는 파일\n\n",
    "file-no-ttl-directive": (
        "$ORIGIN example.com.\n"
        "@ 3600 IN SOA ns1.example.com. hostmaster.example.com. 2026123001 7200 900 1209600 600\n"
        "@ 3600 IN NS ns1.example.com.\n@ 3600 IN NS ns2.example.com.\n"
        "ns1 3600 IN A 203.0.113.10\nns2 3600 IN A 203.0.113.11\n"),
    "file-no-origin-directive": (
        ". 3600 IN SOA a.root-servers.net. nstld.verisign-grs.com. 2026123002 1800 900 604800 86400\n"
        ". 3600 IN NS a.root-servers.net.\na.root-servers.net. 3600 IN A 198.41.0.4\n"),
    "ttl-missing-no-default": (
        "$ORIGIN example.com.\n"
        "@ IN SOA ns1.example.com. hostmaster.example.com. 2026123001 7200 900 1209600 600\n"
        "@ IN NS ns1.example.com.\n@ IN NS ns2.example.com.\n"
        "ns1 IN A 203.0.113.10\nns2 IN A 203.0.113.11\n"),
    "ttl-implicit-inherit": (
        "$ORIGIN example.com.\n"
        "@ 3600 IN SOA ns1.example.com. hostmaster.example.com. 2026123001 7200 900 1209600 600\n"
        "@ IN NS ns1.example.com.\n@ IN NS ns2.example.com.\n"
        "ns1 IN A 203.0.113.10\nns2 IN A 203.0.113.11\n"),
    "soa-missing": (
        "$ORIGIN example.com.\n$TTL 3600\n"
        "@ IN NS ns1.example.com.\n@ IN NS ns2.example.com.\n"
        "ns1 IN A 203.0.113.10\nns2 IN A 203.0.113.11\n"),
    "soa-not-first": soa_zone(extra="first IN A 203.0.113.99\n").replace(
        "@       IN SOA", "first IN A 203.0.113.98\n@       IN SOA", 1),
    "soa-not-apex": (
        "$ORIGIN sub.example.com.\n$TTL 3600\n"
        "sub.example.com. IN SOA ns1.example.com. hostmaster.example.com. 2026123001 7200 900 1209600 600\n"
        "example.com. IN NS ns1.example.com.\nexample.com. IN NS ns2.example.com.\n"
        "ns1.example.com. IN A 203.0.113.10\nns2.example.com. IN A 203.0.113.11\n"),
    "syntax-owner-missing": '  IN TXT "x"\n',
    "soa-mname-root": soa_zone(mname="."),
    "soa-mname-address-missing": soa_zone(mname="ns9.example.com."),
    "soa-mname-cname": soa_zone(mname="alias.example.com.", extra="alias IN CNAME ns1.example.com.\n"),
    "soa-rname-root": soa_zone(rname="."),
    "soa-rname-at-sign": soa_zone(rname="admin@example.com."),
    "soa-serial-zero": soa_zone(serial=0),
    "soa-serial-date-shape": soa_zone(serial=2026133001),
    "soa-refresh-lt-retry": soa_zone(refresh=3600, retry=7200),
    "soa-expire-le-retry": soa_zone(retry=900, expire=600),
    "soa-refresh-range": soa_zone(refresh=100),
    "soa-retry-range": soa_zone(retry=60),
    "soa-expire-range": soa_zone(expire=100000),
    "soa-minimum-zero": soa_zone(minimum=0),
    "soa-minimum-gt-ttl": soa_zone(minimum=7200, ttl=3600),
    "ns-apex-missing": soa_zone(ns_lines=""),
    "ns-apex-single": soa_zone(ns_lines="@       IN NS  ns1.example.com.\n"),
}

# FULL 로 옮겨진 규칙은 CASES 에서 빈 문자열로 표시돼 있다 — 여기서 지운다
PLACEHOLDER = {rule for rule, extra in CASES if extra == ""}
CASES = [(rule, extra) for rule, extra in CASES if extra != ""]


def test_every_rule_has_exactly_one_case():
    covered = {rule for rule, _ in CASES} | set(FULL)
    assert covered == set(RULES), sorted(set(RULES) - covered) or sorted(covered - set(RULES))
    # 겹쳐 적지 않았나
    assert not (set(FULL) & {r for r, _ in CASES})
    # FULL 로 간 규칙이 CASES 에 빈 문자열로 남아 있지 않나
    assert PLACEHOLDER <= set(FULL)


def test_base_zone_is_clean():
    zone = load_text(soa_zone())
    assert lint_zone(zone, now=NOW) == []


@pytest.mark.parametrize("rule_id,extra", CASES, ids=[c[0] for c in CASES])
def test_rule_triggers(rule_id, extra):
    zone = zone_with(extra)
    found = rules_of(lint_zone(zone, now=NOW))
    assert rule_id in found, f"{rule_id} 미발생 — 걸린 규칙: {sorted(found)}"


# origin 인자를 줘야만 "SOA 가 apex 가 아니다" 를 알 수 있는 규칙 (SOA owner 가 곧 apex 이므로)
FULL_ORIGIN = {"soa-not-apex": "example.com."}


@pytest.mark.parametrize("rule_id,text", sorted(FULL.items()))
def test_rule_triggers_full(rule_id, text):
    zone = load_text(text, origin=FULL_ORIGIN.get(rule_id))
    found = rules_of(lint_zone(zone, now=NOW))
    assert rule_id in found, f"{rule_id} 미발생 — 걸린 규칙: {sorted(found)}"
    if rule_id in FULL_ORIGIN:
        assert zone.apex == FULL_ORIGIN[rule_id]


def test_rule_count_is_176():
    assert len(RULES) == 176
