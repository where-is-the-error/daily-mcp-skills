"""QR 인코더 — 모드·버전·정정·마스크·기능 패턴·점수."""

from __future__ import annotations

import random
import string

import pytest

from qr_guard import decoder, encoder, spec


def test_mode_choice():
    assert encoder.choose_mode(b"12345", "12345")[0] == "numeric"
    assert encoder.choose_mode(b"HELLO WORLD $1", "HELLO WORLD $1")[0] == "alnum"
    assert encoder.choose_mode(b"hello", "hello")[0] == "byte"
    assert encoder.choose_mode("한글".encode(), "한글")[0] == "byte"
    assert encoder.choose_mode(b"ABC", None)[0] == "byte"  # bytes without text → byte


def test_encode_numeric_and_alnum_and_byte():
    for payload, mode in [("1234567890", "numeric"), ("HELLO WORLD", "alnum"),
                          ("https://example.com", "byte"), ("안녕하세요", "byte")]:
        sym = encoder.encode(payload, ecc="M")
        assert sym.mode == mode
        assert sym.payload == payload.encode("utf-8")


def test_encode_picks_smallest_version():
    sym = encoder.encode("12345", ecc="L")
    assert sym.version == 1
    assert sym.size == 21
    sym = encoder.encode("a" * 100, ecc="L")
    cap = spec.byte_capacity(sym.version, "L")
    assert len(sym.payload) <= cap
    prev_cap = spec.byte_capacity(sym.version - 1, "L")
    assert len(sym.payload) > prev_cap


def test_encode_explicit_version_too_small_raises():
    with pytest.raises(ValueError):
        encoder.encode("x" * 100, ecc="H", version=1)


def test_encode_empty_raises():
    with pytest.raises(ValueError):
        encoder.encode("", ecc="M")
    with pytest.raises(ValueError):
        encoder.encode(b"", ecc="M")


def test_encode_bad_ecc_raises():
    with pytest.raises(ValueError):
        encoder.encode("x", ecc="Z")


def test_boost_raises_ecc_within_version():
    sym = encoder.encode("hello", ecc="L")
    assert sym.ecc == "L"
    boosted = encoder.encode("hello", ecc="L", boost=True)
    assert boosted.version == sym.version
    assert boosted.ecc in ("M", "Q", "H")
    assert "LMQH".index(boosted.ecc) > "LMQH".index("L")


def test_boost_never_overflows_version():
    payload = "x" * spec.byte_capacity(2, "L")
    boosted = encoder.encode(payload, ecc="L", boost=True)
    assert boosted.version == 2
    assert spec.fits(2, boosted.ecc, "byte", len(payload))


def test_forced_mask_sets_format_bits():
    for mask in range(8):
        sym = encoder.encode("https://example.com", ecc="Q", mask=mask)
        assert sym.mask == mask
        fmt = decoder.read_format_from_matrix(sym.matrix)
        assert fmt["level1"] == "Q" and fmt["mask1"] == mask and fmt["dist1"] == 0
        assert fmt["level2"] == "Q" and fmt["mask2"] == mask and fmt["dist2"] == 0
        assert fmt["copies_agree"]


def test_auto_mask_is_lowest_penalty():
    text = "https://example.com/a?b=1"
    sym = encoder.encode(text, ecc="M")
    # Masks are evaluated before format information is drawn (ISO/IEC 18004 7.8.3).
    base, reserved = encoder._place_function_patterns(sym.version)
    mode, values = encoder.choose_mode(sym.payload, sym.text)
    stream = []
    encoder._append(stream, encoder._mode_bits(mode, values, sym.payload)[0], 4)
    encoder._append(stream, len(sym.payload), spec.cc_bits(mode, sym.version))
    stream += encoder._payload_bits(mode, values, sym.payload)
    words = encoder._build_codewords(stream, sym.version, "M")
    scores = {}
    for mask in range(8):
        mods = [row[:] for row in base]
        encoder._place_data(mods, reserved, words)
        encoder._apply_mask(mods, reserved, mask)
        scores[mask] = encoder.penalty_score(mods)
        if mask == sym.mask:
            assert scores[mask] == sym.penalty
    assert scores[sym.mask] == min(scores.values())


@pytest.mark.parametrize("version", [1, 2, 6, 7, 10, 14, 20])
def test_function_patterns_present(version):
    sym = encoder.encode("DATA-" + "X" * 10, ecc="Q", version=version) if spec.fits(
        version, "Q", "byte", 15) else encoder.encode("12345", ecc="L", version=version)
    m = sym.matrix
    n = sym.size
    # Three finder patterns: outer ring dark, inner 3×3 dark, ring 1 light.
    for r0, c0 in ((0, 0), (0, n - 7), (n - 7, 0)):
        for dr in range(7):
            for dc in range(7):
                dist = max(abs(dr - 3), abs(dc - 3))
                assert m[r0 + dr][c0 + dc] == (dist != 2)
    # Timing patterns alternate starting dark at even index.
    for i in range(8, n - 8):
        assert m[6][i] == (i % 2 == 0)
        assert m[i][6] == (i % 2 == 0)
    # Dark module.
    assert m[n - 8][8] is True
    # Alignment patterns for version ≥ 2.
    for r, c in spec.alignment_centres(version):
        for dr in range(-2, 3):
            for dc in range(-2, 3):
                assert m[r + dr][c + dc] == (max(abs(dr), abs(dc)) != 1)


def test_version_info_present_for_v7():
    payload = "x" * 130
    sym = encoder.encode(payload, ecc="Q")
    assert sym.version >= 7
    fmt = decoder.read_format_from_matrix(sym.matrix)
    assert fmt["version_info_ok"] is True
    assert decoder.read_format_from_matrix(encoder.encode("hi", ecc="Q").matrix)["version_info_ok"] is None


def test_penalty_rules_n1_n4_on_blank_and_uniform():
    n = 21
    blank = [[False] * n for _ in range(n)]
    # N1: 42 lines of 21-run → 19 each; N2: 400 blocks ×3; N4: 10 steps ×10 = 100.
    expected = 42 * (3 + (n - 5)) + (n - 1) * (n - 1) * 3 + 100
    assert encoder.penalty_score(blank) == expected == 2098
    dark = [[True] * n for _ in range(n)]
    assert encoder.penalty_score(dark) == expected


def test_penalty_n3_finder_like():
    n = 11
    row = [True, False, True, True, True, False, True, False, False, False, False]
    matrix = [[False] * n for _ in range(n)]
    matrix[0] = row
    score = encoder.penalty_score(matrix)
    assert score >= 40


def test_penalty_positive_on_real_matrix():
    sym = encoder.encode("https://example.com", ecc="M")
    assert sym.penalty > 0


def test_roundtrip_through_decoder_various():
    random.seed(3)
    payloads = [
        "https://example.com", "010-3156-8044", "HELLO WORLD 123",
        "x" * 40, "x" * 180, "0" * 100, "안녕하세요 QR 코드",
        "WIFI:T:WPA;S:pierrot;P:secret1234;;",
        "".join(random.choice(string.ascii_letters + string.digits) for _ in range(300)),
    ]
    for payload in payloads:
        for ecc in "LMQH":
            sym = encoder.encode(payload, ecc=ecc)
            res = decoder.decode_matrix(sym.matrix, sym.ecc, sym.mask)
            assert res.ok, res.error
            assert res.text == payload, (payload[:20], ecc, res.text)
            assert res.corrected == 0
            assert res.errors_detected is False


def test_codewords_match_matrix():
    sym = encoder.encode("https://example.com/abc", ecc="Q")
    words = decoder._sampled_codewords(sym.matrix, sym.version, sym.mask)
    assert words[: len(sym.codewords)] == sym.codewords


def test_symbol_from_matrix():
    sym = encoder.encode("hi", ecc="M")
    assert encoder.symbol_from_matrix(sym.matrix) == sym.version
    with pytest.raises(ValueError):
        encoder.symbol_from_matrix([[True] * 22 for _ in range(22)])


def test_rows_as_text():
    sym = encoder.encode("hi", ecc="M")
    rows = sym.rows_as_text()
    assert len(rows) == sym.size and set("".join(rows)) <= {"0", "1"}


def test_invalid_mask_raises():
    with pytest.raises(ValueError):
        encoder.encode("hi", ecc="M", mask=9)
