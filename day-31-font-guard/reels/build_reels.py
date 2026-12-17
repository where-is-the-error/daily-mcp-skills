#!/usr/bin/env python3
"""Day 31 릴스 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                # 프레임 → reels-day31.mp4 (오디오는 build_audio.py)
    python3 reels/build_reels.py --frame 1.2    # 한 프레임 미리보기
    python3 reels/build_reels.py --poster       # 커버 이미지

0.0 ~ 1.6   훅     "웹폰트 / 파일만 바꾸면 끝?" + 덮음 0 → 92.3% + 판정 보류
1.6 ~ 5.6   원리   cmap: 글자 → 글리프. '원'은 있고 '0'은 비었고 '₩'은 매핑이 없다
5.6 ~ 9.6   실측   공개 폰트 15개 · 우리 캡션 829자 → 796~820자만 덮는다
9.6 ~ 13.6  위험   fsType 0x0002(웹 임베드 금지) · CSS 500 vs 파일 400(합성 볼드)
13.6 ~ 16.4 고치기 before 0/100 보류 → after 100/100 통과 · 덮음 92.3% → 100%
16.4 ~ 18.2 한계   CFF 윤곽·화면 모양·법적 해석은 판정하지 않는다 (규칙 73 · 툴 18 · 테스트 256)
18.2 ~ 20.5 루프   첫 화면과 같은 문장·같은 막대로 돌아간다

Safe Zone: 상단 20%(y 0~384), 하단 35%(y 1250~1920), 우측 버튼(x 860~1080, y 900~1920)에는
문구를 두지 않는다. 모든 문구는 y 390~1220, y>900 이면 x+폭<=860 — `guard()` 가 강제한다.
"""

from __future__ import annotations

import argparse
import math
import random
import shutil
import subprocess
import sys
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
VIOLET = (168, 148, 255)
CYAN = (112, 222, 232)
CARD = (17, 23, 33)
EDGE = (44, 56, 72)

HERE = Path(__file__).resolve().parent
FONT_DIRS = [HERE / "fonts", HERE.parent.parent / "day-25-k8s-guard" / "reels" / "fonts"]
WEIGHTS = {
    "black": "Pretendard-Black.otf",
    "extrabold": "Pretendard-ExtraBold.otf",
    "bold": "Pretendard-Bold.otf",
    "semibold": "Pretendard-SemiBold.otf",
    "medium": "Pretendard-Medium.otf",
}

SAFE_TOP, SAFE_BOTTOM, SAFE_RIGHT_X = 390, 1220, 860

# 실측값 (work/corpus-report.json · crosscheck.json · render.json · demo.json · 2026-12-17)
FONTS, FAMILIES = 15, 14
CAPTION_CHARS = 829
FONT_ROWS = [
    ("Noto Sans KR", 820),
    ("고운돋움", 817),
    ("나눔고딕", 811),
    ("도현", 809),
    ("검은고딕", 797),
    ("주아", 796),
]
MISSING_CHARS = 3                     # ·, —, ₩
BEFORE_SCORE, AFTER_SCORE = 0, 100
BEFORE_COVER, AFTER_COVER = 92.3, 100.0
CSS_FIXED, REMAINING = 9, 12
SUBSET_FILES, SUBSET_DECLARED = 80, "12,388"
FONTTOOLS_FILES, FONTTOOLS_CHARS = 95, "88,609"
RENDER_CHECKS = "7,272"
EMPTY_GLYPHS = 116
RULES, TOOLS, TESTS = 73, 18, 256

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
            path = Path("/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.otf")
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
    gd.ellipse((240, 700, 760, 1180), fill=(4, 24, 30))
    glow = glow.filter(ImageFilter.GaussianBlur(190))
    return Image.blend(img, Image.blend(img, glow, 0.6), 0.5)


BASE = gradient().convert("RGBA")
DARK = BASE.copy()


def dust(img, seed: int = 31) -> Image.Image:
    rnd = random.Random(seed)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(110):
        x, y = rnd.randrange(0, W), rnd.randrange(0, H)
        r = rnd.choice((1, 1, 2))
        a = rnd.randrange(8, 26)
        d.ellipse((x, y, x + r, y + r), fill=(210, 230, 240, a))
    return Image.alpha_composite(img, layer)


def brand(img, day: str = "Day 31") -> None:
    w = paste_text(img, "1일 1스킬", 72, 398, 26, "extrabold", GREEN)
    paste_text(img, day, 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "font-guard · 올리기 전에 이 글자가 나오는지"):
    def draw(img) -> None:
        rounded(img, (66, 1144, 852, 1198), (17, 23, 31), radius=27, width=0, alpha=235)
        paste_text(img, text, 90, 1158, 22, "semibold", (112, 126, 142))
    return draw


def badge(img, x, y, text, color, fill=None, size=24):
    f = font(size, "bold")
    width = int(f.getlength(text)) + 44
    rounded(img, (x, y, x + width, y + size + 26), fill or (22, 28, 38), radius=(size + 26) // 2,
            width=2, alpha=245, outline=tuple(color))
    paste_text(img, text, x + 22, y + 12, size, "bold", color)
    return width


# ------------------------------------------------------------------ 글리프 판
def glyph_grid(img, x, y, size, cols, cells, gap=10):
    """cells: list of (char, state) — state: 'ok' | 'empty' | 'missing'"""
    for index, (char, state) in enumerate(cells):
        row, col = divmod(index, cols)
        gx = x + col * (size + gap)
        gy = y + row * (size + gap)
        if state == "ok":
            fill, edge, ink = (24, 34, 44), (58, 82, 72), FG
        elif state == "empty":
            fill, edge, ink = (40, 22, 22), RED, RED
        else:
            fill, edge, ink = (34, 24, 20), AMBER, AMBER
        rounded(img, (gx, gy, gx + size, gy + size), fill, radius=12, width=2, alpha=250,
                outline=edge)
        if state == "ok":
            paste_text(img, char, gx + 12, gy + 8, int(size * 0.52), "bold", ink)
        elif state == "empty":
            paste_text(img, char, gx + 12, gy + 8, int(size * 0.52), "bold", (150, 90, 86))
            d = ImageDraw.Draw(img)
            d.line((gx + 16, gy + size // 2, gx + size - 16, gy + size // 2),
                   fill=RED + (255,), width=4)
        else:
            paste_text(img, char, gx + 12, gy + 8, int(size * 0.52), "bold", (150, 120, 70))
            d = ImageDraw.Draw(img)
            d.line((gx + 14, gy + 14, gx + size - 14, gy + size - 14), fill=AMBER + (180,), width=3)
            d.line((gx + size - 14, gy + 14, gx + 14, gy + size - 14), fill=AMBER + (180,), width=3)


def score_ring(img, cx, cy, radius, value, color, label="덮음"):
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.arc((cx - radius, cy - radius, cx + radius, cy + radius), 0, 360,
          fill=(36, 46, 60, 255), width=18)
    d.arc((cx - radius, cy - radius, cx + radius, cy + radius), -90,
          -90 + 360 * clamp(value / 100), fill=tuple(color) + (255,), width=18)
    img.alpha_composite(layer)
    text = f"{value:.1f}%" if value < 100 else "100%"
    w = text_layer(text, 56, "black", FG).width
    paste_text(img, text, cx - w // 2, cy - 36, 56, "black", FG)
    w2 = text_layer(label, 24, "bold", MUTED).width
    paste_text(img, label, cx - w2 // 2, cy + 30, 24, "bold", MUTED)


# --------------------------------------------------------------------- 장면들
def scene_hook(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "웹폰트", 72, 452, 40, "bold", MUTED, alpha=fade(u, 0.0))
    paste_text(img, "파일만 바꾸면 끝?", 70, 496, 62, "black", FG, alpha=fade(u, 0.06))
    paste_text(img, "아니다 — 글자 3개가 없다", 72, 580, 34, "bold", RED, alpha=fade(u, 0.2))
    glyph_grid(img, 72, 640, 96, 5,
               [("원", "empty"), ("가", "ok"), ("0", "empty"), ("1", "ok"), ("₩", "missing")])
    pct = 92.3 * ease_out(u / 0.85)
    bar(img, 72, 810, 700, 22, pct / 100, RED, alpha=fade(u, 0.1))
    paste_text(img, f"덮음 {pct:.1f}%", 72, 846, 30, "bold", FG, alpha=fade(u, 0.1))
    paste_text(img, f"빠짐 {MISSING_CHARS}자 · ·—₩", 300, 852, 26, "semibold", MUTED,
               alpha=fade(u, 0.25))
    badge(img, 72, 906, "판정 보류 · 막음 8", RED)
    paste_text(img, "폰트는 파일 + CSS + 라이선스가 같이 맞아야 한다", 72, 990, 26, "semibold", DIM,
               alpha=fade(u, 0.45))
    footer()(img)
    return img


def scene_principle(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "글자 하나 = 글리프 하나", 72, 446, 44, "black", FG, alpha=fade(u, 0))
    paste_text(img, "cmap 이 '어느 글리프'로 보낼지 정한다", 72, 508, 28, "semibold", MUTED,
               alpha=fade(u, 0.1))
    rows = [
        ("원", "글리프 있음 · 윤곽도 있음", "ok", GREEN, "그려진다"),
        ("0", "글리프는 있는데 윤곽이 비었다", "empty", RED, "빈칸"),
        ("₩", "cmap 에 매핑이 없다", "missing", AMBER, "다른 폰트로"),
    ]
    for index, (char, body, state, color, result) in enumerate(rows):
        top = 600 + index * 150
        a = fade(u, 0.15 + index * 0.12)
        rounded(img, (72, top, 944, top + 122), CARD, radius=22, width=2, alpha=int(238 * a))
        glyph_grid(img, 96, top + 15, 92, 1, [(char, state)])
        paste_text(img, body, 214, top + 22, 28, "bold", FG, alpha=a)
        paste_text(img, result, 214, top + 66, 24, "semibold", color, alpha=a)
    paste_text(img, "cmap 에 있다 ≠ 화면에 나온다", 72, 1080, 30, "extrabold", CYAN, alpha=fade(u, 0.6))
    footer()(img)
    return img


def scene_measure(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "캡션 829자에서 빠진 글자", 72, 446, 42, "black", FG, alpha=fade(u, 0))
    paste_text(img, f"공개 폰트 {FONTS}개에 그대로 넣어 봤다", 72, 502, 26, "semibold", MUTED,
               alpha=fade(u, 0.08))
    worst = 35
    for index, (name, covered) in enumerate(FONT_ROWS):
        top = 570 + index * 78
        a = fade(u, 0.12 + index * 0.06)
        missing = CAPTION_CHARS - covered
        paste_text(img, name, 72, top + 2, 24, "bold", FG, alpha=a)
        color = GREEN if missing <= 12 else (BLUE if missing <= 20 else AMBER)
        bar(img, 320, top + 8, 330, 18, missing / worst, color, alpha=a)
        paste_text(img, f"{missing}자", 668, top, 24, "bold", color, alpha=a)
    a2 = fade(u, 0.55)
    paste_text(img, "빠진 건 대부분 문장부호 · 이모지 · 화살표", 72, 1046, 26, "bold", AMBER,
               alpha=a2)
    paste_text(img, "그 글자만 다른 폰트로 튄다 — 줄이 흔들린다", 72, 1088, 24, "semibold", MUTED,
               alpha=a2)
    footer()(img)
    return img


def scene_risk(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "파일이 멀쩡해도 걸린다", 72, 446, 42, "black", FG, alpha=fade(u, 0))
    a1 = fade(u, 0.05)
    rounded(img, (72, 516, 944, 686), (32, 18, 18), radius=22, width=2, alpha=int(240 * a1),
            outline=RED)
    paste_text(img, "fsType 0x0002", 96, 536, 30, "extrabold", RED, alpha=a1)
    paste_text(img, "설치 가능한 임베드만 — 웹에 올리면 라이선스 위반", 96, 582, 26, "bold", FG,
               alpha=a1)
    paste_text(img, "공개 폰트 15개는 전부 0 — 막는 건 사설·번들 폰트", 96, 628, 23, "semibold",
               MUTED, alpha=a1)
    a2 = fade(u, 0.22)
    rounded(img, (72, 700, 944, 870), (32, 26, 16), radius=22, width=2, alpha=int(240 * a2),
            outline=AMBER)
    paste_text(img, "CSS 500 ↔ 파일 400", 96, 720, 30, "extrabold", AMBER, alpha=a2)
    paste_text(img, "브라우저가 굵기를 합성한다 — 획이 흐려진다", 96, 766, 26, "bold", FG, alpha=a2)
    paste_text(img, "무게·기울기는 선언이 아니라 파일에 있어야 한다", 96, 812, 23, "semibold", MUTED,
               alpha=a2)
    a3 = fade(u, 0.42)
    paste_text(img, "라이선스 문장(name ID 13)이 없는 폰트: 15/15", 72, 906, 26, "bold", CYAN,
               alpha=a3)
    paste_text(img, "조건은 URL 로만 확인해야 한다", 72, 948, 24, "semibold", DIM, alpha=a3)
    paste_text(img, "글자는 있는데 윤곽이 빈 글리프: 116개", 72, 996, 24, "semibold", DIM,
               alpha=fade(u, 0.55))
    footer()(img)
    return img


def scene_fix(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "고친 뒤 다시 잰다", 72, 446, 42, "black", FG, alpha=fade(u, 0))
    a = fade(u, 0.08)
    rounded(img, (72, 512, 470, 664), (28, 18, 18), radius=22, width=2, alpha=int(240 * a),
            outline=RED)
    paste_text(img, "before", 96, 530, 23, "bold", RED, alpha=a)
    paste_text(img, f"{BEFORE_SCORE}/100", 96, 562, 46, "black", FG, alpha=a)
    paste_text(img, "보류", 96, 620, 24, "bold", RED, alpha=a)
    rounded(img, (546, 512, 944, 664), (16, 30, 24), radius=22, width=2, alpha=int(240 * a),
            outline=GREEN)
    paste_text(img, "after", 570, 530, 23, "bold", GREEN, alpha=a)
    paste_text(img, f"{AFTER_SCORE}/100", 570, 562, 46, "black", FG, alpha=a)
    paste_text(img, "통과", 570, 620, 24, "bold", GREEN, alpha=a)
    arrow = fade(u, 0.24)
    d = ImageDraw.Draw(img)
    d.line((486, 588, 528, 588), fill=MUTED + (int(220 * arrow),), width=6)
    d.polygon([(534, 588), (516, 576), (516, 600)], fill=MUTED + (int(220 * arrow),))
    a2 = fade(u, 0.3)
    paste_text(img, "덮음", 72, 700, 26, "bold", MUTED, alpha=a2)
    pct = BEFORE_COVER + (AFTER_COVER - BEFORE_COVER) * ease_out((u - 0.3) / 0.6)
    bar(img, 72, 740, 830, 24, pct / 100, GREEN, alpha=a2)
    paste_text(img, f"{BEFORE_COVER}% → {AFTER_COVER:.0f}%", 72, 778, 30, "bold", FG, alpha=a2)
    a3 = fade(u, 0.45)
    glyph_grid(img, 72, 840, 84, 5, [("·", "ok"), ("—", "ok"), ("₩", "ok"), ("0", "ok"), ("원", "ok")])
    paste_text(img, "빠졌던 3자를 폰트에 채우고 · 무게·범위·폴백을 맞췄다", 72, 942, 24, "semibold",
               MUTED, alpha=a3)
    a4 = fade(u, 0.58)
    paste_text(img, f"CSS 로 고친 규칙 {CSS_FIXED}종 · 파일을 바꿔야 하는 규칙 {REMAINING}종",
               72, 1000, 25, "bold", BLUE, alpha=a4)
    footer("font-guard · CSS 만 고치면 0점 그대로다")(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "판정하지 않는 것", 72, 446, 40, "black", FG, alpha=fade(u, 0))
    lines = [
        "CFF 윤곽 · WOFF2 변형 glyf 의 빈 글리프",
        "화면에 그려진 모양(자간·힌팅·합성 볼드의 정도)",
        "라이선스의 법적 해석 — 비트와 문장만 보여 준다",
        "원격 URL 폰트는 내려받지 않는다",
    ]
    for index, text in enumerate(lines):
        paste_text(img, "· " + text, 72, 516 + index * 62, 26, "semibold", MUTED,
                   alpha=fade(u, 0.05 + index * 0.06))
    a = fade(u, 0.3)
    rounded(img, (72, 780, 944, 940), CARD, radius=22, width=2, alpha=int(240 * a))
    paste_text(img, f"규칙 {RULES} · 툴 {TOOLS} · 테스트 {TESTS}", 96, 800, 34, "black", FG, alpha=a)
    paste_text(img, f"fontTools 대조 {FONTTOOLS_FILES}/{FONTTOOLS_FILES} · 렌더 대조 {RENDER_CHECKS}회",
               96, 852, 24, "semibold", GREEN, alpha=a)
    paste_text(img, f"subset 청구 {SUBSET_DECLARED}자 검사 · 공개 폰트 {FONTS}개", 96, 890, 23,
               "semibold", MUTED, alpha=a)
    footer()(img)
    return img


def scene_loop(u: float) -> Image.Image:
    return scene_hook(1.0)


SCENES = [
    (0.0, 1.6, scene_hook),
    (1.6, 5.6, scene_principle),
    (5.6, 9.6, scene_measure),
    (9.6, 13.6, scene_risk),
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
    img = DARK.copy()
    brand(img)
    paste_text(img, "올리기 전에,", 72, 440, 26, "semibold", CYAN)
    paste_text(img, "이 글자가", 66, 482, 50, "black", FG)
    paste_text(img, "나오는지", 66, 542, 50, "black", GREEN)
    glyph_grid(img, 72, 640, 110, 5,
               [("가", "ok"), ("원", "empty"), ("0", "empty"), ("₩", "missing"), ("→", "missing")])
    bar(img, 72, 820, 700, 22, 0.923, RED)
    paste_text(img, f"덮음 92.3% · 빠짐 {MISSING_CHARS}자", 72, 856, 24, "bold", FG)
    paste_text(img, f"공개 폰트 {FONTS}개 · 캡션 {CAPTION_CHARS}자 실측", 72, 930, 21, "bold", FG)
    paste_text(img, f"before {BEFORE_SCORE} → after {AFTER_SCORE} · 규칙 {RULES} · 툴 {TOOLS}",
               72, 966, 21, "bold", GREEN)
    paste_text(img, f"테스트 {TESTS} · Day 31", 72, 1002, 19, "semibold", DIM)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day31.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day31-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day31-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/.tmp-d31/frames")
    if frames.exists():
        shutil.rmtree(frames)
    frames.mkdir(parents=True)
    total = int(round(DUR * FPS))
    for index in range(total):
        render(index / FPS).save(frames / f"{index:05d}.png")
    audio = Path(args.audio)
    if not audio.exists():
        print("오디오가 없습니다 — reels/build_audio.py 를 먼저 실행하세요", file=sys.stderr)
        return 1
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
