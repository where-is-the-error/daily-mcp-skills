"""고치기 — drop-in·새 유닛 쓰기, 원본 불변, 덮어쓰기 거부, 다시 채점."""

from __future__ import annotations

from pathlib import Path

import pytest

import testkit as K
from systemd_guard import audit, bundle as B, fix, unitfile as U

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def before_bundle() -> B.Bundle:
    b = B.Bundle()
    B.load_unit(b, EXAMPLES / "before/webhook-relay.service")
    return b


def test_build_dropin_contains_hardening_and_no_secret():
    b = before_bundle()
    result = audit.audit_bundle(b)
    text, auto = fix.build_dropin(b, result, user="webhook", group="webhook", memory_max="512M")
    assert "User=webhook" in text and "Group=webhook" in text
    assert "NoNewPrivileges=yes" in text and "ProtectSystem=strict" in text
    assert "MemoryMax=512M" in text and "LimitNOFILE=4096" in text
    assert "KillMode=control-group" in text and "UMask=0027" in text
    assert "CapabilityBoundingSet=" in text
    assert "CAP_SYS_ADMIN" not in text
    assert "sk-live-EXAMPLE" not in text
    assert "Environment=PORT=8080" in text
    assert any("Environment= (비밀 항목 제거)" in a for a in auto)
    # 원본 묶음은 그대로
    assert b.dropins == []


def test_build_dropin_without_user_does_not_invent_account():
    b = before_bundle()
    result = audit.audit_bundle(b)
    text, _ = fix.build_dropin(b, result, user=None, group=None)
    assert "User=" not in text and "Group=" not in text


def test_build_dropin_without_deny_write_execute():
    b = before_bundle()
    result = audit.audit_bundle(b)
    text, _ = fix.build_dropin(b, result, user="webhook", group="webhook", deny_write_execute=False)
    assert "\nMemoryDenyWriteExecute=" not in text


def test_write_hardened_dropin_before_after(tmp_path):
    b = before_bundle()
    before_text = (EXAMPLES / "before/webhook-relay.service").read_text(encoding="utf-8")
    result = audit.audit_bundle(b)
    out_path = tmp_path / "webhook-relay.service.d" / "99-systemd-guard.conf"
    out = fix.write_hardened_dropin(b, result, out_path, user="webhook", group="webhook",
                                    memory_max="512M")
    assert out_path.exists()
    assert out["before"].score == 0 and out["before"].verdict == "hold"
    assert out["after"].score == 100 and out["after"].verdict == "pass"
    assert (EXAMPLES / "before/webhook-relay.service").read_text(encoding="utf-8") == before_text
    assert b.dropins == []
    cmp = audit.compare_audits(out["before"], out["after"])
    assert "svc-user-missing" in cmp["resolved"] and cmp["new"] == []
    assert set(cmp["remaining"]) <= {"dep-network-target-only", "struct-documentation-missing"}


def test_write_hardened_dropin_refuses_existing_and_original(tmp_path):
    b = before_bundle()
    result = audit.audit_bundle(b)
    target = tmp_path / "99-systemd-guard.conf"
    fix.write_hardened_dropin(b, result, target, user="webhook", group="webhook")
    with pytest.raises(FileExistsError):
        fix.write_hardened_dropin(b, result, target, user="webhook", group="webhook")
    out = fix.write_hardened_dropin(b, result, target, user="webhook", group="webhook", overwrite=True)
    assert out["after"].verdict == "pass"
    with pytest.raises(ValueError):
        fix.write_hardened_dropin(b, result, EXAMPLES / "before/webhook-relay.service",
                                  user="webhook", group="webhook", overwrite=True)
    with pytest.raises(ValueError):
        fix.write_hardened_dropin(b, result, tmp_path / "x.md", user="webhook", group="webhook")


def test_write_hardened_unit_full(tmp_path):
    b = before_bundle()
    before_text = (EXAMPLES / "before/webhook-relay.service").read_text(encoding="utf-8")
    result = audit.audit_bundle(b)
    out_path = tmp_path / "webhook-relay.service"
    out = fix.write_hardened_unit(b, result, out_path, user="webhook", group="webhook",
                                  memory_max="512M")
    assert out["after"].score == 100 and out["after"].verdict == "pass"
    text = out_path.read_text(encoding="utf-8")
    assert "User=webhook" in text and "SystemCallFilter=@system-service" in text
    assert "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6" in text
    assert "sk-live-EXAMPLE" not in text
    assert "Environment=PORT=8080" in text
    assert "[Install]" in text and "WantedBy=multi-user.target" in text
    assert (EXAMPLES / "before/webhook-relay.service").read_text(encoding="utf-8") == before_text
    # 쓴 파일을 다시 읽어도 100
    rb = B.Bundle()
    B.load_unit(rb, out_path)
    assert audit.audit_bundle(rb).score == 100


def test_reaudit_with_dropin_is_pure():
    b = before_bundle()
    result = audit.audit_bundle(b)
    text, _ = fix.build_dropin(b, result, user="webhook", group="webhook")
    after = fix.reaudit_with_dropin(b, text)
    assert after.score == 100 and b.dropins == []


def test_harden_plan_lists_auto_and_human():
    b = before_bundle()
    result = audit.audit_bundle(b)
    plan = fix.harden_plan(b, result)
    assert plan["auto_count"] > 0 and plan["human_count"] >= 1
    assert len(plan["steps"]) == 6 and plan["steps"][0].startswith("①")
    assert "svc-user-missing" in plan["auto_rules"]
    assert "exec-relative-path" in plan["human_rules"] or plan["human_rules"]


def test_safe_caps_keeps_only_low_privilege():
    eff = U.parse_unit_text("[Service]\nCapabilityBoundingSet=CAP_SYS_ADMIN CAP_NET_BIND_SERVICE CAP_NET_ADMIN\n",
                            source="a.service")
    b = B.Bundle()
    b.main = U.parse_unit_text("[Service]\nCapabilityBoundingSet=CAP_SYS_ADMIN CAP_NET_BIND_SERVICE CAP_NET_ADMIN\n",
                               source="a.service")
    assert fix._safe_caps(b.effective()) == ["CAP_NET_BIND_SERVICE"]
