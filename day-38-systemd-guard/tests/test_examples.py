"""예제 — before 0/100 보류 → after(drop-in) 100/100 통과."""

from __future__ import annotations

from pathlib import Path

from systemd_guard import audit, bundle as B, rules

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _bundle(with_after: bool = False) -> B.Bundle:
    b = B.Bundle()
    B.load_unit(b, EXAMPLES / "before/webhook-relay.service")
    if with_after:
        B.load_dropin(b, EXAMPLES / "after/webhook-relay.service.d/99-systemd-guard.conf")
    return b


def test_before_is_hold_zero_with_blocks():
    result = audit.audit_bundle(_bundle())
    assert result.score == 0 and result.verdict == "hold"
    blocks = {f.rule for f in result.blocks}
    assert {"svc-user-missing", "svc-environment-secret", "svc-restartsec-low",
            "svc-killmode-none", "cap-bounding-dangerous"} <= blocks
    assert len(blocks) == 5


def test_after_dropin_is_pass_100():
    result = audit.audit_bundle(_bundle(with_after=True))
    assert result.score == 100 and result.verdict == "pass"
    assert result.blocks == [] and result.warns == []
    notes = {f.rule for f in result.notes}
    assert notes == {"dep-network-target-only", "struct-documentation-missing"}


def test_after_dropin_effective_reflects_override():
    b = _bundle(with_after=True)
    eff = b.effective()
    assert eff.get("User") == "webhook" and eff.get("Group") == "webhook"
    assert eff.get("Restart") == "on-failure" and eff.get("RestartSec") == "5s"
    assert eff.get("KillMode") == "control-group"
    assert eff.get("CapabilityBoundingSet") is None
    assert eff.words("CapabilityBoundingSet") == []
    assert eff.words("Environment") == ["PORT=8080"]
    assert eff.get("NoNewPrivileges") == "yes"
    assert eff.get("ProtectSystem") == "strict"


def test_after_covers_many_areas():
    before = audit.audit_bundle(_bundle())
    after = audit.audit_bundle(_bundle(with_after=True))
    areas = {rules.RULES[r].area for r in before.rules_hit}
    assert {"structure", "service", "sandbox", "capability", "resource",
            "logging", "dependency"} <= areas
    assert len(audit.compare_audits(before, after)["resolved"]) == 35


def test_examples_readme_exists():
    text = (EXAMPLES / "README.md").read_text(encoding="utf-8")
    assert "webhook-relay.service" in text and "99-systemd-guard.conf" in text
