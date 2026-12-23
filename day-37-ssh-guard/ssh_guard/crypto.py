"""SSH 알고리즘 이름의 약함·현대성 분류 — OpenSSH 9.6 기본 목록과 Mozilla Guidelines 기준."""

from __future__ import annotations

WEAK_KEX_HINTS = ("group1", "group-exchange-sha1", "group14-sha1")
WEAK_CIPHER_EXACT = {
    "none", "3des-cbc", "des-cbc", "blowfish-cbc", "cast128-cbc", "arcfour", "arcfour128",
    "arcfour256", "rijndael-cbc@lysator.liu.se",
}
WEAK_MAC_EXACT = {"hmac-sha1", "umac-64@openssh.com"}

RECOMMENDED_KEX = [
    "sntrup761x25519-sha512@openssh.com", "curve25519-sha256",
    "curve25519-sha256@libssh.org", "diffie-hellman-group16-sha512",
    "diffie-hellman-group18-sha512", "diffie-hellman-group-exchange-sha256",
]
RECOMMENDED_CIPHERS = [
    "chacha20-poly1305@openssh.com", "aes256-gcm@openssh.com",
    "aes128-gcm@openssh.com", "aes256-ctr", "aes192-ctr", "aes128-ctr",
]
RECOMMENDED_MACS = [
    "hmac-sha2-512-etm@openssh.com", "hmac-sha2-256-etm@openssh.com",
    "umac-128-etm@openssh.com",
]
HARDENED_BLOCK = """\
# ---- ssh-guard: OpenSSH 9.6 기준 안전한 기준선 (먼저 나온 값이 이긴다) ----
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
PermitUserEnvironment no
IgnoreRhosts yes
StrictModes yes
IgnoreUserKnownHosts no
X11Forwarding no
AllowTcpForwarding no
GatewayPorts no
PermitTunnel no
AllowAgentForwarding no
AllowStreamLocalForwarding no
UseDNS no
ClientAliveInterval 300
ClientAliveCountMax 2
LogLevel VERBOSE
Banner /etc/issue.net
KexAlgorithms sntrup761x25519-sha512@openssh.com,curve25519-sha256,curve25519-sha256@libssh.org,diffie-hellman-group16-sha512,diffie-hellman-group-exchange-sha256
Ciphers chacha20-poly1305@openssh.com,aes256-gcm@openssh.com,aes128-gcm@openssh.com,aes256-ctr,aes128-ctr
MACs hmac-sha2-512-etm@openssh.com,hmac-sha2-256-etm@openssh.com,umac-128-etm@openssh.com
PubkeyAcceptedAlgorithms ssh-ed25519,ecdsa-sha2-nistp256,ecdsa-sha2-nistp384,ecdsa-sha2-nistp521,rsa-sha2-512,rsa-sha2-256
HostbasedAcceptedAlgorithms ssh-ed25519,rsa-sha2-512,rsa-sha2-256
CASignatureAlgorithms ssh-ed25519,ecdsa-sha2-nistp256,ecdsa-sha2-nistp384,ecdsa-sha2-nistp521,rsa-sha2-512,rsa-sha2-256
Subsystem sftp internal-sftp
# ---- ssh-guard 끝 ----
"""


def split_list(raw: str) -> list[str]:
    return [token.strip() for token in raw.replace(",", " ").split() if token.strip()]


def kex_weak(token: str) -> str | None:
    low = token.lower()
    if "sha1" in low:
        if low.startswith("diffie-hellman-group1-") or "group1-sha1" in low:
            return "1024비트 group1 + SHA-1"
        return "SHA-1 해시"
    if low.startswith("diffie-hellman-group1-"):
        return "1024비트 group1"
    return None


def cipher_weak(token: str) -> str | None:
    low = token.lower()
    if low in WEAK_CIPHER_EXACT:
        return "폐기된 암호" if low != "none" else "암호화 없음"
    if low.endswith("-cbc"):
        return "CBC 모드"
    if "arcfour" in low or "rc4" in low:
        return "RC4"
    if low.startswith("des") or low.startswith("3des"):
        return "DES/3DES"
    return None


def mac_weak(token: str) -> str | None:
    low = token.lower()
    if "md5" in low:
        return "MD5"
    if "-96" in low:
        return "96비트 태그"
    if "sha1" in low:
        return "SHA-1"
    if low == "umac-64@openssh.com":
        return "64비트 태그"
    return None


def rsa_sha1_token(token: str) -> bool:
    low = token.lower()
    return low in ("ssh-rsa", "ssh-rsa-cert-v01@openssh.com") or low.startswith("ssh-rsa-cert")


def dss_token(token: str) -> bool:
    low = token.lower()
    return low in ("ssh-dss", "ssh-dss-cert-v01@openssh.com") or low.startswith("ssh-dss-cert")


def kex_modern(token: str) -> bool:
    low = token.lower()
    return low.startswith("sntrup") or low.startswith("curve25519") or low.startswith("ecdh-sha2")


def cipher_aead(token: str) -> bool:
    low = token.lower()
    return "chacha20-poly1305" in low or low.endswith("-gcm@openssh.com") or "-gcm@" in low


def mac_etm(token: str) -> bool:
    return "-etm@" in token.lower()


def hostkey_path_kind(path: str) -> str:
    low = path.lower()
    if "ed25519" in low:
        return "ed25519"
    if "ecdsa" in low:
        return "ecdsa"
    if "dsa" in low or "dss" in low:
        return "dsa"
    if "rsa" in low:
        return "rsa"
    return "other"


def weak_cipher_detail(tokens: list[str]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for token in tokens:
        reason = cipher_weak(token)
        if reason:
            out.append((token, reason))
    return out


def weak_kex_detail(tokens: list[str]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for token in tokens:
        reason = kex_weak(token)
        if reason:
            out.append((token, reason))
    return out


def weak_mac_detail(tokens: list[str]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for token in tokens:
        reason = mac_weak(token)
        if reason:
            out.append((token, reason))
    return out
