"""ISO/IEC 18004 QR Code symbol rules — sizes, capacity, format/version information.

Everything here is arithmetic on the standard tables in ``spec_tables.py``:
no third-party QR library is used to encode, read or judge a symbol.
"""

from __future__ import annotations

from functools import lru_cache

from .spec_tables import ALIGNMENT, CHAR_COUNT_BITS, ECC_BLOCKS, FORMAT_WORDS, LEVELS, VERSION_WORDS

# Mode indicators and the character sets we generate (single-segment encoder).
MODE_NUMERIC = 0x1
MODE_ALNUM = 0x2
MODE_BYTE = 0x4
ALNUM_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"

# Format information: 5 data bits = (level bits << 3) | mask, BCH(15,5) + XOR 0x5412.
_LEVEL_BITS = {"L": 0b01, "M": 0b00, "Q": 0b11, "H": 0b10}
_BCH_GEN = 0x537
_FORMAT_XOR = 0x5412

# Error-correction share of codewords per level (info text only; measured from tables).
ECC_RECOVERY_APPROX = {"L": 0.07, "M": 0.15, "Q": 0.25, "H": 0.30}


def version_size(version: int) -> int:
    """Symbol side length in modules for a version (1 → 21, 40 → 177)."""
    return 17 + 4 * version


def size_to_version(size: int) -> int | None:
    """Version for a module-grid side length, or None when it is not 17 + 4v."""
    if size < 21 or (size - 17) % 4:
        return None
    version = (size - 17) // 4
    return version if 1 <= version <= 40 else None


def blocks(version: int, level: str) -> tuple[tuple[int, int, int], ...]:
    """((num_blocks, total_codewords_per_block, data_codewords_per_block), ...)."""
    return ECC_BLOCKS[version][level]


def total_codewords(version: int) -> int:
    """Total codewords (data + error correction) of a version — same for every level."""
    group = blocks(version, "L")
    return sum(n * total for n, total, _ in group)


def data_codewords(version: int, level: str) -> int:
    return sum(n * data for n, _, data in blocks(version, level))


def ecc_codewords_per_block(version: int, level: str) -> int:
    n, total, data = blocks(version, level)[0]
    return total - data


def block_layout(version: int, level: str) -> list[int]:
    """Per-block data word count, in transmission order (group 1 then group 2)."""
    out: list[int] = []
    for n, _, data in blocks(version, level):
        out.extend([data] * n)
    return out


def correctable_codewords(version: int, level: str) -> int:
    """How many codeword errors Reed–Solomon can repair in one block (⌊ecc/2⌋)."""
    return ecc_codewords_per_block(version, level) // 2


def cc_bits(mode: str, version: int) -> int:
    """Character-count indicator length in bits for a mode and version."""
    group = 0 if version <= 9 else 1 if version <= 26 else 2
    return CHAR_COUNT_BITS[mode][group]


def payload_bits(mode: str, count: int) -> int:
    """Bits used by the data characters alone (before the count indicator)."""
    if mode == "numeric":
        return (count // 3) * 10 + (0, 4, 7)[count % 3]
    if mode == "alnum":
        return (count // 2) * 11 + (count % 2) * 6
    if mode == "byte":
        return count * 8
    if mode == "kanji":
        return count * 13
    raise ValueError(mode)


def data_capacity_bits(version: int, level: str, mode: str, count: int) -> int:
    """Total bits a payload needs (mode indicator + count + data)."""
    return 4 + cc_bits(mode, version) + payload_bits(mode, count)


def byte_capacity(version: int, level: str) -> int:
    """Largest byte-mode payload that fits a version at a level."""
    bits = data_codewords(version, level) * 8 - 4 - cc_bits("byte", version)
    return bits // 8


def fits(version: int, level: str, mode: str, count: int) -> bool:
    return data_capacity_bits(version, level, mode, count) <= data_codewords(version, level) * 8


def alignment_positions(version: int) -> tuple[int, ...]:
    if version == 1:
        return ()
    return tuple(ALIGNMENT[version])


def alignment_centres(version: int) -> list[tuple[int, int]]:
    """(row, col) centres of alignment patterns, skipping the three finder corners."""
    if version == 1:
        return []
    pos = alignment_positions(version)
    n = version_size(version)
    last = n - 7
    out = []
    for r in pos:
        for c in pos:
            if (r == 6 and c == 6) or (r == 6 and c == last) or (r == last and c == 6):
                continue
            out.append((r, c))
    return out


def format_word(level: str, mask: int) -> int:
    """15-bit format information for a level and mask (BCH(15,5), XOR 0x5412)."""
    data = (_LEVEL_BITS[level] << 3) | mask
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * _BCH_GEN)
    word = ((data << 10) | rem) ^ _FORMAT_XOR
    expected = FORMAT_WORDS[level][mask]
    if word != expected:
        raise AssertionError(f"format word mismatch {level} {mask}: {word:#x} != {expected:#x}")
    return word


def version_word(version: int) -> int:
    """18-bit version information for versions 7..40 (BCH(18,6))."""
    if not 7 <= version <= 40:
        raise ValueError(version)
    rem = version
    for _ in range(12):
        rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
    word = (version << 12) | rem
    if word != VERSION_WORDS[version - 7]:
        raise AssertionError(f"version word mismatch {version}: {word:#x}")
    return word


@lru_cache(maxsize=None)
def _valid_format() -> tuple[tuple[int, str, int], ...]:
    out = []
    for level in LEVELS:
        for mask in range(8):
            out.append((format_word(level, mask), level, mask))
    return tuple(out)


def decode_format(word: int) -> tuple[str | None, int | None, int]:
    """Nearest valid format word by Hamming distance → (level, mask, distance).

    Distance > 3 means the format area is damaged beyond its own error tolerance,
    and we return (None, None, distance).
    """
    best = (None, None, 99)
    for valid, level, mask in _valid_format():
        dist = (word ^ valid).bit_count()
        if dist < best[2]:
            best = (level, mask, dist)
    if best[2] > 3:
        return (None, None, best[2])
    return best


def decode_version_word(word: int) -> tuple[int | None, int]:
    """Nearest valid 18-bit version word → (version, distance); distance>3 → None."""
    best = (None, 99)
    for version in range(7, 41):
        dist = (word ^ version_word(version)).bit_count()
        if dist < best[1]:
            best = (version, dist)
    if best[1] > 3:
        return (None, best[1])
    return best


def mask_applies(mask: int, row: int, col: int) -> bool:
    """Whether the data mask flips the module at (row, col)."""
    if mask == 0:
        return (row + col) % 2 == 0
    if mask == 1:
        return row % 2 == 0
    if mask == 2:
        return col % 3 == 0
    if mask == 3:
        return (row + col) % 3 == 0
    if mask == 4:
        return (row // 2 + col // 3) % 2 == 0
    if mask == 5:
        return (row * col) % 2 + (row * col) % 3 == 0
    if mask == 6:
        return ((row * col) % 2 + (row * col) % 3) % 2 == 0
    if mask == 7:
        return ((row + col) % 2 + (row * col) % 3) % 2 == 0
    raise ValueError(mask)
