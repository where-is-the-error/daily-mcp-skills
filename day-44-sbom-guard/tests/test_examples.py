"""examples before → after — 실측 숫자를 박아 둔다."""

from __future__ import annotations

from helpers import EXAMPLES
from sbom_guard.audit import audit_bundle, compare_audits
from sbom_guard.rule_defs import HOLD, NOTE, RULES, WARN, BLOCK
from sbom_guard.sbom import load_bundle_dir


def test_before_is_hold_zero():
    r = audit_bundle(load_bundle_dir(EXAMPLES / "before"))
    assert r.score == 0 and r.verdict == "hold"
    assert r.counts == {BLOCK: 31, WARN: 49, NOTE: 42, HOLD: 0}
    assert r.rules_hit == 91
    assert len(r.findings) == 122
    assert r.stats["cyclonedx"] == 1 and r.stats["spdx"] == 1
    assert r.stats["components"] == 11 and r.stats["vulnerabilities"] == 3
    rules = {f.rule for f in r.findings}
    for key in ("doc-duplicate-key", "doc-serialnumber-invalid", "comp-purl-subpath-traversal",
                "lic-both-id-and-name", "hash-alg-not-in-spec", "dep-self-loop", "vex-id-missing",
                "spdx-version-unknown", "spdx-id-duplicate"):
        assert key in rules, key


def test_after_is_pass_100():
    r = audit_bundle(load_bundle_dir(EXAMPLES / "after"))
    assert r.score == 100 and r.verdict == "pass"
    assert r.counts == {BLOCK: 0, WARN: 0, NOTE: 1, HOLD: 0}
    assert [f.rule for f in r.findings] == ["spdx-describes-multiple"]
    assert r.stats["components"] == 5 and r.stats["vulnerabilities"] == 1


def test_compare_before_after():
    b = audit_bundle(load_bundle_dir(EXAMPLES / "before"))
    a = audit_bundle(load_bundle_dir(EXAMPLES / "after"))
    c = compare_audits(b, a)
    assert c["resolved_rule_count"] == 90
    assert c["resolved_findings"] == 121
    assert c["new_rule_count"] == 0 and c["new_findings"] == 0
    assert c["remaining_rules"] == ["spdx-describes-multiple"]
    assert c["score_before"] == 0 and c["score_after"] == 100


def test_examples_hold_no_hold_rule_expected():
    # 예제에는 XML·SPDX3 같은 hold 문서를 넣지 않았다 (hold 는 별도 테스트)
    assert RULES["doc-format-unknown"].severity == HOLD
