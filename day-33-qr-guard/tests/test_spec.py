"""ISO/IEC 18004 표와 계산 — 버전·용량·형식 정보·마스크."""

from __future__ import annotations

import pytest

from qr_guard import spec
from qr_guard.spec_tables import ECC_BLOCKS, FORMAT_WORDS


def test_version_size_roundtrip():
    for v in range(1, 41):
        size = spec.version_size(v)
        assert size == 17 + 4 * v
        assert spec.size_to_version(size) == v


@pytest.mark.parametrize("size", [20, 22, 24, 26, 30, 100, 200, -1, 0])
def test_size_to_version_rejects_non_qr_sizes(size):
    assert spec.size_to_version(size) is None


def test_table_has_all_versions_and_levels():
    assert sorted(ECC_BLOCKS) == list(range(1, 41))
    for v in range(1, 41):
        assert sorted(ECC_BLOCKS[v]) == ["H", "L", "M", "Q"]


@pytest.mark.parametrize("version", range(1, 41))
@pytest.mark.parametrize("level", ["L", "M", "Q", "H"])
def test_block_arithmetic_is_consistent(version, level):
    group = spec.blocks(version, level)
    e = spec.ecc_codewords_per_block(version, level)
    assert all(total - data == e for _, total, data in group)
    assert spec.data_codewords(version, level) == sum(n * d for n, _, d in group)
    assert spec.total_codewords(version) == sum(n * t for n, t, _ in group)
    assert spec.data_codewords(version, level) + e * sum(n for n, _, _ in group) == spec.total_codewords(version)
    assert len(spec.block_layout(version, level)) == sum(n for n, _, _ in group)


def test_total_codewords_known_values():
    assert spec.total_codewords(1) == 26
    assert spec.total_codewords(2) == 44
    assert spec.total_codewords(7) == 196
    assert spec.total_codewords(10) == 346
    assert spec.total_codewords(40) == 3706


@pytest.mark.parametrize("version,level,capacity", [
    (1, "L", 17), (1, "M", 14), (1, "Q", 11), (1, "H", 7),
    (2, "L", 32), (2, "M", 26), (2, "Q", 20), (2, "H", 14),
    (10, "L", 271), (10, "M", 213), (10, "Q", 151), (10, "H", 119),
    (40, "L", 2953), (40, "M", 2331), (40, "Q", 1663), (40, "H", 1273),
])
def test_byte_capacity_matches_standard(version, level, capacity):
    assert spec.byte_capacity(version, level) == capacity


def test_data_codewords_known_values():
    assert spec.data_codewords(1, "L") == 19
    assert spec.data_codewords(1, "H") == 9
    # v7 Q blocks: (2,32,14), (4,33,15) → 2*14 + 4*15 = 88
    assert spec.data_codewords(7, "Q") == 88


def test_correctable_codewords_is_half_ecc():
    for version, level in [(1, "L"), (5, "Q"), (7, "H"), (40, "H")]:
        e = spec.ecc_codewords_per_block(version, level)
        assert spec.correctable_codewords(version, level) == e // 2


def test_cc_bits_groups():
    assert spec.cc_bits("byte", 1) == 8
    assert spec.cc_bits("byte", 9) == 8
    assert spec.cc_bits("byte", 10) == 16
    assert spec.cc_bits("byte", 26) == 16
    assert spec.cc_bits("byte", 27) == 16
    assert spec.cc_bits("numeric", 10) == 12
    assert spec.cc_bits("alnum", 1) == 9
    assert spec.cc_bits("alnum", 27) == 13


def test_payload_bits_modes():
    assert spec.payload_bits("numeric", 3) == 10
    assert spec.payload_bits("numeric", 4) == 14
    assert spec.payload_bits("numeric", 5) == 17
    assert spec.payload_bits("alnum", 2) == 11
    assert spec.payload_bits("alnum", 3) == 17
    assert spec.payload_bits("byte", 10) == 80
    assert spec.payload_bits("kanji", 2) == 26


def test_fits_boundary():
    cap = spec.byte_capacity(1, "M")
    assert spec.fits(1, "M", "byte", cap)
    assert not spec.fits(1, "M", "byte", cap + 1)


def test_format_words_table_and_computation_agree():
    for level in "LMQH":
        for mask in range(8):
            assert spec.format_word(level, mask) == FORMAT_WORDS[level][mask]


@pytest.mark.parametrize("level", list("LMQH"))
@pytest.mark.parametrize("mask", range(8))
def test_decode_format_clean(level, mask):
    word = spec.format_word(level, mask)
    got_level, got_mask, dist = spec.decode_format(word)
    assert (got_level, got_mask, dist) == (level, mask, 0)


def test_decode_format_corrects_up_to_three_bits():
    word = spec.format_word("Q", 5)
    for flip in range(15):
        got = spec.decode_format(word ^ (1 << flip))
        assert got == ("Q", 5, 1)
    got = spec.decode_format(word ^ 0b100100000000100)
    assert got == ("Q", 5, 3)


def test_decode_format_rejects_far_word():
    word = 0x0000
    level, mask, dist = spec.decode_format(word)
    assert level is None and mask is None and dist > 3


@pytest.mark.parametrize("version", list(range(7, 41)))
def test_version_word_roundtrip(version):
    word = spec.version_word(version)
    assert spec.decode_version_word(word) == (version, 0)
    flipped = word ^ (1 << (version % 18))
    got, dist = spec.decode_version_word(flipped)
    assert got == version and dist == 1


def test_version_word_rejects_small_versions():
    with pytest.raises(ValueError):
        spec.version_word(6)
    with pytest.raises(ValueError):
        spec.version_word(41)


def test_decode_version_word_rejects_noise():
    version, dist = spec.decode_version_word(0)
    assert version is None and dist > 3


def test_alignment_positions():
    assert spec.alignment_positions(1) == ()
    assert spec.alignment_positions(2) == (6, 18)
    assert spec.alignment_positions(7) == (6, 22, 38)
    assert len(spec.alignment_centres(1)) == 0
    assert len(spec.alignment_centres(2)) == 1
    assert len(spec.alignment_centres(7)) == 6
    assert len(spec.alignment_centres(40)) == 46


def test_mask_applies_known_cells():
    # (row, col) values checked against the standard mask conditions.
    assert spec.mask_applies(0, 0, 0) is True
    assert spec.mask_applies(0, 0, 1) is False
    assert spec.mask_applies(1, 3, 1) is False
    assert spec.mask_applies(1, 4, 1) is True
    assert spec.mask_applies(2, 0, 3) is True
    assert spec.mask_applies(2, 0, 4) is False
    assert spec.mask_applies(3, 1, 2) is True
    assert spec.mask_applies(3, 1, 1) is False
    assert spec.mask_applies(4, 2, 3) is True   # 2//2 + 3//3 = 2 → even
    assert spec.mask_applies(4, 0, 0) is True
    with pytest.raises(ValueError):
        spec.mask_applies(8, 0, 0)
