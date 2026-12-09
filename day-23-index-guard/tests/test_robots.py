"""robots.txt — 그룹 선택·가장 긴 패턴·`*`·`$`·빈 값."""

from __future__ import annotations

import pytest

from index_guard.robots import GOOGLEBOT, Robots, _pattern_regex, load_robots

SIMPLE = """
# 주석
User-agent: *
Disallow: /private
Allow: /private/open
Disallow: /tmp/*.log$

User-agent: Googlebot
Disallow: /google-only
"""


def robots(text: str | None) -> Robots:
    return Robots(text)


def test_comment_and_blank_lines_ignored():
    parsed = robots(SIMPLE)
    assert parsed.rule_count() == 4


def test_group_names_lowercased():
    parsed = robots(SIMPLE)
    assert ["*", "googlebot"] == parsed.agents()


def test_disallow_blocks_prefix():
    assert robots(SIMPLE).check("/private/x", "OtherBot").allowed is False


def test_longer_allow_wins():
    assert robots(SIMPLE).check("/private/open/x", "OtherBot").allowed is True


def test_star_wildcard_in_middle():
    assert robots(SIMPLE).check("/tmp/a/b.log", "OtherBot").allowed is False


def test_dollar_anchors_end():
    assert robots(SIMPLE).check("/tmp/a.log", "OtherBot").allowed is False
    assert robots(SIMPLE).check("/tmp/a.log?x=1", "OtherBot").allowed is True


def test_most_specific_group_used():
    parsed = robots(SIMPLE)
    assert parsed.check("/google-only/x", "Googlebot").allowed is False
    assert parsed.check("/google-only/x", "Bingbot").allowed is True


def test_googlebot_group_does_not_inherit_star():
    parsed = robots(SIMPLE)
    assert parsed.check("/private/x", "Googlebot").allowed is True


def test_unknown_agent_falls_to_star():
    assert robots(SIMPLE).check("/private/x", "SomeBot").allowed is False


def test_product_token_prefix_match():
    text = "User-agent: Googlebot-News\nDisallow: /news\n"
    parsed = robots(text)
    assert parsed.check("/news/1", "Googlebot-News").allowed is False
    assert parsed.check("/news/1", "Googlebot").allowed is True


def test_agents_sharing_a_group():
    text = "User-agent: a\nUser-agent: b\nDisallow: /x\n"
    parsed = robots(text)
    assert parsed.check("/x", "a").allowed is False
    assert parsed.check("/x", "b").allowed is False


def test_second_user_agent_after_rule_starts_new_group():
    text = "User-agent: a\nDisallow: /x\nUser-agent: b\nDisallow: /y\n"
    parsed = robots(text)
    assert len(parsed.groups) == 2
    assert parsed.check("/y", "a").allowed is True
    assert parsed.check("/y", "b").allowed is False


def test_empty_disallow_allows_everything():
    parsed = robots("User-agent: *\nDisallow:\n")
    assert parsed.rule_count() == 0
    assert parsed.empty_rules == [("disallow", 2)]
    assert parsed.check("/anything").allowed is True


def test_missing_file_allows_all():
    parsed = Robots(None, status=404)
    decision = parsed.check("/x")
    assert decision.allowed is True
    assert "404" in decision.reason


def test_empty_text_allows_all():
    assert Robots("").check("/x").allowed is True


def test_tie_prefers_allow():
    text = "User-agent: *\nDisallow: /abcd\nAllow: /abcd\n"
    assert Robots(text).check("/abcd/1").allowed is True


def test_disallow_tie_order_does_not_matter():
    text = "User-agent: *\nAllow: /abcd\nDisallow: /abcd\n"
    assert Robots(text).check("/abcd/1").allowed is True


def test_sitemap_lines_collected():
    text = "User-agent: *\nDisallow: /x\nSitemap: https://e.com/sitemap.xml\n"
    assert Robots(text).sitemaps == ["https://e.com/sitemap.xml"]


def test_crawl_delay_recorded_per_group():
    text = "User-agent: bingbot\nCrawl-delay: 20\n"
    group = Robots(text).group_for("bingbot")
    assert group.crawl_delay == "20"


def test_unknown_directive_recorded():
    text = "User-agent: *\nNoindex: /x\n"
    assert Robots(text).unknown_directives == [("noindex", 2)]


def test_rules_before_any_agent_are_ignored():
    text = "Disallow: /nobody\nUser-agent: *\nDisallow: /x\n"
    parsed = robots(text)
    assert parsed.check("/nobody", "OtherBot").allowed is True
    assert parsed.check("/x", "OtherBot").allowed is False


def test_decision_str_mentions_line():
    text = "User-agent: *\nDisallow: /private\n"
    text_out = str(Robots(text).check("/private/x"))
    assert "차단" in text_out and "2번째 줄" in text_out


def test_matching_groups_merge():
    text = ("User-agent: Googlebot\nDisallow: /a\n\n"
            "User-agent: googlebot\nDisallow: /b\n")
    parsed = robots(text)
    assert parsed.check("/a", "Googlebot").allowed is False
    assert parsed.check("/b", "Googlebot").allowed is False


@pytest.mark.parametrize("pattern,path,expected", [
    ("/a", "/a/b", True),
    ("/a$", "/a/b", False),
    ("/a$", "/a", True),
    ("/*.php", "/x/y.php", True),
    ("/x/*/z", "/x/1/2/z", True),
    ("/x/*/z", "/x/z", False),
    ("/", "/anything", True),
    ("/*", "/", True),
])
def test_pattern_regex(pattern, path, expected):
    assert bool(_pattern_regex(pattern).match(path)) is expected


def test_query_string_is_part_of_path():
    text = "User-agent: *\nDisallow: /*?replytocom=\n"
    parsed = robots(text)
    assert parsed.check("/post?replytocom=1").allowed is False
    assert parsed.check("/post").allowed is True


def test_allow_root_beats_disallow_wildcard():
    text = "User-agent: *\nDisallow: /*\nAllow: /$\n"
    parsed = robots(text)
    assert parsed.check("/").allowed is True
    assert parsed.check("/x").allowed is False


def test_load_robots_reads_file(tmp_path):
    (tmp_path / "robots.txt").write_text("User-agent: *\nDisallow: /x\n", encoding="utf-8")
    parsed = load_robots(str(tmp_path))
    assert parsed.check("/x").allowed is False


def test_load_robots_missing_file_is_404(tmp_path):
    parsed = load_robots(str(tmp_path))
    assert parsed.status == 404 and parsed.check("/x").allowed is True


def test_default_agent_is_googlebot():
    text = "User-agent: Googlebot\nDisallow: /g\n"
    assert Robots(text).allowed("/g") is False


def test_to_dict_shape():
    data = Robots(SIMPLE).to_dict()
    assert data["rules"] == 4 and len(data["groups"]) == 2


def test_utf8_comments_do_not_break():
    text = "User-agent: *\n# 한국어 주석\nDisallow: /한글\n"
    assert Robots(text).check("/한글/x").allowed is False
