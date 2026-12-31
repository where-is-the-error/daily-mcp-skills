from zone_guard.diff import diff_zones
from zone_guard.zone import load_text

BASE = """$ORIGIN example.com.
$TTL 3600
@ IN SOA ns1.example.com. hostmaster.example.com. ( {serial} 7200 900 1209600 600 )
@ IN NS ns1.example.com.
ns1 IN A 203.0.113.10
www IN A 203.0.113.20
"""


def zone(serial=2026123001, extra=""):
    return load_text(BASE.format(serial=serial) + extra)


def test_diff_detects_added_removed_ttl_serial():
    a = zone()
    b = zone(serial=2026123002, extra="mail IN A 203.0.113.30\n")
    b.records[3].ttl = 300   # www TTL 변경
    d = diff_zones(a, b)
    assert ("mail.example.com.", "A", "203.0.113.30") in d.added
    # serial 이 바뀌면 SOA RDATA 도 바뀐 것이라 삭제+추가로 보인다 (serial 은 따로도 적는다)
    assert len(d.removed) == 1 and d.removed[0][1] == "SOA"
    assert d.serial_before == 2026123001 and d.serial_after == 2026123002
    assert len(d.ttl_changed) == 1 and d.ttl_changed[0]["to"] == 300
    assert "추가 2" in d.summary_line() and "삭제 1" in d.summary_line()
    assert "SOA serial 2026123001 → 2026123002" in d.summary_line()


def test_diff_removed():
    a = zone(extra="old IN A 203.0.113.99\n")
    b = zone()
    d = diff_zones(a, b)
    assert ("old.example.com.", "A", "203.0.113.99") in d.removed
    assert d.added == []
