#!/usr/bin/env python3
"""Day 28 릴스 생성기 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                 # frames -> reels-day28.mp4 (오디오는 build_audio.py)
    python3 reels/build_reels.py --frame 1.0     # 한 프레임 미리보기
    python3 reels/build_reels.py --poster        # 커버 이미지

0.0 ~ 1.6   훅     "레코드가 있다고 / 도착하지 않는다" + 점수 0 → 100
1.6 ~ 5.6   원리   From · 반송 · 서명 세 도메인 → DMARC
5.6 ~ 9.6   실측   62개 도메인 656회 조회 · pyspf 57/57 · 52/52 · 60/60 · ham 480/480
9.6 ~ 13.6  고치기  0 → 100 · 다섯 줄
13.6 ~ 16.4 한계   서명은 검증하지 않는다 · 매크로는 안 폄 · 아무것도 안 보냄
16.4 ~ 18.2 도구   규칙 88 · 툴 18 · 테스트 238
18.2 ~ 20.5 루프   첫 화면과 같은 문장으로 돌아간다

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

# 실측값 (work/measure-report.json · 2026-12-14)
DOMAINS, QUERIES = 62, 656
SPF_RESULT, SPF_STRUCT, DMARC_AGREE, MAIL_AGREE = "57/57", "52/52", "60/60", "480/480"
MAIL_COUNT = 120
LOOK_MADE, LOOK_REG, LOOK_BAD = 40, 21, 8
BEFORE_SCORE, AFTER_SCORE = 0, 100
BEFORE_BLOCKS, BEFORE_WARNS = 7, 13
RULES, TOOLS, TESTS = 88, 18, 238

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
    gd.ellipse((60, 520, 1000, 1380), fill=(10, 24, 34))
    gd.ellipse((240, 700, 760, 1180), fill=(8, 22, 22))
    glow = glow.filter(ImageFilter.GaussianBlur(190))
    return Image.blend(img, Image.blend(img, glow, 0.6), 0.5)


BASE = gradient().convert("RGBA")
DARK = BASE.copy()


def dust(img, seed: int = 28) -> Image.Image:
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
    paste_text(img, "Day 28", 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "send-guard · 보내기 전에 이 메일이 도착하는지"):
    def draw(img) -> None:
        rounded(img, (66, 1144, 852, 1198), (17, 23, 31), radius=27, width=0, alpha=235)
        paste_text(img, text, 90, 1158, 22, "semibold", (112, 126, 142))
    return draw


def scene_hook(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "보내기 전에 도는 검사", 72, 442, 24, "semibold", CYAN)
    paste_text(img, "레코드가 있다고", 66, 480, 50, "black", FG)
    paste_text(img, "도착하지 않는다", 66, 538, 56, "black", RED)
    grow = ease_out(u / 1.05)
    score = int(AFTER_SCORE * grow)
    paste_text(img, "고친 뒤", 72, 646, 26, "semibold", DIM)
    paste_text(img, f"{BEFORE_SCORE} →", 190, 638, 44, "black", DIM)
    paste_text(img, f"{score}", 300, 626, 62, "black", GREEN if score > 0 else RED)
    paste_text(img, "/100", 300 + font(62, "black").getlength(f"{score}") + 12, 654, 26,
               "semibold", MUTED, alpha=fade(u, 0.15))
    bar(img, 70, 722, 640, 12, grow, GREEN, alpha=0.95)
    paste_text(img, "~all 은 스팸함으로", 72, 760, 26, "bold", (200, 216, 232),
               alpha=fade(u, 0.3))
    paste_text(img, "p=none 은 아무것도 안 막는다", 72, 804, 26, "bold", AMBER,
               alpha=fade(u, 0.42))
    paste_text(img, "다섯 줄 고치면 100", 72, 866, 25, "semibold", MUTED, alpha=fade(u, 0.54))
    paste_text(img, "지금 0/100 · 보류", 72, 966, 30, "black", RED, alpha=fade(u, 0.66))
    footer()(img)
    return img


def scene_principle(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "메일 한 통은 세 도메인으로 인증된다", 72, 440, 23, "semibold", CYAN)
    paste_text(img, "From 만 맞으면", 66, 476, 42, "black", FG)
    paste_text(img, "된다고 생각한다", 66, 526, 42, "black", RED, alpha=fade(u, 0.12))
    rows = [
        ("From", "booking@mochidental.kr", "사람이 보는 발신자", BLUE),
        ("반송", "bounce@send.mochidental.kr", "MAIL FROM — SPF 가 보는 곳", AMBER),
        ("서명", "d=mochidental.kr", "DKIM 이 보는 곳", GREEN),
    ]
    for index, (label, value, desc, color) in enumerate(rows):
        a = fade(u, 0.18 + index * 0.12)
        y = 600 + index * 92
        rounded(img, (66, y - 10, 846, y + 70), CARD, radius=18, width=2, alpha=int(215 * a))
        paste_text(img, label, 88, y + 2, 22, "black", color, alpha=a)
        paste_text(img, value, 168, y + 2, 22, "bold", (220, 228, 238), alpha=a)
        paste_text(img, desc, 168, y + 34, 19, "semibold", (140, 154, 172), alpha=a)
    a = fade(u, 0.58)
    paste_text(img, "DMARC = 셋이 같은 조직인가", 72, 902, 26, "black", FG, alpha=a)
    paste_text(img, "실패하면 버릴지 — p 의 값", 72, 946, 24, "semibold", MUTED, alpha=a)
    paste_text(img, "정렬이 깨지면 SPF 통과도 실패다", 72, 1004, 24, "bold", (200, 224, 214),
               alpha=fade(u, 0.82))
    footer()(img)
    return img


def scene_measure(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, f"공개 도메인 {DOMAINS}개 · {QUERIES}회 조회 · 실제 메일 {MAIL_COUNT}통",
               72, 440, 21, "semibold", CYAN)
    paste_text(img, "다른 구현과 맞대 봤다", 66, 476, 42, "black", FG)
    rows = [
        ("SPF 판정 대 pyspf", SPF_RESULT, "같은 IP"),
        ("레코드 성립 대 PermError", SPF_STRUCT, "한도·include·문법"),
        ("DMARC 정책 대 checkdmarc", DMARC_AGREE, "p 값"),
        ("실제 메일 파싱 대 mail-parser", MAIL_AGREE, "제목·본문·첨부"),
    ]
    for index, (label, value, note) in enumerate(rows):
        a = fade(u, 0.14 + index * 0.11)
        y = 566 + index * 76
        paste_text(img, label, 72, y, 22, "bold", (206, 216, 228), alpha=a)
        paste_text(img, value, 610, y - 4, 32, "black", GREEN, alpha=a)
        paste_text(img, note, 72, y + 28, 19, "semibold", (132, 146, 164), alpha=a)
    a = fade(u, 0.62)
    rounded(img, (66, 884, 846, 1046), CARD, radius=22, width=2, alpha=int(235 * a))
    paste_text(img, "naver.com 변형 40개를 만들어 실제 DNS 로 확인", 92, 906, 21, "semibold",
               (150, 168, 186), alpha=a)
    paste_text(img, "등록 21", 92, 942, 34, "black", AMBER, alpha=a)
    paste_text(img, "DMARC 로 못 막음", 320, 950, 21, "semibold", MUTED, alpha=a)
    paste_text(img, f"{LOOK_BAD}", 320, 976, 34, "black", RED, alpha=a)
    paste_text(img, "그 도메인에서 내 이름으로 보낼 수 있다", 92, 1022, 21, "semibold",
               (176, 196, 214), alpha=fade(u, 0.8))
    footer()(img)
    return img


def scene_fix(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "고치는 건 다섯 줄", 72, 440, 24, "semibold", CYAN)
    paste_text(img, f"{BEFORE_SCORE} → {AFTER_SCORE}", 66, 474, 76, "black", GREEN)
    paste_text(img, "보류 → 통과", 66, 572, 42, "black", FG, alpha=fade(u, 0.16))
    rows = [
        ("include 2개 + ~all", "include 하나, -all"),
        ("p=none", "p=reject; sp=reject"),
        ("1024비트 · t=y", "2048비트"),
        ("MX→CNAME 1개", "MX 2개 (백업)"),
        ("HTML 만 · 메일 링크 불일치", "text/plain + 같은 도메인 링크"),
        ("mailto 수신거부만", "https + One-Click"),
    ]
    for index, (before, after) in enumerate(rows):
        y = 654 + index * 54
        a = fade(u, 0.22 + index * 0.08)
        paste_text(img, before, 72, y, 20, "semibold", (176, 190, 208), alpha=a)
        paste_text(img, "→", 440, y, 20, "bold", DIM, alpha=a)
        paste_text(img, after, 480, y, 20, "bold", GREEN, alpha=a)
    a = fade(u, 0.84)
    paste_text(img, f"막음 {BEFORE_BLOCKS} → 0 · 주의 {BEFORE_WARNS} → 0", 72, 1010, 26,
               "black", FG, alpha=a)
    paste_text(img, "레코드도 메일도 같이 고친다", 72, 1058, 22, "semibold", MUTED,
               alpha=fade(u, 0.94))
    footer()(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "한계", 72, 440, 24, "semibold", CYAN)
    paste_text(img, "보낸 척하지 않는다", 66, 476, 46, "black", FG)
    paste_text(img, "도착을 보장하지도 않는다", 66, 530, 34, "black", AMBER,
               alpha=fade(u, 0.14))
    rows = [
        "DKIM 서명을 검증하지 않는다 — 키 상태만",
        "받는 쪽 평판·콘텐츠 점수는 모른다",
        "SMTP 로 메일함 존재를 확인하지 않는다",
        "매크로(%{i})는 펴지 않는다 — 못 편다고 말한다",
        "조직 도메인은 접미사 목록 근사다",
        "아무것도 보내지 않고, 레코드도 안 바꾼다",
    ]
    for index, line in enumerate(rows):
        y = 612 + index * 64
        a = fade(u, 0.18 + index * 0.1)
        paste_text(img, "·", 72, y, 30, "black", RED, alpha=a)
        paste_text(img, line, 104, y + 3, 21, "bold", (216, 224, 234), alpha=a)
    paste_text(img, "모르는 것은 통과로 바꾸지 않는다", 72, 1046, 23, "semibold", VIOLET,
               alpha=fade(u, 0.86))
    footer()(img)
    return img


def scene_tools(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "send-guard", 72, 448, 26, "semibold", CYAN)
    paste_text(img, f"규칙 {RULES} · 툴 {TOOLS}", 66, 486, 54, "black", FG)
    paste_text(img, f"테스트 {TESTS} 통과", 66, 556, 36, "black", GREEN, alpha=fade(u, 0.22))
    paste_text(img, "도메인 4 · 메일 2 · 주소 1 · 변형 1 · 게이트 1", 72, 626, 21,
               "semibold", MUTED, alpha=fade(u, 0.42))
    a = fade(u, 0.12)
    rounded(img, (66, 700, 846, 1010), CARD, radius=22, width=2, alpha=int(235 * a))
    rows = ["open_bundle → release_gate", "spf·dmarc·dkim·mx_report",
            "message·alignment_report", "lookalike_report → 사칭 표면"]
    for index, line in enumerate(rows):
        aa = fade(u, 0.16 + index * 0.06)
        paste_text(img, line, 92, 728 + index * 58, 22, "semibold",
                   (186, 202, 220) if index < 3 else GREEN, alpha=aa)
    paste_text(img, "domain.json + emails/ — 읽기만 한다", 92, 964, 20, "semibold",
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
    rnd = random.Random(28)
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
    paste_text(img, "보내기 전에,", 72, 440, 26, "semibold", CYAN)
    paste_text(img, "레코드가 아니라", 66, 482, 48, "black", FG)
    paste_text(img, "도착을 본다", 66, 538, 50, "black", RED)
    paste_text(img, "SPF · DMARC · DKIM · MX · 메일 · 주소", 72, 636, 23, "semibold", GREEN)
    rounded(img, (66, 726, 826, 1006), CARD, radius=22, width=2)
    paste_text(img, "send-guard — 메일 출하 게이트", 90, 748, 21, "semibold", MUTED)
    paste_text(img, "~all 은 스팸함 · p=none 은 보고만", 90, 786, 26, "black", (190, 230, 210))
    paste_text(img, "62 도메인 · 656회 조회 · 57/57 대조", 90, 836, 23, "bold", FG)
    paste_text(img, f"before {BEFORE_SCORE} → after {AFTER_SCORE}", 90, 880, 24, "bold", GREEN)
    paste_text(img, f"규칙 {RULES} · 툴 {TOOLS} · 테스트 {TESTS}", 90, 926, 22, "semibold",
               (150, 180, 200))
    paste_text(img, "Day 28 · 공개 스킬 2개를 섞어 만든 검사 도구", 72, 1042, 23, "semibold", DIM)
    paste_text(img, "레코드가 있다고 메일이 도착하지 않는다", 72, 1088, 22, "semibold", MUTED)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day28.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day28-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day28-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/.tmp-d28/frames28")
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
