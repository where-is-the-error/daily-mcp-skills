"""규칙 배터리 — 규칙 142종이 전부 실제로 걸리는지, 빠진 규칙이 없는지.

규칙 하나당 사례 하나. 사례는 파일을 만들 때만 임시 폴더를 쓰고 스스로 지운다.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

import sshkit as K
from ssh_guard import audit, bundle as B, rules

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def sshd_r(text: str, **ctx):
    return K.audit_text_sshd(text, **ctx)


def client_r(text: str, **ctx):
    return K.audit_client(text, **ctx)


def ak_r(text: str, **ctx):
    b = K.new_bundle(**ctx)
    B.load_authorized_keys_text(b, text)
    return audit.audit_bundle(b)


def kh_r(text: str, **ctx):
    b = K.new_bundle(**ctx)
    B.load_known_hosts_text(b, text)
    return audit.audit_bundle(b)


def key_r(text: str, **ctx):
    b = K.new_bundle(**ctx)
    B.load_key_text(b, text)
    return audit.audit_bundle(b)


def _tmp_dir() -> tempfile.TemporaryDirectory:
    return tempfile.TemporaryDirectory()


def _client_identity_unencrypted():
    with _tmp_dir() as d:
        path = Path(d) / "id_ed"
        path.write_text(K.ED_PRIV)
        os.chmod(path, 0o600)
        return client_r(f"Host web1\n  IdentitiesOnly yes\n  IdentityFile {path}\n")


def _client_identity_perms():
    with _tmp_dir() as d:
        path = Path(d) / "id_ed"
        path.write_text(K.ED_PRIV_ENC)
        os.chmod(path, 0o644)
        return client_r(f"Host web1\n  IdentitiesOnly yes\n  IdentityFile {path}\n")


def _client_identity_pub():
    with _tmp_dir() as d:
        path = Path(d) / "id_ed.pub"
        path.write_text(K.ED_PUB + " x\n")
        return client_r(f"Host web1\n  IdentitiesOnly yes\n  IdentityFile {path}\n")


def _perm_case(kind: str, mode: int, target_mode: int | None = None):
    with _tmp_dir() as d:
        root = Path(d)
        b = K.new_bundle()
        if kind == "ssh_dir":
            ssh = root / ".ssh"
            ssh.mkdir()
            os.chmod(ssh, mode)
            ak = ssh / "authorized_keys"
            ak.write_text(K.clean_ak_text())
            os.chmod(ak, target_mode if target_mode is not None else 0o600)
            B.load_authorized_keys(b, ak)
        elif kind == "ak":
            ak = root / "authorized_keys"
            ak.write_text(K.clean_ak_text())
            os.chmod(ak, mode)
            B.load_authorized_keys(b, ak)
        elif kind == "sshd":
            conf = root / "sshd_config"
            conf.write_text("Port 22\n")
            os.chmod(conf, mode)
            B.load_sshd(b, conf)
        elif kind == "kh":
            kh = root / "known_hosts"
            kh.write_text(K.clean_kh_text())
            os.chmod(kh, mode)
            B.load_known_hosts(b, kh)
        elif kind == "pub":
            pub = root / "id.pub"
            pub.write_text(K.ED_PUB + " x\n")
            os.chmod(pub, mode)
            B.load_key(b, pub)
        elif kind == "priv":
            key = root / "id_ed"
            key.write_text(K.ED_PRIV_ENC)
            os.chmod(key, mode)
            B.load_key(b, key)
        return audit.audit_bundle(b)


def _key_pair_mismatch():
    with _tmp_dir() as d:
        root = Path(d)
        key = root / "id_ed"
        key.write_text(K.ED_PRIV)
        os.chmod(key, 0o600)
        (root / "id_ed.pub").write_text(K.ED2_PUB + " other\n")
        b = K.new_bundle()
        B.load_key(b, key)
        return audit.audit_bundle(b)


def _lockout(text: str, ak: str | None = None, **ctx):
    b = K.new_bundle(**ctx)
    B.load_sshd_text(b, text)
    if ak is not None:
        B.load_authorized_keys_text(b, ak)
    return audit.audit_bundle(b)


CLEAN = K.clean_sshd_text

CASES = {
    # parse
    "parse-empty": lambda: sshd_r("# nothing\n"),
    "parse-malformed-line": lambda: sshd_r("PermitTunnel\n"),
    "parse-unknown-keyword": lambda: sshd_r("BogusKeyword yes\n"),
    "parse-unknown-client-keyword": lambda: client_r("Host web1\n  BogusOption yes\n"),
    "parse-include-missing": lambda: sshd_r("Include /nonexistent/ssh/ssh_config.d/*.conf\n"),
    "parse-duplicate-keyword": lambda: sshd_r("MaxAuthTries 3\nMaxAuthTries 5\n"),
    "parse-match-unevaluated": lambda: sshd_r("Match Group admins\n  Banner /etc/issue\n"),
    "parse-unknown-match-criteria": lambda: sshd_r("Match Color blue\n  Banner /etc/issue\n"),
    "parse-unterminated-quote": lambda: sshd_r('Banner "/etc/issue\n'),
    "parse-invalid-port": lambda: sshd_r("Port 70000\n"),
    # keyparse
    "key-invalid-format": lambda: key_r("hello world"),
    "key-invalid-base64": lambda: key_r("ssh-ed25519 !!!notbase64!!! x"),
    "key-unsupported-type": lambda: key_r("ssh-future " + K.b64(K.w_string(b"ssh-future") + K.w_string(b"x"))),
    "key-trailing-bytes": lambda: key_r("ssh-ed25519 " + K.b64(K.pub_blob(K.ED_PUB) + b"\x00")),
    # akparse / khparse
    "ak-invalid-line": lambda: ak_r("ssh-ed25519 !!!bad!!! x\n"),
    "ak-unknown-option": lambda: ak_r(f"bogus-opt,restrict {K.ED_PUB} x\n"),
    "kh-invalid-line": lambda: kh_r("garbage line\n"),
    # sshd
    "sshd-permit-root-yes": lambda: sshd_r("PermitRootLogin yes\n"),
    "sshd-password-auth-yes": lambda: sshd_r("Port 22\n"),
    "sshd-kbdint-yes": lambda: sshd_r("Port 22\n"),
    "sshd-empty-passwords": lambda: sshd_r("PermitEmptyPasswords yes\n"),
    "sshd-pubkey-disabled": lambda: sshd_r("PubkeyAuthentication no\n"),
    "sshd-hostbased-enabled": lambda: sshd_r("HostbasedAuthentication yes\n"),
    "sshd-gssapi-enabled": lambda: sshd_r("GSSAPIAuthentication yes\n"),
    "sshd-authmethods-password": lambda: sshd_r("AuthenticationMethods publickey,password\n"),
    "sshd-max-auth-tries": lambda: sshd_r("MaxAuthTries 9\n"),
    "sshd-login-grace-long": lambda: sshd_r("LoginGraceTime 120\n"),
    "sshd-login-grace-unlimited": lambda: sshd_r("LoginGraceTime 0\n"),
    "sshd-max-sessions-high": lambda: sshd_r("MaxSessions 20\n"),
    "sshd-allow-users-missing": lambda: sshd_r("Port 22\n"),
    "sshd-allow-users-root": lambda: sshd_r("AllowUsers root\n"),
    "sshd-allow-users-wildcard": lambda: sshd_r("AllowGroups ops*\n"),
    "sshd-permit-user-environment": lambda: sshd_r("PermitUserEnvironment yes\n"),
    "sshd-ignore-rhosts-no": lambda: sshd_r("IgnoreRhosts no\n"),
    "sshd-strict-modes-no": lambda: sshd_r("StrictModes no\n"),
    "sshd-usepam-no": lambda: sshd_r("UsePAM no\n"),
    "sshd-akfile-outside-ssh": lambda: sshd_r("AuthorizedKeysFile /srv/keys/authorized_keys\n"),
    "sshd-x11-forwarding": lambda: sshd_r("X11Forwarding yes\n"),
    "sshd-allow-tcp-forwarding": lambda: sshd_r("AllowTcpForwarding yes\n"),
    "sshd-gateway-ports": lambda: sshd_r("GatewayPorts yes\n"),
    "sshd-permit-tunnel": lambda: sshd_r("PermitTunnel yes\n"),
    "sshd-agent-forwarding": lambda: sshd_r("AllowAgentForwarding yes\n"),
    "sshd-usedns-yes": lambda: sshd_r("UseDNS yes\n"),
    "sshd-clientalive-zero": lambda: sshd_r("Port 22\n"),
    "sshd-loglevel-low": lambda: sshd_r("LogLevel QUIET\n"),
    "sshd-banner-missing": lambda: sshd_r("Port 22\n"),
    "sshd-port-nonstandard": lambda: sshd_r("Port 2222\n"),
    "sshd-listen-wildcard": lambda: sshd_r("ListenAddress 0.0.0.0\n"),
    "sshd-subsystem-sftp-missing": lambda: sshd_r("Port 22\n"),
    "sshd-deprecated-directive": lambda: sshd_r("ChallengeResponseAuthentication no\n"),
    "sshd-protocol-1": lambda: sshd_r("Protocol 1\n"),
    # crypto
    "crypto-kex-weak": lambda: sshd_r("KexAlgorithms diffie-hellman-group14-sha1,curve25519-sha256\n"),
    "crypto-ciphers-weak": lambda: sshd_r("Ciphers aes128-cbc,aes256-ctr\n"),
    "crypto-macs-weak": lambda: sshd_r("MACs hmac-sha1,hmac-sha2-256-etm@openssh.com\n"),
    "crypto-hostkey-dsa": lambda: sshd_r("HostKey /etc/ssh/ssh_host_dsa_key\n"),
    "crypto-hostkey-no-ed25519": lambda: sshd_r("HostKey /etc/ssh/ssh_host_rsa_key\nHostKey /etc/ssh/ssh_host_ecdsa_key\n"),
    "crypto-hostkey-rsa-only": lambda: sshd_r("HostKey /etc/ssh/ssh_host_rsa_key\n"),
    "crypto-pubkey-ssh-rsa": lambda: sshd_r("PubkeyAcceptedAlgorithms ssh-rsa,ssh-ed25519\n"),
    "crypto-hostbased-ssh-rsa": lambda: sshd_r("HostbasedAcceptedAlgorithms ssh-rsa,ssh-ed25519\n"),
    "crypto-casignature-ssh-rsa": lambda: sshd_r("CASignatureAlgorithms ssh-rsa,ssh-ed25519\n"),
    "crypto-kex-no-modern": lambda: sshd_r("KexAlgorithms diffie-hellman-group16-sha512,diffie-hellman-group18-sha512\n"),
    "crypto-ciphers-no-aead": lambda: sshd_r("Ciphers aes256-ctr,aes128-ctr\n"),
    "crypto-macs-no-etm": lambda: sshd_r("MACs hmac-sha2-256,hmac-sha2-512\n"),
    "crypto-single-algorithm": lambda: sshd_r("KexAlgorithms curve25519-sha256\n"),
    "crypto-client-hostkey-weak": lambda: client_r("Host web1\n  HostKeyAlgorithms ssh-rsa,ssh-ed25519\n"),
    "crypto-client-kex-weak": lambda: client_r("Host web1\n  KexAlgorithms diffie-hellman-group14-sha1,curve25519-sha256\n"),
    "crypto-client-ciphers-weak": lambda: client_r("Host web1\n  Ciphers aes128-cbc,aes256-ctr\n"),
    "crypto-client-macs-weak": lambda: client_r("Host web1\n  MACs hmac-sha1,hmac-sha2-256-etm@openssh.com\n"),
    "crypto-client-pubkey-ssh-rsa": lambda: client_r("Host web1\n  PubkeyAcceptedAlgorithms ssh-rsa,rsa-sha2-256\n"),
    "crypto-client-single-algorithm": lambda: client_r("Host web1\n  Ciphers chacha20-poly1305@openssh.com\n"),
    # client
    "client-strict-hostkey-no": lambda: client_r("Host web1\n  StrictHostKeyChecking no\n"),
    "client-strict-hostkey-accept-new": lambda: client_r("Host web1\n  StrictHostKeyChecking accept-new\n"),
    "client-knownhosts-devnull": lambda: client_r("Host web1\n  UserKnownHostsFile /dev/null\n"),
    "client-forward-agent": lambda: client_r("Host web1\n  ForwardAgent yes\n"),
    "client-forward-x11": lambda: client_r("Host web1\n  ForwardX11 yes\n"),
    "client-proxycommand": lambda: client_r("Host web1\n  ProxyCommand ssh jump -W %h:%p\n"),
    "client-user-root": lambda: client_r("Host web1\n  User root\n"),
    "client-identity-unencrypted": _client_identity_unencrypted,
    "client-identity-missing": lambda: client_r("Host web1\n  IdentitiesOnly yes\n  IdentityFile /nonexistent/id_ed\n"),
    "client-identity-perms": _client_identity_perms,
    "client-identitiesonly-missing": lambda: client_r("Host web1\n  IdentityFile /nonexistent/id_ed\n"),
    "client-identity-pub": _client_identity_pub,
    "client-serveralive-zero": lambda: client_r("Host web1\n  ServerAliveInterval 0\n"),
    "client-controlmaster": lambda: client_r("Host web1\n  ControlMaster auto\n"),
    "client-star-first": lambda: client_r("Host *\n  ServerAliveInterval 10\nHost web1\n  User alice\n"),
    "client-alias-not-found": lambda: client_r("Host other\n  User alice\n"),
    "client-bad-port": lambda: client_r("Host web1\n  Port 99999\n"),
    # authorized_keys
    "ak-unrestricted-key": lambda: ak_r(f"{K.ED_PUB} alice\n"),
    "ak-root-unrestricted": lambda: ak_r(f"{K.ED_PUB} alice\n", user="root"),
    "ak-from-wildcard": lambda: ak_r(f'from="*",restrict {K.ED_PUB} x\n'),
    "ak-port-forwarding-open": lambda: ak_r(f'from="203.0.113.10" {K.ED_PUB} x\n'),
    "ak-agent-forwarding-open": lambda: ak_r(f'no-port-forwarding,from="203.0.113.10" {K.ED_PUB} x\n'),
    "ak-permitopen-any": lambda: ak_r(f'restrict,permitopen="any" {K.ED_PUB} x\n'),
    "ak-permitlisten-any": lambda: ak_r(f'restrict,permitlisten="any" {K.ED_PUB} x\n'),
    "ak-cert-authority": lambda: ak_r(f"restrict,cert-authority {K.ED_PUB} x\n"),
    "ak-weak-key-dss": lambda: ak_r(f"restrict {K.DSA_PUB} x\n"),
    "ak-rsa-small": lambda: ak_r(f"restrict {K.RSA1024_PUB} x\n"),
    "ak-rsa-2048": lambda: ak_r(f"restrict {K.RSA2048_PUB} x\n"),
    "ak-duplicate-key": lambda: ak_r(f"restrict {K.ED_PUB} a\nrestrict {K.ED_PUB} b\n"),
    "ak-empty-file": lambda: ak_r("# none\n"),
    "ak-expired-option": lambda: ak_r(f'restrict,expiry-time="20200101" {K.ED_PUB} x\n'),
    "ak-environment-option": lambda: ak_r(f'restrict,environment="X=1" {K.ED_PUB} x\n'),
    "ak-tunnel-option": lambda: ak_r(f'restrict,tunnel="0" {K.ED_PUB} x\n'),
    "ak-line-too-long": lambda: ak_r(f"restrict {K.ED_PUB} {'x' * 9000}\n"),
    # known_hosts
    "kh-empty": lambda: kh_r("# none\n"),
    "kh-host-missing": lambda: kh_r(f"other.example.com {K.ED_PUB}\n"),
    "kh-weak-key": lambda: kh_r(f"web1.example.com {K.RSA1024_PUB}\n"),
    "kh-rsa-2048": lambda: kh_r(f"web1.example.com {K.RSA2048_PUB}\n"),
    "kh-wildcard-host": lambda: kh_r(f"*.example.com {K.ED_PUB}\n"),
    "kh-conflict": lambda: kh_r(f"web1.example.com {K.ED_PUB}\nweb1.example.com {K.ED2_PUB}\n"),
    "kh-revoked": lambda: kh_r(f"@revoked web1.example.com {K.ED2_PUB}\n"),
    "kh-cert-authority": lambda: kh_r(f"@cert-authority web1.example.com {K.ED_PUB}\n"),
    # key
    "key-dss": lambda: key_r(K.DSA_PUB),
    "key-rsa-small": lambda: key_r(K.RSA1024_PUB),
    "key-rsa-2048": lambda: key_r(K.RSA2048_PUB),
    "key-ecdsa-nist": lambda: key_r(K.ECDSA_PUB),
    "key-cert-expired": lambda: key_r(K.make_cert(K.ED_PUB, K.ED2_PUB, valid_before=K.AT_TS - 1) + "\n"),
    "key-cert-not-yet-valid": lambda: key_r(K.make_cert(K.ED_PUB, K.ED2_PUB, valid_after=K.AT_TS + 100,
                                                        valid_before=K.AT_TS + 200) + "\n"),
    "key-cert-unbounded": lambda: key_r(K.make_cert(K.ED_PUB, K.ED2_PUB) + "\n"),
    "key-cert-wildcard-principals": lambda: key_r(K.make_cert(K.ED_PUB, K.ED2_PUB, principals=["*"]) + "\n"),
    "key-cert-ca-weak": lambda: key_r(K.make_cert(K.ED_PUB, K.RSA1024_PUB) + "\n"),
    "key-private-unencrypted": lambda: key_r(K.ED_PRIV),
    "key-private-cipher-weak": lambda: key_r(K.make_private_ed25519(cipher="aes256-cbc")),
    "key-private-legacy-pem": lambda: key_r(K.make_legacy_rsa_pem()),
    "key-private-perms": lambda: _perm_case("priv", 0o644),
    "key-private-kdf-rounds": lambda: key_r(K.make_private_ed25519(cipher="aes256-ctr", rounds=8)),
    "key-private-comment-default": lambda: key_r(K.make_private_ed25519(comment="user@host")),
    "key-pair-mismatch": _key_pair_mismatch,
    "key-fido": lambda: key_r(K.make_sk_key(b"\x04" * 32, "ssh:")),
    # perms
    "perm-ssh-dir-writable": lambda: _perm_case("ssh_dir", 0o777),
    "perm-ssh-dir-loose": lambda: _perm_case("ssh_dir", 0o755),
    "perm-authorized-keys-writable": lambda: _perm_case("ak", 0o666),
    "perm-config-writable": lambda: _perm_case("sshd", 0o666),
    "perm-known-hosts-writable": lambda: _perm_case("kh", 0o666),
    "perm-public-key-writable": lambda: _perm_case("pub", 0o666),
    # lockout
    "lockout-no-auth-method": lambda: _lockout(CLEAN().replace("PubkeyAuthentication yes", "PubkeyAuthentication no"),
                                              K.clean_ak_text()),
    "lockout-password-off-no-key": lambda: _lockout(CLEAN(), None),
    "lockout-allowusers-only-root": lambda: _lockout(
        CLEAN().replace("PermitRootLogin prohibit-password", "PermitRootLogin no").replace("AllowUsers admin", "AllowUsers root"),
        K.clean_ak_text(), user="root"),
    "lockout-allowusers-excludes-user": lambda: _lockout(
        CLEAN().replace("AllowUsers admin", "AllowUsers alice"), K.clean_ak_text(), user="bob"),
    "lockout-denyusers-user": lambda: _lockout(CLEAN() + "DenyUsers admin\n", K.clean_ak_text(), user="admin"),
    "lockout-password-only": lambda: _lockout(
        CLEAN().replace("PubkeyAuthentication yes", "PubkeyAuthentication no")
               .replace("PasswordAuthentication no", "PasswordAuthentication yes"), None),
    "lockout-port-socket": lambda: _lockout(CLEAN().replace("Port 22", "Port 2222"), K.clean_ak_text()),
}


def test_every_rule_has_a_case():
    assert set(CASES) == set(rules.RULES), (set(rules.RULES) - set(CASES), set(CASES) - set(rules.RULES))


@pytest.mark.parametrize("rule_id", sorted(rules.RULES))
def test_rule_fires_from_its_case(rule_id: str):
    result = CASES[rule_id]()
    assert rule_id in result.rules_hit, (
        f"{rule_id} 가 안 걸렸다 — 걸린 규칙: {sorted(result.rules_hit)}")


def test_battery_ids_are_registered_rules():
    assert all(rule_id in rules.RULES for rule_id in CASES)


def test_clean_bundle_hits_none():
    result = audit.audit_bundle(K.clean_bundle())
    assert result.rules_hit == set()


def test_examples_before_hits_many_areas():
    b = B.Bundle()
    b.ctx = K.base_ctx(user="root")
    folder = EXAMPLES / "before"
    B.load_sshd(b, folder / "sshd_config")
    B.load_ssh_config(b, folder / "ssh_config")
    B.load_authorized_keys(b, folder / "authorized_keys")
    B.load_known_hosts(b, folder / "known_hosts")
    B.load_key(b, folder / "id_ed25519_before")
    result = audit.audit_bundle(b)
    areas = {rules.RULES[r].area for r in result.rules_hit}
    assert {"sshd", "crypto", "client", "ak", "kh", "key"} <= areas
