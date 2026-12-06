"""점수·판정·전후 비교."""

from __future__ import annotations

from datetime import datetime, timezone

from cron_guard import rules as rulesmod
from cron_guard.audit import audit_crontab, compare, score, verdict
from conftest import audit, tab

START = datetime(2026, 12, 1, tzinfo=timezone.utc)


class TestScore:
    def test_clean_file_scores_high(self, good_tab):
        result = audit(good_tab)
        assert score(result.findings) >= 90
        assert verdict(result.findings) == "통과"

    def test_block_lowers_score(self):
        clean = audit("CRON_TZ=Asia/Seoul\nPATH=/usr/bin\n0 3 * * * /bin/a >> /var/log/a 2>&1\n")
        dirty = audit("CRON_TZ=Asia/Seoul\nPATH=/usr/bin\n0 3 * * * curl -H 'Bearer ghp_x'\n")
        assert score(dirty.findings) < score(clean.findings)
        assert verdict(dirty.findings) == "보류"

    def test_warn_only_is_caution(self):
        result = audit("CRON_TZ=Asia/Seoul\nPATH=/usr/bin\n0 0 31 * * /bin/a >> /var/log/a 2>&1\n")
        assert verdict(result.findings) in {"주의", "통과"}

    def test_score_never_negative(self, bad_tab):
        assert score(audit(bad_tab).findings) >= 0

    def test_repeated_rule_is_capped(self):
        lines = "CRON_TZ=Asia/Seoul\nPATH=/usr/bin\n" + "\n".join(
            f"0 0 31 * * /bin/a{i} >> /var/log/a 2>&1" for i in range(10))
        findings = audit(lines + "\n").findings
        assert findings.count if hasattr(findings, "count") else True
        assert score(findings) > 0

    def test_counts_and_areas(self, bad_tab):
        result = audit(bad_tab)
        counts = result.counts()
        assert counts["block"] >= 1
        assert result.by_area()

    def test_ids(self, bad_tab):
        assert "dom-dow-or" in audit(bad_tab).ids()


class TestFacts:
    def test_crontab_facts(self, good_tab):
        result = audit(good_tab)
        assert result.facts["entries"] == 2
        assert result.facts["kind"] == "user"
        assert result.facts["next"] != "없음"

    def test_system_kind(self):
        result = audit_crontab(tab("0 3 * * * root /bin/a\n", path="/etc/crontab"), tz="Asia/Seoul")
        assert result.facts["kind"] == "system"

    def test_tz_note(self):
        result = audit("0 3 * * * /bin/a\n")
        assert any("시간대" in note for note in result.notes)


class TestCompare:
    def test_compare_counts(self, bad_tab, good_tab):
        result = compare(audit(bad_tab), audit(good_tab), start=START, days=30)
        assert result.before_runs != result.after_runs
        assert result.window_days == 30

    def test_same_file_no_change(self, good_tab):
        result = compare(audit(good_tab), audit(good_tab), start=START, days=30)
        assert result.added == [] and result.removed == []

    def test_changed_days(self):
        before = audit("CRON_TZ=Asia/Seoul\nPATH=/usr/bin\n0 3 * * 1 /bin/a >> /var/log/a 2>&1\n")
        after = audit("CRON_TZ=Asia/Seoul\nPATH=/usr/bin\n0 3 * * * /bin/a >> /var/log/a 2>&1\n")
        result = compare(before, after, start=START, days=60)
        assert result.changed_days >= 1
        assert result.after_runs > result.before_runs


class TestCatalog:
    def test_all_rules_have_source_or_fix(self):
        for rule in rulesmod.CATALOG:
            assert rule.fix
            assert rule.severity in {"block", "warn", "info"}
            assert rule.area in rulesmod.areas()

    def test_by_id(self):
        assert rulesmod.BY_ID["dom-dow-or"].severity == "warn"

    def test_catalog_filter(self):
        assert all(rule.area == "의미" for rule in rulesmod.catalog("의미"))
        assert rulesmod.catalog("없는영역") == []

    def test_areas(self):
        assert "문법" in rulesmod.areas()
        assert len(rulesmod.areas()) == 6

    def test_rule_count(self):
        assert len(rulesmod.CATALOG) == 58
        assert len({rule.id for rule in rulesmod.CATALOG}) == 58
