"""격자 → 내용 디코더 — 형식 읽기, 오류 정정, 32조합 복구."""

from __future__ import annotations

import random

import pytest

from qr_guard import decoder, encoder, spec


def _damage(sym, count: int, seed: int = 1):
    """Flip `count` random data modules of a matrix (only non-function cells)."""
    rng = random.Random(seed)
    base, reserved = encoder.template(sym.version)
    cells = [(r, c) for r in range(sym.size) for c in range(sym.size) if not reserved[r][c]]
    matrix = [row[:] for row in sym.matrix]
    for r, c in rng.sample(cells, min(count, len(cells))):
        matrix[r][c] = not matrix[r][c]
    return matrix


def test_read_format_clean():
    sym = encoder.encode("https://example.com", ecc="H", mask=3)
    fmt = decoder.read_format_from_matrix(sym.matrix)
    assert fmt["level1"] == fmt["level2"] == "H"
    assert fmt["mask1"] == fmt["mask2"] == 3
    assert fmt["dist1"] == fmt["dist2"] == 0
    assert fmt["copies_agree"] is True
    assert fmt["dark_module"] is True


def test_read_format_survives_one_bit_flip_in_copy1():
    sym = encoder.encode("https://example.com", ecc="Q", mask=1)
    m = [row[:] for row in sym.matrix]
    m[0][8] = not m[0][8]
    fmt = decoder.read_format_from_matrix(m)
    assert fmt["level1"] == "Q" and fmt["mask1"] == 1 and fmt["dist1"] == 1
    assert fmt["copies_agree"] is True


def _clear_format(matrix):
    """Set both format copies to all-light (word 0x0000 — far from every valid word)."""
    n = len(matrix)
    for i in range(6):
        matrix[i][8] = False
    matrix[7][8] = False
    matrix[8][8] = False
    matrix[8][7] = False
    for i in range(9, 15):
        matrix[8][14 - i] = False
    for i in range(8):
        matrix[8][n - 1 - i] = False
    for i in range(8, 15):
        matrix[n - 15 + i][8] = False
    return matrix


def test_read_format_unreadable_when_both_copies_destroyed():
    sym = encoder.encode("https://example.com", ecc="Q", mask=1)
    m = _clear_format([row[:] for row in sym.matrix])
    fmt = decoder.read_format_from_matrix(m)
    assert fmt["level1"] is None and fmt["level2"] is None
    assert fmt["copies_agree"] is False


def test_decode_matrix_wrong_mask_fails_usually():
    sym = encoder.encode("https://example.com/some/long/path/here?x=1&y=2", ecc="M")
    wrong = (sym.mask + 1) % 8
    res = decoder.decode_matrix(sym.matrix, sym.ecc, wrong)
    assert not res.ok or res.text != "https://example.com/some/long/path/here?x=1&y=2"


def test_decode_with_recovery_bruteforce():
    sym = encoder.encode("https://example.com/recovery", ecc="Q")
    m = _clear_format([row[:] for row in sym.matrix])
    res, method = decoder.decode_with_recovery(m, None, None)
    assert res.ok
    assert method == "brute-force"
    assert res.text == "https://example.com/recovery"


def test_decode_with_recovery_uses_format_first():
    sym = encoder.encode("https://example.com/format", ecc="Q")
    res, method = decoder.decode_with_recovery(sym.matrix, sym.ecc, sym.mask)
    assert method == "format" and res.ok and res.text == "https://example.com/format"


def test_decode_repairs_small_damage_and_counts():
    sym = encoder.encode("https://example.com/damage", ecc="H")
    matrix = _damage(sym, 5, seed=4)
    res = decoder.decode_matrix(matrix, sym.ecc, sym.mask)
    assert res.ok
    assert res.text == "https://example.com/damage"
    assert res.corrected > 0
    assert res.errors_detected is True
    assert sum(res.block_errors) == res.corrected


def test_decode_fails_on_heavy_damage():
    sym = encoder.encode("https://example.com/damage", ecc="L")
    matrix = _damage(sym, 400, seed=5)
    res = decoder.decode_matrix(matrix, sym.ecc, sym.mask)
    assert not res.ok
    assert res.errors_detected is True or res.error


def test_decode_matrix_bad_size():
    res = decoder.decode_matrix([[True] * 22 for _ in range(22)], "M", 0)
    assert not res.ok and "17+4v" in res.error


def test_decode_reports_capacity():
    sym = encoder.encode("https://example.com", ecc="Q")
    res = decoder.decode_matrix(sym.matrix, sym.ecc, sym.mask)
    assert res.ok
    assert 0 < res.used_capacity <= 1.0
    assert res.codewords_data == spec.data_codewords(sym.version, "Q")
    assert res.codewords_total == spec.total_codewords(sym.version)


def test_decode_segments_for_mixed_mode_possible():
    # A single alphanumeric payload is one segment; count matches.
    sym = encoder.encode("HELLO WORLD", ecc="M")
    res = decoder.decode_matrix(sym.matrix, sym.ecc, sym.mask)
    assert res.ok
    assert res.segments[0]["mode"] == "alnum"
    assert res.segments[0]["count"] == 11


def test_decode_numeric_segment():
    sym = encoder.encode("0123456789012345", ecc="L")
    res = decoder.decode_matrix(sym.matrix, sym.ecc, sym.mask)
    assert res.ok and res.text == "0123456789012345"
    assert res.segments == [{"mode": "numeric", "count": 16, "bytes": 16}]


def test_decode_utf8_and_encoding():
    sym = encoder.encode("삐에로 공연 안내 😀", ecc="M")
    res = decoder.decode_matrix(sym.matrix, sym.ecc, sym.mask)
    assert res.ok and res.text == "삐에로 공연 안내 😀"
    assert res.encoding == "utf-8"


def test_bitstream_reads_and_overrun():
    bs = decoder.BitStream(b"\xa5\x00")
    assert bs.read(1) == 1
    assert bs.read(3) == 0b010
    assert bs.remaining() == 12
    with pytest.raises(ValueError):
        bs.read(13)


def test_decoder_handles_eci_prefix():
    # Hand-build a bit stream: ECI 26 (UTF-8), then byte mode 'hi'.
    bits = []

    def put(v, w):
        for s in range(w - 1, -1, -1):
            bits.append((v >> s) & 1)

    put(0x7, 4)      # ECI
    put(26, 8)       # assignment 26 = UTF-8
    put(0x4, 4)      # byte mode
    put(2, 8)        # count 2
    put(ord("h"), 8)
    put(ord("i"), 8)
    while len(bits) % 8:
        bits.append(0)
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    payload, text, encoding, segments, used, ratio = decoder._parse_segments(words, 1)
    assert payload == b"hi" and text == "hi"
    assert segments[0]["mode"] == "eci" and segments[0]["eci"] == 26
