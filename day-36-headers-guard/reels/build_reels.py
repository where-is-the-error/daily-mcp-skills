#!/usr/bin/env python3
"""Day 36 릴스 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                # 프레임 → reels-day36.mp4
    python3 reels/build_reels.py --frame 3.2    # 한 프레임 미리보기
    python3 reels/build_reels.py --poster       # 커버 이미지

0.0 ~ 1.6   훅     "CSP 넣었다고 안전?" / 브라우저가 읽는 건 따로다 + 판정 0 → 100 (첫 프레임부터)
1.6 ~ 5.6   원리   폴백(script-src-elem→script-src→default-src) · nonce 가 unsafe-inline 을 무시 · 정책 교집합
5.6 ~ 9.6   실측   실제 79곳: 통과 0 · 주의 19 · 보류 60 · CSP 없음 34 · unsafe-inline 15 · 쿠키 Secure 누락 20곳 · 대조 불일치 0
9.6 ~ 13.6  위험   unsafe-inline 스크립트 · 세션 쿠키 Secure/HttpOnly 누락 · ACAO * + credentials
13.6 ~ 16.4 고치기 before 0/100 → after 100/100 · 자동 10 + 사람 CSP 1 · 해결 26 · 남은 참고 6
16.4 ~ 18.2 한계   판정하지 않는 것 · 규칙 116 · 툴 21 · 테스트 365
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

# 실측값 (work/corpus-report.json · work/crosscheck.json, 2026-12-22 KST)
SITES_TRY, SITES_OK = 80, 79
PASS, WARN, HOLD = 0, 19, 60
MEDIAN_SCORE = 28
CSP_PRESENT, CSP_MISSING, CSP_UNSAFE_INLINE, CSP_UNSAFE_EVAL = 42, 34, 15, 27
HSTS_PRESENT, HSTS_1Y, HSTS_SUB = 60, 53, 38
COOKIE_LINES, COOKIE_SITES, COOKIE_NOSECURE, COOKIE_NOHOST = 153, 50, 20, 5
CSP_POLICIES, CSP_DIRECTIVES = 43, 435
COOKIE_COMPARED, COOKIE_FIELDS, COOKIE_EXCLUDED = 136, 952, 17
BEFORE_SCORE, AFTER_SCORE, RESOLVED, REMAIN = 0, 100, 26, 6
RULES, TOOLS, TESTS = 116, 21, 365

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


def dust(img, seed: int = 36) -> Image.Image:
    rnd = random.Random(seed)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(110):
        x, y = rnd.randrange(0, W), rnd.randrange(0, H)
        r = rnd.choice((1, 1, 2))
        a = rnd.randrange(8, 26)
        d.ellipse((x, y, x + r, y + r), fill=(210, 230, 240, a))
    return Image.alpha_composite(img, layer)


def brand(img, day: str = "Day 36") -> None:
    w = paste_text(img, "1일 1스킬", 72, 398, 26, "extrabold", GREEN)
    paste_text(img, day, 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "headers-guard · 배포 전에 브라우저처럼 읽는다"):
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
    paste_text(img, '"CSP 넣었다고 안전?"', 72, 446, 38, "bold", MUTED)
    paste_text(img, "브라우저가 읽는 건 따로다", 70, 492, 58, "black", FG)
    paste_text(img, "폴백·nonce·교집합을 계산해야 안다", 72, 580, 30, "bold", RED)
    rounded(img, (72, 646, 944, 890), (15, 21, 30), radius=26, width=2, alpha=240, outline=EDGE)
    paste_text(img, "판정", 96, 662, 24, "bold", MUTED)
    paste_text(img, "0", 96, 696, 72, "black", RED)
    paste_text(img, "100", 632, 696, 72, "black", GREEN)
    arrow_x = 96 + text_width("0", 72, "black") + 26
    d = ImageDraw.Draw(img)
    d.line((arrow_x, 736, 596, 736), fill=MUTED + (220,), width=6)
    d.polygon([(608, 736), (586, 722), (586, 750)], fill=MUTED + (220,))
    bar(img, 96, 790, 760, 26, 1.0, GREEN)
    paste_text(img, "before 0/100 보류 → after 100/100 통과 · 해결 32개", 96, 836, 24,
               "semibold", FG)
    badge(img, 72, 912, "고친 헤더는 스스로 다시 잰다", CYAN)
    paste_text(img, "규칙 116종 · 실제 79곳 사이트 실측", 72, 976, 26, "semibold", MUTED)
    paste_text(img, "실측 통과 0 · 주의 19 · 보류 60", 72, 1020, 24, "bold", FG)
    footer()(img)
    return img


def scene_principle(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "브라우저는 헤더를", 72, 438, 38, "black", FG, alpha=fade(u, 0))
    paste_text(img, "그대로 믿지 않는다", 72, 484, 44, "black", GREEN, alpha=fade(u, 0.08))
    paste_text(img, "지시어가 없으면 폴백을 따라가고, 정책 여럿이면 모두 만족해야 한다",
               72, 546, 20, "semibold", MUTED, alpha=fade(u, 0.14))
    rows = [
        ("#1 폴백", "script-src-elem → script-src → default-src", GREEN),
        ("#2 nonce", "nonce·해시가 있으면 'unsafe-inline' 무시", CYAN),
        ("#3 교집합", "정책 2개면 둘 다 만족해야 허용 · 없으면 제한 없음", AMBER),
    ]
    for index, (label, fact, color) in enumerate(rows):
        top = 588 + index * 78
        a = fade(u, 0.2 + index * 0.1)
        rounded(img, (72, top, 944, top + 68), (18, 25, 34), radius=18, width=2,
                alpha=int(235 * a), outline=tuple(color))
        paste_text(img, label, 94, top + 18, 24, "extrabold", color, alpha=a)
        paste_text(img, fact, 252, top + 20, 20, "semibold", FG, alpha=a)
    a3 = fade(u, 0.52)
    paste_text(img, "폴백이 없는 지시어도 있다", 72, 836, 28, "bold", FG, alpha=a3)
    paste_text(img, "frame-ancestors · base-uri · form-action — 없으면 제한 없음", 72, 876, 22,
               "semibold", CYAN, alpha=a3)
    a4 = fade(u, 0.66)
    rounded(img, (72, 918, 852, 1014), (18, 26, 34), radius=20, width=2, alpha=int(230 * a4))
    paste_text(img, "CSP 한 줄을 그대로 세지 않는다 — 유효 지시어를 계산한다", 96, 932, 21,
               "semibold", FG, alpha=a4)
    paste_text(img, "모르는 것은 통과로 바꾸지 않는다 (보류 또는 참고로 표시)", 96, 968, 21,
               "semibold", AMBER, alpha=a4)
    footer()(img)
    return img


def scene_measure(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, f"실제 {SITES_OK}곳에서 받은 헤더", 72, 442, 42, "black", FG, alpha=fade(u, 0))
    paste_text(img, f"2026-12-22 · {SITES_TRY}곳 시도 {SITES_OK}곳 응답 · 헤더 원문은 저장소에 안 넣음",
               72, 498, 20, "semibold", MUTED, alpha=fade(u, 0.08))
    rows = [
        ("실사이트", f"통과 {PASS} · 주의 {WARN} · 보류 {HOLD} · 점수 중앙 {MEDIAN_SCORE}", GREEN),
        ("CSP", f"있음 {CSP_PRESENT} · 없음 {CSP_MISSING} · unsafe-inline {CSP_UNSAFE_INLINE} · unsafe-eval {CSP_UNSAFE_EVAL}", AMBER),
        ("HSTS", f"있음 {HSTS_PRESENT} · 1년+ {HSTS_1Y} · includeSubDomains {HSTS_SUB}", BLUE),
        ("쿠키", f"{COOKIE_LINES}줄({COOKIE_SITES}곳) · Secure 누락 {COOKIE_NOSECURE}곳 · 세션 HttpOnly 누락 {COOKIE_NOHOST}곳", CYAN),
    ]
    for index, (label, value, color) in enumerate(rows):
        top = 548 + index * 66
        a = fade(u, 0.12 + index * 0.06)
        paste_text(img, label, 72, top + 6, 25, "semibold", MUTED, alpha=a)
        paste_text(img, value, 208, top, 22, "bold", color, alpha=a)
    a2 = fade(u, 0.45)
    rounded(img, (72, 824, 852, 1088), CARD, radius=22, width=2, alpha=int(235 * a2))
    paste_text(img, "독립 구현과 대조", 96, 840, 22, "semibold", MUTED, alpha=a2)
    paste_text(img, f"CSP 정책 {CSP_POLICIES}/{CSP_POLICIES} · 지시어 {CSP_DIRECTIVES}/{CSP_DIRECTIVES} 일치", 96, 872, 26,
               "extrabold", FG, alpha=a2)
    paste_text(img, f"SimpleCookie {COOKIE_FIELDS}/{COOKIE_FIELDS} 필드 일치 ({COOKIE_COMPARED}줄)", 96, 916, 21,
               "semibold", CYAN, alpha=a2)
    paste_text(img, f"stdlib 가 못 읽은 {COOKIE_EXCLUDED}줄도 우리는 읽고 표시", 96, 950, 21,
               "semibold", AMBER, alpha=a2)
    paste_text(img, "CSP 없는 곳 34곳 · unsafe-inline 15곳", 96, 996, 25, "bold", RED, alpha=a2)
    footer()(img)
    return img


def scene_danger(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "뚫리는 세 가지", 72, 428, 42, "black", FG, alpha=fade(u, 0))
    cards = [
        ("script-src 'self' 'unsafe-inline'", "csp-unsafe-inline-script · 막음", "막아 놓고 안 막았다", RED),
        ("쿠키에 Secure·HttpOnly 가 없다", "cookie-session-missing-httponly · 막음", "XSS 한 줄에 세션이 읽힌다", CYAN),
        ("ACAO * + Credentials: true", "cors-wildcard-with-credentials · 막음", "브라우저가 응답을 거부한다", AMBER),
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
    paste_text(img, "규칙 116종 · 막음 17 · 주의 69 · 참고 30", 72, 1046, 26, "bold", CYAN, alpha=a3)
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
    paste_text(img, "막음 5 · 보류", 96, 620, 24, "bold", RED, alpha=a)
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
    paste_text(img, "자동 10 + 사람 CSP 1 · 남은 참고 6", 262, 760, 21, "semibold", FG, alpha=a2)
    a3 = fade(u, 0.4)
    rounded(img, (72, 826, 852, 976), CARD, radius=22, width=2, alpha=int(235 * a3))
    paste_text(img, "고친 것은 새 파일에 · 원본은 그대로", 96, 846, 24, "bold", FG, alpha=a3)
    paste_text(img, "다시 읽어 100/100 · 해결 32개", 96, 886, 26, "extrabold", GREEN, alpha=a3)
    paste_text(img, "fix 는 기계적인 것만 · CSP 정책은 사람이", 96, 932, 22, "semibold", MUTED, alpha=a3)
    a4 = fade(u, 0.6)
    paste_text(img, "set-cookie 값은 읽지도 출력하지도 않는다", 72, 1006, 26, "bold", BLUE, alpha=a4)
    footer("headers-guard fix · 새 헤더 파일 · 스스로 재기")(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "판정하지 않는 것", 72, 436, 40, "black", FG, alpha=fade(u, 0))
    lines = [
        "서버 안 조립(미들웨어 순서·프록시 덮어쓰기)",
        "브라우저별 지시어 지원 차이",
        "실제 본문·스크립트가 정책에서 도는지",
        "쿠키 값 · 서버의 CORS 허용 목록·인증 로직",
    ]
    for index, text in enumerate(lines):
        paste_text(img, "· " + text, 72, 500 + index * 54, 25, "semibold", MUTED,
                   alpha=fade(u, 0.05 + index * 0.06))
    a = fade(u, 0.3)
    rounded(img, (72, 742, 852, 946), CARD, radius=22, width=2, alpha=int(240 * a))
    paste_text(img, f"규칙 {RULES} · 툴 {TOOLS} · 테스트 {TESTS}", 96, 762, 36, "black", FG,
               alpha=a)
    paste_text(img, "HTTP 헤더 파서·CSP 유효 지시어·쿠키 속성 직접 구현", 96, 816, 21,
               "semibold", GREEN, alpha=a)
    paste_text(img, f"대조 불일치 0: CSP 지시어 {CSP_DIRECTIVES} · 쿠키 {COOKIE_FIELDS} 필드", 96, 852, 21,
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
    paste_text(img, "배포 전에,", 72, 438, 26, "semibold", CYAN)
    paste_text(img, "헤더를", 66, 478, 56, "black", GREEN)
    paste_text(img, "다시 읽는다", 66, 542, 56, "black", FG)
    paste_text(img, "CSP 폴백 · nonce · 정책 교집합 · HSTS · 쿠키 · CORS", 72, 632, 22, "bold", RED)
    rounded(img, (72, 676, 852, 792), CARD, radius=22, width=2, alpha=235)
    paste_text(img, "before 0 → after 100 · 해결 32 · 헤더 12줄", 96, 692, 24, "bold", FG)
    paste_text(img, "실사이트 79곳: 통과 0 · 주의 19 · 보류 60", 96, 730, 20, "semibold", GREEN)
    paste_text(img, f"규칙 {RULES} · 툴 {TOOLS} · 테스트 {TESTS} · Day 36", 96, 756, 18, "semibold", DIM)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day36.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day36-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day36-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/tmp/d36/frames")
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
