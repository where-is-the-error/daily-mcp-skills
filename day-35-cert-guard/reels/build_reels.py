#!/usr/bin/env python3
"""Day 35 릴스 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                # 프레임 → reels-day35.mp4
    python3 reels/build_reels.py --frame 3.2    # 한 프레임 미리보기
    python3 reels/build_reels.py --poster       # 커버 이미지

0.0 ~ 1.6   훅     "만료일만 보면 된다"? / 브라우저는 사슬을 본다 + 판정 0 → 100 (첫 프레임부터)
1.6 ~ 5.6   원리   리프 → 중간 CA → 루트(저장소) — 서명·SAN·유효기간·EKU·pathLen
5.6 ~ 9.6   실측   실제 60개 사이트 통과 54 · 주의 6 · 보류 0 · 신뢰 60/60 · cryptography 대조 불일치 0
9.6 ~ 13.6  위험   순서(중간 먼저) · 개인키 동봉 · 398일 초과
13.6 ~ 16.4 고치기 before 34/100 → after 100/100 · 해결 5개 · 지문 보존 O
16.4 ~ 18.2 한계   판정하지 않는 것 · 규칙 120 · 툴 20 · 테스트 271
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
FONT_DIRS = [HERE / "fonts", BASE_DIR.parent / "day-31-font-guard" / "reels" / "fonts",
             BASE_DIR.parent / "day-25-k8s-guard" / "reels" / "fonts"]
WEIGHTS = {
    "black": "Pretendard-Black.otf",
    "extrabold": "Pretendard-ExtraBold.otf",
    "bold": "Pretendard-Bold.otf",
    "semibold": "Pretendard-SemiBold.otf",
    "medium": "Pretendard-Medium.otf",
}

SAFE_TOP, SAFE_BOTTOM, SAFE_RIGHT_X = 390, 1220, 860

# 실측값 (work/corpus-report.json · work/crosscheck.json, 2026-12-21)
REAL_SITES, REAL_PASS, REAL_WARN, REAL_HOLD = 60, 54, 6, 0
HOSTS_OK, CERTS_TOTAL = 68, 201
BADSSL_OK, BADSSL_HOLD = 8, 6
MEDIAN_MS = "73ms"
ROOT_CERTS, ROOT_CHECKS = 118, "1,888"
LIVE_CHECKS, LIVE_SIG = "3,298", "141/141"
OPENSSL_MATCH, TRUST_MATCH = "65/65", "65/65"
BEFORE_SCORE, AFTER_SCORE, RESOLVED = 34, 100, 5
RULES, TOOLS, TESTS = 120, 20, 271

_font_cache: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def font(size: int, weight: str = "bold") -> ImageFont.FreeTypeFont:
    key = (weight, size)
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
        d.line((0, y, W, y), fill=(shade - 2, shade + 1, shade + 6))
    glow = Image.new("RGB", (W, H), (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((60, 520, 1000, 1380), fill=(12, 22, 34))
    gd.ellipse((240, 700, 760, 1180), fill=(6, 18, 26))
    glow = glow.filter(ImageFilter.GaussianBlur(190))
    return Image.blend(img, Image.blend(img, glow, 0.6), 0.5)


BASE = gradient().convert("RGBA")


def dust(img, seed: int = 35) -> Image.Image:
    rnd = random.Random(seed)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(110):
        x, y = rnd.randrange(0, W), rnd.randrange(0, H)
        r = rnd.choice((1, 1, 2))
        a = rnd.randrange(8, 26)
        d.ellipse((x, y, x + r, y + r), fill=(210, 230, 240, a))
    return Image.alpha_composite(img, layer)


def brand(img, day: str = "Day 35") -> None:
    w = paste_text(img, "1일 1스킬", 72, 398, 26, "extrabold", GREEN)
    paste_text(img, day, 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "cert-guard · 붙이기 전에 받아들이는지 잰다"):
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
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, '"만료일만 보면 된다"?', 72, 446, 38, "bold", MUTED)
    paste_text(img, "브라우저는 사슬을 본다", 70, 492, 62, "black", FG)
    paste_text(img, "순서·루트·SAN 하나만 틀려도 거부", 72, 580, 30, "bold", RED)
    rounded(img, (72, 646, 944, 890), (15, 21, 30), radius=26, width=2, alpha=240, outline=EDGE)
    paste_text(img, "판정", 96, 662, 24, "bold", MUTED)
    paste_text(img, "0", 96, 696, 72, "black", RED)
    paste_text(img, "100", 632, 696, 72, "black", GREEN)
    arrow_x = 96 + text_width("0", 72, "black") + 26
    d = ImageDraw.Draw(img)
    d.line((arrow_x, 736, 596, 736), fill=MUTED + (220,), width=6)
    d.polygon([(608, 736), (586, 722), (586, 750)], fill=MUTED + (220,))
    bar(img, 96, 790, 760, 26, 1.0, GREEN)
    paste_text(img, "before 34/100 보류 → after 100/100 통과 · 해결 5개", 96, 836, 24,
               "semibold", FG)
    badge(img, 72, 912, "고친 체인은 스스로 다시 잰다", CYAN)
    paste_text(img, "규칙 120종 · 실제 60개 사이트 실측", 72, 976, 26, "semibold", MUTED)
    paste_text(img, "certifi 루트 118 · 대조 불일치 0", 72, 1020, 24, "bold", FG)
    footer()(img)
    return img


def scene_principle(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "브라우저는 자물쇠가 아니라", 72, 438, 38, "black", FG, alpha=fade(u, 0))
    paste_text(img, "사슬을 본다", 72, 484, 44, "black", GREEN, alpha=fade(u, 0.08))
    paste_text(img, "리프 → 중간 CA → 루트(저장소) 를 한 칸씩 확인", 72, 546, 23, "semibold",
               MUTED, alpha=fade(u, 0.14))
    rows = [
        ("#1 리프", "SAN 이 호스트를 덮나 · 398일 · EKU serverAuth", GREEN),
        ("#2 중간 CA", "발급자 서명 · AKI=SKI · pathLenConstraint", CYAN),
        ("루트", "certifi 118개 신뢰 저장소 안에 있나", AMBER),
    ]
    for index, (label, fact, color) in enumerate(rows):
        top = 588 + index * 78
        a = fade(u, 0.2 + index * 0.1)
        rounded(img, (72, top, 852, top + 68), (18, 25, 34), radius=18, width=2,
                alpha=int(235 * a), outline=tuple(color))
        paste_text(img, label, 94, top + 18, 24, "extrabold", color, alpha=a)
        paste_text(img, fact, 246, top + 20, 22, "semibold", FG, alpha=a)
    a3 = fade(u, 0.52)
    paste_text(img, "서명을 직접 검증한다", 72, 834, 28, "bold", FG, alpha=a3)
    paste_text(img, "RSA PKCS#1·PSS · ECDSA P-256/384/521 — 라이브러리 없이", 72, 874, 23,
               "semibold", CYAN, alpha=a3)
    a4 = fade(u, 0.66)
    rounded(img, (72, 918, 852, 1014), (18, 26, 34), radius=20, width=2, alpha=int(230 * a4))
    paste_text(img, "만료일은 한 조각일 뿐 — SAN·체인·EKU·키·398일을 같이 잰다", 96, 932, 21,
               "semibold", FG, alpha=a4)
    paste_text(img, "모르는 것은 통과로 바꾸지 않는다 (보류 또는 미검증 표시)", 96, 968, 21,
               "semibold", AMBER, alpha=a4)
    footer()(img)
    return img


def scene_measure(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, f"실제 인터넷 {REAL_SITES}개 사이트", 72, 442, 42, "black", FG, alpha=fade(u, 0))
    paste_text(img, "2026-12-21 · certifi 루트 118개 기준 · 인증서는 저장소에 안 넣음",
               72, 498, 21, "semibold", MUTED, alpha=fade(u, 0.08))
    rows = [
        ("실사이트", f"통과 {REAL_PASS} · 주의 {REAL_WARN} · 보류 {REAL_HOLD} · 신뢰 {REAL_SITES}/{REAL_SITES}", GREEN),
        ("수집", f"호스트 {HOSTS_OK} · 인증서 {CERTS_TOTAL}개 · 중앙 {MEDIAN_MS}", BLUE),
        ("badssl", f"일부러 틀린 {BADSSL_OK}개 중 {BADSSL_HOLD}개 보류 · 정상 2개 통과", AMBER),
        ("대조", f"필드 {LIVE_CHECKS}+{ROOT_CHECKS} 불일치 0 · 서명 {LIVE_SIG}", CYAN),
    ]
    for index, (label, value, color) in enumerate(rows):
        top = 548 + index * 66
        a = fade(u, 0.12 + index * 0.06)
        paste_text(img, label, 72, top + 6, 25, "semibold", MUTED, alpha=a)
        paste_text(img, value, 232, top, 27, "bold", color, alpha=a)
    a2 = fade(u, 0.45)
    rounded(img, (72, 824, 852, 1088), CARD, radius=22, width=2, alpha=int(235 * a2))
    paste_text(img, "독립 구현과 판정 대조", 96, 840, 22, "semibold", MUTED, alpha=a2)
    paste_text(img, f"cryptography 웹PKI {TRUST_MATCH} · openssl verify {OPENSSL_MATCH}", 96, 872, 26,
               "extrabold", FG, alpha=a2)
    paste_text(img, f"루트 {ROOT_CERTS}개 필드 {ROOT_CHECKS} · 자체 서명 118/118 일치", 96, 916, 21,
               "semibold", CYAN, alpha=a2)
    paste_text(img, "주의 6개 중 5개는 30일 안에 만료 · 1개는 SAN 100개 초과", 96, 950, 21,
               "semibold", AMBER, alpha=a2)
    paste_text(img, "실사이트 보류 0 · 잡은 것은 전부 진짜 문제", 96, 996, 25, "bold", GREEN, alpha=a2)
    footer()(img)
    return img


def scene_danger(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "거부당하는 세 가지", 72, 428, 42, "black", FG, alpha=fade(u, 0))
    cards = [
        ("중간 CA 가 먼저 온 번들", "chain-leaf-not-first · 막음", "첫 블록을 리프로 기대한다", RED),
        ("PRIVATE KEY 가 같이 들어 있다", "private-key-in-bundle · 막음", "개인키는 번들에 넣지 않는다", CYAN),
        ("유효기간 500일 인증서", "time-lifetime-over-398 · 막음", "브라우저·Apple 정책 초과", AMBER),
    ]
    for index, (code, fact, result, color) in enumerate(cards):
        top = 498 + index * 136
        a = fade(u, 0.08 + index * 0.12)
        rounded(img, (72, top, 944, top + 128), (28, 18, 20), radius=22, width=2,
                alpha=int(240 * a), outline=color)
        paste_text(img, code, 96, top + 8, 26, "bold", FG, alpha=a)
        paste_text(img, fact, 96, top + 46, 22, "semibold", MUTED, alpha=a)
        paste_text(img, result, 96, top + 84, 27, "extrabold", color, alpha=a)
    a3 = fade(u, 0.6)
    paste_text(img, "규칙 120종 · 막음 44 · 주의 44 · 참고 32", 72, 1046, 26, "bold", CYAN, alpha=a3)
    footer()(img)
    return img


def scene_fix(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "고친 뒤 다시 잰다", 72, 442, 42, "black", FG, alpha=fade(u, 0))
    a = fade(u, 0.08)
    rounded(img, (72, 508, 470, 672), (28, 18, 18), radius=22, width=2, alpha=int(240 * a),
            outline=RED)
    paste_text(img, "before", 96, 526, 23, "bold", RED, alpha=a)
    paste_text(img, f"{BEFORE_SCORE}/100", 96, 558, 46, "black", FG, alpha=a)
    paste_text(img, "막음 2 · 보류", 96, 620, 24, "bold", RED, alpha=a)
    rounded(img, (546, 508, 944, 672), (16, 30, 24), radius=22, width=2, alpha=int(240 * a),
            outline=GREEN)
    paste_text(img, "after", 570, 526, 23, "bold", GREEN, alpha=a)
    paste_text(img, f"{AFTER_SCORE}/100", 570, 558, 46, "black", FG, alpha=a)
    paste_text(img, "막음 0 · 통과", 570, 620, 24, "bold", GREEN, alpha=a)
    d = ImageDraw.Draw(img)
    d.line((486, 590, 528, 590), fill=MUTED + (int(220 * a),), width=6)
    d.polygon([(534, 590), (516, 578), (516, 602)], fill=MUTED + (int(220 * a),))
    a2 = fade(u, 0.24)
    bar(img, 72, 712, 776, 24, AFTER_SCORE / 100, GREEN, alpha=a2)
    paste_text(img, "해결", 72, 758, 26, "semibold", MUTED, alpha=a2)
    paste_text(img, f"{RESOLVED}개", 168, 750, 34, "black", GREEN, alpha=a2)
    paste_text(img, "리프 우선 · 루트 제외 · 중복·개인키 제거", 252, 760, 22, "semibold", FG, alpha=a2)
    a3 = fade(u, 0.4)
    rounded(img, (72, 826, 852, 976), CARD, radius=22, width=2, alpha=int(235 * a3))
    paste_text(img, "고친 것은 새 파일에 · 원본은 그대로", 96, 846, 24, "bold", FG, alpha=a3)
    paste_text(img, "체인 지문 보존 O · 다시 읽어 100/100", 96, 886, 26, "extrabold", GREEN,
               alpha=a3)
    paste_text(img, "인증서 값(SAN·키·유효기간)은 안 바꿈", 96, 932, 22, "semibold", MUTED,
               alpha=a3)
    a4 = fade(u, 0.6)
    paste_text(img, "fix 는 보낼 체인만 다시 쓴다", 72, 1006, 26, "bold", BLUE, alpha=a4)
    footer("cert-guard fix · 새 파일에 체인 · 스스로 재기")(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "판정하지 않는 것", 72, 436, 40, "black", FG, alpha=fade(u, 0))
    lines = [
        "폐기(OCSP/CRL) 상태 · 서버의 TLS 설정",
        "Ed25519·DSA 서명 검증 (직접 확인하라고 표시)",
        "와일드카드 공개 접미사(PSL) 정밀 규칙",
        "브라우저·기기별 정책 차이와 실제 표시",
    ]
    for index, text in enumerate(lines):
        paste_text(img, "· " + text, 72, 500 + index * 54, 25, "semibold", MUTED,
                   alpha=fade(u, 0.05 + index * 0.06))
    a = fade(u, 0.3)
    rounded(img, (72, 742, 852, 946), CARD, radius=22, width=2, alpha=int(240 * a))
    paste_text(img, f"규칙 {RULES} · 툴 {TOOLS} · 테스트 {TESTS}", 96, 762, 36, "black", FG,
               alpha=a)
    paste_text(img, "ASN.1 DER·X.509·확장·서명 직접 구현 (의존성 mcp)", 96, 816, 21,
               "semibold", GREEN, alpha=a)
    paste_text(img, f"대조 불일치 0: 필드 5,186 · 서명 {LIVE_SIG} · 검증 {OPENSSL_MATCH}", 96, 852, 21,
               "semibold", CYAN, alpha=a)
    paste_text(img, "읽지 못한 것은 통과가 아니다", 96, 892, 24, "bold", AMBER, alpha=a)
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
    paste_text(img, "붙이기 전에,", 72, 438, 26, "semibold", CYAN)
    paste_text(img, "사슬을", 66, 478, 56, "black", GREEN)
    paste_text(img, "재는 도구", 66, 542, 56, "black", FG)
    paste_text(img, "순서 · 루트 · 개인키 · SAN · 398일 → 보낼 체인만 새 파일에", 72, 632, 22, "bold", RED)
    rounded(img, (72, 676, 852, 792), CARD, radius=22, width=2, alpha=235)
    paste_text(img, "before 34 → after 100 · 해결 5 · 지문 보존 O", 96, 692, 24, "bold", FG)
    paste_text(img, "실사이트 60개: 통과 54 · 주의 6 · 보류 0", 96, 730, 20, "semibold", GREEN)
    paste_text(img, f"규칙 {RULES} · 툴 {TOOLS} · 테스트 {TESTS} · Day 35", 96, 756, 18, "semibold", DIM)
    bar(img, 72, 856, 700, 20, 1.0, GREEN)
    paste_text(img, "대조 불일치 0 · 읽지 못하면 보류", 72, 890, 21, "bold", CYAN)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day35.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day35-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day35-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/tmp/d35/frames")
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
