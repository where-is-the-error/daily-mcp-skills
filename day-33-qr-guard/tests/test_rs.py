"""GF(256) 와 Reed–Solomon — 인코딩, 신드롬, 오류 위치·크기 정정."""

from __future__ import annotations

import random

import pytest

from qr_guard import rs


def test_exp_log_tables_agree():
    for x in range(1, 256):
        assert rs.GF_EXP[rs.GF_LOG[x]] == x
    assert rs.GF_EXP[0] == 1
    assert rs.GF_EXP[255] == 1


def test_gf_field_axioms():
    random.seed(1)
    for _ in range(200):
        a = random.randrange(256)
        b = random.randrange(256)
        c = random.randrange(256)
        assert rs.gf_mul(a, b) == rs.gf_mul(b, a)
        assert rs.gf_mul(rs.gf_mul(a, b), c) == rs.gf_mul(a, rs.gf_mul(b, c))
        assert rs.gf_mul(a, b ^ c) == (rs.gf_mul(a, b) ^ rs.gf_mul(a, c))
        assert rs.gf_mul(a, 1) == a
        if a:
            assert rs.gf_mul(a, rs.gf_inv(a)) == 1
            assert rs.gf_div(rs.gf_mul(a, b), a) == b


def test_gf_pow():
    assert rs.gf_pow(2, 0) == 1
    assert rs.gf_pow(0, 0) == 1
    assert rs.gf_pow(0, 3) == 0
    assert rs.gf_pow(2, 8) == 0x1D  # x^8 = x^4+x^3+x^2+1 mod 0x11D
    assert rs.gf_mul(rs.gf_pow(2, 3), rs.gf_pow(2, 4)) == rs.gf_pow(2, 7)


def test_gf_div_by_zero_raises():
    with pytest.raises(ZeroDivisionError):
        rs.gf_div(5, 0)
    with pytest.raises(ZeroDivisionError):
        rs.gf_inv(0)


def test_poly_eval_simple():
    # 3x^2 + 2x + 1 at x=2 → 3*4 ^ 2*2 ^ 1 in GF
    poly = [3, 2, 1]
    x = 2
    expected = rs.gf_mul(3, rs.gf_pow(x, 2)) ^ rs.gf_mul(2, x) ^ 1
    assert rs.poly_eval(poly, x) == expected


@pytest.mark.parametrize("degree", [7, 10, 13, 15, 16, 18, 20, 22, 24, 26, 28, 30])
def test_generator_poly_roots(degree):
    gen = rs.generator_poly(degree)
    assert len(gen) == degree + 1
    assert gen[0] == 1
    for i in range(degree):
        assert rs.poly_eval(gen, rs.GF_EXP[i]) == 0


def test_rs_encode_remainder_has_zero_syndromes():
    random.seed(2)
    for n_ecc in (7, 10, 16, 28):
        data = [random.randrange(256) for _ in range(30)]
        code = rs.rs_encode(data, n_ecc)
        assert len(code) == n_ecc
        assert not any(rs.syndromes(data + code, n_ecc))


def test_rs_encode_empty_ecc():
    assert rs.rs_encode([1, 2, 3], 0) == []


@pytest.mark.parametrize("n_ecc", [7, 10, 15, 18, 22, 26, 30])
def test_rs_decode_corrects_up_to_capacity(n_ecc):
    random.seed(10 + n_ecc)
    t = n_ecc // 2
    for _ in range(15):
        data = [random.randrange(256) for _ in range(random.randint(3, 40))]
        word = data + rs.rs_encode(data, n_ecc)
        for errors in range(1, t + 1):
            bad = word[:]
            for idx in random.sample(range(len(bad)), errors):
                bad[idx] ^= random.randrange(1, 256)
            fixed, count = rs.rs_decode(bad, n_ecc)
            assert fixed == word
            assert count == errors


def test_rs_decode_no_errors_returns_zero():
    data = [1, 2, 3, 4, 5]
    word = data + rs.rs_encode(data, 10)
    fixed, count = rs.rs_decode(word, 10)
    assert fixed == word and count == 0


def test_rs_decode_raises_beyond_capacity():
    random.seed(99)
    n_ecc = 10
    data = [random.randrange(256) for _ in range(20)]
    word = data + rs.rs_encode(data, n_ecc)
    broke = 0
    for _ in range(30):
        bad = word[:]
        # 6 errors: over t=5 — usually uncorrectable, sometimes miscorrects to a wrong valid word.
        for idx in random.sample(range(len(bad)), 6):
            bad[idx] ^= random.randrange(1, 256)
        try:
            fixed, count = rs.rs_decode(bad, n_ecc)
            assert fixed == bad or not any(rs.syndromes(fixed, n_ecc))
        except rs.UncorrectableError as exc:
            broke += 1
            assert exc.syndromes
    assert broke > 0


def test_uncorrectable_error_carries_details():
    import random
    rng = random.Random(5)
    raised = None
    for _ in range(200):
        words = [rng.randrange(256) for _ in range(25)]
        try:
            rs.rs_decode(words, 10)
        except rs.UncorrectableError as exc:
            raised = exc
            break
    assert raised is not None
    assert raised.syndromes
