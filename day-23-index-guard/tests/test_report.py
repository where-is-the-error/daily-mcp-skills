"""출력 — 줄이 실제로 무엇을 말하는지."""

from __future__ import annotations

from index_guard import report, rules
from index_guard.audit import Finding, Result, audit_site, compare, resolve
from conftest import NOW


def test_summary_has_score_and_verdict(before_site):
    text = report.render_summary(audit_site(before_site, now=NOW))
    assert "점수 0/100" in text and "판정 보류" in text


def test_summary_clean(after_site):
    text = report.render_summary(audit_site(after_site, now=NOW))
    assert "고칠 것이 없습니다" in text


def test_summary_limit_shows_remaining(before_site):
    text = report.render_summary(audit_site(before_site, now=NOW), limit=3)
    assert "외 " in text and "find_findings" in text


def test_summary_groups_by_area(before_site):
    text = report.render_summary(audit_site(before_site, now=NOW), limit=100)
    for area in ("[발견]", "[색인]", "[이해]", "[연결]"):
        assert area in text


def test_finding_line_marks_severity():
    line = report.finding_line(Finding("sitemap-html", "s.xml", "HTML"))
    assert line.startswith("■")
    assert "사이트맵 자리에 HTML" in line


def test_resolution_marks_steps(before_site):
    text = report.render_resolution(resolve(before_site, "https://blog.example.com/guestbook"))
    assert "판정 색인 불가" in text and "×" in text


def test_sitemaps_lists_kinds(before_site):
    text = report.render_sitemaps(before_site)
    assert "인덱스" in text and "URL 목록" in text


def test_sitemaps_empty_message():
    from index_guard.model import Site

    assert "없습니다" in report.render_sitemaps(Site(root="."))


def test_robots_render(before_site):
    text = report.render_robots(before_site, "/guestbook", "Googlebot")
    assert "차단" in text and "그룹" in text


def test_robots_render_without_file():
    from index_guard.model import Site

    assert "전부 허용" in report.render_robots(Site(root="."), "/x", "Googlebot")


def test_entities_render(before_site):
    text = report.render_entities(before_site)
    assert "BlogPosting" in text and "JSON 파싱 실패" in text


def test_entities_render_without_pages():
    from index_guard.model import Site

    assert "없습니다" in report.render_entities(Site(root="."))


def test_cross_render_root_label(after_site):
    text = report.render_cross(after_site)
    assert "/" in text.splitlines()[1]
    assert "BlogPosting" in text


def test_compare_render(before_site, after_site):
    text = report.render_compare(compare(audit_site(before_site, now=NOW),
                                         audit_site(after_site, now=NOW)))
    assert "0 → 100" in text and "해결" in text


def test_fix_plan_orders_blocks_first(before_site):
    text = report.render_fix_plan(audit_site(before_site, now=NOW), limit=3)
    assert text.splitlines()[1].startswith("1. [block]")


def test_fix_plan_clean(after_site):
    assert "고칠 것이 없습니다" in report.render_fix_plan(audit_site(after_site, now=NOW))


def test_rules_render_counts():
    text = report.render_rules()
    assert f"규칙 {len(rules.RULES)}개" in text
    assert "[발견]" in text and "[연결]" in text


def test_rules_render_area_filter():
    text = report.render_rules("색인")
    assert "robots-disallow-all" in text and "sitemap-html" not in text


def test_rule_render_has_why_and_fix():
    text = report.render_rule("robots-disallow-all")
    assert "왜:" in text and "고치기:" in text and "감점: 12" in text


def test_rule_render_unknown_lists_close():
    text = report.render_rule("robots")
    assert "모르는 규칙" in text


def test_overview_has_limits(after_site):
    text = report.render_overview(after_site, audit_site(after_site, now=NOW),
                                  {"types": 1, "properties": 2})
    assert "한계" in report.LIMITS or "모르는 것" in text
    assert "규칙" in text


def test_every_rule_has_area_text():
    for rule in rules.RULES.values():
        assert rule.area in ("발견", "색인", "이해", "연결")
        assert rule.title and rule.why and rule.fix


def test_weights_only_three_levels():
    assert set(rules.WEIGHT) == {"block", "warn", "info"}


def test_result_rules_hit_unique():
    result = Result(findings=[Finding("sitemap-html", "a", "x"), Finding("sitemap-html", "b", "y")])
    assert result.rules_hit() == ["sitemap-html"]
