"""알고리즘 분류 — 약함·현대성·토큰."""

from __future__ import annotations

from ssh_guard import crypto


def test_kex_weak():
    assert crypto.kex_weak("diffie-hellman-group1-sha1")
    assert crypto.kex_weak("diffie-hellman-group14-sha1")
    assert crypto.kex_weak("diffie-hellman-group-exchange-sha1")
    assert crypto.kex_weak("gss-group1-sha1-abc")
    assert crypto.kex_weak("curve25519-sha256") is None
    assert crypto.kex_weak("diffie-hellman-group16-sha512") is None
    assert crypto.kex_weak("sntrup761x25519-sha512@openssh.com") is None


def test_cipher_weak():
    assert crypto.cipher_weak("3des-cbc")
    assert crypto.cipher_weak("aes128-cbc")
    assert crypto.cipher_weak("arcfour256")
    assert crypto.cipher_weak("none")
    assert crypto.cipher_weak("aes256-ctr") is None
    assert crypto.cipher_weak("chacha20-poly1305@openssh.com") is None
    assert crypto.cipher_weak("aes256-gcm@openssh.com") is None


def test_mac_weak():
    assert crypto.mac_weak("hmac-md5-96")
    assert crypto.mac_weak("hmac-sha1")
    assert crypto.mac_weak("hmac-sha1-etm@openssh.com")
    assert crypto.mac_weak("umac-64@openssh.com")
    assert crypto.mac_weak("hmac-sha2-256") is None
    assert crypto.mac_weak("hmac-sha2-512-etm@openssh.com") is None
    assert crypto.mac_weak("umac-128-etm@openssh.com") is None


def test_rsa_sha1_and_dss_tokens():
    assert crypto.rsa_sha1_token("ssh-rsa")
    assert crypto.rsa_sha1_token("ssh-rsa-cert-v01@openssh.com")
    assert not crypto.rsa_sha1_token("rsa-sha2-256")
    assert crypto.dss_token("ssh-dss") and crypto.dss_token("ssh-dss-cert-v01@openssh.com")
    assert not crypto.dss_token("ssh-ed25519")


def test_modernity_checks():
    assert crypto.kex_modern("curve25519-sha256") and crypto.kex_modern("sntrup761x25519-sha512@openssh.com")
    assert crypto.kex_modern("ecdh-sha2-nistp256") and not crypto.kex_modern("diffie-hellman-group16-sha512")
    assert crypto.cipher_aead("chacha20-poly1305@openssh.com") and crypto.cipher_aead("aes256-gcm@openssh.com")
    assert not crypto.cipher_aead("aes256-ctr")
    assert crypto.mac_etm("hmac-sha2-256-etm@openssh.com") and not crypto.mac_etm("hmac-sha2-256")


def test_hostkey_path_kind():
    assert crypto.hostkey_path_kind("/etc/ssh/ssh_host_ed25519_key") == "ed25519"
    assert crypto.hostkey_path_kind("/etc/ssh/ssh_host_ecdsa_key") == "ecdsa"
    assert crypto.hostkey_path_kind("/etc/ssh/ssh_host_dsa_key") == "dsa"
    assert crypto.hostkey_path_kind("/etc/ssh/ssh_host_rsa_key") == "rsa"
    assert crypto.hostkey_path_kind("/etc/ssh/ssh_host_foo_key") == "other"


def test_split_list_accepts_commas_and_spaces():
    assert crypto.split_list("a,b c,,d ") == ["a", "b", "c", "d"]


def test_weak_details():
    assert [(t, w) for t, w in crypto.weak_kex_detail(["curve25519-sha256", "group1-sha1-extra", "diffie-hellman-group1-sha1"])]
    assert crypto.weak_cipher_detail(["aes256-ctr", "3des-cbc"])[0][0] == "3des-cbc"
    assert crypto.weak_mac_detail(["hmac-sha2-256-etm@openssh.com", "hmac-md5"])[0][0] == "hmac-md5"


def test_hardened_block_has_no_weak_items():
    text = crypto.HARDENED_BLOCK
    kex = [line for line in text.splitlines() if line.startswith("KexAlgorithms")][0].split(None, 1)[1]
    ciphers = [line for line in text.splitlines() if line.startswith("Ciphers")][0].split(None, 1)[1]
    macs = [line for line in text.splitlines() if line.startswith("MACs")][0].split(None, 1)[1]
    assert crypto.weak_kex_detail(crypto.split_list(kex)) == []
    assert crypto.weak_cipher_detail(crypto.split_list(ciphers)) == []
    assert crypto.weak_mac_detail(crypto.split_list(macs)) == []
    assert any(crypto.kex_modern(t) for t in crypto.split_list(kex))
    assert any(crypto.cipher_aead(t) for t in crypto.split_list(ciphers))
    assert any(crypto.mac_etm(t) for t in crypto.split_list(macs))
    pub = [line for line in text.splitlines() if line.startswith("PubkeyAcceptedAlgorithms")][0]
    assert "ssh-rsa" not in pub.split(None, 1)[1].split(",")
