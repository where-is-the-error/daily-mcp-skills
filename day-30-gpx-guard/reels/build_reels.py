#!/usr/bin/env python3
"""Day 30 릴스 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                # 프레임 → reels-day30.mp4 (오디오는 build_audio.py)
    python3 reels/build_reels.py --frame 1.2    # 한 프레임 미리보기
    python3 reels/build_reels.py --poster       # 커버 이미지

0.0 ~ 1.6   훅     "러닝 기록 올렸더니 / 집 앞이 찍혔다" + 0 → 100
1.6 ~ 5.6   원리   시작과 끝이 같은 점 — 왕복 코스의 시작점이 곧 집
5.6 ~ 9.6   실측   공개 GPX 75개 · 앱 이름 74 · 시작 시각 35 · 왕복 3
9.6 ~ 13.6  여러 기록  세 파일이 같은 칸에서 시작 → 건물 한 채(1m)
13.6 ~ 16.4 고치기 0 → 100 · 922 → 671점 · 시작 504m · 끝 503m
16.4 ~ 18.2 한계   왕복의 방향·이미 올린 사본·주소 변환은 못 한다
18.2 ~ 20.5 루프   첫 화면과 같은 문장으로 돌아간다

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

from gpx_guard import gpx as gpx_mod

W, H = 1080, 1920
FPS = 30
DUR = 20.5

INK = (6, 9, 14)
FG = (238, 242, 248)
MUTED = (148, 158, 174)
DIM = (96, 106, 122)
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

# 실측값 (work/corpus-report.json · work/crosscheck.json · work/scrub-report.json · 2026-12-16)
FILES, POINTS_TOTAL = 75, "13,257"
APPS, START_TIMES, NO_ACCURACY = 74, 35, 68
ROUND_TRIPS, SPIKES = 3, 11
BEFORE_SCORE, AFTER_SCORE = 0, 100
BEFORE_POINTS, AFTER_POINTS = 922, 671
START_MOVED, END_MOVED = 504, 503
SCRUB_FILES, SCRUB_BEFORE, SCRUB_AFTER = 9, "4,095", "1,873"
CLUSTER_FILES, CLUSTER_SPREAD = 3, 1
RULES, TOOLS, TESTS = 77, 18, 503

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
    gd.ellipse((240, 700, 760, 1180), fill=(6, 26, 22))
    glow = glow.filter(ImageFilter.GaussianBlur(190))
    return Image.blend(img, Image.blend(img, glow, 0.6), 0.5)


BASE = gradient().convert("RGBA")
DARK = BASE.copy()


def dust(img, seed: int = 30) -> Image.Image:
    rnd = random.Random(seed)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(110):
        x, y = rnd.randrange(0, W), rnd.randrange(0, H)
        r = rnd.choice((1, 1, 2))
        a = rnd.randrange(8, 26)
        d.ellipse((x, y, x + r, y + r), fill=(210, 230, 240, a))
    return Image.alpha_composite(img, layer)


def brand(img, day: str = "Day 30") -> None:
    w = paste_text(img, "1일 1스킬", 72, 398, 26, "extrabold", GREEN)
    paste_text(img, day, 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "gpx-guard · 올리기 전에 무엇이 드러나는지"):
    def draw(img) -> None:
        rounded(img, (66, 1144, 852, 1198), (17, 23, 31), radius=27, width=0, alpha=235)
        paste_text(img, text, 90, 1158, 22, "semibold", (112, 126, 142))
    return draw


# ------------------------------------------------------------------ 트랙 그리기
def load_track(path: Path) -> list[tuple[float, float]]:
    parsed = gpx_mod.parse_file(path)
    return [(point.lon, point.lat) for point in parsed.points]


BEFORE_TRACK = load_track(HERE.parent / "examples" / "before" / "ride.gpx")
AFTER_TRACK = load_track(HERE.parent / "examples" / "after" / "ride-public.gpx")


def project(points, box):
    x0, y0, x1, y1 = box
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    span_x = max(xs) - min(xs) or 1e-9
    span_y = max(ys) - min(ys) or 1e-9
    scale = min((x1 - x0) / span_x, (y1 - y0) / span_y)
    offx = (x0 + x1) / 2 - (max(xs) + min(xs)) / 2 * scale
    offy = (y0 + y1) / 2 + (max(ys) + min(ys)) / 2 * scale
    return [(x * scale + offx, -y * scale + offy) for x, y in points]


def draw_path(img, points, box, color, width=7, alpha=1.0, up_to=1.0, start=None):
    pts = project(points, box)
    if start is not None:
        pts = pts[int(len(pts) * start):]
    count = max(2, int(len(pts) * clamp(up_to)))
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    if count >= 2:
        d.line(pts[:count], fill=tuple(color) + (int(255 * alpha),), width=width, joint="curve")
    img.alpha_composite(layer)
    return pts


def draw_marker(img, xy, color, radius=13, halo=True, pulse=1.0):
    x, y = xy
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    if halo:
        for step, alpha in ((3.2, 26), (2.2, 40), (1.5, 62)):
            r = int(radius * step * pulse)
            d.ellipse((x - r, y - r, x + r, y + r),
                      fill=tuple(color) + (alpha,))
    d.ellipse((x - radius, y - radius, x + radius, y + radius),
              fill=tuple(color) + (255,), outline=(245, 250, 255, 210), width=3)
    img.alpha_composite(layer)


def map_card(img, box, points, color, up_to=1.0, alpha=1.0, markers=True,
             pulse=1.0, start=None, grid=True):
    rounded(img, (box[0] - 22, box[1] - 22, box[2] + 22, box[3] + 22), CARD,
            radius=26, width=2, alpha=int(240 * clamp(alpha * 1.4)))
    if grid:
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        for i in range(1, 6):
            x = box[0] + (box[2] - box[0]) * i / 6
            y = box[1] + (box[3] - box[1]) * i / 6
            d.line((x, box[1], x, box[3]), fill=(38, 50, 64, 90), width=1)
            d.line((box[0], y, box[2], y), fill=(38, 50, 64, 90), width=1)
        img.alpha_composite(layer)
    pts = draw_path(img, points, box, color, alpha=alpha, up_to=up_to, start=start)
    if markers and pts:
        head = pts[min(len(pts) - 1, int(len(pts) * clamp(up_to)) - 1)]
        draw_marker(img, head, color, radius=11, pulse=pulse)
    return pts


# ------------------------------------------------------------------ 장면
def scene_hook(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "올리기 전에 도는 검사", 72, 442, 24, "semibold", CYAN)
    paste_text(img, "러닝 기록 올렸더니", 66, 480, 44, "black", FG)
    paste_text(img, "집 앞이 찍혔다", 66, 536, 58, "black", RED)
    grow = ease_out(u / 1.0)
    score = int(AFTER_SCORE * grow)
    paste_text(img, "고친 뒤", 72, 626, 24, "semibold", DIM)
    paste_text(img, f"{BEFORE_SCORE} →", 160, 618, 40, "black", DIM)
    paste_text(img, f"{score}", 258, 606, 58, "black", GREEN if score > 0 else RED)
    paste_text(img, "/100", 258 + font(58, "black").getlength(f"{score}") + 10, 632, 24,
               "semibold", MUTED, alpha=fade(u, 0.12))
    bar(img, 70, 690, 620, 12, grow, GREEN, alpha=0.95)
    paste_text(img, "GPX 안에는 시작한 자리가 남는다", 72, 728, 26, "bold",
               (200, 216, 232), alpha=fade(u, 0.25))
    paste_text(img, "앱의 숨김 구역은 파일에 적용되지 않는다", 72, 774, 24, "semibold", AMBER,
               alpha=fade(u, 0.4))
    a = fade(u, 0.35)
    box = (120, 846, 812, 1048)
    map_card(img, box, BEFORE_TRACK, BLUE, alpha=0.7 * a, markers=False)
    pts = project(BEFORE_TRACK, box)
    if a > 0.2:
        draw_marker(img, pts[0], RED, radius=10, pulse=1.0 + 0.1 * math.sin(u * 6))
    paste_text(img, "이 선의 끝이 집이다", 120, 1098, 21, "semibold", (150, 166, 184),
               alpha=fade(u, 0.6))
    footer()(img)
    return img


def scene_principle(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "왕복 코스의 비밀", 72, 440, 24, "semibold", CYAN)
    paste_text(img, "시작과 끝이 같으면", 66, 476, 40, "black", FG)
    paste_text(img, "그 자리가 집이다", 66, 524, 42, "black", RED, alpha=fade(u, 0.12))
    box = (110, 600, 970, 980)
    map_card(img, box, BEFORE_TRACK, BLUE, up_to=1.0, alpha=0.85,
             pulse=1.0 + 0.12 * math.sin(u * 6))
    pts = project(BEFORE_TRACK, box)
    draw_marker(img, pts[0], RED, radius=14, pulse=1.15 + 0.15 * math.sin(u * 6))
    paste_text(img, "출발 · 도착", pts[0][0] - 52, pts[0][1] + 46, 21, "bold", RED,
               alpha=fade(u, 0.3))
    paste_text(img, "앱에서 숨긴 구역은 화면에서만 지워진다", 72, 1024, 23, "bold",
               (206, 218, 232), alpha=fade(u, 0.4))
    paste_text(img, "내보낸 .gpx 에는 그대로 남는다", 72, 1066, 25, "black", AMBER,
               alpha=fade(u, 0.55))
    footer()(img)
    return img


def scene_measure(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, f"공개 GPX {FILES}개를 열어 봤다 · 점 {POINTS_TOTAL}개", 72, 440, 21,
               "semibold", CYAN)
    paste_text(img, "통과한 파일이 없다", 66, 476, 42, "black", FG)
    rows = [
        ("creator 에 앱 이름", str(APPS), f"{APPS / FILES * 100:.0f}%", AMBER),
        ("정확도(오차) 정보 없음", str(NO_ACCURACY), f"{NO_ACCURACY / FILES * 100:.0f}%", AMBER),
        ("시작 시각이 그대로", str(START_TIMES), f"{START_TIMES / FILES * 100:.0f}%", AMBER),
        ("속도가 튀는 파일", str(SPIKES), f"{SPIKES / FILES * 100:.0f}%", BLUE),
        ("시작한 자리로 돌아온 파일", str(ROUND_TRIPS), f"{ROUND_TRIPS / FILES * 100:.0f}%", RED),
    ]
    for index, (label, value, rate, color) in enumerate(rows):
        a = fade(u, 0.14 + index * 0.1)
        y = 560 + index * 70
        paste_text(img, label, 72, y, 21, "bold", (206, 216, 228), alpha=a)
        paste_text(img, value, 622, y - 6, 30, "black", color, alpha=a)
        paste_text(img, rate, 690, y + 2, 19, "semibold", (132, 146, 164), alpha=a)
    a = fade(u, 0.68)
    rounded(img, (66, 928, 846, 1032), CARD, radius=22, width=2, alpha=int(235 * a))
    paste_text(img, "막음이 걸린 파일 17개 — 대부분 앱 이름 한 줄", 92, 950, 21,
               "semibold", (150, 168, 186), alpha=a)
    paste_text(img, "위치를 지워도 그 한 줄은 남는다", 92, 988, 24, "black", RED, alpha=a)
    footer()(img)
    return img


def scene_multi(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "여러 기록을 모으면", 72, 440, 24, "semibold", CYAN)
    paste_text(img, "한 파일은 힌트", 66, 474, 44, "black", FG)
    paste_text(img, f"{CLUSTER_FILES}개 파일은 주소", 66, 528, 44, "black", RED,
               alpha=fade(u, 0.12))
    box = (150, 630, 930, 960)
    map_card(img, box, BEFORE_TRACK, VIOLET, up_to=0.55, alpha=0.55, markers=False)
    pts = project(BEFORE_TRACK, box)
    for index in range(CLUSTER_FILES):
        a = fade(u, 0.18 + index * 0.14)
        x = pts[0][0] + (index - 1) * 16
        y = pts[0][1] + (index - 1) * 10
        draw_marker(img, (x, y), GREEN if a > 0.5 else DIM, radius=9 + index,
                    halo=a > 0.5, pulse=1.0)
    paste_text(img, f"같은 100m 칸에서 시작한 파일 {CLUSTER_FILES}개", 72, 1010, 25, "bold",
               (206, 218, 232), alpha=fade(u, 0.5))
    paste_text(img, f"무게중심 흩어짐 {CLUSTER_SPREAD}m — 건물 한 채 수준", 72, 1054, 25, "black",
               RED, alpha=fade(u, 0.66))
    paste_text(img, "앱의 숨김 구역은 파일마다 따로 지워진다", 72, 1110, 21, "semibold", MUTED,
               alpha=fade(u, 0.84))
    footer()(img)
    return img


def scene_fix(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "고치는 건 두 가지", 72, 440, 24, "semibold", CYAN)
    paste_text(img, f"{BEFORE_SCORE} → {AFTER_SCORE}", 66, 474, 74, "black", GREEN)
    paste_text(img, "시작·끝에서 반경만큼 잘라 낸다", 66, 566, 26, "black", FG,
               alpha=fade(u, 0.14))
    box = (430, 598, 950, 862)
    map_card(img, box, AFTER_TRACK, GREEN, alpha=0.9, markers=False)
    cut = project(BEFORE_TRACK, box)[0]
    draw_marker(img, cut, DIM, radius=8, halo=False)
    paste_text(img, "잘린 자리", cut[0] - 104, cut[1] + 16, 18, "semibold", DIM,
               alpha=fade(u, 0.45))
    rows = [
        ("점", f"{BEFORE_POINTS} → {AFTER_POINTS}"),
        ("시작점", f"{START_MOVED}m 옮겨짐"),
        ("끝점", f"{END_MOVED}m 옮겨짐"),
        ("metadata", "전부 지움"),
    ]
    for index, (label, value) in enumerate(rows):
        a = fade(u, 0.2 + index * 0.1)
        y = 604 + index * 74
        paste_text(img, label, 72, y, 20, "semibold", (150, 166, 184), alpha=a)
        paste_text(img, value, 72, y + 26, 26, "black", GREEN, alpha=a)
    a = fade(u, 0.66)
    paste_text(img, f"공개 파일 {SCRUB_FILES}개 다시 재기", 72, 946, 21, "semibold", MUTED, alpha=a)
    paste_text(img, f"{SCRUB_BEFORE}점 → {SCRUB_AFTER}점 · 반경 밖 9/9", 72, 986, 26, "black",
               (200, 232, 214), alpha=fade(u, 0.78))
    paste_text(img, "다른 파서(gpxpy)로 다시 열어 확인", 72, 1046, 20, "semibold", (132, 148, 166),
               alpha=fade(u, 0.9))
    footer()(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "한계", 72, 440, 24, "semibold", CYAN)
    paste_text(img, "지웠다고 다 지워지지 않는다", 66, 476, 34, "black", FG)
    rows = [
        "왕복 코스는 남은 선이 아직 집을 가리킨다",
        "이미 올린 사본·플랫폼 계정은 이 파일을 고쳐도 남는다",
        "좌표를 주소로 바꾸지는 않는다 — '시작한 자리'까지만",
        "읽지 못한 파일은 통과가 아니라 보류",
        "원본은 고치지 않는다 — 새 파일만 쓴다",
    ]
    for index, line in enumerate(rows):
        a = fade(u, 0.16 + index * 0.1)
        y = 560 + index * 84
        paste_text(img, "·", 72, y, 30, "black", RED, alpha=a)
        paste_text(img, line, 104, y + 3, 21, "bold", (216, 224, 234), alpha=a)
    paste_text(img, "모르는 것은 통과로 바꾸지 않는다", 72, 1060, 24, "black", VIOLET,
               alpha=fade(u, 0.82))
    footer()(img)
    return img


def scene_tools(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "gpx-guard", 72, 448, 26, "semibold", CYAN)
    paste_text(img, f"규칙 {RULES} · 툴 {TOOLS}", 66, 486, 50, "black", FG)
    paste_text(img, f"테스트 {TESTS} 통과", 66, 552, 34, "black", GREEN, alpha=fade(u, 0.22))
    paste_text(img, "형식 · 측정 · 품질 · 위치 · 작성정보 · 글자", 72, 618, 20,
               "semibold", MUTED, alpha=fade(u, 0.4))
    a = fade(u, 0.12)
    rounded(img, (66, 690, 846, 1010), CARD, radius=22, width=2, alpha=int(235 * a))
    rows = ["open_track → track_report", "privacy_report · routine_report",
            "scan_folder → home_candidates", "scrub_track → verify_scrub"]
    for index, line in enumerate(rows):
        aa = fade(u, 0.16 + index * 0.06)
        paste_text(img, line, 92, 718 + index * 58, 21, "semibold",
                   (186, 202, 220) if index < 3 else GREEN, alpha=aa)
    paste_text(img, "GPX 파일 하나 — 읽기만, 고친 것은 새 파일", 92, 956, 19, "semibold",
               (140, 156, 174), alpha=fade(u, 0.45))
    footer()(img)
    return img


LOOP_HOLD = 1.4


def scene_loop(u: float) -> Image.Image:
    """마지막 장면 — 첫 화면과 같은 문장. 마지막 0.9초에 점수 막대가 0 으로 돌아가
    다음 재생의 첫 프레임과 정확히 이어진다(끊김 없는 루프)."""
    if u <= LOOP_HOLD:
        return scene_hook(9.9)
    back = clamp((u - LOOP_HOLD) / 0.9)
    return scene_hook(9.9 * (1 - ease_out(back)))


SCENES = [
    (0.0, 1.6, scene_hook),
    (1.6, 5.6, scene_principle),
    (5.6, 9.6, scene_measure),
    (9.6, 13.6, scene_multi),
    (13.6, 16.4, scene_fix),
    (16.4, 18.2, scene_limits),
    (18.2, DUR, scene_loop),
]


def scene_at(t: float) -> Image.Image:
    for start, end, builder in SCENES:
        if start <= t < end:
            return builder(t - start)
    return SCENES[-1][2](t - SCENES[-1][0])


def grain(frame: Image.Image) -> Image.Image:
    rnd = random.Random(30)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(1400):
        x, y = rnd.randrange(0, W), rnd.randrange(0, H)
        a = rnd.randrange(4, 14)
        d.point((x, y), fill=(255, 255, 255, a))
    return Image.alpha_composite(frame, layer)


def render(t: float) -> Image.Image:
    return grain(dust(scene_at(t))).convert("RGB")


def build_poster() -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "올리기 전에,", 72, 440, 26, "semibold", CYAN)
    paste_text(img, "집이 찍혔는지", 66, 482, 50, "black", FG)
    paste_text(img, "먼저 본다", 66, 542, 50, "black", RED)
    box = (110, 640, 970, 1010)
    map_card(img, box, BEFORE_TRACK, BLUE, alpha=0.85)
    draw_marker(img, project(BEFORE_TRACK, box)[0], RED, radius=13)
    paste_text(img, f"공개 GPX {FILES}개 · 앱 이름 {APPS} · 왕복 {ROUND_TRIPS}", 72, 1062, 20,
               "bold", FG)
    paste_text(img, f"before {BEFORE_SCORE} → after {AFTER_SCORE} · 규칙 {RULES} · 툴 {TOOLS}",
               72, 1100, 20, "bold", GREEN)
    paste_text(img, f"테스트 {TESTS} · Day 30", 72, 1136, 19, "semibold", DIM)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day30.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day30-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day30-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/.tmp-d30/frames30")
    if frames.exists():
        shutil.rmtree(frames)
    frames.mkdir(parents=True)
    total = int(round(DUR * FPS))
    for index in range(total):
        render(index / FPS).save(frames / f"{index:05d}.png")
    ffmpeg = find_ffmpeg()
    audio = Path(args.audio)
    if not audio.exists():
        print("오디오가 없습니다 — reels/build_audio.py 를 먼저 실행하세요", file=sys.stderr)
        return 1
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
