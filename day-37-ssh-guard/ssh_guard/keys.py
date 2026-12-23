"""SSH 키를 직접 읽는다 — OpenSSH 공개키 와이어 형식 · openssh-key-v1 · authorized_keys · known_hosts.

개인키는 **어떤 바이트도 출력하지 않는다**. 형식·암호 유무·암호 이름·KDF 라운드·comment 만 꺼낸다.
공개키 지문은 `SHA256:` + base64(sha256(blob)) — `ssh-keygen -lf` 와 같은 값이다.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import struct
from dataclasses import dataclass, field

CERT_SUFFIX = "-cert-v01@openssh.com"
KEY_TYPES = {
    "ssh-rsa", "ssh-dss", "ssh-ed25519",
    "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521",
    "sk-ssh-ed25519@openssh.com", "sk-ecdsa-sha2-nistp256@openssh.com",
}
CERT_TYPES = {t + CERT_SUFFIX for t in KEY_TYPES}
ECDSA_CURVES = {"ecdsa-sha2-nistp256": 256, "ecdsa-sha2-nistp384": 384, "ecdsa-sha2-nistp521": 521}

AUTHORIZED_OPTIONS = {
    "agent-forwarding", "cert-authority", "command", "environment", "expiry-time", "from",
    "no-agent-forwarding", "no-port-forwarding", "no-pty", "no-user-rc", "no-x11-forwarding",
    "permitlisten", "permitopen", "principals", "refresh-required", "restrict",
    "touch-required", "tunnel", "verify-required",
}


def _looks_like_key_type(token: str) -> bool:
    return token.startswith(("ssh-", "sk-", "ecdsa-", "rsa-sha2-"))


class KeyFormatError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


# ------------------------------------------------------------------ 와이어 리더
def _need(buf: bytes, off: int, size: int) -> None:
    if off + size > len(buf):
        raise KeyFormatError("key-invalid-format", "키 blob 이 중간에 끝났다")


def read_u32(buf: bytes, off: int) -> tuple[int, int]:
    _need(buf, off, 4)
    return struct.unpack_from(">I", buf, off)[0], off + 4


def read_u64(buf: bytes, off: int) -> tuple[int, int]:
    _need(buf, off, 8)
    return struct.unpack_from(">Q", buf, off)[0], off + 8


def read_string(buf: bytes, off: int) -> tuple[bytes, int]:
    size, off = read_u32(buf, off)
    _need(buf, off, size)
    return buf[off:off + size], off + size


def read_mpint(buf: bytes, off: int) -> tuple[int, int]:
    raw, off = read_string(buf, off)
    return int.from_bytes(raw, "big", signed=False), off


def read_string_list(buf: bytes) -> list[str]:
    out: list[str] = []
    off = 0
    while off < len(buf):
        item, off = read_string(buf, off)
        out.append(item.decode("utf-8", "replace"))
    return out


def read_option_map(buf: bytes) -> dict[str, str]:
    """critical options / extensions: 문자열(name), 문자열(data) 쌍."""
    out: dict[str, str] = {}
    off = 0
    while off < len(buf):
        name, off = read_string(buf, off)
        data, off = read_string(buf, off)
        out[name.decode("utf-8", "replace")] = data.hex()
    return out


def fingerprint(blob: bytes) -> str:
    digest = hashlib.sha256(blob).digest()
    return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")


@dataclass
class CertInfo:
    serial: int
    cert_type: int                 # 1 user · 2 host
    key_id: str
    principals: list[str]
    valid_after: int
    valid_before: int
    critical_options: dict[str, str]
    extensions: dict[str, str]
    signature_key_type: str
    signature_key_bits: int
    signature_key: "PublicKey | None" = None


@dataclass
class PublicKey:
    key_type: str
    blob: bytes
    bits: int
    b64: str
    comment: str = ""
    fingerprint: str = ""
    cert: CertInfo | None = None
    application: str | None = None
    curve: str | None = None
    rsa_bits: int | None = None
    line: int | None = None

    @property
    def is_cert(self) -> bool:
        return self.cert is not None


def _parse_fields(key_type: str, buf: bytes, off: int) -> tuple[int, int, dict]:
    """키 종류별 필드를 읽어 (bits, 새 offset, extra) 를 돌려준다."""
    extra: dict = {}
    if key_type == "ssh-rsa":
        _e, off = read_mpint(buf, off)
        n, off = read_mpint(buf, off)
        bits = n.bit_length()
        extra["rsa_bits"] = bits
        return bits, off, extra
    if key_type == "ssh-dss":
        p, off = read_mpint(buf, off)
        for _ in range(3):
            _x, off = read_mpint(buf, off)
        return p.bit_length(), off, extra
    if key_type == "ssh-ed25519":
        pub, off = read_string(buf, off)
        if len(pub) != 32:
            raise KeyFormatError("key-invalid-format", "ed25519 공개키 길이가 32가 아니다")
        return 256, off, extra
    if key_type in ECDSA_CURVES:
        curve, off = read_string(buf, off)
        point, off = read_string(buf, off)
        expected = key_type.rsplit("nistp", 1)[1]
        if curve.decode("ascii", "replace") != f"nistp{expected}":
            raise KeyFormatError("key-invalid-format", f"ECDSA 곡선 이름 불일치: {curve!r}")
        if not point:
            raise KeyFormatError("key-invalid-format", "ECDSA 공개점이 비어 있다")
        extra["curve"] = f"nistp{expected}"
        return ECDSA_CURVES[key_type], off, extra
    if key_type == "sk-ssh-ed25519@openssh.com":
        pub, off = read_string(buf, off)
        app, off = read_string(buf, off)
        if len(pub) != 32:
            raise KeyFormatError("key-invalid-format", "sk-ed25519 공개키 길이가 32가 아니다")
        extra["application"] = app.decode("utf-8", "replace")
        return 256, off, extra
    if key_type == "sk-ecdsa-sha2-nistp256@openssh.com":
        curve, off = read_string(buf, off)
        point, off = read_string(buf, off)
        app, off = read_string(buf, off)
        if curve.decode("ascii", "replace") != "nistp256":
            raise KeyFormatError("key-invalid-format", "sk-ecdsa 곡선 이름이 nistp256 이 아니다")
        if not point:
            raise KeyFormatError("key-invalid-format", "sk-ecdsa 공개점이 비어 있다")
        extra["application"] = app.decode("utf-8", "replace")
        extra["curve"] = "nistp256"
        return 256, off, extra
    raise KeyFormatError("key-unsupported-type", f"모르는 키 형식: {key_type}")


def parse_public_blob(blob: bytes) -> PublicKey:
    off = 0
    type_raw, off = read_string(blob, off)
    key_type = type_raw.decode("ascii", "replace")
    b64 = base64.b64encode(blob).decode("ascii")
    if key_type in KEY_TYPES:
        bits, off, extra = _parse_fields(key_type, blob, off)
        if off != len(blob):
            raise KeyFormatError("key-trailing-bytes", f"키 blob 뒤에 {len(blob) - off}바이트가 남았다")
        return PublicKey(key_type=key_type, blob=blob, bits=bits, b64=b64,
                         fingerprint=fingerprint(blob), **extra)
    if key_type in CERT_TYPES:
        base = key_type[: -len(CERT_SUFFIX)]
        nonce, off = read_string(blob, off)
        bits, off, extra = _parse_fields(base, blob, off)
        serial, off = read_u64(blob, off)
        cert_type, off = read_u32(blob, off)
        key_id, off = read_string(blob, off)
        principals_raw, off = read_string(blob, off)
        valid_after, off = read_u64(blob, off)
        valid_before, off = read_u64(blob, off)
        critical_raw, off = read_string(blob, off)
        extensions_raw, off = read_string(blob, off)
        _reserved, off = read_string(blob, off)
        sig_key_raw, off = read_string(blob, off)
        _sig, off = read_string(blob, off)
        if off != len(blob):
            raise KeyFormatError("key-trailing-bytes", f"인증서 blob 뒤에 {len(blob) - off}바이트가 남았다")
        try:
            sig_key = parse_public_blob(sig_key_raw)
        except KeyFormatError as exc:
            raise KeyFormatError("key-invalid-format", f"인증서 서명 키를 읽지 못함: {exc}") from exc
        cert = CertInfo(
            serial=serial,
            cert_type=cert_type,
            key_id=key_id.decode("utf-8", "replace"),
            principals=read_string_list(principals_raw),
            valid_after=valid_after,
            valid_before=valid_before,
            critical_options=read_option_map(critical_raw),
            extensions=read_option_map(extensions_raw),
            signature_key_type=sig_key.key_type,
            signature_key_bits=sig_key.bits,
            signature_key=sig_key,
        )
        return PublicKey(key_type=key_type, blob=blob, bits=bits, b64=b64,
                         fingerprint=fingerprint(blob), cert=cert, **extra)
    raise KeyFormatError("key-unsupported-type", f"모르는 키 형식: {key_type}")


@dataclass
class PublicParse:
    key: PublicKey | None
    error_code: str | None = None
    error: str | None = None


def parse_public_key_line(line: str, line_no: int | None = None) -> PublicParse:
    text = line.strip()
    if not text:
        return PublicParse(None, "key-invalid-format", "빈 줄")
    tokens = text.split()
    # 옵션이 붙은 authorized_keys 줄이면 앞 토큰은 키 형식이 아니다
    key_index = 0
    for i, token in enumerate(tokens):
        if token in KEY_TYPES or token in CERT_TYPES or _looks_like_key_type(token):
            key_index = i
            break
    else:
        return PublicParse(None, "key-invalid-format", f"키 형식을 찾지 못함: {text[:50]}")
    if key_index + 1 >= len(tokens):
        return PublicParse(None, "key-invalid-format", "base64 부분이 없다")
    key_type = tokens[key_index]
    b64 = tokens[key_index + 1]
    comment = " ".join(tokens[key_index + 2:])
    try:
        blob = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        return PublicParse(None, "key-invalid-base64", "base64 가 아니다")
    try:
        type_raw, _ = read_string(blob, 0)
        embedded = type_raw.decode("ascii", "replace")
        if embedded != key_type:
            raise KeyFormatError("key-invalid-format", f"줄의 형식({key_type})과 blob 의 형식({embedded})이 다르다")
        key = parse_public_blob(blob)
    except KeyFormatError as exc:
        return PublicParse(None, exc.code, str(exc))
    key.comment = comment
    key.line = line_no
    return PublicParse(key)


# ------------------------------------------------------------------ 개인키 (메타데이터만)
@dataclass
class PrivateKeyInfo:
    format: str = "unknown"
    key_type: str | None = None
    bits: int | None = None
    comment: str | None = None
    encrypted: bool = False
    cipher: str | None = None
    kdf: str | None = None
    kdf_rounds: int | None = None
    public: PublicKey | None = None
    legacy_pem: bool = False
    issues: list[str] = field(default_factory=list)

    def describe(self) -> str:
        parts = [self.format]
        if self.key_type:
            parts.append(f"{self.key_type}" + (f" {self.bits}비트" if self.bits else ""))
        parts.append("암호 있음" if self.encrypted else "암호 없음")
        if self.cipher:
            parts.append(f"cipher {self.cipher}")
        if self.kdf_rounds is not None:
            parts.append(f"bcrypt {self.kdf_rounds} 라운드")
        if self.comment:
            parts.append(f"comment {self.comment!r}")
        return " · ".join(parts)


def _pem_body(text: str, label: str) -> bytes | None:
    header = f"-----BEGIN {label}-----"
    if header not in text:
        return None
    start = text.find(header) + len(header)
    end = text.find("-----END", start)
    if end == -1:
        return None
    body = "".join(text[start:end].split())
    try:
        return base64.b64decode(body, validate=True)
    except (binascii.Error, ValueError):
        return None


def _der_read_length(buf: bytes, off: int) -> tuple[int, int]:
    first = buf[off]
    off += 1
    if first < 0x80:
        return first, off
    count = first & 0x7F
    return int.from_bytes(buf[off:off + count], "big"), off + count


def _der_rsa_bits(der: bytes) -> int | None:
    """PKCS#1 RSAPrivateKey DER 에서 modulus 비트 수만 꺼낸다."""
    try:
        off = 0
        if der[off] != 0x30:
            return None
        _len, off = _der_read_length(der, off + 1)
        if der[off] != 0x02:  # version
            return None
        vlen, off = _der_read_length(der, off + 1)
        off += vlen
        if der[off] != 0x02:  # modulus
            return None
        mlen, off = _der_read_length(der, off + 1)
        return int.from_bytes(der[off:off + mlen], "big").bit_length()
    except (IndexError, ValueError):
        return None


def _parse_openssh_private(der: bytes) -> PrivateKeyInfo:
    info = PrivateKeyInfo(format="openssh-key-v1")
    magic = b"openssh-key-v1\0"
    if not der.startswith(magic):
        info.issues.append("openssh-key-v1 매직이 없다")
        info.format = "unknown"
        return info
    off = len(magic)
    try:
        cipher_raw, off = read_string(der, off)
        kdf_raw, off = read_string(der, off)
        kdfopts, off = read_string(der, off)
        nkeys, off = read_u32(der, off)
        pub_blobs: list[bytes] = []
        for _ in range(nkeys):
            blob, off = read_string(der, off)
            pub_blobs.append(blob)
        priv_section, off = read_string(der, off)
    except KeyFormatError as exc:
        info.issues.append(str(exc))
        return info
    info.cipher = cipher_raw.decode("ascii", "replace")
    info.kdf = kdf_raw.decode("ascii", "replace")
    info.encrypted = info.cipher != "none"
    if info.kdf == "bcrypt" and len(kdfopts) >= 8:
        try:
            _salt, koff = read_string(kdfopts, 0)
            rounds, _ = read_u32(kdfopts, koff)
            info.kdf_rounds = rounds
        except KeyFormatError:
            pass
    if pub_blobs:
        try:
            info.public = parse_public_blob(pub_blobs[0])
            info.key_type = info.public.key_type
            info.bits = info.public.bits
        except KeyFormatError as exc:
            info.issues.append(str(exc))
    if info.encrypted:
        return info
    # 암호가 없으면 안쪽까지 읽어 comment 를 얻는다 — 값은 저장하지 않는다
    try:
        check1, p = read_u32(priv_section, 0)
        check2, p = read_u32(priv_section, 4)
        if check1 != check2:
            info.issues.append("checkint 불일치")
        key_type_raw, p = read_string(priv_section, p)
        key_type = key_type_raw.decode("ascii", "replace")
        if key_type != info.key_type:
            info.issues.append(f"공개부({info.key_type})와 개인부({key_type}) 형식이 다르다")
        if key_type == "ssh-rsa":
            for _ in range(6):
                _v, p = read_mpint(priv_section, p)
        elif key_type == "ssh-dss":
            for _ in range(5):
                _v, p = read_mpint(priv_section, p)
        elif key_type == "ssh-ed25519":
            _pub, p = read_string(priv_section, p)
            _priv, p = read_string(priv_section, p)
        elif key_type in ECDSA_CURVES:
            _curve, p = read_string(priv_section, p)
            _point, p = read_string(priv_section, p)
            _d, p = read_mpint(priv_section, p)
        elif key_type == "sk-ssh-ed25519@openssh.com":
            _pub, p = read_string(priv_section, p)
            _app, p = read_string(priv_section, p)
            _flags, p = read_string(priv_section, p)
            _key_handle, p = read_string(priv_section, p)
            _reserved, p = read_string(priv_section, p)
        else:
            info.issues.append(f"개인부 형식을 읽지 않는다: {key_type}")
            return info
        comment_raw, p = read_string(priv_section, p)
        info.comment = comment_raw.decode("utf-8", "replace")
    except KeyFormatError as exc:
        info.issues.append(str(exc))
    return info


def parse_private_key_text(text: str) -> PrivateKeyInfo:
    if "-----BEGIN OPENSSH PRIVATE KEY-----" in text:
        der = _pem_body(text, "OPENSSH PRIVATE KEY")
        if der is None:
            info = PrivateKeyInfo()
            info.issues.append("OpenSSH 개인키 base64 를 풀지 못함")
            return info
        return _parse_openssh_private(der)
    if "-----BEGIN ENCRYPTED PRIVATE KEY-----" in text:
        return PrivateKeyInfo(format="pkcs8-encrypted", encrypted=True, legacy_pem=True)
    for label, key_type in (("RSA PRIVATE KEY", "ssh-rsa"), ("EC PRIVATE KEY", "ecdsa"),
                            ("DSA PRIVATE KEY", "ssh-dss")):
        if f"-----BEGIN {label}-----" in text:
            info = PrivateKeyInfo(format="legacy-pem", key_type=key_type, legacy_pem=True)
            info.encrypted = "Proc-Type: 4,ENCRYPTED" in text
            if key_type == "ssh-rsa":
                der = _pem_body(text, label)
                if der is not None:
                    info.bits = _der_rsa_bits(der)
            return info
    info = PrivateKeyInfo()
    info.issues.append("개인키 PEM 헤더를 찾지 못함")
    return info


def looks_like_private_key(text: str) -> bool:
    return "PRIVATE KEY-----" in text


# ------------------------------------------------------------------ authorized_keys
@dataclass
class AuthKeyEntry:
    line: int
    options: dict[str, str | bool]
    option_text: str
    key: PublicKey
    comment: str

    def has(self, name: str) -> bool:
        return name in self.options

    @property
    def restricted(self) -> bool:
        return "restrict" in self.options or any(
            opt in self.options for opt in ("no-port-forwarding", "command", "from"))


@dataclass
class AuthKeysParse:
    entries: list[AuthKeyEntry]
    issues: list[tuple[str, str, int]]  # (code, message, line)
    skipped_comments: int = 0


def _split_option_token(text: str) -> tuple[str | None, str]:
    """옵션 토큰(따옴표 안 공백 허용)을 잘라 (option_token, rest) 를 돌려준다."""
    in_quote = False
    escaped = False
    for index, ch in enumerate(text):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_quote:
            escaped = True
            continue
        if ch == '"':
            in_quote = not in_quote
            continue
        if ch in " \t" and not in_quote:
            return text[:index], text[index:].strip()
    if in_quote:
        return None, text
    return None, text


def _split_commas(text: str) -> list[str] | None:
    parts: list[str] = []
    current: list[str] = []
    in_quote = False
    escaped = False
    for ch in text:
        if escaped:
            current.append(ch)
            escaped = False
            continue
        if ch == "\\" and in_quote:
            current.append(ch)
            escaped = True
            continue
        if ch == '"':
            in_quote = not in_quote
            current.append(ch)
            continue
        if ch == "," and not in_quote:
            parts.append("".join(current))
            current = []
            continue
        current.append(ch)
    if in_quote:
        return None
    parts.append("".join(current))
    return parts


def _unquote_option(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        value = value[1:-1]
    return value.replace('\\"', '"').replace("\\\\", "\\")


def parse_authorized_keys_text(text: str) -> AuthKeysParse:
    entries: list[AuthKeyEntry] = []
    issues: list[tuple[str, str, int]] = []
    skipped = 0
    for number, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            skipped += 1
            continue
        first = stripped.split(None, 1)[0]
        options: dict[str, str | bool] = {}
        option_text = ""
        rest = stripped
        if first not in KEY_TYPES and first not in CERT_TYPES:
            if '"' in stripped and stripped.count('"') % 2 == 1:
                issues.append(("ak-invalid-line", "옵션의 따옴표가 닫히지 않았다", number))
                continue
            option_text, rest = _split_option_token(stripped)
            if option_text is None or not rest:
                issues.append(("ak-invalid-line", "옵션/키 구분을 찾지 못함", number))
                continue
            parts = _split_commas(option_text)
            if parts is None:
                issues.append(("ak-invalid-line", "옵션의 따옴표가 닫히지 않았다", number))
                continue
            for part in parts:
                part = part.strip()
                if not part:
                    continue
                if "=" in part:
                    name, value = part.split("=", 1)
                    name = name.strip().lower()
                    options[name] = _unquote_option(value)
                else:
                    name = part.lower()
                    options[name] = True
                if name not in AUTHORIZED_OPTIONS:
                    issues.append(("ak-unknown-option", f"모르는 옵션: {name}", number))
        parsed = parse_public_key_line(rest, line_no=number)
        if parsed.key is None:
            issues.append(("ak-invalid-line", parsed.error or "키를 읽지 못함", number))
            continue
        entries.append(AuthKeyEntry(number, options, option_text, parsed.key, parsed.key.comment))
    return AuthKeysParse(entries, issues, skipped)


# ------------------------------------------------------------------ known_hosts
@dataclass
class KnownHostEntry:
    line: int
    markers: list[str]
    hosts: list[str]
    hashed: bool
    key: PublicKey


@dataclass
class KnownHostsParse:
    entries: list[KnownHostEntry]
    issues: list[tuple[str, str, int]]


def parse_known_hosts_text(text: str) -> KnownHostsParse:
    entries: list[KnownHostEntry] = []
    issues: list[tuple[str, str, int]] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        tokens = stripped.split()
        markers: list[str] = []
        while tokens and tokens[0].startswith("@"):
            marker = tokens.pop(0)
            if marker not in ("@cert-authority", "@revoked"):
                issues.append(("kh-invalid-line", f"모르는 @마커: {marker}", number))
                tokens = []
                break
            markers.append(marker)
        if len(tokens) < 3:
            issues.append(("kh-invalid-line", "host·keytype·base64 가 다 있지 않다", number))
            continue
        host_field = tokens[0]
        hosts = [h for h in host_field.split(",") if h]
        if not hosts:
            issues.append(("kh-invalid-line", "호스트 목록이 비어 있다", number))
            continue
        hashed = any(h.startswith("|1|") for h in hosts)
        parsed = parse_public_key_line(" ".join(tokens[1:]), line_no=number)
        if parsed.key is None:
            issues.append(("kh-invalid-line", parsed.error or "호스트 키를 읽지 못함", number))
            continue
        entries.append(KnownHostEntry(number, markers, hosts, hashed, parsed.key))
    return KnownHostsParse(entries, issues)


def host_in_entry(host: str, entry: KnownHostEntry) -> bool:
    """알몸 호스트 이름이 그 항목에 들어 있는가 (해시는 판정하지 않는다)."""
    if entry.hashed:
        return False
    import fnmatch
    for pattern in entry.hosts:
        if fnmatch.fnmatchcase(host.lower(), pattern.lower()):
            return True
    return False
