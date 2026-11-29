#!/usr/bin/env python3
"""Day 13 릴스 생성기 — 1080x1920 / 30fps / 21.5초.

    python3 reels/build_reels.py                 # frames -> mp4 (오디오는 build_audio.py)
    python3 reels/build_reels.py --frame 3.0     # 한 프레임 미리보기
    python3 reels/build_reels.py --poster        # 커버 이미지만

0.0 ~ 1.5   훅     "툴이 많으면 못 고른다" + 툴 0→1,281 + 컨텍스트 0→192.5%
1.5 ~ 4.5   전부 툴로  1,281개 → 384,931토큰 · 창 두 개 (공개 스펙 4종 비교)
4.5 ~ 8.0   이름 충돌  같은 이름으로 정규화되는 조작 2개 → 툴은 하나만 보인다
8.0 ~ 11.5  계획     hybrid 14개 · 17,516토큰 · 22.0배 · 덮은 조작 1,281
11.5 ~ 15.0 드리프트  state_reason null · petstore 118번째 photoUrls 없음
15.0 ~ 18.0 규칙     45종 · clean 100 통과 / bloated 54 보류 · 거짓 양성 0
18.0 ~ 19.5 한계     API 가 실제로 도는지는 재지 않는다
19.5 ~ 21.5 루프     첫 화면과 같은 문장·같은 0 에서 다시 시작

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

# ------------------------------------------------------------------- Safe Zone
SAFE_TOP = 390
SAFE_BOTTOM = 1220
SAFE_RIGHT_BELOW = 852
SAFE_RIGHT_Y = 900


def safe(x: int, y: int, size: int, text: str = "") -> None:
    width = text_w(text, size, "bold") if text else 0
    if y < SAFE_TOP:
        raise AssertionError(f"Safe Zone 위반: y={y} < {SAFE_TOP} ('{text}')")
    if y + size > SAFE_BOTTOM:
        raise AssertionError(f"Safe Zone 위반: y={y}+{size} > {SAFE_BOTTOM} ('{text}')")
    if y + size > SAFE_RIGHT_Y and x + width > SAFE_RIGHT_BELOW:
        raise AssertionError(f"Safe Zone 위반: 우측 버튼 영역 침범 x={x}+{width} ('{text}')")


def title_text(img, s, x, y, size, weight="black", fill=FG, **kw):
    safe(x, y, size, s)
    return paste_text(img, s, x, y, size, weight, fill, **kw)


def brand(img, right: str = "") -> None:
    paste_text(img, "1일 1스킬", 72, 398, 26, "extrabold", GREEN)
    w = text_w("1일 1스킬", 26, "extrabold")
    paste_text(img, "Day 13", 72 + w + 14, 400, 24, "semibold", DIM)
    if right:
        paste_text(img, right, SAFE_RIGHT_BELOW, 402, 22, "semibold", MUTED, anchor="rt")


def footer(img, text: str = "tool-budget · 규칙 45종 · 예산 툴 40개 · 20,000토큰") -> None:
    pill(img, (66, 1144, 852, 1198), (17, 23, 31), radius=27, alpha=235)
    paste_text(img, text, 90, 1158, 22, "semibold", (108, 122, 138))


def counter_value(u: float, target: float, dur: float = 1.1) -> int:
    return int(round(target * ease_out(u / dur)))


# ------------------------------------------------------------------- 장면
def scene_hook(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "MCP 툴을 전부 만들면", 72, 448, 27, "semibold", (128, 178, 210))
    title_text(img, "툴이 많으면", 66, 496, 80, "black", FG)
    title_text(img, "못 고른다", 66, 592, 80, "black", AMBER)

    tools = counter_value(u, 1281)
    paste_text(img, f"{tools:,}", 66, 726, 96, "black", FG)
    w = text_w(f"{tools:,}", 96, "black")
    paste_text(img, "개 툴", 66 + w + 14, 786, 34, "semibold", MUTED)

    pct = ease_out(u / 1.15) * 1.925
    bar(img, 66, 872, 760, 26, pct / 2.0, RED if pct > 1 else AMBER)
    paste_text(img, f"컨텍스트 창의 {pct * 100:.1f}%", 66, 916, 30, "black", RED if pct > 1 else AMBER)
    paste_text(img, "200,000토큰 창 · 툴 정의만으로", 66, 970, 25, "semibold", MUTED)

    paste_text(img, "GitHub REST 1,281개 조작을 그대로 옮기면", 70, 1042, 27, "semibold", DIM)
    footer(img)
    return img


def scene_all(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img, "4 SPECS")
    a = fade(u, 0.02, 0.22)
    b = fade(u, 0.38, 0.24)
    c = fade(u, 0.78, 0.26)
    d = fade(u, 1.14, 0.26)

    paste_text(img, "전부 툴로 만들면", 70, 450, 28, "semibold", GREEN, alpha=a)
    title_text(img, "1,281개 → 1,281개", 66, 496, 62, "black", FG, alpha=a)

    rows = (("Petstore", 19, 0.008, GREEN), ("Spotify", 88, 0.106, AMBER), ("GitHub", 1281, 1.925, RED))
    y = 630
    for name, count, share, tone in rows:
        paste_text(img, name, 70, y, 26, "semibold", MUTED, alpha=b)
        paste_text(img, f"{count:,}개 · {share * 100:.1f}%", 852, y, 26, "semibold", tone,
                   anchor="rt", alpha=b)
        bar(img, 70, y + 44, 782, 16, share / 2.0, tone, alpha=b)
        y += 106

    card(img, (60, 960, 852, 1090), fill=(16, 12, 14), edge=(70, 44, 46), radius=18, width=2, alpha=int(240 * c))
    paste_text(img, "384,931토큰", 84, 978, 44, "black", RED, alpha=c)
    paste_text(img, "200,000토큰 창 두 개가 필요하다", 84, 1036, 26, "semibold", (255, 170, 158), alpha=c)

    paste_text(img, "19개는 괜찮고, 88개부터 넘친다", 70, 1110, 24, "semibold", DIM, alpha=d)
    footer(img, "공개 스펙 4종 실측 — 19 · 20 · 88 · 1,281 조작")
    return img


def scene_collision(u: float) -> Image.Image:
    img = WARM.copy()
    brand(img, "NAME")
    a = fade(u, 0.02, 0.22)
    b = fade(u, 0.36, 0.24)
    c = fade(u, 0.74, 0.26)
    d = fade(u, 1.12, 0.26)

    paste_text(img, "이름이 같아지면", 70, 450, 28, "semibold", (255, 170, 150), alpha=a)
    title_text(img, "툴은 하나만", 66, 496, 62, "black", FG, alpha=a)
    title_text(img, "보인다", 66, 570, 62, "black", AMBER, alpha=a)

    card(img, (56, 666, 852, 872), fill=TERM, edge=(62, 46, 46), radius=16, width=2, alpha=int(255 * b))
    paste_text(img, "PATCH /orgs/{org}/properties/schema", 82, 684, 24, "bold", (226, 210, 210), alpha=b)
    paste_text(img, "PUT   /orgs/{org}/properties/schema/{name}", 82, 724, 24, "bold", (226, 210, 210), alpha=b)
    paste_text(img, "스펙의 operationId 는 한 글자만 다르다", 82, 768, 21, "semibold", MUTED, alpha=b)
    paste_text(img, "…-organization-definitions / …-definition", 82, 800, 21, "semibold", (255, 170, 158), alpha=b)
    paste_text(img, "→ 64자에서 잘리면 둘 다 같은 이름", 82, 832, 21, "semibold", (255, 200, 190), alpha=b)

    paste_text(img, "정규화한 이름이 같다", 70, 900, 30, "black", RED, alpha=c)
    paste_text(img, "클라이언트에는 툴이 하나만 보인다", 70, 952, 26, "semibold", MUTED, alpha=c)

    card(img, (56, 1024, 852, 1124), fill=(14, 19, 27), edge=(48, 62, 80), radius=16, width=2, alpha=int(240 * d))
    paste_text(img, "막는 규칙 3종 — 툴 수 · 토큰 · 이름", 84, 1052, 26, "semibold", AMBER, alpha=d)
    paste_text(img, "GitHub 스펙에서 실제로 걸린 것", 84, 1090, 22, "semibold", (170, 190, 210), alpha=d)
    footer(img, "tool-name-collision — 막음 7종 중 하나")
    return img


def scene_plan(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img, "PLAN")
    a = fade(u, 0.02, 0.22)
    b = fade(u, 0.34, 0.24)
    c = fade(u, 0.72, 0.26)
    d = fade(u, 1.08, 0.26)

    paste_text(img, "예산 안에서 고른다", 70, 450, 28, "semibold", GREEN, alpha=a)
    title_text(img, "14개로 줄인다", 66, 496, 64, "black", FG, alpha=a)

    paste_text(img, "22.0배", 66, 610, 88, "black", GREEN, alpha=b)
    paste_text(img, "17,516토큰 · 창의 8.8%", 70, 716, 30, "black", (190, 230, 210), alpha=b)

    paste_text(img, "전부 툴로", 70, 800, 24, "semibold", MUTED, alpha=c)
    bar(img, 70, 838, 782, 18, 1.0, RED, alpha=c)
    paste_text(img, "384,931토큰 · 1,281개", 70, 864, 24, "semibold", (255, 160, 146), alpha=c)

    paste_text(img, "hybrid", 70, 930, 24, "semibold", MUTED, alpha=d)
    bar(img, 70, 968, 782, 18, 17516 / 384931, GREEN, alpha=d)
    paste_text(img, "17,516토큰 · 14개", 70, 994, 24, "semibold", GREEN, alpha=d)

    paste_text(img, "덮은 조작 1,281 · 타입 남은 조작 12", 70, 1066, 26, "semibold", FG, alpha=d)
    paste_text(img, "메타툴은 2개지만 타입은 0개 — 이름 1,281개가 값이다", 70, 1108, 22, "semibold", DIM, alpha=d)
    footer(img, "plan_surface auto — 22.0배 가벼움 · 잃은 조작 0")
    return img


def scene_drift(u: float) -> Image.Image:
    img = COOL.copy()
    brand(img, "DRIFT")
    a = fade(u, 0.02, 0.22)
    b = fade(u, 0.36, 0.24)
    c = fade(u, 0.76, 0.26)
    d = fade(u, 1.12, 0.26)

    paste_text(img, "응답과 스펙을 맞대면", 70, 450, 27, "semibold", CYAN, alpha=a)
    title_text(img, "스펙이 낡았다", 66, 496, 64, "black", FG, alpha=a)

    card(img, (56, 606, 852, 790), fill=TERM, edge=(40, 62, 66), radius=16, width=2, alpha=int(255 * b))
    paste_text(img, "issues/list-for-repo", 82, 624, 24, "semibold", MUTED, alpha=b)
    paste_text(img, "state_reason: null", 82, 662, 34, "bold", (226, 226, 236), alpha=b)
    paste_text(img, "스펙 enum — completed · reopened · not_planned · duplicate", 82, 716, 21, "semibold",
               (255, 170, 158), alpha=b)
    paste_text(img, "nullable 선언이 없다 · 이슈 2건 중 2건", 82, 750, 21, "semibold", MUTED, alpha=b)

    paste_text(img, "Petstore 는 118번째 개체에", 70, 830, 26, "semibold", MUTED, alpha=c)
    paste_text(img, "photoUrls 가 없다 — 필수인데", 70, 876, 26, "semibold", MUTED, alpha=c)
    paste_text(img, "tags[0] 이 객체가 아니라 문자열", 70, 922, 26, "semibold", MUTED, alpha=c)

    paste_text(img, "어긋난 자리 4곳", 70, 1016, 34, "black", YELLOW, alpha=d)
    paste_text(img, "고칠 곳은 보통 스펙이다 — 응답을 조작하지 않는다", 70, 1072, 23, "semibold", DIM, alpha=d)
    footer(img, "살아 있는 응답 3건 · 노드 761개 대조")
    return img


def scene_rules(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img, "45 RULES")
    a = fade(u, 0.02, 0.22)
    b = fade(u, 0.28, 0.24)
    c = fade(u, 0.60, 0.24)
    d = fade(u, 0.94, 0.24)

    paste_text(img, "이름 · 중복 · 계약 · 표면", 70, 450, 27, "semibold", GREEN, alpha=a)
    title_text(img, "규칙 45종", 66, 496, 68, "black", FG, alpha=a)

    paste_text(img, "깨끗한 스펙 — clean.json", 74, 602, 25, "semibold", MUTED, alpha=b)
    paste_text(img, "100", 74, 638, 52, "black", GREEN, alpha=b)
    paste_text(img, "/ 100 · 통과 · 걸린 규칙 0", 74 + text_w("100", 52, "black") + 12, 660, 23, "semibold",
               DIM, alpha=b)
    bar(img, 74, 708, 760, 16, 1.0, GREEN, alpha=b)

    paste_text(img, "나쁜 스펙 — bloated.json", 74, 766, 25, "semibold", MUTED, alpha=c)
    paste_text(img, "54", 74, 802, 52, "black", RED, alpha=c)
    paste_text(img, "/ 100 · 보류 · 22종 걸림", 74 + text_w("54", 52, "black") + 12, 824, 23, "semibold",
               DIM, alpha=c)
    bar(img, 74, 872, 760, 16, 0.54, RED, alpha=c)

    card(img, (56, 926, 852, 1030), fill=(14, 19, 27), edge=(48, 62, 80), radius=16, width=2, alpha=int(240 * d))
    paste_text(img, "규칙마다 '문제 아닌 때'를 적는다", 84, 948, 25, "semibold", (190, 214, 236), alpha=d)
    paste_text(img, "PATCH 본문 · 작은 목록 · horizon 같은 예외", 84, 988, 22, "semibold", MUTED, alpha=d)

    paste_text(img, "거짓 양성 0", 70, 1064, 34, "black", YELLOW, alpha=d)
    footer(img, "clean 100/100 통과 · bloated 54/100 보류")
    return img


def scene_limits(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img, "HONEST")
    a = fade(u, 0.02, 0.22)
    b = fade(u, 0.26, 0.24)

    paste_text(img, "tool-budget 이 지키는 것", 70, 452, 27, "semibold", BLUE, alpha=a)
    title_text(img, "API 가 실제로", 66, 500, 54, "black", FG, alpha=a)
    title_text(img, "도는지는 모른다", 66, 566, 54, "black", AMBER, alpha=a)

    paste_text(img, "스펙의 선언과 넘겨준 응답만 본다", 74, 664, 26, "semibold", MUTED, alpha=b)
    paste_text(img, "호출 빈도는 스펙에 없다 — 추정하지 않는다", 74, 714, 26, "semibold", MUTED, alpha=b)
    paste_text(img, "모델의 툴 선택 정확도는 계산이 아니다", 74, 764, 26, "semibold", MUTED, alpha=b)
    footer(img, "읽기 전용 · 스펙을 고치지 않는다 · 툴을 등록하지 않는다")
    return img


def scene_loop(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "MCP 툴을 전부 만들면", 72, 448, 27, "semibold", (128, 178, 210))
    title_text(img, "툴이 많으면", 66, 496, 80, "black", FG)
    title_text(img, "못 고른다", 66, 592, 80, "black", AMBER)
    paste_text(img, "0", 66, 726, 96, "black", FG)
    paste_text(img, "개 툴", 66 + text_w("0", 96, "black") + 14, 786, 34, "semibold", MUTED)
    bar(img, 66, 872, 760, 26, 0.0, RED)
    paste_text(img, "컨텍스트 창의 0.0%", 66, 916, 30, "black", AMBER)
    paste_text(img, "200,000토큰 창 · 툴 정의만으로", 66, 970, 25, "semibold", MUTED)
    paste_text(img, "GitHub REST 1,281개 조작을 그대로 옮기면", 70, 1042, 27, "semibold", DIM)
    footer(img)
    return img


SCENES = [
    (0.0, 1.5, scene_hook),
    (1.5, 4.5, scene_all),
    (4.5, 8.0, scene_collision),
    (8.0, 11.5, scene_plan),
    (11.5, 15.0, scene_drift),
    (15.0, 18.0, scene_rules),
    (18.0, 19.5, scene_limits),
    (19.5, DUR, scene_loop),
]


def scene_at(t: float) -> Image.Image:
    for start, end, builder in SCENES:
        if start <= t < end:
            return builder(t - start)
    return SCENES[-1][2](t - SCENES[-1][0])


CUTS = [int(round(x * FPS)) for x in (1.5, 4.5, 8.0, 11.5, 15.0, 18.0, 19.5)]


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
    paste_text(img, "GitHub REST 전부 툴로 만들면", 72, 448, 27, "semibold", (128, 178, 210))
    paste_text(img, "툴 1,281개", 68, 496, 82, "black", FG)
    paste_text(img, "384,931토큰", 68, 592, 76, "black", RED)
    paste_text(img, "창의 192.5% — 대화가 끝난다", 72, 700, 32, "black", AMBER)
    card(img, (60, 780, 852, 960), fill=(14, 19, 27), edge=(48, 62, 80), radius=20, width=2)
    paste_text(img, "hybrid 로 줄이면", 84, 802, 24, "semibold", MUTED)
    paste_text(img, "14개 · 17,516토큰", 84, 836, 48, "black", GREEN)
    paste_text(img, "22.0배 가벼움 · 덮은 조작 1,281", 84, 902, 24, "semibold", (170, 210, 190))
    paste_text(img, "tool-budget · 규칙 45종", 72, 1000, 30, "black", (150, 226, 202))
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
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "reels-day13.mp4"))
    parser.add_argument("--audio", default=str(Path(__file__).resolve().parent.parent / "reels-day13-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    parser.add_argument("--start-frame", type=int, default=None)
    parser.add_argument("--end-frame", type=int, default=None)
    args = parser.parse_args(argv)

    here = Path(__file__).resolve().parent
    base = here.parent

    if args.poster:
        path = base / "reels-day13-poster.png"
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
    build_poster().save(base / "reels-day13-poster.png")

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
