#!/usr/bin/env python3
"""Day 37 릴스 — 1080x1920 / 30fps / 20.5초.

    python3 reels/build_reels.py                # 프레임 → reels-day37.mp4
    python3 reels/build_reels.py --frame 3.2    # 한 프레임 미리보기
    python3 reels/build_reels.py --poster       # 커버 이미지

0.0 ~ 1.6   훅     "비밀번호만 끄면 안전?" / "키 확인 없이 끄면 잠김" + 판정 0 → 100 (첫 프레임부터)
1.6 ~ 5.6   원리   첫 값이 이김 · Match 는 조건 · Include · sshd -T 가 진실 · 비밀번호 끄기 전에 키 확인
5.6 ~ 9.6   실측   공개 sshd_config 34개: 통과 0 · 주의 12 · 보류 22 · PermitRootLogin yes 7 · DSA HostKey 7 · GitHub 키 102개 대조 불일치 0
9.6 ~ 13.6  위험   PermitRootLogin yes + 비밀번호 · 개인키 0644 · authorized_keys 옵션 없는 키 144개 중 옵션 2개
13.6 ~ 16.4 고치기 before 0/100 보류 → after 100/100 통과 · 해결 60 · 하드닝 블록을 앞에 · 다시 읽어 채점
16.4 ~ 18.2 한계   판정하지 않는 것 · 규칙 142 · 툴 25 · 테스트 346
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
FONT_DIRS = [HERE / "fonts", BASE_DIR.parent / "day-31-font-guard" / "reels" / "fonts",
             BASE_DIR.parent / "day-25-k8s-guard" / "reels" / "fonts"]
WEIGHTS = {
    "black": "Pretendard-Black.otf",
    "extrabold": "Pretendard-ExtraBold.otf",
    "bold": "Pretendard-Bold.otf",
    "semibold": "Pretendard-SemiBold.otf",
    "medium": "Pretendard-Medium.otf",
}

SAFE_TOP, SAFE_BOTTOM, SAFE_RIGHT_X = 390, 1220, 860

# 실측값 (work/corpus-report.json · work/crosscheck.json, 2026-12-23 KST)
SSHD_FILES, SSHD_ENTRIES, SSHD_ISSUES = 34, 622, 7
SSHD_PASS, SSHD_WARN, SSHD_HOLD = 0, 12, 22
SSHD_MEDIAN, SSHD_MAX, SSHD_MS = 28, 84, 0.12
PERMIT_ROOT_YES, PASSWORD_YES, HOSTKEY_DSA, BANNER_MISSING = 7, 17, 7, 31
CLIENTALIVE_ZERO, LOGIN_GRACE_LONG, ALLOW_USERS_MISSING, MAXAUTH_WARN = 30, 30, 27, 27
CLIENT_FILES, CLIENT_PASS, CLIENT_WARN, CLIENT_HOLD, CLIENT_MEDIAN = 24, 4, 13, 7, 72
STRICT_NO, DEVNULL, ID_MISSING, STAR_FIRST, USER_ROOT = 7, 3, 11, 6, 3
AK_FILES, AK_KEYS, AK_WITH_OPTIONS, AK_DSA_FILES, AK_RSA_SMALL_FILES, AK_RSA2048, AK_RESTRICTED = 35, 144, 2, 3, 4, 23, 0
GH_USERS, GH_KEYS, GH_PARSE_FAIL = 57, 102, 0
GH_CRYPTO, GH_PARAMIKO = 101, 101
BEFORE_SCORE, AFTER_SCORE, RESOLVED, BEFORE_BLOCK, BEFORE_WARN = 0, 100, 60, 24, 32
RULES, TOOLS, TESTS = 142, 25, 346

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
    gd.ellipse((60, 520, 1000, 1380), fill=(12, 22, 34))
    gd.ellipse((240, 700, 760, 1180), fill=(6, 18, 26))
    glow = glow.filter(ImageFilter.GaussianBlur(190))
    return Image.blend(img, Image.blend(img, glow, 0.6), 0.5)


BASE = gradient().convert("RGBA")


def dust(img, seed: int = 37) -> Image.Image:
    rnd = random.Random(seed)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(110):
        x, y = rnd.randrange(0, W), rnd.randrange(0, H)
        r = rnd.choice((1, 1, 2))
        a = rnd.randrange(8, 26)
        d.ellipse((x, y, x + r, y + r), fill=(210, 230, 240, a))
    return Image.alpha_composite(img, layer)


def brand(img, day: str = "Day 37") -> None:
    w = paste_text(img, "1일 1스킬", 72, 398, 26, "extrabold", GREEN)
    paste_text(img, day, 72 + w + 14, 400, 24, "semibold", DIM)


def footer(text: str = "ssh-guard · sshd 를 sshd 처럼 읽는다"):
    def draw(img) -> None:
        rounded(img, (66, 1144, 852, 1198), (17, 23, 31), radius=27, width=0, alpha=235)
        paste_text(img, text, 90, 1158, 22, "semibold", (112, 126, 142))
    return draw


def badge(img, x, y, text, color, fill=None, size=24):
    width = int(font(size, "bold").getlength(text)) + 44
    rounded(img, (x, y, x + width, y + size + 26), fill or (22, 28, 38),
            radius=(size + 26) // 2, width=2, alpha=245, outline=tuple(color))
    paste_text(img, text, x + 22, y + 12, size, "bold", color)
    return width


# ------------------------------------------------------------------ 장면들
def scene_hook(u: float = 1.0) -> Image.Image:
    """첫 프레임부터 결론과 0→100 결과가 같이 보인다. 루프는 이 프레임 그대로."""
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, '"비밀번호만 끄면 안전?"', 72, 446, 38, "bold", MUTED)
    paste_text(img, "키 확인 없이 끄면 잠김", 70, 492, 58, "black", FG)
    paste_text(img, "sshd 는 첫 값이 이기고 Match 는 조건이다", 72, 580, 29, "bold", RED)
    rounded(img, (72, 646, 944, 890), (15, 21, 30), radius=26, width=2, alpha=240, outline=EDGE)
    paste_text(img, "판정", 96, 662, 24, "bold", MUTED)
    paste_text(img, "0", 96, 696, 72, "black", RED)
    paste_text(img, "100", 632, 696, 72, "black", GREEN)
    arrow_x = 96 + text_width("0", 72, "black") + 26
    d = ImageDraw.Draw(img)
    d.line((arrow_x, 736, 596, 736), fill=MUTED + (220,), width=6)
    d.polygon([(608, 736), (586, 722), (586, 750)], fill=MUTED + (220,))
    bar(img, 96, 790, 760, 26, 1.0, GREEN)
    paste_text(img, "before 0/100 보류 → after 100/100 통과 · 해결 60개", 96, 836, 24, "semibold", FG)
    badge(img, 72, 912, "잠금 없이 조이기 — 병렬 경로 먼저", CYAN)
    paste_text(img, "규칙 142종 · 공개 sshd_config 34개 실측", 72, 976, 26, "semibold", MUTED)
    paste_text(img, "통과 0 · 주의 12 · 보류 22", 72, 1020, 24, "bold", FG)
    footer()(img)
    return img


def scene_principle(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "sshd 는 설정이 아니라", 72, 438, 38, "black", FG, alpha=fade(u, 0))
    paste_text(img, "규칙서다", 72, 484, 44, "black", GREEN, alpha=fade(u, 0.08))
    paste_text(img, "같은 규칙을 sshd(8) 처럼 읽어야 유효 설정이 나온다", 72, 546, 20, "semibold", MUTED, alpha=fade(u, 0.14))
    rows = [
        ("#1 첫 값", "같은 지시어는 앞의 하나만 남는다", GREEN),
        ("#2 Match", "조건 맞는 접속에만 · Match all 로 끝", CYAN),
        ("#3 Include", "그 자리에 끼워 넣는다 · 진실은 sshd -T", AMBER),
    ]
    for index, (label, fact, color) in enumerate(rows):
        top = 588 + index * 78
        a = fade(u, 0.2 + index * 0.1)
        rounded(img, (72, top, 944, top + 68), (18, 25, 34), radius=18, width=2,
                alpha=int(235 * a), outline=tuple(color))
        paste_text(img, label, 94, top + 18, 24, "extrabold", color, alpha=a)
        paste_text(img, fact, 252, top + 20, 20, "semibold", FG, alpha=a)
    a3 = fade(u, 0.52)
    paste_text(img, "비밀번호를 끄기 전에", 72, 836, 28, "bold", FG, alpha=a3)
    paste_text(img, "authorized_keys 가 있는지 먼저 본다 — 없으면 통과가 아니라 보류", 72, 876, 21,
               "semibold", CYAN, alpha=a3)
    a4 = fade(u, 0.66)
    rounded(img, (72, 918, 852, 1014), (18, 26, 34), radius=20, width=2, alpha=int(230 * a4))
    paste_text(img, "ssh.socket 이 리스너를 쥐면 Port 변경만으로 안 옮겨진다", 96, 932, 21,
               "semibold", FG, alpha=a4)
    paste_text(img, "모르는 것은 통과로 바꾸지 않는다 (보류 또는 참고로 표시)", 96, 968, 21,
               "semibold", AMBER, alpha=a4)
    footer()(img)
    return img


def scene_measure(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, f"공개 sshd_config {SSHD_FILES}개를 실제로 읽었다", 72, 442, 40, "black", FG, alpha=fade(u, 0))
    paste_text(img, f"2026-12-23 · GitHub 코드 검색 · {SSHD_ENTRIES}줄 · 파싱 문제 {SSHD_ISSUES}건 · 원문은 저장소에 안 넣음",
               72, 498, 19, "semibold", MUTED, alpha=fade(u, 0.08))
    rows = [
        ("판정", f"통과 {SSHD_PASS} · 주의 {SSHD_WARN} · 보류 {SSHD_HOLD} · 점수 중앙 {SSHD_MEDIAN} · 최고 {SSHD_MAX}", GREEN),
        ("자주 걸림", f"Banner 없음 {BANNER_MISSING} · ClientAlive 0 {CLIENTALIVE_ZERO} · LoginGrace>60 {LOGIN_GRACE_LONG}", AMBER),
        ("위험", f"PermitRootLogin yes {PERMIT_ROOT_YES} · DSA HostKey {HOSTKEY_DSA} · PasswordAuth yes {PASSWORD_YES}", RED),
        ("ssh_config", f"{CLIENT_FILES}개 · 통과 {CLIENT_PASS} · 주의 {CLIENT_WARN} · 보류 {CLIENT_HOLD} · Strict no {STRICT_NO}", CYAN),
        ("authorized_keys", f"{AK_FILES}개 {AK_KEYS}키 · 옵션 있음 {AK_WITH_OPTIONS} · DSA {AK_DSA_FILES} · RSA<2048 {AK_RSA_SMALL_FILES}", BLUE),
    ]
    for index, (label, value, color) in enumerate(rows):
        top = 548 + index * 58
        a = fade(u, 0.12 + index * 0.06)
        paste_text(img, label, 72, top + 6, 20, "semibold", MUTED, alpha=a)
        paste_text(img, value, 258, top, 20, "bold", color, alpha=a)
    a2 = fade(u, 0.45)
    rounded(img, (72, 852, 852, 1088), CARD, radius=22, width=2, alpha=int(235 * a2))
    paste_text(img, "독립 구현과 대조", 96, 868, 22, "semibold", MUTED, alpha=a2)
    paste_text(img, f"GitHub {GH_USERS}명 공개키 {GH_KEYS}개 → 파싱 {GH_KEYS}/{GH_KEYS} · 불일치 0", 96, 898, 24,
               "extrabold", FG, alpha=a2)
    paste_text(img, f"cryptography {GH_CRYPTO}/{GH_CRYPTO} · paramiko {GH_PARAMIKO}/{GH_PARAMIKO} (sk 1 제외)", 96, 938, 21,
               "semibold", CYAN, alpha=a2)
    paste_text(img, f"sshd_config 한 파일 중앙 {SSHD_MS}ms · 파싱 문제 {SSHD_ISSUES}건", 96, 972, 21,
               "semibold", AMBER, alpha=a2)
    paste_text(img, f"RSA 2048 키 {AK_RSA2048}개 · 옵션 붙은 키 {AK_WITH_OPTIONS}/{AK_KEYS}", 96, 1010, 23, "bold", FG, alpha=a2)
    footer()(img)
    return img


def scene_danger(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "뚫리는 세 가지", 72, 428, 42, "black", FG, alpha=fade(u, 0))
    cards = [
        ("PermitRootLogin yes + PasswordAuth yes", "sshd-permit-root-yes · 막음", "root 비밀번호가 열린다", RED),
        ("개인키 파일 권한 0644", "key-private-perms · 막음", "남이 읽고 쓸 수 있다", CYAN),
        ("authorized_keys 옵션 없는 키", "ak-unrestricted-key · 주의", f"공개 {AK_KEYS}키 중 옵션 {AK_WITH_OPTIONS}개 · restricted {AK_RESTRICTED}", AMBER),
    ]
    for index, (code, fact, result, color) in enumerate(cards):
        top = 498 + index * 136
        a = fade(u, 0.08 + index * 0.12)
        rounded(img, (72, top, 944, top + 128), (28, 18, 20), radius=22, width=2,
                alpha=int(240 * a), outline=color)
        paste_text(img, code, 96, top + 8, 26, "bold", FG, alpha=a)
        paste_text(img, fact, 96, top + 46, 22, "semibold", MUTED, alpha=a)
        paste_text(img, result, 96, top + 84, 27, "extrabold", color, alpha=a)
    a3 = fade(u, 0.6)
    paste_text(img, "규칙 142종 · 막음 39 · 주의 69 · 참고 33 · 확인 1", 72, 1046, 25, "bold", CYAN, alpha=a3)
    footer()(img)
    return img


def scene_fix(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "고친 뒤 다시 잰다", 72, 442, 42, "black", FG, alpha=fade(u, 0))
    a = fade(u, 0.08)
    rounded(img, (72, 508, 470, 672), (28, 18, 18), radius=22, width=2, alpha=int(240 * a),
            outline=RED)
    paste_text(img, "before", 96, 526, 23, "bold", RED, alpha=a)
    paste_text(img, f"{BEFORE_SCORE}/100", 96, 558, 46, "black", FG, alpha=a)
    paste_text(img, f"막음 {BEFORE_BLOCK} · 보류", 96, 620, 24, "bold", RED, alpha=a)
    rounded(img, (546, 508, 944, 672), (16, 30, 24), radius=22, width=2, alpha=int(240 * a),
            outline=GREEN)
    paste_text(img, "after", 570, 526, 23, "bold", GREEN, alpha=a)
    paste_text(img, f"{AFTER_SCORE}/100", 570, 558, 46, "black", FG, alpha=a)
    paste_text(img, "막음 0 · 통과", 570, 620, 24, "bold", GREEN, alpha=a)
    d = ImageDraw.Draw(img)
    d.line((486, 590, 528, 590), fill=MUTED + (int(220 * a),), width=6)
    d.polygon([(534, 590), (516, 578), (516, 602)], fill=MUTED + (int(220 * a),))
    a2 = fade(u, 0.24)
    bar(img, 72, 712, 776, 24, AFTER_SCORE / 100, GREEN, alpha=a2)
    paste_text(img, "해결", 72, 758, 26, "semibold", MUTED, alpha=a2)
    paste_text(img, f"{RESOLVED}개", 168, 750, 34, "black", GREEN, alpha=a2)
    paste_text(img, "새로 생김 0 · 남음 0", 262, 760, 21, "semibold", FG, alpha=a2)
    a3 = fade(u, 0.4)
    rounded(img, (72, 826, 852, 976), CARD, radius=22, width=2, alpha=int(235 * a3))
    paste_text(img, "하드닝 블록은 앞에 · 원본은 새 파일에", 96, 846, 24, "bold", FG, alpha=a3)
    paste_text(img, "쓴 뒤 다시 읽어 채점 · HostKey 는 쌓이므로 DSA 줄만 지운다", 96, 886, 21, "semibold", GREEN, alpha=a3)
    paste_text(img, "키 없이 비밀번호를 끄면 통과가 아니라 보류", 96, 932, 22, "semibold", MUTED, alpha=a3)
    a4 = fade(u, 0.6)
    paste_text(img, "원본 덮어쓰기 거부 · 새 파일만", 72, 1006, 26, "bold", BLUE, alpha=a4)
    footer("ssh-guard · 새 파일 · 다시 읽어 채점")(img)
    return img


def scene_limits(u: float) -> Image.Image:
    img = dust(BASE.copy())
    brand(img)
    paste_text(img, "판정하지 않는 것", 72, 436, 40, "black", FG, alpha=fade(u, 0))
    lines = [
        "실제 서버 상태 (sshd -T · ssh.socket · 방화벽 · fail2ban)",
        "비밀번호 강도 · 계정 잠금 · 접속 성공 여부",
        "키 소유자(uid) · 네트워크 경로",
        "상대 Include 는 포함한 파일 폴더 기준 (오프라인이기 때문)",
    ]
    for index, text in enumerate(lines):
        paste_text(img, "· " + text, 72, 500 + index * 54, 24, "semibold", MUTED,
                   alpha=fade(u, 0.05 + index * 0.06))
    a = fade(u, 0.3)
    rounded(img, (72, 742, 852, 946), CARD, radius=22, width=2, alpha=int(240 * a))
    paste_text(img, f"규칙 {RULES} · 툴 {TOOLS} · 테스트 {TESTS}", 96, 762, 36, "black", FG, alpha=a)
    paste_text(img, "공개키 와이어 형식 · openssh-key-v1 · sshd_config 파서 직접 구현", 96, 816, 21,
               "semibold", GREEN, alpha=a)
    paste_text(img, "개인키 내용은 출력하지 않는다 — 형식·암호 유무·지문만", 96, 852, 21, "semibold", CYAN, alpha=a)
    paste_text(img, "읽지 못한 것은 통과가 아니다", 96, 892, 24, "bold", AMBER, alpha=a)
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
    paste_text(img, "비밀번호 끄기 전에,", 72, 438, 26, "semibold", CYAN)
    paste_text(img, "키부터", 66, 478, 56, "black", GREEN)
    paste_text(img, "본다", 66, 542, 56, "black", FG)
    paste_text(img, "첫 값 · Match · Include · authorized_keys · known_hosts", 72, 632, 21, "bold", RED)
    rounded(img, (72, 676, 852, 792), CARD, radius=22, width=2, alpha=235)
    paste_text(img, "before 0 → after 100 · 해결 60 · 규칙 142종", 96, 692, 24, "bold", FG)
    paste_text(img, "공개 sshd_config 34개: 통과 0 · 주의 12 · 보류 22", 96, 730, 20, "semibold", GREEN)
    paste_text(img, f"공개키 102개 대조 불일치 0 · 툴 {TOOLS} · 테스트 {TESTS} · Day 37", 96, 756, 18, "semibold", DIM)
    bar(img, 72, 856, 700, 20, 1.0, GREEN)
    paste_text(img, "개인키 내용은 출력하지 않는다 · 모르면 보류", 72, 890, 21, "bold", CYAN)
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
    parser.add_argument("--out", default=str(HERE.parent / "reels-day37.mp4"))
    parser.add_argument("--audio", default=str(HERE.parent / "reels-day37-audio.wav"))
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args(argv)

    base = HERE.parent
    if args.poster:
        path = base / "reels-day37-poster.png"
        build_poster().save(path)
        print(path)
        return 0
    if args.frame is not None:
        path = base / "reels" / f"frame-{args.frame:.2f}.png"
        render(args.frame).save(path)
        print(path)
        return 0

    frames = Path("/workspace/tmp/d37/frames")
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
