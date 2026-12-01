"""재기 — 통계·점수·판정·보고서."""

from __future__ import annotations

import pytest

from conftest import cue, sub
from subtitle_guard import profiles
from subtitle_guard.audit import LIMITS, audit, report_text, score, stats, verdict
from subtitle_guard.rules import BLOCK, INFO, WARN, Finding

FILM = profiles.FILM
SHORTS = profiles.SHORTS


class TestStats:
    def test_counts(self):
        subtitle = sub(cue(0, 1000, "가나다."), cue(1000, 2000, "라마바."))
        value = stats(subtitle, FILM)
        assert value.cues == 2
        assert value.span_ms == 2000

    def test_units_total(self):
        subtitle = sub(cue(0, 1000, "가나다."))
        assert stats(subtitle, FILM).units_total == pytest.approx(3.5)

    def test_cps_max_and_cue(self):
        subtitle = sub(cue(0, 1000, "가나다."), cue(1000, 3000, "라."))
        value = stats(subtitle, FILM)
        assert value.cps_max == pytest.approx(3.5)
        assert value.cps_max_cue == 1

    def test_gap_min(self):
        subtitle = sub(cue(0, 1000, "가."), cue(1500, 2500, "나."))
        assert stats(subtitle, FILM).gap_min == 500

    def test_overlap_sum(self):
        subtitle = sub(cue(0, 2000, "가."), cue(1500, 3000, "나."))
        assert stats(subtitle, FILM).overlap_ms == 500

    def test_duration_range(self):
        subtitle = sub(cue(0, 1000, "가."), cue(1000, 4000, "나."))
        value = stats(subtitle, FILM)
        assert (value.duration_min, value.duration_max) == (1000, 3000)

    def test_p95(self):
        subtitle = sub(*[cue(i * 1000, i * 1000 + 1000, "가" * (i + 1)) for i in range(10)])
        value = stats(subtitle, FILM)
        assert value.cps_p50 <= value.cps_p95 <= value.cps_max

    def test_empty_subtitle(self):
        value = stats(sub(cue), FILM) if False else stats(sub(), FILM)
        assert value.cues == 0
        assert value.cps_max == 0


class TestScore:
    def test_clean_is_100(self):
        assert score([]) == 100

    def test_block_costs_more_than_warn(self):
        block = score([Finding("overlap", BLOCK, 1, "가", "")])
        warn = score([Finding("cps-over", WARN, 1, "가", "")])
        assert block < warn < 100

    def test_repeats_cost_less(self):
        one = score([Finding("overlap", BLOCK, 1, "가", "")])
        many = score([Finding("overlap", BLOCK, i, "가", "") for i in range(6)])
        assert many < one
        assert one - many <= 2

    def test_never_negative(self):
        findings = [Finding("overlap", BLOCK, i, "가", "") for i in range(30)]
        findings += [Finding("cps-over", WARN, i, "가", "") for i in range(30)]
        assert 0 <= score(findings) < 90

    def test_info_costs_little(self):
        assert score([Finding("emoji", INFO, 1, "가", "")]) == 99


class TestVerdict:
    def test_pass(self):
        assert verdict([]) == "통과"

    def test_warn(self):
        assert verdict([Finding("cps-over", WARN, 1, "가", "")]) == "주의"

    def test_hold(self):
        assert verdict([Finding("overlap", BLOCK, 1, "가", "")]) == "보류"

    def test_block_wins(self):
        findings = [Finding("cps-over", WARN, 1, "가", ""), Finding("overlap", BLOCK, 1, "가", "")]
        assert verdict(findings) == "보류"


class TestAudit:
    def test_clean(self):
        report = audit(sub(cue(0, 1000, "오늘은 여기까지.")), FILM)
        assert report.score == 100
        assert report.verdict == "통과"
        assert report.findings == []

    def test_bad_file_is_hold(self):
        report = audit(sub(cue(0, 3000, "가나다라마바사아자차카타파하거너더러머버서"), cue(2000, 5000, "나.")), FILM)
        assert report.verdict == "보류"
        assert report.counts()[BLOCK] >= 1

    def test_counts(self):
        report = audit(sub(cue(0, 300, "가나다라마바사아자차카타파하")), FILM)
        assert set(report.counts()) == {BLOCK, WARN, INFO}

    def test_rule_counts_grouped(self):
        report = audit(sub(cue(0, 3000, "가나다라마바사아자차카타파하거너더러")), FILM)
        assert report.rule_counts()["line-over"] == 1

    def test_media_passed(self):
        report = audit(sub(cue(0, 9000, "가.")), FILM, media_ms=3000)
        assert any(finding.rule_id == "beyond-media" for finding in report.findings)

    def test_children_uses_lower_limit(self):
        subtitle = sub(cue(0, 1000, "가나다라마바사아자차"))
        assert audit(subtitle, FILM, children=True).score <= audit(subtitle, FILM).score


class TestReportText:
    def test_header_lines(self):
        text = report_text(audit(sub(cue(0, 1000, "오늘은 여기까지.")), FILM), "a.srt")
        assert "a.srt" in text
        assert "100/100" in text
        assert "통과" in text

    def test_source_printed(self):
        text = report_text(audit(sub(cue(0, 1000, "가.")), FILM))
        assert "netflix" in text.lower()

    def test_limits_printed(self):
        text = report_text(audit(sub(cue(0, 1000, "가.")), FILM))
        assert "재지 않는 것" in text
        assert LIMITS.splitlines()[0] in text

    def test_blocking_first(self):
        report = audit(sub(cue(0, 3000, "가나다라마바사아자차카타파하거너더러머버서"), cue(2000, 5000, "나.")), FILM)
        text = report_text(report)
        first_line = next(line for line in text.splitlines() if line.startswith("  · #"))
        assert "겹침" in first_line

    def test_hidden_count(self):
        subtitle = sub(*[cue(i * 1000, i * 1000 + 1000, "가나다라마바사아자차카타파하") for i in range(20)])
        text = report_text(audit(subtitle, FILM), limit=3)
        assert "외" in text

    def test_profile_reason_printed(self):
        report = audit(sub(cue(0, 1000, "가.")), SHORTS, profile_reason="직접 골랐다")
        assert "직접 골랐다" in report_text(report)
