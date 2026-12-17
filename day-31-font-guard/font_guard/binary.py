"""바이트 읽기 — 폰트 파일은 오프셋 표의 나라다.

모든 파서가 같은 규칙을 쓰도록 여기에만 구조를 읽는 코드를 둔다:

* 모든 오프셋은 파일 시작 기준(절대)이다.
* 범위를 벗어나면 `FontError` 로 **즉시** 멈춘다 — 0 으로 채우지 않는다.
* 정렬은 가정하지 않는다(WOFF2 는 표를 이어 붙인다).
"""

from __future__ import annotations


class FontError(Exception):
    """폰트로 읽을 수 없거나, 읽는 도중 구조가 깨진 경우."""


def need(data: bytes, offset: int, length: int, what: str = "구조") -> None:
    if offset < 0 or length < 0 or offset + length > len(data):
        raise FontError(
            f"{what}가 파일 범위를 벗어났습니다 (offset {offset} + {length} > {len(data)})"
        )


def u8(data: bytes, offset: int) -> int:
    need(data, offset, 1)
    return data[offset]


def u16(data: bytes, offset: int) -> int:
    need(data, offset, 2)
    return int.from_bytes(data[offset:offset + 2], "big")


def i16(data: bytes, offset: int) -> int:
    need(data, offset, 2)
    return int.from_bytes(data[offset:offset + 2], "big", signed=True)


def u32(data: bytes, offset: int) -> int:
    need(data, offset, 4)
    return int.from_bytes(data[offset:offset + 4], "big")


def i32(data: bytes, offset: int) -> int:
    need(data, offset, 4)
    return int.from_bytes(data[offset:offset + 4], "big", signed=True)


def fixed(data: bytes, offset: int) -> float:
    """16.16 고정소수점."""
    return i32(data, offset) / 65536.0


def tag(data: bytes, offset: int) -> str:
    need(data, offset, 4)
    raw = data[offset:offset + 4]
    return raw.decode("latin-1")


def u16_array(data: bytes, offset: int, count: int) -> list[int]:
    need(data, offset, count * 2)
    return [int.from_bytes(data[offset + 2 * i:offset + 2 * i + 2], "big") for i in range(count)]


def i16_array(data: bytes, offset: int, count: int) -> list[int]:
    need(data, offset, count * 2)
    return [
        int.from_bytes(data[offset + 2 * i:offset + 2 * i + 2], "big", signed=True)
        for i in range(count)
    ]


def u32_array(data: bytes, offset: int, count: int) -> list[int]:
    need(data, offset, count * 4)
    return [int.from_bytes(data[offset + 4 * i:offset + 4 * i + 4], "big") for i in range(count)]


def base128(data: bytes, offset: int) -> tuple[int, int]:
    """WOFF2 의 UIntBase128 — 앞 1비트가 1이면 다음 바이트로 이어진다."""
    value = 0
    for index in range(5):
        byte = u8(data, offset + index)
        if index == 0 and byte == 0x80:
            raise FontError("UIntBase128 이 불필요한 0x80 으로 시작합니다")
        if value >> 25:
            raise FontError("UIntBase128 이 5바이트를 넘습니다")
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            return value, offset + index + 1
    raise FontError("UIntBase128 이 끝나지 않습니다")


def hexdump_head(data: bytes, length: int = 16) -> str:
    return " ".join(f"{b:02x}" for b in data[:length])
