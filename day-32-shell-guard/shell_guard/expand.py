"""셸이 단어 하나를 몇 개의 인자로 바꾸는지 계산한다.

`rm -rf $DIR` 은 DIR 이 `/tmp/build` 면 인자 하나지만 `"/tmp/my build"` 면 두 개다.
이 모델은 POSIX 의 순서를 그대로 따른다.

1. 물결·변수·명령 치환을 값으로 바꾼다 (따옴표 안이면 쪼개지 않는다)
2. **단어 전체**를 인용 여부로 표시한 글자열로 만든 뒤, 인용 밖 글자만 IFS 로 나눈다
   — 그래서 `a${X}b` 에 X="  " 가 들어가면 `a` 와 `b` 두 인자가 된다
3. 빈 결과는 인자가 통째로 사라진다 (따옴표 안 `""` 는 빈 인자로 남는다)
4. 인용 밖 결과에 `*?[` 가 있으면 경로 이름으로 늘어난다

값을 모르면 **모른다고** 돌려준다. 값을 지어내지 않는다.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field

from .lexer import ANSI, DOUBLE, ESCAPE, NONE, SINGLE, Expansion, Part, Word

DEFAULT_IFS = " \t\n"
UNKNOWN = "<값>"
BREAK = "\x00"          # "$@" 처럼 인용 안에서도 갈라지는 자리

TRIM_OPS = {"#", "##", "%", "%%", "/", "//", "^", "^^", ",", ",,"}


@dataclass
class Prediction:
    fields: list[str] = field(default_factory=list)
    unknown: bool = False                 # 값을 몰라 개수를 단정할 수 없다
    unknown_names: list[str] = field(default_factory=list)
    splittable: bool = False              # 값에 따라 인자가 늘어날 수 있다
    glob: bool = False                    # 경로 이름으로 늘어날 수 있다
    empty_removed: bool = False           # 빈 값이면 인자가 사라진다
    quoted_empty: bool = False            # 따옴표 안 빈 값 → 빈 인자 하나

    @property
    def count(self) -> int | None:
        return None if self.unknown else len(self.fields)

    def describe(self, name: str = "") -> str:
        head = f"{name}: " if name else ""
        if self.unknown:
            return head + f"인자 {len(self.fields)}개 + 모르는 값({', '.join(self.unknown_names)})"
        return head + f"인자 {len(self.fields)}개"


def _split_segments(segments: list[tuple[str, bool]], ifs: str = DEFAULT_IFS) -> list[str]:
    """(글자, 쪼갤 수 있나) 목록 → 인자들.

    쪼갤 수 있는 글자 중 IFS 화이트스페이스는 앞뒤를 버리고 연속을 하나로 보고,
    그 밖의 IFS 글자는 그 자체로 필드를 끝낸다(그래서 `a::b` 는 빈 칸이 하나 생긴다).
    """
    ws = "".join(ch for ch in ifs if ch in " \t\n") if ifs else ""
    other = "".join(ch for ch in ifs if ch not in " \t\n") if ifs else ""
    fields: list[str] = []
    current: list[str] = []
    quoted_empty = False
    pending_break = False

    def emit() -> None:
        nonlocal current, quoted_empty, pending_break
        fields.append("".join(current))
        current = []
        quoted_empty = False
        pending_break = False

    for text, splittable in segments:
        if not splittable:
            if text == BREAK:
                emit()
                continue
            if text:
                current.append(text)
            else:
                quoted_empty = True
            continue
        if not text:
            continue
        index = 0
        while index < len(text):
            ch = text[index]
            if ch in ws:
                if current or quoted_empty:
                    emit()
                index += 1
                while index < len(text) and text[index] in ws:
                    index += 1
                continue
            if ch in other:
                emit()
                pending_break = True
                index += 1
                continue
            current.append(ch)
            pending_break = False
            index += 1
    if current or quoted_empty or pending_break:
        emit()
    return fields


def field_split(text: str, ifs: str = DEFAULT_IFS) -> list[str]:
    """평문 하나를 IFS 로 나눈다 (인용 없는 한 덩어리와 같다)."""
    if not text:
        return []
    return _split_segments([(text, True)], ifs)


def quote_word(text: str) -> str:
    """사람이 읽을 수 있는 인용 — 이미 안전하면 그대로."""
    if text == "":
        return "''"
    if re.fullmatch(r"[A-Za-z0-9_@%+=:,./-]+", text):
        return text
    return shlex.quote(text)


def _default_text(exp: Expansion) -> str:
    if not exp.text.startswith("${") or not exp.text.endswith("}"):
        return ""
    inner = exp.text[2:-1]
    spot = inner.find(exp.op) if exp.op else -1
    if spot < 0:
        return ""
    return inner[spot + len(exp.op):]


def _value_of(exp: Expansion, values: dict[str, str]) -> tuple[str | None, bool]:
    """(값, 기본값이 쓰였나). 적용할 수 없는 연산자는 None(모른다)."""
    if exp.kind == "arith":
        return None, False
    if exp.kind in ("cmdsub", "backtick", "procsub"):
        return values.get(exp.text), False
    name = exp.name
    present = name in values
    value = values.get(name)
    op = exp.op
    if op == "length":
        return (None if value is None else str(len(value))), False
    if op in (":-", "-", ":=", "="):
        if value is None or (op.startswith(":") and value == ""):
            fallback = _default_text(exp)
            if "$" in fallback or "`" in fallback:
                return None, False        # 기본값 안의 확장은 펼치지 않는다 — 모른다
            return fallback, True
        return value, False
    if op in (":+", "+"):
        if value is None or (op.startswith(":") and value == ""):
            return "", False
        return _default_text(exp), True
    if op in TRIM_OPS or op:
        return None, False
    if not present:
        return None, False
    return value, False


def predict(word: Word, values: dict[str, str] | None = None) -> Prediction:
    """단어 하나가 만들어 낼 인자들. 값이 없으면 unknown 으로 표시한다."""
    result = Prediction()
    values = values or {}
    result.glob = word.has_glob or any(
        e.splittable and any(c in (values.get(e.name) or "") for c in "*?[")
        for e in word.exps if e.kind == "param")
    if not word.exps:
        result.fields = [word.text]
        return result

    segments: list[tuple[str, bool]] = []
    for piece in word.pieces:
        if isinstance(piece, Part):
            quoted = piece.quoted in (SINGLE, DOUBLE, ANSI, ESCAPE)
            segments.append((piece.text, not quoted))
            continue
        if piece.kind == "param" and piece.name == "@":
            listed = values.get("@")
            if listed is None:
                result.unknown = True
                result.unknown_names.append("$@")
                segments.append((UNKNOWN, piece.splittable))
                continue
            items = listed if isinstance(listed, list) else field_split(str(listed))
            for offset, item in enumerate(items):
                if offset:
                    segments.append((BREAK, False))
                segments.append((item, not piece.protected))
            continue
        value, _default = _value_of(piece, values)
        if value is None:
            result.unknown = True
            result.unknown_names.append(piece.text)
            if piece.splittable:
                result.splittable = True
                result.empty_removed = True
            segments.append((UNKNOWN, piece.splittable))
            continue
        if piece.splittable:
            result.splittable = True
            if value == "":
                result.empty_removed = True
            if any(c in value for c in "*?["):
                result.glob = True
        elif value == "":
            result.quoted_empty = True
        segments.append((value, piece.splittable))

    result.fields = _split_segments(segments)
    if not result.fields:
        result.empty_removed = True
    return result


def argv_of(words: list[Word], values: dict[str, str] | None = None) -> tuple[list[str], list[str]]:
    """명령 하나의 argv 예측 — (인자들, 모르는 값 이름들)."""
    out: list[str] = []
    unknown: list[str] = []
    for word in words:
        prediction = predict(word, values)
        if prediction.unknown:
            unknown.extend(prediction.unknown_names)
        out.extend(prediction.fields)
    return out, unknown


def split_risk(word: Word) -> tuple[bool, bool]:
    """(값에 따라 인자가 늘어날 수 있나, 빈 값이면 사라지나)."""
    splittable = any(e.splittable for e in word.exps)
    empty_removed = word.empty_possible
    return splittable, empty_removed
