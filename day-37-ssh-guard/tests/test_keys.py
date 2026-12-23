"""키 파서 — 공개키 와이어 형식 · 인증서 · openssh-key-v1 · authorized_keys · known_hosts."""

from __future__ import annotations

import base64
import hashlib

import sshkit as K
from ssh_guard import keys


def fp(blob: bytes) -> str:
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


def test_ed25519_public():
    parsed = keys.parse_public_key_line(K.ED_PUB + " alice@host", 3)
    assert parsed.error is None
    key = parsed.key
    assert key.key_type == "ssh-ed25519" and key.bits == 256
    assert key.comment == "alice@host" and key.line == 3
    assert key.fingerprint == fp(K.pub_blob(K.ED_PUB))
    assert key.fingerprint.startswith("SHA256:") and "=" not in key.fingerprint


def test_rsa_bits_by_size():
    for line, bits in ((K.RSA1024_PUB, 1024), (K.RSA2048_PUB, 2048), (K.RSA3072_PUB, 3072)):
        key = keys.parse_public_key_line(line).key
        assert key.key_type == "ssh-rsa" and key.bits == bits and key.rsa_bits == bits


def test_ecdsa_curves():
    key = keys.parse_public_key_line(K.ECDSA_PUB).key
    assert key.key_type == "ecdsa-sha2-nistp256" and key.bits == 256 and key.curve == "nistp256"
    key = keys.parse_public_key_line(K.ECDSA_P384_PUB).key
    assert key.bits == 384 and key.curve == "nistp384"


def test_dsa_public():
    key = keys.parse_public_key_line(K.DSA_PUB).key
    assert key.key_type == "ssh-dss" and key.bits == 1024


def test_sk_ed25519_public():
    line = K.make_sk_key(b"\x01" * 32, "ssh:example")
    key = keys.parse_public_key_line(line).key
    assert key.key_type == "sk-ssh-ed25519@openssh.com" and key.bits == 256
    assert key.application == "ssh:example"


def test_certificate_fields():
    cert_line = K.make_cert(K.ED_PUB, K.ED2_PUB, serial=42, key_id="alice@example",
                            principals=["alice", "deploy"], valid_after=100, valid_before=200)
    key = keys.parse_public_key_line(cert_line).key
    assert key.is_cert and key.key_type == "ssh-ed25519-cert-v01@openssh.com" and key.bits == 256
    cert = key.cert
    assert cert.serial == 42 and cert.cert_type == 1 and cert.key_id == "alice@example"
    assert cert.principals == ["alice", "deploy"]
    assert cert.valid_after == 100 and cert.valid_before == 200
    assert cert.signature_key_type == "ssh-ed25519" and cert.signature_key_bits == 256
    assert key.fingerprint == fp(K.pub_blob(cert_line))


def test_cert_rsa_ca_bits():
    cert_line = K.make_cert(K.ED_PUB, K.RSA1024_PUB)
    cert = keys.parse_public_key_line(cert_line).key.cert
    assert cert.signature_key_type == "ssh-rsa" and cert.signature_key_bits == 1024


def test_invalid_format_no_key_type():
    parsed = keys.parse_public_key_line("hello world")
    assert parsed.key is None and parsed.error_code == "key-invalid-format"


def test_invalid_base64():
    parsed = keys.parse_public_key_line("ssh-ed25519 !!!notbase64!!! x")
    assert parsed.error_code == "key-invalid-base64"


def test_type_mismatch_between_line_and_blob():
    b64 = K.RSA2048_PUB.split()[1]
    parsed = keys.parse_public_key_line(f"ssh-ed25519 {b64} x")
    assert parsed.key is None and parsed.error_code == "key-invalid-format"


def test_trailing_bytes():
    blob = K.pub_blob(K.ED_PUB) + b"\x00\x01"
    line = f"ssh-ed25519 {K.b64(blob)}"
    parsed = keys.parse_public_key_line(line)
    assert parsed.error_code == "key-trailing-bytes"


def test_unsupported_type():
    blob = K.w_string(b"ssh-future") + K.w_string(b"abc")
    parsed = keys.parse_public_key_line(f"ssh-future {K.b64(blob)}")
    assert parsed.error_code == "key-unsupported-type"


def test_private_ed25519_unencrypted():
    info = keys.parse_private_key_text(K.ED_PRIV)
    assert info.format == "openssh-key-v1" and info.encrypted is False
    assert info.key_type == "ssh-ed25519" and info.bits == 256
    assert info.public is not None and info.public.fingerprint == fp(K.pub_blob(K.ED_PUB))
    assert info.issues == []


def test_private_ed25519_encrypted():
    info = keys.parse_private_key_text(K.ED_PRIV_ENC)
    assert info.encrypted is True and info.cipher == "aes256-ctr" and info.kdf == "bcrypt"
    assert info.kdf_rounds is not None and info.kdf_rounds >= 16
    assert info.key_type == "ssh-ed25519" and info.bits == 256
    assert info.comment is None


def test_private_rsa_unencrypted():
    info = keys.parse_private_key_text(K.RSA2048_PRIV)
    assert info.key_type == "ssh-rsa" and info.bits == 2048 and info.encrypted is False


def test_private_synthetic_comment_and_rounds():
    text = K.make_private_ed25519(comment="user@host", rounds=8, cipher="aes256-ctr")
    info = keys.parse_private_key_text(text)
    assert info.encrypted is True and info.kdf_rounds == 8 and info.bits == 256
    plain = K.make_private_ed25519(comment="user@host")
    info2 = keys.parse_private_key_text(plain)
    assert info2.encrypted is False and info2.comment == "user@host"


def test_private_legacy_pem():
    info = keys.parse_private_key_text(K.make_legacy_rsa_pem())
    assert info.legacy_pem is True and info.encrypted is True and info.key_type == "ssh-rsa"


def test_private_pkcs8_encrypted():
    info = keys.parse_private_key_text("-----BEGIN ENCRYPTED PRIVATE KEY-----\nAAAA\n-----END ENCRYPTED PRIVATE KEY-----\n")
    assert info.format == "pkcs8-encrypted" and info.encrypted is True


def test_private_unknown_text():
    info = keys.parse_private_key_text("not a key")
    assert info.issues and info.format == "unknown"
    assert keys.looks_like_private_key(K.ED_PRIV) is True
    assert keys.looks_like_private_key(K.ED_PUB) is False


def test_authorized_keys_bare_and_options():
    text = (
        "# comment line\n"
        f"\n{K.ED_PUB} alice@laptop\n"
        f'restrict,from="203.0.113.10,203.0.113.11",command="echo hi there" {K.ED2_PUB} backup\n'
    )
    parsed = keys.parse_authorized_keys_text(text)
    assert parsed.skipped_comments == 1
    assert len(parsed.entries) == 2 and parsed.issues == []
    first, second = parsed.entries
    assert first.options == {} and first.key.comment == "alice@laptop"
    assert first.line == 3
    assert second.options["restrict"] is True
    assert second.options["from"] == "203.0.113.10,203.0.113.11"
    assert second.options["command"] == "echo hi there"
    assert second.restricted is True and first.restricted is False


def test_authorized_keys_unknown_option_and_invalid_line():
    text = f"no-ptyy,no-pty,verify-required {K.ED_PUB} x\nssh-ed25519 !!!bad!!! x\n"
    parsed = keys.parse_authorized_keys_text(text)
    assert len(parsed.entries) == 1
    assert [code for code, _, _ in parsed.issues] == ["ak-unknown-option", "ak-invalid-line"]


def test_authorized_keys_unterminated_quote():
    text = f'command="echo hi {K.ED_PUB} x\n'
    parsed = keys.parse_authorized_keys_text(text)
    assert parsed.entries == [] and parsed.issues[0][0] == "ak-invalid-line"


def test_known_hosts_plain_hashed_marker():
    hashed = f"|1|abc=|def= {K.ED_PUB}"
    text = (
        f"web1.example.com {K.ED_PUB}\n"
        f"[web2.example.com]:2222 {K.ED2_PUB}\n"
        f"@cert-authority *.example.com {K.ED_PUB}\n"
        f"@revoked web3.example.com {K.ED2_PUB}\n"
        f"{hashed}\n"
        "# comment\n"
        f"garbage line\n"
    )
    parsed = keys.parse_known_hosts_text(text)
    assert len(parsed.entries) == 5
    assert parsed.entries[0].hosts == ["web1.example.com"] and parsed.entries[0].markers == []
    assert parsed.entries[1].hosts == ["[web2.example.com]:2222"]
    assert parsed.entries[2].markers == ["@cert-authority"]
    assert parsed.entries[3].markers == ["@revoked"]
    assert parsed.entries[4].hashed is True
    assert [code for code, _, _ in parsed.issues] == ["kh-invalid-line"]
    assert keys.host_in_entry("web1.example.com", parsed.entries[0]) is True
    assert keys.host_in_entry("web1.example.com", parsed.entries[4]) is False  # 해시는 판정하지 않는다


def test_known_hosts_bad_marker():
    parsed = keys.parse_known_hosts_text(f"@bogus web1 {K.ED_PUB}\n")
    assert parsed.entries == [] and parsed.issues[0][0] == "kh-invalid-line"


def test_fingerprint_known_vector_shape():
    key = keys.parse_public_key_line(K.ED_PUB).key
    assert len(key.fingerprint) == 7 + 43  # "SHA256:" + 43자 (32바이트 base64, 패딩 없음)
