"""cron 표현을 읽는 규칙 — 칸·이름·범위·간격·매크로·오류."""

from __future__ import annotations

import pytest

from cron_guard import cron as cronmod
from cron_guard.cron import parse_field, parse_expression
from conftest import expr


def kinds(schedule) -> list[str]:
    return [issue.kind for issue in schedule.issues]


class TestFields:
    def test_star(self):
        schedule = expr("* * * * *")
        assert schedule.ok
        assert schedule.minute.is_full and schedule.hour.is_full and schedule.month.is_full

    def test_single_values(self):
        schedule = expr("5 3 1 7 2")
        assert schedule.minute.values == {5}
        assert schedule.hour.values == {3}
        assert schedule.dom.values == {1}
        assert schedule.month.values == {7}
        assert schedule.dow.values == {2}

    def test_list_and_range(self):
        schedule = expr("0,30 9-11 * * *")
        assert schedule.minute.values == {0, 30}
        assert schedule.hour.values == {9, 10, 11}

    def test_step_over_star(self):
        assert parse_expression("*/15 * * * *").minute.values == {0, 15, 30, 45}

    def test_step_over_range(self):
        assert parse_expression("10-50/15 * * * *").minute.values == {10, 25, 40}

    def test_step_from_value(self):
        # 5/15 = 5,20,35,50 (5부터 끝까지 15씩) — '5번째마다'가 아니다
        assert parse_expression("5/15 * * * *").minute.values == {5, 20, 35, 50}

    def test_names_month_and_day(self):
        schedule = expr("0 0 1 JAN MON-FRI")
        assert schedule.month.values == {1}
        assert schedule.dow.values == {1, 2, 3, 4, 5}

    def test_names_are_case_insensitive(self):
        assert expr("0 0 * * sun").dow.values == {0}
        assert expr("0 0 * * SUN").dow.values == {0}

    def test_day_seven_is_sunday(self):
        assert expr("0 0 * * 7").dow.values == {0}

    def test_day_range_including_seven(self):
        assert expr("0 0 * * 5-7").dow.values == {5, 6, 0}

    def test_whitespace_is_collapsed(self):
        assert expr("0   3  *  * *").ok

    def test_star_flag_follows_vixie(self):
        # '*' 로 시작하면 star — DOM/DOW 의 AND·OR 를 가른다
        assert expr("* * */2 * *").dom.star
        assert not expr("* * 1-31/2 * *").dom.star


class TestErrors:
    @pytest.mark.parametrize("text,kind", [
        ("", "empty-expression"),
        ("0 3 * *", "too-few-fields"),
        ("0 0 9 * * *", "six-fields"),
        ("0 0 9 * * * *", "six-fields"),
        ("0 0 1 1 * a b c", "too-many-fields"),
        ("60 * * * *", "bad-value"),
        ("* 24 * * *", "bad-value"),
        ("* * 32 * *", "bad-value"),
        ("* * * 13 *", "bad-value"),
        ("* * * * 8", "bad-value"),
        ("*/0 * * * *", "bad-step"),
        ("*/x * * * *", "bad-step"),
        ("10-5 * * * *", "reversed-range"),
        ("0 0 ? * *", "quartz-token"),
        ("0 0 L * *", "quartz-token"),
        ("0 0 * * 5#2", "quartz-token"),
        ("@sometimes", "unknown-macro"),
        ("1,,5 * * * *", "empty-item"),
    ])
    def test_issue_kind(self, text, kind):
        assert kind in kinds(expr(text))

    def test_bad_value_range_message(self):
        schedule = expr("* * * * 8")
        assert not schedule.ok
        assert "요일" in schedule.issues[0].message

    def test_unknown_name(self):
        assert "bad-value" in kinds(expr("0 0 * FOO *"))

    def test_empty_field_direct(self):
        field, issues = parse_field("", cronmod.MINUTE)
        assert field is None
        assert issues[0].kind == "empty-field"

    def test_ok_is_false_with_issue(self):
        schedule = expr("60 * * * *")
        assert not schedule.ok
        assert schedule.normalized() == "60 * * * *"


class TestMacros:
    @pytest.mark.parametrize("macro,minute,hour,dom,month,dow", [
        ("@yearly", {0}, {0}, {1}, {1}, set(range(7))),
        ("@annually", {0}, {0}, {1}, {1}, set(range(7))),
        ("@monthly", {0}, {0}, {1}, set(range(1, 13)), set(range(7))),
        ("@weekly", {0}, {0}, set(range(1, 32)), set(range(1, 13)), {0}),
        ("@daily", {0}, {0}, set(range(1, 32)), set(range(1, 13)), set(range(7))),
        ("@midnight", {0}, {0}, set(range(1, 32)), set(range(1, 13)), set(range(7))),
        ("@hourly", {0}, set(range(24)), set(range(1, 32)), set(range(1, 13)), set(range(7))),
    ])
    def test_macro_expands(self, macro, minute, hour, dom, month, dow):
        schedule = expr(macro)
        assert schedule.macro == macro[1:]
        assert schedule.minute.values == minute
        assert schedule.hour.values == hour
        assert schedule.dom.values == dom
        assert schedule.month.values == month
        assert schedule.dow.values == dow

    def test_reboot_is_not_a_schedule(self):
        schedule = expr("@reboot")
        assert schedule.special == "@reboot"
        assert schedule.ok
        assert schedule.normalized() == "@reboot"
        assert cronmod.times_of_day(schedule) == []

    def test_macro_keeps_raw(self):
        assert expr("@daily").raw == "@daily"


class TestDescribe:
    @pytest.mark.parametrize("text,expected", [
        ("0 3 * * *", "매일 03:00"),
        ("*/30 * * * 1-5", "매주 월요일~금요일 매시 0·30분"),
        ("0 0 1 * *", "매월 1일 00:00"),
        ("0 0 * * 0", "매주 일요일 00:00"),
        ("0 0 1 1 *", "1월 1일 00:00"),
        ("0 0 * * *", "매일 00:00"),
        ("0 4 1 * 1", "매월 1일 또는 매주 월요일 04:00"),
        ("*/20 * * * *", "매일 매 20분"),
        ("0 */6 * * *", "매일 매 6시간 정각"),
        ("5 0,12 * * *", "매일 00:05, 12:05"),
        ("* * * * *", "매일 매분"),
    ])
    def test_describe(self, text, expected):
        assert cronmod.describe(expr(text)) == expected

    def test_describe_macro(self):
        assert cronmod.describe(expr("@weekly")) == "매주 일요일 00:00"

    def test_describe_reboot(self):
        assert "부팅" in cronmod.describe(expr("@reboot"))

    def test_describe_broken(self):
        assert cronmod.describe(expr("60 * * * *")).startswith("읽지 못함")
