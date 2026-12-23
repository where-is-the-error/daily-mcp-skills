"""examples/before → examples/after — 0/100 보류 → 100/100 통과."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from ssh_guard import audit, bundle as B

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
CTX = {"user": "admin", "host": "web1.example.com", "addr": "203.0.113.10", "lport": 22,
       "alias": "web1", "now": "2026-12-23T00:00:00Z"}


def _load(folder: Path, ctx: dict) -> B.Bundle:
    b = B.Bundle()
    b.ctx = dict(ctx)
    B.load_sshd(b, folder / "sshd_config")
    B.load_ssh_config(b, folder / "ssh_config")
    B.load_authorized_keys(b, folder / "authorized_keys")
    B.load_known_hosts(b, folder / "known_hosts")
    B.load_key(b, folder / "id_ed25519_after" if (folder / "id_ed25519_after").exists() else folder / "id_ed25519_before")
    B.load_key(b, folder / "id_ed25519_after.pub" if (folder / "id_ed25519_after.pub").exists() else folder / "id_ed25519_before.pub")
    return b


def test_before_is_zero_and_hold():
    b = _load(EXAMPLES / "before", {**CTX, "user": "root"})
    result = audit.audit_bundle(b)
    assert result.score == 0 and result.verdict == "hold"
    assert result.counts["block"] >= 15
    for rule in ("sshd-permit-root-yes", "crypto-kex-weak", "crypto-ciphers-weak", "crypto-macs-weak",
                 "ak-root-unrestricted", "ak-permitopen-any", "kh-weak-key", "kh-conflict",
                 "client-strict-hostkey-no", "client-knownhosts-devnull", "key-private-unencrypted",
                 "crypto-client-kex-weak", "client-star-first"):
        assert rule in result.rules_hit, rule


def test_after_is_100_pass(tmp_path):
    target = tmp_path / "after"
    shutil.copytree(EXAMPLES / "after", target)
    os.chmod(target / "id_ed25519_after", 0o600)  # git 은 실행 비트만 기억한다
    b = _load(target, CTX)
    result = audit.audit_bundle(b)
    assert result.score == 100, [(f.rule, f.detail) for f in result.findings]
    assert result.verdict == "pass" and result.findings == []


def test_after_without_chmod_flags_key_perms(tmp_path):
    target = tmp_path / "after"
    shutil.copytree(EXAMPLES / "after", target)
    os.chmod(target / "id_ed25519_after", 0o644)
    b = _load(target, CTX)
    result = audit.audit_bundle(b)
    assert "key-private-perms" in result.rules_hit
    assert "client-identity-perms" in result.rules_hit
    assert result.verdict == "hold"


def test_examples_have_no_private_key_material_in_output():
    from ssh_guard import report
    target = EXAMPLES / "after"
    b = _load(target, CTX)
    text = report.keys_text(b)
    assert "OPENSSH PRIVATE KEY" not in text
    assert "b3BlbnNzaC1rZXktdjE" not in text
    assert "SHA256:" in text
