#!/usr/bin/env python3
"""Day 19 릴스 생성기 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                 # frames -> reels-day19.mp4 (오디오는 build_audio.py)
    python3 reels/build_reels.py --frame 1.0     # 한 프레임 미리보기
    python3 reels/build_reels.py --poster        # 커버 이미지만

0.0 ~ 1.6   훅     "지운 비밀 / 이미지에 남습니다" — 남은 흔적 0 → 100
1.6 ~ 5.4   문제   레이어는 지우는 게 아니라 덮는 것 (whiteout)
5.4 ~ 9.4   실측   공개 이미지 5개 · 레이어 28개 대조 · 지운 파일 1개 / 컨텍스트 53% 줄음
9.4 ~ 13.4  고치기 점수 0 → 98 · 막음 7 → 0 · 비밀 파일 2 → 0
13.4 ~ 16.4 한계   빌드 안 함 · 베이스 이미지 내용 모름 · 값 유효성 모름
16.4 ~ 18.2 도구   규칙 58종 · 툴 16개 · 테스트 386
18.2 ~ 20.5 루프   첫 화면과 같은 문장·같은 막대로 돌아간다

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
FONT_DIRS = [
    HERE / "fonts",
    HERE.parent.parent / "day-18-ci-guard" / "reels" / "fonts",
    HERE.parent.parent / "day-05-design-spec" / "reels" / "fonts",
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
        shade = int(11 + 16 * (1 - abs(t - 0.45) * 2))
        d.line((0, y, W, y), fill=(shade - 2, shade + 1, shade + 6))
    glow = Image.new("RGB", (W, H), (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((140, 540, 940, 1320), fill=(22, 28, 42))
    glow = glow.filter(ImageFilter.GaussianBlur(180))
    return Image.blend(img, Image.blend(img, glow, 0.55), 0.5)


BASE = gradient().convert("RGBA")
DARK = BASE.copy()


def dust(img, seed: int = 19) -> Image.Image:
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
    paste_text(img, "Day 19", 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "docker-guard · 규칙 58종 · 빌드 전에 재는 도구"):
    def draw(img) -> None:
        rounded(img, (66, 1144, 852, 1198), (17, 23, 31), radius=27, width=0, alpha=235)
        paste_text(img, text, 90, 1158, 22, "semibold", (112, 126, 142))
    return draw


def layers_card(img, box=(60, 812, 852, 1120), revealed: float = 1.0, red_emphasis: float = 1.0) -> None:
    """레이어 카드 두 장 — 아래(먼저 만든) 레이어의 .env 가 위 레이어를 지나도 남는다."""
    x0, y0, x1, _ = box
    rounded(img, (x0, y0, x1, y0 + 132), (52, 24, 26), radius=20, width=2,
            alpha=int(140 + 100 * red_emphasis))
    paste_text(img, "레이어 2 — rm -f .env", x0 + 22, y0 + 20, 25, "bold", (255, 176, 168))
    paste_text(img, "whiteout 1개 · 최종 화면에 없음", x0 + 22, y0 + 62, 22, "semibold", (222, 160, 152))
    d = ImageDraw.Draw(img)
    d.line((x0 + 22, y0 + 98, x0 + 470, y0 + 98), fill=(150, 70, 66, 200), width=3)
    paste_text(img, ".env", x0 + 500, y0 + 40, 26, "black", (150, 70, 66))

    y = y0 + 150
    rounded(img, (x0, y, x1, y + 150), (18, 30, 26), radius=20, width=2, alpha=245)
    paste_text(img, "레이어 1 — .env 를 만든다", x0 + 22, y + 18, 25, "bold", (170, 236, 206))
    chip_w = int(font(21, "bold").getlength("DATABASE_PASSWORD=…")) + 34
    rounded(img, (x0 + 22, y + 62, x0 + 22 + chip_w, y + 100), (14, 22, 18), radius=8, width=0,
            alpha=int(230 * revealed))
    paste_text(img, "DATABASE_PASSWORD=…", x0 + 36, y + 67, 21, "bold", (255, 130, 118),
               alpha=revealed)
    paste_text(img, ".env 55바이트 — 블롭에 그대로", x0 + 22, y + 112, 20, "semibold",
               (150, 172, 160), alpha=revealed)


# ------------------------------------------------------------------ 장면
def scene_hook(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "지운 비밀,", 72, 440, 30, "semibold", (128, 178, 210))
    paste_text(img, "이미지에 남습니다", 66, 482, 72, "black", FG)
    grow = ease_out(u / 0.9)
    pct = int(round(100 * grow))
    paste_text(img, f"레이어에 남은 흔적 {pct}%", 72, 600, 28, "semibold", MUTED)
    bar(img, 72, 644, 760, 22, grow, RED)
    paste_text(img, "docker save 한 번이면 꺼냅니다", 72, 682, 24, "semibold", DIM)
    layers_card(img, revealed=0.35 + 0.65 * grow, red_emphasis=grow)
    footer()(img)
    return img


def scene_problem(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "왜 남나", 72, 438, 25, "semibold", (128, 178, 210))
    paste_text(img, "지우는 게 아니라", 66, 476, 56, "black", FG, alpha=fade(u, 0.0))
    paste_text(img, "덮는 것입니다", 66, 540, 56, "black", AMBER, alpha=fade(u, 0.15))

    rows = [("레이어 1", ".env 를 만든다 — 블롭에 기록", (170, 236, 206)),
            ("레이어 2", "rm .env — whiteout 한 줄만 추가", AMBER),
            ("최종 화면", "없음. 그래도 레이어 1 은 그대로", RED)]
    for index, (name, detail, color) in enumerate(rows):
        y = 650 + index * 96
        a = fade(u, 0.35 + index * 0.2)
        rounded(img, (60, y, 852, y + 78), CARD, radius=18, width=2, alpha=int(230 * a))
        paste_text(img, name, 86, y + 20, 27, "extrabold", FG, alpha=a)
        paste_text(img, detail, 250, y + 22, 24, "semibold", color, alpha=a)
    a = fade(u, 1.05)
    paste_text(img, "이미지에서 파일을 지워도", 72, 980, 29, "semibold", BLUE, alpha=a)
    paste_text(img, "앞 레이어는 지워지지 않습니다", 72, 1022, 29, "semibold", BLUE, alpha=a)
    footer()(img)
    return img


def scene_corpus(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "공개 자료 실측", 72, 438, 25, "semibold", (128, 178, 210))
    paste_text(img, "이미지 5개를 풀었다", 66, 474, 56, "black", FG)
    a = fade(u, 0.15)
    paste_text(img, "alpine · nginx · node · postgres · python", 72, 552, 23, "semibold", MUTED, alpha=a)
    paste_text(img, "레이어 다이제스트", 72, 606, 28, "semibold", MUTED, alpha=fade(u, 0.3))
    paste_text(img, "28 / 28 일치", 66, 644, 54, "black", GREEN, alpha=fade(u, 0.4))
    paste_text(img, "지웠지만 레이어에 남은 파일", 72, 726, 27, "semibold", MUTED, alpha=fade(u, 0.55))
    paste_text(img, "1개 — 꺼낼 수 있음", 66, 762, 48, "black", AMBER, alpha=fade(u, 0.65))
    rounded(img, (60, 848, 852, 1004), CARD, radius=22, width=2, alpha=int(235 * fade(u, 0.8)))
    paste_text(img, "공개 폴더 36곳 · 24.8MB", 86, 872, 30, "black", (200, 226, 246),
               alpha=fade(u, 0.8))
    paste_text(img, "후보 .dockerignore → 11.6MB (53% 줄음)", 86, 918, 24, "semibold", MUTED,
               alpha=fade(u, 0.9))
    paste_text(img, "비밀 이름 파일 4 → 0", 86, 956, 24, "semibold", GREEN, alpha=fade(u, 1.0))
    footer()(img)
    return img


def scene_fix(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "고치면", 72, 438, 25, "semibold", (128, 178, 210))
    paste_text(img, "점수 0 → 98", 66, 476, 68, "black", GREEN, alpha=fade(u, 0.0))
    paste_text(img, "보류 → 통과", 66, 560, 50, "black", FG, alpha=fade(u, 0.25))
    rows = [("막음", "7 → 0"),
            ("비밀 파일", "2 → 0"),
            ("컨텍스트 파일", "7 → 4"),
            ("남은 규칙", "25 → 1 (다이제스트 안내)")]
    for index, (label, value) in enumerate(rows):
        y = 668 + index * 78
        a = fade(u, 0.5 + index * 0.16)
        paste_text(img, label, 72, y + 8, 27, "semibold", MUTED, alpha=a)
        paste_text(img, value, 320, y, 30, "bold", FG, alpha=a)
    paste_text(img, "USER·비밀은 사람이 · 플래그만 자동", 72, 1030, 25, "semibold", DIM,
               alpha=fade(u, 1.3))
    footer()(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "한계", 72, 438, 25, "semibold", (128, 178, 210))
    paste_text(img, "못 하는 것도 적는다", 66, 476, 56, "black", FG)
    rows = ["빌드하지 않음 — 파일만 읽음",
            "베이스 이미지 내용은 모름",
            "값이 진짜 유효한지 모름"]
    for index, line in enumerate(rows):
        y = 626 + index * 96
        a = fade(u, 0.25 + index * 0.25)
        paste_text(img, "·", 72, y, 40, "black", RED, alpha=a)
        paste_text(img, line, 104, y + 4, 30, "bold", (216, 224, 234), alpha=a)
    paste_text(img, "모르는 것을 통과로 바꾸지 않는다", 72, 980, 30, "black", AMBER,
               alpha=fade(u, 1.1))
    footer()(img)
    return img


def scene_tools(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "docker-guard", 72, 448, 26, "semibold", (128, 178, 210))
    paste_text(img, "규칙 58종", 66, 488, 78, "black", FG, alpha=fade(u, 0.0))
    paste_text(img, "툴 16개 · 테스트 386", 66, 600, 42, "black", GREEN, alpha=fade(u, 0.3))
    paste_text(img, "열고 · 재고 · 고치고 · 다시 잰다", 72, 690, 28, "semibold", MUTED,
               alpha=fade(u, 0.6))
    rounded(img, (60, 796, 852, 930), CARD, radius=22, width=2, alpha=int(235 * fade(u, 0.8)))
    paste_text(img, "check → context → secret → layer", 84, 822, 22, "semibold", (176, 196, 214),
               alpha=fade(u, 0.8))
    paste_text(img, "→ fix_plan → apply_fix → compare", 84, 868, 22, "semibold", GREEN,
               alpha=fade(u, 0.9))
    footer()(img)
    return img


def scene_loop(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "지운 비밀,", 72, 440, 30, "semibold", (128, 178, 210))
    paste_text(img, "이미지에 남습니다", 66, 482, 72, "black", FG)
    paste_text(img, "레이어에 남은 흔적 100%", 72, 600, 28, "semibold", MUTED)
    bar(img, 72, 644, 760, 22, 1.0, RED)
    paste_text(img, "docker save 한 번이면 꺼냅니다", 72, 682, 24, "semibold", DIM)
    layers_card(img, revealed=1.0, red_emphasis=1.0)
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
    rnd = random.Random(19)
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
    paste_text(img, "빌드하기 전에,", 72, 438, 27, "semibold", (128, 178, 210))
    paste_text(img, "이 이미지가", 66, 480, 70, "black", FG)
    paste_text(img, "무엇을 담는가", 66, 558, 70, "black", RED)
    paste_text(img, "지운 .env 도 레이어에 남습니다", 72, 692, 26, "semibold", AMBER)
    rounded(img, (60, 782, 852, 972), CARD, radius=22, width=2)
    paste_text(img, "docker-guard — 규칙 58종", 84, 804, 24, "semibold", MUTED)
    paste_text(img, "공개 이미지 5개 실측", 84, 844, 38, "black", (190, 230, 210))
    paste_text(img, "다이제스트 28/28 · 지운 파일 1", 84, 906, 22, "semibold", (150, 180, 200))
    paste_text(img, "Day 19 · 공개 스킬 2개를 섞어 만든 검사 도구", 72, 1010, 24, "semibold", DIM)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day19.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day19-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day19-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/.tmp-day19/frames19")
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
