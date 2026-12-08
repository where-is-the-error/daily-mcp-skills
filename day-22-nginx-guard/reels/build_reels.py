#!/usr/bin/env python3
"""Day 22 릴스 생성기 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                 # frames -> reels-day22.mp4 (오디오는 build_audio.py)
    python3 reels/build_reels.py --frame 1.0     # 한 프레임 미리보기
    python3 reels/build_reels.py --poster        # 커버 이미지

0.0 ~ 1.6   훅     "정규식이 먼저? 아니다, 길이다" + 0 → 100 카운터
1.6 ~ 5.6   원리   = · ^~ · ~ 세 줄 — 먼저 나온 순서가 아니다
5.6 ~ 9.6   실측   nginx 1.26.3 39/39 · 40파일 1,286지시어 · alias 탈출 200 SECRET
9.6 ~ 13.6  고치기 0 → 100 · 막음 8 → 0 · /files → /files/
13.6 ~ 16.4 한계   HTTP 만 실제 요청 · map/if 일부 · PCRE vs re · 템플릿 1개
16.4 ~ 18.2 도구   규칙 66 · 툴 14 · 테스트 312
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
FONT_DIRS = [HERE / "fonts", HERE.parent.parent / "day-21-env-guard" / "reels" / "fonts"]
WEIGHTS = {
    "black": "Pretendard-Black.otf",
    "extrabold": "Pretendard-ExtraBold.otf",
    "bold": "Pretendard-Bold.otf",
    "semibold": "Pretendard-SemiBold.otf",
    "medium": "Pretendard-Medium.otf",
}

SAFE_TOP, SAFE_BOTTOM, SAFE_RIGHT_X = 390, 1220, 860

# 실측값 (tools/measure.py, tools/nginx_lab.py, pytest)
REPOS, FILES, DIRECTIVES = 37, 40, 1286
PARSED, COMPARED, EQUAL = 39, 39, 38
LIVE_REQUESTS, LIVE_PASSED = 39, 39
RULES, TOOLS, TESTS = 66, 14, 312
BEFORE_SCORE, AFTER_SCORE = 0, 100
BEFORE_BLOCKS = 8
ADD_HEADER_DROP = 11
ALIAS_SECRET = "200 SECRET"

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


def dust(img, seed: int = 22) -> Image.Image:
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
    paste_text(img, "Day 22", 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "nginx-guard · 규칙 66종 · 요청이 어디로 가는지"):
    def draw(img) -> None:
        rounded(img, (66, 1144, 852, 1198), (17, 23, 31), radius=27, width=0, alpha=235)
        paste_text(img, text, 90, 1158, 22, "semibold", (112, 126, 142))
    return draw


def rule_chip(img, x, y, label, color, alpha=1.0, width=None):
    layer = text_layer(label, 24, "extrabold", color)
    box_w = width or layer.width + 36
    rounded(img, (x, y, x + box_w, y + 46), CARD, radius=14, width=2, alpha=int(235 * alpha))
    layer.putalpha(layer.getchannel("A").point(lambda v: int(v * alpha)))
    img.alpha_composite(layer, (int(x + 18), int(y + 8)))
    return box_w


def scene_hook(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, f"실측 nginx 1.26.3 · {LIVE_PASSED}/{LIVE_REQUESTS} 요청", 72, 442, 25,
               "semibold", (128, 178, 210))
    paste_text(img, "정규식이 먼저?", 66, 478, 58, "black", FG)
    paste_text(img, "아니다, 길이다", 66, 544, 58, "black", AMBER)
    grow = ease_out(u / 0.85)
    paste_text(img, "0 →", 72, 660, 44, "black", DIM)
    paste_text(img, f"{int(AFTER_SCORE * grow):>3}", 190, 650, 62, "black", GREEN)
    paste_text(img, "배포 점수", 368, 676, 26, "semibold", MUTED, alpha=fade(u, 0.2))
    bar(img, 70, 760, 620, 12, grow, GREEN, alpha=0.95)
    paste_text(img, "location 하나로 500 이 난다", 72, 800, 26, "bold", (196, 210, 224),
               alpha=fade(u, 0.35))
    a = fade(u, 0.5)
    paste_text(img, "먼저 나온 순서가 아니라", 72, 886, 23, "semibold", MUTED, alpha=a)
    paste_text(img, "종류와 길이가 고른다", 72, 926, 30, "bold", (200, 224, 214), alpha=a)
    paste_text(img, f"before {BEFORE_SCORE} → after {AFTER_SCORE}", 72, 1010, 26, "bold", GREEN,
               alpha=fade(u, 0.7))
    footer()(img)
    return img


def scene_rule(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "nginx 의 선택 순서", 72, 438, 25, "semibold", (128, 178, 210))
    paste_text(img, "먼저 나온 게 아니다", 66, 474, 45, "black", FG)
    rows = [
        ("= /exact", "정확히 그 URI 만", BLUE, 0.22),
        ("^~ /static/", "가장 긴 prefix · 정규식 금지", GREEN, 0.40),
        ("~ ^/api/", "설정 순서대로 첫 정규식", AMBER, 0.58),
    ]
    for index, (chip, desc, color, start) in enumerate(rows):
        a = fade(u, start)
        y = 584 + index * 82
        rule_chip(img, 72, y, chip, color, alpha=a)
        paste_text(img, desc, 360, y + 9, 24, "semibold", (206, 216, 228), alpha=a)
    a = fade(u, 0.78)
    rounded(img, (66, 850, 846, 1002), CARD, radius=22, width=2, alpha=int(235 * a))
    paste_text(img, "같은 요청  /api/v1/users", 92, 872, 22, "semibold", MUTED, alpha=a)
    paste_text(img, "→  ~ ^/api/v[0-9]+/", 92, 908, 34, "black", AMBER, alpha=a)
    paste_text(img, "^~ /api/ 를 넣으면 그쪽이 이긴다", 92, 956, 22, "semibold", (170, 190, 210), alpha=a)
    paste_text(img, "정규식을 쓰려면 ^~ 를 빼야 한다", 72, 1042, 26, "bold", (200, 224, 214),
               alpha=fade(u, 1.05))
    footer()(img)
    return img


def scene_measure(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "공개 설정 실측", 72, 438, 25, "semibold", (128, 178, 210))
    paste_text(img, f"{REPOS}곳 · {FILES}파일", 66, 474, 46, "black", FG, alpha=fade(u, 0.0))
    paste_text(img, f"지시어 {DIRECTIVES:,}개를 읽었다", 72, 536, 24, "semibold", MUTED,
               alpha=fade(u, 0.15))
    rows = [
        ("실제 nginx 요청 대조", f"{LIVE_PASSED}/{LIVE_REQUESTS}", GREEN, 0.22),
        ("독립 파서 crossplane", f"{EQUAL}/{COMPARED}", GREEN, 0.36),
        ("문법 오류 없이 읽음", f"{PARSED}/{FILES}", BLUE, 0.50),
    ]
    for index, (label, value, color, start) in enumerate(rows):
        a = fade(u, start)
        y = 620 + index * 76
        paste_text(img, label, 72, y + 4, 24, "semibold", MUTED, alpha=a)
        paste_text(img, value, 620, y, 28, "black", color, alpha=a)
    a = fade(u, 0.62)
    rounded(img, (66, 872, 846, 1030), CARD, radius=22, width=2, alpha=int(235 * a))
    paste_text(img, "location /files { alias /srv/www/files/; }", 90, 894, 21, "semibold",
               (150, 168, 186), alpha=a)
    paste_text(img, "/files../secret.txt", 90, 934, 28, "bold", (216, 224, 234), alpha=a)
    paste_text(img, ALIAS_SECRET, 620, 932, 28, "black", RED, alpha=a)
    paste_text(img, "prefix 가 디렉터리 경계가 아니면 위로 올라간다", 90, 986, 20, "semibold",
               (150, 168, 186), alpha=a)
    paste_text(img, f"add_header 부모가 지워진 설정 {ADD_HEADER_DROP}곳", 72, 1060, 23, "bold",
               (200, 224, 214), alpha=fade(u, 0.85))
    footer()(img)
    return img


def scene_fix(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "고치면", 72, 438, 25, "semibold", (128, 178, 210))
    paste_text(img, f"{BEFORE_SCORE} → {AFTER_SCORE}", 66, 472, 76, "black", GREEN, alpha=fade(u, 0.0))
    paste_text(img, "보류 → 통과", 66, 570, 44, "black", FG, alpha=fade(u, 0.22))
    rows = [("막음", f"{BEFORE_BLOCKS} → 0"),
            ("alias /files", "/files/ 로 경계"),
            ("정규식 proxy_pass URI", "rewrite 로 분리"),
            ("add_header", "부모 3개를 자식에 반복"),
            ("HSTS", "https server 에 always")]
    for index, (label, value) in enumerate(rows):
        y = 664 + index * 66
        a = fade(u, 0.45 + index * 0.13)
        paste_text(img, label, 72, y + 6, 23, "semibold", MUTED, alpha=a)
        paste_text(img, value, 470, y, 25, "bold", FG, alpha=a)
    a = fade(u, 0.5)
    paste_text(img, "전", 72, 1000, 21, "semibold", DIM, alpha=a)
    bar(img, 120, 1006, 500, 12, 0.012, RED, alpha=a)
    paste_text(img, "0", 634, 996, 22, "black", RED, alpha=a)
    a = fade(u, 0.85)
    paste_text(img, "후", 72, 1040, 21, "semibold", DIM, alpha=a)
    bar(img, 120, 1046, 500, 12, AFTER_SCORE / 100, GREEN, alpha=a)
    paste_text(img, "100", 634, 1036, 22, "black", GREEN, alpha=a)
    paste_text(img, "설정은 안 고친다 — 자리를 보여 준다", 72, 1094, 25, "bold", AMBER,
               alpha=fade(u, 1.05))
    footer()(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "한계", 72, 438, 25, "semibold", (128, 178, 210))
    paste_text(img, "모르는 것을", 66, 474, 50, "black", FG)
    paste_text(img, "통과로 바꾸지 않는다", 66, 532, 44, "black", AMBER, alpha=fade(u, 0.15))
    rows = ["HTTP 만 실제 요청 — TLS 는 규칙으로만",
            "map·if·변수는 아는 것만 계산",
            "nginx PCRE ≠ Python re",
            "코퍼스의 include 는 안 펼침",
            "템플릿 ${VAR} 1개는 못 읽음"]
    for index, line in enumerate(rows):
        y = 640 + index * 80
        a = fade(u, 0.18 + index * 0.12)
        paste_text(img, "·", 72, y, 34, "black", RED, alpha=a)
        paste_text(img, line, 104, y + 4, 25, "bold", (216, 224, 234), alpha=a)
    paste_text(img, "값이 아니라 구조를 본다", 72, 1060, 25, "semibold", VIOLET,
               alpha=fade(u, 0.82))
    footer()(img)
    return img


def scene_tools(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "nginx-guard", 72, 448, 26, "semibold", (128, 178, 210))
    paste_text(img, f"규칙 {RULES} · 툴 {TOOLS}", 66, 486, 62, "black", FG, alpha=fade(u, 0.0))
    paste_text(img, f"테스트 {TESTS}", 66, 574, 46, "black", GREEN, alpha=fade(u, 0.28))
    paste_text(img, "열고 · 계산하고 · 견준다", 72, 664, 27, "semibold", MUTED,
               alpha=fade(u, 0.55))
    a = fade(u, 0.12)
    rounded(img, (66, 748, 800, 1044), CARD, radius=22, width=2, alpha=int(235 * a))
    rows = ["open_config → check", "resolve_request → header_flow",
            "compare_configs → fix_plan", "rule_catalog → explain_rule"]
    for index, line in enumerate(rows):
        aa = fade(u, 0.16 + index * 0.05)
        paste_text(img, line, 92, 772 + index * 52, 23, "semibold",
                   (186, 202, 220) if index < 3 else GREEN, alpha=aa)
    paste_text(img, "파일을 고치지 않는다 · 값도 읽지 않는다", 92, 992, 20, "semibold",
               (140, 156, 174), alpha=fade(u, 0.45))
    footer()(img)
    return img


def scene_loop(u: float) -> Image.Image:
    return scene_hook(9.9)  # 훅과 완전히 같은 화면


SCENES = [
    (0.0, 1.6, scene_hook),
    (1.6, 5.6, scene_rule),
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
    rnd = random.Random(22)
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
    paste_text(img, "배포 전에,", 72, 438, 27, "semibold", (128, 178, 210))
    paste_text(img, "이 요청이 어디로", 66, 480, 58, "black", FG)
    paste_text(img, "가는지", 66, 546, 58, "black", AMBER)
    paste_text(img, "location 선택 · 헤더 상속 · 규칙 66", 72, 650, 25, "semibold", GREEN)
    rounded(img, (66, 740, 820, 1000), CARD, radius=22, width=2)
    paste_text(img, "nginx-guard — 공개 설정 40개 실측", 90, 762, 21, "semibold", MUTED)
    paste_text(img, f"{LIVE_PASSED}/{LIVE_REQUESTS} 요청 일치", 90, 800, 44, "black", (190, 230, 210))
    paste_text(img, f"{REPOS}곳 · {FILES}파일 · 지시어 {DIRECTIVES:,}", 90, 864, 21, "semibold",
               (150, 180, 200))
    paste_text(img, "before 0 → after 100", 90, 902, 24, "bold", GREEN)
    paste_text(img, "Day 22 · 공개 스킬 2개를 섞어 만든 검사 도구", 72, 1032, 23, "semibold", DIM)
    paste_text(img, "정규식이 먼저? 아니다, 길이다", 72, 1082, 23, "semibold", MUTED)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day22.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day22-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day22-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/.tmp-day22/frames22")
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
