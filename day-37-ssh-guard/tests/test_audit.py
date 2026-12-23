"""감사 엔진 — 점수·판정·묶음·맥락·파일 권한."""

from __future__ import annotations

import os
import time

import sshkit as K
from ssh_guard import audit, bundle as B, report, sshd


def test_clean_bundle_100_pass():
    result = audit.audit_bundle(K.clean_bundle())
    assert result.score == 100 and result.verdict == "pass"
    assert result.findings == []
    assert "점수 100/100 · 판정 통과" in result.summary_line()


def test_scoring_block_and_warn():
    b = K.new_bundle()
    B.load_sshd_text(b, K.clean_sshd_text() + "PermitRootLogin yes\nBanner none\n")
    # PermitRootLogin yes 는 앞의 prohibit-password 뒤라 무시된다 → 앞을 바꿔야 한다
    B.load_sshd_text(b, "PermitRootLogin yes\n" + K.clean_sshd_text())
    result = audit.audit_bundle(b)
    assert result.counts["block"] == 1
    assert result.score == 75 and result.verdict == "hold"


def test_scoring_warn_only_and_floor():
    b = K.new_bundle()
    B.load_sshd_text(b, "PasswordAuthentication yes\nMaxAuthTries 6\n" + K.clean_sshd_text())
    result = audit.audit_bundle(b)
    assert result.verdict == "warn"
    assert result.score == 100 - 8 * result.counts["warn"]
    assert result.counts["block"] == 0


def test_score_never_below_zero():
    b = K.new_bundle()
    B.load_sshd_text(b, """\
PermitRootLogin yes
PasswordAuthentication yes
PermitEmptyPasswords yes
GatewayPorts yes
StrictModes no
LoginGraceTime 0
HostbasedAuthentication yes
GSSAPIAuthentication yes
""")
    result = audit.audit_bundle(b)
    assert result.score == 0 and result.verdict == "hold"


def test_note_only_keeps_pass():
    b = K.new_bundle()
    B.load_sshd_text(b, K.clean_sshd_text().replace("ListenAddress 10.0.0.5\n", "ListenAddress 0.0.0.0\n"))
    B.load_authorized_keys_text(b, K.clean_ak_text())
    result = audit.audit_bundle(b)
    assert result.counts["note"] == 1 and result.verdict == "pass" and result.score == 100


def test_findings_sorted_block_first():
    b = K.new_bundle()
    B.load_sshd_text(b, "PermitRootLogin yes\nBanner none\nMaxAuthTries 9\n")
    result = audit.audit_bundle(b)
    severities = [f.severity for f in result.findings]
    assert severities[0] == "block"
    assert severities == sorted(severities, key=lambda s: {"block": 0, "hold": 1, "warn": 2, "note": 3}[s])


def test_parse_issue_becomes_finding():
    b = K.new_bundle()
    B.load_sshd_text(b, "PermitTunnel\nBogusKeyword yes\n")
    result = audit.audit_bundle(b)
    assert {"parse-malformed-line", "parse-unknown-keyword"} <= result.rules_hit


def test_duplicate_and_unevaluated_findings():
    b = K.new_bundle()
    B.load_sshd_text(b, "Match Group admins\n  Banner /etc/issue\nMatch all\nPermitRootLogin no\nPermitRootLogin no\n")
    result = audit.audit_bundle(b)
    assert "parse-match-unevaluated" in result.rules_hit
    assert "parse-duplicate-keyword" in result.rules_hit


def test_context_changes_match_result():
    text = "Match User alice\n  PermitRootLogin yes\n" + K.clean_sshd_text()
    alice = K.audit_text_sshd(text, user="alice")
    bob = K.audit_text_sshd(text, user="bob")
    assert "sshd-permit-root-yes" in alice.rules_hit
    assert "sshd-permit-root-yes" not in bob.rules_hit


def test_sshd_rules_basic():
    text = """\
PermitRootLogin yes
PasswordAuthentication yes
KbdInteractiveAuthentication yes
PermitEmptyPasswords yes
PubkeyAuthentication no
HostbasedAuthentication yes
GSSAPIAuthentication yes
MaxAuthTries 8
LoginGraceTime 5m
PermitUserEnvironment yes
IgnoreRhosts no
StrictModes no
UsePAM no
AuthorizedKeysFile /srv/keys/authorized_keys
X11Forwarding yes
AllowTcpForwarding yes
GatewayPorts clientspecified
PermitTunnel yes
AllowAgentForwarding yes
UseDNS yes
ClientAliveInterval 0
LogLevel QUIET
Banner none
X11Forwarding no
"""
    result = K.audit_text_sshd(text)
    hit = result.rules_hit
    for rule in ("sshd-permit-root-yes", "sshd-password-auth-yes", "sshd-kbdint-yes",
                 "sshd-empty-passwords", "sshd-pubkey-disabled", "sshd-hostbased-enabled",
                 "sshd-gssapi-enabled", "sshd-max-auth-tries", "sshd-login-grace-long",
                 "sshd-permit-user-environment", "sshd-ignore-rhosts-no", "sshd-strict-modes-no",
                 "sshd-usepam-no", "sshd-akfile-outside-ssh", "sshd-x11-forwarding",
                 "sshd-allow-tcp-forwarding", "sshd-gateway-ports", "sshd-permit-tunnel",
                 "sshd-agent-forwarding", "sshd-usedns-yes", "sshd-clientalive-zero",
                 "sshd-loglevel-low", "sshd-banner-missing", "sshd-allow-users-missing"):
        assert rule in hit, rule


def test_sshd_deprecated_and_protocol_and_subsystem():
    result = K.audit_text_sshd("ChallengeResponseAuthentication yes\nProtocol 1\nRSAAuthentication yes\n")
    assert "sshd-deprecated-directive" in result.rules_hit
    assert "sshd-protocol-1" in result.rules_hit
    assert "sshd-subsystem-sftp-missing" in result.rules_hit


def test_sshd_allowusers_rules():
    result = K.audit_text_sshd(K.clean_sshd_text().replace("AllowUsers admin", "AllowUsers root backup*\n"))
    assert "sshd-allow-users-root" in result.rules_hit
    assert "sshd-allow-users-wildcard" in result.rules_hit


def test_sshd_port_nonstandard_and_listen_wildcard():
    result = K.audit_text_sshd(K.clean_sshd_text().replace("Port 22", "Port 2222")
                               .replace("ListenAddress 10.0.0.5", "ListenAddress ::")
                               .replace("AllowUsers admin", "AllowUsers admin\nAllowTcpForwarding no\n"))
    assert "sshd-port-nonstandard" in result.rules_hit
    assert "sshd-listen-wildcard" in result.rules_hit


def test_sshd_crypto_rules():
    text = K.clean_sshd_text()
    text = text.replace(
        "KexAlgorithms sntrup761x25519-sha512@openssh.com,curve25519-sha256,diffie-hellman-group16-sha512,diffie-hellman-group-exchange-sha256",
        "KexAlgorithms diffie-hellman-group1-sha1,diffie-hellman-group14-sha1")
    text = text.replace("Ciphers chacha20-poly1305@openssh.com,aes256-gcm@openssh.com,aes256-ctr",
                        "Ciphers 3des-cbc,aes128-cbc")
    text = text.replace("MACs hmac-sha2-512-etm@openssh.com,hmac-sha2-256-etm@openssh.com,umac-128-etm@openssh.com",
                        "MACs hmac-md5-96,hmac-sha1")
    text = text.replace("PubkeyAcceptedAlgorithms ssh-ed25519,ecdsa-sha2-nistp256,rsa-sha2-512,rsa-sha2-256",
                        "PubkeyAcceptedAlgorithms ssh-rsa,ssh-ed25519\nHostbasedAcceptedAlgorithms ssh-rsa\n"
                        "CASignatureAlgorithms ssh-rsa,ssh-ed25519\nHostKey /etc/ssh/ssh_host_dsa_key")
    result = K.audit_text_sshd(text)
    for rule in ("crypto-kex-weak", "crypto-ciphers-weak", "crypto-macs-weak", "crypto-hostkey-dsa",
                 "crypto-hostkey-no-ed25519", "crypto-pubkey-ssh-rsa", "crypto-hostbased-ssh-rsa",
                 "crypto-casignature-ssh-rsa", "crypto-kex-no-modern", "crypto-ciphers-no-aead",
                 "crypto-macs-no-etm"):
        assert rule in result.rules_hit, rule


def test_sshd_crypto_single_and_rsa_only():
    text = K.clean_sshd_text().replace("Ciphers chacha20-poly1305@openssh.com,aes256-gcm@openssh.com,aes256-ctr",
                                       "Ciphers aes256-ctr")
    text = text.replace("KexAlgorithms sntrup761x25519-sha512@openssh.com,curve25519-sha256,diffie-hellman-group16-sha512,diffie-hellman-group-exchange-sha256",
                        "KexAlgorithms curve25519-sha256,diffie-hellman-group16-sha512")
    text = text.replace("MACs hmac-sha2-512-etm@openssh.com,hmac-sha2-256-etm@openssh.com,umac-128-etm@openssh.com",
                        "MACs hmac-sha2-512-etm@openssh.com,hmac-sha2-256-etm@openssh.com")
    text = text.replace("Subsystem sftp internal-sftp", "HostKey /etc/ssh/ssh_host_rsa_key\nSubsystem sftp internal-sftp")
    result = K.audit_text_sshd(text)
    assert "crypto-single-algorithm" in result.rules_hit
    assert "crypto-hostkey-rsa-only" in result.rules_hit
    assert "crypto-ciphers-no-aead" in result.rules_hit


def test_client_rules_basic(tmp_path):
    text = """\
Host *
  ForwardAgent yes
  ForwardX11 yes
  ServerAliveInterval 0
  StrictHostKeyChecking no
  UserKnownHostsFile /dev/null
  ControlMaster auto

Host web1
  HostName web1.example.com
  User root
  ProxyCommand ssh jump nc %h %p
  KexAlgorithms diffie-hellman-group14-sha1,curve25519-sha256
  Ciphers aes128-cbc,aes256-ctr
  MACs hmac-sha1,hmac-sha2-256-etm@openssh.com
  HostKeyAlgorithms ssh-rsa,ssh-ed25519
  PubkeyAcceptedAlgorithms ssh-rsa,rsa-sha2-256
  IdentityFile /nonexistent/key
"""
    result = K.audit_client(text)
    for rule in ("client-star-first", "client-forward-agent", "client-forward-x11",
                 "client-serveralive-zero", "client-strict-hostkey-no", "client-knownhosts-devnull",
                 "client-controlmaster", "client-user-root", "client-proxycommand",
                 "crypto-client-kex-weak", "crypto-client-ciphers-weak", "crypto-client-macs-weak",
                 "crypto-client-hostkey-weak", "crypto-client-pubkey-ssh-rsa",
                 "client-identity-missing", "client-identitiesonly-missing"):
        assert rule in result.rules_hit, rule


def test_client_alias_not_found_and_accept_new():
    result = K.audit_client("Host *\n  StrictHostKeyChecking accept-new\n", alias="anything")
    assert "client-alias-not-found" in result.rules_hit
    assert "client-strict-hostkey-accept-new" in result.rules_hit


def test_client_identity_checks(tmp_path):
    key = tmp_path / "id_ed"
    key.write_text(K.ED_PRIV)  # 암호 없는 개인키
    os.chmod(key, 0o644)
    pub = tmp_path / "id_ed.pub"
    pub.write_text(K.ED_PUB + " x\n")
    text = f"Host web1\n  IdentityFile {key}\n  IdentityFile {pub}\n"
    result = K.audit_client(text)
    assert "client-identity-unencrypted" in result.rules_hit
    assert "client-identity-perms" in result.rules_hit
    assert "client-identity-pub" in result.rules_hit


def test_client_bad_port_and_unknown_option():
    result = K.audit_client("Host web1\n  Port 99999\n  NopeOption 1\n")
    assert "client-bad-port" in result.rules_hit
    assert "parse-unknown-client-keyword" in result.rules_hit


def test_file_mode_config_writable(tmp_path):
    conf = tmp_path / "sshd_config"
    conf.write_text(K.clean_sshd_text())
    os.chmod(conf, 0o666)
    b = K.new_bundle()
    B.load_sshd(b, conf)
    result = audit.audit_bundle(b)
    assert "perm-config-writable" in result.rules_hit
    os.chmod(conf, 0o644)
    b2 = K.new_bundle()
    B.load_sshd(b2, conf)
    assert "perm-config-writable" not in audit.audit_bundle(b2).rules_hit


def test_ssh_dir_permissions(tmp_path):
    ssh_dir = tmp_path / ".ssh"
    ssh_dir.mkdir()
    os.chmod(ssh_dir, 0o777)
    ak = ssh_dir / "authorized_keys"
    ak.write_text(K.clean_ak_text())
    os.chmod(ak, 0o666)
    b = K.new_bundle()
    B.load_authorized_keys(b, ak)
    result = audit.audit_bundle(b)
    assert "perm-ssh-dir-writable" in result.rules_hit
    assert "perm-authorized-keys-writable" in result.rules_hit


def test_ssh_dir_loose(tmp_path):
    ssh_dir = tmp_path / ".ssh"
    ssh_dir.mkdir()
    os.chmod(ssh_dir, 0o755)
    ak = ssh_dir / "authorized_keys"
    ak.write_text(K.clean_ak_text())
    os.chmod(ak, 0o644)
    b = K.new_bundle()
    B.load_authorized_keys(b, ak)
    assert "perm-ssh-dir-loose" in audit.audit_bundle(b).rules_hit


def test_known_hosts_and_public_key_writable(tmp_path):
    kh = tmp_path / "known_hosts"
    kh.write_text(K.clean_kh_text())
    os.chmod(kh, 0o666)
    pub = tmp_path / "id.pub"
    pub.write_text(K.ED_PUB + " x\n")
    os.chmod(pub, 0o666)
    b = K.new_bundle()
    B.load_known_hosts(b, kh)
    B.load_key(b, pub)
    result = audit.audit_bundle(b)
    assert "perm-known-hosts-writable" in result.rules_hit
    assert "perm-public-key-writable" in result.rules_hit


def test_known_hosts_missing_for_context_host():
    b = K.new_bundle()
    B.load_known_hosts_text(b, f"other.example.com {K.ED_PUB}\n")
    result = audit.audit_bundle(b)
    assert "kh-host-missing" in result.rules_hit
    b2 = K.new_bundle()
    B.load_known_hosts_text(b2, f"{K.HOST} {K.ED_PUB}\n")
    assert "kh-host-missing" not in audit.audit_bundle(b2).rules_hit


def test_hashed_known_hosts_does_not_claim_missing():
    b = K.new_bundle()
    B.load_known_hosts_text(b, f"|1|abc=|def= {K.ED_PUB}\n")
    assert "kh-host-missing" not in audit.audit_bundle(b).rules_hit


def test_as_dict_shape():
    result = audit.audit_bundle(K.clean_bundle())
    data = result.as_dict()
    assert set(data) >= {"score", "verdict", "verdict_ko", "counts", "rules_hit", "findings"}
    assert data["verdict_ko"] == "통과"


def test_audit_text_has_limits():
    b = K.clean_bundle()
    text = report.audit_text(b, audit.audit_bundle(b))
    assert "한계:" in text and "한계:" in report.LIMITS_LINE


def test_effective_text_shows_sources():
    b = K.new_bundle()
    B.load_sshd_text(b, "Port 2222\n")
    eff = sshd.effective_sshd(b.sshd, B.sshd_context(b.ctx))
    text = report.effective_text(eff, ["port", "permitrootlogin"])
    assert "2222" in text and "기본값" in text


def test_lockout_hold_makes_verdict_hold():
    b = K.new_bundle()
    B.load_sshd_text(b, K.clean_sshd_text())  # authorized_keys 없음 → 확인(hold)
    result = audit.audit_bundle(b)
    assert result.counts["hold"] == 1 and result.verdict == "hold"
    assert result.score == 100  # 확인은 점수를 깎지 않는다
