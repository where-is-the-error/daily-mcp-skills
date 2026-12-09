"""CLI — 종료 코드와 출력."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from index_guard.cli import main

ROOT = Path(__file__).resolve().parent.parent
BEFORE = str(ROOT / "examples" / "before")
AFTER = str(ROOT / "examples" / "after")


def test_check_before_hold(capsys):
    assert main(["check", BEFORE, "--now", "2026-12-09T01:30:00Z"]) == 2
    out = capsys.readouterr().out
    assert "점수 0/100" in out and "판정 보류" in out


def test_check_after_pass(capsys):
    assert main(["check", AFTER]) == 0
    assert "판정 통과" in capsys.readouterr().out


def test_check_json(capsys):
    assert main(["check", BEFORE, "--now", "2026-12-09T01:30:00Z", "--json"]) == 2
    data = json.loads(capsys.readouterr().out)
    assert data["score"] == 0 and data["verdict"] == "보류"
    assert data["summary"]["pages"] == 6
    assert any(f["rule"] == "robots-blocks-sitemap-url" for f in data["findings"])


def test_check_limit_zero(capsys):
    main(["check", BEFORE, "--limit", "0"])
    assert "외 " in capsys.readouterr().out


def test_check_missing_path(capsys):
    assert main(["check", "/no/such/site"]) == 4
    assert "오류" in capsys.readouterr().err


def test_resolve_indexable(capsys):
    assert main(["resolve", AFTER, "https://blog.example.com/entry/apple-ai"]) == 0
    assert "색인 가능" in capsys.readouterr().out


def test_resolve_blocked(capsys):
    assert main(["resolve", BEFORE, "https://blog.example.com/guestbook"]) == 3
    assert "색인 불가" in capsys.readouterr().out


def test_resolve_json(capsys):
    assert main(["resolve", AFTER, "https://blog.example.com/entry/apple-ai", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["url"].startswith("https://") and "steps" in data


def test_sitemaps(capsys):
    assert main(["sitemaps", BEFORE]) == 0
    assert "sitemap-posts.xml" in capsys.readouterr().out


def test_robots(capsys):
    assert main(["robots", BEFORE, "--url", "/guestbook"]) == 0
    assert "차단" in capsys.readouterr().out


def test_entities(capsys):
    assert main(["entities", BEFORE]) == 0
    assert "BlogPosting" in capsys.readouterr().out


def test_cross(capsys):
    assert main(["cross", AFTER]) == 0
    assert "BlogPosting" in capsys.readouterr().out


def test_compare(capsys):
    assert main(["compare", BEFORE, AFTER]) == 0
    assert "0 → 100" in capsys.readouterr().out


def test_fix_plan(capsys):
    assert main(["fix-plan", BEFORE, "--now", "2026-12-09T01:30:00Z"]) in (1, 2)
    assert "고칠 순서" in capsys.readouterr().out


def test_rules(capsys):
    assert main(["rules", "--area", "연결"]) == 0
    assert "cross-sitemap-not-canonical" in capsys.readouterr().out


def test_explain(capsys):
    assert main(["explain", "sitemap-html"]) == 0
    assert "왜:" in capsys.readouterr().out


def test_explain_unknown(capsys):
    assert main(["explain", "no-such-rule"]) == 4


def test_overview(capsys):
    assert main(["overview", AFTER]) == 0
    out = capsys.readouterr().out
    assert "922" not in out and "932" in out


def test_validate_good(tmp_path, capsys):
    path = tmp_path / "a.json"
    path.write_text(json.dumps({"@context": "https://schema.org", "@type": "Article",
                                "headline": "가", "image": "https://e.com/i.png",
                                "datePublished": "2026-12-09",
                                "author": {"@type": "Person", "name": "김"}}), encoding="utf-8")
    assert main(["validate", str(path)]) == 0
    assert "문제 0건" in capsys.readouterr().out


def test_validate_bad(tmp_path, capsys):
    path = tmp_path / "a.json"
    path.write_text(json.dumps({"@type": "BlogPostng"}), encoding="utf-8")
    assert main(["validate", str(path)]) == 2
    assert "jsonld-unknown-type" in capsys.readouterr().out


def test_validate_broken_json(tmp_path, capsys):
    path = tmp_path / "a.json"
    path.write_text('{"@type": }', encoding="utf-8")
    assert main(["validate", str(path)]) == 2
    assert "JSON 파싱 실패" in capsys.readouterr().out


def test_no_command_prints_help(capsys):
    assert main([]) == 0
    assert "index-guard" in capsys.readouterr().out


def test_check_with_host_override(capsys):
    assert main(["check", AFTER, "--host", "blog.example.com"]) == 0
