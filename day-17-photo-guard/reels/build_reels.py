#!/usr/bin/env python3
"""Day 17 릴스 생성기 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                 # frames -> reels-day17.mp4 (오디오는 build_audio.py)
    python3 reels/build_reels.py --frame 1.0     # 한 프레임 미리보기
    python3 reels/build_reels.py --poster        # 커버 이미지만

0.0 ~ 1.6   훅     "사진만 보냈는데 / 집 위치가 같이 갔습니다" — 붙는 정보 0 → 38개
1.6 ~ 5.4   문제   EXIF 만 지우면 XMP 에 또 — 파일 하나에 사진 두 장(썸네일)
5.4 ~ 9.4   실측   공개 사진 130장 · 위경도 23 · 필드 4,245 → 0 · 픽셀 130/130
9.4 ~ 13.4  지우기 점수 0 → 100 · 막음 6 → 0 · 필드 44 → 0 · 픽셀 동일
13.4 ~ 16.4 한계   HEIC·MakerNote·올라간 사본 — 모르면 통과로 안 바꾼다
16.4 ~ 18.2 도구   규칙 48종 · 툴 12개 · 테스트 312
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


def dust(img, seed: int = 17) -> Image.Image:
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
    paste_text(img, "Day 17", 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "photo-guard · 규칙 48종 · 보내기 전에 재는 도구"):
    def draw(img) -> None:
        rounded(img, (66, 1144, 852, 1198), (17, 23, 31), radius=27, width=0, alpha=235)
        paste_text(img, text, 90, 1158, 22, "semibold", (112, 126, 142))
    return draw


TAGS = ["GPS 37.5, 126.8", "Canon EOS R6", "SN-0421-8877", "홍길동",
        "2024:11:21 14:02", "Adobe Lightroom", "썸네일 1,189B", "고도 42m", "방향 271°"]


def photo_card(img, box=(60, 800, 852, 1128), chips: int = 0, alpha: float = 1.0,
               label: str = "home-gps.jpg", badge: str = "JPEG · 900×1200") -> None:
    """사진 카드 — 사진 띠 아래에 '같이 가는 정보'가 칩으로 붙는다 (최대 5개)."""
    rounded(img, box, (24, 31, 41), radius=24, width=2, alpha=int(240 * alpha))
    x0, y0, x1 = box[0] + 18, box[1] + 18, box[2] - 18
    y1 = y0 + 104
    rounded(img, (x0, y0, x1, y1), (44, 58, 74), radius=12, width=0, alpha=int(255 * alpha))
    ph = img.crop((x0, y0, x1, y1)).convert("RGBA")
    d = ImageDraw.Draw(ph)
    d.ellipse((40, 22, 104, 86), fill=(126, 156, 186, 255))
    for i in range(3):
        d.polygon([(-30, ph.height), (140 + i * 110, 30), (380 + i * 70, ph.height)],
                  fill=(58 + i * 10, 78 + i * 10, 98 + i * 10, 255))
    img.alpha_composite(ph, (x0, y0))
    paste_text(img, label, x0 + 10, y1 - 34, 19, "semibold", (236, 242, 248), alpha=alpha)
    paste_text(img, badge, x1 - 176, y1 - 32, 16, "medium", (206, 218, 230), alpha=alpha)
    colors = [RED, AMBER, BLUE, RED, GREEN, AMBER, BLUE, RED, BLUE]
    for index, tag in enumerate(TAGS[:min(chips, 5)]):
        y = y1 + 14 + index * 38
        chip_w = int(font(21, "semibold").getlength(tag)) + 44
        rounded(img, (x0 + 6, y, x0 + 6 + chip_w, y + 32), (13, 18, 24),
                radius=9, width=0, alpha=int(220 * alpha))
        d = ImageDraw.Draw(img)
        d.ellipse((x0 + 16, y + 10, x0 + 28, y + 22), fill=colors[index % len(colors)] + (255,))
        paste_text(img, tag, x0 + 36, y + 3, 21, "semibold", (222, 230, 240), alpha=alpha)


# ------------------------------------------------------------------ 장면
def scene_hook(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "사진만 보냈는데", 72, 444, 30, "semibold", (128, 178, 210))
    paste_text(img, "집 위치가", 68, 488, 78, "black", FG)
    paste_text(img, "같이 갔습니다", 68, 578, 78, "black", RED)

    grow = ease_out(u / 0.9)
    count = int(round(38 * grow))
    paste_text(img, f"같이 가는 정보 {count}개", 72, 684, 28, "semibold", MUTED)
    bar(img, 72, 726, 760, 22, grow, RED)
    paste_text(img, "화면에는 안 보입니다", 72, 762, 24, "semibold", DIM)
    photo_card(img, chips=min(5, 1 + int(count / 9)), alpha=0.35 + 0.65 * grow)
    footer()(img)
    return img


def scene_problem(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "왜 남나", 72, 442, 25, "semibold", (128, 178, 210))
    paste_text(img, "EXIF 만 지우면", 68, 480, 62, "black", FG, alpha=fade(u, 0.0))
    paste_text(img, "XMP 에 또 있다", 68, 556, 62, "black", AMBER, alpha=fade(u, 0.15))

    rows = [("EXIF", "지웠다", GREEN), ("XMP", "좌표 그대로", RED), ("IPTC", "도시·이름", RED)]
    for index, (name, state, color) in enumerate(rows):
        y = 680 + index * 92
        a = fade(u, 0.35 + index * 0.2)
        rounded(img, (60, y, 852, y + 74), CARD, radius=18, width=2, alpha=int(230 * a))
        paste_text(img, name, 88, y + 18, 30, "extrabold", FG, alpha=a)
        paste_text(img, state, 620, y + 20, 26, "semibold", color, alpha=a)
    a = fade(u, 1.0)
    paste_text(img, "파일 하나에 사진 두 장", 72, 986, 28, "semibold", BLUE, alpha=a)
    paste_text(img, "썸네일이 자르기 전 장면을 보여 줍니다", 72, 1030, 24, "semibold", DIM, alpha=a)
    footer()(img)
    return img


def scene_corpus(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "공개 사진 실측", 72, 442, 25, "semibold", (128, 178, 210))
    paste_text(img, "130장을 재봤다", 68, 480, 66, "black", FG)
    a = fade(u, 0.15)
    paste_text(img, "위경도 23장 · 썸네일 82장", 72, 586, 30, "semibold", MUTED, alpha=a)
    paste_text(img, "필드 4,245개", 72, 640, 46, "black", FG, alpha=fade(u, 0.45))
    paste_text(img, "지운 뒤", 72, 720, 26, "semibold", MUTED, alpha=fade(u, 0.7))
    paste_text(img, "0개", 68, 756, 92, "black", GREEN, alpha=fade(u, 0.85))
    rounded(img, (60, 906, 852, 1046), CARD, radius=22, width=2, alpha=int(235 * fade(u, 1.0)))
    paste_text(img, "픽셀 동일 130/130", 86, 928, 34, "black", (190, 230, 210), alpha=fade(u, 1.05))
    paste_text(img, "사진은 그대로, 설명만 사라졌습니다", 86, 982, 24, "semibold", MUTED,
               alpha=fade(u, 1.2))
    footer()(img)
    return img


def scene_fix(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "지우면", 72, 442, 25, "semibold", (128, 178, 210))
    paste_text(img, "점수 0 → 100", 68, 480, 64, "black", GREEN, alpha=fade(u, 0.0))
    paste_text(img, "막음 6 → 0", 68, 560, 56, "black", FG, alpha=fade(u, 0.3))
    rows = [("메타데이터 필드", "44 → 0"), ("위경도", "있음 → 없음"),
            ("파일 크기", "26,782 → 37,716B"), ("픽셀", "동일(회전 보정)")]
    for index, (label, value) in enumerate(rows):
        y = 672 + index * 76
        a = fade(u, 0.55 + index * 0.18)
        paste_text(img, label, 72, y + 8, 28, "semibold", MUTED, alpha=a)
        paste_text(img, value, 560, y, 30, "bold", FG, alpha=a)
    paste_text(img, "새 파일에만 씁니다 · 원본은 그대로", 72, 1030, 26, "semibold", DIM,
               alpha=fade(u, 1.4))
    footer()(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "한계", 72, 442, 25, "semibold", (128, 178, 210))
    paste_text(img, "못 하는 것도 적는다", 68, 480, 60, "black", FG)
    rows = ["HEIC — 아이폰 기본 형식은 못 읽음",
            "MakerNote 안쪽 — 모른 채 지움",
            "올라간 사본 — 되돌릴 수 없음"]
    for index, line in enumerate(rows):
        y = 626 + index * 96
        a = fade(u, 0.25 + index * 0.25)
        paste_text(img, "·", 72, y, 40, "black", RED, alpha=a)
        paste_text(img, line, 104, y + 4, 32, "bold", (216, 224, 234), alpha=a)
    paste_text(img, "모르는 것을 통과로 바꾸지 않는다", 72, 980, 30, "black", AMBER,
               alpha=fade(u, 1.1))
    footer()(img)
    return img


def scene_tools(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "photo-guard", 72, 452, 26, "semibold", (128, 178, 210))
    paste_text(img, "규칙 48종", 68, 492, 82, "black", FG, alpha=fade(u, 0.0))
    paste_text(img, "툴 12개 · 테스트 312", 68, 606, 46, "black", GREEN, alpha=fade(u, 0.3))
    paste_text(img, "열고 · 재고 · 지우고 · 다시 잰다", 72, 700, 30, "semibold", MUTED,
               alpha=fade(u, 0.6))
    rounded(img, (60, 800, 852, 924), CARD, radius=22, width=2, alpha=int(235 * fade(u, 0.8)))
    paste_text(img, "check → where → strip_plan", 84, 826, 23, "semibold", (176, 196, 214),
               alpha=fade(u, 0.8))
    paste_text(img, "→ apply_strip → compare", 84, 868, 23, "semibold", GREEN, alpha=fade(u, 0.9))
    footer()(img)
    return img


def scene_loop(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "사진만 보냈는데", 72, 444, 30, "semibold", (128, 178, 210))
    paste_text(img, "집 위치가", 68, 488, 78, "black", FG)
    paste_text(img, "같이 갔습니다", 68, 578, 78, "black", RED)
    paste_text(img, "같이 가는 정보 38개", 72, 684, 28, "semibold", MUTED)
    bar(img, 72, 726, 760, 22, 1.0, RED)
    paste_text(img, "화면에는 안 보입니다", 72, 762, 24, "semibold", DIM)
    photo_card(img, chips=5, alpha=1.0)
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
    rnd = random.Random(17)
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
    paste_text(img, "사진 속", 68, 486, 82, "black", FG)
    paste_text(img, "위치", 68, 580, 82, "black", RED)
    paste_text(img, "EXIF 만 지우면 XMP 에 또 있습니다", 72, 700, 27, "semibold", AMBER)
    rounded(img, (60, 790, 852, 980), CARD, radius=22, width=2)
    paste_text(img, "photo-guard — 규칙 48종", 84, 812, 24, "semibold", MUTED)
    paste_text(img, "점수 0 → 100", 84, 852, 42, "black", (190, 230, 210))
    paste_text(img, "필드 44 → 0 · 픽셀 동일", 84, 916, 24, "semibold", (150, 180, 200))
    paste_text(img, "Day 17 · MCP 2개를 섞어 만든 검사 도구", 72, 1010, 24, "semibold", DIM)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day17.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day17-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    parser.add_argument("--start-frame", type=int, default=None)
    parser.add_argument("--end-frame", type=int, default=None)
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day17-poster.png"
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
    build_poster().save(base / "reels-day17-poster.png")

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
