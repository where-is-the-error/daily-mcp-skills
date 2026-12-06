"""규칙 58종 — 하나도 빠짐없이 '걸리는 예'를 두고, 대표 규칙은 '안 걸리는 예'도 둔다.

`test_coverage` 가 카탈로그의 모든 규칙에 예가 있는지 확인한다 — 규칙을 추가하고
예를 안 만들면 테스트가 실패한다.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from cron_guard import cron as cronmod
from cron_guard import rules as rulesmod
from cron_guard.cron import parse_field
from cron_guard.model import Schedule
from conftest import audit, audit_expr, audit_wf, ids, tab

START = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _expr(text: str, tz: str = "Asia/Seoul"):
    return rulesmod.expression_findings(cronmod.parse_expression(text, tz), "expr", 1, tz)


def _empty_field():
    field, issues = parse_field("", cronmod.MINUTE)
    return rulesmod.expression_findings(Schedule(raw="", issues=issues), "expr", 1, "Asia/Seoul")


def _crowd():
    text = "".join(f"0 3 * * * /bin/job{i}\n" for i in range(3))
    return audit(text, collisions=True, start=START).findings


def _many_entries():
    lines = "\n".join(f"{i} 3 * * * /bin/job{i}" for i in range(21))
    return audit(lines + "\n").findings


def _no_lock():
    return audit("# duration: 20m\n*/5 * * * * /bin/slow\n", collisions=True, start=START).findings


def _duration_over_interval():
    return audit("# duration: 20m\n*/5 * * * * /bin/slow\n").findings


TRIGGERS = {
    "empty-expression": lambda: audit_expr("").findings,
    "empty-field": _empty_field,
    "empty-item": lambda: _expr("1,,5 * * * *"),
    "six-fields": lambda: audit_expr("0 0 9 * * *").findings,
    "too-few-fields": lambda: _expr("0 3 *"),
    "too-many-fields": lambda: _expr("0 0 1 1 * a b c"),
    "bad-value": lambda: _expr("60 * * * *"),
    "bad-step": lambda: _expr("*/0 * * * *"),
    "reversed-range": lambda: _expr("10-5 * * * *"),
    "quartz-token": lambda: _expr("0 0 ? * *"),
    "unknown-macro": lambda: _expr("@sometimes"),
    "bad-line": lambda: audit("hello world\n").findings,
    "missing-command": lambda: tab("0 3 * * * root\n", path="/etc/crontab").issues
    and rulesmod.check_crontab(tab("0 3 * * * root\n", path="/etc/crontab")),
    "percent-unescaped": lambda: audit("0 3 * * * date +%Y\n").findings,
    "dow-seven": lambda: _expr("0 0 * * 7"),
    "dow-duplicate": lambda: _expr("0 0 * * 0,7"),
    "star-slash-one": lambda: _expr("*/1 * * * *"),
    "dom-dow-or": lambda: _expr("0 0 1 * 1"),
    "dom-31": lambda: _expr("0 0 31 * *"),
    "dom-30": lambda: _expr("0 0 30 * *"),
    "feb-29": lambda: _expr("0 0 29 2 *"),
    "never-runs": lambda: _expr("0 0 30 2 *"),
    "rare-runs": lambda: _expr("0 0 29 2 *"),
    "every-minute": lambda: _expr("* * * * *"),
    "cron-tz-missing": lambda: audit("0 3 * * * /bin/a\n", tz="") .findings
    and __import__("cron_guard.audit", fromlist=["audit_crontab"]).audit_crontab(
        tab("0 3 * * * /bin/a\n"), tz=None).findings,
    "dst-gap": lambda: _expr("30 2 * * *", "America/New_York"),
    "dst-fold": lambda: _expr("30 1 * * *", "America/New_York"),
    "midnight": lambda: _expr("0 0 * * *"),
    "top-of-hour": lambda: _expr("0 * * * *"),
    "crowd-minute": _crowd,
    "reboot-job": lambda: audit_expr("@reboot").findings,
    "reboot-only": lambda: audit("@reboot /bin/start.sh\n").findings,
    "no-redirect": lambda: audit("MAILTO=a@example.com\n0 3 * * * /bin/a\n").findings,
    "relative-script": lambda: audit("0 3 * * * backup.sh\n").findings,
    "secret-in-command": lambda: audit("0 3 * * * curl -H 'Authorization: Bearer ghp_x'\n").findings,
    "secret-in-env": lambda: audit("API_KEY=ghp_notareal\n0 3 * * * /bin/a\n").findings,
    "no-lock": _no_lock,
    "duration-over-interval": _duration_over_interval,
    "sudo-in-cron": lambda: audit("0 3 * * * sudo /bin/a\n").findings,
    "no-path-set": lambda: audit("0 3 * * * /bin/a\n").findings,
    "hash-midline": lambda: audit("0 3 * * * /bin/a # note\n").findings,
    "duplicate-entry": lambda: audit("0 3 * * * /bin/a\n0 3 * * * /bin/a\n").findings,
    "many-entries": _many_entries,
    "empty-file": lambda: audit("").findings,
    "crlf": lambda: audit("0 3 * * * /bin/a\r\n").findings,
    "commented-schedule": lambda: audit("# 0 3 * * * /bin/a\n").findings,
    "wrong-user-field": lambda: rulesmod.check_crontab(
        tab("0 3 * * * ro/ot /bin/a\n", path="/etc/crontab")),
    "env-space": lambda: audit("MAILTO = a@example.com\n").findings,
    "gha-under-5min": lambda: audit_wf(_wf("*/2 * * * *")).findings,
    "gha-utc": lambda: audit_wf(_wf("0 9 * * *")).findings,
    "gha-no-concurrency": lambda: audit_wf(_wf("0 9 * * *")).findings,
    "gha-60-days": lambda: audit_wf(_wf("0 9 * * *")).findings,
    "gha-many-schedules": lambda: audit_wf(_wf("0 9 * * *", "0 10 * * *")).findings,
    "gha-timeout": lambda: audit_wf(_wf("0 9 * * *")).findings,
    "gha-no-schedule": lambda: audit_wf("name: a\non: push\njobs: {}\n").findings,
    "schedule-shape": lambda: audit_wf("name: a\non:\n  schedule: 5\njobs: {}\n").findings,
    "no-duration": lambda: audit("0 3 * * * /bin/a\n").findings,
    "yaml-error": lambda: audit_wf("name: [unclosed\n").findings,
}


def _wf(*crons: str) -> str:
    lines = "name: a\non:\n  schedule:\n" + "".join(f"    - cron: '{cron}'\n" for cron in crons)
    lines += "jobs:\n  build:\n    runs-on: ubuntu-latest\n"
    return lines


class TestCoverage:
    def test_every_rule_has_a_trigger(self):
        missing = {rule.id for rule in rulesmod.CATALOG} - set(TRIGGERS)
        assert not missing, f"예가 없는 규칙: {sorted(missing)}"

    def test_no_trigger_for_unknown_rule(self):
        extra = set(TRIGGERS) - {rule.id for rule in rulesmod.CATALOG}
        assert not extra, f"카탈로그에 없는 규칙의 예: {sorted(extra)}"

    @pytest.mark.parametrize("rule_id", sorted(TRIGGERS))
    def test_trigger_fires(self, rule_id):
        findings = TRIGGERS[rule_id]()
        assert rule_id in {item.rule.id for item in findings}, sorted({item.rule.id for item in findings})


class TestMeaning:
    def test_dom_dow_or_detail_counts(self):
        findings = _expr("0 0 1 * 1")
        detail = next(item.detail for item in findings if item.rule.id == "dom-dow-or")
        assert "12회" in detail and "52회" in detail and "61회" in detail

    def test_dom_dow_or_not_when_one_star(self):
        assert "dom-dow-or" not in {item.rule.id for item in _expr("0 0 1 * *")}
        assert "dom-dow-or" not in {item.rule.id for item in _expr("0 0 * * 1")}

    def test_dom_31_not_for_28(self):
        assert "dom-31" not in {item.rule.id for item in _expr("0 0 28 * *")}

    def test_every_minute_not_for_hourly(self):
        assert "every-minute" not in {item.rule.id for item in _expr("0 * * * *")}

    def test_midnight_not_for_three_am(self):
        assert "midnight" not in {item.rule.id for item in _expr("0 3 * * *")}

    def test_top_of_hour_only_for_hourly(self):
        assert "top-of-hour" not in {item.rule.id for item in _expr("0 3 * * *")}

    def test_feb_29_not_flagged_when_28(self):
        assert "feb-29" not in {item.rule.id for item in _expr("0 0 28 2 *")}

    def test_rare_runs_title(self):
        findings = _expr("0 0 29 2 *")
        assert any(item.rule.id == "rare-runs" for item in findings)


class TestExecution:
    def test_secret_is_not_printed(self):
        token = "ghp_realtokenvalue123"
        findings = audit(f"0 3 * * * curl -H 'Authorization: Bearer {token}'\n").findings
        item = next(item for item in findings if item.rule.id == "secret-in-command")
        assert token not in item.detail

    def test_variable_reference_is_not_secret(self):
        findings = audit("0 3 * * * . /home/me/env && curl -H \"Bearer $TOKEN\" https://x\n").findings
        assert "secret-in-command" not in {item.rule.id for item in findings}

    def test_absolute_script_ok(self):
        findings = audit("0 3 * * * /home/me/bin/backup.sh\n").findings
        assert "relative-script" not in {item.rule.id for item in findings}

    def test_redirect_ok(self):
        findings = audit("0 3 * * * /bin/a >> /var/log/a.log 2>&1\n").findings
        assert "no-redirect" not in {item.rule.id for item in findings}

    def test_mailto_empty_disables_redirect_rule(self):
        findings = audit('MAILTO=""\n0 3 * * * /bin/a\n').findings
        assert "no-redirect" not in {item.rule.id for item in findings}

    def test_sudo_not_flagged_when_plain(self):
        findings = audit("0 3 * * * /bin/a\n").findings
        assert "sudo-in-cron" not in {item.rule.id for item in findings}

    def test_no_hash_midline_when_no_comment(self):
        findings = audit("0 3 * * * /bin/a >> /var/log/a.log 2>&1\n").findings
        assert "hash-midline" not in {item.rule.id for item in findings}

    def test_duration_equal_interval_is_flagged(self):
        findings = audit("# duration: 5m\n*/5 * * * * /bin/a\n").findings
        assert "duration-over-interval" in {item.rule.id for item in findings}

    def test_no_lock_needs_duration(self):
        findings = audit("*/5 * * * * /bin/a\n").findings
        assert "no-lock" not in {item.rule.id for item in findings}


class TestFileRules:
    def test_cron_tz_present(self):
        findings = audit("CRON_TZ=Asia/Seoul\n0 3 * * * /bin/a\n").findings
        assert "cron-tz-missing" not in {item.rule.id for item in findings}

    def test_path_present(self):
        findings = audit("PATH=/usr/bin:/bin\n0 3 * * * /bin/a\n").findings
        assert "no-path-set" not in {item.rule.id for item in findings}

    def test_duplicate_line(self):
        findings = audit("0 3 * * * /bin/a\n0 3 * * * /bin/a\n").findings
        assert [item.rule.id for item in findings].count("duplicate-entry") == 1

    def test_different_lines_not_duplicate(self):
        findings = audit("0 3 * * * /bin/a\n0 3 * * * /bin/b\n").findings
        assert "duplicate-entry" not in {item.rule.id for item in findings}

    def test_many_entries_threshold(self):
        lines = "\n".join(f"{i} 3 * * * /bin/job{i}" for i in range(20))
        assert "many-entries" not in {item.rule.id for item in audit(lines + "\n").findings}

    def test_commented_schedule(self):
        assert "commented-schedule" in {item.rule.id for item in
                                        audit("# 0 3 * * * /bin/a\n").findings}

    def test_plain_comment_not_schedule(self):
        assert "commented-schedule" not in {item.rule.id for item in
                                            audit("# 매일 새벽 백업\n").findings}

    def test_reboot_only_not_when_mixed(self):
        findings = audit("@reboot /bin/a\n0 3 * * * /bin/b\n").findings
        assert "reboot-only" not in {item.rule.id for item in findings}
        assert "reboot-job" in {item.rule.id for item in findings}


class TestGitHubRules:
    def test_five_minutes_not_flagged(self):
        assert "gha-under-5min" not in ids(audit_wf(_wf("*/5 * * * *")))

    def test_concurrency_present(self):
        text = _wf("0 9 * * *") + "concurrency: nightly\n"
        assert "gha-no-concurrency" not in ids(audit_wf(text))

    def test_single_schedule_not_many(self):
        assert "gha-many-schedules" not in ids(audit_wf(_wf("0 9 * * *")))

    def test_timeout_present(self):
        text = _wf("0 9 * * *").replace("    runs-on", "    timeout-minutes: 10\n    runs-on")
        assert "gha-timeout" not in ids(audit_wf(text))

    def test_utc_detail_shows_local(self):
        item = next(item for item in audit_wf(_wf("0 9 * * *")).findings if item.rule.id == "gha-utc")
        assert "18:00" in item.detail
