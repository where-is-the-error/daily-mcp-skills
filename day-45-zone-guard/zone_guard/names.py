"""도메인 이름 — 라벨 분해·검증·정규화 (RFC 1035 §2.3.1, RFC 1123).

와이어 형식: 라벨마다 길이 옥텟 + 라벨, 끝에 0. 전체 255옥텟 이하 → 글자로는 253자 이하.
마스터 파일에서 쓰는 이스케이프(`\\X`, `\\DDD`)를 풀어 바이트로 재고,
정본(정규화) 이름은 소문자 · 절대 이름(끝 점 있음)으로 돌려준다.
"""

from __future__ import annotations

import re

HOST_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789-_")
# wildcard `*` 는 왼쪽 라벨에서만 허용(그 외엔 리터럴이라도 규칙에서 warn)


class NameError_(ValueError):
    """이름을 해석할 수 없다."""


def split_labels(text: str) -> list[str]:
    """이스케이프되지 않은 점으로 라벨을 나눈다. `\\.` 는 라벨 안 글자다."""
    labels: list[str] = []
    cur: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == "\\" and i + 1 < n:
            cur.append(text[i:i + 2])
            i += 2
            continue
        if c == ".":
            labels.append("".join(cur))
            cur = []
            i += 1
            continue
        cur.append(c)
        i += 1
    labels.append("".join(cur))
    return labels


def decode_label(raw: str) -> bytes:
    """라벨 하나(이스케이프 포함)를 바이트로 푼다. `\\DDD` 는 10진 3자리."""
    out = bytearray()
    i = 0
    n = len(raw)
    while i < n:
        c = raw[i]
        if c == "\\" and i + 1 < n:
            if i + 4 <= n and raw[i + 1:i + 4].isdigit():
                value = int(raw[i + 1:i + 4])
                if value > 255:
                    raise NameError_(f"이스케이프 \\{raw[i + 1:i + 4]} 가 255 를 넘는다")
                out.append(value)
                i += 4
                continue
            out.append(ord(raw[i + 1]) & 0xFF if ord(raw[i + 1]) < 256 else 63)
            i += 2
            continue
        out.extend(c.encode("utf-8"))
        i += 1
    return bytes(out)


def decode_text(text: str) -> str:
    """문자열 하나(이스케이프 포함)를 풀어 텍스트로 돌려준다 — TXT·CAA 값."""
    raw = decode_label(text)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def encode_label(label_bytes: bytes) -> str:
    """정본 표기로 다시 쓴다 — 소문자, 출력 불가·특수문자는 \\DDD."""
    out = []
    for b in label_bytes:
        ch = chr(b)
        if ch == "." or ch == "\\" or ch == ";" or ch == "(" or ch == ")" or ch == '"':
            out.append("\\" + ch)
        elif 33 <= b <= 126:
            out.append(ch)
        else:
            out.append(f"\\{b:03d}")
    return "".join(out)


def is_absolute(raw: str) -> bool:
    """마스터 파일 표기에서 끝 점이 이스케이프되지 않았는지."""
    if raw == ".":
        return True
    if not raw.endswith("."):
        return False
    # 끝 점 바로 앞의 역슬래시 개수가 홀수면 그 점은 이스케이프된 것이다
    i = len(raw) - 2
    count = 0
    while i >= 0 and raw[i] == "\\":
        count += 1
        i -= 1
    return count % 2 == 0


def to_absolute(raw: str, origin: str | None) -> str:
    """마스터 파일 이름 표기 → 절대 정본 이름(소문자, 끝 점)."""
    if raw == "":
        raise NameError_("빈 이름 토큰")
    if raw == "@":
        if not origin:
            raise NameError_("@ 를 쓸 origin 이 없다")
        return normalize_absolute(origin)
    if is_absolute(raw):
        return normalize_absolute(raw)
    if not origin:
        raise NameError_(f"상대 이름 '{raw}' 을 붙일 origin 이 없다")
    base = origin[:-1] if origin.endswith(".") else origin
    if base == "":
        joined = raw + "."
    else:
        joined = raw + "." + base + "."
    return normalize_absolute(joined)


def normalize_absolute(name: str) -> str:
    """절대 이름을 소문자 정본(끝 점)으로."""
    if name == ".":
        return "."
    if not name.endswith("."):
        name = name + "."
    return name.lower()


def labels_of(fqdn: str) -> list[bytes]:
    """절대 이름 → 라벨 바이트 목록 (끝의 빈 라벨 제외)."""
    if fqdn == ".":
        return []
    inner = fqdn[:-1] if fqdn.endswith(".") else fqdn
    if inner == "":
        return []
    raw_labels = split_labels(inner)
    return [decode_label(x) for x in raw_labels]


def validate_name(fqdn: str) -> list[tuple[str, str]]:
    """절대 정본 이름 하나를 검사한다 → [(rule_id, detail)].

    여기서는 이름 자체의 문법만 본다(owner 인지 여부와 상관없이).
    """
    issues: list[tuple[str, str]] = []
    if fqdn == ".":
        return issues
    inner = fqdn[:-1]
    if inner == "":
        return [("name-empty-label", "이름이 비었다")]
    raw_labels = split_labels(inner)
    try:
        labels = [decode_label(x) for x in raw_labels]
    except NameError_ as exc:
        return [("name-label-illegal-char", str(exc))]
    wire = 1
    for idx, (raw, lab) in enumerate(zip(raw_labels, labels)):
        wire += len(lab) + 1
        if len(lab) == 0:
            issues.append(("name-empty-label", f"빈 라벨(라벨 {idx + 1}) — '{fqdn}'"))
            continue
        if len(lab) > 63:
            issues.append(("name-label-too-long", f"라벨 {len(lab)}옥텟: '{raw[:40]}…'"))
        for b in lab:
            ch = chr(b).lower()
            if ch == "*":
                if idx != 0:
                    issues.append(("name-wildcard-not-leftmost", f"'{fqdn}' 의 라벨 {idx + 1} 에 *"))
                elif len(lab) != 1:
                    issues.append(("name-label-illegal-char", f"* 는 라벨 전체여야 한다: '{raw}'"))
                continue
            if ch not in HOST_CHARS:
                issues.append(("name-label-illegal-char", f"'{ch}' (0x{b:02x}) in '{raw[:40]}'"))
                break
        text = lab.decode("latin-1")
        if len(text) >= 1 and (text[0] == "-" or text[-1] == "-"):
            issues.append(("name-label-hyphen-edge", f"라벨 '{raw}': - 가 가장자리"))
    if wire > 255:
        issues.append(("name-too-long", f"와이어 {wire}옥텟 (최대 255)"))
    return issues


def has_uppercase(fqdn: str) -> bool:
    return any(c.isupper() for c in fqdn)


def has_underscore(fqdn: str) -> bool:
    if fqdn == ".":
        return False
    try:
        labels = labels_of(fqdn)
    except NameError_:
        return False
    return any(b"_" in lab for lab in labels)


def label_count(fqdn: str) -> int:
    """정본 이름의 라벨 수 (루트는 0)."""
    if fqdn == ".":
        return 0
    inner = fqdn[:-1]
    if not inner:
        return 0
    return len(split_labels(inner))


def parent_of(fqdn: str) -> str | None:
    if fqdn == ".":
        return None
    inner = fqdn[:-1]
    labels = split_labels(inner)
    if len(labels) <= 1:
        return "."
    return ".".join(labels[1:]) + "."


def is_under(name: str, origin: str) -> bool:
    """name 이 origin 자신이거나 그 아래인가 (대소문자 무시)."""
    n = name.lower()
    o = origin.lower()
    if o == ".":
        return True
    if n == o:
        return True
    return n.endswith("." + o)


def is_strictly_under(name: str, origin: str) -> bool:
    return name.lower() != origin.lower() and is_under(name, origin)


_IPV4_SHAPE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")


def looks_like_ipv4(text: str) -> bool:
    return bool(_IPV4_SHAPE.match(text))


def looks_like_ip(text: str) -> bool:
    return looks_like_ipv4(text) or ":" in text


def ancestors_between(name: str, origin: str) -> list[str]:
    """name 의 조상 중 origin 보다 아래(자기 포함)인 것들 — 가까운 쪽부터."""
    out = []
    cur = name.lower()
    o = origin.lower()
    while cur and cur != o and cur != ".":
        out.append(cur)
        cur = parent_of(cur) or ""
    return out
