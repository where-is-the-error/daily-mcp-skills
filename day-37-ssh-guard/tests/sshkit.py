"""테스트 공용 — 정적 키(한 번 만들어 둔 것) · 와이어 작성기 · 인증서/개인키 합성기 · 번들 도우미.

외부 라이브러리 없이 테스트가 돌도록 키 재료는 상수로 둔다.
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ssh_guard import audit as audit_mod  # noqa: E402
from ssh_guard import bundle as bundle_mod  # noqa: E402
from ssh_guard import keys as keys_mod  # noqa: E402

AT = "2026-12-23T00:00:00Z"
AT_TS = 1797984000  # 2026-12-23T00:00:00Z
USER = "admin"
HOST = "web1.example.com"
ADDR = "203.0.113.10"
ALIAS = "web1"

ED_PUB = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFAP3cyBcgtyd88OTwW/+u66p20UPiqEzDsVJLCA4vfe'

ED_PRIV = '-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQAAAAAAAAABAAAAMwAAAAtz\nc2gtZWQyNTUxOQAAACBQD93MgXILcnfPDk8Fv/ruuqdtFD4qhMw7FSSwgOL33gAA\nAIjKz8Ooys/DqAAAAAtzc2gtZWQyNTUxOQAAACBQD93MgXILcnfPDk8Fv/ruuqdt\nFD4qhMw7FSSwgOL33gAAAEBPlVaG2RSJYEMt7iJReogqsC0gjwZcG4VTDnM9IH3l\nplAP3cyBcgtyd88OTwW/+u66p20UPiqEzDsVJLCA4vfeAAAAAAECAwQF\n-----END OPENSSH PRIVATE KEY-----\n'

ED_PRIV_ENC = '-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAACmFlczI1Ni1jdHIAAAAGYmNyeXB0AAAAGAAAABBZ\nDY7nbsdcKo3+FyHIVH50AAAAEAAAAAEAAAAzAAAAC3NzaC1lZDI1NTE5AAAAIFAP\n3cyBcgtyd88OTwW/+u66p20UPiqEzDsVJLCA4vfeAAAAkMWEHCtFREJRtzMzttvl\nawLEewCvUv95nNSqnhCkDuaFtvRgdK9Rx71/g8tvPtnv5btGqaK7h+BXncN+g+qQ\niFjesZMPD72MDoaVU5rBX206MdbsNyiCG6uDJM6wc04ZcT1YbKRGWKn76kWUA7na\ncMEbPaYU73EeUernxxmfGSPNyUNE+e1a0n4dXkkFqVV/Lg==\n-----END OPENSSH PRIVATE KEY-----\n'

ED2_PUB = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAICLnreuBLFhuU1OdF19Qup4LhaPTo6Gb091TZERRb3aw'

RSA1024_PUB = 'ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAAAgQC/2pKq7NsTGAtIIqTPWvhmI96uvvxmKJnFts4+sILmxr2zWR3NeLZZpXzgJCF6FsWtkmrv+SCgYEZEnaZOitaD2CeGAicFTfvmLBP1FS14rDljuiT/I715AI2SAoJNVsuuezwP02CE28lnrh4mkIQcp/mkvxBLtiBYllGWeyBFDQ=='

RSA2048_PUB = 'ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQCWdkKEPBEXyykfhtj+0UqQKTuorQeWzmd1JZdwrYqvof9E4FezPruNczPvciNZkamBFYpx9RxTSKlRtl/s39/uVGfT1uwPKcg/uKyoA+DtYdHMTrNT6j1vh1K/+HFhj8cr3icxw6e/aNL/l9l98qbcLrAhkKVHYv7jBboAgUuok36Y4kSb8GlpNL1n7akl1aZf95+X6sKRGu9PJSnV9XWzXJY8lIN4aS9FneksN+9MMBF6Hlyfd0eQbykx4VA1sfvUcNtp9XPhXX+ZcNKLxqHJ4YRqanWh5qLcLENqM9Q948AdAbC7HkMk45a1pijyJDy2JZ01Cjiw48oPqtEFpa3B'

RSA3072_PUB = 'ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABgQDT5PWZaN6OVXHh9kR4KZ7sJWe0u4z3BEWMFqq9LlZjVsLIs+pHbAGEtUbKRJNJ/KhMlp0CMUKPpnZni29dQF50Bu5WKyq7lPrzwh/9CM2VmTkjA0eNFDy8S+rj/2EqPiLJiyH7ALeRuF41eIWC2bor/Kh2+X896/UzwwOwYW1HbREY58IdunzxzzflIPmIIFZtQ9iAjgOK2+FjX6puXlZNvCjAVT4t6QhutFo2HGwwxlK45asq3mQCqDAXPZqHg7378nlNFAOEnZRdoG3PgVVZgP/lWnFOfNc8zoRVwzxXRu+QciIPO+0CFcUF7vjhSoyh0/slvAmEuKwazwGNHchJrpMIqaPLTWY1mwhuUwHXI0RmdI8tVfX3+91cPS2+489AJBn4q8omfOioxxaiD9npESsXbj/57DMH3didFmWFgBKIh8JsXuq1M9nXpnvx/JsDpRamSUwGk8SFpLuoQKUwhYWMUIO5664Ypzj3XprLws+DQrf0D+nSb+rIJ6H1++0='

ECDSA_PUB = 'ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTYAAAAIbmlzdHAyNTYAAABBBLCfg/cCxJ1VLo3t1nTkDIrsclimPQZ/2hMyR/sb+TQFV6vO3+gD1hxY/UysXMHM93v5Z44uqlSbb+wx2LDvttc='

ECDSA_P384_PUB = 'ecdsa-sha2-nistp384 AAAAE2VjZHNhLXNoYTItbmlzdHAzODQAAAAIbmlzdHAzODQAAABhBFhRzA/VDIi85/6gfxHF/PLGSZyVgSyFR7fYauD8yWiDgChnab/bwOqqxIcNwiQ+tK0qdJbGwAZEcGIK6xu1qjpH+057GYVrfReKZLo7HfSbySQhM98YO26vz6+JSzm6pg=='

DSA_PUB = 'ssh-dss AAAAB3NzaC1kc3MAAACBAN2T21CPZtoBZHHx1EfSS1JVQ1EcSTx8arpSirnLnHBXKqs4PRtHGgood2Qej7QvVJ6zeQLkQlAoOmnQ1KS4HZFVMPckTyA/avJvK8Hmvl1CLAuq41G+mMUzmZfE8gaixzCS65SuqrSr4lfs10fSRslc4Dszxk3/mC/6WbH/XVfLAAAAFQCEH4ie4akeNNe499aTAZz9yoqvFwAAAIEAsbyQ2kv2/0G9j9TQgU3oZW70vMn/5Foo6+fHbhOKm8dFUlKlCapvxdgkY0rInV/cgC5hdzpk/4F9bqu3LzTdGnJqk6gG2scsxZ7yHyseBA0xUyug8XyIruumg2YqGAQKKiG7mWRcdRLG6s4ZciHIX5cGUenWrCO4ZeOTQp1yVJ8AAACBALzZs0z+WCbmbMRQ9P/v4TFvhwu8h33xk8Qmro4V2FDSaUJb3AHUY/RVFWFzrh2n92FIw44cmaSijWc1775gPN5lTZcKW1uKXKLF+xwEb6Ch0MWtLetw+RYMsE9JsT+Ocs+wyA9kE3J+7bYzs5g6nHfh/ALQ8Shj0h51BLBCWzLa'

RSA2048_PRIV = '-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQAAAAAAAAABAAABFwAAAAdz\nc2gtcnNhAAAAAwEAAQAAAQEAhnunBSG+XTGubC6wq/M4qD70U9J+lndPR3SfwE1Z\nXU/bVQWQalu09LJcIgFQmohbWrtx6Un2Hd7OfDyH2PrpOeSJNJcU7Msv4dGfTL8l\nwwIXxUAEmg2ftBc2vf333SU7gk9pGOc9v9eQ8zw1KoX7DYwi9E8uAzsg9nXyt0R2\nLLmD2JPb8oF0BProOvxC+YFjiwiRsT7q4VogwyNt4S5AdZu4kYNpOXZq5W4uKIIY\nDS2EJZx8XjdASIyazoz5U7R2D96OOOxzX93l3vM7UI7Gg53p27xFkZ5hJXW3nfDJ\nNwRcxwmzHOao6/Q9Fedj87pshfVZuHU6jWvAOwntd9iajQAAA7ixXRL8sV0S/AAA\nAAdzc2gtcnNhAAABAQCGe6cFIb5dMa5sLrCr8zioPvRT0n6Wd09HdJ/ATVldT9tV\nBZBqW7T0slwiAVCaiFtau3HpSfYd3s58PIfY+uk55Ik0lxTsyy/h0Z9MvyXDAhfF\nQASaDZ+0Fza9/ffdJTuCT2kY5z2/15DzPDUqhfsNjCL0Ty4DOyD2dfK3RHYsuYPY\nk9vygXQE+ug6/EL5gWOLCJGxPurhWiDDI23hLkB1m7iRg2k5dmrlbi4oghgNLYQl\nnHxeN0BIjJrOjPlTtHYP3o447HNf3eXe8ztQjsaDnenbvEWRnmEldbed8Mk3BFzH\nCbMc5qjr9D0V52PzumyF9Vm4dTqNa8A7Ce132JqNAAAAAwEAAQAAAQBBKv5+oCFt\na7vINL/sM0qLTSZ80A4DwAEs8TjQqSra6u2wP6gBwjroMN4wpE549AbA6wCCOhMH\n2oZY8cQqwzvtj+9lCqlbLgMf/MKjICWeYA9AyIryVBPF41Hls4I/KeGyfeTB6pyj\nsERPeieRWaeUown1NcFoU2jfxbw+TvCtLuz+afgOCliPDvTlbG9h8GvW+OPeJMh3\nIDsR4MyhXW1qV6ynkDc4dLsJlj1dfTgd4OiVDRmX1kW2G/eD/uuX6Q5QxtqVgam0\nuanj2fkWQg5Ii5w/j7Y90x7T15eggZiYpvwJmiSi1v8Esj8STqGy/mlabL94L8kr\neMNLxhnHhnPJAAAAgDKCFpyA9XnP+SO1LOA1/3pLHjPzIXkYPuqOq3roo4WF6qbZ\nUsyD++ZbOb1gcuQ5p63I4/BYXjsDkBKAsPOXprq58cSrQWlHBUtYFQ2EISp90rfq\n8FPSgEeGt793AzKA4UdkRPyUYm8sj0vgKm/kHBfUIB5wGP5WeZ8Idxp5KuLdAAAA\ngQC6rX8+neBs+YeNgZH7snuO+0wocjBwTNz5BJzVAmwbywUT5LprasDGJPXSBwe9\nF7Qp9hBrAooQvPb9I2rR7jOXxFBZI10II3JSVcsWq1Fi9wF1y/HNYm4p8t8brh9S\nig5PI3bvK8gDkSwZWqJzfuqbHVeLDGIYbdJIrOQaDd89mwAAAIEAuGxFEsM44ASz\nDW7GqqqDQro6PGclgxv4zw6B90+gorWbaEWxzUJJuj1jfY2/gWJ7ccW91Lts+cqs\nD4WU+j+Yc/Cu08DWaPnPPLDdv8Cri6wAWsHG+PxxEaAyqFFQUW6WvCNOSy5F64kr\npV0J/1sg8NLTq+fgf+Den7Xs5yZ0HvcAAAAAAQID\n-----END OPENSSH PRIVATE KEY-----\n'


def w_string(data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + data


def w_u32(value: int) -> bytes:
    return struct.pack(">I", value)


def w_u64(value: int) -> bytes:
    return struct.pack(">Q", value)


def b64(data: bytes) -> str:
    import base64
    return base64.b64encode(data).decode("ascii")


def pub_blob(pub_line: str) -> bytes:
    import base64
    return base64.b64decode(pub_line.split()[1])


def make_sk_key(pub32: bytes, app: str) -> str:
    blob = w_string(b"sk-ssh-ed25519@openssh.com") + w_string(pub32) + w_string(app.encode())
    return f"sk-ssh-ed25519@openssh.com {b64(blob)}"


def make_cert(base_pub_line: str, ca_pub_line: str, *, serial: int = 1, cert_type: int = 1,
              key_id: str = "cert-id", principals: list[str] | None = None,
              valid_after: int = 0, valid_before: int = 0xFFFFFFFFFFFFFFFF,
              critical: bytes = b"", extensions: bytes = b"", signature: bytes = b"synthetic") -> str:
    """인증서 blob 을 만든다 — 서명은 검증하지 않으므로 자리표시 바이트다."""
    base_type, base_b64 = base_pub_line.split()[0], base_pub_line.split()[1]
    base_blob = pub_blob(base_pub_line)
    # base_blob 에서 형식 문자열을 뗀 나머지 필드
    type_len = struct.unpack(">I", base_blob[:4])[0]
    inner_fields = base_blob[4 + type_len:]
    cert_type_name = base_type + keys_mod.CERT_SUFFIX
    principals_raw = b"".join(w_string(p.encode()) for p in (principals or []))
    blob = (
        w_string(cert_type_name.encode())
        + w_string(b"\x00" * 32)
        + inner_fields
        + w_u64(serial)
        + w_u32(cert_type)
        + w_string(key_id.encode())
        + w_string(principals_raw)
        + w_u64(valid_after)
        + w_u64(valid_before)
        + w_string(critical)
        + w_string(extensions)
        + w_string(b"")
        + w_string(pub_blob(ca_pub_line))
        + w_string(signature)
    )
    return f"{cert_type_name} {b64(blob)} cert"


def make_private_ed25519(comment: str = "user@host", rounds: int = 16, cipher: str = "none") -> str:
    """openssh-key-v1 개인키를 합성한다 (ed25519). cipher != none 이면 안쪽은 무작위 바이트."""
    pub_line = ED_PUB
    blob = pub_blob(pub_line)
    type_len = struct.unpack(">I", blob[:4])[0]
    pk = blob[4 + type_len + 4: 4 + type_len + 4 + 32]
    import os, base64
    if cipher == "none":
        inner = w_u32(0x12345678) * 2 + w_string(b"ssh-ed25519") + w_string(pk) + w_string(pk + pk[:32]) + w_string(comment.encode())
        pad = 1
        while len(inner) % 8 != 0:
            inner += bytes([pad])
            pad += 1
        kdfname, kdfopts = b"none", b""
    else:
        inner = os.urandom(80)
        kdfname = b"bcrypt"
        kdfopts = w_string(b"0" * 16) + w_u32(rounds)
    body = (
        b"openssh-key-v1\x00"
        + w_string(cipher.encode())
        + w_string(kdfname)
        + w_string(kdfopts)
        + w_u32(1)
        + w_string(blob)
        + w_string(inner)
    )
    text = base64.b64encode(body).decode()
    lines = [text[i:i + 70] for i in range(0, len(text), 70)]
    return "-----BEGIN OPENSSH PRIVATE KEY-----\n" + "\n".join(lines) + "\n-----END OPENSSH PRIVATE KEY-----\n"


def make_legacy_rsa_pem() -> str:
    return (
        "-----BEGIN RSA PRIVATE KEY-----\n"
        "Proc-Type: 4,ENCRYPTED\n"
        "DEK-Info: AES-128-CBC,00000000000000000000000000000000\n"
        "\n"
        "MIIBOgIBAAJBAKj34GkxFhD90vcNLYLInFEX6Ppy1tPf9Cnzj4p4WGeKLs1Pt8Qu\n"
        "-----END RSA PRIVATE KEY-----\n"
    )


def base_ctx(**over) -> dict:
    ctx = {"user": USER, "host": HOST, "addr": ADDR, "lport": 22, "alias": ALIAS, "now": AT}
    ctx.update(over)
    return ctx


def new_bundle(**ctx) -> bundle_mod.Bundle:
    b = bundle_mod.Bundle()
    b.ctx = base_ctx(**ctx)
    return b


def audit_text_sshd(text: str, **ctx) -> audit_mod.AuditResult:
    b = new_bundle(**ctx)
    bundle_mod.load_sshd_text(b, text)
    return audit_mod.audit_bundle(b)


def audit_client(text: str, **ctx) -> audit_mod.AuditResult:
    b = new_bundle(**ctx)
    bundle_mod.load_ssh_config_text(b, text)
    return audit_mod.audit_bundle(b)


def clean_sshd_text() -> str:
    return """\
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
KexAlgorithms sntrup761x25519-sha512@openssh.com,curve25519-sha256,diffie-hellman-group16-sha512,diffie-hellman-group-exchange-sha256
Ciphers chacha20-poly1305@openssh.com,aes256-gcm@openssh.com,aes256-ctr
MACs hmac-sha2-512-etm@openssh.com,hmac-sha2-256-etm@openssh.com,umac-128-etm@openssh.com
PubkeyAcceptedAlgorithms ssh-ed25519,ecdsa-sha2-nistp256,rsa-sha2-512,rsa-sha2-256
Subsystem sftp internal-sftp
"""


def clean_ak_text() -> str:
    return f'restrict,from="203.0.113.10" {ED_PUB} admin@host\n'


def clean_kh_text() -> str:
    return f"web1.example.com {ED_PUB}\n"


def clean_client_text(identity: str = "") -> str:
    lines = [
        "Host web1",
        "  HostName web1.example.com",
        "  User admin",
        "  Port 22",
        "  IdentitiesOnly yes",
        "  StrictHostKeyChecking ask",
        "  ForwardAgent no",
        "  ForwardX11 no",
        "  ServerAliveInterval 60",
        "  KexAlgorithms curve25519-sha256,diffie-hellman-group16-sha512",
        "  Ciphers chacha20-poly1305@openssh.com,aes256-gcm@openssh.com",
        "  MACs hmac-sha2-512-etm@openssh.com,hmac-sha2-256-etm@openssh.com",
        "  HostKeyAlgorithms ssh-ed25519,rsa-sha2-512,rsa-sha2-256",
        "  PubkeyAcceptedAlgorithms ssh-ed25519,rsa-sha2-512,rsa-sha2-256",
    ]
    if identity:
        lines.insert(4, f"  IdentityFile {identity}")
    return "\n".join(lines) + "\n"


def clean_bundle(**ctx) -> bundle_mod.Bundle:
    b = new_bundle(**ctx)
    bundle_mod.load_sshd_text(b, clean_sshd_text())
    bundle_mod.load_ssh_config_text(b, clean_client_text())
    bundle_mod.load_authorized_keys_text(b, clean_ak_text())
    bundle_mod.load_known_hosts_text(b, clean_kh_text())
    return b


def codes(result: audit_mod.AuditResult) -> set[str]:
    return result.rules_hit
