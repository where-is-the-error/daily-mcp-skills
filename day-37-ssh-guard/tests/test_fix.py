"""고치기 계획과 하드닝 파일 쓰기."""

from __future__ import annotations

import pytest

import sshkit as K
from ssh_guard import audit, bundle as B, fix


def _bad_bundle():
    b = K.new_bundle()
    B.load_sshd_text(b, """\
Port 22
PermitRootLogin yes
PasswordAuthentication yes
KbdInteractiveAuthentication yes
PermitEmptyPasswords yes
MaxAuthTries 9
LoginGraceTime 5m
StrictModes no
GatewayPorts yes
X11Forwarding yes
AllowTcpForwarding yes
PermitTunnel yes
AllowAgentForwarding yes
ClientAliveInterval 0
LogLevel QUIET
KexAlgorithms diffie-hellman-group1-sha1
Ciphers 3des-cbc
MACs hmac-md5
PubkeyAcceptedAlgorithms ssh-rsa,ssh-ed25519
HostKey /etc/ssh/ssh_host_dsa_key
""")
    B.load_authorized_keys_text(b, K.clean_ak_text())
    return b


def test_hardened_text_prepends_and_keeps_original():
    text = fix.hardened_text("Port 22\nPermitRootLogin yes\n")
    assert text.startswith("# ---- ssh-guard")
    assert text.rstrip().endswith("PermitRootLogin yes")
    assert "PermitRootLogin prohibit-password" in text


def test_write_hardened_sshd_resolves_blocks(tmp_path):
    b = _bad_bundle()
    before = audit.audit_bundle(b)
    assert before.counts["block"] > 0 and before.verdict == "hold"
    out = tmp_path / "sshd_config_hardened.conf"
    text, b_res, a_res = fix.write_hardened_sshd(b, out)
    assert out.exists()
    assert a_res.counts["block"] == 0
    assert a_res.verdict != "hold"
    assert a_res.score > b_res.score
    assert "after  —" in text and "before —" in text
    for rule in ("sshd-permit-root-yes", "sshd-empty-passwords", "sshd-strict-modes-no",
                 "sshd-gateway-ports", "sshd-x11-forwarding", "sshd-allow-tcp-forwarding",
                 "crypto-kex-weak", "crypto-ciphers-weak", "crypto-macs-weak",
                 "crypto-hostkey-dsa", "crypto-pubkey-ssh-rsa"):
        assert rule not in a_res.rules_hit, rule


def test_write_refuses_overwrite_and_original(tmp_path):
    b = _bad_bundle()
    out = tmp_path / "new.conf"
    fix.write_hardened_sshd(b, out)
    with pytest.raises(FileExistsError):
        fix.write_hardened_sshd(b, out)
    text, _, _ = fix.write_hardened_sshd(b, out, overwrite=True)
    assert "새 파일을 썼습니다" in text


def test_write_refuses_original_and_suffix_and_no_sshd(tmp_path):
    conf = tmp_path / "sshd_config"
    conf.write_text("PermitRootLogin yes\n")
    b = K.new_bundle()
    B.load_sshd(b, conf)
    with pytest.raises(ValueError):
        fix.write_hardened_sshd(b, conf)
    with pytest.raises(ValueError):
        fix.write_hardened_sshd(b, tmp_path / "out.exe")
    with pytest.raises(ValueError):
        fix.write_hardened_sshd(K.new_bundle(), tmp_path / "out.conf")


def test_compare_text_and_dict():
    b = _bad_bundle()
    before = audit.audit_bundle(b)
    out_after = fix.hardened_text(b.sshd.text)
    from ssh_guard import sshd
    after_bundle = b
    after_bundle.sshd = sshd.parse_sshd_text(out_after, name="after")
    after = audit.audit_bundle(after_bundle)
    text = fix.compare_text(before, after)
    assert "해결" in text and "before —" in text
    d = fix.compare_dict(before, after)
    assert d["score_delta"] > 0
    assert set(d["resolved"]) <= set(before.rules_hit)
    assert d["verdict_before"] == "hold"


def test_harden_plan_sections():
    b = _bad_bundle()
    result = audit.audit_bundle(b)
    text = fix.harden_plan(b, result)
    for phrase in ("안전한 순서", "① 백업", "② 병렬 경로", "③ 확인", "④ 닫기", "⑤ 실제 상태 확인",
                   "기계적으로 고칠 수 있는 것", "사람이 정해야 하는 것", "write_hardened_sshd"):
        assert phrase in text, phrase


def test_harden_plan_manual_lists_allowusers():
    b = K.new_bundle()
    B.load_sshd_text(b, K.clean_sshd_text().replace("AllowUsers admin\n", ""))
    B.load_authorized_keys_text(b, K.clean_ak_text())
    result = audit.audit_bundle(b)
    text = fix.harden_plan(b, result)
    assert "sshd-allow-users-missing" in text
    assert "AllowUsers" in text


def test_after_hardened_has_no_new_blocks(tmp_path):
    b = _bad_bundle()
    _, _, after = fix.write_hardened_sshd(b, tmp_path / "h.conf")
    assert after.counts["block"] == 0
