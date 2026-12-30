"""SPDX 라이선스 식 파서 — 문법·폐기 id·의무 갈래(OR)·교체."""

from __future__ import annotations

import pytest

from sbom_guard.spdx_expr import (classify_license, parse_expression, rewrite_deprecated,
                                  tokenize)


def test_simple():
    r = parse_expression("MIT")
    assert r.valid and r.ids == ["MIT"] and not r.deprecated
    assert r.required_classes == {"permissive"}


def test_or_not_required_copyleft():
    r = parse_expression("GPL-2.0+ OR MIT")
    assert r.valid and "MIT" in r.ids
    assert r.required_classes == set()   # MIT 쪽을 고를 수 있다


def test_and_requires_copyleft():
    r = parse_expression("GPL-3.0-only AND MIT")
    assert r.valid and "strong-copyleft" in r.required_classes


def test_or_where_both_branches_copyleft():
    r = parse_expression("GPL-2.0-only OR GPL-3.0-only")
    assert "strong-copyleft" in r.required_classes


def test_agpl_network():
    r = parse_expression("AGPL-3.0-or-later")
    assert "network-copyleft" in r.required_classes


def test_parentheses_precedence():
    r = parse_expression("MIT AND (Apache-2.0 OR GPL-2.0-only)")
    assert r.valid
    assert r.required_classes == {"permissive"}  # MIT AND (Apache OR GPL) → MIT 쪽은 반드시


def test_with_exception():
    r = parse_expression("GPL-2.0-only WITH Classpath-exception-2.0")
    assert r.valid and r.exceptions == ["Classpath-exception-2.0"] and r.required_classes == {"strong-copyleft"}


def test_unknown_exception():
    r = parse_expression("GPL-2.0-only WITH Bogus-exception")
    assert r.valid and r.unknown_exceptions == ["Bogus-exception"]


def test_unknown_id():
    r = parse_expression("MIT OR FooBar-1.0")
    assert r.valid and r.unknown_ids == ["FooBar-1.0"]


def test_deprecated_ids():
    r = parse_expression("GPL-2.0+")
    assert r.valid and r.deprecated == ["GPL-2.0+"]
    r2 = parse_expression("GPL-3.0")
    assert r2.deprecated == ["GPL-3.0"]


def test_license_ref_and_document_ref():
    r = parse_expression("LicenseRef-Acme-1.0 OR DocumentRef-x:LicenseRef-y")
    assert r.valid and len(r.licenserefs) == 2 and r.unknown_ids == []


def test_noassertion_standalone():
    r = parse_expression("NOASSERTION")
    assert r.valid and r.noassertion
    r2 = parse_expression("NONE")
    assert r2.valid and r2.noassertion


def test_noassertion_inside_expression_invalid():
    r = parse_expression("MIT OR NOASSERTION")
    assert not r.valid


def test_mixed_ops_without_parens():
    r = parse_expression("MIT OR Apache-2.0 AND GPL-3.0-only")
    assert r.valid and r.mixed_ops_unparenthesized


def test_mixed_ops_with_parens_ok():
    r = parse_expression("MIT OR (Apache-2.0 AND GPL-3.0-only)")
    assert r.valid and not r.mixed_ops_unparenthesized


@pytest.mark.parametrize("bad", [
    "", "   ", "MIT OR", "AND MIT", "(MIT", "MIT)", "MIT/Apache-2.0", "MIT Apache-2.0",
    "MIT AND AND Apache-2.0", "WITH Classpath-exception-2.0",
])
def test_invalid_expressions(bad):
    r = parse_expression(bad)
    assert not r.valid and r.error


def test_lowercase_hint():
    r = parse_expression("mit")
    assert not r.valid and "MIT" in r.error


def test_tokenize_keywords_case_sensitive():
    toks = tokenize("MIT and Apache-2.0")
    assert [t.kind for t in toks] == ["ID", "ID", "ID"]   # 소문자 and 는 키워드가 아니다


@pytest.mark.parametrize("expr,expect", [
    ("GPL-2.0+ OR MIT", "GPL-2.0-or-later OR MIT"),
    ("GPL-2.0", "GPL-2.0-only"),
    ("LGPL-2.1+ AND MIT", "LGPL-2.1-or-later AND MIT"),
    ("GPL-2.0-with-classpath-exception", "GPL-2.0-only WITH Classpath-exception-2.0"),
    ("GPL-3.0+ WITH GCC-exception-3.1", "GPL-3.0-or-later WITH GCC-exception-3.1"),
    ("MIT OR Apache-2.0", "MIT OR Apache-2.0"),
])
def test_rewrite_deprecated(expr, expect):
    new, changed = rewrite_deprecated(expr)
    assert new == expect
    if expr != expect:
        assert changed
        assert parse_expression(new).valid


def test_rewrite_preserves_spacing():
    new, _ = rewrite_deprecated("GPL-2.0  OR   MIT")
    assert new == "GPL-2.0-only  OR   MIT"


@pytest.mark.parametrize("lid,cls", [
    ("MIT", "permissive"),
    ("Apache-2.0", "permissive"),
    ("MPL-2.0", "weak-copyleft"),
    ("LGPL-3.0-only", "weak-copyleft"),
    ("GPL-3.0-only", "strong-copyleft"),
    ("AGPL-3.0-only", "network-copyleft"),
    ("SSPL-1.0", "network-copyleft"),
    ("BUSL-1.1", "restricted"),
    ("CC-BY-NC-4.0", "restricted"),
    ("LicenseRef-Custom", "custom"),
    ("NOASSERTION", "unknown"),
])
def test_classify(lid, cls):
    assert classify_license(lid) == cls


def test_differential_against_license_expression():
    lic = pytest.importorskip("license_expression")
    licensing = lic.get_spdx_licensing()
    # LicenseRef-… 는 SPDX 는 허용하지만 license-expression 의 validate=True 는 등록 안 된 기호로
    # 거부하므로 여기서 견주지 않는다 (test_license_ref_and_document_ref 가 따로 본다).
    samples = [
        "MIT", "Apache-2.0", "GPL-2.0+ OR MIT", "MIT AND (Apache-2.0 OR GPL-2.0-only)",
        "GPL-2.0-only WITH Classpath-exception-2.0",
        "MIT/Apache-2.0", "MIT OR", "(MIT", "MIT OR Apache-2.0 AND GPL-3.0-only",
    ]
    for s in samples:
        ours = parse_expression(s).valid
        try:
            licensing.parse(s, validate=True)
            ref = True
        except Exception:
            ref = False
        assert ours == ref, f"{s!r}: ours={ours} ref={ref}"
