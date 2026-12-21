"""보고서 — 사람이 읽는 글, JSON, 값 가림, 한계 문구."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import AT, HOST, ORIGIN, SCHEME, make_audit

from headers_guard import audit as audit_mod
from headers_guard import fix, report
from headers_guard.audit import audit_file

ROOT = Path(__file__).resolve().parents[1]
BEFORE = ROOT / "examples/before/headers-bad.txt"
AFTER = ROOT / "examples/after/headers-good.txt"
CTX = dict(host=HOST, scheme=SCHEME, origin=ORIGIN, now=AT)


def test_summary_header_group_table():
    a = audit_file(BEFORE, **CTX)
    assert report.summary(a).startswith("점수 0/100 · 판정 보류")
    head = report.header(a)
    assert "headers-bad.txt" in head and "호스트 shop.example.com" in head and "스킴 https" in head
    assert "2026-12-22T00:00:00Z" in head
    table = report.group_table(a)
    assert "CSP" in table and "쿠키" in table and "막음" in table


def test_findings_limit_and_groups():
    a = audit_file(BEFORE, **CTX)
    text = report.findings(a, limit=1)
    assert "[csp-unsafe-inline-script]" in text and "건 더" in text
    assert "할 일" in text
    only_cookie = report.findings(a, groups=["cookie"], limit=20)
    assert "cookie-missing-secure" in only_cookie and "csp-" not in only_cookie
    blocks = report.findings(a, severity="block", limit=20)
    assert "■" in blocks and "▲ [" not in blocks
    clean = audit_file(AFTER, **CTX)
    assert report.findings(clean) == "걸린 것이 없습니다."
    assert "고칠 것 없음" in report.first_advice(clean)


def test_csp_text_after_and_before():
    after = audit_file(AFTER, **CTX)
    text = report.csp_text(after)
    assert "집행 정책 1개" in text and "script-src:" in text and "결론" in text
    assert "스크립트 'unsafe-inline' 유효: 아니오" in text
    assert "object-src 'none' 으로 차단: 예" in text
    assert "report-uri/report-to: 있음" in text
    before = audit_file(BEFORE, **CTX)
    btext = report.csp_text(before)
    assert "스크립트 'unsafe-inline' 유효: 예" in btext
    assert "스크립트 *·스킴 전체 허용: 예" in btext


def test_csp_text_no_csp_and_report_only():
    a = make_audit(remove=["Content-Security-Policy"])
    assert "Content-Security-Policy 헤더가 없습니다" in report.csp_text(a)
    b = make_audit(remove=["Content-Security-Policy"],
                   add=[("Content-Security-Policy-Report-Only", "default-src 'none'; script-src 'self'")])
    text = report.csp_text(b)
    assert "Report-Only 정책 1개" in text and "막지 않습니다" in text
    assert "집행 중인 CSP 가 없습니다" in report.csp_effective_text(b)


def test_csp_effective_text_shows_fallback_and_intersection():
    a = make_audit(overrides={"Content-Security-Policy": "default-src 'self'; script-src-elem 'self'"})
    text = report.csp_effective_text(a, "script-src-elem")
    assert "script-src-elem → default-src" not in text  # script-src-elem 는 직접 있다
    assert "정책 #1: script-src-elem =" in text
    b = make_audit(overrides={"Content-Security-Policy": "default-src 'self'"})
    assert "script-src-elem → default-src" in report.csp_effective_text(b, "script-src-elem")
    c = make_audit(overrides={"Content-Security-Policy": ["script-src 'self'", "script-src 'unsafe-inline'"]})
    out = report.csp_effective_text(c, "script-src")
    assert "정책 #2" in out and "교집합" in out
    assert "'unsafe-inline' 유효=아니오" in out


def test_hsts_text():
    a = audit_file(BEFORE, **CTX)
    text = report.hsts_text(a)
    assert "max-age 300초" in text and "includeSubDomains 없음" in text
    b = make_audit(remove=["Strict-Transport-Security"])
    assert "헤더가 없습니다" in report.hsts_text(b)
    c = make_audit(overrides={"Strict-Transport-Security":
                              ["max-age=31536000; includeSubDomains; preload",
                               "max-age=31536000; includeSubDomains; preload"]})
    assert "헤더가 두 번 이상" in report.hsts_text(c)


def test_cookie_text_never_leaks_value_and_to_json_masks():
    a = audit_file(BEFORE, **CTX)
    text = report.cookie_text(a)
    assert "session_id" in text and "«6자 가림»" in text
    assert "abc123" not in text
    data = json.loads(report.to_json(a))
    assert data["cookies"][0]["name"] == "session_id" and data["cookies"][0]["value_len"] == 6
    assert "abc123" not in report.to_json(a)
    assert report.cookie_text(audit_file(AFTER, **CTX)).startswith("Set-Cookie 1개")


def test_frame_browser_cors_disclosure_texts():
    a = audit_file(BEFORE, **CTX)
    assert "ALLOW-FROM" in report.frame_text(a) and "CSP frame-ancestors: *" in report.frame_text(a)
    browser = report.browser_text(a)
    assert "unsafe-url" in browser and "Permissions-Policy: (없음)" in browser and "COOP: (없음)" in browser
    cors = report.cors_text(a)
    assert "Access-Control-Allow-Origin: *" in cors and "브라우저가 응답을 거부" in cors
    disc = report.disclosure_text(a)
    assert "nginx/1.18.0" in disc and "X-XSS-Protection: 1; mode=block" in disc
    clean = audit_file(AFTER, **CTX)
    assert "CORS 헤더가 없습니다" in report.cors_text(clean)


def test_header_detail_and_missing():
    a = audit_file(BEFORE, **CTX)
    assert "default-src 'self' https:" in report.header_detail(a, "Content-Security-Policy")
    cookie = report.header_detail(a, "set-cookie")
    assert "session_id" in cookie and "abc123" not in cookie
    with pytest.raises(ValueError):
        report.header_detail(a, "x-none")


def test_fix_actions_text():
    a = audit_file(BEFORE, **CTX)
    text = report.fix_actions_text(a)
    assert "[자동]" in text and "[사람]" in text
    assert "cookie-missing-secure" in text and "csp-unsafe-inline-script" in text
    clean = audit_file(AFTER, **CTX)
    assert "(없음)" in report.fix_actions_text(clean)


def test_fix_result_text_and_compare_text(tmp_path):
    before = audit_file(BEFORE, **CTX)
    after = audit_file(AFTER, **CTX)
    res = fix.fix_headers(before, tmp_path / "out.txt", csp=after.hs.first("content-security-policy"))
    ftext = report.fix_result_text(res)
    assert "판정 보류 → 통과" in ftext and "자동으로 바꾼 것" in ftext and "해결" in ftext
    ctext = report.compare_text(fix.compare_audits(before, after))
    assert "before 0/100 보류" in ctext and "after 100/100 통과" in ctext


def test_to_json_shape_and_limits():
    a = audit_file(BEFORE, **CTX)
    data = json.loads(report.to_json(a))
    assert data["score"] == 0 and data["verdict"] == "hold"
    assert data["csp"]["enforcing_policies"] == 1
    assert data["hsts"]["max_age"] == 300
    assert data["findings"] and data["findings"][0]["owasp"].startswith("A")
    assert "한계" in data["limits"]


def test_overview_text_lists_counts_and_limits():
    text = report.overview_text()
    assert "headers-guard" in text and "규칙 116종" in text and "툴 21개" in text
    assert "한계" in text and "Set-Cookie" in text and "폴백" in text
    assert report.LIMITS in text
