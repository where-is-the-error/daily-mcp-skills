#!/usr/bin/env python3
"""Day 18 릴스 생성기 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                 # frames -> reels-day18.mp4 (오디오는 build_audio.py)
    python3 reels/build_reels.py --frame 1.0     # 한 프레임 미리보기
    python3 reels/build_reels.py --poster        # 커버 이미지만

0.0 ~ 1.6   훅     "PR 제목 하나로 / 워크플로가 뚫립니다" — 남의 값이 셸로 0 → 155곳
1.6 ~ 5.4   문제   따옴표는 막지 못한다 · 태그는 옮겨진다 · 권한은 저장소 기본값
5.4 ~ 9.4   실측   공개 111개 · 액션 1,351 중 SHA 고정 1,150(85.1%) · 남의 값 155곳
9.4 ~ 13.4  고치기 점수 0 → 100 · 권한 있음 · SHA 고정 · 제목은 env 로
13.4 ~ 16.4 한계   실행 안 함 · 액션 안쪽 안 읽음 · 태그→SHA 확인은 사람이
16.4 ~ 18.2 도구   규칙 62종 · 툴 13개 · 테스트 462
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

HERE = Path(__file__).resolve().parent
FONT_CANDIDATES = [
    HERE / "fonts",
    HERE.parent.parent / "day-05-design-spec" / "reels" / "fonts",
    HERE.parent.parent / "day-17-photo-guard" / "reels" / "fonts",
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
    gd.ellipse((140, 540, 940, 1320), fill=(20, 30, 44))
    glow = glow.filter(ImageFilter.GaussianBlur(180))
    return Image.blend(img, Image.blend(img, glow, 0.55), 0.5)


BASE = gradient().convert("RGBA")
DARK = BASE.copy()


def dust(img, seed: int = 18) -> Image.Image:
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
    paste_text(img, "Day 18", 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "ci-guard · 규칙 62종 · 올리기 전에 재는 도구"):
    def draw(img) -> None:
        rounded(img, (66, 1144, 852, 1198), (17, 23, 31), radius=27, width=0, alpha=235)
        paste_text(img, text, 90, 1158, 22, "semibold", (112, 126, 142))
    return draw


TAGS = ["pull_request_target", "permissions 없음", "@v4 태그", "시크릿 3곳", "GITHUB_ENV"]


def wf_card(img, box=(60, 800, 852, 1128), chips: int = 0, alpha: float = 1.0) -> None:
    """워크플로 카드 — YAML 줄 사이에 남의 값이 박힌 줄 하나가 붉게 보인다."""
    rounded(img, box, (24, 31, 41), radius=24, width=2, alpha=int(240 * alpha))
    x0, y0, x1 = box[0] + 18, box[1] + 18, box[2] - 18
    head_h = 62
    rounded(img, (x0, y0, x1, y0 + head_h), (34, 44, 58), radius=12, width=0, alpha=int(255 * alpha))
    paste_text(img, "ci.yml", x0 + 14, y0 + 16, 22, "bold", (232, 240, 248), alpha=alpha)
    paste_text(img, "pull_request_target", x1 - 250, y0 + 18, 19, "semibold", AMBER, alpha=alpha)
    body_y = y0 + head_h + 16
    widths = [420, 360, 520, 300, 470, 340]
    for index, width in enumerate(widths[:4]):
        y = body_y + index * 26
        if index == 3:
            rounded(img, (x0 + 4, y - 4, x0 + 4 + 600, y + 22), (58, 22, 24), radius=6, width=0,
                    alpha=int(200 * alpha))
            paste_text(img, 'run: echo "${{ …title }}"', x0 + 14, y - 2, 19, "semibold", (255, 168, 158),
                       alpha=alpha)
            continue
        rounded(img, (x0 + 10, y, x0 + 10 + width, y + 10), (58, 70, 86), radius=5, width=0,
                alpha=int(230 * alpha))
    chip_y = body_y + 4 * 26 + 16
    colors = [RED, AMBER, AMBER, RED, BLUE]
    for index, tag in enumerate(TAGS[:min(chips, 4)]):
        column, row = index % 2, index // 2
        y = chip_y + row * 38
        x = x0 + 6 + column * 330
        chip_w = int(font(19, "semibold").getlength(tag)) + 40
        rounded(img, (x, y, x + chip_w, y + 32), (13, 18, 24), radius=8, width=0,
                alpha=int(225 * alpha))
        d = ImageDraw.Draw(img)
        d.ellipse((x + 10, y + 11, x + 20, y + 21), fill=colors[index % len(colors)] + (255,))
        paste_text(img, tag, x + 28, y + 4, 19, "semibold", (222, 230, 240), alpha=alpha)


# ------------------------------------------------------------------ 장면
def scene_hook(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "PR 제목 하나로", 72, 444, 30, "semibold", (128, 178, 210))
    paste_text(img, "워크플로가", 68, 486, 76, "black", FG)
    paste_text(img, "뚫립니다", 68, 574, 76, "black", RED)

    grow = ease_out(u / 0.9)
    count = int(round(155 * grow))
    paste_text(img, f"남의 값이 셸로 {count}곳", 72, 682, 28, "semibold", MUTED)
    bar(img, 72, 724, 760, 22, grow, RED)
    paste_text(img, "화면에는 초록 불", 72, 760, 24, "semibold", DIM)
    wf_card(img, chips=min(4, 1 + int(count / 45)), alpha=0.35 + 0.65 * grow)
    footer()(img)
    return img


def scene_problem(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "왜 뚫리나", 72, 440, 25, "semibold", (128, 178, 210))
    paste_text(img, "표현식은 셸보다", 68, 478, 58, "black", FG, alpha=fade(u, 0.0))
    paste_text(img, "먼저 글자가 됩니다", 68, 546, 58, "black", AMBER, alpha=fade(u, 0.15))

    rows = [("제목에 $(명령)", "그대로 실행", RED),
            ("큰따옴표", "막지 못함", AMBER),
            ("@v4 태그", "옮겨질 수 있음", AMBER)]
    for index, (name, state, color) in enumerate(rows):
        y = 660 + index * 92
        a = fade(u, 0.35 + index * 0.2)
        rounded(img, (60, y, 852, y + 74), CARD, radius=18, width=2, alpha=int(230 * a))
        paste_text(img, name, 88, y + 18, 29, "extrabold", FG, alpha=a)
        paste_text(img, state, 566, y + 20, 26, "semibold", color, alpha=a)
    a = fade(u, 1.0)
    paste_text(img, "워크플로는 내 토큰으로", 72, 966, 30, "semibold", BLUE, alpha=a)
    paste_text(img, "남의 코드를 돌립니다", 72, 1010, 30, "semibold", BLUE, alpha=a)
    footer()(img)
    return img


def scene_corpus(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "공개 워크플로 실측", 72, 440, 25, "semibold", (128, 178, 210))
    paste_text(img, "111개를 재봤다", 68, 478, 64, "black", FG)
    a = fade(u, 0.15)
    paste_text(img, "액션 1,351개 · 잡 426개", 72, 578, 29, "semibold", MUTED, alpha=a)
    paste_text(img, "SHA 로 고정", 72, 630, 30, "semibold", MUTED, alpha=fade(u, 0.35))
    paste_text(img, "1,150개 (85.1%)", 68, 668, 56, "black", GREEN, alpha=fade(u, 0.45))
    paste_text(img, "남의 값이 셸로", 72, 756, 28, "semibold", MUTED, alpha=fade(u, 0.7))
    paste_text(img, "155곳", 68, 792, 84, "black", RED, alpha=fade(u, 0.8))
    rounded(img, (60, 930, 852, 1046), CARD, radius=22, width=2, alpha=int(235 * fade(u, 1.0)))
    paste_text(img, "통과 32 · 주의 74 · 보류 5", 86, 954, 32, "black", (190, 230, 210),
               alpha=fade(u, 1.05))
    paste_text(img, "잘 도는 워크플로가 안전한 것은 아닙니다", 86, 1002, 22, "semibold", MUTED,
               alpha=fade(u, 1.2))
    footer()(img)
    return img


def scene_fix(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "고치면", 72, 440, 25, "semibold", (128, 178, 210))
    paste_text(img, "점수 49 → 100", 68, 478, 64, "black", GREEN, alpha=fade(u, 0.0))
    paste_text(img, "보류 → 통과", 68, 558, 52, "black", FG, alpha=fade(u, 0.3))
    rows = [("권한", "없음 → contents: read"),
            ("액션", "@v4 → 40자리 SHA"),
            ("제목", "셸 → env 변수"),
            ("체크아웃", "persist-credentials: false")]
    for index, (label, value) in enumerate(rows):
        y = 668 + index * 74
        a = fade(u, 0.55 + index * 0.18)
        paste_text(img, label, 72, y + 8, 27, "semibold", MUTED, alpha=a)
        paste_text(img, value, 300, y, 29, "bold", FG, alpha=a)
    paste_text(img, "자동은 권한 둘만 · SHA 는 사람이 확인", 72, 1024, 26, "semibold", DIM,
               alpha=fade(u, 1.4))
    footer()(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "한계", 72, 440, 25, "semibold", (128, 178, 210))
    paste_text(img, "못 하는 것도 적는다", 68, 478, 58, "black", FG)
    rows = ["실행하지 않음 — 정적으로만 셈",
            "액션 안쪽 코드는 안 읽음",
            "태그→SHA 확인은 사람이 (gh api)"]
    for index, line in enumerate(rows):
        y = 626 + index * 96
        a = fade(u, 0.25 + index * 0.25)
        paste_text(img, "·", 72, y, 40, "black", RED, alpha=a)
        paste_text(img, line, 104, y + 4, 31, "bold", (216, 224, 234), alpha=a)
    paste_text(img, "모르는 것을 통과로 바꾸지 않는다", 72, 980, 30, "black", AMBER,
               alpha=fade(u, 1.1))
    footer()(img)
    return img


def scene_tools(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "ci-guard", 72, 450, 26, "semibold", (128, 178, 210))
    paste_text(img, "규칙 62종", 68, 490, 80, "black", FG, alpha=fade(u, 0.0))
    paste_text(img, "툴 13개 · 테스트 462", 68, 604, 44, "black", GREEN, alpha=fade(u, 0.3))
    paste_text(img, "열고 · 재고 · 고치고 · 다시 잰다", 72, 696, 29, "semibold", MUTED,
               alpha=fade(u, 0.6))
    rounded(img, (60, 800, 852, 924), CARD, radius=22, width=2, alpha=int(235 * fade(u, 0.8)))
    paste_text(img, "check → jobs → inject → secret", 84, 826, 22, "semibold", (176, 196, 214),
               alpha=fade(u, 0.8))
    paste_text(img, "→ fix_plan → apply_fix → compare", 84, 868, 22, "semibold", GREEN,
               alpha=fade(u, 0.9))
    footer()(img)
    return img


def scene_loop(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "PR 제목 하나로", 72, 444, 30, "semibold", (128, 178, 210))
    paste_text(img, "워크플로가", 68, 486, 76, "black", FG)
    paste_text(img, "뚫립니다", 68, 574, 76, "black", RED)
    paste_text(img, "남의 값이 셸로 155곳", 72, 682, 28, "semibold", MUTED)
    bar(img, 72, 724, 760, 22, 1.0, RED)
    paste_text(img, "화면에는 초록 불", 72, 760, 24, "semibold", DIM)
    wf_card(img, chips=4, alpha=1.0)
    footer()(img)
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
    rnd = random.Random(18)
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
    paste_text(img, "올리기 전에,", 72, 442, 27, "semibold", (128, 178, 210))
    paste_text(img, "이 워크플로가", 68, 486, 72, "black", FG)
    paste_text(img, "무엇을 할 수 있나", 68, 566, 72, "black", RED)
    paste_text(img, "PR 제목 하나로 셸이 열립니다", 72, 700, 27, "semibold", AMBER)
    rounded(img, (60, 790, 852, 980), CARD, radius=22, width=2)
    paste_text(img, "ci-guard — 규칙 62종", 84, 812, 24, "semibold", MUTED)
    paste_text(img, "공개 111개 실측", 84, 852, 40, "black", (190, 230, 210))
    paste_text(img, "SHA 고정 85.1% · 남의 값 155곳", 84, 916, 22, "semibold", (150, 180, 200))
    paste_text(img, "Day 18 · 공개 스킬 2개를 섞어 만든 검사 도구", 72, 1010, 24, "semibold", DIM)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day18.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day18-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day18-poster.png"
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
    if frames_dir.exists():
        shutil.rmtree(frames_dir)
    frames_dir.mkdir(parents=True)
    total = int(round(DUR * FPS))
    for index in range(total):
        render(index / FPS).save(frames_dir / f"f_{index:04d}.jpg", quality=95)
    build_poster().save(base / "reels-day18-poster.png")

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
