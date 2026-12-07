#!/usr/bin/env python3
"""Day 21 릴스 생성기 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                 # frames -> reels-day21.mp4 (오디오는 build_audio.py)
    python3 reels/build_reels.py --frame 1.0     # 한 프레임 미리보기
    python3 reels/build_reels.py --poster        # 커버 이미지만

0.0 ~ 1.6   훅     "빈 값이 배포를 죽인다" — 0 → 36.4% 카운터 (공개 견본 1,606키 중 584 빈칸)
1.6 ~ 5.6   문제   빈 값은 '없음'이 아니라 '빈 문자열' · 코드가 읽는 69키 중 22키가 어디에도 없음
5.6 ~ 9.6   실측   견본 22개: 비밀처럼 보이는 값 17 · URL 자격증명 6 · 공개 접두사 비밀 7 / 18곳 감사 막음 41
9.6 ~ 13.6  고치기 0 → 100 · 막음 22 → 0 · secretKeyRef 불일치 1 → 0
13.6 ~ 16.4 한계   값을 읽지 않음(이름만) · 앱을 띄우지 않음 · 저장소 API 안 부름
16.4 ~ 18.2 도구   규칙 53 · 툴 13 · 테스트 380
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
FONT_DIRS = [HERE / "fonts", HERE.parent.parent / "day-20-cron-guard" / "reels" / "fonts"]
WEIGHTS = {
    "black": "Pretendard-Black.otf",
    "extrabold": "Pretendard-ExtraBold.otf",
    "bold": "Pretendard-Bold.otf",
    "semibold": "Pretendard-SemiBold.otf",
    "medium": "Pretendard-Medium.otf",
}

SAFE_TOP, SAFE_BOTTOM, SAFE_RIGHT_X = 390, 1220, 860

# 실측값 (tools/measure.py, tools/demo.py)
CORPUS_FILES = 22
CORPUS_KEYS = 1606
CORPUS_EMPTY = 584
EMPTY_PCT = CORPUS_EMPTY / CORPUS_KEYS * 100          # 36.4
USED_KEYS = 69
UNDOCUMENTED = 22
SECRET_LIKE, SECRET_FILES = 17, 7
URL_CREDS, URL_FILES = 6, 4
PUBLIC_SECRET, PUBLIC_FILES = 7, 3
AUDIT_BLOCKS = 41
BEFORE_SCORE, AFTER_SCORE = 0, 100
BEFORE_BLOCKS = 22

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
    gd.ellipse((60, 520, 1000, 1380), fill=(14, 30, 34))
    glow = glow.filter(ImageFilter.GaussianBlur(190))
    return Image.blend(img, Image.blend(img, glow, 0.6), 0.5)


BASE = gradient().convert("RGBA")
DARK = BASE.copy()


def dust(img, seed: int = 21) -> Image.Image:
    rnd = random.Random(seed)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(100):
        x, y = rnd.randrange(0, W), rnd.randrange(0, H)
        r = rnd.choice((1, 1, 2))
        a = rnd.randrange(8, 26)
        d.ellipse((x, y, x + r, y + r), fill=(210, 230, 240, a))
    return Image.alpha_composite(img, layer)


def layer_strip(img, y: int, alpha: float = 1.0) -> None:
    """같은 키를 다섯 층이 각자 말한다 — 키 × 층 행렬의 축소판."""
    chips = [(".env.example", 196), (".env", 96), ("compose", 128), ("k8s", 84), ("코드", 84)]
    x = 66
    for label, width in chips:
        rounded(img, (x, y, x + width, y + 52), CARD, radius=15, width=2, alpha=int(230 * alpha))
        layer = text_layer(label, 20, "semibold", (196, 210, 226))
        if alpha < 1.0:
            layer.putalpha(layer.getchannel("A").point(lambda v: int(v * alpha)))
        img.alpha_composite(layer, (int(x + (width - layer.width) / 2), int(y + 14)))
        x += width + 10


def brand(img) -> None:
    w = paste_text(img, "1일 1스킬", 72, 398, 26, "extrabold", GREEN)
    paste_text(img, "Day 21", 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "env-guard · 규칙 53종 · 키 × 층을 세는 도구"):
    def draw(img) -> None:
        rounded(img, (66, 1144, 852, 1198), (17, 23, 31), radius=27, width=0, alpha=235)
        paste_text(img, text, 90, 1158, 22, "semibold", (112, 126, 142))
    return draw


def scene_hook(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, f"공개 견본 {CORPUS_FILES}개 · 키 {CORPUS_KEYS:,}", 72, 442, 25, "semibold", (128, 178, 210))
    paste_text(img, "빈 값이", 66, 480, 62, "black", FG)
    paste_text(img, "배포를 죽인다", 66, 550, 62, "black", AMBER)
    grow = ease_out(u / 0.85)
    paste_text(img, "0 →", 72, 672, 46, "black", DIM)
    paste_text(img, f"{EMPTY_PCT * grow:.1f}%", 196, 662, 60, "black", GREEN)
    paste_text(img, f"견본 키 {CORPUS_EMPTY:,}개가 빈칸", 72, 746, 24, "semibold", MUTED,
               alpha=fade(u, 0.2))
    bar(img, 70, 800, 620, 12, grow * EMPTY_PCT / 100, GREEN, alpha=0.95)
    paste_text(img, "로컬은 되는데 배포에서 죽는 이유", 72, 836, 26, "bold", (196, 210, 224),
               alpha=fade(u, 0.45))
    a = fade(u, 0.55)
    paste_text(img, "같은 키를 다섯 층이 각자 말한다", 72, 906, 22, "semibold", MUTED, alpha=a)
    layer_strip(img, 946, alpha=a)
    paste_text(img, f"배포 점수 {BEFORE_SCORE} → {AFTER_SCORE}", 72, 1032, 24, "bold", GREEN,
               alpha=fade(u, 0.7))
    footer()(img)
    return img


def scene_problem(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "왜 죽는가", 72, 438, 25, "semibold", (128, 178, 210))
    paste_text(img, "빈 값은 '없음'이", 66, 474, 50, "black", FG, alpha=fade(u, 0.0))
    paste_text(img, "아니라 '빈 문자열'", 66, 532, 50, "black", AMBER, alpha=fade(u, 0.12))
    paste_text(img, "os.environ['KEY'] 는 KeyError 를 내지 않는다", 72, 624, 24, "semibold", (198, 208, 222),
               alpha=fade(u, 0.3))
    rows = [("견본이 빈칸", f"{CORPUS_EMPTY:,} / {CORPUS_KEYS:,}", EMPTY_PCT, AMBER, 0.45, 706),
            ("코드가 읽는데 문서에 없음", f"{UNDOCUMENTED} / {USED_KEYS}", UNDOCUMENTED / USED_KEYS * 100, RED, 0.75, 806)]
    for label, value, pct, color, start, y in rows:
        a = fade(u, start)
        paste_text(img, label, 72, y, 24, "semibold", MUTED, alpha=a)
        paste_text(img, value, 598, y - 6, 26, "bold", color, alpha=a)
        bar(img, 70, y + 40, 720, 12, (pct / 100) * ease_out((u - start) / 0.5), color, alpha=a)
        paste_text(img, f"{pct:.1f}%", 72, y + 58, 20, "semibold", DIM, alpha=a)
    paste_text(img, "앱은 빈 값으로 뜬다 — 로그에는 아무 일도 없다", 72, 978, 26, "bold", GREEN,
               alpha=fade(u, 1.05))
    paste_text(img, "`KEY=` 를 지우면 KeyError, 남기면 빈 값", 72, 1040, 23, "semibold", DIM,
               alpha=fade(u, 1.2))
    footer()(img)
    return img


def scene_corpus(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "공개 자료 실측", 72, 438, 25, "semibold", (128, 178, 210))
    paste_text(img, "견본 22개에서", 66, 474, 44, "black", FG, alpha=fade(u, 0.0))
    rows = [(f"비밀처럼 보이는 값    {SECRET_LIKE} · {SECRET_FILES}파일", RED, 0.25),
            (f"URL 안 자격증명       {URL_CREDS} · {URL_FILES}파일", AMBER, 0.42),
            (f"공개 접두사 비밀       {PUBLIC_SECRET} · {PUBLIC_FILES}파일", VIOLET, 0.59)]
    for index, (text, color, start) in enumerate(rows):
        a = fade(u, start)
        y = 570 + index * 66
        paste_text(img, "·", 72, y, 34, "black", color, alpha=a)
        paste_text(img, text, 104, y + 6, 25, "bold", (216, 224, 234), alpha=a)
    a = fade(u, 0.8)
    rounded(img, (66, 790, 800, 902), CARD, radius=22, width=2, alpha=int(235 * a))
    paste_text(img, "작은 저장소 18곳 감사", 90, 812, 21, "semibold", MUTED, alpha=a)
    paste_text(img, f"막음 {AUDIT_BLOCKS}건", 88, 844, 40, "black", RED, alpha=a)
    paste_text(img, "절반 가까운 저장소가 같은 상태", 300, 862, 21, "semibold", DIM, alpha=a)
    paste_text(img, "값은 가린 채 종류만 셉니다", 72, 950, 26, "bold", (190, 214, 236),
               alpha=fade(u, 1.0))
    paste_text(img, "중복 키·export 0건 — 문법은 깨끗했다", 72, 1022, 23, "semibold", DIM,
               alpha=fade(u, 1.12))
    footer()(img)
    return img


def scene_fix(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "고치면", 72, 438, 25, "semibold", (128, 178, 210))
    paste_text(img, f"{BEFORE_SCORE} → {AFTER_SCORE}", 66, 472, 76, "black", GREEN, alpha=fade(u, 0.0))
    paste_text(img, "보류 → 통과", 66, 570, 44, "black", FG, alpha=fade(u, 0.22))
    rows = [("막음", f"{BEFORE_BLOCKS} → 0"),
            ("공개 접두사 비밀", "1 → 0"),
            ("secretKeyRef 불일치", "1 → 0"),
            ("환경변수 통째 출력", "print → 마스킹")]
    for index, (label, value) in enumerate(rows):
        y = 662 + index * 72
        a = fade(u, 0.45 + index * 0.16)
        paste_text(img, label, 72, y + 6, 24, "semibold", MUTED, alpha=a)
        paste_text(img, value, 520, y, 26, "bold", FG, alpha=a)
    a = fade(u, 0.5)
    paste_text(img, "전", 72, 962, 21, "semibold", DIM, alpha=a)
    bar(img, 120, 968, 520, 12, 0.012, RED, alpha=a)
    paste_text(img, "0", 654, 958, 22, "black", RED, alpha=a)
    a = fade(u, 0.85)
    paste_text(img, "후", 72, 1002, 21, "semibold", DIM, alpha=a)
    bar(img, 120, 1008, 520, 12, AFTER_SCORE / 100, GREEN, alpha=a)
    paste_text(img, "100", 654, 998, 22, "black", GREEN, alpha=a)
    paste_text(img, "파일은 안 고친다 — 행렬로 보여 준다", 72, 1060, 26, "bold", AMBER,
               alpha=fade(u, 1.05))
    footer()(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "한계", 72, 438, 25, "semibold", (128, 178, 210))
    paste_text(img, "모르는 것을", 66, 474, 50, "black", FG)
    paste_text(img, "통과로 바꾸지 않는다", 66, 532, 44, "black", AMBER, alpha=fade(u, 0.15))
    rows = ["값을 읽지 않음 — 키 이름만",
            "앱을 띄우지 않음 — 런타임은 모름",
            "저장소 API 안 부름 — 목록만",
            "정규식 — 동적 키는 따로 알림"]
    for index, line in enumerate(rows):
        y = 640 + index * 84
        a = fade(u, 0.3 + index * 0.18)
        paste_text(img, "·", 72, y, 34, "black", RED, alpha=a)
        paste_text(img, line, 104, y + 4, 26, "bold", (216, 224, 234), alpha=a)
    paste_text(img, "값이 섞인 목록은 읽기를 거부합니다", 72, 1000, 24, "semibold", VIOLET,
               alpha=fade(u, 1.05))
    footer()(img)
    return img


def scene_tools(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "env-guard", 72, 448, 26, "semibold", (128, 178, 210))
    paste_text(img, "규칙 53 · 툴 13", 66, 486, 62, "black", FG, alpha=fade(u, 0.0))
    paste_text(img, "테스트 380", 66, 574, 46, "black", GREEN, alpha=fade(u, 0.28))
    paste_text(img, "열고 · 세고 · 견주고 · 내보낸다", 72, 664, 27, "semibold", MUTED,
               alpha=fade(u, 0.55))
    a = fade(u, 0.72)
    rounded(img, (66, 748, 800, 1044), CARD, radius=22, width=2, alpha=int(235 * a))
    rows = ["open_project → check", "key_matrix → key_detail",
            "store_compare → export", "compare_projects → rules"]
    for index, line in enumerate(rows):
        aa = fade(u, 0.78 + index * 0.06)
        paste_text(img, line, 92, 772 + index * 52, 23, "semibold",
                   (186, 202, 220) if index < 3 else GREEN, alpha=aa)
    a = fade(u, 1.0)
    paste_text(img, "값은 출력하지 않는다 · 새 파일에만 쓴다", 92, 992, 20, "semibold", (140, 156, 174),
               alpha=a)
    footer()(img)
    return img


def scene_loop(u: float) -> Image.Image:
    return scene_hook(9.9)  # 훅과 완전히 같은 화면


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
    rnd = random.Random(21)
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
    paste_text(img, "이 앱이 무엇을", 66, 480, 62, "black", FG)
    paste_text(img, "채워야 뜨는가", 66, 550, 62, "black", AMBER)
    paste_text(img, "키 × 층 행렬 · 규칙 53종", 72, 660, 26, "semibold", GREEN)
    rounded(img, (66, 750, 800, 966), CARD, radius=22, width=2)
    paste_text(img, "env-guard — 공개 견본 22개 실측", 90, 772, 22, "semibold", MUTED)
    paste_text(img, "빈칸 36.4%", 90, 808, 46, "black", (190, 230, 210))
    paste_text(img, "코드가 읽는 69키 중 22키가 어디에도 없다", 90, 872, 21, "semibold", (150, 180, 200))
    paste_text(img, "before 0 → after 100", 90, 906, 24, "bold", GREEN)
    paste_text(img, "Day 21 · 공개 스킬 2개를 섞어 만든 검사 도구", 72, 1000, 24, "semibold", DIM)
    paste_text(img, "같은 키를 다섯 층이 각자 말한다", 72, 1056, 22, "semibold", MUTED)
    layer_strip(img, 1096)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day21.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day21-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day21-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/.tmp-day21/frames21")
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
