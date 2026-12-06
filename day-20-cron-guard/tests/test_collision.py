"""겹침 — 같은 분에 몰리는가, 실행 시간이 겹치는가."""

from __future__ import annotations

from datetime import datetime, timezone

from cron_guard import collision as collisionmod
from conftest import tab

START = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)


def report(text: str, days: int = 30):
    return collisionmod.analyse(tab(text).scheduled(), START, days=days)


class TestSameMinute:
    def test_three_jobs_at_three(self):
        result = report("""
0 3 * * * /bin/a
0 3 * * * /bin/b
0 3 * * * /bin/c
""")
        assert result.cluster_count == 30
        cluster = result.crowded_minutes[0]
        assert len(cluster.entries) == 3

    def test_two_jobs_pair_up(self):
        result = report("""
0 3 * * * /bin/a
0 3 * * * /bin/b
""")
        assert result.cluster_count == 30
        assert all(len(cluster.entries) == 2 for cluster in result.crowded_minutes)

    def test_different_minutes_do_not_collide(self):
        result = report("""
0 3 * * * /bin/a
5 3 * * * /bin/b
""")
        assert result.cluster_count == 0

    def test_total_runs(self):
        result = report("0 3 * * * /bin/a\n")
        assert list(result.total_runs.values()) == [30]

    def test_invalid_jobs_are_skipped(self):
        result = report("60 3 * * * /bin/a\n0 3 * * * /bin/b\n")
        assert list(result.total_runs.values()) == [30]


class TestOverlap:
    def test_self_overlap(self):
        result = report("""# duration: 20m
*/5 * * * * /bin/slow
""")
        assert result.self_overlaps
        label, duration, gap = result.self_overlaps[0]
        assert duration == 20 and gap == 5
        assert result.max_concurrency == 4

    def test_no_self_overlap_when_short(self):
        result = report("""# duration: 2m
*/5 * * * * /bin/quick
""")
        assert result.self_overlaps == []
        assert result.max_concurrency == 1

    def test_pair_overlap(self):
        result = report("""# duration: 30m
0 3 * * * /bin/a
# duration: 10m
10 3 * * * /bin/b
""")
        assert result.pair_overlaps
        assert result.pair_overlaps[0][2] >= 1

    def test_unmeasured_counted(self):
        result = report("""0 3 * * * /bin/a
# duration: 5m
0 4 * * * /bin/b
""")
        assert result.unmeasured_entries == 1
        assert result.measured_entries == 1

    def test_concurrency_at(self):
        entries = tab("""# duration: 60m
0 3 * * * /bin/a
""").scheduled()
        moment = datetime(2026, 12, 1, 18, 30, tzinfo=timezone.utc)  # 03:30 KST
        assert [entry.command for entry in collisionmod.concurrency_at(entries, moment)] == ["/bin/a"]
        later = datetime(2026, 12, 1, 20, 0, tzinfo=timezone.utc)    # 05:00 KST
        assert collisionmod.concurrency_at(entries, later) == []
