#!/usr/bin/env python3
"""Day 27 릴스 생성기 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                 # frames -> reels-day27.mp4 (오디오는 build_audio.py)
    python3 reels/build_reels.py --frame 1.0     # 한 프레임 미리보기
    python3 reels/build_reels.py --poster        # 커버 이미지

0.0 ~ 1.6   훅     "인덱스가 있어도 / LIKE 는 안 탄다" + 0 → 3,503행 카운터
1.6 ~ 5.6   원리   LIKE 는 대소문자 무시 · GLOB 은 구분 → BINARY 인덱스
5.6 ~ 9.6   실측   30만 행: LIKE 1.2× vs GLOB 3.7× · ORDER BY 2,124× · 합계 2.7×
9.6 ~ 13.6  고치기 86 → 100 · 조건 모양 6가지
13.6 ~ 16.4 한계   SQLite 만 · 조인 순서 예측 안 함 · 통계가 계획을 바꾼다
16.4 ~ 18.2 도구   규칙 76 · 툴 17 · 테스트 316 · 예측 43/52
18.2 ~ 20.5 루프   첫 화면과 같은 문장·카운터로 돌아간다

Safe Zone: 상단 20%(y 0~384), 하단 35%(y 1250~1920), 우측 버튼(x 860~1080, y 900~1920)
에는 문구를 두지 않는다. 모든 문구는 y 390~1220, y>900 이면 x+폭<=860.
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

# 실측값 (work/measure-report.json · 2026-12-13 · SQLite 3.46.1)
TRACK_ROWS = 3503
LIKE_ROWS = 199
GLOB_LOWER_ROWS = 0
LIKE_MS, GLOB_MS = 0.40, 0.26
LIKE_BEFORE, LIKE_AFTER = 25.91, 21.78
GLOB_BEFORE, GLOB_AFTER = 25.18, 6.74
SORT_BEFORE, SORT_AFTER = 19.50, 0.01
TOTAL_BEFORE, TOTAL_AFTER = 214.7, 78.6
BEFORE_SCORE, AFTER_SCORE = 86, 100
BEFORE_BLOCKS, BEFORE_WARNS, BEFORE_INFOS = 18, 9, 27
AGREE, TOTAL_JUDGED = 43, 52
RULES, TOOLS, TESTS = 76, 17, 316
WRITE_RATIO, SIZE_RATIO = 4.16, 2.88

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
    gd.ellipse((60, 520, 1000, 1380), fill=(10, 26, 34))
    gd.ellipse((240, 700, 760, 1180), fill=(8, 22, 20))
    glow = glow.filter(ImageFilter.GaussianBlur(190))
    return Image.blend(img, Image.blend(img, glow, 0.6), 0.5)


BASE = gradient().convert("RGBA")
DARK = BASE.copy()


def dust(img, seed: int = 27) -> Image.Image:
    rnd = random.Random(seed)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(100):
        x, y = rnd.randrange(0, W), rnd.randrange(0, H)
        r = rnd.choice((1, 1, 2))
        a = rnd.randrange(8, 26)
        d.ellipse((x, y, x + r, y + r), fill=(210, 230, 240, a))
    return Image.alpha_composite(img, layer)


def brand(img) -> None:
    w = paste_text(img, "1일 1스킬", 72, 398, 26, "extrabold", GREEN)
    paste_text(img, "Day 27", 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "query-guard · 규칙 76 → 붙이기 전에 무엇을 읽는지"):
    def draw(img) -> None:
        rounded(img, (66, 1144, 852, 1198), (17, 23, 31), radius=27, width=0, alpha=235)
        paste_text(img, text, 90, 1158, 22, "semibold", (112, 126, 142))
    return draw


def scene_hook(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "Track.Name 에 인덱스를 만들어도", 72, 442, 24, "semibold", CYAN)
    paste_text(img, "인덱스가 있어도", 66, 480, 50, "black", FG)
    paste_text(img, "LIKE 는 안 탄다", 66, 538, 56, "black", RED)
    grow = ease_out(u / 1.15)
    rows = int(TRACK_ROWS * grow)
    paste_text(img, "0 →", 72, 646, 40, "black", DIM)
    paste_text(img, f"{rows:,}", 174, 638, 58, "black", RED)
    paste_text(img, "행", 174 + font(58, "black").getlength(f"{rows:,}") + 10, 660, 28,
               "semibold", MUTED, alpha=fade(u, 0.15))
    paste_text(img, "전부 읽는다", 700, 658, 24, "semibold", MUTED, alpha=fade(u, 0.2))
    bar(img, 70, 730, 640, 12, grow, RED, alpha=0.95)
    paste_text(img, "같은 접두 검색인데", 72, 768, 26, "bold", (200, 216, 232),
               alpha=fade(u, 0.28))
    paste_text(img, "GLOB 은 인덱스를 탄다", 72, 810, 26, "bold", GREEN,
               alpha=fade(u, 0.38))
    paste_text(img, "문법이 아니라 조건의 모양 문제", 72, 866, 25, "semibold", MUTED,
               alpha=fade(u, 0.48))
    paste_text(img, "출하 점수 86/100 · 보류", 72, 966, 30, "black", AMBER,
               alpha=fade(u, 0.62))
    footer()(img)
    return img


def scene_principle(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "인덱스는 BINARY 정렬 · LIKE 는 NOCASE 비교", 72, 440, 23, "semibold", CYAN)
    paste_text(img, "대소문자를 무시하면", 66, 476, 42, "black", FG)
    paste_text(img, "범위를 못 잡는다", 66, 528, 42, "black", RED, alpha=fade(u, 0.12))
    rows = [
        ("LIKE 'A%'", "대소문자 무시 → BINARY 인덱스 못 씀", "199행 · SCAN", RED),
        ("GLOB 'A*'", "대소문자 구분 → 인덱스 범위", "199행 · SEARCH", GREEN),
        ("GLOB 'a*'", "같은 결과라고 가정하면 틀린다", "0행 · SEARCH", AMBER),
    ]
    for index, (label, desc, verdict, color) in enumerate(rows):
        a = fade(u, 0.2 + index * 0.14)
        y = 604 + index * 86
        paste_text(img, label, 72, y, 26, "black", color, alpha=a)
        paste_text(img, desc, 300, y + 3, 20, "semibold", (206, 216, 228), alpha=a)
        paste_text(img, verdict, 300, y + 32, 20, "bold", color, alpha=a)
    a = fade(u, 0.66)
    rounded(img, (66, 880, 846, 1030), CARD, radius=22, width=2, alpha=int(235 * a))
    paste_text(img, "해법 두 가지", 92, 900, 21, "semibold", (150, 168, 186), alpha=a)
    paste_text(img, "GLOB 'a*' 로 바꾸거나", 92, 934, 27, "black", GREEN, alpha=a)
    paste_text(img, "COLLATE NOCASE 인덱스를 만든다", 92, 976, 24, "bold", FG, alpha=a)
    paste_text(img, "인덱스를 더 만드는 문제가 아니다", 72, 1076, 24, "bold", (200, 224, 214),
               alpha=fade(u, 0.9))
    footer()(img)
    return img


def scene_measure(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "합성 30만 행 · 인덱스 5개 전/후", 72, 440, 24, "semibold", CYAN)
    paste_text(img, "같은 뜻, 다른 배수", 66, 476, 46, "black", FG)
    rows = [
        ("LIKE '2026-03-%'", f"{LIKE_BEFORE} → {LIKE_AFTER}ms", "1.2×", RED),
        ("GLOB '2026-03-*'", f"{GLOB_BEFORE} → {GLOB_AFTER}ms", "3.7×", GREEN),
        ("ORDER BY amount LIMIT", f"{SORT_BEFORE} → {SORT_AFTER}ms", "2,124×", GREEN),
    ]
    for index, (label, value, times, color) in enumerate(rows):
        a = fade(u, 0.16 + index * 0.13)
        y = 566 + index * 84
        paste_text(img, label, 72, y, 23, "bold", (206, 216, 228), alpha=a)
        paste_text(img, value, 72, y + 32, 24, "black", color, alpha=a)
        paste_text(img, times, 640, y + 14, 30, "black", color, alpha=a)
    a = fade(u, 0.6)
    rounded(img, (66, 840, 846, 962), CARD, radius=22, width=2, alpha=int(235 * a))
    paste_text(img, "합계", 92, 862, 21, "semibold", (150, 168, 186), alpha=a)
    paste_text(img, f"{TOTAL_BEFORE}ms → {TOTAL_AFTER}ms", 92, 892, 34, "black", FG, alpha=a)
    paste_text(img, "2.7× · 결과 행 수 전부 같음", 560, 898, 22, "bold", GREEN, alpha=a)
    a = fade(u, 0.74)
    paste_text(img, "인덱스 쓰기 비용도 쟀다", 72, 986, 21, "semibold", (128, 178, 210), alpha=a)
    paste_text(img, f"INSERT 100,000행 {WRITE_RATIO}× · 크기 {SIZE_RATIO}×", 72, 1020, 24,
               "black", AMBER, alpha=a)
    paste_text(img, "그래서 만들기 전에 잰다", 72, 1072, 24, "bold", (200, 224, 214),
               alpha=fade(u, 0.9))
    footer()(img)
    return img


def scene_fix(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "고치는 건 조건 모양", 72, 440, 24, "semibold", CYAN)
    paste_text(img, f"{BEFORE_SCORE} → {AFTER_SCORE}", 66, 474, 76, "black", GREEN)
    paste_text(img, "보류 → 통과", 66, 572, 42, "black", FG, alpha=fade(u, 0.16))
    rows = [
        ("strftime() =", "범위 조건"),
        ("LIKE 'kim%'", "GLOB 'kim*'"),
        ("zip = 15223", "zip = '15223'"),
        ("LEFT JOIN + WHERE", "INNER JOIN ... AND"),
        ("!= · OR 한 갈래", "IN · UNION ALL"),
        ("OFFSET 5000", "WHERE id > 5000"),
    ]
    for index, (before, after) in enumerate(rows):
        y = 654 + index * 56
        a = fade(u, 0.24 + index * 0.08)
        paste_text(img, before, 72, y, 21, "semibold", (176, 190, 208), alpha=a)
        paste_text(img, "→", 470, y, 21, "bold", DIM, alpha=a)
        paste_text(img, after, 512, y, 21, "bold", GREEN, alpha=a)
    a = fade(u, 0.82)
    paste_text(img, f"막음 {BEFORE_BLOCKS} → 0 · 주의 {BEFORE_WARNS} → 0", 72, 1020, 26,
               "black", FG, alpha=a)
    paste_text(img, f"참고 {BEFORE_INFOS} → 34 · 인덱스 7개 추가", 72, 1064, 22, "semibold",
               MUTED, alpha=fade(u, 0.94))
    footer()(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "한계", 72, 440, 24, "semibold", CYAN)
    paste_text(img, "계획은 읽어도", 66, 476, 46, "black", FG)
    paste_text(img, "비용은 안 잰다", 66, 530, 42, "black", AMBER, alpha=fade(u, 0.14))
    rows = [
        "SQLite 문법·계획만 읽는다",
        "조인 순서는 예측하지 않는다 (82.7% 의 어긋남 9건)",
        "통계가 없으면 ~10,000행으로 가정한다",
        "ANALYZE 뒤엔 skip-scan(ANY)이 생긴다",
        "인덱스 효과는 메모리 사본의 값이다",
        "동시성·락·트랜잭션은 범위 밖",
    ]
    for index, line in enumerate(rows):
        y = 612 + index * 66
        a = fade(u, 0.18 + index * 0.1)
        paste_text(img, "·", 72, y, 30, "black", RED, alpha=a)
        paste_text(img, line, 104, y + 3, 22, "bold", (216, 224, 234), alpha=a)
    paste_text(img, "모르는 것은 통과로 바꾸지 않는다", 72, 1052, 23, "semibold", VIOLET,
               alpha=fade(u, 0.86))
    footer()(img)
    return img


def scene_tools(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "query-guard", 72, 448, 26, "semibold", CYAN)
    paste_text(img, f"규칙 {RULES} · 툴 {TOOLS}", 66, 486, 54, "black", FG)
    paste_text(img, f"테스트 {TESTS} 통과", 66, 556, 36, "black", GREEN, alpha=fade(u, 0.22))
    paste_text(img, f"예측 대 실측 {AGREE}/{TOTAL_JUDGED} (82.7%) · 놓친 경로 0", 72, 626, 22,
               "semibold", MUTED, alpha=fade(u, 0.42))
    a = fade(u, 0.12)
    rounded(img, (66, 700, 846, 1010), CARD, radius=22, width=2, alpha=int(235 * a))
    rows = ["open_workspace → release_gate", "check_query → 예측 대 실측",
            "suggest_indexes → measure_index", "메모리 사본에서만 만든다"]
    for index, line in enumerate(rows):
        aa = fade(u, 0.16 + index * 0.06)
        paste_text(img, line, 92, 728 + index * 58, 22, "semibold",
                   (186, 202, 220) if index < 3 else GREEN, alpha=aa)
    paste_text(img, "schema.sql + queries.sql + indexes.sql", 92, 964, 20, "semibold",
               (140, 156, 174), alpha=fade(u, 0.45))
    footer()(img)
    return img


def scene_loop(u: float) -> Image.Image:
    return scene_hook(9.9)


SCENES = [
    (0.0, 1.6, scene_hook),
    (1.6, 5.6, scene_principle),
    (5.6, 9.6, scene_measure),
    (9.6, 13.6, scene_fix),
    (13.6, 16.4, scene_limits),
    (16.4, 18.2, scene_tools),
    (18.2, DUR, scene_loop),
]


def scene_at(t: float) -> Image.Image:
    for start, end, builder in SCENES:
        if start <= t < end:
            return builder(t - start)
    return SCENES[-1][2](t - SCENES[-1][0])


def grain(frame: Image.Image) -> Image.Image:
    rnd = random.Random(27)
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
    paste_text(img, "붙이기 전에,", 72, 440, 26, "semibold", CYAN)
    paste_text(img, "인덱스가 아니라", 66, 482, 50, "black", FG)
    paste_text(img, "조건을 본다", 66, 540, 50, "black", RED)
    paste_text(img, "접근 · 조건 · 정렬 · 조인 · 타입", 72, 636, 24, "semibold", GREEN)
    rounded(img, (66, 726, 826, 1006), CARD, radius=22, width=2)
    paste_text(img, "query-guard — 쿼리 출하 게이트", 90, 748, 21, "semibold", MUTED)
    paste_text(img, "LIKE 1.2× vs GLOB 3.7×", 90, 786, 36, "black", (190, 230, 210))
    paste_text(img, "30만 행 · 합계 2.7×", 90, 842, 26, "bold", FG)
    paste_text(img, f"before {BEFORE_SCORE} → after {AFTER_SCORE}", 90, 888, 24, "bold", GREEN)
    paste_text(img, f"규칙 {RULES} · 툴 {TOOLS} · 테스트 {TESTS}", 90, 934, 22, "semibold",
               (150, 180, 200))
    paste_text(img, "Day 27 · 공개 스킬 2개를 섞어 만든 검사 도구", 72, 1042, 23, "semibold", DIM)
    paste_text(img, "인덱스가 있어도 LIKE 는 안 탄다", 72, 1088, 23, "semibold", MUTED)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day27.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day27-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day27-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/.tmp-d27/frames27")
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
