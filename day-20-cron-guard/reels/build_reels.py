#!/usr/bin/env python3
"""Day 20 릴스 생성기 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                 # frames -> reels-day20.mp4 (오디오는 build_audio.py)
    python3 reels/build_reels.py --frame 1.0     # 한 프레임 미리보기
    python3 reels/build_reels.py --poster        # 커버 이미지만

0.0 ~ 1.6   훅     "1일만 도는 게 아닙니다" — 1년 61일 카운터 0 → 61, 달마다 막대가 자란다
1.6 ~ 5.6   문제   일 12 + 요일 52 − 겹친 3 = 61 (AND 가 아니라 OR)
5.6 ~ 9.6   실측   공개 워크플로 149 · cron 164 · 46%가 0분 / crontab 28 · 162줄 · 40%가 0분
9.6 ~ 13.6  고치기 22 → 98 · 61일 → 12일 · 겹침 302 → 68
13.6 ~ 16.4 한계   돌려 보지 않음 · 서버 시간대 모름 · DST 는 구현체마다
16.4 ~ 18.2 도구   규칙 58 · 툴 14 · 테스트 344
18.2 ~ 20.5 루프   첫 화면과 같은 문장·같은 카운터로 돌아간다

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
CARD = (17, 23, 33)
EDGE = (44, 56, 72)

HERE = Path(__file__).resolve().parent
FONT_DIRS = [HERE / "fonts", HERE.parent.parent / "day-19-docker-guard" / "reels" / "fonts"]
WEIGHTS = {
    "black": "Pretendard-Black.otf",
    "extrabold": "Pretendard-ExtraBold.otf",
    "bold": "Pretendard-Bold.otf",
    "semibold": "Pretendard-SemiBold.otf",
    "medium": "Pretendard-Medium.otf",
}

SAFE_TOP, SAFE_BOTTOM, SAFE_RIGHT_X = 390, 1220, 860

# 2027년 `0 4 1 * 1` 의 달별 실행일 수 (tools/demo.py 실측)
MONTH_DAYS = [5, 4, 5, 5, 6, 5, 5, 6, 5, 5, 5, 5]
MONTH_TOTAL = sum(MONTH_DAYS)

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
            alpha=int(220 * alpha))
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
        d.line((0, y, W, y), fill=(shade - 2, shade + 1, shade + 7))
    glow = Image.new("RGB", (W, H), (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((80, 500, 1000, 1360), fill=(16, 26, 40))
    glow = glow.filter(ImageFilter.GaussianBlur(190))
    return Image.blend(img, Image.blend(img, glow, 0.6), 0.5)


BASE = gradient().convert("RGBA")
DARK = BASE.copy()


def dust(img, seed: int = 20) -> Image.Image:
    rnd = random.Random(seed)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(90):
        x, y = rnd.randrange(0, W), rnd.randrange(0, H)
        r = rnd.choice((1, 1, 2))
        a = rnd.randrange(8, 26)
        d.ellipse((x, y, x + r, y + r), fill=(210, 230, 240, a))
    return Image.alpha_composite(img, layer)


def brand(img) -> None:
    w = paste_text(img, "1일 1스킬", 72, 398, 26, "extrabold", GREEN)
    paste_text(img, "Day 20", 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "cron-guard · 규칙 58종 · 다음 실행을 세는 도구"):
    def draw(img) -> None:
        rounded(img, (66, 1144, 852, 1198), (17, 23, 31), radius=27, width=0, alpha=235)
        paste_text(img, text, 90, 1158, 22, "semibold", (112, 126, 142))
    return draw


def month_chart(img, progress: float, y: int = 846, alpha: float = 1.0) -> None:
    """12달 막대 — 진행에 따라 왼쪽부터 자란다."""
    x0, step, width = 66, 56, 40
    peak = max(MONTH_DAYS)
    for index, count in enumerate(MONTH_DAYS):
        height = int(150 * count / peak)
        x = x0 + index * step
        rounded(img, (x, y + 160 - height, x + width, y + 160), (24, 32, 44), radius=10, width=0,
                alpha=int(200 * alpha))
        grow = clamp(progress * 12 - index)
        if grow > 0:
            filled = int(height * grow)
            color = GREEN if count != 6 else AMBER
            rounded(img, (x, y + 160 - filled, x + width, y + 160), color, radius=10, width=0,
                    alpha=int(240 * alpha))


def compare_bars(img, grow: float, alpha: float = 1.0) -> None:
    """12일(의도) vs 61일(실제) — 다섯 배를 한눈에."""
    width = 380
    rows = [("1일만", 12, BLUE, 792), ("실제", MONTH_TOTAL, GREEN, 872)]
    for label, value, color, y in rows:
        paste_text(img, label, 70, y, 25, "bold", MUTED, alpha=alpha)
        shown = value * grow
        bar(img, 220, y + 6, width, 18, shown / MONTH_TOTAL, color, alpha=alpha)
        paste_text(img, f"{int(round(shown))}일", 630, y, 27, "black", color, alpha=alpha)
    paste_text(img, "×5", 70, 950, 34, "black", AMBER, alpha=alpha * grow)
    paste_text(img, "의도한 12일의 다섯 배", 150, 958, 23, "semibold", (198, 206, 218), alpha=alpha * grow)


def scene_hook(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "2027년 · 0 4 1 * 1", 72, 442, 25, "semibold", (128, 178, 210))
    paste_text(img, "1일만 도는 게", 66, 482, 62, "black", FG)
    paste_text(img, "아닙니다", 66, 552, 82, "black", AMBER)
    grow = ease_out(u / 0.9)
    count = int(round(MONTH_TOTAL * grow))
    paste_text(img, f"1년에 {count}일", 72, 662, 64, "black", GREEN)
    paste_text(img, "‘매월 1일’과 ‘매주 월요일’은 OR", 72, 748, 24, "semibold", MUTED,
               alpha=fade(u, 0.15))
    compare_bars(img, grow)
    bar(img, 70, 1052, 440, 10, MONTH_TOTAL / 365, VIOLET, alpha=0.9)
    paste_text(img, f"365일 중 {MONTH_TOTAL}일 (17%)", 530, 1044, 21, "semibold", DIM)
    footer()(img)
    return img


def scene_problem(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "왜 61일인가", 72, 438, 25, "semibold", (128, 178, 210))
    paste_text(img, "cron은 ‘그리고’가", 66, 474, 50, "black", FG, alpha=fade(u, 0.0))
    paste_text(img, "아니라 ‘또는’", 66, 532, 50, "black", AMBER, alpha=fade(u, 0.12))
    rows = [("일만 보면", "12일", BLUE),
            ("요일만 보면", "52일", VIOLET),
            ("겹친 날", "− 3일", DIM)]
    for index, (label, value, color) in enumerate(rows):
        y = 626 + index * 74
        a = fade(u, 0.35 + index * 0.18)
        paste_text(img, label, 72, y + 4, 27, "semibold", MUTED, alpha=a)
        paste_text(img, value, 340, y, 30, "bold", color, alpha=a)
    a = fade(u, 0.95)
    rounded(img, (66, 860, 800, 950), CARD, radius=20, width=2, alpha=int(235 * a))
    paste_text(img, "=", 90, 878, 40, "black", DIM, alpha=a)
    paste_text(img, "61일", 140, 872, 46, "black", GREEN, alpha=a)
    paste_text(img, "1일과 월요일이 겹친 날은 한 번만", 300, 888, 21, "semibold", MUTED, alpha=a)
    paste_text(img, "의도한 12일의 다섯 배", 72, 986, 30, "bold", AMBER, alpha=fade(u, 1.15))
    paste_text(img, "12 + 52 − 3 = 61", 72, 1050, 24, "semibold", DIM, alpha=fade(u, 1.25))
    footer()(img)
    return img


def scene_corpus(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "공개 자료 실측", 72, 438, 25, "semibold", (128, 178, 210))
    paste_text(img, "워크플로 149 · cron 164", 66, 474, 44, "black", FG, alpha=fade(u, 0.0))
    paste_text(img, "46%가 같은 분(0분)에", 66, 548, 40, "black", AMBER, alpha=fade(u, 0.2))
    paste_text(img, "concurrency 없음 47%", 66, 604, 32, "bold", (206, 216, 228), alpha=fade(u, 0.35))
    paste_text(img, "crontab 28개 · 162줄 — 40%가 0분", 66, 660, 30, "semibold", MUTED, alpha=fade(u, 0.5))
    rounded(img, (66, 736, 800, 890), CARD, radius=22, width=2, alpha=int(235 * fade(u, 0.65)))
    paste_text(img, "croniter와 9,230쌍 대조", 90, 758, 21, "semibold", MUTED, alpha=fade(u, 0.65))
    paste_text(img, "95.25% 일치", 88, 790, 44, "black", GREEN, alpha=fade(u, 0.75))
    paste_text(img, "어긋난 23개는 전부 */N 해석 차이", 90, 848, 20, "semibold", DIM, alpha=fade(u, 0.85))
    paste_text(img, "문법은 깨끗한데, 시각이 몰린다", 72, 938, 27, "bold", (190, 214, 236),
               alpha=fade(u, 1.0))
    a = fade(u, 1.05)
    bar(img, 70, 1002, 620, 14, 0.457, AMBER, alpha=a)
    paste_text(img, "정각(0분)에 몰린 cron 45.7%", 70, 1026, 21, "semibold", DIM, alpha=a)
    footer()(img)
    return img


def scene_fix(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "고치면", 72, 438, 25, "semibold", (128, 178, 210))
    paste_text(img, "22 → 98", 66, 474, 76, "black", GREEN, alpha=fade(u, 0.0))
    paste_text(img, "보류 → 통과", 66, 572, 44, "black", FG, alpha=fade(u, 0.22))
    rows = [("2027년 실행일", "61일 → 12일"),
            ("30일 겹침", "302 → 68"),
            ("최대 동시 실행", "3 → 2")]
    for index, (label, value) in enumerate(rows):
        y = 664 + index * 78
        a = fade(u, 0.45 + index * 0.18)
        paste_text(img, label, 72, y + 8, 26, "semibold", MUTED, alpha=a)
        paste_text(img, value, 340, y, 30, "bold", FG, alpha=a)
    bar(img, 70, 872, 620, 12, 22 / 100, RED, alpha=fade(u, 0.5))
    bar(img, 70, 892, 620, 12, 98 / 100, GREEN, alpha=fade(u, 0.9))
    paste_text(img, "점수 22 → 98", 70, 914, 20, "semibold", DIM, alpha=fade(u, 0.9))
    paste_text(img, "파일은 안 고친다", 72, 984, 30, "bold", AMBER, alpha=fade(u, 1.05))
    paste_text(img, "달력·겹침·.ics로 보여 준다", 72, 1032, 26, "semibold", MUTED, alpha=fade(u, 1.15))
    footer()(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "한계", 72, 438, 25, "semibold", (128, 178, 210))
    paste_text(img, "못 하는 것도 적는다", 66, 474, 50, "black", FG)
    rows = ["cron을 돌려 보지 않음 — 시각만 계산",
            "서버 시간대·구현체를 모름",
            "실행 시간은 주석이 있을 때만"]
    for index, line in enumerate(rows):
        y = 590 + index * 88
        a = fade(u, 0.25 + index * 0.22)
        paste_text(img, "·", 72, y, 38, "black", RED, alpha=a)
        paste_text(img, line, 104, y + 4, 27, "bold", (216, 224, 234), alpha=a)
    paste_text(img, "DST는 건너뛰기로 — 구현체마다 다름", 72, 900, 24, "semibold", AMBER,
               alpha=fade(u, 1.0))
    footer()(img)
    return img


def scene_tools(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "cron-guard", 72, 448, 26, "semibold", (128, 178, 210))
    paste_text(img, "규칙 58종", 66, 488, 78, "black", FG, alpha=fade(u, 0.0))
    paste_text(img, "툴 14개 · 테스트 344", 66, 600, 42, "black", GREEN, alpha=fade(u, 0.3))
    paste_text(img, "열고 · 세고 · 견주고 · 내보낸다", 72, 690, 28, "semibold", MUTED,
               alpha=fade(u, 0.6))
    rounded(img, (66, 796, 800, 940), CARD, radius=22, width=2, alpha=int(235 * fade(u, 0.8)))
    paste_text(img, "open → check → next", 90, 820, 22, "semibold", (176, 196, 214),
               alpha=fade(u, 0.8))
    paste_text(img, "→ calendar → collision → ics", 90, 866, 22, "semibold", GREEN,
               alpha=fade(u, 0.9))
    footer()(img)
    return img


def scene_loop(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "2027년 · 0 4 1 * 1", 72, 442, 25, "semibold", (128, 178, 210))
    paste_text(img, "1일만 도는 게", 66, 482, 62, "black", FG)
    paste_text(img, "아닙니다", 66, 552, 82, "black", AMBER)
    paste_text(img, f"1년에 {MONTH_TOTAL}일", 72, 662, 64, "black", GREEN)
    paste_text(img, "‘매월 1일’과 ‘매주 월요일’은 OR", 72, 748, 24, "semibold", MUTED)
    compare_bars(img, 1.0)
    bar(img, 70, 1052, 440, 10, MONTH_TOTAL / 365, VIOLET, alpha=0.9)
    paste_text(img, f"365일 중 {MONTH_TOTAL}일 (17%)", 530, 1044, 21, "semibold", DIM)
    footer()(img)
    return img


SCENES = [
    (0.0, 1.6, scene_hook),
    (1.6, 5.6, scene_problem),
    (5.6, 9.6, scene_corpus),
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
    rnd = random.Random(20)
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
    paste_text(img, "캘린더에 넣기 전에,", 72, 438, 27, "semibold", (128, 178, 210))
    paste_text(img, "이 cron이", 66, 480, 70, "black", FG)
    paste_text(img, "언제 도는가", 66, 558, 70, "black", AMBER)
    paste_text(img, "‘매월 1일’은 매주 월요일도 돕니다", 72, 676, 26, "semibold", GREEN)
    rounded(img, (66, 766, 800, 966), CARD, radius=22, width=2)
    paste_text(img, "cron-guard — 규칙 58종", 90, 788, 24, "semibold", MUTED)
    paste_text(img, "1년 61일 vs 12일", 90, 828, 42, "black", (190, 230, 210))
    paste_text(img, "공개 149 워크플로 · 46%가 정각", 90, 894, 21, "semibold", (150, 180, 200))
    paste_text(img, "Day 20 · 공개 스킬 2개를 섞어 만든 검사 도구", 72, 1010, 24, "semibold", DIM)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day20.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day20-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day20-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/.tmp-day20/frames20")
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
