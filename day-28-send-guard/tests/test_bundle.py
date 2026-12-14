"""묶음 — 예제 전/후, 비교, 한계."""

from __future__ import annotations

import json

import pytest

from conftest import AFTER, BEFORE
from send_guard import bundle as B, rules


def test_before_bundle_shape(before_bundle):
    assert before_bundle.domain == "mochidental.kr"
    assert len(before_bundle.messages) == 2
    assert before_bundle.selectors == ["default"]
    assert before_bundle.lookalike["enabled"] is True


def test_after_bundle_shape(after_bundle):
    assert after_bundle.selectors == ["google"]
    assert after_bundle.meta["bulk"] is True


def test_before_scores_zero(before_audit):
    assert before_audit.verdict == "보류"
    assert before_audit.score == 0
    assert before_audit.counts()["block"] >= 5


def test_after_scores_hundred(after_audit):
    assert after_audit.verdict == "통과"
    assert after_audit.score == 100
    assert after_audit.counts()["block"] == 0
    assert after_audit.counts()["warn"] == 0


def test_after_findings_are_info_only(after_audit):
    assert all(rules.severity_of(f.rule) == "info" for f in after_audit.findings())


def test_parts_cover_every_section(before_audit):
    keys = set(before_audit.parts)
    for key in ("spf", "dmarc", "dkim", "mx", "lookalike"):
        assert key in keys
    assert "message:reminder.eml" in keys and "alignment:notice.eml" in keys
    assert any(key.startswith("address:") for key in keys)


def test_compare_resolves_and_introduces_nothing(before_audit, after_audit):
    diff = B.compare(before_audit, after_audit)
    assert diff["before"]["verdict"] == "보류" and diff["after"]["verdict"] == "통과"
    assert len(diff["resolved"]) >= 10
    assert diff["introduced"] == []
    assert {item["rule"] for item in diff["resolved"]} >= {
        "dmarc-p-none", "mx-cname", "spf-multiple", "spf-include-missing"}


def test_area_filter(before_audit):
    assert all(finding.area == "spf" for finding in before_audit.area("spf"))
    assert before_audit.area("spf")


def test_to_dict_has_limits_and_findings(before_audit):
    payload = before_audit.to_dict()
    assert payload["limits"] and payload["score"] == 0
    assert payload["findings"][0]["severity"] in ("block", "warn", "info")
    assert payload["bundle"]["domain"] == "mochidental.kr"


def test_audit_with_sender_ip(after_bundle):
    audit = B.audit(after_bundle, sender_ip="198.51.100.5")
    assert audit.parts["spf"].facts["eval"]["result"] == "fail"
    assert any(f.rule == "spf-sender-fail" for f in audit.findings())


def test_disable_lookalike(after_bundle):
    audit = B.audit(after_bundle, lookalike=False)
    assert "lookalike" not in audit.parts


def test_load_from_file_path():
    loaded = B.load(BEFORE / "domain.json")
    assert loaded.root == BEFORE and loaded.domain == "mochidental.kr"


def test_unknown_bundle_errors(tmp_path):
    with pytest.raises(B.BundleError):
        B.load(tmp_path)
    (tmp_path / "domain.json").write_text(json.dumps({"domain": ""}), encoding="utf-8")
    with pytest.raises(B.BundleError):
        B.load(tmp_path)
    (tmp_path / "domain.json").write_text(
        json.dumps({"domain": "example.com", "records": {}, "messages": ["nope.eml"]}),
        encoding="utf-8")
    with pytest.raises(B.BundleError):
        B.load(tmp_path)


def test_limits_text():
    assert len(B.LIMITS) >= 5
    assert any("DKIM" in item and "검증" in item for item in B.LIMITS)
