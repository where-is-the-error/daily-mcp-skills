#!/usr/bin/env python3
"""Day 40 릴스 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                # 프레임 → reels-day40.mp4
    python3 reels/build_reels.py --frame 3.2    # 한 프레임 미리보기
    python3 reels/build_reels.py --poster       # 커버 이미지

0.0 ~ 1.6   훅     "토큰 읽었으면 됐지?" / "읽는 건 검증이 아니다" + 판정 0 → 100 (첫 프레임부터)
1.6 ~ 5.6   원리   discovery(issuer·PKCE) → JWKS(kid·alg·비트) → JWT(alg none·jku·claims) · 기준은 토큰 밖
5.6 ~ 9.6   실측   공개 IdP 41곳 · 문서 41 · JWKS 41 · 키 184 · 보류 31·주의 8·통과 2 · PyJWT 1,764/1,764
9.6 ~ 13.6  위험   alg: none · jku · JWKS 개인키 d · HS256+비대칭 JWKS · 규칙 180종
13.6 ~ 16.4 고치기 before 0/100 보류 → after 100/100 통과 · 해결 63종 · 자동 discovery 15 + JWKS 3 · 새 파일만
16.4 ~ 18.2 한계   판정하지 않는 것 · 규칙 180 · 툴 24 · 테스트 339
18.2 ~ 20.5 루프   첫 화면과 **같은 프레임**으로 돌아간다

Safe Zone: 상단 20%(y 0~384), 하단 35%(y 1250~1920), 우측 버튼(x 860~1080, y 900~1920)에는
문구·그래픽을 두지 않는다. 모든 문구는 y 390~1220, y>900 이면 x+폭<=860 — `guard()` 가 강제한다.
"""

from __future__ import annotations

import argparse
import math
import random
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1080, 1920
FPS = 30
DUR = 20.5

INK = (6, 9, 14)
FG = (238, 242, 248)
MUTED = (150, 160, 176)
DIM = (98, 108, 124)
GREEN = (62, 220, 151)
RED = (255, 92, 78)
AMBER = (255, 191, 92)
BLUE = (104, 168, 255)
CYAN = (112, 222, 232)
CARD = (17, 23, 33)
EDGE = (44, 56, 72)

HERE = Path(__file__).resolve().parent
BASE_DIR = HERE.parent
FONT_DIRS = [HERE / "fonts", Path("/workspace/videos/ai-hype/fonts"),
             BASE_DIR.parent / "day-31-font-guard" / "reels" / "fonts",
             BASE_DIR.parent / "day-25-k8s-guard" / "reels" / "fonts"]
WEIGHTS = {
    "black": "Pretendard-Black.otf",
    "extrabold": "Pretendard-ExtraBold.otf",
    "bold": "Pretendard-Bold.otf",
    "semibold": "Pretendard-SemiBold.otf",
    "medium": "Pretendard-Medium.otf",
}

SAFE_TOP, SAFE_BOTTOM, SAFE_RIGHT_X = 390, 1220, 860

# 실측값 (work/corpus-report.json · work/crosscheck.json, 2026-12-26 KST)
IDPS = 41
DOCS, UNIQUE_DOCS, KEYS, KEYS_RSA, KEYS_EC, KEYS_OKP, X5C = 41, 40, 184, 143, 38, 3, 71
V_HOLD, V_WARN, V_PASS = 31, 8, 2
PKCE_MISSING, IMPLICIT_RT, ISS_PARAM, IDT_HS = 14, 27, 31, 8
X5C_EXPIRED, RSA1024_URLS, KID_DUP, DUP_MAT = 3, 2, 1, 3
PYJWT_CASES, PYJWT_AGREE, HDR_CASES, HDR_AGREE, TAMPER = 1764, 1764, 1758, 1758, 6
PYJWK_ACCEPT, PYJWK_REJECT, PYJWK_MISMATCH = 179, 5, 0
BEFORE_SCORE, AFTER_SCORE, BEFORE_BLOCK, BEFORE_WARN, BEFORE_NOTE = 0, 100, 27, 28, 10
AFTER_NOTE, RESOLVED, RULES_BEFORE = 4, 63, 64
AUTO_DISC, AUTO_JWKS = 15, 3
RULES, R_BLOCK, R_WARN, R_NOTE, R_HOLD = 180, 73, 73, 25, 9
TOOLS, TESTS = 24, 339

_font_cache: dict[tuple[int, str], ImageFont.FreeTypeFont] = {}


def font(size: int, weight: str = "bold") -> ImageFont.FreeTypeFont:
    key = (size, weight)
    if key not in _font_cache:
        path = None
        for folder in FONT_DIRS:
            candidate = folder / WEIGHTS.get(weight, WEIGHTS["bold"])
            if candidate.exists():
                path = candidate
                break
        if path is None:
            path = Path("/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf")
        _font_cache[key] = ImageFont.truetype(str(path), size)
    return _font_cache[key]


def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def ease_out(t: float) -> float:
    return 1 - (1 - clamp(t)) ** 3


def fade(t: float, start: float, dur: float = 0.26) -> float:
    return ease_out((t - start) / dur)


def guard(x: float, y: float, size: int, width: float) -> None:
    if y < SAFE_TOP or y + size > SAFE_BOTTOM:
        raise ValueError(f"Safe Zone 밖: y={y} size={size}")
    if y > 900 and x + width > SAFE_RIGHT_X:
        raise ValueError(f"우측 버튼 영역 침범: x={x} + {width}")


def text_layer(s: str, size: int, weight: str, fill) -> Image.Image:
    f = font(size, weight)
    total = f.getlength(s)
    asc, desc = f.getmetrics()
    img = Image.new("RGBA", (int(math.ceil(total)) + 10, asc + desc + 10), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.text((5, 5), s, font=f, fill=tuple(fill) + (255,))
    bbox = img.getbbox()
    return img.crop(bbox) if bbox else img


def paste_text(img, s, x, y, size, weight="semibold", fill=MUTED, alpha=1.0):
    layer = text_layer(s, size, weight, fill)
    guard(x, y, size, layer.width)
    if alpha < 1.0:
        layer.putalpha(layer.getchannel("A").point(lambda v: int(v * alpha)))
    img.alpha_composite(layer, (int(x), int(y)))
    return layer.width


def text_width(s: str, size: int, weight: str = "bold") -> int:
    return int(font(size, weight).getlength(s))


def fit_size(s: str, weight: str, max_width: float, start: int = 26, floor: int = 15) -> int:
    size = start
    while size > floor and text_width(s, size, weight) > max_width:
        size -= 1
    return size


def rounded(img, box, fill, radius=26, width=2, alpha=255, outline=EDGE):
    layer = Image.new("RGBA", (max(1, box[2] - box[0]), max(1, box[3] - box[1])), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle((0, 0, layer.width - 1, layer.height - 1), radius=radius,
                        fill=tuple(fill) + (alpha,),
                        outline=tuple(outline) + (alpha,) if width else None, width=width)
    img.alpha_composite(layer, (box[0], box[1]))


def bar(img, x, y, width, height, pct, color, alpha=1.0, track=(28, 36, 47)):
    rounded(img, (x, y, x + width, y + height), track, radius=height // 2, width=0,
            alpha=int(200 * alpha))
    pct = clamp(pct)
    if pct > 0:
        rounded(img, (x, y, x + max(height, int(width * pct)), y + height), color,
                radius=height // 2, width=0, alpha=int(255 * alpha))


def gradient() -> Image.Image:
    img = Image.new("RGB", (W, H), INK)
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / H
        shade = int(9 + 17 * (1 - abs(t - 0.45) * 2))
        d.line((0, y, W, y), fill=(shade - 2, shade + 4, shade + 4))
    glow = Image.new("RGB", (W, H), (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((60, 520, 1000, 1380), fill=(12, 26, 32))
    gd.ellipse((240, 700, 760, 1180), fill=(8, 20, 24))
    glow = glow.filter(ImageFilter.GaussianBlur(190))
    return Image.blend(img, Image.blend(img, glow, 0.6), 0.5)


BASE = gradient().convert("RGBA")


def dust(img, seed: int = 39) -> Image.Image:
    rnd = random.Random(seed)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(110):
        x, y = rnd.randrange(0, W), rnd.randrange(0, H)
        r = rnd.choice((1, 1, 2))
        a = rnd.randrange(8, 26)
        d.ellipse((x, y, x + r, y + r), fill=(214, 232, 236, a))
    return Image.alpha_composite(img, layer)


def brand(img, day: str = "Day 40") -> None:
    w = paste_text(img, "1일 1스킬", 72, 398, 26, "extrabold", GREEN)
    paste_text(img, day, 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "oidc-guard · 믿기 전에 읽는다"):
    def draw(img) -> None:
        rounded(img, (66, 1144, 852, 1198), (17, 23, 31), radius=27, width=0, alpha=235)
        paste_text(img, text, 90, 1158, 22, "semibold", (112, 126, 142))
    return draw


def badge(img, x, y, text, color, fill=None, size=24):
    width = int(font(size, "bold").getlength(text)) + 44
    rounded(img, (x, y, x + width, y + size + 26), fill or (22, 28, 38),
            radius=(size + 26) // 2, width=2, alpha=245, outline=tuple(color))
    paste_text(img, text, x + 22, y + 12, size, "bold", color)
    return width


# ------------------------------------------------------------------ 장면들
def scene_hook(u: float = 1.0) -> Image.Image:
    """첫 프레임부터 결론과 0→100 결과가 같이 보인다. 루프는 이 프레임 그대로."""
    img = dust(BASE.copy(), seed=40)
    brand(img)
    paste_text(img, '"토큰 읽었으면 됐지?"', 72, 446, 36, "bold", MUTED)
    paste_text(img, "읽는 건 검증이 아니다", 68, 490, 54, "black", FG)
    paste_text(img, "decoded ≠ verified — 손대지 않은 JWT 는 아무것도 증명하지 않는다", 72, 572, 22, "bold", RED)
    rounded(img, (72, 636, 944, 880), (15, 21, 30), radius=26, width=2, alpha=240, outline=EDGE)
    paste_text(img, "판정", 96, 652, 24, "bold", MUTED)
    paste_text(img, "0", 96, 686, 72, "black", RED)
    paste_text(img, "100", 632, 686, 72, "black", GREEN)
    arrow_x = 96 + text_width("0", 72, "black") + 26
    d = ImageDraw.Draw(img)
    d.line((arrow_x, 726, 596, 726), fill=MUTED + (220,), width=6)
    d.polygon([(608, 726), (586, 712), (586, 740)], fill=MUTED + (220,))
    bar(img, 96, 780, 760, 26, 1.0, GREEN)
    paste_text(img, f"before 0/100 보류 → after 100/100 통과 · 해결 {RESOLVED}종", 96, 826, 23, "semibold", FG)
    badge(img, 72, 906, "네트워크 없음 · 원본 불변", CYAN)
    paste_text(img, f"규칙 {RULES}종 · 공개 IdP {IDPS}곳 실측", 72, 972, 24, "semibold", MUTED)
    paste_text(img, "PyJWT 1,764건 판정 일치 · 키 184개 대조 0", 72, 1012, 23, "bold", FG)
    footer()(img)
    return img


def scene_principle(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=41)
    brand(img)
    paste_text(img, "OIDC 는 세 가지가", 72, 438, 33, "black", FG, alpha=fade(u, 0))
    paste_text(img, "서로를 가리킨다", 72, 478, 42, "black", GREEN, alpha=fade(u, 0.08))
    paste_text(img, "문서 하나·키 하나·토큰 하나가 같은 발급자를 말하는가", 72, 538, 20, "semibold", MUTED, alpha=fade(u, 0.14))
    rows = [
        ("#1 discovery", "issuer=조회 URL · PKCE S256 · implicit 금지 · none/HS 서명 금지", AMBER),
        ("#2 JWKS", "kid·kty·alg·use·비트·곡선 · 공개 JWKS 에 개인키·oct 금지", CYAN),
        ("#3 JWT", "alg none · jku/x5u/jwk · exp/nbf/iat · aud/azp/nonce", GREEN),
    ]
    for index, (label, fact, color) in enumerate(rows):
        top = 578 + index * 74
        a = fade(u, 0.2 + index * 0.1)
        rounded(img, (72, top, 944, top + 64), (18, 25, 34), radius=18, width=2,
                alpha=int(235 * a), outline=tuple(color))
        paste_text(img, label, 92, top + 18, 21, "extrabold", color, alpha=a)
        size = fit_size(fact, "semibold", 944 - 232 - 20, start=20)
        paste_text(img, fact, 228, top + 20, size, "semibold", FG, alpha=a)
    a3 = fade(u, 0.52)
    paste_text(img, "기준은 토큰 밖에서 온다", 72, 818, 28, "bold", FG, alpha=a3)
    paste_text(img, "기대 issuer·audience 를 토큰의 iss 로 정하지 않는다", 72, 858, 21, "semibold", CYAN, alpha=a3)
    a4 = fade(u, 0.66)
    rounded(img, (72, 900, 852, 1030), (18, 26, 34), radius=20, width=2, alpha=int(230 * a4))
    paste_text(img, "alg: none · jku · kid ../ · hs256+비대칭 JWKS · exp 없음", 96, 916, 20, "semibold", FG, alpha=a4)
    paste_text(img, "확인하지 못한 토큰은 통과가 아니라 '확인(hold)' — 서명을", 96, 954, 20, "semibold", FG, alpha=a4)
    paste_text(img, "못 하면 수락하지 않는다 (no-key · multiple · hmac 무비밀)", 96, 990, 20, "semibold", AMBER, alpha=a4)
    footer()(img)
    return img


def scene_measure(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=42)
    brand(img)
    paste_text(img, f"공개 IdP {IDPS}곳을 읽었다", 72, 442, 38, "black", FG, alpha=fade(u, 0))
    paste_text(img, "2026-12-26 · discovery + JWKS · 원문은 저장소에 안 넣음", 72, 498, 19, "semibold", MUTED, alpha=fade(u, 0.08))
    rows = [
        (f"{IDPS}곳", f"문서 {DOCS} (고유 {UNIQUE_DOCS}) · JWKS {DOCS} · 키 {KEYS} (RSA {KEYS_RSA}·EC {KEYS_EC}·OKP {KEYS_OKP}) · x5c {X5C}", GREEN),
        ("판정", f"보류 {V_HOLD} · 주의 {V_WARN} · 통과 {V_PASS} (mcp.linear.app · auth.openai.com)", AMBER),
        ("문서", f"PKCE 선언 없음 {PKCE_MISSING} · implicit {IMPLICIT_RT} · iss 파라미터 없음 {ISS_PARAM} · HS ID토큰 {IDT_HS}", RED),
        ("JWKS", f"x5c 만료 {X5C_EXPIRED} · 1024비트 RSA {RSA1024_URLS} · 같은 kid {KID_DUP} · 같은 재료 {DUP_MAT}", CYAN),
        ("대조", f"PyJWT 2.15.1 판정 {PYJWT_AGREE:,}/{PYJWT_CASES:,} · 헤더 {HDR_AGREE:,}/{HDR_CASES:,} · 변조 {TAMPER}/{TAMPER}", BLUE),
    ]
    for index, (label, value, color) in enumerate(rows):
        top = 548 + index * 56
        a = fade(u, 0.12 + index * 0.06)
        paste_text(img, label, 72, top + 6, 20, "semibold", MUTED, alpha=a)
        size = fit_size(value, "bold", 944 - 150, start=20)
        paste_text(img, value, 168, top, size, "bold", color, alpha=a)
    a2 = fade(u, 0.45)
    rounded(img, (72, 846, 852, 1084), CARD, radius=22, width=2, alpha=int(235 * a2))
    paste_text(img, "독립 대조 — PyJWT 2.15.1 · PyJWK · cryptography", 96, 860, 20, "semibold", MUTED, alpha=a2)
    paste_text(img, f"토큰 판정 {PYJWT_AGREE:,}/{PYJWT_CASES:,} 일치 · 불일치 0", 96, 892, 23, "extrabold", FG, alpha=a2)
    paste_text(img, f"JWKS 키 {KEYS} 중 PyJWK 수락 {PYJWK_ACCEPT} · enc {PYJWK_REJECT} · 필드 불일치 {PYJWK_MISMATCH}", 96, 930, 20,
               "semibold", CYAN, alpha=a2)
    paste_text(img, f"x5c 인증서 {X5C}개 파싱 · 만료 {X5C_EXPIRED} · 1바이트 변조 {TAMPER}/{TAMPER} 거부", 96, 964, 20,
               "semibold", AMBER, alpha=a2)
    paste_text(img, "네트워크 없음 — 받아 온 텍스트만 읽는다", 96, 1000, 21, "bold", FG, alpha=a2)
    footer()(img)
    return img


def scene_danger(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=43)
    brand(img)
    paste_text(img, "뚫리는 네 가지", 72, 428, 42, "black", FG, alpha=fade(u, 0))
    cards = [
        ("alg: none", "hdr-alg-none · 막음", "서명 없는 토큰은 누구나 위조", RED),
        ("jku: https://…", "hdr-jku-present · 막음", "토큰이 고른 URL 에서 키를 가져온다", CYAN),
        ('JWKS 에 "d": …', "jwks-private-material · 막음", "공개 JWKS 에 개인키를 실었다", AMBER),
        ("HS256 + JWKS 는 RSA", "hdr-alg-hs-with-asymmetric-jwks · 막음", "공개키를 비밀로 읽으면 누구나 서명", BLUE),
    ]
    for index, (code, fact, result, color) in enumerate(cards):
        top = 490 + index * 118
        a = fade(u, 0.08 + index * 0.1)
        rounded(img, (72, top, 850, top + 108), (28, 18, 20), radius=20, width=2,
                alpha=int(240 * a), outline=color)
        paste_text(img, code, 96, top + 8, 25, "bold", FG, alpha=a)
        paste_text(img, fact, 96, top + 44, 20, "semibold", MUTED, alpha=a)
        size = fit_size(result, "extrabold", 850 - 120, start=25)
        paste_text(img, result, 96, top + 74, size, "extrabold", color, alpha=a)
    a3 = fade(u, 0.62)
    paste_text(img, f"규칙 {RULES}종 · 막음 {R_BLOCK} · 주의 {R_WARN} · 참고 {R_NOTE} · 확인 {R_HOLD}", 72, 1066, 24, "bold", CYAN, alpha=a3)
    footer()(img)
    return img


def scene_fix(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=44)
    brand(img)
    paste_text(img, "고친 뒤 다시 잰다", 72, 442, 42, "black", FG, alpha=fade(u, 0))
    a = fade(u, 0.08)
    rounded(img, (72, 508, 470, 672), (28, 18, 18), radius=22, width=2, alpha=int(240 * a),
            outline=RED)
    paste_text(img, "before", 96, 526, 23, "bold", RED, alpha=a)
    paste_text(img, f"{BEFORE_SCORE}/100", 96, 558, 46, "black", FG, alpha=a)
    paste_text(img, f"막음 {BEFORE_BLOCK} · 주의 {BEFORE_WARN} · 보류", 96, 620, 22, "bold", RED, alpha=a)
    rounded(img, (546, 508, 944, 672), (16, 30, 24), radius=22, width=2, alpha=int(240 * a),
            outline=GREEN)
    paste_text(img, "after", 570, 526, 23, "bold", GREEN, alpha=a)
    paste_text(img, f"{AFTER_SCORE}/100", 570, 558, 46, "black", FG, alpha=a)
    paste_text(img, "막음 0 · 주의 0 · 통과", 570, 620, 22, "bold", GREEN, alpha=a)
    d = ImageDraw.Draw(img)
    d.line((486, 590, 528, 590), fill=MUTED + (int(220 * a),), width=6)
    d.polygon([(534, 590), (516, 578), (516, 602)], fill=MUTED + (int(220 * a),))
    a2 = fade(u, 0.24)
    bar(img, 72, 712, 776, 24, AFTER_SCORE / 100, GREEN, alpha=a2)
    paste_text(img, "해결", 72, 758, 26, "semibold", MUTED, alpha=a2)
    paste_text(img, f"{RESOLVED}종", 168, 750, 34, "black", GREEN, alpha=a2)
    paste_text(img, f"지적 {RULES_BEFORE}종 → 참고 {AFTER_NOTE}건 (막음·주의 0)", 276, 758, 21, "semibold", FG, alpha=a2)
    a3 = fade(u, 0.4)
    rounded(img, (72, 826, 852, 990), CARD, radius=22, width=2, alpha=int(235 * a3))
    paste_text(img, "새 파일 한 장 · 원본 불변 · 다시 읽어 채점", 96, 842, 23, "bold", FG, alpha=a3)
    paste_text(img, f"자동 수정 discovery {AUTO_DISC}종 · JWKS {AUTO_JWKS}종 (개인키·oct·alg)", 96, 882, 20, "semibold", GREEN, alpha=a3)
    paste_text(img, "S256 지원 확인 · 키 교체 · 토큰 재발급은 사람이 정한다", 96, 918, 20, "semibold", MUTED, alpha=a3)
    paste_text(img, "토큰은 서명을 다시 만들 수 없어 고치지 않는다", 96, 952, 20, "semibold", CYAN, alpha=a3)
    a4 = fade(u, 0.6)
    paste_text(img, "원본 덮어쓰기 거부 · 새 파일만", 72, 1016, 25, "bold", BLUE, alpha=a4)
    footer("oidc-guard · 새 파일 · 다시 읽어 채점")(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=45)
    brand(img)
    paste_text(img, "판정하지 않는 것", 72, 436, 40, "black", FG, alpha=fade(u, 0))
    lines = [
        "네트워크 — discovery·JWKS 를 직접 받아 오지 않는다",
        "IdP 로그인 · 실제 인가 코드 흐름",
        "JWE 복호화 · 발급자 서버 설정 · 키 회전 상태",
        "단어장에 없다고 강한 비밀이 아니다",
    ]
    for index, text in enumerate(lines):
        paste_text(img, "· " + text, 72, 496 + index * 50, 22, "semibold", MUTED,
                   alpha=fade(u, 0.05 + index * 0.06))
    a = fade(u, 0.3)
    rounded(img, (72, 716, 852, 940), CARD, radius=22, width=2, alpha=int(240 * a))
    paste_text(img, f"규칙 {RULES} · 툴 {TOOLS} · 테스트 {TESTS}", 96, 734, 34, "black", FG, alpha=a)
    paste_text(img, "decoded ≠ verified · 클레임 판정은 PyJWT 와 같은 규칙", 96, 788, 20,
               "semibold", GREEN, alpha=a)
    paste_text(img, "검증 계획: discovery → JWKS → 서명 → 경계 시각 → PKCE", 96, 824, 20, "semibold", CYAN, alpha=a)
    paste_text(img, "모르는 것은 통과로 바꾸지 않는다 (확인 · 보류)", 96, 860, 21, "semibold", AMBER, alpha=a)
    paste_text(img, "확인하지 못한 토큰은 수락하지 않는다", 96, 898, 21, "bold", FG, alpha=a)
    footer()(img)
    return img


def scene_loop(u: float) -> Image.Image:
    return scene_hook(1.0)


SCENES = [
    (0.0, 1.6, lambda u: scene_hook(1.0)),
    (1.6, 5.6, scene_principle),
    (5.6, 9.6, scene_measure),
    (9.6, 13.6, scene_danger),
    (13.6, 16.4, scene_fix),
    (16.4, 18.2, scene_limits),
    (18.2, DUR + 0.01, scene_loop),
]


def scene_at(t: float):
    for start, end, fn in SCENES:
        if start <= t < end:
            return fn, start, end
    return SCENES[-1][2], SCENES[-1][0], SCENES[-1][1]


def render(t: float) -> Image.Image:
    fn, start, end = scene_at(t)
    img = fn(min(1.0, (t - start) / max(0.001, end - start)))
    return img.convert("RGBA")


def build_poster() -> Image.Image:
    img = BASE.copy()
    brand(img)
    paste_text(img, "토큰 읽었으면 됐지?", 72, 438, 26, "semibold", CYAN)
    paste_text(img, "읽는 건", 66, 478, 54, "black", FG)
    paste_text(img, "검증이 아니다", 66, 540, 56, "black", GREEN)
    paste_text(img, "decoded ≠ verified · alg none · jku · JWKS 개인키", 72, 632, 21, "bold", RED)
    rounded(img, (72, 676, 852, 792), CARD, radius=22, width=2, alpha=235)
    paste_text(img, f"before 0 → after 100 · 해결 {RESOLVED} · 규칙 {RULES}종", 96, 692, 24, "bold", FG)
    paste_text(img, f"공개 IdP {IDPS}곳: 보류 {V_HOLD} · 주의 {V_WARN} · 통과 {V_PASS} · 키 {KEYS}", 96, 730, 20, "semibold", GREEN)
    paste_text(img, f"PyJWT {PYJWT_AGREE:,}/{PYJWT_CASES:,} 일치 · 툴 {TOOLS} · 테스트 {TESTS} · Day 40", 96, 756, 18, "semibold", DIM)
    bar(img, 72, 856, 700, 20, 1.0, GREEN)
    paste_text(img, "모르는 것은 통과로 바꾸지 않는다 (확인 · 보류)", 72, 890, 21, "bold", CYAN)
    return img.convert("RGB")


def find_ffmpeg() -> str:
    for candidate in ("ffmpeg", str(Path.home() / ".local/bin/ffmpeg"),
                      "/workspace/.local/bin/ffmpeg-static"):
        found = shutil.which(candidate) if "/" not in candidate else candidate
        if found and Path(found).exists():
            return found
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # pragma: no cover
        raise SystemExit(f"ffmpeg을 찾을 수 없습니다: {exc}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--frame", type=float, default=None)
    parser.add_argument("--poster", action="store_true")
    parser.add_argument("--out", default=str(HERE.parent / "reels-day40.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day40-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day40-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/tmp/d40/frames")
    if frames.exists():
        shutil.rmtree(frames)
    frames.mkdir(parents=True)
    total = int(round(DUR * FPS))
    for index in range(total):
        render(index / FPS).save(frames / f"{index:05d}.png")
    audio = Path(args.audio)
    if not audio.exists():
        raise SystemExit("오디오가 없습니다 — reels/build_audio.py 를 먼저 실행하세요")
    ffmpeg = find_ffmpeg()
    subprocess.run([
        ffmpeg, "-y", "-loglevel", "error",
        "-framerate", str(FPS), "-i", str(frames / "%05d.png"),
        "-i", str(audio),
        "-c:v", "libx264", "-profile:v", "high", "-preset", "medium", "-crf", "19",
        "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-shortest", "-movflags", "+faststart", str(args.out),
    ], check=True)
    print(args.out)
    if not args.keep_frames:
        shutil.rmtree(frames, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
