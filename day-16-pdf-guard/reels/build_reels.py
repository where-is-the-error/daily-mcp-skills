#!/usr/bin/env python3
"""Day 16 릴스 생성기 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                 # frames -> reels-day16.mp4 (오디오는 build_audio.py)
    python3 reels/build_reels.py --frame 1.0     # 한 프레임 미리보기
    python3 reels/build_reels.py --poster        # 커버 이미지만

0.0 ~ 1.6   훅     "가렸는데 다 보인다" — 검은 칸 아래 번호 + 가려진 글자 0→49자 막대
1.6 ~ 5.4   문제   가린 것과 지운 것은 다르다 — 검은 도형 15 · 주석 18 · 흰 글자 16
5.4 ~ 9.4   실측   공개 PDF 234쪽 · 후보 165곳 → 안 보이는 것 0곳
9.4 ~ 13.4  지우기 가린 칸 5 → 0 · 점수 0 → 76 · 잃은 글자 0
13.4 ~ 16.4 한계   OCR 없음 · 번호 진위 없음 · 꺼진 레이어는 사람이
16.4 ~ 18.2 도구   규칙 41종 · 툴 12개 · 테스트 258
18.2 ~ 20.5 루프   첫 화면과 같은 문장·같은 막대로 돌아간다

Safe Zone: 상단 20%(y 0~384), 하단 35%(y 1250~1920), 우측 버튼(x 860~1080, y 900~1920)
에는 문구를 두지 않는다. 모든 문구는 y 390~1220, y>900 이면 x+폭<=860.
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
DUR = 20.5

INK = (7, 9, 13)
FG = (238, 242, 248)
MUTED = (148, 158, 174)
DIM = (96, 106, 122)
GREEN = (62, 220, 151)
RED = (255, 92, 78)
AMBER = (255, 191, 92)
BLUE = (104, 168, 255)
CARD = (18, 24, 33)
EDGE = (44, 56, 72)
PAPER = (236, 233, 226)
PAPER_INK = (28, 30, 34)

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

SAFE_TOP, SAFE_BOTTOM, SAFE_RIGHT_X = 390, 1220, 860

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


def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def ease_out(t: float) -> float:
    return 1 - (1 - clamp(t)) ** 3


def fade(t: float, start: float, dur: float = 0.26) -> float:
    return ease_out((t - start) / dur)


def guard(x: float, y: float, size: int, width: float) -> None:
    """Safe Zone 을 넘는 문구는 그리지 않고 멈춘다 — 렌더가 조용히 규칙을 어기지 않게."""
    if y < SAFE_TOP or y + size > SAFE_BOTTOM:
        raise ValueError(f"Safe Zone 밖: y={y} size={size}")
    if y > 900 and x + width > SAFE_RIGHT_X:
        raise ValueError(f"우측 버튼 영역 침범: x={x} + {width}")


# ------------------------------------------------------------------ 그리기
def text_layer(s: str, size: int, weight: str, fill, spacing: float = 0.0) -> Image.Image:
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
    return img.crop(bbox) if bbox else img


def paste_text(img, s, x, y, size, weight="semibold", fill=MUTED, alpha=1.0):
    layer = text_layer(s, size, weight, fill)
    guard(x, y, size, layer.width)
    if alpha < 1.0:
        layer.putalpha(layer.getchannel("A").point(lambda value: int(value * alpha)))
    img.alpha_composite(layer, (int(x), int(y)))
    return layer.width


def rounded(img, box, fill, radius=26, width=2, alpha=255):
    layer = Image.new("RGBA", (box[2] - box[0], box[3] - box[1]), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle((0, 0, layer.width - 1, layer.height - 1), radius=radius,
                        fill=tuple(fill) + (alpha,), outline=tuple(EDGE) + (alpha,), width=width)
    img.alpha_composite(layer, (box[0], box[1]))


def bar(img, x, y, width, height, pct, color, alpha=1.0):
    rounded(img, (x, y, x + width, y + height), (28, 36, 47), radius=height // 2, width=0,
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
        shade = int(11 + 16 * (1 - abs(t - 0.45) * 2))
        d.line((0, y, W, y), fill=(shade - 2, shade + 1, shade + 6))
    glow = Image.new("RGB", (W, H), (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((120, 520, 960, 1360), fill=(20, 34, 42))
    glow = glow.filter(ImageFilter.GaussianBlur(180))
    return Image.blend(img, Image.blend(img, glow, 0.55), 0.5)


BASE = gradient().convert("RGBA")
DARK = BASE.copy()


def dust(img, seed: int = 16) -> Image.Image:
    import random
    rnd = random.Random(seed)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(90):
        x, y = rnd.randrange(0, W), rnd.randrange(0, H)
        r = rnd.choice((1, 1, 2))
        a = rnd.randrange(8, 26)
        d.ellipse((x, y, x + r, y + r), fill=(210, 230, 240, a))
    return Image.alpha_composite(img, layer)


def brand(img, right: str = "20.5s") -> None:
    w = paste_text(img, "1일 1스킬", 72, 398, 26, "extrabold", GREEN)
    paste_text(img, "Day 16", 72 + w + 14, 400, 24, "semibold", DIM)


def footer(img, text: str = "pdf-guard · 규칙 41종 · 보내기 전에 재는 도구") -> None:
    rounded(img, (66, 1144, 852, 1198), (17, 23, 31), radius=27, width=0, alpha=235)
    paste_text(img, text, 90, 1158, 22, "semibold", (112, 126, 142))


def document(img, box=(60, 696, 852, 906), label: str = "주민등록번호", value: str = "900101-1234567",
             cover: float = 1.0, note: str | None = None, reveal: str | None = None,
             reveal_alpha: float = 1.0) -> None:
    rounded(img, box, PAPER, radius=20, width=0)
    paste_text(img, label, box[0] + 26, box[1] + 30, 26, "semibold", (120, 116, 108))
    paste_text(img, value, box[0] + 26, box[1] + 74, 40, "black", PAPER_INK)
    if cover > 0:
        value_width = int(font(40, "black").getlength(value))
        x0 = box[0] + 18
        x1 = x0 + int((value_width + 18) * clamp(cover))
        d = ImageDraw.Draw(img)
        d.rectangle((x0, box[1] + 66, x1, box[1] + 126), fill=(5, 7, 10, 255))
    if reveal:
        paste_text(img, reveal, box[0] + 26, box[1] + 138, 24, "bold", (166, 44, 34),
                   alpha=reveal_alpha)
    elif note:
        paste_text(img, note, box[0] + 26, box[3] - 50, 22, "semibold", (142, 136, 126))


# ------------------------------------------------------------------ 장면
def scene_hook(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "보내기 전에", 72, 442, 26, "semibold", (128, 178, 210))
    paste_text(img, "가렸는데", 68, 482, 82, "black", FG)
    paste_text(img, "다 보인다", 68, 578, 82, "black", RED)

    grow = ease_out(u / 0.9)
    document(img, cover=0.35 + 0.65 * grow,
             reveal="복사하면 → 900101-1234567", reveal_alpha=fade(u, 0.85))
    paste_text(img, "검은 칸을 얹어도 글자는 남는다", 72, 932, 27, "semibold", AMBER)

    count = int(round(49 * grow))
    paste_text(img, f"가려진 글자 {count}자", 72, 1002, 26, "semibold", MUTED)
    bar(img, 72, 1044, 760, 22, grow, RED)
    paste_text(img, "렌더는 평평한데 파일은 그대로", 72, 1086, 24, "semibold", DIM)
    footer(img)
    return img


def scene_problem(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "왜 안 걸리나", 72, 442, 25, "semibold", (128, 178, 210))
    a = fade(u, 0.0)
    paste_text(img, "가린 것과", 68, 480, 68, "black", FG, alpha=a)
    paste_text(img, "지운 것은 다르다", 68, 562, 68, "black", AMBER, alpha=a)

    rounded(img, (60, 670, 852, 986), CARD, radius=24, width=2, alpha=int(235 * fade(u, 0.2)))
    rows = [("①", "검은 도형 아래", "15자"), ("②", "주석 아래", "18자"), ("③", "흰 글자", "16자")]
    for index, (mark, label, count) in enumerate(rows):
        y = 700 + index * 92
        b = fade(u, 0.35 + index * 0.22)
        paste_text(img, mark, 90, y, 34, "black", BLUE, alpha=b)
        paste_text(img, label, 140, y + 4, 36, "bold", FG, alpha=b)
        paste_text(img, count, 640, y + 8, 30, "black", RED, alpha=b)

    paste_text(img, "177자 중 49자가 숨은 글자", 72, 1010, 28, "semibold", MUTED, alpha=fade(u, 1.1))
    paste_text(img, "지운 것만 사라진다", 72, 1062, 26, "semibold", DIM, alpha=fade(u, 1.3))
    footer(img)
    return img


def scene_corpus(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "공개 PDF 실측", 72, 442, 25, "semibold", (128, 178, 210))
    paste_text(img, "234쪽을 재봤다", 68, 480, 68, "black", FG)

    a = fade(u, 0.15)
    paste_text(img, "7개 파일", 72, 596, 28, "semibold", MUTED, alpha=a)
    paste_text(img, "덮인 후보 165곳", 72, 640, 46, "black", FG, alpha=a)
    paste_text(img, "실제로 안 보이는 것", 72, 726, 28, "semibold", MUTED, alpha=fade(u, 0.5))
    paste_text(img, "0곳", 68, 766, 92, "black", GREEN, alpha=fade(u, 0.7))

    rounded(img, (60, 906, 852, 1046), CARD, radius=22, width=2, alpha=int(235 * fade(u, 1.0)))
    paste_text(img, "후보를 그대로 지웠다면", 86, 926, 26, "semibold", MUTED, alpha=fade(u, 1.0))
    paste_text(img, "논문 그림 글자 710자가 사라졌다", 86, 972, 30, "black", AMBER,
               alpha=fade(u, 1.15))
    footer(img)
    return img


def scene_fix(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "지우면", 72, 442, 25, "semibold", (128, 178, 210))
    paste_text(img, "가린 칸 5곳 → 0곳", 68, 480, 62, "black", FG, alpha=fade(u, 0.0))
    paste_text(img, "점수 0 → 76", 68, 566, 58, "black", GREEN, alpha=fade(u, 0.35))

    rows = [("지운 자리", "5곳"), ("잃은 글자", "0자"), ("버린 첨부", "1개"), ("남은 막음", "0")]
    for index, (label, count) in enumerate(rows):
        y = 690 + index * 78
        a = fade(u, 0.6 + index * 0.2)
        paste_text(img, label, 72, y + 8, 30, "semibold", MUTED, alpha=a)
        paste_text(img, count, 660, y, 40, "black", FG, alpha=a)
    paste_text(img, "같은 규칙으로 다시 재서 확인한다", 72, 1042, 26, "semibold", DIM,
               alpha=fade(u, 1.5))
    footer(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "한계", 72, 442, 25, "semibold", (128, 178, 210))
    paste_text(img, "못 하는 것도 적는다", 68, 480, 64, "black", FG)
    rows = [
        "스캔 이미지 안 글자 — OCR 없음",
        "번호가 진짜인지 — 모양만 봄",
        "꺼진 레이어 — 사람이 확인",
    ]
    for index, line in enumerate(rows):
        y = 620 + index * 96
        a = fade(u, 0.25 + index * 0.25)
        paste_text(img, "·", 72, y, 40, "black", RED, alpha=a)
        paste_text(img, line, 104, y + 4, 34, "bold", (216, 224, 234), alpha=a)
    paste_text(img, "모르는 것을 통과로 바꾸지 않는다", 72, 980, 30, "black", AMBER,
               alpha=fade(u, 1.1))
    footer(img)
    return img


def scene_tools(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "pdf-guard", 72, 452, 26, "semibold", (128, 178, 210))
    paste_text(img, "규칙 41종", 68, 492, 84, "black", FG, alpha=fade(u, 0.0))
    paste_text(img, "툴 12개 · 테스트 258", 68, 610, 48, "black", GREEN, alpha=fade(u, 0.3))
    paste_text(img, "열고 · 재고 · 지우고 · 다시 잰다", 72, 710, 30, "semibold", MUTED,
               alpha=fade(u, 0.6))
    rounded(img, (60, 800, 852, 924), CARD, radius=22, width=2, alpha=int(235 * fade(u, 0.8)))
    paste_text(img, "open_pdf → check_pdf → redact_plan → apply_redact", 84, 826, 23,
               "semibold", (176, 196, 214), alpha=fade(u, 0.8))
    paste_text(img, "→ compare_pdfs", 84, 868, 23, "semibold", GREEN, alpha=fade(u, 0.9))
    footer(img)
    return img


def scene_loop(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "보내기 전에", 72, 442, 26, "semibold", (128, 178, 210))
    paste_text(img, "가렸는데", 68, 482, 82, "black", FG)
    paste_text(img, "다 보인다", 68, 578, 82, "black", RED)
    document(img, cover=1.0, reveal="복사하면 → 900101-1234567")
    paste_text(img, "검은 칸을 얹어도 글자는 남는다", 72, 932, 27, "semibold", AMBER)
    paste_text(img, "가려진 글자 49자", 72, 1002, 26, "semibold", MUTED)
    bar(img, 72, 1044, 760, 22, 1.0, RED)
    paste_text(img, "렌더는 평평한데 파일은 그대로", 72, 1086, 24, "semibold", DIM)
    footer(img)
    return img


SCENES = [
    (0.0, 1.6, scene_hook),
    (1.6, 5.4, scene_problem),
    (5.4, 9.4, scene_corpus),
    (9.4, 13.4, scene_fix),
    (13.4, 16.4, scene_limits),
    (16.4, 18.2, scene_tools),
    (18.2, DUR, scene_loop),
]


def scene_at(t: float) -> Image.Image:
    for start, end, builder in SCENES:
        if start <= t < end:
            return builder(t - start)
    return SCENES[-1][2](t - SCENES[-1][0])


def grain(frame: Image.Image) -> Image.Image:
    import random
    rnd = random.Random(int(16))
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
    paste_text(img, "보내기 전에,", 72, 442, 27, "semibold", (128, 178, 210))
    paste_text(img, "가린 글자", 68, 486, 82, "black", FG)
    paste_text(img, "그대로", 68, 580, 82, "black", RED)
    paste_text(img, "검은 칸은 가린 것이지 지운 것이 아니다", 72, 700, 28, "semibold", AMBER)
    rounded(img, (60, 790, 852, 980), CARD, radius=22, width=2)
    paste_text(img, "pdf-guard — 규칙 41종", 84, 812, 24, "semibold", MUTED)
    paste_text(img, "가린 칸 5 → 0", 84, 852, 40, "black", (190, 230, 210))
    paste_text(img, "점수 0 → 76 · 잃은 글자 0", 84, 916, 24, "semibold", (150, 180, 200))
    paste_text(img, "Day 16 · MCP 2개를 섞어 만든 검사 도구", 72, 1010, 24, "semibold", DIM)
    return img.convert("RGB")


def find_ffmpeg() -> str:
    for candidate in ("ffmpeg", str(Path.home() / ".local/bin/ffmpeg"),
                      "/workspace/.local/bin/ffmpeg-static"):
        found = shutil.which(candidate) if "/" not in candidate else candidate
        if found and Path(found).exists():
            return found
    raise SystemExit("ffmpeg을 찾을 수 없습니다.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--frame", type=float, default=None)
    parser.add_argument("--poster", action="store_true")
    parser.add_argument("--out", default=str(HERE.parent / "reels-day16.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day16-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    parser.add_argument("--start-frame", type=int, default=None)
    parser.add_argument("--end-frame", type=int, default=None)
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day16-poster.png"
        build_poster().save(path)
        print(path)
        return 0

    if args.frame is not None:
        out_dir = HERE / "previews"
        out_dir.mkdir(exist_ok=True)
        path = out_dir / f"preview_{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames_dir = HERE / "frames"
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
        print(f"frames {start}..{end - 1} / {total}")
        return 0
    build_poster().save(base / "reels-day16-poster.png")

    ffmpeg = find_ffmpeg()
    audio = Path(args.audio)
    cmd = [ffmpeg, "-y", "-loglevel", "error",
           "-framerate", str(FPS), "-i", str(frames_dir / "f_%04d.jpg")]
    if audio.exists():
        cmd += ["-i", str(audio)]
    cmd += ["-vf", "scale=in_range=full:out_range=tv,format=yuv420p",
            "-threads", "1", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
            "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.1", "-movflags", "+faststart"]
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
