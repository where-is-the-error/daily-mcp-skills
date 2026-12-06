"""사람이 읽는 글 — 헤더·판정·다음 실행·달력·겹침·비교·카탈로그."""

from __future__ import annotations

from datetime import datetime, timezone

from cron_guard import collision as collisionmod
from cron_guard import report as reportmod
from cron_guard.audit import compare
from conftest import audit, audit_expr, audit_wf, tab

START = datetime(2026, 12, 1, tzinfo=timezone.utc)


class TestAudit:
    def test_header_crontab(self, good_tab):
        text = reportmod.header(audit(good_tab))
        assert "crontab" in text and "Asia/Seoul" in text

    def test_render_has_score_and_verdict(self, bad_tab):
        text = reportmod.render_audit(audit(bad_tab), severity="info")
        assert "점수" in text and "판정" in text
        assert "규칙 58종" in text
        assert "dom-dow-or" in text

    def test_severity_filter(self, bad_tab):
        text = reportmod.render_audit(audit(bad_tab), severity="block")
        assert "가려졌습니다" in text
        assert "dom-dow-or" not in text

    def test_clean_message(self, good_tab):
        text = reportmod.render_audit(audit(good_tab))
        assert "걸린 규칙" in text or "점수" in text

    def test_findings_grouped(self):
        lines = "\n".join(f"0 0 31 * * /bin/a{i}" for i in range(8))
        text = reportmod.render_findings(audit(lines + "\n"))
        assert "건 더" in text or text.count("dom-31") <= 4

    def test_findings_empty(self):
        text = reportmod.render_findings(audit_expr("0 3 * * *"))
        assert "걸린 규칙이 없습니다" in text or "dom" not in text

    def test_expression_header(self):
        assert "매일 09:00" in reportmod.header(audit_expr("0 9 * * *", "UTC"))

    def test_workflow_header(self):
        text = reportmod.header(audit_wf("name: a\non:\n  schedule:\n    - cron: '0 9 * * *'\njobs: {}\n"))
        assert "GitHub Actions" in text and "UTC" in text


class TestNext:
    def test_next_daily(self, good_tab):
        text = reportmod.render_next(audit(good_tab), count=2, start=START)
        assert "매일 03:00" in text
        assert "12-02 03:00" in text

    def test_next_for_reboot_only(self):
        text = reportmod.render_next(audit("@reboot /bin/a\n"), start=START)
        assert "없습니다" in text

    def test_next_broken_expression(self):
        text = reportmod.render_next(audit("60 3 * * * /bin/a\n"), start=START)
        assert "읽지 못함" in text


class TestCalendar:
    def test_calendar_days(self):
        text = reportmod.render_calendar(audit_expr("0 0 1 * 1"), 2027)
        assert "실행 61회" in text
        assert "일과 요일이 동시에 맞은 날 3일" in text
        assert "1월" in text

    def test_calendar_zero_months(self):
        text = reportmod.render_calendar(audit_expr("0 0 31 * *"), 2027)
        assert "실행 7회" in text
        assert "2월" in text and "11월" in text

    def test_calendar_job_filter_miss(self, good_tab):
        assert "해당하는 작업이 없습니다" in reportmod.render_calendar(audit(good_tab), 2027, job="nope")


class TestCollisions:
    def test_collision_text(self):
        result = collisionmod.analyse(tab("0 3 * * * /bin/a\n0 3 * * * /bin/b\n").scheduled(),
                                      START, days=7)
        text = reportmod.render_collisions(result)
        assert "같은 분에 시작하는 순간" in text
        assert "/bin/a" in text

    def test_unmeasured_note(self):
        result = collisionmod.analyse(tab("0 3 * * * /bin/a\n").scheduled(), START, days=7)
        text = reportmod.render_collisions(result)
        assert "실행 시간을 몰라" in text

    def test_pair_overlaps(self):
        result = collisionmod.analyse(tab(
            "# duration: 30m\n0 3 * * * /bin/a\n# duration: 10m\n10 3 * * * /bin/b\n").scheduled(),
            START, days=7)
        assert "겹침" in reportmod.render_collisions(result)


class TestCompareReport:
    def test_compare_text(self):
        before = audit("CRON_TZ=Asia/Seoul\n0 3 * * * /bin/a\n")
        after = audit("CRON_TZ=Asia/Seoul\n0 3 * * * /bin/a\n0 4 * * * /bin/b\n")
        text = reportmod.render_compare(compare(before, after, start=START, days=7))
        assert "→" in text
        assert "실행" in text

    def test_same_text(self):
        one = audit("CRON_TZ=Asia/Seoul\n0 3 * * * /bin/a\n")
        text = reportmod.render_compare(compare(one, one, start=START, days=7))
        assert "그대로입니다" in text


class TestCatalogReport:
    def test_catalog_all(self):
        text = reportmod.render_catalog()
        assert "규칙 58종" in text
        assert "[의미]" in text

    def test_catalog_area(self):
        text = reportmod.render_catalog("시각")
        assert "dst-gap" in text
        assert "dom-dow-or" not in text

    def test_catalog_unknown_area(self):
        assert "없는 영역" in reportmod.render_catalog("없음")

    def test_rule_detail(self):
        from cron_guard import rules as rulesmod
        text = reportmod.render_rule(rulesmod.BY_ID["dom-dow-or"])
        assert "왜:" in text and "고치기:" in text and "근거:" in text


class TestLimits:
    def test_limits_text(self):
        assert "실제로 돌려 보지 않습니다" in reportmod.LIMITS
        assert "서버의 시간대" in reportmod.LIMITS
