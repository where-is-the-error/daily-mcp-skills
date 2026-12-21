"""examples/ — before → after 가 실제로 0 → 100 이 되고, 사례 파일마다 의도한 규칙이 걸린다."""

from __future__ import annotations

from pathlib import Path

from conftest import AT, HOST, ORIGIN, SCHEME, codes

from headers_guard import fix
from headers_guard.audit import audit_file

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
CTX = dict(host=HOST, scheme=SCHEME, origin=ORIGIN, now=AT)


def test_before_to_after_by_fix_and_compare():
    before = audit_file(EX / "before/headers-bad.txt", **CTX)
    after = audit_file(EX / "after/headers-good.txt", **CTX)
    assert before.score == 0 and before.verdict == "hold"
    assert after.score == 100 and after.verdict == "pass" and after.findings == []
    cmp_ = fix.compare_audits(before, after)
    assert len(cmp_.resolved) == 32 and cmp_.remaining == [] and cmp_.added == []


def test_example_cases_each_trigger_expected_rules():
    expectations = {
        "cases/csp-unsafe-inline.txt": {"csp-unsafe-inline-script", "csp-unsafe-inline-style"},
        "cases/hsts-short.txt": {"hsts-max-age-short", "hsts-preload-missing"},
        "cases/cookie-host.txt": {"cookie-prefix-host-violation", "cookie-prefix-secure-missing",
                                  "cookie-domain-public-suffix", "cookie-samesite-none-without-secure",
                                  "cookie-lifetime-over-400d", "cookie-samesite-none"},
        "cases/cors-reflect.txt": {"cors-reflected-origin", "cors-missing-vary-origin",
                                   "cors-wildcard-methods-credentials", "cors-wildcard-headers-credentials"},
        "cases/report-only.txt": {"csp-report-only-only"},
        "cases/csp-nonce-strict.txt": {"csp-unsafe-inline-ignored"},
    }
    for rel, expected in expectations.items():
        audit = audit_file(EX / rel, **CTX)
        found = codes(audit)
        missing = expected - found
        assert not missing, f"{rel}: {missing} 미발생 ({sorted(found)})"


def test_nonce_strict_case_does_not_flag_unsafe_inline_or_wildcard():
    audit = audit_file(EX / "cases/csp-nonce-strict.txt", **CTX)
    c = codes(audit)
    assert "csp-unsafe-inline-script" not in c
    assert "csp-wildcard-script" not in c
    assert "csp-unsafe-inline-ignored" in c


def test_redirect_chain_uses_last_block():
    audit = audit_file(EX / "cases/redirect-chain.txt", **CTX)
    c = codes(audit)
    assert "parse-multiple-blocks" in c
    assert "disc-x-powered-by" not in c  # 301 블록의 헤더는 보지 않는다
    assert "hsts-missing" not in c
    assert audit.hs.blocks == 2


def test_json_case_parses_and_scores_100():
    audit = audit_file(EX / "cases/headers.json", **CTX)
    assert audit.hs.source_format == "json"
    assert audit.score == 100 and audit.verdict == "pass"
    assert audit.findings == []


def test_examples_directory_layout():
    assert (EX / "before/headers-bad.txt").exists()
    assert (EX / "after/headers-good.txt").exists()
    assert len(list((EX / "cases").glob("*"))) >= 7
