#!/usr/bin/env python3
"""Day 33 릴스 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                # 프레임 → reels-day33.mp4
    python3 reels/build_reels.py --frame 3.2    # 한 프레임 미리보기
    python3 reels/build_reels.py --poster       # 커버 이미지

0.0 ~ 1.6   훅     "QR은 만드는 게 아니다 / 찍히는지 재는 거다" + 판정 0 → 100 (첫 프레임부터)
1.6 ~ 5.6   원리   여백 0 모듈(잘림) vs 여백 4 모듈 — 실제 예제 QR 두 장을 그대로 보여 준다
5.6 ~ 9.6   실측   공개 QR 사진 180장 · 격자 판독 138 · 자체 vs zxing 99/99 · 명암비 중앙 3.58
9.6 ~ 13.6  위험   여백 0 · 반전 · WiFi 비밀번호 · otpauth — 스캔하면 보이는 것
13.6 ~ 16.4 고치기 before 0/100 → after 100/100 · 정정 L→Q · 모듈 2→8px · 내용 보존 O
16.4 ~ 18.2 한계   판정하지 않는 것 · 규칙 64 · 툴 20 · 테스트 677
18.2 ~ 20.5 루프   첫 화면과 **같은 프레임**으로 돌아간다

Safe Zone: 상단 20%(y 0~384), 하단 35%(y 1250~1920), 우측 버튼(x 860~1080, y 900~1920)에는
문구·QR 을 두지 않는다. 모든 문구는 y 390~1220, y>900 이면 x+폭<=860 — `guard()` 가 강제한다.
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

# 실측값 (work/corpus-report.json · segno-crosscheck.json · roundtrip-report.json, 2026-12-19)
IMAGES, EXPECTED = 180, 179
FOUND, FOUND_PCT = 138, 76.7
OWN_MATCH, OWN_PCT = 99, 55.3
ZX_MATCH, ZX_PCT = 165, 92.2
AGREE = "99/99"
RATIO_MEDIAN = "3.58"
MODULE_MEDIAN = "4.34"
MS_PER_IMAGE = "78.9"
BEFORE_SCORE, AFTER_SCORE, RESOLVED = 0, 100, 7
RULES, TOOLS, TESTS = 64, 20, 677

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
    gd.ellipse((240, 700, 760, 1180), fill=(6, 22, 18))
    glow = glow.filter(ImageFilter.GaussianBlur(190))
    return Image.blend(img, Image.blend(img, glow, 0.6), 0.5)


BASE = gradient().convert("RGBA")

_qr_cache: dict[tuple[str, int], Image.Image] = {}


def qr_image(name: str, side: int) -> Image.Image:
    """예제 PNG 를 그대로 불러 safe zone 안에 맞게 줄인다 (큰 픽셀은 NEAREST 로 모듈 유지)."""
    key = (name, side)
    if key not in _qr_cache:
        img = Image.open(BASE_DIR / "examples" / name).convert("RGBA")
        img = img.resize((side, side), Image.NEAREST)
        _qr_cache[key] = img
    return _qr_cache[key]


def dust(img, seed: int = 33) -> Image.Image:
    rnd = random.Random(seed)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(110):
        x, y = rnd.randrange(0, W), rnd.randrange(0, H)
        r = rnd.choice((1, 1, 2))
        a = rnd.randrange(8, 26)
        d.ellipse((x, y, x + r, y + r), fill=(210, 230, 240, a))
    return Image.alpha_composite(img, layer)


def brand(img, day: str = "Day 33") -> None:
    w = paste_text(img, "1일 1스킬", 72, 398, 26, "extrabold", GREEN)
    paste_text(img, day, 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "qr-guard · 인쇄·게시하기 전에 찍히는지 잰다"):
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
    """첫 프레임부터 문장과 0→100 결과가 같이 보인다. 루프는 이 프레임 그대로."""
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "QR 은 만드는 게 아니다", 72, 448, 40, "bold", MUTED)
    paste_text(img, "찍히는지 재는 거다", 70, 500, 64, "black", FG)
    paste_text(img, "읽지 못하면 통과가 아니다", 72, 590, 33, "bold", RED)
    rounded(img, (72, 658, 944, 884), (15, 21, 30), radius=26, width=2, alpha=240, outline=EDGE)
    paste_text(img, "판정", 96, 676, 24, "bold", MUTED)
    paste_text(img, "0", 96, 710, 72, "black", RED)
    paste_text(img, "100", 632, 710, 72, "black", GREEN)
    arrow_x = 96 + text_width("0", 72, "black") + 26
    d = ImageDraw.Draw(img)
    d.line((arrow_x, 750, 596, 750), fill=MUTED + (220,), width=6)
    d.polygon([(608, 750), (586, 736), (586, 764)], fill=MUTED + (220,))
    bar(img, 96, 804, 760, 26, 1.0, GREEN)
    paste_text(img, "여백 0→4모듈 · 모듈 2→8px · 정정 L→Q · 내용 그대로", 72, 904, 23,
               "semibold", DIM)
    badge(img, 72, 950, "고친 파일은 스스로 다시 잰다", CYAN)
    paste_text(img, "규칙 64종 · 공개 QR 사진 180장 실측", 72, 1024, 26, "semibold", MUTED)
    footer()(img)
    return img


def scene_principle(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "여백 4모듈이 없으면", 72, 442, 42, "black", FG, alpha=fade(u, 0))
    paste_text(img, "기호를 못 찾는다", 72, 492, 42, "black", RED, alpha=fade(u, 0.08))
    paste_text(img, "조용한 칸(quiet zone)은 여백이 아니라 규격이다", 72, 548, 24, "semibold",
               MUTED, alpha=fade(u, 0.14))

    a1 = fade(u, 0.22)
    rounded(img, (72, 592, 392, 904), (24, 17, 18), radius=20, width=2, alpha=int(235 * a1),
            outline=RED)
    qr_before = qr_image("before/poster-bad.png", 250)
    if a1 < 1.0:
        qr_before = qr_before.copy()
        qr_before.putalpha(qr_before.getchannel("A").point(lambda v: int(v * a1)))
    img.alpha_composite(qr_before, (107, 608))
    paste_text(img, "여백 0 · 25×25 모듈", 96, 866, 20, "bold", RED, alpha=a1)

    a2 = fade(u, 0.36)
    rounded(img, (440, 592, 836, 904), (14, 28, 22), radius=20, width=2, alpha=int(235 * a2),
            outline=GREEN)
    qr_after = qr_image("after/poster-good.png", 250)
    if a2 < 1.0:
        qr_after = qr_after.copy()
        qr_after.putalpha(qr_after.getchannel("A").point(lambda v: int(v * a2)))
    img.alpha_composite(qr_after, (513, 608))
    paste_text(img, "여백 4 · 29×29 모듈", 464, 866, 20, "bold", GREEN, alpha=a2)

    a3 = fade(u, 0.52)
    paste_text(img, "여백 0 이면 가장자리에 붙어 잘림 → 판정 보류", 72, 922, 25, "bold", RED, alpha=a3)
    paste_text(img, "여백 4 모듈 · 정정 Q · 모듈 8px → 100/100", 72, 966, 25, "bold", GREEN, alpha=a3)
    a4 = fade(u, 0.68)
    rounded(img, (72, 1008, 840, 1082), (18, 26, 34), radius=20, width=2, alpha=int(230 * a4))
    paste_text(img, "여백 · 정정 · 색 · 배율은 도구가 고친다", 96, 1016, 24, "semibold", FG, alpha=a4)
    paste_text(img, "내용(주소·비밀번호)은 사람이 판단한다", 96, 1048, 22, "semibold", MUTED, alpha=a4)
    footer()(img)
    return img


def scene_measure(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "공개 QR 사진 180장", 72, 442, 42, "black", FG, alpha=fade(u, 0))
    paste_text(img, "zxing blackbox · 사진 속 QR · 저장소에는 안 넣음", 72, 498, 23, "semibold",
               MUTED, alpha=fade(u, 0.08))
    rows = [
        ("사진", f"{IMAGES}장 · 기대 텍스트 {EXPECTED}장", BLUE),
        ("격자 판독", f"{FOUND}장 ({FOUND_PCT}%)", AMBER),
        ("자체 vs zxing", f"둘 다 읽은 {AGREE} 일치", GREEN),
        ("찾은 사진 명암비", f"중앙 {RATIO_MEDIAN} : 1", AMBER),
    ]
    for index, (label, value, color) in enumerate(rows):
        top = 556 + index * 72
        a = fade(u, 0.12 + index * 0.06)
        paste_text(img, label, 72, top + 6, 25, "semibold", MUTED, alpha=a)
        paste_text(img, value, 316, top, 30, "bold", color, alpha=a)
    a2 = fade(u, 0.45)
    rounded(img, (72, 854, 852, 1086), CARD, radius=22, width=2, alpha=int(235 * a2))
    paste_text(img, "기대 텍스트 일치", 96, 868, 22, "semibold", MUTED, alpha=a2)
    paste_text(img, f"자체 {OWN_MATCH}/{EXPECTED} ({OWN_PCT}%)", 96, 896, 30, "extrabold", FG,
               alpha=a2)
    paste_text(img, f"zxing {ZX_MATCH}/{EXPECTED} ({ZX_PCT}%) · OpenCV 103/{EXPECTED}", 96, 942, 24,
               "bold", CYAN, alpha=a2)
    paste_text(img, f"모듈 px 중앙 {MODULE_MEDIAN} · {MS_PER_IMAGE}ms/장 · RS 정정 51장 · 반전 40장",
               96, 984, 21, "semibold", DIM, alpha=a2)
    paste_text(img, "정정 한도 꽉 채우면 다른 글로 잘못 고칠 수 있다 →", 96, 1012, 22,
               "semibold", AMBER, alpha=a2)
    paste_text(img, "디코더가 서로 같은 내용을 읽는지 함께 본다", 96, 1044, 23, "bold", GREEN,
               alpha=a2)
    footer()(img)
    return img


def scene_danger(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "스캔하면 보이는 것", 72, 428, 42, "black", FG, alpha=fade(u, 0))
    cards = [
        ("여백 0 · 잘림 · 모듈 2px", "기호를 못 찾는다", "카메라가 사각형을 못 잡는다", RED),
        ("주황 모듈 · 남색 배경 · 반전", "명암비 7.5 : 1 이지만 반전", "일부 스캐너가 못 읽는다", AMBER),
        ("WiFi 비밀번호 · otpauth 비밀", "찍는 누구나 읽는다", "비밀 값은 보고서에도 안 싣는다", RED),
    ]
    for index, (code, fact, result, color) in enumerate(cards):
        top = 498 + index * 136
        a = fade(u, 0.08 + index * 0.12)
        rounded(img, (72, top, 944, top + 128), (28, 18, 20), radius=22, width=2,
                alpha=int(240 * a), outline=color)
        paste_text(img, code, 96, top + 8, 26, "bold", FG, alpha=a)
        paste_text(img, fact, 96, top + 46, 23, "semibold", MUTED, alpha=a)
        paste_text(img, result, 96, top + 84, 27, "extrabold", color, alpha=a)
    a3 = fade(u, 0.6)
    paste_text(img, "셋 다 스캐너 입장에선 정상 코드", 72, 1046, 26, "bold", CYAN, alpha=a3)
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
    paste_text(img, "막음 3 · 보류", 96, 620, 24, "bold", RED, alpha=a)
    rounded(img, (546, 508, 944, 672), (16, 30, 24), radius=22, width=2, alpha=int(240 * a),
            outline=GREEN)
    paste_text(img, "after", 570, 526, 23, "bold", GREEN, alpha=a)
    paste_text(img, f"{AFTER_SCORE}/100", 570, 558, 46, "black", FG, alpha=a)
    paste_text(img, "막음 0 · 통과", 570, 620, 24, "bold", GREEN, alpha=a)
    d = ImageDraw.Draw(img)
    d.line((486, 590, 528, 590), fill=MUTED + (int(220 * a),), width=6)
    d.polygon([(534, 590), (516, 578), (516, 602)], fill=MUTED + (int(220 * a),))
    a2 = fade(u, 0.24)
    bar(img, 72, 712, 830, 24, AFTER_SCORE / 100, GREEN, alpha=a2)
    paste_text(img, "해결", 72, 758, 26, "semibold", MUTED, alpha=a2)
    paste_text(img, f"{RESOLVED}종", 168, 750, 34, "black", GREEN, alpha=a2)
    paste_text(img, "정정 L→Q · 모듈 2→8px · 여백 0→4모듈", 300, 760, 24, "semibold", FG, alpha=a2)
    a3 = fade(u, 0.4)
    rounded(img, (72, 826, 852, 976), CARD, radius=22, width=2, alpha=int(235 * a3))
    paste_text(img, "고친 것은 새 파일에 · 원본은 그대로", 96, 846, 24, "bold", FG, alpha=a3)
    paste_text(img, "내용 보존 O · 다시 읽어 100/100", 96, 888, 26, "extrabold", GREEN, alpha=a3)
    paste_text(img, "여백 · 정정 · 색 · 배율만 자동 · 주소는 사람이", 96, 932, 22, "semibold",
               MUTED, alpha=a3)
    a4 = fade(u, 0.6)
    paste_text(img, "fix 는 내용을 바꾸지 않는다", 72, 1006, 26, "bold", BLUE, alpha=a4)
    footer("qr-guard fix · 읽은 내용 그대로 새 PNG · 스스로 재기")(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "판정하지 않는 것", 72, 436, 40, "black", FG, alpha=fade(u, 0))
    lines = [
        "실제 인쇄 · 조명 · 카메라 손떨림",
        "인쇄 크기 · 스캔 거리는 경험칙 추정",
        "URL 의 실제 목적지 · 도메인 평판",
        "로고로 가린 코드의 복구",
    ]
    for index, text in enumerate(lines):
        paste_text(img, "· " + text, 72, 500 + index * 54, 25, "semibold", MUTED,
                   alpha=fade(u, 0.05 + index * 0.06))
    a = fade(u, 0.3)
    rounded(img, (72, 742, 852, 946), CARD, radius=22, width=2, alpha=int(240 * a))
    paste_text(img, f"규칙 {RULES} · 툴 {TOOLS} · 테스트 {TESTS}", 96, 762, 36, "black", FG,
               alpha=a)
    paste_text(img, "인코더 · 디코더 · Reed–Solomon 직접 구현 (ISO/IEC 18004)", 96, 818, 21,
               "semibold", GREEN, alpha=a)
    paste_text(img, "Segno 226쌍 대조 · 왕복 131/131 · 정정 t 24/24", 96, 856, 23, "semibold",
               CYAN, alpha=a)
    paste_text(img, "읽지 못한 것은 통과가 아니다", 96, 896, 24, "bold", AMBER, alpha=a)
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
    paste_text(img, "인쇄·게시 전에,", 72, 438, 26, "semibold", CYAN)
    paste_text(img, "찍히는지", 66, 478, 56, "black", GREEN)
    paste_text(img, "재는 도구", 66, 542, 56, "black", FG)
    paste_text(img, "여백 0 · 모듈 2px · 정정 L → 4모듈 · 8px · Q", 72, 632, 24, "bold", RED)
    img.alpha_composite(qr_image("before/poster-bad.png", 150), (80, 676))
    img.alpha_composite(qr_image("after/poster-good.png", 180), (300, 656))
    paste_text(img, "before 0 → after 100 · 규칙 64 · 툴 20", 540, 686, 22, "bold", FG)
    paste_text(img, f"공개 QR 사진 {IMAGES}장 · 판독 {FOUND} · 자체 vs zxing {AGREE}", 540, 724,
               19, "semibold", GREEN)
    paste_text(img, f"테스트 {TESTS} · Day 33", 540, 756, 18, "semibold", DIM)
    bar(img, 72, 856, 700, 20, 1.0, GREEN)
    paste_text(img, "내용 보존 O · 새 파일 다시 재기 · 읽지 못하면 보류", 72, 890, 21, "bold", CYAN)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day33.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day33-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day33-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/tmp/d33/frames")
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
