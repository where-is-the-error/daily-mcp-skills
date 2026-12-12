#!/usr/bin/env python3
"""Day 26 릴스 생성기 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                 # frames -> reels-day26.mp4 (오디오는 build_audio.py)
    python3 reels/build_reels.py --frame 1.0     # 한 프레임 미리보기
    python3 reels/build_reels.py --poster        # 커버 이미지

0.0 ~ 1.6   훅     "정규식은 맞는데 / 서버가 멈춘다" + 0 → 1,408ms 카운터
1.6 ~ 5.6   원리   같은 글자를 두 겹으로 세면 2^n
5.6 ~ 9.6   실측   413패턴 · 23패턴 라벨 · 정적 4/7 vs 측정 7/7
9.6 ~ 13.6  고치기 45 → 100 · 1,408ms → 0.008ms
13.6 ~ 16.4 한계   4,096자까지 · 못 찾으면 '안전' 아님 · 파이썬 re
16.4 ~ 18.2 도구   규칙 75 · 툴 18 · 테스트 369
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

# 실측값 (work/measure-report.json · 2026-12-12)
PATTERNS, REPOS, JUDGE_SECONDS = 413, 4, 0.62
LABELED, LABELED_SLOW = 23, 7
STATIC_CAUGHT, MEASURED_CAUGHT = 4, 7
BEFORE_SCORE, AFTER_SCORE = 45, 100
BEFORE_BLOCKS, BEFORE_WARNS, BEFORE_INFOS = 5, 10, 10
RESOLVED = 25
SLOW_MS, FAST_MS = 1408, 0.008
SLOWER_28 = 22256
RULES, TOOLS, TESTS = 75, 18, 369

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
    gd.ellipse((60, 520, 1000, 1380), fill=(30, 14, 14))
    gd.ellipse((240, 700, 760, 1180), fill=(10, 26, 24))
    glow = glow.filter(ImageFilter.GaussianBlur(190))
    return Image.blend(img, Image.blend(img, glow, 0.6), 0.5)


BASE = gradient().convert("RGBA")
DARK = BASE.copy()


def dust(img, seed: int = 26) -> Image.Image:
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
    paste_text(img, "Day 26", 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "regex-guard · 규칙 75 → 붙이기 전에 시간을 잰다"):
    def draw(img) -> None:
        rounded(img, (66, 1144, 852, 1198), (17, 23, 31), radius=27, width=0, alpha=235)
        paste_text(img, text, 90, 1158, 22, "semibold", (112, 126, 142))
    return draw


def scene_hook(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, f"공개 코드 {PATTERNS}패턴 + 라벨 {LABELED}패턴 실측", 72, 442, 24,
               "semibold", (128, 178, 210))
    paste_text(img, "정규식은 맞는데", 66, 478, 54, "black", FG)
    paste_text(img, "서버가 멈춘다", 66, 540, 54, "black", RED)
    grow = ease_out(u / 1.15)
    ms = int(SLOW_MS * grow)
    paste_text(img, "0 →", 72, 640, 40, "black", DIM)
    paste_text(img, f"{ms:,}", 172, 632, 58, "black", RED)
    paste_text(img, "ms", 172 + font(58, "black").getlength(f"{ms:,}") + 10, 654, 28,
               "semibold", MUTED, alpha=fade(u, 0.15))
    paste_text(img, "a 24개 입력", 700, 652, 24, "semibold", MUTED, alpha=fade(u, 0.2))
    bar(img, 70, 726, 620, 12, grow, RED, alpha=0.95)
    paste_text(img, "(a+)+$ 한 줄이 이만큼", 72, 764, 26, "bold", (200, 216, 232),
               alpha=fade(u, 0.28))
    paste_text(img, "문법 오류는 하나도 없다", 72, 806, 26, "bold", (200, 216, 232),
               alpha=fade(u, 0.36))
    paste_text(img, "같은 글자를 두 번 세는 것뿐", 72, 862, 25, "semibold", MUTED,
               alpha=fade(u, 0.46))
    paste_text(img, "출하 점수 45/100 · 보류", 72, 962, 30, "black", AMBER,
               alpha=fade(u, 0.6))
    footer()(img)
    return img


def scene_principle(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "엔진이 보는 건 글자가 아니라 경우의 수", 72, 440, 24, "semibold", (128, 178, 210))
    paste_text(img, "두 겹으로 세면 2ⁿ", 66, 476, 46, "black", FG)
    rows = [
        ("(a+)+", "안쪽 a+ 를 바깥 + 가 또 먹는다", RED, "2²⁴"),
        ("(ab+)+", "안쪽 b, 바깥은 a 로 시작", GREEN, "안 겹침"),
        ("(a|aa)+", "두 갈래가 같은 글자에서 갈린다", AMBER, "2ⁿ"),
    ]
    for index, (label, desc, color, verdict) in enumerate(rows):
        a = fade(u, 0.14 + index * 0.12)
        y = 566 + index * 78
        paste_text(img, label, 72, y, 26, "black", color, alpha=a)
        paste_text(img, desc, 268, y + 4, 21, "semibold", (206, 216, 228), alpha=a)
        paste_text(img, verdict, 268, y + 34, 20, "semibold", MUTED, alpha=a)
    a = fade(u, 0.6)
    rounded(img, (66, 822, 846, 980), CARD, radius=22, width=2, alpha=int(235 * a))
    paste_text(img, "정적 분석은 후보만 고른다", 92, 842, 21, "semibold", (150, 168, 186), alpha=a)
    paste_text(img, "같은 글자를 두 번 세는가", 92, 874, 30, "black", FG, alpha=a)
    paste_text(img, "겹치면 공격 문자열을 만들어 실제로 잰다", 92, 922, 21, "bold", GREEN, alpha=a)
    paste_text(img, "문법이 아니라 시간을 본다", 72, 1032, 26, "bold", (200, 224, 214),
               alpha=fade(u, 0.86))
    footer()(img)
    return img


def scene_measure(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "공개 자료로 돌렸다", 72, 440, 24, "semibold", (128, 178, 210))
    paste_text(img, f"{REPOS}개 저장소 · {PATTERNS}패턴", 66, 476, 46, "black", FG)
    paste_text(img, f"정적 판정 {JUDGE_SECONDS}초 · 파싱 실패 6", 72, 534, 23, "semibold", MUTED,
               alpha=fade(u, 0.1))
    a = fade(u, 0.22)
    rounded(img, (66, 592, 846, 742), CARD, radius=22, width=2, alpha=int(235 * a))
    paste_text(img, "regexploit 테스트 23패턴", 92, 612, 21, "semibold", (150, 168, 186), alpha=a)
    paste_text(img, f"정적 후보가 잡은 것 {STATIC_CAUGHT}/{LABELED_SLOW}", 92, 642, 26, "black",
               AMBER, alpha=a)
    paste_text(img, f"실제로 재서 잡은 것 {MEASURED_CAUGHT}/{LABELED_SLOW}", 92, 686, 26, "black",
               GREEN, alpha=a)
    a = fade(u, 0.46)
    paste_text(img, "공개 코드에서 실제로 느려진 것", 72, 768, 22, "semibold", (128, 178, 210),
               alpha=a)
    rows = [
        ("(^|\\s+)#.*$", "4,096자 → 89ms"),
        (".*?\\n", "4,096자 → 65ms"),
    ]
    for index, (pattern, detail) in enumerate(rows):
        aa = fade(u, 0.54 + index * 0.1)
        y = 806 + index * 54
        paste_text(img, pattern, 72, y, 22, "bold", BLUE, alpha=aa)
        paste_text(img, detail, 360, y + 1, 22, "semibold", (206, 216, 228), alpha=aa)
    paste_text(img, "나머지 13개는 0.1ms — 코드는 대체로 안전", 72, 924, 22, "bold",
               (200, 224, 214), alpha=fade(u, 0.78))
    paste_text(img, "후보가 놓친 3개도 측정이 잡았다", 72, 978, 24, "black", GREEN,
               alpha=fade(u, 0.88))
    footer()(img)
    return img


def scene_fix(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "고치는 건 한 글자", 72, 440, 24, "semibold", (128, 178, 210))
    paste_text(img, f"{BEFORE_SCORE} → {AFTER_SCORE}", 66, 474, 76, "black", GREEN,
               alpha=fade(u, 0.0))
    paste_text(img, "보류 → 통과", 66, 572, 42, "black", FG, alpha=fade(u, 0.2))
    rows = [
        ("막음", f"{BEFORE_BLOCKS} → 0"),
        ("주의", f"{BEFORE_WARNS} → 0"),
        ("참고", f"{BEFORE_INFOS} → 0"),
        ("해결된 규칙", f"{RESOLVED}종"),
        ("수정", "(a+)+$ → (a+)++$"),
    ]
    for index, (label, value) in enumerate(rows):
        y = 652 + index * 60
        a = fade(u, 0.3 + index * 0.1)
        paste_text(img, label, 72, y + 6, 22, "semibold", MUTED, alpha=a)
        paste_text(img, value, 300, y, 24, "bold", FG if index < 4 else AMBER, alpha=a)
    a = fade(u, 0.72)
    paste_text(img, "전", 72, 992, 21, "semibold", DIM, alpha=a)
    paste_text(img, "1,408ms", 120, 984, 26, "black", RED, alpha=a)
    a2 = fade(u, 0.84)
    paste_text(img, "후", 72, 1036, 21, "semibold", DIM, alpha=a2)
    paste_text(img, "0.008ms", 120, 1028, 26, "black", GREEN, alpha=a2)
    paste_text(img, "샘플 40개에서 같은 입력 · 적용은 사람이", 72, 1090, 23, "bold", AMBER,
               alpha=fade(u, 1.0))
    footer()(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "한계", 72, 440, 24, "semibold", (128, 178, 210))
    paste_text(img, "못 찾았다고", 66, 476, 48, "black", FG)
    paste_text(img, "안전한 건 아니다", 66, 532, 42, "black", AMBER, alpha=fade(u, 0.14))
    rows = [
        "32~4,096글자까지만 잰다",
        "공격 문자열을 못 찾으면 '측정된 폭발 없음'",
        "유니코드 범주는 BMP 까지",
        "파이썬 re 기준 · PCRE·JS 와 다르다",
        "패턴이 '옳은지'는 모른다",
    ]
    for index, line in enumerate(rows):
        y = 626 + index * 74
        a = fade(u, 0.18 + index * 0.11)
        paste_text(img, "·", 72, y, 32, "black", RED, alpha=a)
        paste_text(img, line, 104, y + 4, 24, "bold", (216, 224, 234), alpha=a)
    paste_text(img, "모르는 것은 통과로 바꾸지 않는다", 72, 1046, 23, "semibold", VIOLET,
               alpha=fade(u, 0.82))
    footer()(img)
    return img


def scene_tools(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "regex-guard", 72, 448, 26, "semibold", (128, 178, 210))
    paste_text(img, f"규칙 {RULES} · 툴 {TOOLS}", 66, 486, 58, "black", FG, alpha=fade(u, 0.0))
    paste_text(img, f"테스트 {TESTS}", 66, 568, 44, "black", GREEN, alpha=fade(u, 0.26))
    paste_text(img, f"공개 {PATTERNS}패턴에서 후보 15 · 실제 2", 72, 650, 23, "semibold", MUTED,
               alpha=fade(u, 0.46))
    a = fade(u, 0.12)
    rounded(img, (66, 722, 846, 1022), CARD, radius=22, width=2, alpha=int(235 * a))
    rows = ["check_pattern → release_gate", "attack_string → measure_pattern",
            "fix_pattern (샘플 대조)", "compare_rulesets → overview"]
    for index, line in enumerate(rows):
        aa = fade(u, 0.16 + index * 0.05)
        paste_text(img, line, 92, 748 + index * 56, 22, "semibold",
                   (186, 202, 220) if index < 3 else GREEN, alpha=aa)
    paste_text(img, "txt · json · python(AST)", 92, 978, 20, "semibold",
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
    rnd = random.Random(26)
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
    paste_text(img, "붙이기 전에,", 72, 440, 26, "semibold", (128, 178, 210))
    paste_text(img, "문법이 아니라", 66, 482, 54, "black", FG)
    paste_text(img, "시간을 본다", 66, 544, 54, "black", RED)
    paste_text(img, "앵커 · 문자부류 · 반복 · 유니코드", 72, 646, 24, "semibold", GREEN)
    rounded(img, (66, 738, 826, 1008), CARD, radius=22, width=2)
    paste_text(img, "regex-guard — 정규식 출하 게이트", 90, 760, 21, "semibold", MUTED)
    paste_text(img, f"공개 {PATTERNS}패턴 실측", 90, 798, 38, "black", (190, 230, 210))
    paste_text(img, f"정적 {STATIC_CAUGHT}/{LABELED_SLOW} · 측정 {MEASURED_CAUGHT}/{LABELED_SLOW}",
               90, 858, 21, "semibold", (150, 180, 200))
    paste_text(img, f"before {BEFORE_SCORE} → after {AFTER_SCORE}", 90, 900, 24, "bold", GREEN)
    paste_text(img, "Day 26 · 공개 스킬 2개를 섞어 만든 검사 도구", 72, 1042, 23, "semibold", DIM)
    paste_text(img, "정규식은 맞는데 서버가 멈춘다", 72, 1088, 23, "semibold", MUTED)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day26.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day26-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day26-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/.tmp-day26/frames26")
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
