#!/usr/bin/env python3
"""Day 14 릴스 생성기 — 1080x1920 / 30fps / 21.5초.

    python3 reels/build_reels.py                 # frames -> mp4 (오디오는 build_audio.py)
    python3 reels/build_reels.py --frame 3.0     # 한 프레임 미리보기
    python3 reels/build_reels.py --poster        # 커버 이미지만

0.0 ~ 1.5   훅     "조언 0건" → 1.5초 안에 "23건" 으로 뒤집힌다 (조회 전 → 후)
1.5 ~ 4.5   판정   portfolio-app 12개 → 막음 3 · request 는 고칠 버전이 없다
4.5 ~ 8.0   라이선스 MIT 프로젝트에 GPL-3.0-or-later 한 줄 → 배포하면 소스 공개 의무
8.0 ~ 11.5  공급망 node-sass 설치 훅 3개 · lodahs ≈ lodash (편집 거리 1)
11.5 ~ 15.0 다음 버전 axios 0.21.4 → 조언이 말하는 수정 0.28.0 · 같은 major 0.34.0
15.0 ~ 18.0 규칙   46종 · 예제 4종 92 / 97 / 99 / 82
18.0 ~ 19.5 한계   코드는 읽지 않는다 · lockfile 은 안 읽는다 · 악성 판정 아님
19.5 ~ 21.5 루프   첫 화면과 같은 0 에서 다시 시작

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
    paste_text(img, "Day 14", 72 + w + 14, 400, 24, "semibold", DIM)
    if right:
        paste_text(img, right, SAFE_RIGHT_BELOW, 402, 22, "semibold", MUTED, anchor="rt")


def footer(img, text: str = "dep-guard · 규칙 46종 · 설치 전에 라이선스·취약점·설치 훅") -> None:
    pill(img, (66, 1144, 852, 1198), (17, 23, 31), radius=27, alpha=235)
    paste_text(img, text, 90, 1158, 22, "semibold", (108, 122, 138))


def counter_value(u: float, target: float, dur: float = 1.1) -> int:
    return int(round(target * ease_out(u / dur)))


# ------------------------------------------------------------------- 장면
def scene_hook(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    put(img, "axios 0.21.4 — 취약점 조언", 72, 448, 27, "semibold", (128, 178, 210))
    title_text(img, "0건이면", 66, 496, 78, "black", FG)
    title_text(img, "안전한 거다?", 66, 590, 78, "black", AMBER)

    value = counter_value(u, 23, 0.55)
    flip = ease_out((u - 0.55) / 0.35)
    tone = RED if value > 0 else GREEN
    put(img, f"{value}", 66, 706, 100, "black", tone)
    w = text_w(f"{value}", 100, "black")
    put(img, "건", 66 + w + 12, 772, 34, "semibold", MUTED)

    label = "OSV 에 물어보기 전" if value < 23 else "OSV 에 물어본 뒤 — 23건"
    put(img, label, 70, 862, 26, "semibold", DIM if value < 23 else (150, 170, 190))
    bar(img, 66, 906, 760, 24, (value / 23) * 0.96, RED if value else GREEN)
    line = f"조회 {min(value, 23)}건 · 고친 버전 0.28.0" if value else "아직 조회하지 않음"
    put(img, line, 66, 950, 28, "black", (255, 176, 164) if value else (140, 152, 168))

    put(img, "‘0건’은 사실이 아니라 '안 물어봤다'였다", 70, 1030, 26, "semibold", (150, 170, 190), alpha=flip)
    footer(img, "dep-guard — 설치 전에 재는 도구 · Day 14")
    return img


def scene_verdict(u: float) -> Image.Image:
    img = WARM.copy()
    brand(img, "VERDICT")
    a = fade(u, 0.02, 0.22)
    b = fade(u, 0.36, 0.24)
    c = fade(u, 0.74, 0.26)
    d = fade(u, 1.12, 0.26)

    put(img, "package.json 한 장", 70, 450, 28, "semibold", (255, 176, 158), alpha=a)
    title_text(img, "12개 중 3개가", 66, 496, 62, "black", FG, alpha=a)
    title_text(img, "설치를 막는다", 66, 570, 62, "black", RED, alpha=a)

    put(img, "의존성", 74, 672, 24, "semibold", MUTED, alpha=b)
    put(img, "12", 74, 702, 54, "black", FG, alpha=b)
    put(img, "막음 3 · 주의 19 · 참고 21", 74, 772, 26, "semibold", (255, 180, 164), alpha=b)
    bar(img, 74, 818, 760, 18, 3 / 12, RED, alpha=b)

    card(img, (56, 872, 852, 1010), fill=TERM, edge=(70, 46, 46), radius=16, width=2, alpha=int(255 * c))
    put(img, "request 2.88.2", 82, 892, 26, "bold", (236, 220, 220), alpha=c)
    put(img, "고칠 버전이 없는 조언 1건 + deprecated", 82, 934, 23, "semibold", (255, 170, 158), alpha=c)
    put(img, "axios 0.21.4 — 조언 23건 · 가장 가까운 수정 0.28.0", 82, 972, 22, "semibold", MUTED, alpha=c)

    put(img, "설치 12줄이 들고 오는 것을 세면 이렇게 된다", 70, 1050, 25, "semibold", DIM, alpha=d)
    footer(img, "portfolio-app · 스냅샷 12/12 · 340회 규칙 판정")
    return img


def scene_license(u: float) -> Image.Image:
    img = COOL.copy()
    brand(img, "LICENSE")
    a = fade(u, 0.02, 0.22)
    b = fade(u, 0.36, 0.24)
    c = fade(u, 0.76, 0.26)
    d = fade(u, 1.12, 0.26)

    put(img, "라이선스가 MIT 여도", 70, 450, 28, "semibold", CYAN, alpha=a)
    title_text(img, "한 줄이면", 66, 496, 64, "black", FG, alpha=a)
    title_text(img, "배포할 수 없다", 66, 570, 64, "black", AMBER, alpha=a)

    card(img, (56, 666, 852, 828), fill=TERM, edge=(40, 62, 66), radius=16, width=2, alpha=int(255 * b))
    put(img, "ansible == 2.9.0", 82, 686, 26, "bold", (222, 236, 238), alpha=b)
    put(img, "GPL-3.0-or-later — 강한 카피레프트", 82, 730, 30, "black", (150, 232, 236), alpha=b)
    put(img, "MIT 프로젝트가 이걸 배포물에 넣으면", 82, 778, 22, "semibold", MUTED, alpha=b)

    rows = (("MIT · Apache · BSD", "허용", GREEN),
            ("GPL · LGPL · MPL", "확인", AMBER),
            ("AGPL · SSPL · BUSL", "막음", RED))
    y = 856
    for name, label, tone in rows:
        put(img, name, 74, y, 25, "semibold", (200, 220, 232), alpha=c)
        put(img, label, 810, y, 25, "black", tone, anchor="rt", alpha=c)
        y += 52

    put(img, "계열 8가지로 나누고, 식(AND/OR/WITH)은 그대로 읽는다", 70, 1042, 23, "semibold", DIM, alpha=d)
    put(img, "(MIT OR GPL-3.0-only) → MIT 쪽을 고를 수 있다", 70, 1084, 23, "semibold", (170, 210, 220), alpha=d)
    footer(img, "SPDX 식 해석 · 정책은 allow/block 목록으로 덮어쓴다")
    return img


def scene_supply(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img, "SUPPLY")
    a = fade(u, 0.02, 0.22)
    b = fade(u, 0.34, 0.24)
    c = fade(u, 0.72, 0.26)
    d = fade(u, 1.08, 0.26)

    put(img, "취약점이 없어도", 70, 450, 28, "semibold", (170, 200, 255), alpha=a)
    title_text(img, "설치가 코드를", 66, 496, 62, "black", FG, alpha=a)
    title_text(img, "실행한다", 66, 570, 62, "black", BLUE, alpha=a)

    card(img, (56, 664, 852, 806), fill=TERM, edge=(44, 58, 84), radius=16, width=2, alpha=int(255 * b))
    put(img, "node-sass 4.14.1", 82, 682, 26, "bold", (226, 230, 244), alpha=b)
    put(img, "install · postinstall · prepublish", 82, 724, 24, "semibold", (255, 170, 158), alpha=b)
    put(img, "설치하는 순간 돌아가는 훅 3개", 82, 766, 22, "semibold", MUTED, alpha=b)

    put(img, "이름이 한 글자 다르면", 70, 850, 26, "semibold", MUTED, alpha=c)
    card(img, (56, 892, 852, 1010), fill=(14, 19, 27), edge=(48, 62, 80), radius=16, width=2, alpha=int(240 * c))
    put(img, "lodahs  ≈  lodash", 82, 912, 32, "black", (200, 220, 240), alpha=c)
    put(img, "편집 거리 1 · 인기 이름에 없음 → 설치 전 확인", 82, 962, 22, "semibold", (255, 190, 170), alpha=c)

    put(img, "인기 이름 255개 자기 점검 거짓 양성 0", 70, 1044, 24, "semibold", (170, 230, 200), alpha=d)
    put(img, "심어 둔 오타 6개는 6개 다 잡았다", 70, 1086, 24, "semibold", DIM, alpha=d)
    footer(img, "정적 검사 — 스크립트를 실행해 보지는 않는다")
    return img


def scene_upgrade(u: float) -> Image.Image:
    img = GREENBG.copy()
    brand(img, "UPGRADE")
    a = fade(u, 0.02, 0.22)
    b = fade(u, 0.34, 0.24)
    c = fade(u, 0.72, 0.26)
    d = fade(u, 1.08, 0.26)

    put(img, "그래서 어디로 올리나", 70, 450, 28, "semibold", (150, 226, 190), alpha=a)
    title_text(img, "0.21.4 → 0.28.0", 62, 496, 58, "black", FG, alpha=a)

    put(img, "조언이 직접 말하는 첫 수정 버전", 70, 596, 24, "semibold", MUTED, alpha=b)
    bar(img, 70, 640, 760, 18, 0.38, GREEN, alpha=b)
    put(img, "0.28.0 (스냅샷에 없음 — 받아서 확인)", 70, 668, 22, "semibold", (190, 230, 210), alpha=b)

    put(img, "같은 major 안에서 안전한 것", 70, 736, 24, "semibold", MUTED, alpha=c)
    put(img, "0.34.0 · 0.35.0", 70, 772, 34, "black", GREEN, alpha=c)
    put(img, "major 를 넘으면 1.21.1 — API 가 바뀐다", 70, 828, 24, "semibold", (190, 220, 205), alpha=c)

    card(img, (56, 900, 852, 1010), fill=(11, 20, 17), edge=(44, 78, 60), radius=16, width=2, alpha=int(240 * d))
    put(img, "request 는 없다", 82, 920, 28, "black", (255, 176, 164), alpha=d)
    put(img, "고칠 버전이 없는 조언 → 패키지를 바꾸거나 위험을 문서로", 82, 966, 21, "semibold", MUTED, alpha=d)

    put(img, "덜 깨지는 순서로 후보를 준다", 70, 1040, 25, "semibold", DIM, alpha=d)
    footer(img, "upgrade_path — 조언·라이선스·deprecated 를 모두 피하는 버전")
    return img


def scene_rules(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img, "46 RULES")
    a = fade(u, 0.02, 0.22)
    b = fade(u, 0.26, 0.24)
    c = fade(u, 0.56, 0.24)
    d = fade(u, 0.88, 0.24)

    put(img, "라이선스 · 취약점 · 유지보수 · 공급망", 70, 450, 26, "semibold", GREEN, alpha=a)
    title_text(img, "규칙 46종", 66, 496, 68, "black", FG, alpha=a)

    rows = (("portfolio-app", 92, "막음", RED),
            ("neutral-app", 97, "막음", RED),
            ("py-service", 99, "보류", AMBER),
            ("legacy", 82, "막음", RED))
    y = 600
    for name, score, verdict, tone in rows:
        put(img, name, 74, y, 24, "semibold", MUTED, alpha=b)
        put(img, f"{score}", 790, y - 8, 40, "black", tone, anchor="rt", alpha=b)
        put(img, verdict, 846, y + 4, 20, "semibold", DIM, anchor="rt", alpha=b)
        bar(img, 74, y + 48, 770, 12, score / 100, tone, alpha=b)
        y += 86

    card(img, (56, 950, 852, 1046), fill=(14, 19, 27), edge=(48, 62, 80), radius=16, width=2, alpha=int(240 * c))
    put(img, "모르면 '모른다'고 말한다", 84, 970, 26, "semibold", (190, 214, 236), alpha=c)
    put(img, "스냅샷 없음 → 막음 · OSV 미조회 → 주의", 84, 1008, 22, "semibold", MUTED, alpha=c)

    put(img, "모든 규칙에 ‘문제 아닌 때’가 적혀 있다", 70, 1070, 23, "semibold", DIM, alpha=d)
    footer(img, "예제 4종 실측 · 네트워크 없이 20~48ms")
    return img


def scene_limits(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img, "HONEST")
    a = fade(u, 0.02, 0.22)
    b = fade(u, 0.22, 0.24)

    put(img, "dep-guard 가 지키는 것", 70, 452, 27, "semibold", BLUE, alpha=a)
    title_text(img, "코드는 읽지", 66, 500, 54, "black", FG, alpha=a)
    title_text(img, "않는다", 66, 566, 54, "black", AMBER, alpha=a)

    put(img, "설치 훅이 있다는 사실까지만 말한다", 74, 664, 26, "semibold", MUTED, alpha=b)
    put(img, "lockfile 안의 하위 의존성은 세지 않는다", 74, 712, 26, "semibold", MUTED, alpha=b)
    put(img, "이름이 비슷한 것은 악성 판정이 아니다", 74, 760, 26, "semibold", MUTED, alpha=b)

    card(img, (56, 850, 852, 1046), fill=(15, 20, 28), edge=(48, 62, 80), radius=18, width=2, alpha=int(240 * b))
    put(img, "확인한 것", 84, 872, 22, "black", GREEN, alpha=b)
    put(img, "메타데이터 · OSV 조언 · deps.dev 라이선스", 84, 904, 22, "semibold", (190, 214, 236), alpha=b)
    put(img, "확인하지 못한 것", 84, 954, 22, "black", AMBER, alpha=b)
    put(img, "코드 내용 · lockfile · 법률 해석", 84, 986, 22, "semibold", (190, 214, 236), alpha=b)
    footer(img, "읽기 전용 · 설치하지 않는다 · 검사 중 네트워크 없음")
    return img


def scene_loop(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    put(img, "axios 0.21.4 — 취약점 조언", 72, 448, 27, "semibold", (128, 178, 210))
    title_text(img, "0건이면", 66, 496, 78, "black", FG)
    title_text(img, "안전한 거다?", 66, 590, 78, "black", AMBER)
    put(img, "0", 66, 706, 100, "black", GREEN)
    w = text_w("0", 100, "black")
    put(img, "건", 66 + w + 12, 772, 34, "semibold", MUTED)
    put(img, "OSV 에 물어보기 전", 70, 862, 26, "semibold", DIM)
    bar(img, 66, 906, 760, 24, 0.0, GREEN)
    put(img, "아직 조회하지 않음", 66, 950, 28, "black", (140, 152, 168))
    put(img, "‘0건’은 사실이 아니라 '안 물어봤다'였다", 70, 1030, 26, "semibold", (150, 170, 190), alpha=0.0)
    footer(img, "dep-guard — 설치 전에 재는 도구 · Day 14")
    return img


SCENES = [
    (0.0, 1.5, scene_hook),
    (1.5, 4.5, scene_verdict),
    (4.5, 8.0, scene_license),
    (8.0, 11.5, scene_supply),
    (11.5, 15.0, scene_upgrade),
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
    put(img, "새 패키지, 설치 전에", 72, 448, 27, "semibold", (128, 178, 210))
    put(img, "조언 0건", 68, 496, 78, "black", FG)
    put(img, "23건", 68, 584, 82, "black", RED)
    put(img, "‘없다’와 ‘안 물어봤다’는 다르다", 72, 692, 30, "black", AMBER)
    card(img, (60, 772, 852, 944), fill=(14, 19, 27), edge=(48, 62, 80), radius=20, width=2)
    put(img, "dep-guard — 규칙 46종", 84, 794, 24, "semibold", MUTED)
    put(img, "라이선스 · 취약점 · 설치 훅", 84, 828, 34, "black", (190, 230, 210))
    put(img, "이름 거리 · 핀 고정 · 다음 안전 버전", 84, 886, 24, "semibold", (150, 180, 200))
    put(img, "OSV × npm registry", 72, 986, 28, "black", (150, 226, 202))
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
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "reels-day14.mp4"))
    parser.add_argument("--audio", default=str(Path(__file__).resolve().parent.parent / "reels-day14-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    parser.add_argument("--start-frame", type=int, default=None)
    parser.add_argument("--end-frame", type=int, default=None)
    args = parser.parse_args(argv)

    here = Path(__file__).resolve().parent
    base = here.parent

    if args.poster:
        path = base / "reels-day14-poster.png"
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
    build_poster().save(base / "reels-day14-poster.png")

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
