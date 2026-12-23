#!/usr/bin/env python3
"""examples/ 를 만든다 — before(위험한 한 벌) · after(안전한 한 벌).

    python3 tools/make_examples.py

키는 cryptography 로 새로 만든다(예제 전용, 비밀번호는 README 에 적힌 공개 문자열).
개인키 파일 권한은 0600 · .ssh 폴더가 아니면 폴더 권한은 검사하지 않는다.
git 은 실행 비트만 기억하므로 clone 뒤에는 `chmod 600 examples/*/id_ed25519_*` 가 필요하다.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import dsa, ec, ed25519, rsa  # noqa: E402

EXAMPLES = ROOT / "examples"
PASSPHRASE = b"ssh-guard-example"

BEFORE_SSHD = """\
# 예제용 — 일부러 위험한 sshd_config (ssh-guard before)
Port 22
ListenAddress 0.0.0.0
PermitRootLogin yes
PasswordAuthentication yes
KbdInteractiveAuthentication yes
ChallengeResponseAuthentication yes
PermitEmptyPasswords yes
PubkeyAuthentication yes
HostbasedAuthentication yes
GSSAPIAuthentication yes
MaxAuthTries 6
LoginGraceTime 2m
PermitUserEnvironment yes
IgnoreRhosts no
StrictModes no
UsePAM yes
AuthorizedKeysFile /srv/keys/authorized_keys
X11Forwarding yes
AllowTcpForwarding yes
GatewayPorts yes
PermitTunnel yes
AllowAgentForwarding yes
UseDNS yes
ClientAliveInterval 0
LogLevel ERROR
Banner none
KexAlgorithms diffie-hellman-group1-sha1,diffie-hellman-group-exchange-sha1,curve25519-sha256
Ciphers 3des-cbc,aes128-cbc,aes256-ctr
MACs hmac-md5-96,hmac-sha1,hmac-sha2-256-etm@openssh.com
PubkeyAcceptedAlgorithms ssh-rsa,ssh-ed25519
HostbasedAcceptedAlgorithms ssh-rsa
CASignatureAlgorithms ssh-rsa,ssh-ed25519
HostKey /etc/ssh/ssh_host_dsa_key
Subsystem sftp /usr/lib/openssh/sftp-server
"""

AFTER_SSHD = """\
# 예제용 — 안전한 sshd_config (ssh-guard after)
Port 22
ListenAddress 10.0.0.5
PermitRootLogin prohibit-password
PubkeyAuthentication yes
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitEmptyPasswords no
HostbasedAuthentication no
GSSAPIAuthentication no
AuthenticationMethods publickey
MaxAuthTries 3
LoginGraceTime 30
MaxSessions 4
AllowUsers admin
PermitUserEnvironment no
IgnoreRhosts yes
StrictModes yes
UsePAM yes
X11Forwarding no
AllowTcpForwarding no
GatewayPorts no
PermitTunnel no
AllowAgentForwarding no
UseDNS no
ClientAliveInterval 300
ClientAliveCountMax 2
LogLevel VERBOSE
Banner /etc/issue.net
KexAlgorithms sntrup761x25519-sha512@openssh.com,curve25519-sha256,curve25519-sha256@libssh.org,diffie-hellman-group16-sha512,diffie-hellman-group-exchange-sha256
Ciphers chacha20-poly1305@openssh.com,aes256-gcm@openssh.com,aes128-gcm@openssh.com,aes256-ctr,aes128-ctr
MACs hmac-sha2-512-etm@openssh.com,hmac-sha2-256-etm@openssh.com,umac-128-etm@openssh.com
PubkeyAcceptedAlgorithms ssh-ed25519,ecdsa-sha2-nistp256,ecdsa-sha2-nistp384,ecdsa-sha2-nistp521,rsa-sha2-512,rsa-sha2-256
Subsystem sftp internal-sftp
"""

BEFORE_CLIENT = """\
# 예제용 — 일부러 위험한 ssh_config (ssh-guard before)
Host *
  ForwardAgent yes
  ForwardX11 yes
  ServerAliveInterval 0
  StrictHostKeyChecking no
  UserKnownHostsFile /dev/null

Host web1
  HostName web1.example.com
  User root
  IdentityFile id_ed25519_before
  KexAlgorithms diffie-hellman-group14-sha1,curve25519-sha256
  Ciphers aes128-cbc,aes256-ctr
  MACs hmac-sha1,hmac-sha2-256-etm@openssh.com
  HostKeyAlgorithms ssh-rsa,ssh-ed25519
  PubkeyAcceptedAlgorithms ssh-rsa,rsa-sha2-256
"""

AFTER_CLIENT = """\
# 예제용 — 안전한 ssh_config (ssh-guard after)
Host web1
  HostName web1.example.com
  User admin
  Port 22
  IdentityFile id_ed25519_after
  IdentitiesOnly yes
  StrictHostKeyChecking ask
  ForwardAgent no
  ForwardX11 no
  ServerAliveInterval 60
  ServerAliveCountMax 3
  KexAlgorithms curve25519-sha256,diffie-hellman-group16-sha512
  Ciphers chacha20-poly1305@openssh.com,aes256-gcm@openssh.com,aes256-ctr
  MACs hmac-sha2-512-etm@openssh.com,hmac-sha2-256-etm@openssh.com
  HostKeyAlgorithms ssh-ed25519,rsa-sha2-512,rsa-sha2-256
  PubkeyAcceptedAlgorithms ssh-ed25519,rsa-sha2-512,rsa-sha2-256
"""

README = """\
# examples — before / after

| 파일 | before (위험) | after (안전) |
|---|---|---|
| `sshd_config` | PermitRootLogin yes · PermitEmptyPasswords yes · GatewayPorts yes · StrictModes no · SHA-1 KEX · 3DES-CBC · hmac-md5 … | 키 전용 · AllowUsers admin · 하드닝 알고리즘 · 배너 · ClientAlive |
| `ssh_config` | `Host *` 먼저 · StrictHostKeyChecking no · UserKnownHostsFile /dev/null · ForwardAgent yes · User root · 약한 알고리즘 | `Host web1` 만 · StrictHostKeyChecking ask · IdentitiesOnly yes · 암호화된 키 |
| `authorized_keys` | 옵션 없는 키 · from="*" · permitopen="any" · DSA · RSA 1024 · 중복 | `restrict,from="203.0.113.10"` + ed25519 |
| `known_hosts` | RSA 1024 · 와일드카드 호스트 · 같은 호스트에 다른 키 둘 · @revoked | `web1.example.com` ed25519 하나 |
| `id_ed25519_*` | 암호 없는 개인키 · 권한 0644 (예제에서는 chmod 644) | 암호 있는 개인키(aes256-ctr) · 0600 |

`after/id_ed25519_after` 의 암호는 예제용 공개 문자열 `ssh-guard-example` 이다.
git 은 실행 비트만 기억하므로 clone 뒤에는 다음을 한 번 실행한다:

    chmod 600 examples/after/id_ed25519_after examples/before/id_ed25519_before

확인:

    python3 -m ssh_guard.cli check examples/before/sshd_config --ssh-config examples/before/ssh_config \\
        --authorized-keys examples/before/authorized_keys --known-hosts examples/before/known_hosts \\
        --key examples/before/id_ed25519_before --key examples/before/id_ed25519_before.pub \\
        --user root --host web1.example.com --addr 203.0.113.10 --lport 22 --alias web1 \\
        --now 2026-12-23T00:00:00Z

    python3 -m ssh_guard.cli check examples/after/sshd_config --ssh-config examples/after/ssh_config \\
        --authorized-keys examples/after/authorized_keys --known-hosts examples/after/known_hosts \\
        --key examples/after/id_ed25519_after --key examples/after/id_ed25519_after.pub \\
        --user admin --host web1.example.com --addr 203.0.113.10 --lport 22 --alias web1 \\
        --now 2026-12-23T00:00:00Z
"""


def ssh_pub(key) -> str:
    return key.public_key().public_bytes(serialization.Encoding.OpenSSH,
                                         serialization.PublicFormat.OpenSSH).decode()


def openssh_priv(key, passphrase: bytes | None = None) -> str:
    enc = serialization.BestAvailableEncryption(passphrase) if passphrase else serialization.NoEncryption()
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, enc).decode()


def main() -> int:
    before = EXAMPLES / "before"
    after = EXAMPLES / "after"
    before.mkdir(parents=True, exist_ok=True)
    after.mkdir(parents=True, exist_ok=True)

    # ---- before 키들
    key_before = ed25519.Ed25519PrivateKey.generate()
    pub_before = ssh_pub(key_before)
    (before / "id_ed25519_before").write_text(openssh_priv(key_before), encoding="utf-8")
    (before / "id_ed25519_before.pub").write_text(f"{pub_before} admin@laptop\n", encoding="utf-8")

    rsa1024 = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    pub_rsa1024 = ssh_pub(rsa1024)
    key_backup = ed25519.Ed25519PrivateKey.generate()
    pub_backup = ssh_pub(key_backup)
    dsa_key = dsa.generate_private_key(key_size=1024)
    pub_dsa = ssh_pub(dsa_key)
    kh_key_a = ed25519.Ed25519PrivateKey.generate()
    kh_key_b = ed25519.Ed25519PrivateKey.generate()
    pub_kh_a = ssh_pub(kh_key_a)
    pub_kh_b = ssh_pub(kh_key_b)

    (before / "authorized_keys").write_text(
        f"{pub_before} admin@laptop\n"
        f'from="*",permitopen="any" {pub_backup} backup@old\n'
        f"{pub_dsa} legacy@dsa\n"
        f"{pub_rsa1024} old@rsa1024\n"
        f"{pub_before} admin@laptop-duplicate\n",
        encoding="utf-8",
    )
    (before / "known_hosts").write_text(
        f"web1.example.com {pub_rsa1024}\n"
        f"*.example.com {pub_kh_a}\n"
        f"web1.example.com {pub_kh_a}\n"
        f"web1.example.com {pub_kh_b}\n"
        f"@revoked web1.example.com {pub_kh_b}\n",
        encoding="utf-8",
    )
    (before / "sshd_config").write_text(BEFORE_SSHD, encoding="utf-8")
    (before / "ssh_config").write_text(BEFORE_CLIENT, encoding="utf-8")

    # ---- after 키들
    key_after = ed25519.Ed25519PrivateKey.generate()
    pub_after = ssh_pub(key_after)
    (after / "id_ed25519_after").write_text(openssh_priv(key_after, PASSPHRASE), encoding="utf-8")
    (after / "id_ed25519_after.pub").write_text(f"{pub_after} admin@ssh-guard.example\n", encoding="utf-8")
    (after / "authorized_keys").write_text(
        f'restrict,from="203.0.113.10" {pub_after} admin@ssh-guard.example\n',
        encoding="utf-8",
    )
    (after / "known_hosts").write_text(f"web1.example.com {pub_after}\n", encoding="utf-8")
    (after / "sshd_config").write_text(AFTER_SSHD, encoding="utf-8")
    (after / "ssh_config").write_text(AFTER_CLIENT, encoding="utf-8")

    EXAMPLES.joinpath("README.md").write_text(README, encoding="utf-8")

    for folder in (before, after):
        for item in folder.iterdir():
            if item.name in ("id_ed25519_before", "id_ed25519_after"):
                os.chmod(item, 0o600)
            else:
                os.chmod(item, 0o644)
    print("examples/ 생성 완료")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
