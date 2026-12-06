"""crontab 파일 읽기 — 환경변수·주석·실행 시간·`%`·사용자 칸."""

from __future__ import annotations

import pytest

from cron_guard import crontab as crontabmod
from conftest import tab


class TestEntries:
    def test_basic_entry(self):
        cronfile = tab("0 3 * * * /home/me/bin/backup.sh\n")
        assert len(cronfile.entries) == 1
        entry = cronfile.entries[0]
        assert entry.schedule.normalized() == "0 3 * * *"
        assert entry.command == "/home/me/bin/backup.sh"
        assert entry.line == 1

    def test_line_numbers_skip_comments_and_blanks(self):
        cronfile = tab("# hi\n\n0 3 * * * a\n# mid\n5 4 * * * b\n")
        assert [entry.line for entry in cronfile.entries] == [3, 5]

    def test_command_with_arguments_kept(self):
        cronfile = tab("0 3 * * * /bin/sh -c 'echo hi there' >> /tmp/x.log 2>&1\n")
        assert cronfile.entries[0].command == "/bin/sh -c 'echo hi there' >> /tmp/x.log 2>&1"

    def test_trailing_hash_is_part_of_command(self):
        cronfile = tab("0 3 * * * /bin/backup.sh # 매일\n")
        assert "# 매일" in cronfile.entries[0].command

    def test_at_reboot(self):
        cronfile = tab("@reboot /home/me/bin/start.sh\n")
        assert cronfile.entries[0].schedule.special == "@reboot"
        assert cronfile.reboot_only() == cronfile.entries

    def test_macro_entry(self):
        cronfile = tab("@daily /home/me/bin/daily.sh\n")
        assert cronfile.entries[0].schedule.macro == "daily"

    def test_missing_command_is_issue(self):
        cronfile = tab("0 3 * * *\n")
        assert any(issue.kind == "bad-line" for issue in cronfile.issues)

    def test_garbage_line_is_issue(self):
        cronfile = tab("this is not a cron line\n")
        assert cronfile.issues[0].kind == "bad-line"
        assert cronfile.issues[0].line == 1
        assert cronfile.entries == []


class TestEnv:
    def test_env_values(self):
        cronfile = tab("MAILTO=ops@example.com\nPATH=/usr/bin:/bin\n")
        assert cronfile.env["MAILTO"] == "ops@example.com"
        assert cronfile.env["PATH"] == "/usr/bin:/bin"
        assert cronfile.entries == []

    def test_quoted_value(self):
        cronfile = tab('MAILTO=""\n')
        assert cronfile.env["MAILTO"] == ""

    def test_cron_tz_changes_file_tz(self):
        cronfile = tab("CRON_TZ=UTC\n0 3 * * * a\n")
        assert cronfile.tz == "UTC"
        assert cronfile.entries[0].tz == "UTC"

    def test_spaces_around_equals(self):
        cronfile = tab("MAILTO = ops@example.com\n")
        assert cronfile.env["MAILTO"] == "ops@example.com"
        assert any(issue.kind == "env-space" for issue in cronfile.issues)

    def test_crlf(self):
        cronfile = tab("0 3 * * * a\r\n")
        assert any(issue.kind == "crlf" for issue in cronfile.issues)
        assert cronfile.entries[0].command == "a"


class TestDuration:
    @pytest.mark.parametrize("text,minutes", [
        ("duration: 45m", 45.0),
        ("duration=1h30m", 90.0),
        ("dur: 90", 90.0),
        ("takes 01:30", 90.0),
        ("실행 시간: 25m", 25.0),
        ("duration: 45 min", 45.0),
        ("duration: 2h", 120.0),
    ])
    def test_duration_forms(self, text, minutes):
        cronfile = tab(f"# {text}\n0 3 * * * a\n")
        assert cronfile.entries[0].duration_min == minutes

    def test_annotation_above_only(self):
        cronfile = tab("# duration: 45m\n\n0 3 * * * a\n0 4 * * * b\n")
        assert cronfile.entries[0].duration_min == 45
        assert cronfile.entries[1].duration_min is None

    def test_annotation_used_once(self):
        cronfile = tab("# duration: 45m\n0 3 * * * a\n0 4 * * * b\n")
        assert cronfile.entries[1].duration_min is None

    def test_no_annotation(self):
        assert tab("0 3 * * * a\n").entries[0].duration_min is None

    def test_parse_duration_bad(self):
        assert crontabmod.parse_duration("soon") is None
        assert crontabmod.parse_duration("") is None
        assert crontabmod.parse_duration("1:2:3") is None


class TestPercent:
    def test_stdin_split(self):
        cronfile = tab("0 3 * * * cat%hello%world\n")
        assert cronfile.entries[0].command == "cat"
        assert "hello" in cronfile.entries[0].stdin

    def test_escaped_percent(self):
        cronfile = tab("0 3 * * * date +\\%Y-\\%m-\\%d\n")
        assert cronfile.entries[0].command == "date +%Y-%m-%d"
        assert not any(issue.kind == "percent-unescaped" for issue in cronfile.issues)

    def test_unescaped_percent_is_issue(self):
        cronfile = tab("0 3 * * * date +%Y\n")
        assert any(issue.kind == "percent-unescaped" for issue in cronfile.issues)
        assert cronfile.entries[0].command == "date +"


class TestSystem:
    def test_system_path_detected(self):
        cronfile = tab("0 3 * * * root /bin/backup.sh\n", path="/etc/crontab")
        assert cronfile.kind == "system"
        assert cronfile.entries[0].user == "root"
        assert cronfile.entries[0].command == "/bin/backup.sh"

    def test_cron_d_path(self):
        cronfile = tab("0 3 * * * www-data /bin/backup.sh\n", path="/etc/cron.d/site")
        assert cronfile.kind == "system"

    def test_user_tab_is_not_system(self):
        cronfile = tab("0 3 * * * /bin/backup.sh\n", path="/home/me/crontab")
        assert cronfile.kind == "user"
        assert cronfile.entries[0].user == ""

    def test_explicit_system(self):
        cronfile = tab("0 3 * * * root /bin/backup.sh\n", path="crontab", system=True)
        assert cronfile.kind == "system"
        assert cronfile.entries[0].user == "root"

    def test_system_missing_command(self):
        cronfile = tab("0 3 * * * root\n", path="/etc/crontab")
        assert any(issue.kind == "missing-command" for issue in cronfile.issues)

    def test_system_macro(self):
        cronfile = tab("@reboot root /bin/start.sh\n", path="/etc/crontab")
        assert cronfile.entries[0].user == "root"


class TestSixFields:
    def test_six_field_line_detected(self):
        cronfile = tab("0 0 9 * * * /home/me/bin/morning.sh\n")
        assert any(issue.kind == "six-fields" for issue in cronfile.issues)

    def test_six_field_command_is_not_confused(self):
        # 명령이 숫자로 시작해도 여섯 번째 칸이 값처럼 생기지 않으면 그대로 둔다
        cronfile = tab("0 3 * * * 7z a backup.7z /home/me\n")
        assert cronfile.entries[0].command.startswith("7z")
        assert not any(issue.kind == "six-fields" for issue in cronfile.issues)

    def test_five_fields_untouched(self):
        cronfile = tab("0 3 * * * /home/me/bin/morning.sh\n")
        assert not any(issue.kind == "six-fields" for issue in cronfile.issues)


class TestLookalike:
    def test_named_crontab(self, tmp_path):
        path = tmp_path / "crontab"
        path.write_text("0 3 * * * a\n", encoding="utf-8")
        assert crontabmod.looks_like_crontab(path)

    def test_yaml_is_not_crontab(self, tmp_path):
        path = tmp_path / "x.yml"
        path.write_text("name: a\non:\n  schedule:\n    - cron: '0 3 * * *'\n", encoding="utf-8")
        assert not crontabmod.looks_like_crontab(path)

    def test_empty_file(self, tmp_path):
        path = tmp_path / "empty"
        path.write_text("", encoding="utf-8")
        assert not crontabmod.looks_like_crontab(path)

    def test_missing_file(self):
        import pytest as _pytest
        with _pytest.raises(crontabmod.GuardError):
            crontabmod.read_crontab("/nope/crontab")
