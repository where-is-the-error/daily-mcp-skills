#!/usr/bin/env python3
"""Day 15 릴스 생성기 — 1080x1920 / 30fps / 21.5초.

    python3 reels/build_reels.py                 # frames -> mp4 (오디오는 build_audio.py)
    python3 reels/build_reels.py --frame 3.0     # 한 프레임 미리보기
    python3 reels/build_reels.py --poster        # 커버 이미지만

0.0 ~ 1.5   훅     "싱크는 맞다" → 1.5초 안에 "안 읽힌다" + 점수 44 → 74 막대
1.5 ~ 4.5   읽기   한 큐에 27.8단위/초 — 상한 12, 필요한 시간 2.1초 vs 실제 0.9초
4.5 ~ 8.0   기준   같은 파일: 영화 45 · 세로 49 · 쇼츠 44 (기준이 판정을 바꾼다)
8.0 ~ 11.5  실측   한국어 자동 자막 17편 3,667큐 → 5.3% 초과 · 막음 11편
11.5 ~ 15.0 고치기 막음 7 → 0 · 27.8 → 17.9 · 줄 28 → 14자 · 잃은 어절 0
15.0 ~ 18.0 남는 것 필요 18.3초 vs 실제 12.8초 — 글자를 줄이는 일은 사람 몫
18.0 ~ 19.5 한계   오디오 동기화·번역·화면 위치는 재지 않는다
19.5 ~ 21.5 루프   첫 화면과 같은 문장·같은 막대로

Safe Zone: 상단 20%(y 0~384), 하단 35%(y 1250~1920), 우측 버튼(x 860~1080, y 900~1920)
에는 핵심 텍스트를 두지 않는다. 모든 문구는 y 390~1220, y>900 이면 x<=852.
"""

from __future__ import annotations

import argparse
import math
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1080, 1920
FPS = 30
DUR = 21.5

INK = (8, 10, 14)
FG = (238, 242, 248)
MUTED = (150, 160, 176)
DIM = (98, 108, 124)
GREEN = (62, 220, 151)
RED = (255, 92, 78)
AMBER = (255, 191, 92)
BLUE = (104, 168, 255)
CYAN = (96, 214, 226)
YELLOW = (255, 208, 84)
CARD = (19, 25, 34)
EDGE = (46, 58, 74)
TERM = (10, 13, 18)

HERE = Path(__file__).resolve().parent
FONT_CANDIDATES = [
    HERE / "fonts",
    HERE.parent.parent / "day-05-design-spec" / "reels" / "fonts",
    HERE.parent.parent / "day-14-dep-guard" / "reels" / "fonts",
]
WEIGHTS = {
    "black": "Pretendard-Black.otf",
    "extrabold": "Pretendard-ExtraBold.otf",
    "bold": "Pretendard-Bold.otf",
    "semibold": "Pretendard-SemiBold.otf",
    "medium": "Pretendard-Medium.otf",
}

_font_cache: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def font(size: int, weight: str = "bold") -> ImageFont.FreeTypeFont:
    key = (weight, size)
    if key not in _font_cache:
        path = None
        for folder in FONT_CANDIDATES:
            candidate = folder / WEIGHTS.get(weight, WEIGHTS["bold"])
            if candidate.exists():
                path = candidate
                break
        if path is None:
            path = Path("/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.otf")
        _font_cache[key] = ImageFont.truetype(str(path), size)
    return _font_cache[key]


# ------------------------------------------------------------------- easing
def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def ease_out(t: float) -> float:
    return 1 - (1 - clamp(t)) ** 3


def fade(t: float, start: float, dur: float = 0.28) -> float:
    return ease_out((t - start) / dur)


# ------------------------------------------------------------------- text
_tl_cache: dict[tuple, Image.Image] = {}


def text_layer(s: str, size: int, weight: str, fill, spacing: float = 0.0) -> Image.Image:
    key = (s, size, weight, tuple(fill), spacing)
    if key in _tl_cache:
        return _tl_cache[key]
    f = font(size, weight)
    widths = [f.getlength(ch) for ch in s]
    total = sum(widths) + spacing * max(0, len(s) - 1)
    asc, desc = f.getmetrics()
    img = Image.new("RGBA", (int(math.ceil(total)) + 8, asc + desc + 8), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    x = 4.0
    for ch, wd in zip(s, widths):
        d.text((x, 4), ch, font=f, fill=tuple(fill) + (255,))
        x += wd + spacing
    bbox = img.getbbox()
    out = img.crop(bbox) if bbox else img
    _tl_cache[key] = out
    return out


def text_w(s: str, size: int, weight: str = "bold", spacing: float = 0.0) -> int:
    return text_layer(s, size, weight, (255, 255, 255), spacing).width


def paste_text(img, s, x, y, size, weight="black", fill=FG, anchor="lt", alpha=1.0, spacing=0.0):
    if not s or alpha <= 0.005:
        return 0
    layer = text_layer(s, size, weight, fill, spacing)
    if alpha < 0.999:
        layer = layer.copy()
        layer.putalpha(layer.split()[3].point(lambda v: int(v * alpha)))
    if anchor == "rt":
        x = x - layer.width
    elif anchor == "ct":
        x = x - layer.width // 2
    img.alpha_composite(layer, (int(x), int(y)))
    return layer.width


# ------------------------------------------------------------------- shapes
def card(img, box, fill=CARD, edge=EDGE, radius=26, width=2, alpha=255):
    layer = Image.new("RGBA", (box[2] - box[0], box[3] - box[1]), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle((0, 0, layer.width - 1, layer.height - 1), radius=radius,
                        fill=tuple(fill) + (alpha,), outline=tuple(edge) + (alpha,), width=width)
    img.alpha_composite(layer, (box[0], box[1]))


def pill(img, box, fill, radius=None, alpha=255):
    if box[2] - box[0] < 1 or box[3] - box[1] < 1:
        return
    layer = Image.new("RGBA", (box[2] - box[0], box[3] - box[1]), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    r = radius if radius is not None else (box[3] - box[1]) // 2
    d.rounded_rectangle((0, 0, layer.width - 1, layer.height - 1), radius=r, fill=tuple(fill) + (alpha,))
    img.alpha_composite(layer, (box[0], box[1]))


def bar(img, x, y, width, height, pct, color, alpha=1.0, track=(28, 36, 47)):
    pill(img, (x, y, x + width, y + height), track, radius=height // 2, alpha=int(230 * alpha))
    pct = clamp(pct)
    if pct <= 0:
        return
    fill_w = max(height, int(width * pct))
    pill(img, (x, y, x + fill_w, y + height), color, radius=height // 2, alpha=int(255 * alpha))


# ------------------------------------------------------------------- background
def _vgrad(top, bottom) -> Image.Image:
    img = Image.new("RGB", (W, H), top)
    d = ImageDraw.Draw(img)
    for y in range(H):
        k = y / (H - 1)
        d.line((0, y, W, y), fill=tuple(int(top[i] + (bottom[i] - top[i]) * k) for i in range(3)))
    return img.convert("RGBA")


def build_bg(top=(6, 9, 14), bottom=(14, 20, 30), glow=(30, 80, 110)) -> Image.Image:
    img = _vgrad(top, bottom)
    glow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(glow_layer)
    d.ellipse((W // 2 - 520, 240, W // 2 + 520, 1280), fill=tuple(glow) + (36,))
    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(180))
    img.alpha_composite(glow_layer)
    return img


def vignette(img: Image.Image) -> Image.Image:
    mask = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(mask)
    d.ellipse((-W * 0.35, -H * 0.25, W * 1.35, H * 1.25), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(220))
    dark = Image.new("RGBA", (W, H), (0, 0, 0, 150))
    img = img.copy()
    img.paste(dark, (0, 0), mask.point(lambda v: 150 - int(v * 150 / 255)))
    return img


def grain(img: Image.Image, strength: int = 6) -> Image.Image:
    noise = Image.effect_noise((W, H), strength).convert("L")
    layer = Image.merge("RGBA", (noise, noise, noise, Image.new("L", (W, H), 18)))
    return Image.alpha_composite(img, layer)


DARK = vignette(build_bg())
WARM = vignette(build_bg((14, 6, 8), (24, 12, 14), (120, 44, 40)))
COOL = vignette(build_bg((6, 12, 18), (10, 22, 30), (26, 96, 120)))
GREENBG = vignette(build_bg((5, 10, 10), (10, 22, 19), (24, 110, 82)))

# ------------------------------------------------------------------- Safe Zone
SAFE_TOP = 390
SAFE_BOTTOM = 1220
SAFE_RIGHT_BELOW = 852
SAFE_RIGHT_Y = 900


def safe(x: int, y: int, size: int, text: str = "", anchor: str = "lt") -> None:
    width = text_w(text, size, "bold") if text else 0
    if anchor == "rt":
        x = x - width
    elif anchor == "ct":
        x = x - width // 2
    if y < SAFE_TOP:
        raise AssertionError(f"Safe Zone 위반: y={y} < {SAFE_TOP} ('{text}')")
    if y + size > SAFE_BOTTOM:
        raise AssertionError(f"Safe Zone 위반: y={y}+{size} > {SAFE_BOTTOM} ('{text}')")
    if y + size > SAFE_RIGHT_Y and x + width > SAFE_RIGHT_BELOW:
        raise AssertionError(f"Safe Zone 위반: 우측 버튼 영역 침범 x={x}+{width} ('{text}')")


def title_text(img, s, x, y, size, weight="black", fill=FG, **kw):
    safe(x, y, size, s)
    return paste_text(img, s, x, y, size, weight, fill, **kw)


def put(img, s, x, y, size, weight="semibold", fill=MUTED, anchor="lt", alpha=1.0):
    safe(x, y, size, s, anchor)
    return paste_text(img, s, x, y, size, weight, fill, anchor=anchor, alpha=alpha)


def brand(img, right: str = "") -> None:
    paste_text(img, "1일 1스킬", 72, 398, 26, "extrabold", GREEN)
    w = text_w("1일 1스킬", 26, "extrabold")
    paste_text(img, "Day 15", 72 + w + 14, 400, 24, "semibold", DIM)
    if right:
        paste_text(img, right, SAFE_RIGHT_BELOW, 402, 22, "semibold", MUTED, anchor="rt")


def footer(img, text: str = "subtitle-guard · 규칙 45종 · 올리기 전에 읽히는지 잰다") -> None:
    pill(img, (66, 1144, 852, 1198), (17, 23, 31), radius=27, alpha=235)
    paste_text(img, text, 90, 1158, 22, "semibold", (108, 122, 138))


def counter_value(u: float, target: float, dur: float = 1.1) -> int:
    return int(round(target * ease_out(u / dur)))


# ------------------------------------------------------------------- 장면
def scene_hook(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img, "21.5s")
    put(img, "자막 싱크는 맞는데", 72, 448, 27, "semibold", (128, 178, 210))
    title_text(img, "아무도", 66, 494, 76, "black", FG)
    title_text(img, "안 읽는다", 66, 584, 76, "black", AMBER)

    flip = ease_out((u - 0.45) / 0.45)
    before = counter_value(u, 44, 0.55)
    put(img, "고치기 전", 70, 706, 25, "semibold", DIM)
    put(img, f"{min(before, 44)}", 66, 742, 92, "black", (255, 176, 164))
    w = text_w(f"{min(before, 44)}", 92, "black")
    put(img, "점", 66 + w + 10, 796, 32, "semibold", MUTED)
    bar(img, 66, 868, 760, 22, (min(before, 44) / 100) * 0.96, RED)
    put(img, "규칙 45종 · 27.8자/초", 70, 906, 26, "semibold", (255, 176, 164), alpha=0.9)
    put(img, "시간과 줄만 고치면 74점", 70, 960, 30, "black", GREEN, alpha=flip)
    footer(img, "subtitle-guard — 올리기 전에 재는 도구 · Day 15")
    return img


def scene_reading(u: float) -> Image.Image:
    img = WARM.copy()
    brand(img, "READING")
    a = fade(u, 0.02, 0.22)
    b = fade(u, 0.36, 0.24)
    c = fade(u, 0.78, 0.26)

    put(img, "한 큐에 22.5단위", 70, 450, 28, "semibold", (255, 176, 158), alpha=a)
    title_text(img, "1초에 27.8자", 66, 494, 64, "black", FG, alpha=a)
    title_text(img, "상한은 12자", 66, 570, 64, "black", RED, alpha=a)

    put(img, "이 큐가 화면에 있던 시간", 70, 680, 24, "semibold", MUTED, alpha=b)
    bar(img, 70, 722, 760, 22, 0.43, RED, alpha=b)
    put(img, "0.9초 (필요 2.1초)", 70, 758, 30, "black", (255, 190, 176), alpha=b)

    card(img, (56, 836, 852, 1004), fill=TERM, edge=(74, 48, 48), radius=16, width=2, alpha=int(255 * c))
    put(img, "자막은 예쁘게 넣는 게 아니라", 82, 858, 26, "semibold", (226, 214, 214), alpha=c)
    put(img, "읽히게 넣는 거다", 82, 896, 30, "black", (255, 176, 164), alpha=c)
    put(img, "글자 수 ÷ 화면에 있는 시간 = 읽기 속도", 82, 952, 22, "semibold", MUTED, alpha=c)

    put(img, "싱크가 맞아도 글자가 많으면 안 읽힌다", 70, 1040, 25, "semibold", DIM, alpha=c)
    footer(img, "22.5단위는 Netflix 한국어 셈(한글 1 · 라틴·공백 0.5)")
    return img


def scene_profiles(u: float) -> Image.Image:
    img = COOL.copy()
    brand(img, "3 PROFILES")
    a = fade(u, 0.02, 0.22)
    b = fade(u, 0.30, 0.24)
    c = fade(u, 0.58, 0.24)
    d = fade(u, 0.92, 0.24)

    put(img, "같은 파일, 다른 저울", 70, 450, 28, "semibold", CYAN, alpha=a)
    title_text(img, "기준을 안 밝히면", 66, 494, 58, "black", FG, alpha=a)
    title_text(img, "판정은 거짓말이 된다", 66, 562, 58, "black", AMBER, alpha=a)

    rows = (("영화  16자 · 2줄 · 12자/초", "45", (255, 176, 164)),
            ("세로  25자 · 3줄 (BBC)", "49", (255, 205, 150)),
            ("쇼츠  14자 · 2줄", "44", (255, 176, 164)))
    y = 662
    for name, score, tone in rows:
        put(img, name, 74, y, 26, "semibold", (206, 224, 236), alpha=b)
        put(img, score, 810, y - 8, 40, "black", tone, anchor="rt", alpha=b)
        y += 62

    card(img, (56, 872, 852, 1004), fill=(12, 18, 26), edge=(44, 62, 78), radius=16, width=2, alpha=int(240 * c))
    put(img, "auto 는 큐 길이만 보고 고른다", 82, 892, 24, "semibold", (190, 214, 236), alpha=c)
    put(img, "중앙 1.4초 → 세로 영상으로 보고 쇼츠 기준", 82, 932, 22, "semibold", MUTED, alpha=c)
    put(img, "고른 이유를 결과에 적는다", 82, 966, 22, "semibold", (150, 226, 198), alpha=c)

    put(img, "기준마다 출처가 다르고, 세는 단위도 다르다", 70, 1040, 24, "semibold", DIM, alpha=d)
    footer(img, "Netflix 한국어 · BBC 세로 · 세로 자막 스킬(14자)")
    return img


def scene_corpus(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img, "MEASURED")
    a = fade(u, 0.02, 0.22)
    b = fade(u, 0.32, 0.24)
    c = fade(u, 0.68, 0.26)
    d = fade(u, 1.02, 0.26)

    put(img, "공개 자막에 그대로 대 봤다", 70, 450, 28, "semibold", (170, 200, 255), alpha=a)
    title_text(img, "한국어 자동 자막", 66, 496, 54, "black", FG, alpha=a)
    title_text(img, "17편 3,667큐", 66, 562, 54, "black", BLUE, alpha=a)

    put(img, "초당 12자 초과", 74, 662, 24, "semibold", MUTED, alpha=b)
    value = counter_value(u - 0.3, 53, 0.9)
    put(img, f"{min(value, 53) / 10:.1f}%", 74, 690, 56, "black", (255, 176, 164), alpha=b)
    bar(img, 74, 776, 760, 20, min(value, 53) / 530, RED, alpha=b)

    put(img, "막음 있던 파일 11편", 74, 832, 26, "semibold", (255, 196, 184), alpha=c)
    put(img, "큐 단위 자막 6편 8,691큐 — 9.0%", 74, 878, 24, "semibold", (190, 210, 230), alpha=c)
    put(img, "단어 단위 자동 자막 11편은 판정 보류", 74, 922, 23, "semibold", MUTED, alpha=c)

    card(img, (56, 972, 852, 1064), fill=(12, 16, 22), edge=(48, 62, 80), radius=16, width=2, alpha=int(240 * d))
    put(img, "큐 하나에 한 단어면 이 저울로 못 잰다", 82, 992, 23, "semibold", (200, 216, 236), alpha=d)
    put(img, "재지 못한 것을 통과로 바꾸지 않는다", 82, 1028, 22, "semibold", (150, 226, 198), alpha=d)
    footer(img, "archive.org 공개 자막 · 파일은 저장소에 넣지 않음")
    return img


def scene_fix(u: float) -> Image.Image:
    img = GREENBG.copy()
    brand(img, "FIX")
    a = fade(u, 0.02, 0.22)
    b = fade(u, 0.28, 0.24)
    c = fade(u, 0.60, 0.24)
    d = fade(u, 0.94, 0.24)

    put(img, "고치는 것은 시간과 줄뿐", 70, 450, 28, "semibold", (150, 226, 190), alpha=a)
    title_text(img, "막음 7 → 0", 66, 494, 66, "black", GREEN, alpha=a)

    rows = (("최대 읽기", "27.8", "17.9", "자/초"),
            ("가장 긴 줄", "28", "14", "자"),
            ("겹침", "50", "0", "ms"))
    y = 604
    for name, before, after, unit in rows:
        put(img, name, 74, y, 24, "semibold", MUTED, alpha=b)
        put(img, before, 470, y - 10, 40, "black", (255, 176, 164), anchor="rt", alpha=b)
        put(img, "→", 496, y - 4, 30, "semibold", DIM, alpha=b)
        put(img, f"{after}", 540, y - 10, 40, "black", (150, 230, 200), alpha=b)
        put(img, unit, 540 + text_w(after, 40, "black") + 12, y + 2, 22, "semibold", DIM, alpha=b)
        y += 70

    put(img, "이어진 말 13개 — 글자 수에 맞춰 시간 다시 나눔", 70, 840, 24, "semibold", (190, 224, 208), alpha=c)
    put(img, "합치기 · 나누기 · 겹침 다듬기 · 줄바꿈", 70, 886, 24, "semibold", MUTED, alpha=c)

    card(img, (56, 940, 852, 1050), fill=(11, 20, 17), edge=(44, 78, 60), radius=16, width=2, alpha=int(240 * d))
    put(img, "사라진 어절 0", 82, 960, 30, "black", (176, 240, 208), alpha=d)
    put(img, "32편 전체에서도 0 — 글자는 그대로, 시간만 바뀐다", 82, 1006, 21, "semibold", MUTED, alpha=d)
    footer(img, "fix --apply 는 .fixed.srt + .changes.csv · 원본 불변")
    return img


def scene_limit(u: float) -> Image.Image:
    img = WARM.copy()
    brand(img, "HONEST")
    a = fade(u, 0.02, 0.22)
    b = fade(u, 0.30, 0.24)
    c = fade(u, 0.62, 0.24)

    put(img, "시간은 이웃에서 빌려도", 70, 452, 28, "semibold", (255, 190, 170), alpha=a)
    title_text(img, "없는 시간은", 66, 500, 58, "black", FG, alpha=a)
    title_text(img, "만들 수 없다", 66, 568, 58, "black", RED, alpha=a)

    put(img, "필요 18.3초 · 실제 12.8초", 74, 676, 30, "black", (255, 200, 188), alpha=b)
    bar(img, 74, 728, 760, 20, 0.7, AMBER, alpha=b)
    put(img, "5.5초가 모자란다 → 글자를 줄이는 일은 사람 몫", 74, 764, 24, "semibold", (206, 220, 232), alpha=b)

    card(img, (56, 844, 852, 1044), fill=(20, 14, 16), edge=(76, 52, 52), radius=18, width=2, alpha=int(240 * c))
    put(img, "재지 않는 것", 84, 866, 22, "black", AMBER, alpha=c)
    put(img, "오디오와의 동기화 (소리를 듣지 않는다)", 84, 900, 22, "semibold", (212, 220, 230), alpha=c)
    put(img, "번역과 말의 의미", 84, 936, 22, "semibold", (212, 220, 230), alpha=c)
    put(img, "화면 위 실제 위치 (픽셀을 보지 않는다)", 84, 972, 22, "semibold", (212, 220, 230), alpha=c)
    put(img, "낭독 속도·억양", 84, 1008, 22, "semibold", (212, 220, 230), alpha=c)
    footer(img, "모르는 것은 통과로 바꾸지 않는다")
    return img


def scene_loop(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img, "21.5s")
    put(img, "자막 싱크는 맞는데", 72, 448, 27, "semibold", (128, 178, 210))
    title_text(img, "아무도", 66, 494, 76, "black", FG)
    title_text(img, "안 읽는다", 66, 584, 76, "black", AMBER)
    put(img, "고치기 전", 70, 706, 25, "semibold", DIM)
    put(img, "44", 66, 742, 92, "black", (255, 176, 164))
    w = text_w("44", 92, "black")
    put(img, "점", 66 + w + 10, 796, 32, "semibold", MUTED)
    bar(img, 66, 868, 760, 22, (44 / 100) * 0.96, RED)
    put(img, "규칙 45종 · 27.8자/초", 70, 906, 26, "semibold", (255, 176, 164), alpha=0.9)
    put(img, "시간과 줄만 고치면 74점", 70, 960, 30, "black", GREEN, alpha=0.0)
    footer(img, "subtitle-guard — 올리기 전에 재는 도구 · Day 15")
    return img


SCENES = [
    (0.0, 1.5, scene_hook),
    (1.5, 4.5, scene_reading),
    (4.5, 8.0, scene_profiles),
    (8.0, 11.5, scene_corpus),
    (11.5, 15.0, scene_fix),
    (15.0, 18.0, scene_limit),
    (18.0, 19.5, scene_limit),
    (19.5, DUR, scene_loop),
]


def scene_at(t: float) -> Image.Image:
    for start, end, builder in SCENES:
        if start <= t < end:
            return builder(t - start)
    return SCENES[-1][2](t - SCENES[-1][0])


CUTS = [int(round(x * FPS)) for x in (1.5, 4.5, 8.0, 11.5, 15.0, 19.5)]


def glitch(img: Image.Image, strength: float, seed: int) -> Image.Image:
    import random

    rnd = random.Random(seed)
    out = img.copy()
    for _ in range(max(1, int(6 * strength))):
        y = rnd.randrange(0, H - 40)
        h = rnd.randrange(6, int(30 + 60 * strength))
        shift = int(rnd.uniform(-1, 1) * (30 + 180 * strength))
        strip = out.crop((0, y, W, y + h))
        out.paste(strip, (shift, y))
    if strength > 0.3:
        tint = Image.new("RGBA", (W, H), (60, 200, 220, int(24 * strength)))
        out = Image.alpha_composite(out, tint)
    return out


def render(t: float) -> Image.Image:
    frame = scene_at(t)
    if t < 0.10:
        frame = glitch(frame, 0.45 * (0.10 - t) / 0.10, seed=int(t * 1000))
    idx = int(round(t * FPS))
    if idx in [c + 1 for c in CUTS]:
        frame = glitch(frame, 0.40, seed=idx)
    return grain(frame).convert("RGB")


def build_poster() -> Image.Image:
    img = DARK.copy()
    brand(img, "21.5s")
    put(img, "올리기 전에, 자막이", 72, 448, 27, "semibold", (128, 178, 210))
    put(img, "읽히는지", 68, 494, 82, "black", FG)
    put(img, "잰다", 68, 588, 82, "black", GREEN)
    put(img, "싱크가 맞아도 안 읽히면 끝이다", 72, 700, 30, "black", AMBER)
    card(img, (60, 780, 852, 952), fill=(14, 19, 27), edge=(48, 62, 80), radius=20, width=2)
    put(img, "subtitle-guard — 규칙 45종", 84, 802, 24, "semibold", MUTED)
    put(img, "읽기 속도 · 줄 길이 · 겹침", 84, 836, 34, "black", (190, 230, 210))
    put(img, "고친 뒤 사라진 어절 0", 84, 894, 24, "semibold", (150, 180, 200))
    put(img, "44 → 74", 72, 994, 34, "black", (150, 226, 202))
    return img.convert("RGB")


def find_ffmpeg() -> str:
    for candidate in ("ffmpeg", str(Path.home() / ".local/bin/ffmpeg"), "/workspace/.local/bin/ffmpeg-static"):
        found = shutil.which(candidate) if "/" not in candidate else candidate
        if found and Path(found).exists():
            return found
    raise SystemExit("ffmpeg을 찾을 수 없습니다.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--frame", type=float, default=None)
    parser.add_argument("--poster", action="store_true")
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "reels-day15.mp4"))
    parser.add_argument("--audio", default=str(Path(__file__).resolve().parent.parent / "reels-day15-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    parser.add_argument("--start-frame", type=int, default=None)
    parser.add_argument("--end-frame", type=int, default=None)
    args = parser.parse_args(argv)

    here = Path(__file__).resolve().parent
    base = here.parent

    if args.poster:
        path = base / "reels-day15-poster.png"
        build_poster().save(path)
        print(path)
        return 0

    if args.frame is not None:
        out_dir = here / "previews"
        out_dir.mkdir(exist_ok=True)
        path = out_dir / f"preview_{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames_dir = here / "frames"
    total = int(round(DUR * FPS))
    start = 0 if args.start_frame is None else max(0, args.start_frame)
    end = total if args.end_frame is None else min(total, args.end_frame)
    if args.start_frame is None:
        if frames_dir.exists():
            shutil.rmtree(frames_dir)
        frames_dir.mkdir(parents=True)
    else:
        frames_dir.mkdir(parents=True, exist_ok=True)
    for index in range(start, end):
        render(index / FPS).save(frames_dir / f"f_{index:04d}.jpg", quality=95)
    if args.start_frame is not None and end < total:
        print(f"frames {start}..{end-1} / {total}")
        return 0
    build_poster().save(base / "reels-day15-poster.png")

    ffmpeg = find_ffmpeg()
    audio = Path(args.audio)
    cmd = [ffmpeg, "-y", "-loglevel", "error",
           "-framerate", str(FPS), "-i", str(frames_dir / "f_%04d.jpg")]
    if audio.exists():
        cmd += ["-i", str(audio)]
    cmd += ["-vf", "scale=in_range=full:out_range=tv,format=yuv420p",
            "-threads", "2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-profile:v", "high", "-level", "4.1", "-movflags", "+faststart"]
    if audio.exists():
        cmd += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-shortest"]
    cmd += [str(args.out)]
    subprocess.run(cmd, check=True)
    if not args.keep_frames:
        shutil.rmtree(frames_dir)
    print(args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
