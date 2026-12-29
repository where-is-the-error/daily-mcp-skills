#!/usr/bin/env python3
"""Day 43 릴스 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                # 프레임 → reels-day43.mp4
    python3 reels/build_reels.py --frame 3.2    # 한 프레임 미리보기
    python3 reels/build_reels.py --poster       # 커버 이미지

0.0 ~ 1.6   훅     "컴파일 되면 맞다?" / "번호 하나에 깨진다" + 판정 0 → 100 (첫 프레임부터)
1.6 ~ 5.6   원리   파일·메시지·enum·서비스·AIP·JSON·기준선 → 규칙 157종
5.6 ~ 9.6   실측   공개 .proto 583개 · 파싱 0실패 · protoc 556/583 · 필드 17,421/17,425
9.6 ~ 13.6  위험   번호 재사용 · 타입 변경 7 · HTTP 경로 변수 · enum 0값·reserved 55
13.6 ~ 16.4 고치기 before 0/100 → after 100/100 · 해결 76종 · 자동 7건 → 막음 64→59
16.4 ~ 18.2 한계   판정하지 않는 것 · 규칙 157 · 툴 22 · 테스트 334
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

# 실측값 (work/corpus-report.json · work/crosscheck.json · examples, 2026-12-29 KST)
RULES_TOTAL = 157
R_FILE, R_MESSAGE, R_ENUM, R_SERVICE, R_AIP, R_JSON, R_DIFF = 16, 25, 13, 17, 33, 7, 46
R_BLOCK, R_WARN, R_NOTE, R_HOLD = 78, 52, 21, 6
TOOLS, TESTS = 22, 334
BEFORE_SCORE, AFTER_SCORE = 0, 100
BEFORE_BLOCK, BEFORE_WARN, BEFORE_NOTE = 64, 34, 31
BEFORE_RULES, AFTER_RULES, AFTER_NOTE = 80, 4, 16
RESOLVED_RULES, RESOLVED_FINDINGS = 76, 103
DIFF_BREAKING, DIFF_DANGEROUS, DIFF_COMPATIBLE = 20, 8, 19
AUTO_CHANGES, AUTO_BLOCK, AUTO_WARN = 7, 59, 32
AUTO_RESOLVED_RULES, AUTO_RESOLVED_FINDINGS, AUTO_NEW, AUTO_NEW_NOTES = 5, 7, 0, 2
FILES_C, MSGS_C, FIELDS_C, ENUMS_C, ENUM_VALUES_C, SVCS_C, METHODS_C = 583, 5026, 18660, 645, 3218, 129, 1096
PARSE_MS, LINT_MS = 2.78, 0.31
CORP_BLOCK, CORP_WARN, CORP_NOTE, CORP_HOLD, CORP_PASS = 257, 3393, 3031, 64, 88
COLLISIONS = 217
XC_COMPILED, XC_ATTEMPTED = 556, 583
XC_COUNT_MATCH, XC_FILES = 551, 556
XC_FIELDS, XC_FIELD_MATCH, XC_RATE = 17425, 17421, 99.977
XC_WIRE, XC_WIRE_TOTAL, XC_GROUP_FILES = 17, 17, 5
SNAP_OTEL_BREAK = 31
SNAP_PB_BREAK, SNAP_PB_DANGER, SNAP_PB_COMPAT = 38, 84, 278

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


def brand(img, day: str = "Day 43") -> None:
    w = paste_text(img, "1일 1스킬", 72, 398, 26, "extrabold", GREEN)
    paste_text(img, day, 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "proto-guard · 배포 전에 읽는다"):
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
    img = dust(BASE.copy(), seed=43)
    brand(img)
    paste_text(img, '"컴파일 되면 맞다?"', 72, 446, 36, "bold", MUTED)
    paste_text(img, "번호 하나에 깨진다", 68, 490, 54, "black", FG)
    fitted(img, "title=2→edition_count=2 · isbn string→int32 — breaking 20", 72, 572, 780, 22, "bold", RED)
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
    fitted(img, f"규칙 {RULES_TOTAL}종 · 공개 .proto {FILES_C}개 실측", 72, 972, 780, 24, "semibold", MUTED)
    fitted(img, f"protoc {XC_COMPILED}/{XC_ATTEMPTED} 컴파일 · 필드 {XC_FIELD_MATCH:,}/{XC_FIELDS:,} 일치 ({XC_RATE}%)",
           72, 1012, 780, 22, "bold", FG)
    footer()(img)
    return img


def scene_principle(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=44)
    brand(img)
    paste_text(img, "배포 전에 네 층을 본다", 72, 438, 34, "black", FG, alpha=fade(u, 0))
    paste_text(img, "스키마 · 설계 · 표면 · 기준선", 72, 480, 42, "black", GREEN, alpha=fade(u, 0.08))
    paste_text(img, "protos/**/*.proto · baseline/**/*.proto 한 묶음 — 직접 파싱·직접 해석", 72, 540, 20, "semibold", MUTED,
               alpha=fade(u, 0.14))
    rows = [
        ("#1 스키마", f"파일 {R_FILE} · 메시지 {R_MESSAGE} · enum {R_ENUM} · 서비스 {R_SERVICE}종 — 이름 해석·import 가시성", AMBER),
        ("#2 설계", f"AIP {R_AIP}종 — 리소스 name·page_size·update_mask·*_time·단위·비밀·OUTPUT_ONLY", CYAN),
        ("#3 표면", f"ProtoJSON·MCP {R_JSON}종 — JSON 이름 충돌·64비트 정수=문자열·툴 이름 충돌", GREEN),
        ("#4 기준선", f"diff {R_DIFF}종 — breaking / dangerous / compatible · 네 축 분류", BLUE),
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
    paste_text(img, "와이어 위험이 다르면 breaking", 72, 852, 26, "bold", FG, alpha=a3)
    paste_text(img, "int32↔int64·string↔bytes = rollout · 번호 재사용·oneof 이동 = breaking", 72, 890, 20, "semibold", CYAN, alpha=a3)
    a4 = fade(u, 0.68)
    rounded(img, (72, 924, 852, 1060), (18, 26, 34), radius=20, width=2, alpha=int(230 * a4))
    paste_text(img, f"규칙 {RULES_TOTAL}종 = 막음 {R_BLOCK} · 주의 {R_WARN} · 참고 {R_NOTE} · 확인 {R_HOLD}", 96, 940, 20, "semibold", FG, alpha=a4)
    paste_text(img, "점수 = 100 − 막음×25 − 주의×8 · 막음·확인 있으면 보류", 96, 974, 20, "semibold", FG, alpha=a4)
    paste_text(img, "모르면 통과로 안 바꾼다 — 기준선 없음·group·edition = 확인", 96, 1008, 20, "semibold", AMBER, alpha=a4)
    footer()(img)
    return img


def scene_measure(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=45)
    brand(img)
    paste_text(img, f"공개 .proto {FILES_C}개를 읽었다", 72, 442, 38, "black", FG, alpha=fade(u, 0))
    paste_text(img, "2026-12-29 · googleapis 431 · protobuf 113 · grpc-proto 27 · otel 11 · client_model 1",
               72, 496, 17, "semibold", MUTED, alpha=fade(u, 0.08))
    rows = [
        ("규모", f"파싱 실패 0 · 메시지 {MSGS_C:,} · 필드 {FIELDS_C:,} · enum {ENUMS_C}(값 {ENUM_VALUES_C:,}) · 서비스 {SVCS_C}(메서드 {METHODS_C:,})", GREEN),
        ("속도", f"파싱 {PARSE_MS}ms/파일 · lint {LINT_MS}ms/파일 (전체 1.62초 · 180ms)", CYAN),
        ("심각도", f"막음 {CORP_BLOCK} · 주의 {CORP_WARN:,} · 참고 {CORP_NOTE:,} · 확인 {CORP_HOLD} · 통과 파일 {CORP_PASS}", AMBER),
        ("상위 적중", "enum 접두사 2,381 · int64 문자열 950 · request_id 618 · 패키지 버전 229", AMBER),
        ("MCP 툴 충돌", f"{COLLISIONS}건 — v1·v1beta 를 한 번들로 투영하면 get_iam_policy 가 겹침", RED),
        ("실제 diff", f"otel 1.4→1.8 breaking {SNAP_OTEL_BREAK} · protobuf v25→v29 breaking {SNAP_PB_BREAK} · dangerous {SNAP_PB_DANGER} · compatible {SNAP_PB_COMPAT}", BLUE),
    ]
    for index, (label, value, color) in enumerate(rows):
        top = 532 + index * 44
        a = fade(u, 0.10 + index * 0.05)
        paste_text(img, label, 72, top + 5, 17, "semibold", MUTED, alpha=a)
        size = fit_size(value, "bold", 944 - 196, start=18)
        paste_text(img, value, 214, top, size, "bold", color, alpha=a)
    a2 = fade(u, 0.42)
    rounded(img, (72, 812, 852, 1030), CARD, radius=22, width=2, alpha=int(235 * a2))
    paste_text(img, "독립 구현 대조 — libprotoc 35.1", 96, 826, 19, "semibold", MUTED, alpha=a2)
    paste_text(img, f"컴파일 {XC_COMPILED}/{XC_ATTEMPTED} · 우리 파싱 실패 0 · 파일 수치 {XC_COUNT_MATCH}/{XC_FILES} 일치", 96, 858, 22, "extrabold", FG, alpha=a2)
    paste_text(img, f"필드 {XC_FIELD_MATCH:,}/{XC_FIELDS:,} 일치 ({XC_RATE}%) · 와이어 왕복 {XC_WIRE}/{XC_WIRE_TOTAL}", 96, 894, 20, "semibold", CYAN, alpha=a2)
    fitted(img, f"남은 {XC_GROUP_FILES}파일 = proto2 group (확인 hold) · 불일치 4필드 = edition 실험 기능", 96, 928, 756, 19, "semibold", AMBER, alpha=a2)
    fitted(img, "구문 오류 픽스처 2/2 · 의미 오류 3/3 (protoc 거부 ↔ 우리 막음)", 96, 960, 756, 19, "semibold", FG, alpha=a2)
    fitted(img, "전체 583파일 파싱 1.62초 · lint 180ms — 0.31ms/파일", 96, 992, 756, 19, "bold", GREEN, alpha=a2)
    footer()(img)
    return img


def scene_danger(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=46)
    brand(img)
    paste_text(img, "한 줄이 스키마를 깨뜨린다", 72, 426, 38, "black", FG, alpha=fade(u, 0))
    cards = [
        ("title=2 → edition_count=2", "지운 필드 번호를 다른 타입이 재사용 (2겹)", "diff-field-number-reused · 막음", RED),
        ("isbn string→int32 · create_time→int64", "와이어 표현이 다른 타입 변경 7건 · rollout 2건", "diff-field-type-breaking · 막음", AMBER),
        ("{name=...} 인데 요청은 book_name", "HTTP 경로 변수 깨짐 · GET 에 body · server-stream", "rpc-http-variable-unknown · 막음", CYAN),
        ("State 0값 변경 · reserved 55 재사용", "enum 계약·reserved 계약 위반 + STATE_ARCHIVED 삭제", "diff-enum-zero-changed · 막음", BLUE),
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
    img = dust(BASE.copy(), seed=47)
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
    fitted(img, f"자동 {AUTO_CHANGES}건: 빈 oneof · allow_alias · reserved 14·2·3 + 이름 · 안 쓰는 import 2개", 96, 880, 756, 19, "semibold", GREEN, alpha=a3)
    fitted(img, f"막음 {BEFORE_BLOCK}→{AUTO_BLOCK} · 주의 {BEFORE_WARN}→{AUTO_WARN} · 해결 {AUTO_RESOLVED_RULES}종({AUTO_RESOLVED_FINDINGS}건) · 새로 생김 {AUTO_NEW} · 호환 참고 {AUTO_NEW_NOTES}종", 96, 914, 756, 19, "semibold", FG, alpha=a3)
    fitted(img, "사람 몫: breaking · 타입 변경 · HTTP 경로 · enum 0값 — 기준선과 함께 판단", 96, 948, 756, 19, "semibold", AMBER, alpha=a3)
    a4 = fade(u, 0.6)
    fitted(img, "검증 순서: protoc·buf build → buf breaking → buf lint → 와이어 왕복 → 소비자 테스트", 72, 1016, 780, 21, "bold", BLUE, alpha=a4)
    footer("proto-guard · 새 폴더 · 다시 읽어 채점")(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=48)
    brand(img)
    paste_text(img, "판정하지 않는 것", 72, 436, 40, "black", FG, alpha=fade(u, 0))
    lines = [
        "실행하지 않는다 — protoc·buf·서버를 부르지 않는다",
        "데드라인·재시도·상태 코드·인증·스트리밍 수명주기는 스키마 밖",
        "proto2 group 미지원 · edition 은 일부만 (모두 확인 hold)",
        "기준선이 없으면 호환 비교는 '확인(hold)' — 통과로 안 바꾼다",
    ]
    for index, text in enumerate(lines):
        paste_text(img, "· " + text, 72, 496 + index * 48, 21, "semibold", MUTED,
                   alpha=fade(u, 0.05 + index * 0.06))
    a = fade(u, 0.3)
    rounded(img, (72, 716, 852, 938), CARD, radius=22, width=2, alpha=int(240 * a))
    paste_text(img, f"규칙 {RULES_TOTAL} · 툴 {TOOLS} · 테스트 {TESTS}", 96, 732, 34, "black", FG, alpha=a)
    paste_text(img, "렉서·파서·이름 해석·diff·JSON Schema 직접 구현 · 런타임 의존성 mcp 뿐", 96, 786, 19, "semibold", GREEN, alpha=a)
    paste_text(img, f"protoc {XC_COMPILED}/{XC_ATTEMPTED} · 필드 {XC_FIELD_MATCH:,}/{XC_FIELDS:,} ({XC_RATE}%) · 와이어 {XC_WIRE}/{XC_WIRE_TOTAL}", 96, 822, 20, "semibold", CYAN, alpha=a)
    paste_text(img, "모르는 것은 통과로 바꾸지 않는다 (확인 · hold)", 96, 858, 21, "semibold", AMBER, alpha=a)
    paste_text(img, "컴파일되는 것과 배포해도 되는 것은 다르다", 96, 894, 21, "bold", FG, alpha=a)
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
    paste_text(img, "컴파일 되면 맞다?", 72, 438, 26, "semibold", CYAN)
    paste_text(img, "번호 하나에", 66, 478, 52, "black", FG)
    paste_text(img, "깨진다", 66, 540, 56, "black", GREEN)
    paste_text(img, "번호 재사용 · 타입 변경 6 · HTTP 경로 · enum 0값 · reserved 55", 72, 632, 20, "bold", RED)
    rounded(img, (72, 676, 852, 792), CARD, radius=22, width=2, alpha=235)
    paste_text(img, f"before 0 → after 100 · 해결 {RESOLVED_RULES}종 · 규칙 {RULES_TOTAL}종", 96, 692, 24, "bold", FG)
    paste_text(img, f"공개 .proto {FILES_C}개: 파싱 실패 0 · 필드 {FIELDS_C:,} · lint {LINT_MS}ms/파일", 96, 730, 19, "semibold", GREEN)
    paste_text(img, f"protoc {XC_COMPILED}/{XC_ATTEMPTED} · 필드 {XC_FIELD_MATCH:,}/{XC_FIELDS:,} ({XC_RATE}%) · 툴 {TOOLS} · 테스트 {TESTS}", 96, 756, 17, "semibold", DIM)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day43.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day43-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day43-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/tmp/d43/frames")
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
