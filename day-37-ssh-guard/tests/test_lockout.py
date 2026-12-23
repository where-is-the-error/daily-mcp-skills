"""잠금 위험 — 비밀번호를 끄기 전에 키가 있는가·AllowUsers 가 누구를 허용하는가·socket."""

from __future__ import annotations

from ssh_guard import audit, bundle as B, report
import sshkit as K


def _bundle(sshd_text: str, ak_text: str | None = None, **ctx):
    b = K.new_bundle(**ctx)
    B.load_sshd_text(b, sshd_text)
    if ak_text is not None:
        B.load_authorized_keys_text(b, ak_text)
    return b


def test_no_auth_method_block():
    text = K.clean_sshd_text().replace("PubkeyAuthentication yes", "PubkeyAuthentication no")
    result = audit.audit_bundle(_bundle(text, K.clean_ak_text()))
    assert "lockout-no-auth-method" in result.rules_hit
    assert result.verdict == "hold"


def test_password_off_without_keys_is_hold():
    result = audit.audit_bundle(_bundle(K.clean_sshd_text(), None))
    assert "lockout-password-off-no-key" in result.rules_hit
    assert result.counts["hold"] == 1
    assert result.score == 100 and result.verdict == "hold"  # 모르는 것은 통과로 바꾸지 않는다


def test_password_off_with_keys_passes():
    result = audit.audit_bundle(_bundle(K.clean_sshd_text(), K.clean_ak_text()))
    assert "lockout-password-off-no-key" not in result.rules_hit
    assert result.verdict == "pass"


def test_password_off_with_empty_ak_is_block():
    result = audit.audit_bundle(_bundle(K.clean_sshd_text(), "# empty\n"))
    assert "lockout-no-auth-method" in result.rules_hit
    assert "ak-empty-file" in result.rules_hit


def test_allowusers_only_root_with_root_disabled():
    text = K.clean_sshd_text().replace("PermitRootLogin prohibit-password", "PermitRootLogin no") \
                               .replace("AllowUsers admin", "AllowUsers root")
    result = audit.audit_bundle(_bundle(text, K.clean_ak_text(), user="root"))
    assert "lockout-allowusers-only-root" in result.rules_hit


def test_allowusers_excludes_context_user():
    text = K.clean_sshd_text().replace("AllowUsers admin", "AllowUsers alice bob")
    result = audit.audit_bundle(_bundle(text, K.clean_ak_text(), user="carol"))
    assert "lockout-allowusers-excludes-user" in result.rules_hit
    ok = audit.audit_bundle(_bundle(text, K.clean_ak_text(), user="alice"))
    assert "lockout-allowusers-excludes-user" not in ok.rules_hit


def test_allowgroups_checked_with_groups():
    text = K.clean_sshd_text().replace("AllowUsers admin", "AllowGroups ssh-users")
    miss = audit.audit_bundle(_bundle(text, K.clean_ak_text(), user="admin", groups=["wheel"]))
    assert "lockout-allowusers-excludes-user" in miss.rules_hit
    hit = audit.audit_bundle(_bundle(text, K.clean_ak_text(), user="admin", groups=["ssh-users"]))
    assert "lockout-allowusers-excludes-user" not in hit.rules_hit
    unknown = audit.audit_bundle(_bundle(text, K.clean_ak_text(), user="admin"))
    assert "lockout-allowusers-excludes-user" not in unknown.rules_hit  # 그룹을 모르면 판정하지 않는다


def test_denyusers_user():
    text = K.clean_sshd_text() + "DenyUsers admin\n"
    result = audit.audit_bundle(_bundle(text, K.clean_ak_text(), user="admin"))
    assert "lockout-denyusers-user" in result.rules_hit


def test_password_only_warn():
    text = K.clean_sshd_text().replace("PubkeyAuthentication yes", "PubkeyAuthentication no") \
                               .replace("PasswordAuthentication no", "PasswordAuthentication yes")
    result = audit.audit_bundle(_bundle(text, None))
    assert "lockout-password-only" in result.rules_hit
    assert "lockout-no-auth-method" not in result.rules_hit


def test_port_changed_socket_note():
    text = K.clean_sshd_text().replace("Port 22", "Port 2222")
    result = audit.audit_bundle(_bundle(text, K.clean_ak_text()))
    assert "lockout-port-socket" in result.rules_hit
    assert "sshd-port-nonstandard" in result.rules_hit


def test_lockout_report_text():
    b = _bundle(K.clean_sshd_text(), None)
    text = report.lockout_text(b)
    assert "인증 경로" in text and "불러오지 않음" in text and "안전한 순서" in text
    assert "ssh.socket" in text or "sshd -T" in text


def test_lockout_report_without_sshd():
    b = K.new_bundle()
    assert "잴 수 없" in report.lockout_text(b)
