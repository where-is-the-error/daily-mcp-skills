"""authorized_keys · known_hosts · 키 파일의 규칙."""

from __future__ import annotations

import os

import sshkit as K
from ssh_guard import audit, bundle as B


def audit_ak(text: str, **ctx):
    b = K.new_bundle(**ctx)
    B.load_authorized_keys_text(b, text)
    return audit.audit_bundle(b)


def audit_kh(text: str, **ctx):
    b = K.new_bundle(**ctx)
    B.load_known_hosts_text(b, text)
    return audit.audit_bundle(b)


def audit_key_text(text: str, **ctx):
    b = K.new_bundle(**ctx)
    B.load_key_text(b, text)
    return audit.audit_bundle(b)


# ------------------------------------------------------------------ authorized_keys
def test_ak_unrestricted_non_root_warn():
    result = audit_ak(f"{K.ED_PUB} alice\n")
    assert "ak-unrestricted-key" in result.rules_hit and "ak-root-unrestricted" not in result.rules_hit


def test_ak_root_unrestricted_block():
    result = audit_ak(f"{K.ED_PUB} alice\n", user="root")
    assert "ak-root-unrestricted" in result.rules_hit


def test_ak_restrict_is_clean():
    result = audit_ak(K.clean_ak_text())
    assert result.rules_hit == set()


def test_ak_from_wildcard():
    result = audit_ak(f'from="*,203.0.113.10" {K.ED_PUB} x\n')
    assert "ak-from-wildcard" in result.rules_hit
    assert "ak-port-forwarding-open" in result.rules_hit  # restrict/no-port-forwarding 없음
    assert "ak-agent-forwarding-open" in result.rules_hit


def test_ak_from_specific_is_fine():
    result = audit_ak(f'no-port-forwarding,no-agent-forwarding,from="203.0.113.10" {K.ED_PUB} x\n')
    assert "ak-from-wildcard" not in result.rules_hit
    assert "ak-port-forwarding-open" not in result.rules_hit
    assert "ak-agent-forwarding-open" not in result.rules_hit


def test_ak_permitopen_any_block():
    result = audit_ak(f'restrict,permitopen="any" {K.ED_PUB} x\n')
    assert "ak-permitopen-any" in result.rules_hit
    result2 = audit_ak(f'restrict,permitopen="db.internal:5432" {K.ED_PUB} x\n')
    assert "ak-permitopen-any" not in result2.rules_hit


def test_ak_permitlisten_any():
    result = audit_ak(f'restrict,permitlisten="any" {K.ED_PUB} x\n')
    assert "ak-permitlisten-any" in result.rules_hit


def test_ak_cert_authority_note():
    result = audit_ak(f"restrict,cert-authority {K.ED_PUB} ca\n")
    assert "ak-cert-authority" in result.rules_hit


def test_ak_weak_key_types():
    result = audit_ak(f"restrict {K.DSA_PUB} dsa\nrestrict {K.RSA1024_PUB} r1\nrestrict {K.RSA2048_PUB} r2\n")
    assert "ak-weak-key-dss" in result.rules_hit
    assert "ak-rsa-small" in result.rules_hit
    assert "ak-rsa-2048" in result.rules_hit


def test_ak_duplicate_key():
    text = f"restrict {K.ED_PUB} a\nrestrict,from=\"203.0.113.10\" {K.ED_PUB} b\n"
    result = audit_ak(text)
    assert "ak-duplicate-key" in result.rules_hit


def test_ak_empty_file():
    result = audit_ak("# only comments\n\n")
    assert "ak-empty-file" in result.rules_hit


def test_ak_expiry_time_past_and_future():
    past = audit_ak(f'restrict,expiry-time="20200101" {K.ED_PUB} x\n')
    future = audit_ak(f'restrict,expiry-time="20990101" {K.ED_PUB} x\n')
    assert "ak-expired-option" in past.rules_hit
    assert "ak-expired-option" not in future.rules_hit


def test_ak_environment_and_tunnel_options():
    result = audit_ak(f'restrict,environment="LD_PRELOAD=/x.so",tunnel="0" {K.ED_PUB} x\n')
    assert "ak-environment-option" in result.rules_hit
    assert "ak-tunnel-option" in result.rules_hit


def test_ak_line_too_long():
    long_comment = "x" * 9000
    result = audit_ak(f"restrict {K.ED_PUB} {long_comment}\n")
    assert "ak-line-too-long" in result.rules_hit


def test_ak_fido_key_note_not_ak_rule():
    sk = K.make_sk_key(b"\x02" * 32, "ssh:")
    result = audit_ak(f"restrict {sk} fido\n")
    assert "ak-unrestricted-key" not in result.rules_hit
    assert result.rules_hit == set()  # ak 영역에서는 옵션 있는 FIDO 키가 깨끗


def test_ak_parse_issues_reach_audit():
    result = audit_ak(f"bogus-opt,restrict {K.ED_PUB} x\nssh-ed25519 !!! x\n")
    assert "ak-unknown-option" in result.rules_hit
    assert "ak-invalid-line" in result.rules_hit


# ------------------------------------------------------------------ known_hosts
def test_kh_clean():
    result = audit_kh(K.clean_kh_text())
    assert result.rules_hit == set()


def test_kh_empty():
    result = audit_kh("# nothing\n")
    assert "kh-empty" in result.rules_hit


def test_kh_weak_key_and_rsa2048():
    result = audit_kh(f"web1.example.com {K.RSA1024_PUB}\n")
    assert "kh-weak-key" in result.rules_hit
    result2 = audit_kh(f"web1.example.com {K.RSA2048_PUB}\n")
    assert "kh-rsa-2048" in result2.rules_hit and "kh-weak-key" not in result2.rules_hit
    result3 = audit_kh(f"web1.example.com {K.DSA_PUB}\n")
    assert "kh-weak-key" in result3.rules_hit


def test_kh_wildcard_host():
    result = audit_kh(f"*.example.com {K.ED_PUB}\n")
    assert "kh-wildcard-host" in result.rules_hit
    assert "kh-host-missing" not in result.rules_hit  # 와일드카드가 web1.example.com 에 맞는다


def test_kh_conflict_and_revoked_and_ca():
    text = (
        f"web1.example.com {K.ED_PUB}\n"
        f"web1.example.com {K.ED2_PUB}\n"
        f"@revoked web1.example.com {K.ED2_PUB}\n"
        f"@cert-authority *.example.com {K.ED_PUB}\n"
    )
    result = audit_kh(text)
    assert "kh-conflict" in result.rules_hit
    assert "kh-revoked" in result.rules_hit
    assert "kh-cert-authority" in result.rules_hit
    assert "kh-wildcard-host" in result.rules_hit


def test_kh_invalid_line():
    result = audit_kh("garbage\n")
    assert "kh-invalid-line" in result.rules_hit


# ------------------------------------------------------------------ 키 파일
def test_public_key_clean_ed25519():
    result = audit_key_text(K.ED_PUB + " alice@host\n")
    assert result.rules_hit == set()


def test_public_key_weak_types():
    assert "key-dss" in audit_key_text(K.DSA_PUB).rules_hit
    assert "key-rsa-small" in audit_key_text(K.RSA1024_PUB).rules_hit
    assert "key-rsa-2048" in audit_key_text(K.RSA2048_PUB).rules_hit
    assert "key-rsa-2048" not in audit_key_text(K.RSA3072_PUB).rules_hit
    assert "key-ecdsa-nist" in audit_key_text(K.ECDSA_PUB).rules_hit


def test_public_key_fido_note():
    sk = K.make_sk_key(b"\x03" * 32, "ssh:")
    assert "key-fido" in audit_key_text(sk).rules_hit


def test_public_key_parse_error_codes():
    assert "key-invalid-format" in audit_key_text("hello world").rules_hit
    assert "key-invalid-base64" in audit_key_text("ssh-ed25519 !!! x").rules_hit


def test_cert_valid_and_expired():
    valid = K.make_cert(K.ED_PUB, K.ED2_PUB, valid_after=0, valid_before=K.AT_TS + 100)
    result = audit_key_text(valid + "\n")
    assert "key-cert-expired" not in result.rules_hit
    expired = K.make_cert(K.ED_PUB, K.ED2_PUB, valid_after=0, valid_before=K.AT_TS - 1)
    assert "key-cert-expired" in audit_key_text(expired + "\n").rules_hit
    future = K.make_cert(K.ED_PUB, K.ED2_PUB, valid_after=K.AT_TS + 1000, valid_before=K.AT_TS + 2000)
    assert "key-cert-not-yet-valid" in audit_key_text(future + "\n").rules_hit


def test_cert_unbounded_wildcard_and_weak_ca():
    cert = K.make_cert(K.ED_PUB, K.RSA1024_PUB, principals=["*"], valid_before=0xFFFFFFFFFFFFFFFF)
    result = audit_key_text(cert + "\n")
    assert "key-cert-unbounded" in result.rules_hit
    assert "key-cert-wildcard-principals" in result.rules_hit
    assert "key-cert-ca-weak" in result.rules_hit


def test_private_unencrypted_and_encrypted():
    plain = audit_key_text(K.ED_PRIV)
    assert "key-private-unencrypted" in plain.rules_hit
    enc = audit_key_text(K.ED_PRIV_ENC)
    assert "key-private-unencrypted" not in enc.rules_hit


def test_private_weak_cipher_and_rounds():
    text = K.make_private_ed25519(comment="user@host", rounds=8, cipher="aes256-cbc")
    result = audit_key_text(text)
    assert "key-private-cipher-weak" in result.rules_hit
    assert "key-private-kdf-rounds" in result.rules_hit


def test_private_comment_default():
    text = K.make_private_ed25519(comment="user@host")
    result = audit_key_text(text)
    assert "key-private-comment-default" in result.rules_hit
    assert "key-private-unencrypted" in result.rules_hit


def test_private_legacy_pem():
    result = audit_key_text(K.make_legacy_rsa_pem())
    assert "key-private-legacy-pem" in result.rules_hit
    assert "key-private-unencrypted" not in result.rules_hit  # Proc-Type: ENCRYPTED


def test_private_rsa2048_note():
    result = audit_key_text(K.RSA2048_PRIV)
    assert "key-rsa-2048" in result.rules_hit


def test_private_perms_and_pair_mismatch(tmp_path):
    key = tmp_path / "id_ed25519"
    key.write_text(K.ED_PRIV)
    os.chmod(key, 0o644)
    (tmp_path / "id_ed25519.pub").write_text(K.ED2_PUB + " different\n")
    b = K.new_bundle()
    B.load_key(b, key)
    result = audit.audit_bundle(b)
    assert "key-private-perms" in result.rules_hit
    assert "key-pair-mismatch" in result.rules_hit


def test_private_pair_matches_and_clean(tmp_path):
    key = tmp_path / "id_ed25519"
    key.write_text(K.ED_PRIV_ENC)
    os.chmod(key, 0o600)
    (tmp_path / "id_ed25519.pub").write_text(K.ED_PUB + " alice@host\n")
    b = K.new_bundle()
    B.load_key(b, key)
    B.load_key(b, tmp_path / "id_ed25519.pub")
    result = audit.audit_bundle(b)
    assert "key-pair-mismatch" not in result.rules_hit
    assert "key-private-perms" not in result.rules_hit
    assert "key-private-unencrypted" not in result.rules_hit
