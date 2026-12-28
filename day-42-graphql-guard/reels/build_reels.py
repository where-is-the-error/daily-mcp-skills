#!/usr/bin/env python3
"""Day 42 릴스 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                # 프레임 → reels-day42.mp4
    python3 reels/build_reels.py --frame 3.2    # 한 프레임 미리보기
    python3 reels/build_reels.py --poster       # 커버 이미지

0.0 ~ 1.6   훅     "스키마가 맞다고?" / "쿼리는 터진다" + 판정 0 → 100 (첫 프레임부터)
1.6 ~ 5.6   원리   스키마(54) · 문서(41) · 비용(11) · 기준선(26) + 정책(5)
5.6 ~ 9.6   실측   공개 스키마 3종 · GitLab 쿼리 1,216개 · 2.86초 · graphql-core 1,214/1,215
9.6 ~ 13.6  위험   깊이 15 · 비용 640,206,359,793 · 별칭 14 · introspection · breaking 17
13.6 ~ 16.4 고치기 before 0/100 → after 100/100 · 해결 63종 · 자동 6개 → 막음 47→41
16.4 ~ 18.2 한계   판정하지 않는 것 · 규칙 137 · 툴 22 · 테스트 207
18.2 ~ 20.5 루프   첫 화면과 **같은 프레임**으로 돌아간다

Safe Zone: 상단 20%(y 0~384), 하단 35%(y 1250~1920), 우측 버튼(x 860~1080, y 900~1920)에는
문구·그래픽을 두지 않는다. 모든 문구는 y 390~1220, y>900 이면 x+폭<=860 — `guard()` 가 강제한다.
"""

from __future__ import annotations

import argparse
import math
import random
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1080, 1920
FPS = 30
DUR = 20.5

INK = (6, 9, 14)
FG = (238, 242, 248)
MUTED = (150, 160, 176)
DIM = (98, 108, 124)
GREEN = (62, 220, 151)
RED = (255, 92, 78)
AMBER = (255, 191, 92)
BLUE = (104, 168, 255)
CYAN = (112, 222, 232)
CARD = (17, 23, 33)
EDGE = (44, 56, 72)

HERE = Path(__file__).resolve().parent
BASE_DIR = HERE.parent
FONT_DIRS = [HERE / "fonts", Path("/workspace/videos/ai-hype/fonts"),
             BASE_DIR.parent / "day-31-font-guard" / "reels" / "fonts",
             BASE_DIR.parent / "day-25-k8s-guard" / "reels" / "fonts"]
WEIGHTS = {
    "black": "Pretendard-Black.otf",
    "extrabold": "Pretendard-ExtraBold.otf",
    "bold": "Pretendard-Bold.otf",
    "semibold": "Pretendard-SemiBold.otf",
    "medium": "Pretendard-Medium.otf",
}

SAFE_TOP, SAFE_BOTTOM, SAFE_RIGHT_X = 390, 1220, 860

# 실측값 (work/corpus-report.json · work/crosscheck.json, 2026-12-28 KST)
RULES_TOTAL = 137
R_SCHEMA, R_DESIGN, R_OP, R_COST, R_DIFF, R_POLICY = 33, 21, 41, 11, 26, 5
R_BLOCK, R_WARN, R_NOTE, R_HOLD = 96, 28, 12, 1
TOOLS, TESTS = 22, 207
BEFORE_SCORE, AFTER_SCORE = 0, 100
BEFORE_BLOCK, BEFORE_WARN, BEFORE_NOTE = 47, 40, 21
AFTER_NOTE, RESOLVED_RULES, RESOLVED_FINDINGS = 9, 63, 99
AUTO_CHANGES, AUTO_BLOCK, AUTO_WARN, AUTO_RESOLVED_KINDS, AUTO_RESOLVED_FINDINGS = 6, 41, 39, 6, 7
DIFF_BREAKING, DIFF_DANGEROUS, DIFF_COMPATIBLE = 17, 1, 9
FEED_DEPTH, FEED_COST, FEED_LIST = 15, 640206359793, 4
GH_T, GH_F, GL_T, GL_F, SA_T, SA_F = 1869, 8550, 4969, 21504, 1471, 6422
OPS_FILES, OPS_PARSED, OPS_COUNT, AUDIT_MS = 1216, 1215, 1017, 2861
DEPTH_MED, DEPTH_MAX, COST_MED, COST_P90, COST_MAX, INTROSPECTION_OPS = 3, 12, 22, 992, 3147049, 2
XC_DEFS, XC_SDL, XC_VALID, XC_VALID_TOTAL = 3, 62, 1214, 1215
TOP_NOPAG, TOP_LISTNULL, TOP_NOSLICE, TOP_DEPRECATED = 1455, 1410, 1248, 987

_font_cache: dict[tuple[int, str], ImageFont.FreeTypeFont] = {}


def font(size: int, weight: str = "bold") -> ImageFont.FreeTypeFont:
    key = (size, weight)
    if key not in _font_cache:
        path = None
        for folder in FONT_DIRS:
            candidate = folder / WEIGHTS.get(weight, WEIGHTS["bold"])
            if candidate.exists():
                path = candidate
                break
        if path is None:
            path = Path("/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf")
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


def text_width(s: str, size: int, weight: str = "bold") -> int:
    return int(font(size, weight).getlength(s))


def fit_size(s: str, weight: str, max_width: float, start: int = 26, floor: int = 14) -> int:
    size = start
    while size > floor and text_width(s, size, weight) > max_width:
        size -= 1
    return size


def fitted(img, s, x, y, max_width, start, weight="semibold", fill=MUTED, alpha=1.0):
    size = fit_size(s, weight, max_width, start=start)
    return paste_text(img, s, x, y, size, weight, fill, alpha)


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
        d.line((0, y, W, y), fill=(shade - 2, shade + 4, shade + 4))
    glow = Image.new("RGB", (W, H), (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((60, 520, 1000, 1380), fill=(12, 22, 34))
    gd.ellipse((240, 700, 760, 1180), fill=(8, 16, 30))
    glow = glow.filter(ImageFilter.GaussianBlur(190))
    return Image.blend(img, Image.blend(img, glow, 0.6), 0.5)


BASE = gradient().convert("RGBA")


def dust(img, seed: int = 42) -> Image.Image:
    rnd = random.Random(seed)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(110):
        x, y = rnd.randrange(0, W), rnd.randrange(0, H)
        r = rnd.choice((1, 1, 2))
        a = rnd.randrange(8, 26)
        d.ellipse((x, y, x + r, y + r), fill=(214, 232, 236, a))
    return Image.alpha_composite(img, layer)


def brand(img, day: str = "Day 42") -> None:
    w = paste_text(img, "1일 1스킬", 72, 398, 26, "extrabold", GREEN)
    paste_text(img, day, 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "graphql-guard · 배포 전에 읽는다"):
    def draw(img) -> None:
        rounded(img, (66, 1144, 852, 1198), (17, 23, 31), radius=27, width=0, alpha=235)
        paste_text(img, text, 90, 1158, 22, "semibold", (112, 126, 142))
    return draw


def badge(img, x, y, text, color, fill=None, size=24):
    width = int(font(size, "bold").getlength(text)) + 44
    if y > 900 and x + width > SAFE_RIGHT_X:
        raise ValueError(f"badge 침범: {text} {x}+{width}")
    rounded(img, (x, y, x + width, y + size + 26), fill or (22, 28, 38),
            radius=(size + 26) // 2, width=2, alpha=245, outline=tuple(color))
    paste_text(img, text, x + 22, y + 12, size, "bold", color)
    return width


# ------------------------------------------------------------------ 장면들
def scene_hook(u: float = 1.0) -> Image.Image:
    """첫 프레임부터 결론과 0→100 결과가 같이 보인다. 루프는 이 프레임 그대로."""
    img = dust(BASE.copy(), seed=42)
    brand(img)
    paste_text(img, '"스키마가 맞다고?"', 72, 446, 36, "bold", MUTED)
    paste_text(img, "쿼리는 터진다", 68, 490, 54, "black", FG)
    paste_text(img, "깊이 15 · 비용 6402억 · 별칭 14 — 한 줄 쿼리", 72, 572, 22, "bold", RED)
    rounded(img, (72, 636, 944, 880), (15, 21, 30), radius=26, width=2, alpha=240, outline=EDGE)
    paste_text(img, "판정", 96, 652, 24, "bold", MUTED)
    paste_text(img, "0", 96, 686, 72, "black", RED)
    paste_text(img, "100", 632, 686, 72, "black", GREEN)
    arrow_x = 96 + text_width("0", 72, "black") + 26
    d = ImageDraw.Draw(img)
    d.line((arrow_x, 726, 596, 726), fill=MUTED + (220,), width=6)
    d.polygon([(608, 726), (586, 712), (586, 740)], fill=MUTED + (220,))
    bar(img, 96, 780, 760, 26, 1.0, GREEN)
    paste_text(img, f"before 0/100 보류 → after 100/100 통과 · 규칙 {RESOLVED_RULES}종 해결", 96, 826, 23, "semibold", FG)
    badge(img, 72, 906, "네트워크 없음 · 실행 없음", CYAN)
    fitted(img, f"규칙 {RULES_TOTAL}종 · 공개 오퍼레이션 {OPS_FILES:,}개 실측", 72, 972, 780, 24, "semibold", MUTED)
    fitted(img, f"graphql-core 검증 {XC_VALID:,}/{XC_VALID_TOTAL:,} 일치 · 스키마 {XC_DEFS}/{XC_DEFS} 수치 일치",
           72, 1012, 780, 22, "bold", FG)
    footer()(img)
    return img


def scene_principle(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=43)
    brand(img)
    paste_text(img, "안전은 네 곳에서", 72, 438, 34, "black", FG, alpha=fade(u, 0))
    paste_text(img, "본다 — 스키마 · 문서 · 비용 · 기준선", 72, 480, 42, "black", GREEN, alpha=fade(u, 0.08))
    paste_text(img, "schema.graphql · operations/ · baseline.graphql · policy.json 한 묶음", 72, 540, 20, "semibold", MUTED,
               alpha=fade(u, 0.14))
    rows = [
        ("#1 스키마", f"SDL 직접 파싱 · 구조 {R_SCHEMA} + 설계 {R_DESIGN}종 · 인터페이스 공변", AMBER),
        ("#2 문서", f"필드·인자·값·변수·fragment 검증 {R_OP}종 · 묶음 전체 fragment 공유", CYAN),
        ("#3 비용", f"깊이 · 정적 비용 · 별칭 · 목록 한도 · 목록 4단 · introspection ({R_COST}종)", GREEN),
        ("#4 기준선", f"breaking/dangerous/compatible {R_DIFF}종 · 출력 공변 · 입력 반공변", BLUE),
    ]
    for index, (label, fact, color) in enumerate(rows):
        top = 578 + index * 66
        a = fade(u, 0.2 + index * 0.09)
        rounded(img, (72, top, 944, top + 58), (18, 25, 34), radius=18, width=2,
                alpha=int(235 * a), outline=tuple(color))
        paste_text(img, label, 92, top + 17, 20, "extrabold", color, alpha=a)
        size = fit_size(fact, "semibold", 944 - 232 - 20, start=19)
        paste_text(img, fact, 236, top + 18, size, "semibold", FG, alpha=a)
    a3 = fade(u, 0.56)
    paste_text(img, "검증은 graphql-core 와 1,214/1,215 일치", 72, 852, 26, "bold", FG, alpha=a3)
    paste_text(img, "변수 타입 · 값 타입 · 디렉티브 · fragment 순환 · 응답 이름 병합", 72, 890, 20, "semibold", CYAN, alpha=a3)
    a4 = fade(u, 0.68)
    rounded(img, (72, 924, 852, 1060), (18, 26, 34), radius=20, width=2, alpha=int(230 * a4))
    paste_text(img, "정책 기본값: 깊이 7 · 비용 1000 · 별칭 12/20 · 루트 10 · 목록 100", 96, 940, 20, "semibold", FG, alpha=a4)
    paste_text(img, " 목록 크기를 안 주면 default_list_size 10 으로 추정하고 표시", 96, 974, 20, "semibold", FG, alpha=a4)
    paste_text(img, "기본값 없는 변수 슬라이싱은 참고(note)로 남긴다", 96, 1008, 20, "semibold", AMBER, alpha=a4)
    footer()(img)
    return img


def scene_measure(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=44)
    brand(img)
    paste_text(img, "공개 스키마·쿼리를 읽었다", 72, 442, 38, "black", FG, alpha=fade(u, 0))
    paste_text(img, "2026-12-28 · GitHub·GitLab·Saleor·graphql-inspector·hive 픽스처 · 원문은 저장소에 안 넣음",
               72, 496, 17, "semibold", MUTED, alpha=fade(u, 0.08))
    rows = [
        (f"GitHub {GH_T:,}타입", f"필드 {GH_F:,} · 구조 오류 0 · 설계 주의 539 (타입 1.5MB · 0.49초)", GREEN),
        (f"GitLab {GL_T:,}타입", f"필드 {GL_F:,} · 구조 오류 0 · 설계 주의 4,292 (4.3MB · 1.51초)", GREEN),
        (f"Saleor {SA_T:,}타입", f"필드 {SA_F:,} · 구조 오류 0 · 설계 주의 2,857 · 참고 1,758", GREEN),
        (f"쿼리 {OPS_FILES:,}개", f"파싱 {OPS_PARSED:,} · 오퍼레이션 {OPS_COUNT:,} · 감사 2.86초 · 47규칙", AMBER),
        ("지표", f"깊이 중앙 {DEPTH_MED}·최대 {DEPTH_MAX} · 비용 중앙 {COST_MED}·p90 {COST_P90}·최대 {COST_MAX:,}", CYAN),
        ("상위 적중", f"페이지네이션 없음 {TOP_NOPAG:,} · [Type!]! {TOP_LISTNULL:,} · 슬라이싱 없음 {TOP_NOSLICE:,} · deprecated {TOP_DEPRECATED}", AMBER),
    ]
    for index, (label, value, color) in enumerate(rows):
        top = 532 + index * 44
        a = fade(u, 0.10 + index * 0.05)
        paste_text(img, label, 72, top + 5, 17, "semibold", MUTED, alpha=a)
        size = fit_size(value, "bold", 944 - 196, start=18)
        paste_text(img, value, 214, top, size, "bold", color, alpha=a)
    a2 = fade(u, 0.42)
    rounded(img, (72, 812, 852, 1030), CARD, radius=22, width=2, alpha=int(235 * a2))
    paste_text(img, "독립 구현 대조 — graphql-core 3.3.2", 96, 826, 19, "semibold", MUTED, alpha=a2)
    paste_text(img, f"SDL 파싱 {XC_SDL}/{XC_SDL} · 스키마 수치 {XC_DEFS}/{XC_DEFS} 완전 일치", 96, 858, 22, "extrabold", FG, alpha=a2)
    paste_text(img, f"검증 판정 {XC_VALID:,}/{XC_VALID_TOTAL:,} 일치 (99.92%) · 파싱 {OPS_FILES:,}/{OPS_FILES:,}", 96, 894, 20, "semibold", CYAN, alpha=a2)
    fitted(img, "불일치 1건 = graphql-core 자체의 introspection 깊이 가드 (사양 규칙 아님)", 96, 928, 756, 19, "semibold", AMBER, alpha=a2)
    fitted(img, f"introspection 쿼리 {INTROSPECTION_OPS}편 · 별칭 합계 348 · fragment 공유로 unknown 691→1", 96, 962, 756, 19, "semibold", FG, alpha=a2)
    fitted(img, "브레이킹 픽스처 7쌍 모두 breaking>0 · 호환 픽스처 3쌍 모두 breaking 0", 96, 996, 756, 19, "bold", GREEN, alpha=a2)
    footer()(img)
    return img


def scene_danger(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=45)
    brand(img)
    paste_text(img, "쿼리 한 줄이 서버를 멈춘다", 72, 426, 38, "black", FG, alpha=fade(u, 0))
    cards = [
        ("feed(first: 999999) { … }", f"깊이 {FEED_DEPTH} · 목록 {FEED_LIST}단 → 비용 {FEED_COST:,}", "cost-depth-exceeded · cost-complexity-exceeded · 막음", RED),
        ("a1: me … a14: me", "별칭 14 · 루트 14 → 한 요청이 14요청", "cost-aliases-exceeded · cost-alias-overload · 막음", AMBER),
        ("query { __schema { types … } }", "운영 introspection 금지 — 스키마 전체 노출", "cost-introspection · 막음", CYAN),
        ("User.id: String! · posts(first: Int!)", f"기준선 대비 breaking {DIFF_BREAKING} · NonNull→nullable · 필수 인자 추가", "diff-output-made-nullable · diff-arg-made-required · 막음", BLUE),
    ]
    for index, (code, fact, result, color) in enumerate(cards):
        top = 486 + index * 112
        a = fade(u, 0.08 + index * 0.1)
        rounded(img, (72, top, 850, top + 102), (20, 18, 26), radius=20, width=2,
                alpha=int(240 * a), outline=color)
        paste_text(img, code, 96, top + 8, 23, "bold", FG, alpha=a)
        paste_text(img, fact, 96, top + 40, 18, "semibold", MUTED, alpha=a)
        size = fit_size(result, "extrabold", 850 - 120, start=20)
        paste_text(img, result, 96, top + 70, size, "extrabold", color, alpha=a)
    a3 = fade(u, 0.62)
    fitted(img, f"규칙 {RULES_TOTAL}종 · 막음 {R_BLOCK} · 주의 {R_WARN} · 참고 {R_NOTE} · 확인 {R_HOLD}", 72, 1066, 780, 24, "bold", CYAN, alpha=a3)
    footer()(img)
    return img


def scene_fix(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=46)
    brand(img)
    paste_text(img, "고친 뒤 다시 잰다", 72, 442, 42, "black", FG, alpha=fade(u, 0))
    a = fade(u, 0.08)
    rounded(img, (72, 508, 470, 672), (28, 18, 18), radius=22, width=2, alpha=int(240 * a),
            outline=RED)
    paste_text(img, "before", 96, 526, 23, "bold", RED, alpha=a)
    paste_text(img, f"{BEFORE_SCORE}/100", 96, 558, 46, "black", FG, alpha=a)
    paste_text(img, f"막음 {BEFORE_BLOCK} · 주의 {BEFORE_WARN} · 보류", 96, 620, 22, "bold", RED, alpha=a)
    rounded(img, (546, 508, 944, 672), (16, 30, 24), radius=22, width=2, alpha=int(240 * a),
            outline=GREEN)
    paste_text(img, "after", 570, 526, 23, "bold", GREEN, alpha=a)
    paste_text(img, f"{AFTER_SCORE}/100", 570, 558, 46, "black", FG, alpha=a)
    paste_text(img, f"막음 0 · 주의 0 · 통과", 570, 620, 22, "bold", GREEN, alpha=a)
    d = ImageDraw.Draw(img)
    d.line((486, 590, 528, 590), fill=MUTED + (int(220 * a),), width=6)
    d.polygon([(534, 590), (516, 578), (516, 602)], fill=MUTED + (int(220 * a),))
    a2 = fade(u, 0.24)
    bar(img, 72, 712, 776, 24, AFTER_SCORE / 100, GREEN, alpha=a2)
    paste_text(img, "해결", 72, 758, 26, "semibold", MUTED, alpha=a2)
    paste_text(img, f"{RESOLVED_RULES}종", 168, 750, 34, "black", GREEN, alpha=a2)
    paste_text(img, f"지적 {RESOLVED_FINDINGS}건 — before 64종 → after 참고 {AFTER_NOTE}건", 286, 758, 20, "semibold", FG, alpha=a2)
    a3 = fade(u, 0.4)
    rounded(img, (72, 826, 852, 994), CARD, radius=22, width=2, alpha=int(235 * a3))
    paste_text(img, "새 폴더 한 장 · 원본 불변 · 다시 읽어 채점", 96, 842, 22, "bold", FG, alpha=a3)
    fitted(img, f"자동 {AUTO_CHANGES}개: 안 쓰는 변수·fragment · 익명 이름 · 999999→100 · @deprecated reason", 96, 880, 756, 19, "semibold", GREEN, alpha=a3)
    fitted(img, f"막음 {BEFORE_BLOCK}→{AUTO_BLOCK} · 주의 {BEFORE_WARN}→{AUTO_WARN} · 해결 {AUTO_RESOLVED_KINDS}종({AUTO_RESOLVED_FINDINGS}건) · 새로 생김 0", 96, 914, 756, 19, "semibold", FG, alpha=a3)
    fitted(img, "사람 몫: breaking · 필수 인자 · 깊이 · 별칭 — 기준선과 함께 판단", 96, 948, 756, 19, "semibold", AMBER, alpha=a3)
    a4 = fade(u, 0.6)
    fitted(img, "검증 순서: graphql-core → demand control(measure→enforce) → 트레이싱 → 클라이언트 팀", 72, 1016, 780, 21, "bold", BLUE, alpha=a4)
    footer("graphql-guard · 새 폴더 · 다시 읽어 채점")(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=47)
    brand(img)
    paste_text(img, "판정하지 않는 것", 72, 436, 40, "black", FG, alpha=fade(u, 0))
    lines = [
        "실행하지 않는다 — 서버·해석기·DB 를 부르지 않는다",
        "응답 크기 · 실제 실행 시간 · 리졸버 N+1(DataLoader)",
        "런타임 변수 값은 모른다 — default_list_size 10 으로 추정",
        "기준선이 없으면 호환성 비교는 '확인(hold)' — 통과로 안 바꾼다",
    ]
    for index, text in enumerate(lines):
        paste_text(img, "· " + text, 72, 496 + index * 48, 21, "semibold", MUTED,
                   alpha=fade(u, 0.05 + index * 0.06))
    a = fade(u, 0.3)
    rounded(img, (72, 716, 852, 938), CARD, radius=22, width=2, alpha=int(240 * a))
    paste_text(img, f"규칙 {RULES_TOTAL} · 툴 {TOOLS} · 테스트 {TESTS}", 96, 732, 34, "black", FG, alpha=a)
    paste_text(img, "렉서·SDL 파서·검증기 직접 구현 · 런타임 의존성 mcp 뿐", 96, 786, 19, "semibold", GREEN, alpha=a)
    paste_text(img, f"graphql-core 1,214/1,215 · 스키마 3/3 · SDL 62/62 · 예제 after 7/7", 96, 822, 20, "semibold", CYAN, alpha=a)
    paste_text(img, "모르는 것은 통과로 바꾸지 않는다 (확인 · hold)", 96, 858, 21, "semibold", AMBER, alpha=a)
    paste_text(img, "맞는 스키마와 안전한 쿼리는 다르다", 96, 894, 21, "bold", FG, alpha=a)
    footer()(img)
    return img


def scene_loop(u: float) -> Image.Image:
    return scene_hook(1.0)


SCENES = [
    (0.0, 1.6, lambda u: scene_hook(1.0)),
    (1.6, 5.6, scene_principle),
    (5.6, 9.6, scene_measure),
    (9.6, 13.6, scene_danger),
    (13.6, 16.4, scene_fix),
    (16.4, 18.2, scene_limits),
    (18.2, DUR + 0.01, scene_loop),
]


def scene_at(t: float):
    for start, end, fn in SCENES:
        if start <= t < end:
            return fn, start, end
    return SCENES[-1][2], SCENES[-1][0], SCENES[-1][1]


def render(t: float) -> Image.Image:
    fn, start, end = scene_at(t)
    img = fn(min(1.0, (t - start) / max(0.001, end - start)))
    return img.convert("RGBA")


def build_poster() -> Image.Image:
    img = BASE.copy()
    brand(img)
    paste_text(img, "스키마가 맞다고?", 72, 438, 26, "semibold", CYAN)
    paste_text(img, "쿼리는", 66, 478, 52, "black", FG)
    paste_text(img, "터진다", 66, 540, 56, "black", GREEN)
    paste_text(img, "깊이 15 · 비용 6402억 · 별칭 14 · introspection · breaking 17", 72, 632, 20, "bold", RED)
    rounded(img, (72, 676, 852, 792), CARD, radius=22, width=2, alpha=235)
    paste_text(img, f"before 0 → after 100 · 해결 {RESOLVED_RULES}종 · 규칙 {RULES_TOTAL}종", 96, 692, 24, "bold", FG)
    paste_text(img, f"GitLab 쿼리 {OPS_FILES:,}개: {OPS_COUNT:,} 오퍼레이션 · 2.86초 · 깊이 최대 {DEPTH_MAX}", 96, 730, 19, "semibold", GREEN)
    paste_text(img, f"graphql-core {XC_VALID:,}/{XC_VALID_TOTAL:,} · 스키마 {XC_DEFS}/{XC_DEFS} · 툴 {TOOLS} · 테스트 {TESTS}", 96, 756, 17, "semibold", DIM)
    bar(img, 72, 856, 700, 20, 1.0, GREEN)
    paste_text(img, "모르는 것은 통과로 바꾸지 않는다 (확인 · hold)", 72, 890, 21, "bold", CYAN)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day42.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day42-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day42-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/tmp/d42/frames")
    if frames.exists():
        shutil.rmtree(frames)
    frames.mkdir(parents=True)
    total = int(round(DUR * FPS))
    for index in range(total):
        render(index / FPS).save(frames / f"{index:05d}.png")
    audio = Path(args.audio)
    if not audio.exists():
        raise SystemExit("오디오가 없습니다 — reels/build_audio.py 를 먼저 실행하세요")
    ffmpeg = find_ffmpeg()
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
