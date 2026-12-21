"""고치기 — 안전한 보정만 새 파일에, 원본 덮어쓰기 거부, 다시 재서 전/후 비교."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import AT, HOST, ORIGIN, SCHEME, codes, make_audit

from headers_guard import fix, report
from headers_guard.audit import audit_file, audit_text

ROOT = Path(__file__).resolve().parents[1]
BEFORE = ROOT / "examples/before/headers-bad.txt"
AFTER = ROOT / "examples/after/headers-good.txt"
CTX = dict(host=HOST, scheme=SCHEME, origin=ORIGIN, now=AT)


def test_fix_before_with_csp_reaches_100_pass(tmp_path):
    before = audit_file(BEFORE, **CTX)
    after_example = audit_file(AFTER, **CTX)
    csp = after_example.hs.first("content-security-policy")
    out = tmp_path / "fixed.txt"
    res = fix.fix_headers(before, out, csp=csp)
    assert res.csp_supplied is True
    assert res.before.score == 0 and res.after.score == 100
    assert res.after.verdict == "pass"
    assert res.after.counts()["block"] == 0 and res.after.counts()["warn"] == 0
    assert out.exists()
    text = out.read_text(encoding="utf-8")
    assert "Server:" not in text and "X-Powered-By" not in text
    assert "X-XSS-Protection" not in text and "Feature-Policy" not in text and "Expect-CT" not in text
    assert "Strict-Transport-Security: max-age=31536000; includeSubDomains; preload" in text
    assert "X-Frame-Options: DENY" in text
    assert "X-Content-Type-Options: nosniff" in text
    assert "Referrer-Policy: strict-origin-when-cross-origin" in text
    assert "Access-Control-Allow-Credentials" not in text
    assert "Cache-Control: private, no-store" in text
    cookie_line = next(line for line in text.splitlines() if line.startswith("Set-Cookie:"))
    assert "Secure" in cookie_line and "HttpOnly" in cookie_line and "SameSite=Lax" in cookie_line
    assert "abc123" in cookie_line  # 쿠키 값은 배포용 파일에 그대로 남는다
    assert "csp-unsafe-inline-script" in res.applied[0] or any("Content-Security-Policy" in a for a in res.applied)
    resolved = fix.compare_audits(res.before, res.after).resolved
    assert "csp-unsafe-inline-script" in resolved and "cookie-missing-secure" in resolved
    assert res.after.findings  # 남은 참고(coop 등)는 정직하게 남는다
    assert all(f.severity == "info" for f in res.after.findings)


def test_fix_without_csp_leaves_csp_for_human(tmp_path):
    before = audit_file(BEFORE, **CTX)
    res = fix.fix_headers(before, tmp_path / "k.txt")
    assert res.csp_supplied is False
    c = codes(res.after)
    assert "csp-unsafe-inline-script" in c and "csp-wildcard-script" in c
    assert "disc-server-version" not in c and "cookie-missing-secure" not in c
    assert res.after.score < 100
    assert "csp" in " ".join(res.manual) or res.manual


def test_fix_refuses_existing_overwrite_and_source(tmp_path):
    src = tmp_path / "bad.txt"
    src.write_text(BEFORE.read_text(encoding="utf-8"), encoding="utf-8")
    before = audit_file(src, **CTX)
    res = fix.fix_headers(before, tmp_path / "good.txt")
    assert res.out_path.endswith("good.txt")
    with pytest.raises(FileExistsError):
        fix.fix_headers(before, tmp_path / "good.txt")
    with pytest.raises(ValueError):
        fix.fix_headers(before, src)
    with pytest.raises(ValueError):
        fix.fix_headers(before, tmp_path / "out.exe")
    again = fix.fix_headers(before, tmp_path / "good.txt", overwrite=True)
    assert again.after.score == res.after.score


def test_fix_clean_audit_changes_nothing():
    clean = make_audit()
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "clean.txt"
        res = fix.fix_headers(clean, path)
        assert res.applied == []
        assert res.after.score == 100 and res.after.findings == []
        assert len(fix.compare_audits(clean, res.after).resolved) == 0


def test_fix_cookie_prefix_and_samesite_invalid(tmp_path):
    a = make_audit(overrides={"Set-Cookie": "__Host-sid=abc; Domain=example.com; SameSite=Weird; Path=/x"})
    res = fix.fix_headers(a, tmp_path / "c.txt")
    line = next(x for x in (tmp_path / "c.txt").read_text().splitlines() if x.startswith("Set-Cookie:"))
    assert "__Host-sid=abc" in line and "Secure" in line and "HttpOnly" in line
    assert "Path=/" in line and "Path=/x" not in line
    assert "Domain=" not in line
    assert "SameSite=Lax" in line
    c = codes(res.after)
    assert "cookie-prefix-host-violation" not in c and "cookie-samesite-invalid" not in c
    assert "cookie-domain-leading-dot" not in c


def test_fix_cors_cleanup(tmp_path):
    a = make_audit(add=[("Access-Control-Allow-Origin", ["null", "*"]),
                        ("Access-Control-Allow-Credentials", "true")])
    res = fix.fix_headers(a, tmp_path / "cors.txt")
    text = (tmp_path / "cors.txt").read_text()
    assert "null" not in text.split("Access-Control-Allow-Origin:", 1)[1].splitlines()[0]
    assert "Access-Control-Allow-Credentials" not in text
    c = codes(res.after)
    assert "cors-null-origin" not in c and "cors-wildcard-with-credentials" not in c
    assert "cors-multiple-acao" not in c


def test_fix_hsts_skipped_on_http_context(tmp_path):
    a = make_audit(remove=["Strict-Transport-Security"], ctx={"scheme": "http"})
    res = fix.fix_headers(a, tmp_path / "http.txt")
    assert "Strict-Transport-Security" not in (tmp_path / "http.txt").read_text()
    assert "hsts-missing" in codes(res.after)


def test_fix_malformed_lines_and_fold_are_dropped_by_rewrite(tmp_path):
    raw = "HTTP/1.1 200 OK\nX-A: one\n  two\nnot a header\nX-B: 3\n"
    a = audit_text(raw, host=HOST, scheme=SCHEME)
    assert "parse-malformed-line" in codes(a) and "parse-obs-fold" in codes(a)
    res = fix.fix_headers(a, tmp_path / "clean.txt")
    text = (tmp_path / "clean.txt").read_text()
    assert "X-A: one two" in text and "not a header" not in text
    c = codes(res.after)
    assert "parse-malformed-line" not in c and "parse-obs-fold" not in c


def test_compare_audits_before_after():
    before = audit_file(BEFORE, **CTX)
    after = audit_file(AFTER, **CTX)
    cmp_ = fix.compare_audits(before, after)
    assert len(cmp_.resolved) == 32 and cmp_.remaining == [] and cmp_.added == []
    text = report.compare_text(cmp_)
    assert "before 0/100 보류" in text and "after 100/100 통과" in text
    assert "해결 32개" in text and "헤더 제거: access-control-allow-credentials" in text
    assert "content-security-policy" in cmp_.headers_changed
    assert "permissions-policy" in cmp_.headers_added
