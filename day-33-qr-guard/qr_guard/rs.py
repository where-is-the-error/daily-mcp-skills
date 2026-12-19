"""Reed–Solomon over GF(2^8) with the QR primitive polynomial 0x11D.

Encodes the error-correction codewords of each block and — on the reading side —
checks syndromes, finds error positions (Berlekamp–Massey + Chien search) and
solves the error magnitudes directly over GF(256) so a damaged grid can be
counted ("몇 개 정정했는지") instead of silently trusted.
"""

from __future__ import annotations

GF_EXP = [0] * 512
GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    GF_EXP[_i] = _x
    GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    GF_EXP[_i] = GF_EXP[_i - 255]


class UncorrectableError(ValueError):
    def __init__(self, message: str, syndromes: list[int], locator_degree: int = 0):
        super().__init__(message)
        self.syndromes = syndromes
        self.locator_degree = locator_degree


def gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return GF_EXP[GF_LOG[a] + GF_LOG[b]]


def gf_div(a: int, b: int) -> int:
    if b == 0:
        raise ZeroDivisionError("GF(256) division by zero")
    if a == 0:
        return 0
    return GF_EXP[(GF_LOG[a] - GF_LOG[b]) % 255]


def gf_inv(a: int) -> int:
    if a == 0:
        raise ZeroDivisionError("GF(256) inverse of zero")
    return GF_EXP[255 - GF_LOG[a]]


def gf_pow(a: int, n: int) -> int:
    if n == 0:
        return 1
    if a == 0:
        return 0
    return GF_EXP[(GF_LOG[a] * n) % 255]


def poly_eval(poly: list[int], x: int) -> int:
    """Evaluate a big-endian coefficient polynomial (poly[0] is the highest degree)."""
    y = 0
    for coef in poly:
        y = gf_mul(y, x) ^ coef
    return y


def generator_poly(n_ecc: int) -> list[int]:
    """∏_{i=0}^{n_ecc-1} (x − α^i), big-endian coefficients."""
    poly = [1]
    for i in range(n_ecc):
        root = GF_EXP[i]
        out = [0] * (len(poly) + 1)
        for j, coef in enumerate(poly):
            out[j] ^= coef
            out[j + 1] ^= gf_mul(coef, root)
        poly = out
    return poly


def rs_encode(data: list[int], n_ecc: int) -> list[int]:
    """Remainder of data(x)·x^n_ecc divided by the generator polynomial."""
    if n_ecc == 0:
        return []
    gen = generator_poly(n_ecc)
    rem = list(data) + [0] * n_ecc
    for i in range(len(data)):
        coef = rem[i]
        if coef:
            for j in range(1, len(gen)):
                rem[i + j] ^= gf_mul(gen[j], coef)
    return rem[len(data):]


def syndromes(words: list[int], n_ecc: int) -> list[int]:
    """S_i = r(α^i) for i = 0..n_ecc-1; all zero means the word is a valid codeword."""
    return [poly_eval(words, GF_EXP[i]) for i in range(n_ecc)]


def _berlekamp_massey(synd: list[int]) -> list[int]:
    """Error locator Λ(x) = 1 + λ1 x + ... + λL x^L with S_n + Σ λ_i S_{n-i} = 0."""
    C = [1]
    B = [1]
    L = 0
    m = 1
    b = 1
    for n in range(len(synd)):
        d = synd[n]
        for i in range(1, L + 1):
            d ^= gf_mul(C[i], synd[n - i])
        if d == 0:
            m += 1
            continue
        coef = gf_div(d, b)
        T = C[:]
        need = len(B) + m
        if len(C) < need:
            C += [0] * (need - len(C))
        for i, bj in enumerate(B):
            C[i + m] ^= gf_mul(coef, bj)
        if 2 * L <= n:
            L = n + 1 - L
            B = T
            b = d
            m = 1
        else:
            m += 1
    return C[: L + 1]


def _solve_gf(matrix: list[list[int]], rhs: list[int]) -> list[int]:
    """Gaussian elimination over GF(256) for a small square system."""
    n = len(matrix)
    a = [row[:] + [rhs[i]] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = next((r for r in range(col, n) if a[r][col]), None)
        if pivot is None:
            raise UncorrectableError("특이 행렬 — 오류 위치의 크기를 풀 수 없습니다", rhs)
        a[col], a[pivot] = a[pivot], a[col]
        inv = gf_inv(a[col][col])
        a[col] = [gf_mul(v, inv) for v in a[col]]
        for r in range(n):
            if r != col and a[r][col]:
                f = a[r][col]
                a[r] = [a[r][c] ^ gf_mul(f, a[col][c]) for c in range(n + 1)]
    return [a[i][n] for i in range(n)]


def rs_decode(words: list[int], n_ecc: int) -> tuple[list[int], int]:
    """Correct a codeword block. Returns (corrected words, number of corrected symbols).

    Raises UncorrectableError when there are more errors than the block can locate
    or when the located corrections do not bring all syndromes back to zero.
    """
    work = list(words)
    synd = syndromes(work, n_ecc)
    if not any(synd):
        return work, 0
    locator = _berlekamp_massey(synd)
    degree = len(locator) - 1
    if degree == 0 or degree > n_ecc // 2:
        raise UncorrectableError(
            f"정정 한도 초과 — 오류 {degree}개, 이 블록은 {n_ecc // 2}개까지", synd, degree)
    n = len(work)
    positions: list[int] = []
    for pos in range(n):
        # Position pos is coefficient of x^(n-1-pos); X = α^(n-1-pos), check Λ(X^-1)=0.
        x_inv = GF_EXP[(-(n - 1 - pos)) % 255]
        val = 0
        power = 1
        for coef in locator:
            val ^= gf_mul(coef, power)
            power = gf_mul(power, x_inv)
        if val == 0:
            positions.append(pos)
    if len(positions) != degree:
        raise UncorrectableError(
            f"오류 위치를 찾지 못했습니다 — 찾은 {len(positions)}개 / 기대 {degree}개", synd, degree)
    # Magnitudes: Σ_j e_j · X_j^i = S_i for i = 0..L-1, X_j = α^(n-1-pos_j).
    xs = [GF_EXP[(n - 1 - p) % 255] for p in positions]
    mat = [[gf_pow(xs[j], i) for j in range(degree)] for i in range(degree)]
    rhs = synd[:degree]
    magnitudes = _solve_gf(mat, rhs)
    for pos, mag in zip(positions, magnitudes):
        work[pos] ^= mag
    after = syndromes(work, n_ecc)
    if any(after):
        raise UncorrectableError("정정 뒤에도 신드롬이 0이 아닙니다", after, degree)
    return work, degree
