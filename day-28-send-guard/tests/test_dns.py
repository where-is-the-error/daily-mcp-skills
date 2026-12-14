"""DNS 읽기 — 저장된 레코드, CNAME 추적, TXT 합치기."""

from __future__ import annotations

import pytest

from conftest import zone
from send_guard import dns as DNS


def test_normalize():
    assert DNS.normalize("Example.COM.") == "example.com"
    assert DNS.normalize(".") == "."
    assert DNS.normalize("") == "."


@pytest.mark.parametrize("data,expected", [
    ('"v=spf1 -all"', "v=spf1 -all"),
    ('"v=spf1 " "include:a" " -all"', "v=spf1 include:a -all"),
    ('"a\\"b"', 'a"b'),
    ("plain", "plain"),
])
def test_split_txt(data, expected):
    assert DNS.split_txt(data) == expected


def test_fixture_reads_records():
    resolver = zone({
        "example.com": {"TXT": ["v=spf1 -all", "hello"], "A": ["192.0.2.1"],
                        "MX": ["20 mx2.example.com", "10 mx1.example.com"]},
    })
    assert resolver.txt("example.com") == ["v=spf1 -all", "hello"]
    assert resolver.spf_records("example.com") == ["v=spf1 -all"]
    assert [host.preference for host in resolver.mx("example.com")] == [10, 20]
    assert resolver.a("example.com") == ["192.0.2.1"]


def test_fixture_follows_cname():
    resolver = zone({
        "www.example.com": {"CNAME": "target.example.net"},
        "target.example.net": {"A": ["192.0.2.9"]},
    })
    assert resolver.a("www.example.com") == ["192.0.2.9"]
    assert resolver.cname("www.example.com") == "target.example.net"
    assert resolver.addresses("www.example.com") == ["192.0.2.9"]


def test_missing_name_is_empty_not_error():
    resolver = zone({})
    assert resolver.txt("nothing.example") == []
    assert resolver.mx("nothing.example") == []
    assert resolver.cname("nothing.example") is None
    assert not resolver.has_any("nothing.example")


def test_queries_are_cached():
    resolver = zone({"example.com": {"TXT": ["x"]}})
    resolver.txt("example.com")
    resolver.txt("example.com")
    assert resolver.queries == 1


def test_summary_shape():
    resolver = zone({"example.com": {"TXT": ["x"]}})
    resolver.txt("example.com")
    summary = resolver.summary()
    assert summary["kind"] == "fixture" and summary["queries"] == 1


def test_load_records_split(tmp_path):
    import json

    path = tmp_path / "domain.json"
    path.write_text(json.dumps({"domain": "example.com", "fetched_at": "now",
                                "records": {"example.com": {"TXT": ["x"]}}}),
                    encoding="utf-8")
    records, meta = DNS.load_records(str(path))
    assert records["example.com"]["TXT"] == ["x"]
    assert meta == {"domain": "example.com", "fetched_at": "now"}


def test_make_resolver_requires_path():
    with pytest.raises(ValueError):
        DNS.make_resolver("fixture")


def test_flatten():
    assert DNS.flatten([("A.example.", ["1"]), ("a.example", ["2"])]) == {"a.example": ["1", "2"]}


def test_live_resolver_url_and_kind():
    resolver = DNS.LiveResolver()
    assert resolver.kind == "live" and resolver.url.startswith("https://")
