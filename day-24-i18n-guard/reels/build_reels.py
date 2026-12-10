#!/usr/bin/env python3
"""Day 24 릴스 생성기 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                 # frames -> reels-day24.mp4 (오디오는 build_audio.py)
    python3 reels/build_reels.py --frame 1.0     # 한 프레임 미리보기
    python3 reels/build_reels.py --poster        # 커버 이미지

0.0 ~ 1.6   훅     "번역률 100%인데 / 앱은 영어로 떠요" + 0 → 100 카운터
1.6 ~ 5.6   원리   번역률은 글자만 센다 — 상태 · 구조 · 용어 세 겹
5.6 ~ 9.6   실측   공개 카탈로그 11개 · 33파일 · 8,976 메시지 · polib 24,573 대조 0
9.6 ~ 13.6  고치기 30 → 100 · 막음 38 → 0 · 빠진 2키 추가 · 번역 손실 0
13.6 ~ 16.4 한계   번역 품질·코드 사용 여부·기계번역은 모른다
16.4 ~ 18.2 도구   규칙 64 · 툴 17 · 테스트 245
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
FONT_DIRS = [HERE / "fonts", HERE.parent.parent / "day-23-index-guard" / "reels" / "fonts"]
WEIGHTS = {
    "black": "Pretendard-Black.otf",
    "extrabold": "Pretendard-ExtraBold.otf",
    "bold": "Pretendard-Bold.otf",
    "semibold": "Pretendard-SemiBold.otf",
    "medium": "Pretendard-Medium.otf",
}

SAFE_TOP, SAFE_BOTTOM, SAFE_RIGHT_X = 390, 1220, 860

# 실측값 (work/measure-report.json)
CORPORA, FILES, MESSAGES, LOCALE_ENTRIES = 11, 33, 8976, 99
PO_ENTRIES, PO_MISMATCH, BABEL_LANGS = 24573, 0, 331
TWINE_KEYS, TWINE_NEW = 18, 13
PLACEHOLDER_DEFECTS = 18
BEFORE_SCORE, AFTER_SCORE = 30, 100
BEFORE_BLOCKS, BEFORE_WARNS, AFTER_BLOCKS = 38, 5, 0
ADDED_KEYS, LOST = 2, 0
RULES, TOOLS, TESTS = 64, 17, 245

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


def dust(img, seed: int = 24) -> Image.Image:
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
    paste_text(img, "Day 24", 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "i18n-guard · 규칙 64 → 번역률이 아니라 출하 가능성"):
    def draw(img) -> None:
        rounded(img, (66, 1144, 852, 1198), (17, 23, 31), radius=27, width=0, alpha=235)
        paste_text(img, text, 90, 1158, 22, "semibold", (112, 126, 142))
    return draw


def scene_hook(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, f"공개 카탈로그 {CORPORA}개 · {MESSAGES:,} 메시지 실측",
               72, 442, 25, "semibold", (128, 178, 210))
    paste_text(img, "번역률 100%인데", 66, 478, 54, "black", FG)
    paste_text(img, "앱은 영어로 떠요", 66, 540, 54, "black", AMBER)
    grow = ease_out(u / 0.8)
    paste_text(img, "0 →", 72, 636, 42, "black", DIM)
    paste_text(img, f"{int(100 * grow):>3}", 186, 628, 60, "black", GREEN)
    paste_text(img, "번역률", 360, 652, 26, "semibold", MUTED, alpha=fade(u, 0.2))
    bar(img, 70, 732, 620, 12, grow, GREEN, alpha=0.95)
    paste_text(img, "String Catalog 의 new 는", 72, 772, 26, "bold", (200, 216, 232),
               alpha=fade(u, 0.3))
    paste_text(img, "번역이 아니라 '아직 없음'이다", 72, 810, 26, "bold", (200, 216, 232),
               alpha=fade(u, 0.38))
    paste_text(img, f"커버리지 100% → 화면엔 영어 {TWINE_NEW}/{TWINE_KEYS}",
               72, 866, 25, "semibold", MUTED, alpha=fade(u, 0.5))
    paste_text(img, f"출하 게이트 {BEFORE_SCORE}/100 · 보류", 72, 960, 30, "black", RED,
               alpha=fade(u, 0.64))
    footer()(img)
    return img


def scene_principle(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "번역률은 글자만 센다", 72, 440, 25, "semibold", (128, 178, 210))
    paste_text(img, "출하는 세 겹을 본다", 66, 476, 46, "black", FG)
    rows = [
        ("상태", "new · fuzzy = 소스 출하", RED, 0.18),
        ("구조", "%@ · {count} · plural", BLUE, 0.34),
        ("용어", "용어집은 계약", VIOLET, 0.50),
    ]
    for index, (label, desc, color, start) in enumerate(rows):
        a = fade(u, start)
        y = 566 + index * 76
        rounded(img, (66, y, 206, y + 52), CARD, radius=14, width=2, alpha=int(235 * a))
        paste_text(img, label, 92, y + 10, 24, "extrabold", color, alpha=a)
        paste_text(img, desc, 230, y + 12, 25, "semibold", (206, 216, 228), alpha=a)
    a = fade(u, 0.66)
    rounded(img, (66, 812, 846, 960), CARD, radius=22, width=2, alpha=int(235 * a))
    paste_text(img, "twine · 18키 · 7개 언어", 92, 834, 23, "semibold", (170, 186, 202), alpha=a)
    paste_text(img, "hi · ru → 13키가 new", 92, 874, 32, "black", RED, alpha=a)
    paste_text(img, "번역률 100% · 화면은 72% 영어", 92, 916, 21, "semibold",
               (150, 168, 186), alpha=a)
    paste_text(img, "글자가 있는지가 아니라", 72, 1004, 26, "bold", (200, 224, 214),
               alpha=fade(u, 0.88))
    paste_text(img, "출하해도 되는지", 72, 1042, 26, "bold", GREEN, alpha=fade(u, 0.94))
    footer()(img)
    return img


def scene_measure(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "공개 번역으로 돌렸다", 72, 440, 25, "semibold", (128, 178, 210))
    paste_text(img, f"{CORPORA}개 카탈로그", 66, 476, 48, "black", FG)
    paste_text(img, f"{FILES}파일 · {MESSAGES:,} 메시지 · {LOCALE_ENTRIES} 로케일",
               72, 536, 23, "semibold", MUTED, alpha=fade(u, 0.1))
    a = fade(u, 0.22)
    rounded(img, (66, 596, 846, 748), CARD, radius=22, width=2, alpha=int(235 * a))
    paste_text(img, "polib 대조", 92, 616, 21, "semibold", (150, 168, 186), alpha=a)
    paste_text(img, f"{PO_ENTRIES:,} 항목 · 불일치 {PO_MISMATCH}", 92, 646, 28, "black", GREEN,
               alpha=a)
    paste_text(img, "Babel 대조", 92, 700, 20, "semibold", (150, 168, 186), alpha=a)
    paste_text(img, f"{BABEL_LANGS}개 언어 · 불일치 0", 240, 698, 22, "bold", GREEN, alpha=a)
    a = fade(u, 0.48)
    paste_text(img, "실제로 잡힌 것", 72, 772, 24, "semibold", (128, 178, 210), alpha=a)
    rows = [
        ("git de·ko", "원문에 없던 %s", RED),
        ("git pl", "%.*s → %*.s", AMBER),
        ("Django", "January → janvier/Janvier", BLUE),
        ("Flutter ko", "159키 중 11키 없음", VIOLET),
    ]
    for index, (who, what, color) in enumerate(rows):
        aa = fade(u, 0.54 + index * 0.09)
        y = 814 + index * 56
        paste_text(img, who, 72, y + 4, 21, "bold", color, alpha=aa)
        paste_text(img, what, 240, y, 23, "semibold", (206, 216, 228), alpha=aa)
    paste_text(img, f"자리표시자 결함 {PLACEHOLDER_DEFECTS}건 · key 없음 457건", 72, 1052, 22,
               "semibold", MUTED, alpha=fade(u, 0.9))
    footer()(img)
    return img


def scene_fix(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "고치면", 72, 440, 25, "semibold", (128, 178, 210))
    paste_text(img, f"{BEFORE_SCORE} → {AFTER_SCORE}", 66, 474, 76, "black", GREEN,
               alpha=fade(u, 0.0))
    paste_text(img, "보류 → 통과", 66, 572, 44, "black", FG, alpha=fade(u, 0.22))
    rows = [
        ("막음", f"{BEFORE_BLOCKS} → {AFTER_BLOCKS}"),
        ("주의", f"{BEFORE_WARNS} → 0"),
        ("추가한 키", f"{ADDED_KEYS}개 (원문 그대로)"),
        ("기존 번역 손실", f"{LOST}"),
        ("자리표시자·용어", "사람이 고칠 목록으로"),
    ]
    for index, (label, value) in enumerate(rows):
        y = 664 + index * 62
        a = fade(u, 0.36 + index * 0.1)
        paste_text(img, label, 72, y + 6, 22, "semibold", MUTED, alpha=a)
        paste_text(img, value, 380, y, 24, "bold", FG if index < 4 else AMBER, alpha=a)
    a = fade(u, 0.62)
    paste_text(img, "전", 72, 1002, 21, "semibold", DIM, alpha=a)
    bar(img, 120, 1008, 480, 12, BEFORE_SCORE / 100, RED, alpha=a)
    paste_text(img, str(BEFORE_SCORE), 614, 998, 22, "black", RED, alpha=a)
    a = fade(u, 0.84)
    paste_text(img, "후", 72, 1042, 21, "semibold", DIM, alpha=a)
    bar(img, 120, 1048, 480, 12, AFTER_SCORE / 100, GREEN, alpha=a)
    paste_text(img, "100", 614, 1038, 22, "black", GREEN, alpha=a)
    paste_text(img, "기계는 키만 채운다 — 문장은 사람이", 72, 1094, 24, "bold", AMBER,
               alpha=fade(u, 1.0))
    footer()(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "한계", 72, 440, 25, "semibold", (128, 178, 210))
    paste_text(img, "모르는 것을", 66, 476, 50, "black", FG)
    paste_text(img, "통과로 바꾸지 않는다", 66, 534, 42, "black", AMBER, alpha=fade(u, 0.15))
    rows = [
        "번역의 뜻·품질·문화 적합성",
        "코드가 이 키를 쓰는지 (파일만 봄)",
        "기계번역은 하지 않는다",
        "스크린샷 글자·앱스토어 심사",
        "용어집·예산 없으면 그 검사는 생략",
    ]
    for index, line in enumerate(rows):
        y = 636 + index * 76
        a = fade(u, 0.18 + index * 0.12)
        paste_text(img, "·", 72, y, 34, "black", RED, alpha=a)
        paste_text(img, line, 104, y + 4, 25, "bold", (216, 224, 234), alpha=a)
    paste_text(img, "계산한 것과 모르는 것을 같이 적는다", 72, 1060, 23, "semibold", VIOLET,
               alpha=fade(u, 0.82))
    footer()(img)
    return img


def scene_tools(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "i18n-guard", 72, 448, 26, "semibold", (128, 178, 210))
    paste_text(img, f"규칙 {RULES} · 툴 {TOOLS}", 66, 486, 62, "black", FG, alpha=fade(u, 0.0))
    paste_text(img, f"테스트 {TESTS}", 66, 574, 46, "black", GREEN, alpha=fade(u, 0.28))
    paste_text(img, "열고 · 재고 · 채운다", 72, 664, 26, "semibold", MUTED, alpha=fade(u, 0.55))
    a = fade(u, 0.12)
    rounded(img, (66, 742, 846, 1048), CARD, radius=22, width=2, alpha=int(235 * a))
    rows = ["open_catalog → release_gate", "state_report → plural_report",
            "fix_plan → apply_plan (손실 0)", "compare_catalogs → overview"]
    for index, line in enumerate(rows):
        aa = fade(u, 0.16 + index * 0.05)
        paste_text(img, line, 92, 768 + index * 56, 23, "semibold",
                   (186, 202, 220) if index < 3 else GREEN, alpha=aa)
    paste_text(img, "po · xcstrings · json · arb · strings", 92, 996, 20, "semibold",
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
    rnd = random.Random(24)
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
    paste_text(img, "배포 전에,", 72, 440, 27, "semibold", (128, 178, 210))
    paste_text(img, "번역이 아니라", 66, 482, 56, "black", FG)
    paste_text(img, "출하 가능성", 66, 546, 56, "black", AMBER)
    paste_text(img, "상태 · 구조 · 복수형 · 용어", 72, 650, 25, "semibold", GREEN)
    rounded(img, (66, 740, 826, 1010), CARD, radius=22, width=2)
    paste_text(img, "i18n-guard — 공개 번역 실측", 90, 762, 21, "semibold", MUTED)
    paste_text(img, f"{PO_ENTRIES:,} 항목 대조 0", 90, 800, 40, "black", (190, 230, 210))
    paste_text(img, f"카탈로그 {CORPORA} · 메시지 {MESSAGES:,} · 언어 {BABEL_LANGS}", 90, 862, 20,
               "semibold", (150, 180, 200))
    paste_text(img, f"before {BEFORE_SCORE} → after {AFTER_SCORE}", 90, 904, 24, "bold", GREEN)
    paste_text(img, "Day 24 · 공개 스킬 2개를 섞어 만든 검사 도구", 72, 1044, 23, "semibold", DIM)
    paste_text(img, "번역률 100%, 화면은 영어", 72, 1090, 23, "semibold", MUTED)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day24.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day24-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day24-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/.tmp-day24/frames24")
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
