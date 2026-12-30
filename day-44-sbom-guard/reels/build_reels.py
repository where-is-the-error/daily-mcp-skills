#!/usr/bin/env python3
"""Day 44 릴스 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                # 프레임 → reels-day44.mp4
    python3 reels/build_reels.py --frame 3.2    # 한 프레임 미리보기
    python3 reels/build_reels.py --poster       # 커버 이미지

0.0 ~ 1.6   훅     "컴포넌트 다 있죠?" / "그래프가 끊겼다" + 판정 0 → 100 (첫 프레임부터)
1.6 ~ 5.6   원리   문서·신원·그래프·라이선스·해시·VEX → 규칙 146종(9영역)
5.6 ~ 9.6   실측   공개 SBOM 496개 · 컴포넌트 11,955 · SHA-1/MD5 6,882 · invalid 135/140(96.4%)
9.6 ~ 13.6  위험   별칭 참조 · subpath 탈출 · id+name 동시 · CVSSv31 접두 빠짐
13.6 ~ 16.4 고치기 before 0/100 → after 100/100 · 해결 90종 · 자동 17건(막음 31→28)
16.4 ~ 18.2 한계   판정하지 않는 것 · 규칙 146 · 툴 26 · 테스트 326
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

# 실측값 (work/corpus-report.json · work/crosscheck.json · examples, 2026-12-30 KST)
RULES_TOTAL = 146
R_DOC, R_META, R_COMP, R_DEP, R_LIC = 17, 12, 27, 14, 22
R_HASH, R_VEX, R_COMPLETE, R_SPDX = 10, 11, 8, 25
R_BLOCK, R_WARN, R_NOTE, R_HOLD = 55, 61, 28, 2
TOOLS, TESTS = 26, 326
BEFORE_SCORE, AFTER_SCORE = 0, 100
BEFORE_BLOCK, BEFORE_WARN, BEFORE_NOTE = 31, 49, 42
BEFORE_RULES, AFTER_RULES, AFTER_NOTE = 91, 1, 1
RESOLVED_RULES, RESOLVED_FINDINGS = 90, 121
AUTO_CHANGES, AUTO_BLOCK, AUTO_WARN = 17, 28, 35
AUTO_RESOLVED_RULES, AUTO_RESOLVED_FINDINGS, AUTO_NEW, AUTO_NEW_FINDINGS = 17, 21, 1, 8
CORPUS_FILES = 496
BOM_EX_FILES, CORE_JAVA_FILES, SPDX_EX_FILES = 66, 386, 44
COMPONENTS_EX, EDGES_EX, VULNS_EX = 11955, 14615, 112
WEAK_HASHES = 6882
VALID_TOTAL, INVALID_TOTAL = 225, 140
INVALID_CAUGHT, INVALID_RATE = 135, 96.4
SCHEMA_EVAL, SCHEMA_AGREE, SCHEMA_RATE = 451, 427, 94.68
LIB_EVAL = 451
PURL_UNIQUE, PURL_MATCH = 3226, 3226
LP_EXPR, LP_AGREE, LP_LICREF = 25, 19, 6
SPDX_FILES, SPDX_PKG_MATCH = 18, 18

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


def dust(img, seed: int = 43) -> Image.Image:
    rnd = random.Random(seed)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(110):
        x, y = rnd.randrange(0, W), rnd.randrange(0, H)
        r = rnd.choice((1, 1, 2))
        a = rnd.randrange(8, 26)
        d.ellipse((x, y, x + r, y + r), fill=(214, 232, 236, a))
    return Image.alpha_composite(img, layer)


def brand(img, day: str = "Day 44") -> None:
    w = paste_text(img, "1일 1스킬", 72, 398, 26, "extrabold", GREEN)
    paste_text(img, day, 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "sbom-guard · 내보내기 전에 읽는다"):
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
    img = dust(BASE.copy(), seed=44)
    brand(img)
    paste_text(img, '"컴포넌트 다 있죠?"', 72, 446, 36, "bold", MUTED)
    paste_text(img, "그래프가 끊겼다", 68, 490, 56, "black", FG)
    fitted(img, "끊긴 dependsOn · purl 별칭 · 자기 참조 — 필드가 아니라 관계를 본다", 72, 572, 780, 21, "bold", RED)
    rounded(img, (72, 616, 944, 860), (15, 21, 30), radius=26, width=2, alpha=240, outline=EDGE)
    paste_text(img, "판정", 96, 632, 24, "bold", MUTED)
    paste_text(img, "0", 96, 666, 72, "black", RED)
    paste_text(img, "100", 632, 666, 72, "black", GREEN)
    arrow_x = 96 + text_width("0", 72, "black") + 26
    d = ImageDraw.Draw(img)
    d.line((arrow_x, 706, 596, 706), fill=MUTED + (220,), width=6)
    d.polygon([(608, 706), (586, 692), (586, 720)], fill=MUTED + (220,))
    bar(img, 96, 760, 760, 26, 1.0, GREEN)
    paste_text(img, f"before 0/100 보류 → after 100/100 통과 · 규칙 {RESOLVED_RULES}종 해결", 96, 806, 23, "semibold", FG)
    badge(img, 72, 886, "네트워크 없음 · 실행 없음", CYAN)
    fitted(img, f"규칙 {RULES_TOTAL}종 · 툴 {TOOLS} · 테스트 {TESTS}", 72, 952, 780, 24, "semibold", MUTED)
    fitted(img, f"공개 SBOM {CORPUS_FILES}개 실측 · 공식 스키마 대조 {SCHEMA_AGREE}/{SCHEMA_EVAL} ({SCHEMA_RATE}%)",
           72, 992, 780, 22, "bold", FG)
    footer()(img)
    return img


def scene_principle(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=45)
    brand(img)
    paste_text(img, "SBOM 은 목록이 아니다", 72, 438, 38, "black", FG, alpha=fade(u, 0))
    paste_text(img, "관계 · 정체성 · 의무 · 무결성", 72, 486, 40, "black", GREEN, alpha=fade(u, 0.08))
    paste_text(img, "cyclonedx 1.2~1.7 JSON · SPDX 2.2/2.3 JSON 한 묶음 — 직접 파싱·직접 해석", 72, 546, 19,
               "semibold", MUTED, alpha=fade(u, 0.14))
    rows = [
        ("#1 문서·메타", f"doc {R_DOC} · meta {R_META} — $schema·timestamp UTC·뿌리 bom-ref·lifecycle·중복 키", AMBER),
        ("#2 신원·그래프", f"comp {R_COMP} · dep {R_DEP} — purl 직접 파서·CPE 13칸·끊긴 참조·순환·별칭", CYAN),
        ("#3 라이선스·해시", f"lic {R_LIC} · hash {R_HASH} — SPDX 식(OR 의무)·폐기 교체 32·버전별 해시 enum", GREEN),
        ("#4 VEX·완전성·SPDX", f"vex {R_VEX} · complete {R_COMPLETE} · spdx {R_SPDX} — CVSS 접두·NTIA 요소·SPDXID", BLUE),
    ]
    for index, (label, fact, color) in enumerate(rows):
        top = 584 + index * 66
        a = fade(u, 0.2 + index * 0.09)
        rounded(img, (72, top, 944, top + 58), (18, 25, 34), radius=18, width=2,
                alpha=int(235 * a), outline=tuple(color))
        paste_text(img, label, 92, top + 17, 20, "extrabold", color, alpha=a)
        size = fit_size(fact, "semibold", 944 - 262 - 20, start=19)
        paste_text(img, fact, 266, top + 18, size, "semibold", FG, alpha=a)
    a3 = fade(u, 0.56)
    paste_text(img, "필드가 아니라 관계를 본다", 72, 858, 26, "bold", FG, alpha=a3)
    paste_text(img, "dependsOn 은 bom-ref 로만 잇는다 · OR 안의 GPL 은 고를 수 있다 · 버전마다 enum 이 다르다", 72, 896, 18,
               "semibold", CYAN, alpha=a3)
    a4 = fade(u, 0.68)
    rounded(img, (72, 928, 852, 1064), (18, 26, 34), radius=20, width=2, alpha=int(230 * a4))
    paste_text(img, f"규칙 {RULES_TOTAL}종 = 막음 {R_BLOCK} · 주의 {R_WARN} · 참고 {R_NOTE} · 확인 {R_HOLD}", 96, 942, 20,
               "semibold", FG, alpha=a4)
    paste_text(img, "점수 = 100 − 막음×25 − 주의×8 · 막음·확인 있으면 보류", 96, 974, 20, "semibold", FG, alpha=a4)
    paste_text(img, "모르면 통과로 안 바꾼다 — XML·tag-value·SPDX 3.x = 확인(hold)", 96, 1006, 20, "semibold", AMBER, alpha=a4)
    footer()(img)
    return img


def scene_measure(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=46)
    brand(img)
    paste_text(img, f"공개 SBOM {CORPUS_FILES}개를 읽었다", 72, 442, 38, "black", FG, alpha=fade(u, 0))
    paste_text(img, f"2026-12-30 · bom-examples {BOM_EX_FILES} · core-java {CORE_JAVA_FILES} · spdx-examples {SPDX_EX_FILES}",
               72, 496, 17, "semibold", MUTED, alpha=fade(u, 0.08))
    rows = [
        ("규모", f"컴포넌트 {COMPONENTS_EX:,} · 간선 {EDGES_EX:,} · 취약점 {VULNS_EX} · 파싱 실패 0", GREEN),
        ("약한 해시", f"SHA-1·MD5 {WEAK_HASHES:,}개 — 공개 SBOM 이 아직 옛 해시를 쓴다", AMBER),
        ("이름표", f"invalid 막음 {INVALID_CAUGHT}/{INVALID_TOTAL} ({INVALID_RATE}%) · valid 막음 6/{VALID_TOTAL}", CYAN),
        ("상위 적중", "supplier 없음 11,947 · author 없음 5,928 · 닿지 않음 2,880 · 이름만 license 470", AMBER),
        ("속도", "14.9ms/파일 (bom-examples) · 0.09ms/파일 (core-java 테스트 BOM)", BLUE),
    ]
    for index, (label, value, color) in enumerate(rows):
        top = 532 + index * 44
        a = fade(u, 0.10 + index * 0.05)
        paste_text(img, label, 72, top + 5, 17, "semibold", MUTED, alpha=a)
        size = fit_size(value, "bold", 944 - 196, start=18)
        paste_text(img, value, 214, top, size, "bold", color, alpha=a)
    a2 = fade(u, 0.42)
    rounded(img, (72, 772, 852, 1044), CARD, radius=22, width=2, alpha=int(235 * a2))
    paste_text(img, "독립 도구 대조 — jsonschema · cyclonedx-python-lib · packageurl · license-expression · spdx-tools",
               96, 786, 16, "semibold", MUTED, alpha=a2)
    fitted(img, f"공식 스키마 {SCHEMA_EVAL}개 평가 · 우리와 일치 {SCHEMA_AGREE}/{SCHEMA_EVAL} ({SCHEMA_RATE}%)", 96, 820, 756, 22,
           "extrabold", FG, alpha=a2)
    fitted(img, f"cyclonedx-python-lib: 공식 스키마와 {LIB_EVAL}/{LIB_EVAL} 일치(100%) · 우리와 {SCHEMA_AGREE}/{SCHEMA_EVAL}", 96, 856, 756, 19,
           "semibold", CYAN, alpha=a2)
    fitted(img, f"purl {PURL_MATCH:,}/{PURL_UNIQUE:,} 필드 일치 (100%) · 라이선스 식 {LP_AGREE}/{LP_AGREE} · id 31/31", 96, 890, 756, 19,
           "semibold", GREEN, alpha=a2)
    fitted(img, f"spdx-tools: 패키지 수 {SPDX_PKG_MATCH}/{SPDX_FILES} 일치 · 파싱 {SPDX_FILES}/{SPDX_FILES}", 96, 924, 756, 19,
           "semibold", FG, alpha=a2)
    fitted(img, f"차이 24 = 끊긴 그래프 참조 10 · 서명 픽스처 9(jsf oneOf) · 1.7 전용 5 — 그대로 적었다", 96, 958, 756, 19,
           "semibold", AMBER, alpha=a2)
    fitted(img, f"invalid 이름표 {INVALID_CAUGHT}/{INVALID_TOTAL} 막음 · 놓친 5개는 전부 1.7 전용 규칙", 96, 994, 756, 19,
           "bold", FG, alpha=a2)
    footer()(img)
    return img


def scene_danger(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=47)
    brand(img)
    paste_text(img, "한 줄이 그래프를 끊는다", 72, 426, 38, "black", FG, alpha=fade(u, 0))
    cards = [
        ("dependsOn: \"lodash@4.17.21\"", "bom-ref 가 아니라 purl·이름 별칭 — 그래프가 안 이어진다", "dep-alias-ref · 경고 + 자동수정", RED),
        ("pkg:npm/legacy-utils@0.9.0#../../etc", "purl subpath 탈출 · 공백 · 대문자 type · qualifier 정렬", "comp-purl-subpath-traversal · 막음", AMBER),
        ("{\"id\": \"MIT\", \"name\": \"MIT License\"}", "license oneOf 위반 · 폐기 id · OR 안의 GPL 은 괜찮다", "lic-both-id-and-name · 막음", CYAN),
        ("CVSSv31 vector: AV:N/AC:L…", "CVSS:3.1/ 접두가 빠졌다 · not_affected 에 justification 0", "vex-rating-vector-invalid · 주의", BLUE),
    ]
    for index, (code, fact, result, color) in enumerate(cards):
        top = 486 + index * 112
        a = fade(u, 0.08 + index * 0.1)
        rounded(img, (72, top, 850, top + 102), (20, 18, 26), radius=20, width=2,
                alpha=int(240 * a), outline=color)
        size = fit_size(code, "bold", 730, start=23)
        paste_text(img, code, 96, top + 8, size, "bold", FG, alpha=a)
        paste_text(img, fact, 96, top + 40, 18, "semibold", MUTED, alpha=a)
        size = fit_size(result, "extrabold", 730, start=20)
        paste_text(img, result, 96, top + 70, size, "extrabold", color, alpha=a)
    a3 = fade(u, 0.62)
    fitted(img, f"규칙 {RULES_TOTAL}종 · 막음 {R_BLOCK} · 주의 {R_WARN} · 참고 {R_NOTE} · 확인 {R_HOLD}", 72, 1066, 780, 24, "bold", CYAN, alpha=a3)
    footer()(img)
    return img


def scene_fix(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=48)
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
    paste_text(img, "막음 0 · 주의 0 · 통과", 570, 620, 22, "bold", GREEN, alpha=a)
    d = ImageDraw.Draw(img)
    d.line((486, 590, 528, 590), fill=MUTED + (int(220 * a),), width=6)
    d.polygon([(534, 590), (516, 578), (516, 602)], fill=MUTED + (int(220 * a),))
    a2 = fade(u, 0.24)
    bar(img, 72, 712, 776, 24, AFTER_SCORE / 100, GREEN, alpha=a2)
    paste_text(img, "해결", 72, 758, 26, "semibold", MUTED, alpha=a2)
    paste_text(img, f"{RESOLVED_RULES}종", 168, 750, 34, "black", GREEN, alpha=a2)
    paste_text(img, f"지적 {RESOLVED_FINDINGS}건 — before {BEFORE_RULES}종 → after {AFTER_RULES}종(참고 {AFTER_NOTE}건)", 286, 758, 20, "semibold", FG, alpha=a2)
    a3 = fade(u, 0.4)
    rounded(img, (72, 826, 852, 994), CARD, radius=22, width=2, alpha=int(235 * a3))
    paste_text(img, "새 폴더 한 장 · 원본 불변 · 다시 읽어 채점", 96, 842, 22, "bold", FG, alpha=a3)
    fitted(img, f"자동 {AUTO_CHANGES}건: $schema·bom-ref 생성·purl 소문자/정렬·폐기 id·해시 표기·자기 참조/별칭", 96, 880, 756, 19, "semibold", GREEN, alpha=a3)
    fitted(img, f"막음 {BEFORE_BLOCK}→{AUTO_BLOCK} · 주의 {BEFORE_WARN}→{AUTO_WARN} · 해결 {AUTO_RESOLVED_RULES}종({AUTO_RESOLVED_FINDINGS}건) · 새로 생김 {AUTO_NEW}종({AUTO_NEW_FINDINGS}건: dep-unreachable)", 96, 914, 756, 19, "semibold", FG, alpha=a3)
    fitted(img, "사람 몫: 깨진 purl·중복 컴포넌트·끊긴 dependsOn — 없는 것은 지어내지 않는다", 96, 948, 756, 19, "semibold", AMBER, alpha=a3)
    a4 = fade(u, 0.6)
    fitted(img, "검증 순서: check → graph → fix --out → compare → diff", 72, 1016, 780, 21, "bold", BLUE, alpha=a4)
    footer("sbom-guard · 새 폴더 · 다시 읽어 채점")(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=49)
    brand(img)
    paste_text(img, "판정하지 않는 것", 72, 436, 40, "black", FG, alpha=fade(u, 0))
    lines = [
        "XML·tag-value·SPDX 3.x 는 읽지 않는다 — 통과가 아니라 확인(hold)",
        "CVE 조회·OSV 매칭 없음(네트워크 없음) · 해시를 다시 계산하지 않음(문서 값을 검사)",
        "1.7 전용 규칙(citations·versionRange·distribution)은 아직 없다",
        "법률 해석이 아니다 — copyleft 갈래 표시만 · 서명(JSF)은 보지 않는다",
    ]
    for index, text in enumerate(lines):
        paste_text(img, "· " + text, 72, 496 + index * 48, 20, "semibold", MUTED,
                   alpha=fade(u, 0.05 + index * 0.06))
    a = fade(u, 0.3)
    rounded(img, (72, 716, 852, 944), CARD, radius=22, width=2, alpha=int(240 * a))
    paste_text(img, f"규칙 {RULES_TOTAL} · 툴 {TOOLS} · 테스트 {TESTS}", 96, 732, 34, "black", FG, alpha=a)
    paste_text(img, "purl·SPDX 식·그래프·CycloneDX 규칙 직접 구현 · 런타임 의존성 mcp 뿐", 96, 786, 19, "semibold", GREEN, alpha=a)
    paste_text(img, f"공식 스키마 {SCHEMA_AGREE}/{SCHEMA_EVAL} ({SCHEMA_RATE}%) · purl {PURL_MATCH:,}/{PURL_UNIQUE:,} · invalid {INVALID_RATE}%", 96, 822, 20, "semibold", CYAN, alpha=a)
    paste_text(img, "모르는 것은 통과로 바꾸지 않는다 (확인 · hold)", 96, 858, 21, "semibold", AMBER, alpha=a)
    paste_text(img, "SBOM 은 내보내는 순간 남에게 가는 약속이다", 96, 894, 21, "bold", FG, alpha=a)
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
    paste_text(img, "컴포넌트 다 있죠?", 72, 438, 28, "semibold", CYAN)
    paste_text(img, "그래프가", 66, 478, 54, "black", FG)
    paste_text(img, "끊겼다", 66, 542, 58, "black", GREEN)
    paste_text(img, "끊긴 dependsOn · purl 별칭 · subpath 탈출 · oneOf 위반 · CVSS 접두", 72, 634, 19, "bold", RED)
    rounded(img, (72, 678, 852, 800), CARD, radius=22, width=2, alpha=235)
    paste_text(img, f"before 0 → after 100 · 해결 {RESOLVED_RULES}종 · 규칙 {RULES_TOTAL}종", 96, 694, 24, "bold", FG)
    paste_text(img, f"공개 SBOM {CORPUS_FILES}개: 컴포넌트 {COMPONENTS_EX:,} · SHA-1/MD5 {WEAK_HASHES:,} · invalid {INVALID_RATE}%", 96, 732, 19, "semibold", GREEN)
    paste_text(img, f"공식 스키마 {SCHEMA_AGREE}/{SCHEMA_EVAL} ({SCHEMA_RATE}%) · purl {PURL_MATCH:,}/{PURL_UNIQUE:,} · 툴 {TOOLS} · 테스트 {TESTS}", 96, 758, 17, "semibold", DIM)
    bar(img, 72, 860, 700, 20, 1.0, GREEN)
    paste_text(img, "모르는 것은 통과로 바꾸지 않는다 (확인 · hold)", 72, 894, 21, "bold", CYAN)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day44.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day44-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day44-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/tmp/d44/frames")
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
