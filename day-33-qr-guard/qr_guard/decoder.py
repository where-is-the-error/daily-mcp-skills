"""Read a sampled QR module grid back to its payload, correcting errors with Reed–Solomon.

The reader gives a boolean N×N matrix (True = dark module); this module strips the
function patterns, unmasks the data area, de-interleaves the blocks, corrects each
block with Reed–Solomon, and parses the bit stream (numeric / alphanumeric / byte /
kanji / ECI) back into text. Every step reports what it found instead of guessing.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import rs
from .encoder import template
from .spec import (
    ALNUM_CHARS,
    blocks,
    cc_bits,
    decode_format,
    decode_version_word,
    mask_applies,
    size_to_version,
    version_word,
)

_MODE_NAMES = {0x1: "numeric", 0x2: "alnum", 0x4: "byte", 0x7: "eci", 0x8: "kanji",
               0x3: "structured-append", 0x5: "fnc1-first", 0x9: "fnc1-second", 0xD: "hanzi"}


class BitStream:
    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0

    def remaining(self) -> int:
        return len(self.data) * 8 - self.pos

    def read(self, n: int) -> int:
        if n > self.remaining():
            raise ValueError("비트 스트림이 끝났습니다")
        value = 0
        for _ in range(n):
            byte = self.data[self.pos >> 3]
            bit = (byte >> (7 - (self.pos & 7))) & 1
            value = (value << 1) | bit
            self.pos += 1
        return value


@dataclass
class MatrixDecode:
    ok: bool
    payload: bytes | None = None
    text: str | None = None
    encoding: str | None = None
    segments: list[dict] = field(default_factory=list)
    corrected: int = 0
    block_errors: list[int] = field(default_factory=list)
    errors_detected: bool = False
    codewords_total: int = 0
    codewords_data: int = 0
    data_bits: int = 0
    error: str | None = None
    ecc: str | None = None
    mask: int | None = None
    version: int | None = None
    used_capacity: float = 0.0
    corrected_any: bool = False


def _sampled_codewords(matrix: list[list[bool]], version: int, mask: int) -> list[int]:
    n = len(matrix)
    if n != 17 + 4 * version:
        raise ValueError("격자 크기와 버전이 맞지 않습니다")
    _, reserved = template(version)
    if version >= 7:
        # Version strips are function modules too (template reserves them already).
        pass
    bits: list[int] = []
    right = n - 1
    while right >= 1:
        if right == 6:
            right = 5
        upward = ((right + 1) & 2) == 0
        for step in range(n):
            row = n - 1 - step if upward else step
            for offset in range(2):
                col = right - offset
                if not reserved[row][col]:
                    value = matrix[row][col]
                    if mask_applies(mask, row, col):
                        value = not value
                    bits.append(1 if value else 0)
        right -= 2
    if len(bits) < 8:
        raise ValueError("데이터 모듈이 없습니다")
    return [int("".join(str(b) for b in bits[i:i + 8]), 2) for i in range(0, len(bits) - len(bits) % 8, 8)]


def _deinterleave(words: list[int], version: int, ecc: str) -> tuple[list[int], int, list[int]]:
    layout: list[int] = []
    for num, _, data_len in blocks(version, ecc):
        layout.extend([data_len] * num)
    n_ecc = blocks(version, ecc)[0][1] - blocks(version, ecc)[0][2]
    if len(words) != sum(layout) + n_ecc * len(layout):
        raise ValueError("코드워드 수가 버전과 맞지 않습니다")
    data_blocks: list[list[int]] = [[] for _ in layout]
    idx = 0
    for i in range(max(layout)):
        for b, length in enumerate(layout):
            if i < length:
                data_blocks[b].append(words[idx])
                idx += 1
    ecc_blocks: list[list[int]] = [[] for _ in layout]
    for _ in range(n_ecc):
        for b in range(len(layout)):
            ecc_blocks[b].append(words[idx])
            idx += 1
    out: list[int] = []
    corrected_total = 0
    block_errors: list[int] = []
    for b, length in enumerate(layout):
        block = data_blocks[b] + ecc_blocks[b]
        fixed, count = rs.rs_decode(block, n_ecc)
        corrected_total += count
        block_errors.append(count)
        out.extend(fixed[:length])
    return out, corrected_total, block_errors


def _parse_segments(data_words: list[int], version: int) -> tuple[bytes, str, str, list[dict], int, float]:
    stream = BitStream(bytes(data_words))
    chunks: list[bytes] = []
    segments: list[dict] = []
    eci: int | None = None

    while stream.remaining() >= 4:
        mode = stream.read(4)
        if mode == 0:
            break
        name = _MODE_NAMES.get(mode)
        if mode == 0x7:  # ECI
            first = stream.read(8)
            if first >> 7 == 0:
                eci = first & 0x7F
            elif first >> 6 == 0b10:
                eci = ((first & 0x3F) << 8) | stream.read(8)
            elif first >> 5 == 0b110:
                eci = ((first & 0x1F) << 16) | stream.read(16)
            else:
                raise ValueError("ECI 머리글이 이상합니다")
            segments.append({"mode": "eci", "eci": eci})
            continue
        if mode == 0x3:  # structured append: 16 bits then continue
            stream.read(16)
            segments.append({"mode": name})
            continue
        if name not in ("numeric", "alnum", "byte", "kanji"):
            raise ValueError(f"지원하지 않는 모드 표시자 {mode:#x}")
        count = stream.read(cc_bits(name, version))
        seg_start = len(chunks)
        if name == "numeric":
            digits = []
            for _ in range(count // 3):
                digits.append(f"{stream.read(10):03d}")
            if count % 3 == 2:
                digits.append(f"{stream.read(7):02d}")
            elif count % 3 == 1:
                digits.append(f"{stream.read(4):01d}")
            chunks.append("".join(digits).encode("ascii"))
        elif name == "alnum":
            chars = []
            for _ in range(count // 2):
                v = stream.read(11)
                chars.append(ALNUM_CHARS[v // 45] + ALNUM_CHARS[v % 45])
            if count % 2:
                chars.append(ALNUM_CHARS[stream.read(6)])
            chunks.append("".join(chars).encode("ascii"))
        elif name == "byte":
            raw = bytes(stream.read(8) for _ in range(count))
            chunks.append(raw)
        elif name == "kanji":
            raw = bytearray()
            for _ in range(count):
                v = stream.read(13)
                sub = v // 0xC0
                low = v % 0xC0
                code = (sub << 8) | low
                code += 0x8140 if code < 0x1F00 else 0xC140
                raw.extend([(code >> 8) & 0xFF, code & 0xFF])
            chunks.append(bytes(raw))
        segments.append({"mode": name, "count": count, "bytes": sum(len(c) for c in chunks[seg_start:])})
    payload = b"".join(chunks)
    text, encoding = _decode_text(payload, segments, eci)
    used = stream.pos
    total_bits = len(data_words) * 8
    return payload, text, encoding, segments, used, used / total_bits if total_bits else 0.0


def _decode_text(payload: bytes, segments: list[dict], eci: int | None) -> tuple[str, str]:
    modes = [seg["mode"] for seg in segments]
    if "kanji" in modes:
        try:
            return payload.decode("shift_jis"), "shift_jis"
        except UnicodeDecodeError:
            pass
    if "byte" in modes:
        candidates = []
        if eci == 20:
            candidates = ["shift_jis"]
        elif eci == 26:
            candidates = ["utf-8"]
        candidates += ["utf-8", "cp932", "latin-1"]
        for enc in candidates:
            try:
                return payload.decode(enc), enc
            except (UnicodeDecodeError, LookupError):
                continue
        return payload.decode("latin-1"), "latin-1"
    try:
        return payload.decode("ascii"), "ascii"
    except UnicodeDecodeError:
        return payload.decode("latin-1"), "latin-1"


def decode_matrix(matrix: list[list[bool]], ecc: str, mask: int,
                  version: int | None = None) -> MatrixDecode:
    """Decode a clean/damaged module grid given the ECC level and mask."""
    n = len(matrix)
    resolved = size_to_version(n)
    if resolved is None:
        return MatrixDecode(ok=False, error="격자 크기가 17+4v 가 아닙니다")
    if version is None:
        version = resolved
    if version != resolved:
        return MatrixDecode(ok=False, error="버전과 격자 크기가 다릅니다")
    try:
        words = _sampled_codewords(matrix, version, mask)
        data_words, corrected, block_errors = _deinterleave(words, version, ecc)
        payload, text, encoding, segments, used, ratio = _parse_segments(data_words, version)
    except rs.UncorrectableError as exc:
        return MatrixDecode(ok=False, error=f"오류 정정 실패: {exc}", version=version, ecc=ecc,
                            mask=mask, errors_detected=True, block_errors=[])
    except (ValueError, IndexError) as exc:
        return MatrixDecode(ok=False, error=str(exc), version=version, ecc=ecc, mask=mask)
    total = sum(n_ * t for n_, t, _ in blocks(version, ecc))
    data_cw = sum(n_ * d for n_, _, d in blocks(version, ecc))
    return MatrixDecode(ok=True, payload=payload, text=text, encoding=encoding, segments=segments,
                        corrected=corrected, block_errors=block_errors, errors_detected=corrected > 0,
                        codewords_total=total, codewords_data=data_cw, data_bits=used,
                        ecc=ecc, mask=mask, version=version, used_capacity=ratio,
                        corrected_any=corrected > 0)


def read_format_from_matrix(matrix: list[list[bool]]) -> dict:
    """Extract both format-information copies (and version info for v ≥ 7) from a grid."""
    n = len(matrix)
    # Copy 1: column 8 rows 0..5, row 7 col 8, (8,8), row 8 col 7, row 8 cols 5..0.
    bits1 = [matrix[i][8] for i in range(6)] + [matrix[7][8], matrix[8][8], matrix[8][7]] + \
            [matrix[8][14 - i] for i in range(9, 15)]
    # Copy 2: row 8 cols n-1..n-8, column 8 rows n-7..n-1.
    bits2 = [matrix[8][n - 1 - i] for i in range(8)] + [matrix[n - 15 + i][8] for i in range(8, 15)]
    word1 = sum(1 << i for i, b in enumerate(bits1) if b)
    word2 = sum(1 << i for i, b in enumerate(bits2) if b)
    level1, mask1, dist1 = decode_format(word1)
    level2, mask2, dist2 = decode_format(word2)
    out = {
        "word1": word1, "word2": word2, "level1": level1, "mask1": mask1, "dist1": dist1,
        "level2": level2, "mask2": mask2, "dist2": dist2,
        "copies_agree": (level1, mask1) == (level2, mask2) and level1 is not None,
        "dark_module": bool(matrix[n - 8][8]),
        "version_info_ok": None,
    }
    version = size_to_version(n)
    if version is not None and version >= 7:
        # Copy 1: bottom-left block rows n-11..n-9, cols 0..5; copy 2: top-right rows 0..5, cols n-11..n-9.
        v1 = 0
        v2 = 0
        for i in range(18):
            a = n - 11 + i % 3
            b = i // 3
            if matrix[a][b]:
                v1 |= 1 << i
            if matrix[b][a]:
                v2 |= 1 << i
        ver1, vd1 = decode_version_word(v1)
        ver2, vd2 = decode_version_word(v2)
        out.update({"version_words": (v1, v2), "version_decoded": (ver1, ver2),
                    "version_dist": (vd1, vd2),
                    "version_info_ok": ver1 == version and ver2 == version})
    return out


def decode_with_recovery(matrix: list[list[bool]], level: str | None, mask: int | None) -> tuple[MatrixDecode, str]:
    """Decode using the format word; if that fails or is unreadable, try all 32 level/mask pairs."""
    if level is not None and mask is not None:
        result = decode_matrix(matrix, level, mask)
        if result.ok:
            return result, "format"
    for ecc in ("M", "L", "Q", "H"):
        for candidate_mask in range(8):
            result = decode_matrix(matrix, ecc, candidate_mask)
            if result.ok:
                return result, "brute-force"
    return MatrixDecode(ok=False, error="형식 정보로도, 32가지 조합으로도 읽지 못했습니다"), "none"
