#!/usr/bin/env python3
"""Day 23 릴스 생성기 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                 # frames -> reels-day23.mp4 (오디오는 build_audio.py)
    python3 reels/build_reels.py --frame 1.0     # 한 프레임 미리보기
    python3 reels/build_reels.py --poster        # 커버 이미지

0.0 ~ 1.6   훅     "사이트맵에 넣으면 색인? 아니다, 허락이 먼저" + 0 → 100 카운터
1.6 ~ 5.6   원리   발견 · 색인 · 이해 세 층 — /guestbook 은 사이트맵에 있고 robots 가 막는다
5.6 ~ 9.6   실측   robots 140/140 protego · urllib 107/140 · 사이트맵 5/5 · 2,605 URL
9.6 ~ 13.6  고치기 0 → 100 · 차단 7 → 0 · 규칙 32 해결
13.6 ~ 16.4 한계   로컬 사본 · 한 페이지 안의 @id · 표에 없는 타입 · 순위는 모른다
16.4 ~ 18.2 도구   규칙 73 · 툴 15 · 테스트 363
18.2 ~ 20.5 루프   첫 화면과 완전히 같은 문장·카운터로 돌아간다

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
FONT_DIRS = [HERE / "fonts", HERE.parent.parent / "day-22-nginx-guard" / "reels" / "fonts"]
WEIGHTS = {
    "black": "Pretendard-Black.otf",
    "extrabold": "Pretendard-ExtraBold.otf",
    "bold": "Pretendard-Bold.otf",
    "semibold": "Pretendard-SemiBold.otf",
    "medium": "Pretendard-Medium.otf",
}

SAFE_TOP, SAFE_BOTTOM, SAFE_RIGHT_X = 390, 1220, 860

# 실측값 (tools/measure.py, pytest)
ROBOTS_FILES, COMPARISONS = 10, 140
URLLIB_AGREE, PROTEGO_AGREE = 107, 140
SITEMAPS, SITEMAP_MATCH, SITEMAP_URLS = 6, 5, 2605
PAGES, ENTITIES, ENTITY_PROBLEMS = 4, 18, 3
VOCAB_TYPES, VOCAB_PROPS = 932, 1538
RULES, TOOLS, TESTS = 73, 15, 363
BEFORE_SCORE, AFTER_SCORE = 0, 100
BEFORE_BLOCKS, RESOLVED = 7, 32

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
    gd.ellipse((80, 540, 980, 1360), fill=(14, 30, 34))
    glow = glow.filter(ImageFilter.GaussianBlur(190))
    return Image.blend(img, Image.blend(img, glow, 0.6), 0.5)


BASE = gradient().convert("RGBA")
DARK = BASE.copy()


def dust(img, seed: int = 23) -> Image.Image:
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
    paste_text(img, "Day 23", 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "index-guard · 규칙 73 → 검색이 이 글을 아는지"):
    def draw(img) -> None:
        rounded(img, (66, 1144, 852, 1198), (17, 23, 31), radius=27, width=0, alpha=235)
        paste_text(img, text, 90, 1158, 22, "semibold", (112, 126, 142))
    return draw


def scene_hook(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, f"실측 robots {PROTEGO_AGREE}/{COMPARISONS} · 사이트맵 {SITEMAP_URLS:,} URL",
               72, 442, 25, "semibold", (128, 178, 210))
    paste_text(img, "사이트맵에 넣으면", 66, 478, 54, "black", FG)
    paste_text(img, "색인된다?", 66, 540, 54, "black", FG)
    paste_text(img, "아니다, 허락이 먼저", 66, 604, 48, "black", AMBER)
    grow = ease_out(u / 0.8)
    paste_text(img, "0 →", 72, 700, 42, "black", DIM)
    paste_text(img, f"{int(AFTER_SCORE * grow):>3}", 186, 692, 60, "black", GREEN)
    paste_text(img, "색인 점수", 360, 716, 26, "semibold", MUTED, alpha=fade(u, 0.2))
    bar(img, 70, 796, 620, 12, grow, GREEN, alpha=0.95)
    paste_text(img, "사이트맵은 안내문일 뿐", 72, 836, 26, "bold", (200, 216, 232),
               alpha=fade(u, 0.3))
    a = fade(u, 0.45)
    paste_text(img, "robots 가 막으면 목록에 있어도 못 온다", 72, 906, 25, "semibold", MUTED, alpha=a)
    paste_text(img, f"before {BEFORE_SCORE} → after {AFTER_SCORE}", 72, 1000, 28, "bold", GREEN,
               alpha=fade(u, 0.62))
    footer()(img)
    return img


def scene_layers(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "세 층이 따로 논다", 72, 440, 25, "semibold", (128, 178, 210))
    paste_text(img, "하나라도 어긋나면", 66, 476, 46, "black", FG)
    paste_text(img, "0 점이다", 66, 534, 46, "black", AMBER, alpha=fade(u, 0.12))
    rows = [
        ("발견", "사이트맵에 있는가", BLUE, 0.24),
        ("색인", "크롤러가 와도 되는가", GREEN, 0.38),
        ("이해", "무엇으로 읽히는가", VIOLET, 0.52),
    ]
    for index, (label, desc, color, start) in enumerate(rows):
        a = fade(u, start)
        y = 626 + index * 74
        rounded(img, (66, y, 216, y + 50), CARD, radius=14, width=2, alpha=int(235 * a))
        paste_text(img, label, 92, y + 9, 24, "extrabold", color, alpha=a)
        paste_text(img, desc, 240, y + 11, 25, "semibold", (206, 216, 228), alpha=a)
    a = fade(u, 0.72)
    rounded(img, (66, 866, 846, 1014), CARD, radius=22, width=2, alpha=int(235 * a))
    paste_text(img, "/guestbook — 사이트맵 ○ · robots ×", 92, 888, 24, "bold", (214, 222, 234), alpha=a)
    paste_text(img, "판정: 색인 불가", 92, 926, 32, "black", RED, alpha=a)
    paste_text(img, "목록에 있으니 잡힐 거라 믿으면 0", 92, 972, 21, "semibold", (150, 168, 186), alpha=a)
    paste_text(img, "robots 가 먼저, 사이트맵이 다음", 72, 1048, 26, "bold", (200, 224, 214),
               alpha=fade(u, 1.0))
    footer()(img)
    return img


def scene_measure(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "공개 데이터로 돌렸다", 72, 440, 25, "semibold", (128, 178, 210))
    paste_text(img, f"robots {ROBOTS_FILES}개 · {COMPARISONS}회", 66, 476, 44, "black", FG,
               alpha=fade(u, 0.0))
    rows = [
        ("Scrapy protego", f"{PROTEGO_AGREE}/{COMPARISONS}", GREEN, 0.2),
        ("CPython urllib", f"{URLLIB_AGREE}/{COMPARISONS}", RED, 0.34),
    ]
    for index, (label, value, color, start) in enumerate(rows):
        a = fade(u, start)
        y = 556 + index * 66
        paste_text(img, label, 72, y + 6, 24, "semibold", MUTED, alpha=a)
        paste_text(img, value, 470, y, 30, "black", color, alpha=a)
    a = fade(u, 0.46)
    paste_text(img, "Disallow: /? 를 urllib 은 / 로 읽는다", 72, 700, 22, "semibold",
               (170, 186, 202), alpha=a)
    paste_text(img, "→ 구글 robots.txt 가 통째로 '전부 차단'", 72, 736, 22, "semibold",
               (170, 186, 202), alpha=a)
    a = fade(u, 0.6)
    rounded(img, (66, 790, 846, 940), CARD, radius=22, width=2, alpha=int(235 * a))
    paste_text(img, f"사이트맵 {SITEMAPS}개 · 독립 집계 {SITEMAP_MATCH}/{SITEMAP_MATCH} · {SITEMAP_URLS:,} URL",
               90, 812, 22, "semibold", (196, 212, 228), alpha=a)
    paste_text(img, "theverge.com/sitemap.xml", 90, 852, 24, "bold", (216, 224, 234), alpha=a)
    paste_text(img, "404 + HTML 99KB", 560, 850, 24, "black", RED, alpha=a)
    paste_text(img, "오류 페이지를 사이트맵으로 읽는 자리", 90, 896, 20, "semibold",
               (150, 168, 186), alpha=a)
    a = fade(u, 0.82)
    paste_text(img, f"공개 글 {PAGES}편 · 엔티티 {ENTITIES}개 · 문제 {ENTITY_PROBLEMS}건",
               72, 1004, 24, "bold", (200, 224, 214), alpha=a)
    paste_text(img, f"어휘 {VOCAB_TYPES} 타입 · {VOCAB_PROPS:,} 속성 대조", 72, 1048, 22,
               "semibold", MUTED, alpha=a)
    footer()(img)
    return img


def scene_fix(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "고치면", 72, 440, 25, "semibold", (128, 178, 210))
    paste_text(img, f"{BEFORE_SCORE} → {AFTER_SCORE}", 66, 474, 76, "black", GREEN, alpha=fade(u, 0.0))
    paste_text(img, "보류 → 통과", 66, 572, 44, "black", FG, alpha=fade(u, 0.22))
    rows = [("차단", f"{BEFORE_BLOCKS} → 0"), ("해결한 규칙", f"{RESOLVED}개"),
            ("사이트맵 http", "https 로"), ("noindex", "색인할 글에서 제거"),
            ("JSON-LD", "image·author 채움")]
    for index, (label, value) in enumerate(rows):
        y = 664 + index * 64
        a = fade(u, 0.4 + index * 0.1)
        paste_text(img, label, 72, y + 6, 23, "semibold", MUTED, alpha=a)
        paste_text(img, value, 400, y, 25, "bold", FG, alpha=a)
    a = fade(u, 0.55)
    paste_text(img, "전", 72, 998, 21, "semibold", DIM, alpha=a)
    bar(img, 120, 1004, 480, 12, 0.01, RED, alpha=a)
    paste_text(img, "0", 614, 994, 22, "black", RED, alpha=a)
    a = fade(u, 0.85)
    paste_text(img, "후", 72, 1038, 21, "semibold", DIM, alpha=a)
    bar(img, 120, 1044, 480, 12, AFTER_SCORE / 100, GREEN, alpha=a)
    paste_text(img, "100", 614, 1034, 22, "black", GREEN, alpha=a)
    paste_text(img, "파일은 안 고친다 — 자리를 보여 준다", 72, 1092, 25, "bold", AMBER,
               alpha=fade(u, 1.0))
    footer()(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "한계", 72, 440, 25, "semibold", (128, 178, 210))
    paste_text(img, "모르는 것을", 66, 476, 50, "black", FG)
    paste_text(img, "통과로 바꾸지 않는다", 66, 534, 44, "black", AMBER, alpha=fade(u, 0.15))
    rows = ["HTTP 상태는 로컬 사본에 없다",
            "다른 페이지의 @id 는 고아로 센다",
            "표에 없는 타입은 어휘만 본다",
            "순위·품질은 모른다",
            "크롤러를 부르지 않는다"]
    for index, line in enumerate(rows):
        y = 640 + index * 78
        a = fade(u, 0.18 + index * 0.12)
        paste_text(img, "·", 72, y, 34, "black", RED, alpha=a)
        paste_text(img, line, 104, y + 4, 25, "bold", (216, 224, 234), alpha=a)
    paste_text(img, "계산한 것과 모르는 것을 같이 적는다", 72, 1060, 24, "semibold", VIOLET,
               alpha=fade(u, 0.82))
    footer()(img)
    return img


def scene_tools(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "index-guard", 72, 448, 26, "semibold", (128, 178, 210))
    paste_text(img, f"규칙 {RULES} · 툴 {TOOLS}", 66, 486, 62, "black", FG, alpha=fade(u, 0.0))
    paste_text(img, f"테스트 {TESTS}", 66, 574, 46, "black", GREEN, alpha=fade(u, 0.28))
    paste_text(img, "열고 · 세고 · 견준다", 72, 664, 27, "semibold", MUTED,
               alpha=fade(u, 0.55))
    a = fade(u, 0.12)
    rounded(img, (66, 748, 820, 1044), CARD, radius=22, width=2, alpha=int(235 * a))
    rows = ["open_site → check", "resolve_url → robots_test",
            "validate_entity → cross_check", "compare_sites → fix_plan"]
    for index, line in enumerate(rows):
        aa = fade(u, 0.16 + index * 0.05)
        paste_text(img, line, 92, 772 + index * 52, 23, "semibold",
                   (186, 202, 220) if index < 3 else GREEN, alpha=aa)
    paste_text(img, "사이트맵 · robots · JSON-LD 를 한 번에", 92, 992, 20, "semibold",
               (140, 156, 174), alpha=fade(u, 0.45))
    footer()(img)
    return img


def scene_loop(u: float) -> Image.Image:
    return scene_hook(9.9)  # 훅과 완전히 같은 화면


SCENES = [
    (0.0, 1.6, scene_hook),
    (1.6, 5.6, scene_layers),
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
    rnd = random.Random(23)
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
    paste_text(img, "올리기 전에,", 72, 440, 27, "semibold", (128, 178, 210))
    paste_text(img, "검색이 이 글을", 66, 482, 56, "black", FG)
    paste_text(img, "아는지", 66, 546, 56, "black", AMBER)
    paste_text(img, "발견 · 색인 · 이해 · 연결", 72, 650, 25, "semibold", GREEN)
    rounded(img, (66, 740, 826, 1000), CARD, radius=22, width=2)
    paste_text(img, "index-guard — 공개 데이터 실측", 90, 762, 21, "semibold", MUTED)
    paste_text(img, f"robots {PROTEGO_AGREE}/{COMPARISONS}", 90, 800, 44, "black", (190, 230, 210))
    paste_text(img, f"{SITEMAPS}개 · {SITEMAP_URLS:,} URL · 어휘 {VOCAB_TYPES}", 90, 864, 21,
               "semibold", (150, 180, 200))
    paste_text(img, "before 0 → after 100", 90, 902, 24, "bold", GREEN)
    paste_text(img, "Day 23 · 공개 스킬 2개를 섞어 만든 검사 도구", 72, 1040, 23, "semibold", DIM)
    paste_text(img, "사이트맵은 안내문, 허락은 robots", 72, 1086, 23, "semibold", MUTED)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day23.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day23-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day23-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/.tmp-day23/frames23")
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
