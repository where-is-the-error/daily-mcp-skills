#!/usr/bin/env python3
"""Day 25 릴스 생성기 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                 # frames -> reels-day25.mp4 (오디오는 build_audio.py)
    python3 reels/build_reels.py --frame 1.0     # 한 프레임 미리보기
    python3 reels/build_reels.py --poster        # 커버 이미지

0.0 ~ 1.6   훅     "문법은 맞는데 / 파드가 0개" + 0 → 100 점수
1.6 ~ 5.6   원리   적용이 보는 세 겹 — 스키마 · 배선 · 순서
5.6 ~ 9.6   실측   공개 12프로젝트 181문서 · validate 181 대조 · 변이 13/13
9.6 ~ 13.6  고치기 25 → 100 · 막음 10 → 0
13.6 ~ 16.4 한계   클러스터에 있는 것 · Helm 렌더 · 실제 실행은 모른다
16.4 ~ 18.2 도구   규칙 89 · 툴 17 · 테스트 270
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
FONT_DIRS = [HERE / "fonts", HERE.parent.parent / "day-24-i18n-guard" / "reels" / "fonts"]
WEIGHTS = {
    "black": "Pretendard-Black.otf",
    "extrabold": "Pretendard-ExtraBold.otf",
    "bold": "Pretendard-Bold.otf",
    "semibold": "Pretendard-SemiBold.otf",
    "medium": "Pretendard-Medium.otf",
}

SAFE_TOP, SAFE_BOTTOM, SAFE_RIGHT_X = 390, 1220, 860

# 실측값 (work/measure-report.json · 2026-12-11)
PROJECTS, FILES, DOCS, MEGABYTES = 12, 16, 181, 6.63
KV_DOCS, KV_BOTH, KV_ONLY_US, KV_ONLY_KV = 181, 1, 0, 0
MUTATIONS, DETECTED = 13, 13
BEFORE_SCORE, AFTER_SCORE = 25, 100
BEFORE_BLOCKS, BEFORE_WARNS, BEFORE_INFOS = 10, 16, 14
BEFORE_FINDINGS = 40
RULES, TOOLS, TESTS = 89, 17, 270
RULES_HIT = 22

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
    gd.ellipse((60, 520, 1000, 1380), fill=(12, 28, 32))
    glow = glow.filter(ImageFilter.GaussianBlur(190))
    return Image.blend(img, Image.blend(img, glow, 0.6), 0.5)


BASE = gradient().convert("RGBA")
DARK = BASE.copy()


def dust(img, seed: int = 25) -> Image.Image:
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
    paste_text(img, "Day 25", 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "k8s-guard · 규칙 89 → 적용 전에 결과를 본다"):
    def draw(img) -> None:
        rounded(img, (66, 1144, 852, 1198), (17, 23, 31), radius=27, width=0, alpha=235)
        paste_text(img, text, 90, 1158, 22, "semibold", (112, 126, 142))
    return draw


def scene_hook(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, f"공개 매니페스트 {DOCS}문서 실측", 72, 442, 25, "semibold", (128, 178, 210))
    paste_text(img, "문법은 맞는데", 66, 478, 54, "black", FG)
    paste_text(img, "파드가 0개", 66, 540, 54, "black", AMBER)
    grow = ease_out(u / 0.75)
    paste_text(img, "0 →", 72, 636, 42, "black", DIM)
    paste_text(img, f"{int(100 * grow):>3}", 186, 628, 60, "black", GREEN)
    paste_text(img, "고친 뒤 점수", 360, 650, 26, "semibold", MUTED, alpha=fade(u, 0.2))
    bar(img, 70, 732, 620, 12, grow, GREEN, alpha=0.95)
    paste_text(img, "YAML 은 맞다. selector 가", 72, 772, 26, "bold", (200, 216, 232),
               alpha=fade(u, 0.3))
    paste_text(img, "파드 레이블과 안 맞을 뿐", 72, 810, 26, "bold", (200, 216, 232),
               alpha=fade(u, 0.38))
    paste_text(img, "Endpoints 0개 → 503", 72, 866, 25, "semibold", MUTED, alpha=fade(u, 0.5))
    paste_text(img, "배포 게이트 25/100 · 보류", 72, 960, 30, "black", RED,
               alpha=fade(u, 0.64))
    footer()(img)
    return img


def scene_principle(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "적용이 보는 건 문법이 아니다", 72, 440, 25, "semibold", (128, 178, 210))
    paste_text(img, "세 겹을 본다", 66, 476, 46, "black", FG)
    rows = [
        ("스키마", "selector 불일치 · 없는 apiVersion", RED, 0.16),
        ("배선", "targetPort · ConfigMap 키 · PVC", BLUE, 0.34),
        ("순서", "CRD 뒤의 CR · 늦은 Namespace", VIOLET, 0.52),
    ]
    for index, (label, desc, color, start) in enumerate(rows):
        a = fade(u, start)
        y = 566 + index * 80
        rounded(img, (66, y, 206, y + 54), CARD, radius=14, width=2, alpha=int(235 * a))
        paste_text(img, label, 92, y + 11, 24, "extrabold", color, alpha=a)
        paste_text(img, desc, 230, y + 13, 24, "semibold", (206, 216, 228), alpha=a)
    a = fade(u, 0.68)
    rounded(img, (66, 822, 846, 984), CARD, radius=22, width=2, alpha=int(235 * a))
    paste_text(img, "maxUnavailable: 2 · replicas: 2", 92, 844, 22, "semibold", (170, 186, 202), alpha=a)
    paste_text(img, "업데이트 때 전부 내려간다", 92, 880, 31, "black", RED, alpha=a)
    paste_text(img, "PDB minAvailable 2 · replicas 1", 92, 926, 20, "semibold", (150, 168, 186), alpha=a)
    paste_text(img, "드레인이 영원히 안 끝난다", 92, 954, 20, "bold", AMBER, alpha=a)
    paste_text(img, "문서가 아니라 결과를 본다", 72, 1026, 26, "bold", (200, 224, 214),
               alpha=fade(u, 0.9))
    footer()(img)
    return img


def scene_measure(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "공개 매니페스트로 돌렸다", 72, 440, 25, "semibold", (128, 178, 210))
    paste_text(img, f"{PROJECTS}개 프로젝트", 66, 476, 48, "black", FG)
    paste_text(img, f"{FILES}파일 · {DOCS}문서 · {MEGABYTES}MB", 72, 536, 23, "semibold", MUTED,
               alpha=fade(u, 0.1))
    a = fade(u, 0.22)
    rounded(img, (66, 596, 846, 748), CARD, radius=22, width=2, alpha=int(235 * a))
    paste_text(img, "kubernetes-validate 대조", 92, 616, 21, "semibold", (150, 168, 186), alpha=a)
    paste_text(img, f"{KV_DOCS}문서 · 어긋난 판정 {KV_ONLY_US + KV_ONLY_KV}개", 92, 646, 28, "black", GREEN,
               alpha=a)
    paste_text(img, "둘 다 오류 1 (selector 없음)", 92, 700, 20, "semibold", (150, 168, 186), alpha=a)
    paste_text(img, f"우리만 잡은 것 {KV_ONLY_US}", 410, 698, 22, "bold", GREEN, alpha=a)
    a = fade(u, 0.48)
    paste_text(img, "변이 13종을 심었다", 72, 772, 24, "semibold", (128, 178, 210), alpha=a)
    rows = [
        ("selector 비움", "selector-empty", RED),
        ("probe 이름 포트 없음", "probe-port-missing", AMBER),
        ("ConfigMap 참조 없음", "configmap-ref-missing", BLUE),
        ("Service selector 어긋남", "service-selector-matches-nothing", VIOLET),
    ]
    for index, (who, what, color) in enumerate(rows):
        aa = fade(u, 0.54 + index * 0.09)
        y = 814 + index * 56
        paste_text(img, who, 72, y + 4, 21, "bold", color, alpha=aa)
        paste_text(img, what, 372, y, 21, "semibold", (206, 216, 228), alpha=aa)
    paste_text(img, f"{DETECTED}/{MUTATIONS} 탐지 · 놓친 변이 0", 72, 1052, 24, "black", GREEN,
               alpha=fade(u, 0.9))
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
        ("막음", f"{BEFORE_BLOCKS} → 0"),
        ("주의", f"{BEFORE_WARNS} → 0"),
        ("참고", f"{BEFORE_INFOS} → 0"),
        ("걸린 것", f"{BEFORE_FINDINGS} → 0"),
        ("고친 것", "selector · targetPort · PDB"),
    ]
    for index, (label, value) in enumerate(rows):
        y = 664 + index * 62
        a = fade(u, 0.36 + index * 0.1)
        paste_text(img, label, 72, y + 6, 22, "semibold", MUTED, alpha=a)
        paste_text(img, value, 300, y, 24, "bold", FG if index < 4 else AMBER, alpha=a)
    a = fade(u, 0.62)
    paste_text(img, "전", 72, 1002, 21, "semibold", DIM, alpha=a)
    bar(img, 120, 1008, 480, 12, BEFORE_SCORE / 100, RED, alpha=a)
    paste_text(img, str(BEFORE_SCORE), 614, 998, 22, "black", RED, alpha=a)
    a = fade(u, 0.84)
    paste_text(img, "후", 72, 1042, 21, "semibold", DIM, alpha=a)
    bar(img, 120, 1048, 480, 12, AFTER_SCORE / 100, GREEN, alpha=a)
    paste_text(img, "100", 614, 1038, 22, "black", GREEN, alpha=a)
    paste_text(img, "기계는 재기만 한다 — 적용은 사람이", 72, 1094, 24, "bold", AMBER,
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
        "클러스터에 이미 있는 Namespace·CRD",
        "Helm·Kustomize 렌더 결과 (안 함)",
        "애드미션 웹훅·오퍼레이터가 만드는 것",
        "실제 스케줄·이미지 실행·헬스",
        "아무것도 적용·수정하지 않는다",
    ]
    for index, line in enumerate(rows):
        y = 636 + index * 76
        a = fade(u, 0.18 + index * 0.12)
        paste_text(img, "·", 72, y, 34, "black", RED, alpha=a)
        paste_text(img, line, 104, y + 4, 24, "bold", (216, 224, 234), alpha=a)
    paste_text(img, "묶음에 없다 ≠ 클러스터에 없다", 72, 1060, 23, "semibold", VIOLET,
               alpha=fade(u, 0.82))
    footer()(img)
    return img


def scene_tools(u: float) -> Image.Image:
    img = DARK.copy()
    brand(img)
    paste_text(img, "k8s-guard", 72, 448, 26, "semibold", (128, 178, 210))
    paste_text(img, f"규칙 {RULES} · 툴 {TOOLS}", 66, 486, 62, "black", FG, alpha=fade(u, 0.0))
    paste_text(img, f"테스트 {TESTS}", 66, 574, 46, "black", GREEN, alpha=fade(u, 0.28))
    paste_text(img, f"공개 181문서에서 규칙 {RULES_HIT}종이 실제로 걸렸다", 72, 664, 23,
               "semibold", MUTED, alpha=fade(u, 0.5))
    a = fade(u, 0.12)
    rounded(img, (66, 742, 846, 1048), CARD, radius=22, width=2, alpha=int(235 * a))
    rows = ["open_bundle → release_gate", "network_report → workload_report",
            "compare_bundles (selector·PVC)", "apply_order → overview"]
    for index, line in enumerate(rows):
        aa = fade(u, 0.16 + index * 0.05)
        paste_text(img, line, 92, 768 + index * 56, 23, "semibold",
                   (186, 202, 220) if index < 3 else GREEN, alpha=aa)
    paste_text(img, "yaml · json · multi-doc · List", 92, 996, 20, "semibold",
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
    rnd = random.Random(25)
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
    paste_text(img, "적용 전에,", 72, 440, 27, "semibold", (128, 178, 210))
    paste_text(img, "문법이 아니라", 66, 482, 56, "black", FG)
    paste_text(img, "결과를 본다", 66, 546, 56, "black", AMBER)
    paste_text(img, "배선 · 참조 · 순서 · 업데이트", 72, 650, 25, "semibold", GREEN)
    rounded(img, (66, 740, 826, 1010), CARD, radius=22, width=2)
    paste_text(img, "k8s-guard — 공개 매니페스트 실측", 90, 762, 21, "semibold", MUTED)
    paste_text(img, f"{DOCS}문서 · {MEGABYTES}MB 대조", 90, 800, 40, "black", (190, 230, 210))
    paste_text(img, f"validate 의견 차이 {KV_ONLY_US + KV_ONLY_KV} · 변이 {DETECTED}/{MUTATIONS}",
               90, 862, 20, "semibold", (150, 180, 200))
    paste_text(img, f"before {BEFORE_SCORE} → after {AFTER_SCORE}", 90, 904, 24, "bold", GREEN)
    paste_text(img, "Day 25 · 공개 스킬 2개를 섞어 만든 검사 도구", 72, 1044, 23, "semibold", DIM)
    paste_text(img, "문법은 맞는데 파드가 0개", 72, 1090, 23, "semibold", MUTED)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day25.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day25-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day25-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/.tmp-day25/frames25")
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
