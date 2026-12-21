"""ASN.1 DER 최소 리더 — X.509 인증서를 읽는 데 필요한 만큼만.

외부 ASN.1 라이브러리 없이 TLV(태그·길이·값)를 읽는다. BER 의 무한 길이(indefinite length)와
DER 가 아닌 형태는 거부한다. 문자열·OID·정수·시간·비트열 해석을 제공한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

UNIVERSAL = 0x00
APPLICATION = 0x40
CONTEXT = 0x80
PRIVATE = 0xC0

# 범용 태그 번호
TAG_BOOLEAN = 0x01
TAG_INTEGER = 0x02
TAG_BIT_STRING = 0x03
TAG_OCTET_STRING = 0x04
TAG_NULL = 0x05
TAG_OID = 0x06
TAG_UTF8_STRING = 0x0C
TAG_SEQUENCE = 0x10
TAG_SET = 0x11
TAG_NUMERIC_STRING = 0x12
TAG_PRINTABLE_STRING = 0x13
TAG_T61_STRING = 0x14
TAG_IA5_STRING = 0x16
TAG_UTC_TIME = 0x17
TAG_GENERALIZED_TIME = 0x18
TAG_VISIBLE_STRING = 0x1A
TAG_UNIVERSAL_STRING = 0x1C
TAG_BMP_STRING = 0x1E


class DerError(ValueError):
    """DER 를 읽을 수 없을 때의 오류."""


@dataclass(frozen=True)
class TLV:
    tag: int            # 첫 태그 옥텟(클래스·구성·번호)
    tag_class: int      # 0 universal · 1 application · 2 context · 3 private
    constructed: bool
    number: int         # 태그 번호
    start: int          # 데이터 버퍼 안 시작 위치
    header: int         # 태그+길이 옥텟 수
    value_start: int
    value_end: int

    @property
    def length(self) -> int:
        return self.value_end - self.value_start

    @property
    def end(self) -> int:
        return self.value_end

    @property
    def total(self) -> int:
        return self.value_end - self.start

    def value(self, data: bytes) -> bytes:
        return data[self.value_start:self.value_end]


def read_tlv(data: bytes, pos: int = 0, limit: int | None = None) -> TLV:
    """pos 에서 TLV 하나를 읽는다. limit 까지(기본 len(data))만 본다."""
    end_limit = len(data) if limit is None else limit
    if pos >= end_limit:
        raise DerError("DER: 읽을 데이터가 없습니다")
    start = pos
    first = data[pos]
    pos += 1
    tag_class = first & 0xC0
    constructed = bool(first & 0x20)
    number = first & 0x1F
    if number == 0x1F:  # 높은 태그 번호 형식
        number = 0
        count = 0
        while True:
            if pos >= end_limit:
                raise DerError("DER: 높은 태그 번호가 잘렸습니다")
            b = data[pos]
            pos += 1
            count += 1
            if count > 4:
                raise DerError("DER: 태그 번호가 너무 깁니다")
            number = (number << 7) | (b & 0x7F)
            if not (b & 0x80):
                break
    if pos >= end_limit:
        raise DerError("DER: 길이 옥텟이 없습니다")
    first_len = data[pos]
    pos += 1
    if first_len == 0x80:
        raise DerError("DER: 무한 길이(BER)는 읽지 않습니다")
    if first_len & 0x80:
        n = first_len & 0x7F
        if n > 4:
            raise DerError("DER: 길이 옥텟이 너무 깁니다")
        if pos + n > end_limit:
            raise DerError("DER: 길이가 잘렸습니다")
        length = int.from_bytes(data[pos:pos + n], "big")
        if length < 0x80:
            raise DerError("DER: 길이가 짧은 형식이어야 하는데 긴 형식입니다")
        pos += n
    else:
        length = first_len
    value_start = pos
    value_end = pos + length
    if value_end > end_limit:
        raise DerError(f"DER: 길이 {length} 가 버퍼({end_limit - pos})를 넘습니다")
    return TLV(tag=first, tag_class=tag_class, constructed=constructed, number=number,
               start=start, header=value_start - start, value_start=value_start,
               value_end=value_end)


def children(data: bytes, parent: TLV) -> list[TLV]:
    """구성(constructed) TLV 의 자식들을 순서대로."""
    if not parent.constructed:
        raise DerError("DER: 구성 요소가 아닙니다")
    out: list[TLV] = []
    pos = parent.value_start
    while pos < parent.value_end:
        child = read_tlv(data, pos, parent.value_end)
        out.append(child)
        pos = child.end
    if pos != parent.value_end:
        raise DerError("DER: 자식 경계가 어긋났습니다")
    return out


def expect(tlv: TLV, tag_class: int, number: int, what: str = "") -> None:
    if tlv.tag_class != tag_class or tlv.number != number:
        label = what or f"class {tag_class} number {number}"
        raise DerError(f"DER: {label} 이(가) 와야 하는데 태그 0x{tlv.tag:02x} 입니다")


def is_universal(tlv: TLV, number: int) -> bool:
    return tlv.tag_class == UNIVERSAL and tlv.number == number


def is_context(tlv: TLV, number: int) -> bool:
    return tlv.tag_class == CONTEXT and tlv.number == number


def only_child(data: bytes, tlv: TLV) -> TLV:
    kids = children(data, tlv)
    if len(kids) != 1:
        raise DerError(f"DER: 자식이 1개여야 하는데 {len(kids)}개입니다")
    return kids[0]


def decode_boolean(data: bytes, tlv: TLV) -> bool:
    expect(tlv, UNIVERSAL, TAG_BOOLEAN, "BOOLEAN")
    raw = tlv.value(data)
    if len(raw) != 1:
        raise DerError("DER: BOOLEAN 길이가 1이 아닙니다")
    return raw[0] != 0


def decode_integer(data: bytes, tlv: TLV) -> int:
    expect(tlv, UNIVERSAL, TAG_INTEGER, "INTEGER")
    raw = tlv.value(data)
    if not raw:
        raise DerError("DER: INTEGER 가 비었습니다")
    if len(raw) > 1:
        if raw[0] == 0x00 and not (raw[1] & 0x80):
            raise DerError("DER: INTEGER 에 불필요한 앞 00 이 있습니다")
        if raw[0] == 0xFF and (raw[1] & 0x80):
            raise DerError("DER: INTEGER 에 불필요한 앞 FF 가 있습니다")
    return int.from_bytes(raw, "big", signed=True)


def decode_bit_string(data: bytes, tlv: TLV) -> tuple[bytes, int]:
    """(값 바이트, 안 쓰는 비트 수). 첫 옥텟이 안 쓰는 비트 수다."""
    expect(tlv, UNIVERSAL, TAG_BIT_STRING, "BIT STRING")
    raw = tlv.value(data)
    if not raw:
        raise DerError("DER: BIT STRING 이 비었습니다")
    unused = raw[0]
    if unused > 7:
        raise DerError("DER: BIT STRING 안 쓰는 비트 수가 8 이상입니다")
    if len(raw) == 1:
        return b"", unused
    if unused and raw[-1] & ((1 << unused) - 1):
        raise DerError("DER: BIT STRING 의 안 쓰는 비트가 0 이 아닙니다")
    return raw[1:], unused


def decode_octet_string(data: bytes, tlv: TLV) -> bytes:
    expect(tlv, UNIVERSAL, TAG_OCTET_STRING, "OCTET STRING")
    return tlv.value(data)


def decode_oid(data: bytes, tlv: TLV) -> tuple[str, list[int]]:
    expect(tlv, UNIVERSAL, TAG_OID, "OBJECT IDENTIFIER")
    raw = tlv.value(data)
    if not raw:
        raise DerError("DER: OID 가 비었습니다")
    if raw[-1] & 0x80:
        raise DerError("DER: OID 가 잘렸습니다")
    arcs: list[int] = []
    value = 0
    started = False
    for b in raw:
        if not started and b == 0x80:
            raise DerError("DER: OID 하위 식별자에 불필요한 선행 0 이 있습니다")
        value = (value << 7) | (b & 0x7F)
        started = bool(b & 0x80)
        if not started:
            arcs.append(value)
            value = 0
    first = arcs[0]
    if first < 40:
        head = [0, first]
    elif first < 80:
        head = [1, first - 40]
    else:
        head = [2, first - 80]
    parts = head + arcs[1:]
    return ".".join(str(p) for p in parts), parts


def decode_string(data: bytes, tlv: TLV) -> str:
    """DirectoryString 계열(Printable·UTF8·IA5·T61·BMP·Universal·Numeric·Visible)."""
    raw = tlv.value(data)
    if is_universal(tlv, TAG_UTF8_STRING):
        return raw.decode("utf-8")
    if is_universal(tlv, TAG_PRINTABLE_STRING) or is_universal(tlv, TAG_IA5_STRING) \
            or is_universal(tlv, TAG_NUMERIC_STRING) or is_universal(tlv, TAG_VISIBLE_STRING):
        return raw.decode("ascii")
    if is_universal(tlv, TAG_T61_STRING):
        return raw.decode("latin-1")
    if is_universal(tlv, TAG_BMP_STRING):
        return raw.decode("utf-16-be")
    if is_universal(tlv, TAG_UNIVERSAL_STRING):
        return raw.decode("utf-32-be")
    raise DerError(f"DER: 글자 태그가 아닙니다(0x{tlv.tag:02x})")


STRING_TAGS = (TAG_UTF8_STRING, TAG_PRINTABLE_STRING, TAG_IA5_STRING, TAG_T61_STRING,
               TAG_BMP_STRING, TAG_UNIVERSAL_STRING, TAG_NUMERIC_STRING, TAG_VISIBLE_STRING)


def _parse_offset(text: str) -> int:
    sign = 1 if text[0] == "+" else -1
    hours = int(text[1:3])
    minutes = int(text[3:5])
    return sign * (hours * 60 + minutes)


def decode_time(data: bytes, tlv: TLV) -> datetime:
    """UTCTime(YYMMDDHHMMSSZ) · GeneralizedTime(YYYYMMDDHHMMSSZ) → UTC aware datetime."""
    raw = tlv.value(data).decode("ascii")
    if is_universal(tlv, TAG_UTC_TIME):
        if len(raw) < 11:
            raise DerError("DER: UTCTime 이 짧습니다")
        body = raw[:-1] if raw[-1] in "Z+-" else raw
        year2 = int(body[:2])
        year = 1900 + year2 if year2 >= 50 else 2000 + year2
        rest = body[2:]
    elif is_universal(tlv, TAG_GENERALIZED_TIME):
        if len(raw) < 13:
            raise DerError("DER: GeneralizedTime 이 짧습니다")
        year = int(raw[:4])
        rest = raw[4:]
        if rest.endswith("Z"):
            rest = rest[:-1]
        elif rest and rest[-1] in "+-":
            rest = rest[:-1]
    else:
        raise DerError("DER: 시간 태그가 아닙니다")
    suffix = raw[-1] if raw and raw[-1] in "Z+-" else ""
    frac = 0.0
    if "." in rest or "," in rest:
        rest_main, _, frac_part = rest.replace(",", ".").partition(".")
        rest = rest_main
        frac = float("0." + frac_part) if frac_part else 0.0
    if len(rest) == 8:  # YYMMDDHH (UTC 시간만 있는 축약형은 받지 않는다)
        raise DerError("DER: 시간이 분 단위로 잘렸습니다")
    if len(rest) < 10:
        raise DerError("DER: 시간이 짧습니다")
    month = int(rest[0:2])
    day = int(rest[2:4])
    hour = int(rest[4:6])
    minute = int(rest[6:8])
    second = int(rest[8:10]) if len(rest) >= 10 else 0
    micro = int(frac * 1_000_000)
    try:
        moment = datetime(year, month, day, hour, minute, second, micro, tzinfo=timezone.utc)
    except ValueError as exc:
        raise DerError(f"DER: 시간 값이 이상합니다: {raw}") from exc
    if suffix == "Z":
        return moment
    if suffix in "+-":
        # 오프셋이 붙은 시간 — 뒤 4자리(±hhmm)를 읽어 UTC 로 옮긴다.
        tail = raw[-5:]
        if len(raw) >= 5 and raw[-5] in "+-" and raw[-4:].isdigit():
            minutes = _parse_offset(raw[-5:])
            return moment - timedelta(minutes=minutes)
        raise DerError("DER: 시간대 오프셋을 읽지 못했습니다")
    # 시간대 표시가 없으면 UTC 로 본다 (RFC 5280 은 Z 를 요구하지만 읽기는 한다).
    return moment


def encode_oid(dotted: str) -> bytes:
    """점 표기 OID → DER 값 바이트(OCTET STRING 내용, 태그·길이 제외)."""
    parts = [int(p) for p in dotted.split(".")]
    if len(parts) < 2:
        raise DerError("OID 는 두 마디 이상이어야 합니다")
    arcs = [parts[0] * 40 + parts[1]] + parts[2:]
    out = bytearray()
    for arc in arcs:
        if arc < 0:
            raise DerError("OID 마디가 음수입니다")
        chunk = [arc & 0x7F]
        arc >>= 7
        while arc:
            chunk.append((arc & 0x7F) | 0x80)
            arc >>= 7
        out.extend(reversed(chunk))
    return bytes(out)


def tlv_bytes(tag: int, value: bytes) -> bytes:
    """DER TLV 하나로 감싼다 (길이·태그 부호화)."""
    length = len(value)
    if length < 0x80:
        head = bytes([length])
    else:
        raw_len = length.to_bytes((length.bit_length() + 7) // 8, "big")
        head = bytes([0x80 | len(raw_len)]) + raw_len
    return bytes([tag]) + head + value
