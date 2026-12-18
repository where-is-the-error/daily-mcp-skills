#!/usr/bin/env python3
"""Day 32 릴스 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                # 프레임 → reels-day32.mp4
    python3 reels/build_reels.py --frame 3.2    # 한 프레임 미리보기
    python3 reels/build_reels.py --poster       # 커버 이미지

0.0 ~ 1.6   훅     "셸 스크립트는 / 읽어도 모른다" + 판정 0 → 100 (첫 프레임부터)
1.6 ~ 5.6   원리   한 줄은 명령 하나가 아니다 — $DIR/out/* 가 두 인자로 갈라진다
5.6 ~ 9.6   실측   공개 100개 · 18,282줄 · 보류 67 · 중앙 36점 · shellcheck 86.2% · bash 387/387
9.6 ~ 13.6  위험   rm -rf "$D"/* · local x=$(cmd) · sed -i
13.6 ~ 16.4 고치기 before 0/100 → after 100/100 · 자동 고쳐도 34 · 사라진 줄 0
16.4 ~ 18.2 한계   실행하지 않는다 · 값 모르면 모른다 · 규칙 99 · 툴 19 · 테스트 436
18.2 ~ 20.5 루프   첫 화면과 **같은 프레임**으로 돌아간다

Safe Zone: 상단 20%(y 0~384), 하단 35%(y 1250~1920), 우측 버튼(x 860~1080, y 900~1920)에는
문구를 두지 않는다. 모든 문구는 y 390~1220, y>900 이면 x+폭<=860 — `guard()` 가 강제한다.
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
FONT_DIRS = [HERE / "fonts", HERE.parent.parent / "day-31-font-guard" / "reels" / "fonts",
             HERE.parent.parent / "day-25-k8s-guard" / "reels" / "fonts"]
WEIGHTS = {
    "black": "Pretendard-Black.otf",
    "extrabold": "Pretendard-ExtraBold.otf",
    "bold": "Pretendard-Bold.otf",
    "semibold": "Pretendard-SemiBold.otf",
    "medium": "Pretendard-Medium.otf",
}

SAFE_TOP, SAFE_BOTTOM, SAFE_RIGHT_X = 390, 1220, 860

# 실측값 (work/corpus-report.json · crosscheck.json · bash-crosscheck.json, 2026-12-18)
FILES, LINES, COMMANDS = 100, "18,282", "6,151"
HOLD, WARN_C, PASS = 67, 32, 1
MEDIAN_SCORE, MEAN_SCORE = 36, 38.5
BLOCK_HITS, WARN_HITS = 137, 745
MS_MEDIAN, MS_P95 = 4.1, 36.2
SC_PAIRS, SC_BOTH, SC_UNION = 4, 25, 29
SC_AGREEMENT = 86.2
SC_PRECISION, SC_RECALL = 46.2, 79.7
BASH_CASES, BASH_AGREE, BASH_UNKNOWN = 396, 387, 9
BEFORE_SCORE, AFTER_SCORE, AUTO_SCORE = 0, 100, 34
BEFORE_BLOCK, AFTER_BLOCK = 11, 0
RULES, TOOLS, TESTS = 99, 19, 436
ARGV_SPLIT = ["cp", "-r", "/tmp/my", "build/out/*", "<값>"]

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


def dust(img, seed: int = 32) -> Image.Image:
    rnd = random.Random(seed)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(110):
        x, y = rnd.randrange(0, W), rnd.randrange(0, H)
        r = rnd.choice((1, 1, 2))
        a = rnd.randrange(8, 26)
        d.ellipse((x, y, x + r, y + r), fill=(210, 230, 240, a))
    return Image.alpha_composite(img, layer)


def brand(img, day: str = "Day 32") -> None:
    w = paste_text(img, "1일 1스킬", 72, 398, 26, "extrabold", GREEN)
    paste_text(img, day, 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "shell-guard · 실행하기 전에 인자 배열로 본다"):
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


def chip(img, x, y, text, color, size=24, alpha=1.0):
    width = int(font(size, "bold").getlength(text)) + 40
    rounded(img, (x, y, x + width, y + size + 24), (22, 28, 38), radius=(size + 24) // 2,
            width=2, alpha=int(240 * alpha), outline=tuple(color))
    paste_text(img, text, x + 20, y + 10, size, "bold", color, alpha=alpha)
    return width


# ------------------------------------------------------------------ 장면들
def scene_hook(u: float = 1.0) -> Image.Image:
    """첫 프레임부터 문장과 0→100 결과가 같이 보인다. 루프는 이 프레임 그대로."""
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "셸 스크립트는", 72, 452, 40, "bold", MUTED)
    paste_text(img, "읽어도 모른다", 70, 502, 66, "black", FG)
    paste_text(img, "실행될 인자를 봐야 한다", 72, 592, 33, "bold", RED)
    # 0 → 100
    rounded(img, (72, 660, 944, 886), (15, 21, 30), radius=26, width=2, alpha=240, outline=EDGE)
    paste_text(img, "판정", 96, 678, 24, "bold", MUTED)
    paste_text(img, "0", 96, 712, 72, "black", RED)
    paste_text(img, "100", 632, 712, 72, "black", GREEN)
    arrow_x = 96 + text_width("0", 72, "black") + 26
    d = ImageDraw.Draw(img)
    d.line((arrow_x, 752, 596, 752), fill=MUTED + (220,), width=6)
    d.polygon([(608, 752), (586, 738), (586, 766)], fill=MUTED + (220,))
    bar(img, 96, 806, 760, 26, 1.0, GREEN)
    paste_text(img, "같은 스크립트 · 셔뱅·set·인용·trap 만 바꿔서", 72, 906, 22,
               "semibold", DIM)
    badge(img, 72, 952, "한 줄 = 인자 5개, 명령 1개", CYAN)
    paste_text(img, "규칙 99종 · 공개 100개 실측", 72, 1026, 26, "semibold", MUTED)
    footer()(img)
    return img


def scene_principle(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "한 줄은 명령 하나가 아니다", 72, 446, 40, "black", FG, alpha=fade(u, 0))
    paste_text(img, "DIR=\"/tmp/my build\" 일 때", 72, 502, 26, "semibold", MUTED,
               alpha=fade(u, 0.08))
    rounded(img, (72, 560, 944, 668), CARD, radius=22, width=2, alpha=int(240 * fade(u, 0.12)))
    paste_text(img, "cp -r $DIR/out/* $BUILD", 96, 584, 32, "bold", FG, alpha=fade(u, 0.12))
    paste_text(img, "인용 없음 → 쪼개진다", 96, 628, 22, "semibold", RED, alpha=fade(u, 0.16))

    start_y = 720
    for index, word in enumerate(ARGV_SPLIT):
        a = fade(u, 0.24 + index * 0.07)
        x = 72 + index * 176
        color = RED if word in ("/tmp/my", "build/out/*") else BLUE
        rounded(img, (x, start_y, x + 164, start_y + 92), (26, 18, 20) if color is RED
                else (20, 26, 36), radius=18, width=2, alpha=int(235 * a), outline=color)
        paste_text(img, word, x + 14, start_y + 26, 22, "bold", color, alpha=a)
        paste_text(img, f"{index}", x + 14, start_y + 62, 18, "semibold", DIM, alpha=a)
    a2 = fade(u, 0.6)
    paste_text(img, "인자 5개 — 두 번째가 build/out/*", 72, 848, 30, "extrabold", RED, alpha=a2)
    paste_text(img, "의도한 경로가 아니다", 72, 892, 26, "semibold", MUTED, alpha=a2)
    a3 = fade(u, 0.72)
    rounded(img, (72, 950, 852, 1042), (18, 26, 34), radius=20, width=2, alpha=int(230 * a3))
    paste_text(img, "\"$DIR\"/out/* 로 바꾸면", 96, 968, 24, "bold", GREEN, alpha=a3)
    paste_text(img, "인자 4개 · 경로가 그대로", 96, 1002, 24, "semibold", FG, alpha=a3)
    footer()(img)
    return img


def scene_measure(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "공개 스크립트 100개", 72, 446, 42, "black", FG, alpha=fade(u, 0))
    paste_text(img, "6개 저장소에서 .sh 만 · 저장소에는 안 넣음", 72, 502, 24, "semibold",
               MUTED, alpha=fade(u, 0.08))
    rows = [
        ("줄", LINES, BLUE),
        ("명령", COMMANDS, BLUE),
        ("판정 보류", f"{HOLD}개", RED),
        ("중앙 점수", f"{MEDIAN_SCORE}점", AMBER),
    ]
    for index, (label, value, color) in enumerate(rows):
        top = 566 + index * 74
        a = fade(u, 0.12 + index * 0.06)
        paste_text(img, label, 72, top + 6, 26, "semibold", MUTED, alpha=a)
        paste_text(img, value, 300, top, 32, "bold", color, alpha=a)
    a2 = fade(u, 0.42)
    rounded(img, (72, 876, 852, 1052), CARD, radius=22, width=2, alpha=int(235 * a2))
    paste_text(img, "다른 도구와 같은 줄에서", 96, 894, 24, "semibold", MUTED, alpha=a2)
    paste_text(img, f"shellcheck 동등 쌍 {SC_AGREEMENT}%", 96, 930, 30, "extrabold", GREEN,
               alpha=a2)
    paste_text(img, f"bash 인자 나누기 {BASH_AGREE}/{BASH_AGREE}", 96, 976, 30, "extrabold",
               CYAN, alpha=a2)
    paste_text(img, f"파일당 {MS_MEDIAN}ms · p95 {MS_P95}ms", 96, 1016, 22, "semibold", DIM,
               alpha=a2)
    footer()(img)
    return img


def scene_danger(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "읽지 않으면 놓치는 셋", 72, 428, 40, "black", FG, alpha=fade(u, 0))
    cards = [
        ("rm -rf \"$D\"/*", "D 가 비면 → /*", "루트를 지운다", RED),
        ("local x=$(cmd)", "local 은 항상 0", "set -e 가 꺼진다", AMBER),
        ("sed -i 's/a/b/' f", "BSD 는 인자를 더 받는다", "파일이 망가진다", RED),
    ]
    for index, (code, fact, result, color) in enumerate(cards):
        top = 496 + index * 136
        a = fade(u, 0.08 + index * 0.12)
        rounded(img, (72, top, 944, top + 128), (28, 18, 20), radius=22, width=2,
                alpha=int(240 * a), outline=color)
        paste_text(img, code, 96, top + 8, 26, "bold", FG, alpha=a)
        paste_text(img, fact, 96, top + 46, 23, "semibold", MUTED, alpha=a)
        paste_text(img, result, 96, top + 84, 27, "extrabold", color, alpha=a)
    a3 = fade(u, 0.6)
    paste_text(img, "셋 다 문법은 맞다", 72, 1046, 26, "bold", CYAN, alpha=a3)
    paste_text(img, "맞는 문법이 틀린 동작을 만든다", 72 + text_width("셋 다 문법은 맞다", 26) + 16,
               1046, 26, "semibold", DIM, alpha=a3)
    footer()(img)
    return img


def scene_fix(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "고친 뒤 다시 잰다", 72, 446, 42, "black", FG, alpha=fade(u, 0))
    a = fade(u, 0.08)
    rounded(img, (72, 512, 470, 676), (28, 18, 18), radius=22, width=2, alpha=int(240 * a),
            outline=RED)
    paste_text(img, "before", 96, 530, 23, "bold", RED, alpha=a)
    paste_text(img, f"{BEFORE_SCORE}/100", 96, 562, 46, "black", FG, alpha=a)
    paste_text(img, f"막음 {BEFORE_BLOCK}", 96, 624, 24, "bold", RED, alpha=a)
    rounded(img, (546, 512, 944, 676), (16, 30, 24), radius=22, width=2, alpha=int(240 * a),
            outline=GREEN)
    paste_text(img, "after", 570, 530, 23, "bold", GREEN, alpha=a)
    paste_text(img, f"{AFTER_SCORE}/100", 570, 562, 46, "black", FG, alpha=a)
    paste_text(img, "막음 0", 570, 624, 24, "bold", GREEN, alpha=a)
    d = ImageDraw.Draw(img)
    d.line((486, 594, 528, 594), fill=MUTED + (int(220 * a),), width=6)
    d.polygon([(534, 594), (516, 582), (516, 606)], fill=MUTED + (int(220 * a),))
    a2 = fade(u, 0.24)
    bar(img, 72, 716, 830, 24, AFTER_SCORE / 100, GREEN, alpha=a2)
    paste_text(img, "자동으로만 고치면", 72, 762, 26, "semibold", MUTED, alpha=a2)
    paste_text(img, f"{AUTO_SCORE}/100", 300, 754, 34, "black", AMBER, alpha=a2)
    paste_text(img, "사람이 판단할 것 7종은 남는다", 470, 764, 24, "semibold", DIM, alpha=a2)
    a3 = fade(u, 0.4)
    rounded(img, (72, 830, 852, 980), CARD, radius=22, width=2, alpha=int(235 * a3))
    paste_text(img, "고친 것은 새 파일에 · 원본은 그대로", 96, 850, 24, "bold", FG, alpha=a3)
    paste_text(img, "사라진 줄 0 · 다시 읽어 100/100", 96, 892, 26, "extrabold", GREEN, alpha=a3)
    paste_text(img, "셔뱅 · set · 인용 · read -r · trap", 96, 936, 22, "semibold", MUTED, alpha=a3)
    a4 = fade(u, 0.6)
    paste_text(img, "자동 고치기는 여섯 가지뿐", 72, 1006, 26, "bold", BLUE, alpha=a4)
    footer("shell-guard fix · curl | sh 는 고치지 않는다")(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "판정하지 않는 것", 72, 446, 40, "black", FG, alpha=fade(u, 0))
    lines = [
        "실행해 보지 않는다 — 부작용 없음",
        "값을 모르면 인자 개수는 '모른다'",
        "글롭이 맞는 파일 · 권한 · 네트워크",
        "source 하는 파일 안쪽",
    ]
    for index, text in enumerate(lines):
        paste_text(img, "· " + text, 72, 516 + index * 58, 26, "semibold", MUTED,
                   alpha=fade(u, 0.05 + index * 0.06))
    a = fade(u, 0.3)
    rounded(img, (72, 776, 852, 940), CARD, radius=22, width=2, alpha=int(240 * a))
    paste_text(img, f"규칙 {RULES} · 툴 {TOOLS} · 테스트 {TESTS}", 96, 796, 34, "black", FG,
               alpha=a)
    paste_text(img, f"shellcheck 동등 쌍 {SC_BOTH}/{SC_UNION} · bash {BASH_AGREE}/{BASH_CASES}",
               96, 848, 23, "semibold", GREEN, alpha=a)
    paste_text(img, f"공개 {FILES}개 · {LINES}줄 · 모른다 {BASH_UNKNOWN}건", 96, 884, 22,
               "semibold", MUTED, alpha=a)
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
    paste_text(img, "실행하기 전에,", 72, 440, 26, "semibold", CYAN)
    paste_text(img, "이 줄이", 66, 482, 52, "black", FG)
    paste_text(img, "무엇을 실행하는지", 66, 546, 52, "black", GREEN)
    paste_text(img, "cp -r $DIR/out/* → 인자 5개", 72, 636, 24, "bold", RED)
    for index, word in enumerate(ARGV_SPLIT):
        x = 72 + index * 176
        color = RED if word in ("/tmp/my", "build/out/*") else BLUE
        rounded(img, (x, 680, x + 164, 766), (26, 18, 20) if color is RED else (20, 26, 36),
                radius=16, width=2, alpha=240, outline=color)
        paste_text(img, word, x + 12, 704, 20, "bold", color)
    bar(img, 72, 800, 700, 22, 1.0, GREEN)
    paste_text(img, "before 0 → after 100 · 규칙 99 · 툴 19", 72, 836, 22, "bold", FG)
    paste_text(img, f"공개 {FILES}개 {LINES}줄 · shellcheck {SC_AGREEMENT}% · bash {BASH_AGREE}/{BASH_CASES}",
               72, 874, 19, "semibold", GREEN)
    paste_text(img, f"테스트 {TESTS} · Day 32", 72, 906, 18, "semibold", DIM)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day32.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day32-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day32-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/tmp/d32/frames")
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
