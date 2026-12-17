"""감사 — 점수와 판정, 전/후 비교."""

from __future__ import annotations

import pytest

from conftest import LATIN_TEXT, make_font
from font_guard import audit as audit_mod
from font_guard.audit import Audit, audit_site
from helpers import build


def site_ok(tmp_path):
    font = make_font(tmp_path / "a.woff2", text=LATIN_TEXT + "·₩", flavor="woff2")
    css = ("@font-face { font-family: 'T'; font-weight: 400; font-display: swap; "
           "src: url('fonts/a.woff2') format('woff2'); }\n"
           "body { font-family: 'T', system-ui, sans-serif; }\n")
    return build(tmp_path, css, fonts={"fonts/a.woff2": font}, text="The 0123")


def test_score_starts_from_100(tmp_path):
    audit = audit_site(site_ok(tmp_path))
    assert audit.score == 100
    assert audit.verdict == "pass"
    assert audit.counts["block"] == 0


def test_block_costs_25_and_verdict_hold(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The")
    css = ("@font-face { font-family: 'T'; font-weight: 400; font-display: swap; "
           "src: url('fonts/a.ttf') format('truetype'); }\n"
           "body { font-family: 'T', system-ui, sans-serif; }\n")
    audit = audit_site(build(tmp_path, css, fonts={"fonts/a.ttf": font}, text="The 0123"))
    assert audit.counts["block"] >= 1
    assert audit.verdict == "hold"
    assert audit.score == max(0, 100 - 25 * audit.counts["block"] - 8 * audit.counts["warn"])


def test_warn_only_is_warn_verdict():
    from font_guard.rules import Finding
    from font_guard.site import Site

    site = Site.load.__self__ if False else None  # noqa: F841  (타입 힌트용 더미)
    audit = Audit(site=None, findings=[Finding("css-no-display", "T", "x")])  # type: ignore[arg-type]
    assert audit.verdict == "warn"
    assert audit.score == 92
    assert audit.verdict_label == "주의"


def test_note_costs_nothing():
    from font_guard.rules import Finding

    audit = Audit(site=None, findings=[Finding("cov-hangul-partial", "T", "x")])  # type: ignore[arg-type]
    assert audit.score == 100
    assert audit.verdict == "pass"
    assert audit.counts["note"] == 1


def test_score_never_below_zero():
    from font_guard.rules import Finding

    findings = [Finding("cov-missing-text", f"T{i}", "x") for i in range(10)]
    audit = Audit(site=None, findings=findings)  # type: ignore[arg-type]
    assert audit.score == 0


def test_summary_fields(tmp_path):
    audit = audit_site(site_ok(tmp_path))
    summary = audit.summary()
    assert summary["score"] == audit.score
    assert summary["chars"] > 0
    assert summary["coverage_ratio"] == 1.0
    assert summary["faces"] == 1
    assert summary["loaded"] == 1


def test_of_area_and_rules_hit(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The")
    css = ("@font-face { font-family: 'T'; src: url('fonts/a.ttf'); }\n"
           "body { font-family: 'T'; }\n")
    audit = audit_site(build(tmp_path, css, fonts={"fonts/a.ttf": font}, text="The 漢"))
    areas = audit.of_area()
    assert "format" in areas or "css" in areas
    assert "cov-missing-text" in audit.rules_hit()


def test_compare(tmp_path):
    good = site_ok(tmp_path)
    (tmp_path / "before").mkdir()
    before = audit_site(build(tmp_path / "before", "@font-face { font-weight: 1; }", text="The"))
    after = audit_site(good)
    diff = before.compare(after)
    assert diff["before_score"] <= diff["after_score"]
    assert "fixed" in diff and "remaining" in diff


def test_severity_words():
    from font_guard.audit import severity_words

    assert severity_words({"block": 1, "warn": 2, "note": 3}) == "막음 1 · 주의 2 · 참고 3"


def test_report_contains_limits(tmp_path):
    from font_guard import report

    text = report.audit_report(audit_site(site_ok(tmp_path)))
    assert "판정하지 않음" in text
    assert "통과" in text


def test_report_lists_findings(tmp_path):
    from font_guard import report

    font = make_font(tmp_path / "a.ttf", text="The")
    css = ("@font-face { font-family: 'T'; src: url('fonts/a.ttf'); }\n"
           "body { font-family: 'T'; }\n")
    audit = audit_site(build(tmp_path, css, fonts={"fonts/a.ttf": font}, text="The 漢"))
    text = report.audit_report(audit)
    assert "■" in text or "▲" in text
    assert "증거" in text
    assert "영역" in report.table_report(audit)


def test_coverage_and_glyph_reports(tmp_path):
    from font_guard import report

    font = make_font(tmp_path / "a.ttf", text="The 0123")
    css = ("@font-face { font-family: 'T'; src: url('fonts/a.ttf'); }\n"
           "body { font-family: 'T', sans-serif; }\n")
    site = build(tmp_path, css, fonts={"fonts/a.ttf": font}, text="The 0123 漢")
    coverage = report.coverage_report(site)
    assert "덮음" in coverage and "그리는 폰트" in coverage
    assert "글리프" in report.glyph_report(site)
    assert "fsType" in report.license_report(site)
    assert "UPM" in report.metrics_report(site)
    assert "font-weight" in report.weight_report(site) or "CSS" in report.weight_report(site)
    assert "쓰는 글자" in report.site_report(site)


def test_font_report(tmp_path):
    from font_guard import report
    from font_guard.face import Face

    face = Face.load(make_font(tmp_path / "a.ttf", text=LATIN_TEXT + "·₩"))
    text = report.font_report(face, text="The quick 漢")
    assert "cmap" in text
    assert "덮음" in text
    assert "판정하지 않음" in text
