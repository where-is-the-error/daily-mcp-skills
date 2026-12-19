"""QR Code encoder written from the ISO/IEC 18004 rules (no QR library dependency).

Single-segment numeric / alphanumeric / byte (UTF-8) payloads, versions 1–40,
error-correction levels L/M/Q/H, all 8 masks with the standard penalty score.
The same module-placement code also yields the "function template" the reader
uses to check finder, timing, alignment and format areas of a scanned image.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import rs
from .spec import (
    ALNUM_CHARS,
    MODE_ALNUM,
    MODE_BYTE,
    MODE_NUMERIC,
    alignment_centres,
    blocks,
    byte_capacity,
    cc_bits,
    data_codewords,
    format_word,
    mask_applies,
    payload_bits,
    size_to_version,
    total_codewords,
    version_size,
    version_word,
)

PAD_BYTES = (0xEC, 0x11)


@dataclass
class Symbol:
    payload: bytes
    text: str | None
    mode: str
    ecc: str
    version: int
    size: int
    mask: int
    matrix: list[list[bool]]
    codewords: list[int] = field(default_factory=list)
    font_bytes_used: int = 0  # data bits actually used (info only)
    penalty: int = 0

    def rows_as_text(self) -> list[str]:
        return ["".join("1" if cell else "0" for cell in row) for row in self.matrix]


def choose_mode(data: bytes, text: str | None) -> tuple[str, list[int] | None]:
    """Pick one mode for the whole payload → (mode, values for numeric/alnum)."""
    if text is not None:
        if text.isascii() and text.isdigit():
            return "numeric", [int(ch) for ch in text]
        if text and all(ch in ALNUM_CHARS for ch in text):
            return "alnum", [ALNUM_CHARS.index(ch) for ch in text]
    return "byte", None


def _mode_bits(mode: str, values: list[int] | None, data: bytes) -> tuple[int, int]:
    """(mode indicator, payload values packed as (value, bits) stream description)."""
    if mode == "numeric":
        return MODE_NUMERIC, len(values)
    if mode == "alnum":
        return MODE_ALNUM, len(values)
    return MODE_BYTE, len(data)


def _append(bits: list[int], value: int, width: int) -> None:
    for shift in range(width - 1, -1, -1):
        bits.append((value >> shift) & 1)


def _payload_bits(mode: str, values: list[int] | None, data: bytes) -> list[int]:
    out: list[int] = []
    if mode == "numeric":
        i = 0
        while i + 3 <= len(values):
            _append(out, values[i] * 100 + values[i + 1] * 10 + values[i + 2], 10)
            i += 3
        rest = len(values) - i
        if rest == 1:
            _append(out, values[i], 4)
        elif rest == 2:
            _append(out, values[i] * 10 + values[i + 1], 7)
    elif mode == "alnum":
        i = 0
        while i + 2 <= len(values):
            _append(out, values[i] * 45 + values[i + 1], 11)
            i += 2
        if i < len(values):
            _append(out, values[i], 6)
    else:
        for byte in data:
            _append(out, byte, 8)
    return out


def _smallest_version(mode: str, count: int, ecc: str, minimum: int = 1, maximum: int = 40) -> int:
    for version in range(max(1, minimum), maximum + 1):
        capacity = data_codewords(version, ecc) * 8
        needed = 4 + cc_bits(mode, version) + payload_bits(mode, count)
        if needed <= capacity:
            return version
    raise ValueError(f"데이터가 너무 큽니다 — {count} 바이트는 버전 40 {ecc} 에도 들어가지 않습니다")


def _build_codewords(bitstream: list[int], version: int, ecc: str) -> list[int]:
    capacity_bits = data_codewords(version, ecc) * 8
    bits = bitstream[:]
    bits += [0] * min(4, capacity_bits - len(bits))  # terminator
    while len(bits) % 8:
        bits.append(0)
    words = [int("".join(str(b) for b in bits[i:i + 8]), 2) for i in range(0, len(bits), 8)]
    pad_index = 0
    while len(words) < data_codewords(version, ecc):
        words.append(PAD_BYTES[pad_index % 2])
        pad_index += 1
    # Split into blocks, compute ECC, interleave data then ECC.
    layout = []
    for num, total, data_len in blocks(version, ecc):
        layout.extend([data_len] * num)
    data_blocks: list[list[int]] = []
    ecc_blocks: list[list[int]] = []
    pos = 0
    n_ecc = blocks(version, ecc)[0][1] - blocks(version, ecc)[0][2]
    for data_len in layout:
        chunk = words[pos:pos + data_len]
        pos += data_len
        data_blocks.append(chunk)
        ecc_blocks.append(rs.rs_encode(chunk, n_ecc))
    interleaved: list[int] = []
    for i in range(max(len(b) for b in data_blocks)):
        for block in data_blocks:
            if i < len(block):
                interleaved.append(block[i])
    for i in range(n_ecc):
        for block in ecc_blocks:
            interleaved.append(block[i])
    return interleaved


def _place_function_patterns(version: int) -> tuple[list[list[bool]], list[list[bool]]]:
    """Blank modules with every function pattern drawn; also the reserved mask."""
    n = version_size(version)
    modules = [[False] * n for _ in range(n)]
    reserved = [[False] * n for _ in range(n)]

    def put(row: int, col: int, dark: bool) -> None:
        if 0 <= row < n and 0 <= col < n:
            modules[row][col] = dark
            reserved[row][col] = True

    # Finder patterns + separators: centres at (3,3), (3,n-4), (n-4,3).
    for cx, cy in ((3, 3), (n - 4, 3), (3, n - 4)):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                dist = max(abs(dx), abs(dy))
                put(cy + dy, cx + dx, dist != 2 and dist != 4)
    # Timing patterns.
    for i in range(8, n - 8):
        put(6, i, i % 2 == 0)
        put(i, 6, i % 2 == 0)
    # Alignment patterns.
    for r, c in alignment_centres(version):
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                put(r + dy, c + dx, max(abs(dx), abs(dy)) != 1)
    # Reserve the format strips and the always-dark module (values written later).
    for i in range(6):
        put(i, 8, False)
    put(7, 8, False)
    put(8, 8, False)
    put(8, 7, False)
    for i in range(9, 15):
        put(8, 14 - i, False)
    for i in range(8):
        put(8, n - 1 - i, False)
    for i in range(8, 15):
        put(n - 15 + i, 8, False)
    put(n - 8, 8, True)
    # Version information blocks (v ≥ 7).
    if version >= 7:
        for i in range(18):
            a = n - 11 + i % 3
            b = i // 3
            put(b, a, False)
            put(a, b, False)
    return modules, reserved


def template(version: int) -> tuple[list[list[bool]], list[list[bool]]]:
    """('function modules with values', 'reserved mask') for reading a symbol."""
    return _place_function_patterns(version)


def _draw_format(modules: list[list[bool]], reserved: list[list[bool]], level: str, mask: int) -> None:
    n = len(modules)
    bits = format_word(level, mask)

    def bit(i: int) -> bool:
        return bool((bits >> i) & 1)

    for i in range(6):
        modules[i][8] = bit(i)
    modules[7][8] = bit(6)
    modules[8][8] = bit(7)
    modules[8][7] = bit(8)
    for i in range(9, 15):
        modules[8][14 - i] = bit(i)
    for i in range(8):
        modules[8][n - 1 - i] = bit(i)
    for i in range(8, 15):
        modules[n - 15 + i][8] = bit(i)
    modules[n - 8][8] = True


def _draw_version(modules: list[list[bool]], version: int) -> None:
    n = len(modules)
    bits = version_word(version)
    for i in range(18):
        dark = bool((bits >> i) & 1)
        a = n - 11 + i % 3
        b = i // 3
        modules[b][a] = dark
        modules[a][b] = dark


def _place_data(modules: list[list[bool]], reserved: list[list[bool]], codewords: list[int]) -> None:
    n = len(modules)
    bits: list[int] = []
    for word in codewords:
        for shift in range(7, -1, -1):
            bits.append((word >> shift) & 1)
    index = 0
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
                    modules[row][col] = bool(bits[index]) if index < len(bits) else False
                    index += 1
        right -= 2


def _apply_mask(modules: list[list[bool]], reserved: list[list[bool]], mask: int) -> None:
    n = len(modules)
    for row in range(n):
        for col in range(n):
            if not reserved[row][col] and mask_applies(mask, row, col):
                modules[row][col] = not modules[row][col]


def penalty_score(modules: list[list[bool]]) -> int:
    """ISO/IEC 18004 mask penalty (rules N1–N4)."""
    n = len(modules)
    score = 0
    # N1: runs of 5+ same-colour modules in a row/column.
    for line in list(modules) + [list(col) for col in zip(*modules)]:
        run = 1
        for i in range(1, n):
            if line[i] == line[i - 1]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)
    # N2: 2×2 blocks of one colour.
    for r in range(n - 1):
        for c in range(n - 1):
            v = modules[r][c]
            if v == modules[r][c + 1] == modules[r + 1][c] == modules[r + 1][c + 1]:
                score += 3
    # N3: finder-like 1:1:3:1:1 pattern preceded or followed by 4 light modules.
    # Cells outside the symbol count as light (quiet zone), as reference encoders do.
    pattern = [True, False, True, True, True, False, True]
    for line in list(modules) + [list(col) for col in zip(*modules)]:
        for i in range(n - 6):
            if list(line[i:i + 7]) == pattern:
                before = line[max(0, i - 4):i]
                after = line[i + 7:i + 11]
                if not any(before) or not any(after):
                    score += 40
    # N4: dark-module balance — 10 points for every full 5% step away from 50%.
    dark = sum(sum(row) for row in modules)
    total = n * n
    k = int(abs(dark * 100 / total - 50) / 5)
    score += k * 10
    return score


def encode(
    payload: str | bytes,
    ecc: str = "M",
    version: int | None = None,
    mask: int | None = None,
    boost: bool = False,
) -> Symbol:
    """Encode a payload into a QR module matrix.

    version=None picks the smallest version that fits; boost=True raises the ECC
    level (L→M→Q→H) inside the same version when the payload still fits.
    mask=None tries all 8 masks and keeps the lowest penalty score.
    """
    if ecc not in ("L", "M", "Q", "H"):
        raise ValueError(f"정정 수준은 L/M/Q/H 만 됩니다: {ecc!r}")
    if isinstance(payload, str):
        text: str | None = payload
        data = payload.encode("utf-8")
    else:
        text = None
        data = bytes(payload)
    if not data:
        raise ValueError("빈 페이로드는 QR 코드가 될 수 없습니다")
    mode, values = choose_mode(data, text)
    count = len(values) if values is not None else len(data)

    if version is None:
        chosen = _smallest_version(mode, count, ecc)
    else:
        chosen = version
        capacity = data_codewords(chosen, ecc) * 8
        if 4 + cc_bits(mode, chosen) + payload_bits(mode, count) > capacity:
            raise ValueError(f"버전 {chosen} {ecc} 에 들어가지 않습니다 (최대 {byte_capacity(chosen, ecc)} 바이트)")

    if boost:
        order = "LMQH"
        for higher in order[order.index(ecc) + 1:]:
            if 4 + cc_bits(mode, chosen) + payload_bits(mode, count) <= data_codewords(chosen, higher) * 8:
                ecc = higher
            else:
                break

    indicator, _ = _mode_bits(mode, values, data)
    stream: list[int] = []
    _append(stream, indicator, 4)
    _append(stream, count, cc_bits(mode, chosen))
    stream += _payload_bits(mode, values, data)
    used_bits = len(stream)
    codewords = _build_codewords(stream, chosen, ecc)

    base, reserved = _place_function_patterns(chosen)
    if chosen >= 7:
        _draw_version(base, chosen)
    # Format strips stay all-light (reserved, not yet drawn) during mask evaluation,
    # as ISO/IEC 18004 7.8.3 evaluates the symbol before format/version info is applied.

    size = version_size(chosen)
    candidates = range(8) if mask is None else [mask]
    best: tuple[int, int, list[list[bool]]] | None = None
    for candidate in candidates:
        mods = [row[:] for row in base]
        _place_data(mods, reserved, codewords)
        _apply_mask(mods, reserved, candidate)
        score = penalty_score(mods)
        _draw_format(mods, reserved, ecc, candidate)
        if best is None or score < best[0]:
            best = (score, candidate, mods)
    assert best is not None
    score, picked, matrix = best
    return Symbol(payload=data, text=text, mode=mode, ecc=ecc, version=chosen, size=size,
                  mask=picked, matrix=matrix, codewords=codewords, font_bytes_used=used_bits,
                  penalty=score)


def symbol_from_matrix(matrix: list[list[bool]]) -> int:
    """Validate a square boolean matrix and return its version."""
    n = len(matrix)
    version = size_to_version(n)
    if version is None or any(len(row) != n for row in matrix):
        raise ValueError("QR 격자 크기가 17+4v 가 아닙니다")
    return version
