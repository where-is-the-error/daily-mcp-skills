"""글 — 웹폰트가 실제로 그려야 하는 문자를 세고, 무리 지어 요구한다.

폰트 검사는 "이 폰트에 무슨 글자가 있나"만으로는 부족하다. **이 사이트가 무슨 글자를
쓰는지**와 맞대야 한다. 그래서 여기서는

* 쓰는 글에서 문자를 모으고(공백·제어문자 구분),
* 무리(숫자·한글 음절·자모·문장부호·통화·화살표·이모지)로 나누고,
* 폰트가 그 무리를 얼마나 덮는지 센다.

한글 음절 11,172자 전체를 덮는지도 따로 센다 — 부분집합(subset) 폰트가 흔하기 때문이다.
정규화(NFC)는 **하지 않는다.** 브라우저도 하지 않으므로, 조합형 자모가 들어 있으면 그대로
'자모가 필요하다'고 말한다.
"""

from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass, field

HANGUL_FIRST, HANGUL_LAST = 0xAC00, 0xD7A3
HANGUL_SYLLABLES = HANGUL_LAST - HANGUL_FIRST + 1
JAMO_RANGES = ((0x1100, 0x11FF), (0x3131, 0x318E), (0xA960, 0xA97F), (0xD7B0, 0xD7FF))
CJK_RANGES = ((0x4E00, 0x9FFF), (0x3400, 0x4DBF), (0xF900, 0xFAFF))

PUNCTUATION = "·…—–‘’“”「」『』〈〉《》〔〕、。，．！？：；（）［］｛｝·※→←↑↓↔♠♣♥♦★☆○●◆■□▲△▽"
CURRENCY = "₩$€£¥¢₹"
ARROWS = "→←↑↓↔⇒⇐⇑⇓➔"
MATH = "±×÷≤≥≠∞√∑∏∫≈≡"
MARKS = "°※†‡§¶©®™"

UI_EXTRA = "／＼｜＋－＝％＆＃＠～"
ASCII_PUNCT = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"


def is_hangul_syllable(code: int) -> bool:
    return HANGUL_FIRST <= code <= HANGUL_LAST


def is_jamo(code: int) -> bool:
    return any(start <= code <= end for start, end in JAMO_RANGES)


def is_cjk_ideograph(code: int) -> bool:
    return any(start <= code <= end for start, end in CJK_RANGES) and not is_hangul_syllable(code)


def is_emoji(code: int) -> bool:
    return (
        0x1F300 <= code <= 0x1FAFF
        or 0x2600 <= code <= 0x27BF
        or code in (0xFE0F, 0x200D)
        or 0x1F000 <= code <= 0x1F2FF
    )


def is_variation_selector(code: int) -> bool:
    return 0xFE00 <= code <= 0xFE0F or 0xE0100 <= code <= 0xE01EF


def is_private_use(code: int) -> bool:
    return 0xE000 <= code <= 0xF8FF or 0xF0000 <= code <= 0x10FFFD


def is_combining(code: int) -> bool:
    return unicodedata.combining(chr(code)) != 0


def is_space(char: str) -> bool:
    return char in " \u00a0\u2007\u202f\t"


def classify(code: int) -> str:
    char = chr(code)
    if is_space(char):
        return "space"
    if code < 0x20 or code == 0x7F:
        return "control"
    if 0x30 <= code <= 0x39:
        return "digit"
    if is_hangul_syllable(code):
        return "hangul"
    if is_jamo(code):
        return "jamo"
    if is_cjk_ideograph(code):
        return "cjk"
    if is_variation_selector(code):
        return "variation"
    if is_emoji(code):
        return "emoji"
    if is_combining(code):
        return "combining"
    if is_private_use(code):
        return "private"
    if char in CURRENCY:
        return "currency"
    if char in ARROWS:
        return "arrow"
    if char in MATH:
        return "math"
    if char in MARKS:
        return "mark"
    if char in PUNCTUATION or char in UI_EXTRA or char in ASCII_PUNCT:
        return "punct"
    if char.isalpha():
        return "letter"
    return "other"


@dataclass
class TextProfile:
    text: str
    total_chars: int
    counts: dict[str, int] = field(default_factory=dict)
    codepoints: dict[int, int] = field(default_factory=dict)

    @property
    def unique(self) -> int:
        return len(self.codepoints)

    def classes(self) -> dict[str, int]:
        return dict(sorted(self.counts.items(), key=lambda item: -item[1]))

    def chars_of(self, kind: str) -> list[int]:
        return sorted(code for code in self.codepoints if classify(code) == kind)

    def top_missing_share(self) -> list[tuple[int, int]]:
        return sorted(self.codepoints.items(), key=lambda item: -item[1])


TAG_RE = re.compile(r"<[^>]+>")
SCRIPT_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
ENTITY_RE = re.compile(r"&[a-zA-Z#0-9]+;")


def looks_like_html(text: str) -> bool:
    return bool(re.search(r"<(!doctype|html|body|div|p|span|h[1-6]|a|li|table)\b", text,
                          re.IGNORECASE))


def extract_html_text(source: str) -> str:
    """HTML 에서 화면에 보이는 글자만 — script/style/주석/태그를 걷어낸다."""
    without_comments = re.sub(r"<!--.*?-->", " ", source, flags=re.DOTALL)
    without_scripts = SCRIPT_RE.sub(" ", without_comments)
    without_tags = TAG_RE.sub(" ", without_scripts)
    decoded = html.unescape(without_tags)
    return re.sub(r"[ \t\r\f\v]+", " ", decoded).replace("\n", " ").strip()


def profile_text(text: str) -> TextProfile:
    counts: dict[str, int] = {}
    codepoints: dict[int, int] = {}
    for char in text:
        code = ord(char)
        counts[classify(code)] = counts.get(classify(code), 0) + 1
        if classify(code) in ("control", "space"):
            continue
        codepoints[code] = codepoints.get(code, 0) + 1
    return TextProfile(text=text, total_chars=len(text), counts=counts, codepoints=codepoints)


def load_text(source: str, *, html_mode: bool | None = None) -> str:
    """문자열 자체인지, HTML 인지, 아니면 파일 경로인지 판단해 글자만 돌려준다."""
    from pathlib import Path

    candidate = Path(source).expanduser()
    if len(source) < 4096 and "\n" not in source and candidate.exists() and candidate.is_file():
        raw = candidate.read_text(encoding="utf-8", errors="replace")
        mode = looks_like_html(raw) if html_mode is None else html_mode
        return extract_html_text(raw) if mode else raw
    mode = looks_like_html(source) if html_mode is None else html_mode
    return extract_html_text(source) if mode else source


def required_groups(profile: TextProfile) -> dict[str, list[int]]:
    """이 글이 실제로 요구하는 무리 — 규칙이 이 목록을 돈다."""
    groups = {
        "digit": profile.chars_of("digit"),
        "hangul": profile.chars_of("hangul"),
        "jamo": profile.chars_of("jamo"),
        "punct": profile.chars_of("punct"),
        "currency": profile.chars_of("currency"),
        "arrow": profile.chars_of("arrow"),
        "math": profile.chars_of("math"),
        "mark": profile.chars_of("mark"),
        "emoji": profile.chars_of("emoji"),
        "private": profile.chars_of("private"),
        "letter": profile.chars_of("letter"),
        "cjk": profile.chars_of("cjk"),
        "combining": profile.chars_of("combining"),
        "variation": profile.chars_of("variation"),
    }
    return {name: codes for name, codes in groups.items() if codes}


def sample(codes: list[int], limit: int = 8) -> str:
    shown = "".join(chr(code) for code in codes[:limit])
    rest = len(codes) - len(codes[:limit])
    return shown + (f" …+{rest}" if rest > 0 else "")


def describe_code(code: int) -> str:
    if code < 0x20:
        return f"U+{code:04X}"
    char = chr(code)
    name = unicodedata.name(char, "")
    return f"'{char}' U+{code:04X}" + (f" {name}" if name else "")


def normalization_note(text: str) -> dict:
    nfc = unicodedata.normalize("NFC", text)
    nfd = unicodedata.normalize("NFD", text)
    return {
        "is_nfc": text == nfc,
        "is_nfd": text == nfd,
        "differs": nfc != nfd,
        "jamo_in_nfd": sum(1 for char in nfd if is_jamo(ord(char))),
    }
