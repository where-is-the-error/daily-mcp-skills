"""출력 — 사람이 읽을 수 있고, 끝에 늘 한계가 붙는가."""

from __future__ import annotations

import pytest

from shell_guard import report
from shell_guard.audit import audit
from shell_guard.fix import compare, fix

BASH = "#!/usr/bin/env bash\nset -euo pipefail\n"


def test_summary_shape():
    text = report.summary(audit(BASH + "read line\n"))
    assert text.startswith("점수 92/100 · 판정 주의")
    assert "막음 0 · 주의 1 · 참고" in text


def test_header_has_name_and_floor():
    text = report.header(audit(BASH, "/tmp/build.sh"))
    assert "build.sh" in text
    assert "#!/usr/bin/env bash" in text


def test_header_without_path_says_fragment():
    assert "(조각)" in report.header(audit("echo hi\n"))


def test_area_table_has_all_areas():
    table = report.area_table(audit(BASH))
    for label in ("머리글", "인용", "위험", "흐름", "정리", "이식성", "모양", "비밀"):
        assert label in table


def test_findings_show_mark_rule_and_line():
    text = report.findings(audit(BASH + "rm -rf /\n"))
    assert "■ [danger-rm-rf-root]" in text
    assert "줄" in text


def test_findings_limit_hides_extra():
    source = BASH + "".join(f"read line{i}\n" for i in range(6))
    text = report.findings(audit(source), ["flow"], limit=1)
    assert "건 더" in text


def test_findings_empty_says_none():
    assert report.findings(audit(BASH), ["secret"]) == "걸린 것이 없습니다."


def test_argv_report_marks_splitting():
    text = report.argv_report(audit(BASH + "cp $SRC/* /tmp\n"), {"SRC": "/a b"})
    assert "cp /a 'b/*' /tmp" in text
    assert "쪼개질 수 있음" in text


def test_argv_report_shows_unknown():
    text = report.argv_report(audit(BASH + "cp $SRC /tmp\n"))
    assert "$SRC" in text
    assert "<값>" in text


def test_fix_report_has_before_after_and_limits():
    result = fix(BASH + "read answer\n")
    text = report.fix_report(result)
    assert "before 점수" in text and "after" in text
    assert "한계:" in text


def test_compare_report_reports_lost_lines():
    before = audit(BASH + "echo a\necho b\n")
    after = audit(BASH + "echo a\n")
    text = report.compare_report(compare(before, after, "x\necho a\necho b\n", "x\necho a\n"))
    assert "사라진 줄 1개" in text


def test_catalog_lists_rules_by_area():
    text = report.catalog("port")
    assert "port-sed-i" in text
    assert "quote-unquoted-var" not in text


def test_catalog_unknown_area_raises():
    with pytest.raises(ValueError):
        report.catalog("nope")


def test_explain_has_why_fine_and_fix():
    text = report.explain("quote-test-unquoted")
    assert "왜:" in text and "괜찮은 때:" in text and "고치기:" in text


def test_explain_unknown_raises():
    with pytest.raises(ValueError):
        report.explain("nope")


def test_limits_mention_no_execution():
    assert "실행해 보지 않습니다" in report.LIMITS
