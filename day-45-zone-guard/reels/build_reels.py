#!/usr/bin/env python3
"""Day 45 릴스 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                # 프레임 → reels-day45.mp4
    python3 reels/build_reels.py --frame 3.2    # 한 프레임 미리보기
    python3 reels/build_reels.py --poster       # 커버 이미지

0.0 ~ 1.6   훅     "레코드가 다 파싱돼도" / "존은 안 뜬다" + 판정 0 → 100 (첫 프레임부터)
1.6 ~ 5.6   원리   파일·문법·이름 → TTL·SOA → NS·위임·CNAME → 주소·메일·DNSSEC (규칙 176종)
5.6 ~ 9.6   실측   공개 존 417개 · 레코드 76,934 · 루트 존 막음 0 · dnspython 99.983%
9.6 ~ 13.6  위험   뒤 점 빠짐 · CNAME 공존 · SPF +all/10회 · 위임 글루 없음
13.6 ~ 16.4 고치기 before 0/100 → after 100/100 · 해결 55종 · 자동 7건
16.4 ~ 18.2 한계   판정하지 않는 것 · 규칙 176 · 툴 24 · 테스트 338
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

# 실측값 (work/corpus-report.json · work/crosscheck.json · examples, 2026-12-31 KST)
RULES_TOTAL = 176
R_FILE, R_SYNTAX, R_NAME, R_TTL, R_SOA = 13, 14, 10, 8, 18
R_NS, R_DELEG, R_CNAME, R_ADDR, R_MX = 6, 5, 13, 13, 5
R_TXT, R_CAA, R_SRV, R_PTR, R_DNSSEC, R_HYG = 20, 8, 6, 4, 31, 2
R_BLOCK, R_WARN, R_NOTE, R_HOLD = 82, 73, 19, 2
TOOLS, TESTS = 24, 338
BEFORE_SCORE, AFTER_SCORE = 0, 100
BEFORE_BLOCK, BEFORE_WARN, BEFORE_NOTE = 22, 38, 6
BEFORE_RULES, BEFORE_FINDINGS = 55, 66
RESOLVED_RULES, RESOLVED_FINDINGS = 55, 66
AUTO_CHANGES = 7
AUTO_REC_IN, AUTO_REC_OUT = 57, 54
AUTO_BLOCK, AUTO_WARN, AUTO_NOTE = 22, 34, 2
AUTO_RULES, AUTO_FINDINGS = 5, 7
CORPUS_FILES = 417
CORPUS_RECORDS = 76934
ROOT_RECORDS, ROOT_WARN, ROOT_NOTE, ROOT_BLOCK = 24893, 13, 7831, 0
KNOT_FILES, NSD_FILES, DNSPY_FILES = 192, 219, 5
IPV6_NONCANON, GLUE_UNUSED, RRSIG_EXPIRED = 5818, 3564, 1037
DNS_PARSED, REC_MATCH, REC_TOTAL, REC_RATE = 391, 75512, 75525, 99.983
FILE_AGREE, FILE_RATE, FILE_DIFF = 368, 94.12, 23
TTL_SAME, TTL_TOTAL, TTL_RATE = 74909, 74910, 99.999
NAMES_TOTAL, NAMES_BLOCK = 46072, 3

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


def brand(img, day: str = "Day 45") -> None:
    w = paste_text(img, "1일 1스킬", 72, 398, 26, "extrabold", GREEN)
    paste_text(img, day, 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "zone-guard · 내보내기 전에 읽는다"):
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
    img = dust(BASE.copy(), seed=45)
    brand(img)
    paste_text(img, '"레코드가 다 파싱돼도"', 72, 446, 36, "bold", MUTED)
    paste_text(img, "존은 안 뜬다", 68, 490, 56, "black", FG)
    fitted(img, "apex CNAME · 글루 없음 · +all · 만료된 RRSIG — 파서는 통과, 리졸버는 거절", 72, 572, 780, 21, "bold", RED)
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
    fitted(img, f"공개 존 {CORPUS_FILES}개 실측 · dnspython 레코드 {REC_MATCH:,}/{REC_TOTAL:,} ({REC_RATE}%)",
           72, 992, 780, 22, "bold", FG)
    footer()(img)
    return img


def scene_principle(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=46)
    brand(img)
    paste_text(img, "존 파일은 목록이 아니다", 72, 438, 38, "black", FG, alpha=fade(u, 0))
    paste_text(img, "관계 · 시계 · 위임 · 약속", 72, 486, 40, "black", GREEN, alpha=fade(u, 0.08))
    paste_text(img, "BIND 마스터 파일을 직접 파싱 — $ORIGIN·$TTL·owner 상속·괄호·따옴표·이스케이프", 72, 546, 19,
               "semibold", MUTED, alpha=fade(u, 0.14))
    rows = [
        ("#1 파일·문법·이름", f"file {R_FILE} · syntax {R_SYNTAX} · name {R_NAME} — 절대/상대 이름·라벨 63·origin 두 번", AMBER),
        ("#2 TTL·SOA", f"ttl {R_TTL} · soa {R_SOA} — RRset TTL 섞임·refresh/retry/expire/minimum (RFC 1912)", CYAN),
        ("#3 NS·위임·CNAME", f"ns {R_NS} · deleg {R_DELEG} · cname {R_CNAME} — zone cut·글루·가려진 데이터·apex CNAME", GREEN),
        ("#4 주소·메일·DNSSEC", f"addr {R_ADDR} · mx {R_MX} · txt {R_TXT} · caa {R_CAA} · srv {R_SRV} · ptr {R_PTR} · dnssec {R_DNSSEC}", BLUE),
    ]
    for index, (label, fact, color) in enumerate(rows):
        top = 584 + index * 66
        a = fade(u, 0.2 + index * 0.09)
        rounded(img, (72, top, 944, top + 58), (18, 25, 34), radius=18, width=2,
                alpha=int(235 * a), outline=tuple(color))
        paste_text(img, label, 92, top + 17, 20, "extrabold", color, alpha=a)
        size = fit_size(fact, "semibold", 944 - 300 - 16, start=19)
        paste_text(img, fact, 300, top + 18, size, "semibold", FG, alpha=a)
    a3 = fade(u, 0.56)
    paste_text(img, "리졸버처럼 읽는다", 72, 858, 26, "bold", FG, alpha=a3)
    paste_text(img, "CNAME 은 다른 타입과 못 선다 · 위임에는 글루 · SPF 조회 10회 · RRSIG 는 아직 유효", 72, 896, 18,
               "semibold", CYAN, alpha=a3)
    a4 = fade(u, 0.68)
    rounded(img, (72, 928, 852, 1064), (18, 26, 34), radius=20, width=2, alpha=int(230 * a4))
    paste_text(img, f"규칙 {RULES_TOTAL}종 = 막음 {R_BLOCK} · 주의 {R_WARN} · 참고 {R_NOTE} · 확인 {R_HOLD}", 96, 942, 20,
               "semibold", FG, alpha=a4)
    paste_text(img, "점수 = 100 − 막음×25 − 주의×8 · 막음·확인 있으면 보류", 96, 974, 20, "semibold", FG, alpha=a4)
    paste_text(img, "모르면 통과로 안 바꾼다 — $INCLUDE·$GENERATE = 확인(hold)", 96, 1006, 20, "semibold", AMBER, alpha=a4)
    footer()(img)
    return img


def scene_measure(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=47)
    brand(img)
    paste_text(img, f"공개 존 {CORPUS_FILES}개를 읽었다", 72, 442, 38, "black", FG, alpha=fade(u, 0))
    paste_text(img, f"2026-12-31 · IANA 루트 존 1 · knot {KNOT_FILES} · nsd {NSD_FILES} · dnspython {DNSPY_FILES}",
               72, 496, 17, "semibold", MUTED, alpha=fade(u, 0.08))
    rows = [
        ("규모", f"레코드 {CORPUS_RECORDS:,} · 파싱 실패 0 · 충돌 0", GREEN),
        ("루트 존", f"{ROOT_RECORDS:,} 레코드 · 막음 {ROOT_BLOCK} · 주의 {ROOT_WARN} (SHA-1 DS) · 참고 {ROOT_NOTE:,}", AMBER),
        ("테스트 존", "knot 통과 9 · 보류 39 · nsd 보류 114 — 일부러 깨뜨린 존들", CYAN),
        ("상위 적중", f"IPv6 비정본 {IPV6_NONCANON:,} · 추가 글루 {GLUE_UNUSED:,} · RRSIG 만료 {RRSIG_EXPIRED:,} · TTL 0/짧음 572", AMBER),
        ("속도", "3.9ms/파일 (knot) · 13.6ms/파일 (nsd) · 2.48s/파일 (루트 존)", BLUE),
    ]
    for index, (label, value, color) in enumerate(rows):
        top = 532 + index * 44
        a = fade(u, 0.10 + index * 0.05)
        paste_text(img, label, 72, top + 5, 17, "semibold", MUTED, alpha=a)
        size = fit_size(value, "bold", 944 - 196, start=18)
        paste_text(img, value, 214, top, size, "bold", color, alpha=a)
    a2 = fade(u, 0.42)
    rounded(img, (72, 772, 852, 1044), CARD, radius=22, width=2, alpha=int(235 * a2))
    paste_text(img, "독립 도구 대조 — dnspython 2.9.2",
               96, 786, 16, "semibold", MUTED, alpha=a2)
    fitted(img, f"dnspython 이 읽은 {DNS_PARSED}개 파일 · 레코드 {REC_MATCH:,}/{REC_TOTAL:,} 일치 ({REC_RATE}%)", 96, 820, 756, 22,
           "extrabold", FG, alpha=a2)
    fitted(img, f"파일 통째 일치 {FILE_AGREE}/{DNS_PARSED} ({FILE_RATE}%) · 차이 {FILE_DIFF}은 중복·존 밖·CNAME 여럿", 96, 856, 756, 19,
           "semibold", CYAN, alpha=a2)
    fitted(img, f"TTL {TTL_SAME:,}/{TTL_TOTAL:,} ({TTL_RATE}%) · 이름 {NAMES_TOTAL:,}개 중 막음 {NAMES_BLOCK} = dnspython 거부 {NAMES_BLOCK}", 96, 890, 756, 19,
           "semibold", GREEN, alpha=a2)
    fitted(img, f"차이 {FILE_DIFF} = 중복 레코드 · CNAME/DNAME 여럿 · 존 밖 레코드 · RFC 3597 \\# — 그대로 적었다", 96, 924, 756, 19,
           "semibold", FG, alpha=a2)
    fitted(img, "dnspython 이 못 읽은 26개(새 타입 DELEG·ALIAS, 문법 오류)는 우리가 읽고 막는다", 96, 958, 756, 19,
           "semibold", AMBER, alpha=a2)
    fitted(img, f"루트 존은 막음 0 — 주의 {ROOT_WARN}건은 전부 SHA-1 DS · 참고 대부분 IPv6 비정본 표기", 96, 994, 756, 19,
           "bold", FG, alpha=a2)
    footer()(img)
    return img


def scene_danger(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=48)
    brand(img)
    paste_text(img, "한 줄이 존을 막는다", 72, 426, 38, "black", FG, alpha=fade(u, 0))
    cards = [
        ("www2 CNAME www.example.com", "뒤 점이 없어 origin 이 한 번 더 붙는다 — www.example.com.example.com.", "name-doubled-origin · 막음", RED),
        ("www CNAME ns1  +  www A 203.0.113.5", "CNAME 과 다른 타입은 같은 이름에 못 선다 (apex 는 더더욱)", "cname-coexist · 막음", AMBER),
        ("v=spf1 include:… include:… +all", "조회 10회 초과는 permerror · +all 은 모든 발신자를 허용", "mail-spf-lookups-over-10 · 막음", CYAN),
        ("child IN NS ns.child   (ns.child A 없음)", "in-bailiwick 위임 NS 의 글루가 없다 — 리졸버가 못 찾는다", "deleg-glue-missing · 막음", BLUE),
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
    img = dust(BASE.copy(), seed=49)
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
    paste_text(img, f"지적 {RESOLVED_FINDINGS}건 — before {BEFORE_RULES}종 → after 0종", 286, 758, 20, "semibold", FG, alpha=a2)
    a3 = fade(u, 0.4)
    rounded(img, (72, 826, 852, 994), CARD, radius=22, width=2, alpha=int(235 * a3))
    paste_text(img, "새 파일 한 장 · 원본 불변 · 다시 읽어 채점", 96, 842, 22, "bold", FG, alpha=a3)
    fitted(img, "자동 7건: TTL 1h→3600 · IPv6 2001:0DB8…→2001:db8::1 · CAA 따옴표 · DS 소문자 · 중복 3쌍 제거", 96, 880, 756, 19, "semibold", GREEN, alpha=a3)
    fitted(img, f"레코드 {AUTO_REC_IN}→{AUTO_REC_OUT} · 막음 {AUTO_BLOCK}→{AUTO_BLOCK} · 주의 {BEFORE_WARN}→{AUTO_WARN} · 참고 {BEFORE_NOTE}→{AUTO_NOTE} · 해결 {AUTO_RULES}종({AUTO_FINDINGS}건)", 96, 914, 756, 19, "semibold", FG, alpha=a3)
    fitted(img, "사람 몫: apex CNAME·순환·글루 없음·+all·만료된 RRSIG — 없는 것을 지어내지 않는다", 96, 948, 756, 19, "semibold", AMBER, alpha=a3)
    a4 = fade(u, 0.6)
    fitted(img, "검증 순서: check → fix --out → compare → diff", 72, 1016, 780, 21, "bold", BLUE, alpha=a4)
    footer("zone-guard · 새 파일 · 다시 읽어 채점")(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = dust(BASE.copy(), seed=50)
    brand(img)
    paste_text(img, "판정하지 않는 것", 72, 436, 40, "black", FG, alpha=fade(u, 0))
    lines = [
        "DNS 조회 없음(네트워크 없음) — 존이 실제로 위임됐는지 모른다",
        "서명 검증 없음 — RRSIG 시각·모양만, 암호 계산은 안 한다",
        "$INCLUDE·$GENERATE 는 펼치지 않는다 — 통과가 아니라 확인(hold)",
        "HINFO·LOC·NAPTR·SVCB 는 구조만 · RFC 3597 \\# 제네릭 RDATA 는 계산 안 함",
    ]
    for index, text in enumerate(lines):
        paste_text(img, "· " + text, 72, 496 + index * 48, 20, "semibold", MUTED,
                   alpha=fade(u, 0.05 + index * 0.06))
    a = fade(u, 0.3)
    rounded(img, (72, 716, 852, 944), CARD, radius=22, width=2, alpha=int(240 * a))
    paste_text(img, f"규칙 {RULES_TOTAL} · 툴 {TOOLS} · 테스트 {TESTS}", 96, 732, 34, "black", FG, alpha=a)
    paste_text(img, "마스터 파일 파서·규칙·대조 직접 구현 · 런타임 의존성 mcp 뿐", 96, 786, 19, "semibold", GREEN, alpha=a)
    paste_text(img, f"dnspython 대조 레코드 {REC_RATE}% · TTL {TTL_RATE}% · 이름 {NAMES_BLOCK}/{NAMES_BLOCK}", 96, 822, 20, "semibold", CYAN, alpha=a)
    paste_text(img, "모르는 것은 통과로 바꾸지 않는다 (확인 · hold)", 96, 858, 21, "semibold", AMBER, alpha=a)
    paste_text(img, "존 파일은 남에게 보내는 약속이다", 96, 894, 21, "bold", FG, alpha=a)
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
    paste_text(img, "레코드가 다 파싱돼도", 72, 438, 28, "semibold", CYAN)
    paste_text(img, "존은", 66, 478, 54, "black", FG)
    paste_text(img, "안 뜬다", 66, 542, 58, "black", GREEN)
    paste_text(img, "apex CNAME · 글루 없음 · CNAME 공존 · +all · 만료된 RRSIG", 72, 634, 19, "bold", RED)
    rounded(img, (72, 678, 852, 800), CARD, radius=22, width=2, alpha=235)
    paste_text(img, f"before 0 → after 100 · 해결 {RESOLVED_RULES}종 · 규칙 {RULES_TOTAL}종", 96, 694, 24, "bold", FG)
    paste_text(img, f"공개 존 {CORPUS_FILES}개: 레코드 {CORPUS_RECORDS:,} · 루트 존 막음 {ROOT_BLOCK} · dnspython {REC_RATE}%", 96, 732, 19, "semibold", GREEN)
    paste_text(img, f"파일 일치 {FILE_RATE}% · TTL {TTL_RATE}% · 툴 {TOOLS} · 테스트 {TESTS}", 96, 758, 17, "semibold", DIM)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day45.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day45-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day45-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/tmp/d45/reels-frames")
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
