#!/usr/bin/env python3
"""Day 34 릴스 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                # 프레임 → reels-day34.mp4
    python3 reels/build_reels.py --frame 3.2    # 한 프레임 미리보기
    python3 reels/build_reels.py --poster       # 커버 이미지

0.0 ~ 1.6   훅     "매주 09:00은 / 같은 순간이 아니다" + 판정 0 → 100 (첫 프레임부터)
1.6 ~ 5.6   원리   America/New_York 09:00 — 3/2 EST 14:00Z vs 3/9 EDT 13:00Z (벽시계는 그대로)
5.6 ~ 9.6   실측   공개 .ics 324개 · VEVENT 6,241 · 반복 461 · DST 넘는 시리즈 94 · 대조 5,222/5,222
9.6 ~ 13.6  위험   DTEND+DURATION · UTC(Z)에 TZID · Z도 TZID도 없는 09:00
13.6 ~ 16.4 고치기 before 0/100 → after 100/100 · 해결 9개 · 회차 지문 보존 O
16.4 ~ 18.2 한계   판정하지 않는 것 · 규칙 110 · 툴 20 · 테스트 602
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

# 실측값 (work/corpus-report.json · work/crosscheck.json · work/feeds-report.json, 2026-12-20)
FILES, BYTES_MB = 324, "2.67"
EVENTS, SERIES, VTZ, DST_SERIES = "6,241", "461", "127", "94"
DTSTART_MATCH = "5,222/5,222"
RULE_MATCH, OCC_MATCH = "173/173", "236/236"
FEED_FILES, FEED_EVENTS = 4, "1,309"
BEFORE_SCORE, AFTER_SCORE, RESOLVED = 0, 100, 9
RULES, TOOLS, TESTS = 110, 20, 602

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
    gd.ellipse((240, 700, 760, 1180), fill=(6, 22, 18))
    glow = glow.filter(ImageFilter.GaussianBlur(190))
    return Image.blend(img, Image.blend(img, glow, 0.6), 0.5)


BASE = gradient().convert("RGBA")


def dust(img, seed: int = 34) -> Image.Image:
    rnd = random.Random(seed)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(110):
        x, y = rnd.randrange(0, W), rnd.randrange(0, H)
        r = rnd.choice((1, 1, 2))
        a = rnd.randrange(8, 26)
        d.ellipse((x, y, x + r, y + r), fill=(210, 230, 240, a))
    return Image.alpha_composite(img, layer)


def brand(img, day: str = "Day 34") -> None:
    w = paste_text(img, "1일 1스킬", 72, 398, 26, "extrabold", GREEN)
    paste_text(img, day, 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "ics-guard · 보내기 전에 언제인지 잰다"):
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
    paste_text(img, '"매주 09:00"은', 72, 446, 40, "bold", MUTED)
    paste_text(img, "같은 순간이 아니다", 70, 494, 62, "black", FG)
    paste_text(img, "벽시계만 반복 · UTC는 1시간 움직인다", 72, 580, 30, "bold", RED)
    rounded(img, (72, 646, 944, 890), (15, 21, 30), radius=26, width=2, alpha=240, outline=EDGE)
    paste_text(img, "판정", 96, 662, 24, "bold", MUTED)
    paste_text(img, "0", 96, 696, 72, "black", RED)
    paste_text(img, "100", 632, 696, 72, "black", GREEN)
    arrow_x = 96 + text_width("0", 72, "black") + 26
    d = ImageDraw.Draw(img)
    d.line((arrow_x, 736, 596, 736), fill=MUTED + (220,), width=6)
    d.polygon([(608, 736), (586, 722), (586, 750)], fill=MUTED + (220,))
    bar(img, 96, 790, 760, 26, 1.0, GREEN)
    paste_text(img, "before 0/100 보류 → after 100/100 통과 · 해결 9개", 96, 836, 24,
               "semibold", FG)
    badge(img, 72, 912, "고친 파일은 스스로 다시 잰다", CYAN)
    paste_text(img, "규칙 110종 · 공개 .ics 324개 실측", 72, 976, 26, "semibold", MUTED)
    paste_text(img, "09:00 현지 유지 · UTC 14:00Z → 13:00Z", 72, 1020, 24, "bold", FG)
    footer()(img)
    return img


def scene_principle(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "반복은 UTC가 아니라", 72, 442, 40, "black", FG, alpha=fade(u, 0))
    paste_text(img, "벽시계를 센다", 72, 490, 40, "black", GREEN, alpha=fade(u, 0.08))
    paste_text(img, "America/New_York 매주 월요일 09:00 · 30분", 72, 548, 23, "semibold",
               MUTED, alpha=fade(u, 0.14))

    a1 = fade(u, 0.22)
    rounded(img, (72, 592, 470, 772), (26, 20, 14), radius=20, width=2, alpha=int(235 * a1),
            outline=AMBER)
    paste_text(img, "3월 2일 · EST", 94, 608, 22, "bold", AMBER, alpha=a1)
    paste_text(img, "09:00", 94, 640, 46, "black", FG, alpha=a1)
    paste_text(img, "-0500 → 14:00Z", 94, 708, 24, "bold", CYAN, alpha=a1)

    a2 = fade(u, 0.36)
    rounded(img, (500, 592, 848, 772), (14, 28, 22), radius=20, width=2, alpha=int(235 * a2),
            outline=GREEN)
    paste_text(img, "3월 9일 · EDT", 522, 608, 22, "bold", GREEN, alpha=a2)
    paste_text(img, "09:00", 522, 640, 46, "black", FG, alpha=a2)
    paste_text(img, "-0400 → 13:00Z", 522, 708, 24, "bold", CYAN, alpha=a2)

    a3 = fade(u, 0.52)
    paste_text(img, "현지 벽시계는 09:00 그대로", 72, 792, 30, "bold", FG, alpha=a3)
    paste_text(img, "UTC 순간만 14:00Z → 13:00Z (1시간 당겨짐)", 72, 836, 24, "bold", RED, alpha=a3)
    a4 = fade(u, 0.68)
    rounded(img, (72, 900, 848, 1014), (18, 26, 34), radius=20, width=2, alpha=int(230 * a4))
    paste_text(img, "DTSTART 를 Z(UTC)로 적으면 반대로 현지 시각이 움직인다", 96, 914, 21,
               "semibold", FG, alpha=a4)
    paste_text(img, "UNTIL 에 Z 가 없으면 마지막 회차가 도구마다 달라진다", 96, 946, 21,
               "semibold", AMBER, alpha=a4)
    paste_text(img, "서머타임을 넘는 반복은 dst-shift-in-series(참고)로 알려만 준다", 96, 978, 20,
               "semibold", MUTED, alpha=a4)
    footer()(img)
    return img


def scene_measure(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, f"공개 .ics {FILES}개", 72, 442, 42, "black", FG, alpha=fade(u, 0))
    paste_text(img, "icalendar · recurring-ical-events · ical.js 테스트 코퍼스 (저장소에는 안 넣음)",
               72, 498, 21, "semibold", MUTED, alpha=fade(u, 0.08))
    rows = [
        ("파일", f"{FILES}개 · {BYTES_MB}MB · 중앙 0.36ms/개", BLUE),
        ("VEVENT", f"{EVENTS} · 반복 {SERIES} · VTIMEZONE {VTZ}", AMBER),
        ("DST 넘는 반복", f"{DST_SERIES}개 — UTC가 1시간씩 움직임", RED),
        ("icalendar 대조", f"DTSTART {DTSTART_MATCH} · 이벤트 수 6,212/6,212", GREEN),
    ]
    for index, (label, value, color) in enumerate(rows):
        top = 548 + index * 70
        a = fade(u, 0.12 + index * 0.06)
        paste_text(img, label, 72, top + 6, 25, "semibold", MUTED, alpha=a)
        paste_text(img, value, 316, top, 29, "bold", color, alpha=a)
    a2 = fade(u, 0.45)
    rounded(img, (72, 840, 848, 1086), CARD, radius=22, width=2, alpha=int(235 * a2))
    paste_text(img, "독립 구현과 회차 대조", 96, 856, 22, "semibold", MUTED, alpha=a2)
    paste_text(img, f"dateutil 규칙 {RULE_MATCH} · recurring-ical-events 회차 {OCC_MATCH}",
               96, 886, 27, "extrabold", FG, alpha=a2)
    paste_text(img, f"Google 공개 휴일 피드 {FEED_FILES}개 · {FEED_EVENTS}일정 · 통과 2 · 주의 2",
               96, 930, 21, "semibold", CYAN, alpha=a2)
    paste_text(img, "파싱 310/324 (14개는 일부러 깨진 픽스처) · 통과 10 · 주의 124 · 보류 190",
               96, 962, 21, "semibold", DIM, alpha=a2)
    paste_text(img, "우리 엔진 불일치 0", 96, 1000, 26, "bold", GREEN, alpha=a2)
    paste_text(img, "모르는 TZID · 빈 결과 · 읽지 못한 파일은 통과가 아니다", 96, 1040, 21,
               "semibold", AMBER, alpha=a2)
    footer()(img)
    return img


def scene_danger(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "초대가 거짓말하는 세 가지", 72, 428, 42, "black", FG, alpha=fade(u, 0))
    cards = [
        ("DTEND 와 DURATION 이 둘 다", "dtend-and-duration · 막음", "도구마다 길이가 다르다", RED),
        ("UTC(Z) 값에 TZID", "tzid-with-z · 막음", "어느 쪽을 믿는지 갈린다", CYAN),
        ("Z 도 TZID 도 없는 09:00", "floating-time · 주의", "서울 09:00 = 뉴욕 19:00", AMBER),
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
    paste_text(img, "규칙 110종 · 막음 47 · 주의 44 · 참고 19", 72, 1046, 26, "bold", CYAN, alpha=a3)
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
    bar(img, 72, 712, 776, 24, AFTER_SCORE / 100, GREEN, alpha=a2)
    paste_text(img, "해결", 72, 758, 26, "semibold", MUTED, alpha=a2)
    paste_text(img, f"{RESOLVED}개", 168, 750, 34, "black", GREEN, alpha=a2)
    paste_text(img, "BOM · LF · 75옥텟 접기 · TZID · DURATION", 300, 760, 22, "semibold", FG, alpha=a2)
    a3 = fade(u, 0.4)
    rounded(img, (72, 826, 852, 976), CARD, radius=22, width=2, alpha=int(235 * a3))
    paste_text(img, "고친 것은 새 파일에 · 원본은 그대로", 96, 846, 24, "bold", FG, alpha=a3)
    paste_text(img, "의미 보존(회차 지문) O · 다시 읽어 100/100", 96, 886, 26, "extrabold", GREEN,
               alpha=a3)
    paste_text(img, "시각·반복은 안 바꿈 · TZID·중복·접기만 자동", 96, 932, 22, "semibold", MUTED,
               alpha=a3)
    a4 = fade(u, 0.6)
    paste_text(img, "fix 는 날짜·반복을 바꾸지 않는다", 72, 1006, 26, "bold", BLUE, alpha=a4)
    footer("ics-guard fix · 새 파일에 정규화 사본 · 스스로 재기")(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "판정하지 않는 것", 72, 436, 40, "black", FG, alpha=fade(u, 0))
    lines = [
        "받는 사람 캘린더 앱이 실제로 어떻게 보여 줄지",
        "떠 있는 시간 · 종일 정렬은 UTC 순간이 없다",
        "VTIMEZONE 전환표는 2100년까지 (그 뒤는 마지막 값)",
        "벤더 전용 반복 · 초대 발송/수락 · 악성 첨부",
    ]
    for index, text in enumerate(lines):
        paste_text(img, "· " + text, 72, 500 + index * 54, 25, "semibold", MUTED,
                   alpha=fade(u, 0.05 + index * 0.06))
    a = fade(u, 0.3)
    rounded(img, (72, 742, 852, 946), CARD, radius=22, width=2, alpha=int(240 * a))
    paste_text(img, f"규칙 {RULES} · 툴 {TOOLS} · 테스트 {TESTS}", 96, 762, 36, "black", FG,
               alpha=a)
    paste_text(img, "RFC 5545 파서 · RRULE 엔진 · VTIMEZONE 직접 구현", 96, 816, 21,
               "semibold", GREEN, alpha=a)
    paste_text(img, "대조 일치: DTSTART 5,222 · 규칙 173 · 회차 236", 96, 852, 22, "semibold",
               CYAN, alpha=a)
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
    paste_text(img, "보내기 전에,", 72, 438, 26, "semibold", CYAN)
    paste_text(img, "언제인지", 66, 478, 56, "black", GREEN)
    paste_text(img, "재는 도구", 66, 542, 56, "black", FG)
    paste_text(img, "DTEND+DURATION · TZID+Z · 떠 있는 09:00 → 정규화 사본", 72, 632, 24, "bold", RED)
    rounded(img, (72, 676, 852, 792), CARD, radius=22, width=2, alpha=235)
    paste_text(img, "before 0 → after 100 · 해결 9 · 회차 지문 보존 O", 96, 692, 24, "bold", FG)
    paste_text(img, "공개 .ics 324개 · VEVENT 6,241 · DST 넘는 반복 94", 96, 730, 20, "semibold", GREEN)
    paste_text(img, f"규칙 {RULES} · 툴 {TOOLS} · 테스트 {TESTS} · Day 34", 96, 756, 18, "semibold", DIM)
    bar(img, 72, 856, 700, 20, 1.0, GREEN)
    paste_text(img, "09:00 유지 · UTC 14:00Z → 13:00Z · 읽지 못하면 보류", 72, 890, 21, "bold", CYAN)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day34.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day34-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day34-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/tmp/d34/frames")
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
