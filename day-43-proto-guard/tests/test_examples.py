"""examples before → after 실측 고정값."""

from __future__ import annotations

from helpers import EXAMPLES, audit_of
from proto_guard.audit import audit_bundle
from proto_guard.bundle import load_bundle_dir
from proto_guard.diff import diff_bundle


def _bundle(name: str):
    return load_bundle_dir(EXAMPLES / name)


def test_baseline_is_clean():
    from proto_guard.bundle import build
    bundle = _bundle("before/baseline")
    bundle.baseline_sources = dict(bundle.sources)
    build(bundle)
    res = audit_bundle(bundle)
    assert res.score == 100 and res.verdict == "pass"
    assert res.counts["block"] == 0 and res.counts["warn"] == 0
    assert res.counts["note"] == 6
    diff = diff_bundle(bundle)
    assert (diff.breaking, diff.dangerous, diff.compatible) == (0, 0, 0)


def test_before_numbers():
    res = audit_bundle(_bundle("before"))
    assert res.score == 0 and res.verdict == "hold"
    assert res.counts == {"block": 64, "warn": 34, "note": 31, "hold": 0}
    assert res.rules_hit == 80
    assert (res.diff.breaking, res.diff.dangerous, res.diff.compatible) == (20, 8, 19)
    rules = {f.rule for f in res.findings}
    for expected in ("diff-field-number-reused", "diff-field-type-breaking", "diff-reserved-number-reused",
                     "diff-method-streaming-changed", "diff-enum-zero-changed", "aip-timestamp-type",
                     "field-repeated-in-oneof", "json-name-collision", "rpc-http-body-on-get",
                     "oneof-empty", "enum-value-number-duplicate", "import-unused", "import-not-found"):
        assert expected in rules, expected


def test_after_numbers():
    res = audit_bundle(_bundle("after"))
    assert res.score == 100 and res.verdict == "pass"
    assert res.counts == {"block": 0, "warn": 0, "note": 16, "hold": 0}
    assert res.rules_hit == 4
    assert (res.diff.breaking, res.diff.dangerous, res.diff.compatible) == (0, 0, 14)
    assert all(f.severity == "note" for f in res.findings)
    rules = {f.rule for f in res.findings}
    assert rules == {"diff-field-added", "diff-method-added", "diff-symbol-added", "json-int64-string"}


def test_before_after_resolved_rules_span_areas():
    before = {f.rule for f in audit_bundle(_bundle("before")).findings}
    after = {f.rule for f in audit_bundle(_bundle("after")).findings}
    resolved = before - after
    assert len(resolved) == 76  # before 80종 중 after 에도 남는 4종(노트)을 뺀 것
    assert "diff-field-removed-unreserved" in resolved
    assert "aip-update-mask-type" in resolved
    assert "rpc-duplicate-name" in resolved


def test_examples_have_equal_baselines():
    for name in ("before", "after"):
        base = (EXAMPLES / name / "baseline/protos/acme/library/v1/library.proto").read_text()
        assert "legacy_shelf" in base and "reserved 50 to 60;" in base


def test_caption_has_no_school_name():
    caption = EXAMPLES.parent / "instagram-caption.md"
    if caption.exists():
        text = caption.read_text(encoding="utf-8")
        assert "동양미래대학교" not in text and "동양미래" not in text
        assert "#동양" not in text
