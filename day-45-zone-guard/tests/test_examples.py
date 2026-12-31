from zone_guard.audit import audit_zone, compare_audits
from zone_guard.fix import write_fixed
from zone_guard.rule_defs import BLOCK, HOLD, NOTE, WARN
from zone_guard.zone import load_file

from helpers import EXAMPLES

BEFORE = EXAMPLES / "before" / "example.com.zone"
AFTER = EXAMPLES / "after" / "example.com.zone"


def test_before_example_numbers():
    res = audit_zone(load_file(BEFORE))
    assert res.score == 0 and res.verdict == "hold" and res.exit_code() == 2
    assert res.counts == {BLOCK: 22, WARN: 38, NOTE: 6, HOLD: 0}
    assert res.stats["records"] == 57 and res.stats["owners"] == 28
    assert len(res.findings) == 66
    assert len({f.rule for f in res.findings}) == 55


def test_before_example_covers_areas():
    res = audit_zone(load_file(BEFORE))
    areas = {f.area for f in res.findings}
    for area in ("addr", "cname", "dnssec", "txt", "caa", "name", "soa", "ttl", "mx", "ns",
                 "hygiene", "srv", "deleg", "ptr"):
        assert area in areas, area


def test_after_example_is_clean():
    res = audit_zone(load_file(AFTER))
    assert res.findings == []
    assert res.score == 100 and res.verdict == "pass" and res.exit_code() == 0
    assert res.stats["records"] == 14


def test_compare_before_after_resolves_everything():
    b = audit_zone(load_file(BEFORE))
    a = audit_zone(load_file(AFTER))
    cmp = compare_audits(b, a)
    assert len(cmp.resolved_rules) == 55 and cmp.resolved_findings == 66
    assert cmp.new_rules == [] and cmp.remaining_rules == []


def test_fix_on_before_is_honest(tmp_path):
    zone = load_file(BEFORE)
    before = audit_zone(zone)
    info = write_fixed(zone, tmp_path / "fixed.zone")
    after = audit_zone(load_file(tmp_path / "fixed.zone"))
    assert info["actions"] == 7 and info["records_out"] == 54
    assert after.counts[BLOCK] == before.counts[BLOCK]   # 막음은 사람 몫으로 남는다
    assert after.counts[WARN] == before.counts[WARN] - 4
    assert after.counts[NOTE] == before.counts[NOTE] - 4
    assert after.score == 0
