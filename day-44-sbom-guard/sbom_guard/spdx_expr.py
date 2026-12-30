"""SPDX 라이선스 식 파서 — SPDX Annex D 의 문법을 직접 구현.

    expression  := or-expr
    or-expr     := and-expr ( OR and-expr )*
    and-expr    := with-expr ( AND with-expr )*
    with-expr   := primary ( WITH exception-id )?
    primary     := '(' or-expr ')' | license-id ['+']

라이선스 id·예외 id 는 SPDX License List(spdx_data.py)와 대조한다.
LicenseRef-… · DocumentRef-…:LicenseRef-… 는 목록에 없어도 사용자 정의로 인정한다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .errors import LicenseExpressionError
from .spdx_data import DEPRECATED_REPLACEMENT, EXCEPTION_IDS, LICENSE_IDS

_ID_RE = re.compile(r"^(LicenseRef-[A-Za-z0-9.\-]+|DocumentRef-[A-Za-z0-9.\-]+:LicenseRef-[A-Za-z0-9.\-]+|[A-Za-z0-9.\-]+)\+?$")
_SPECIAL = {"NONE", "NOASSERTION"}

_NETWORK_PREFIX = ("AGPL-",)
_NETWORK = {"SSPL-1.0"}
_STRONG_PREFIX = ("GPL-", "EUPL-")
_STRONG = {"OSL-3.0", "CPAL-1.0", "RPL-1.5", "RPL-1.1", "QPL-1.0", "CECILL-2.1"}
_WEAK_PREFIX = ("LGPL-", "MPL-", "EPL-", "CDDL-", "CPL-", "CC-BY-SA", "CECILL-C", "OSL-2.")
_WEAK = {"Artistic-2.0", "Zimbra-1.3", "Zimbra-1.4", "ErlPL-1.1"}
_RESTRICTED_PREFIX = ("CC-BY-NC", "CC-BY-ND", "CC-BY-NC-SA", "CC-BY-NC-ND")
_RESTRICTED = {"BUSL-1.1", "Elastic-2.0", "Commons-Clause", "PolyForm-Noncommercial-1.0.0",
               "PolyForm-Small-Business-1.0.0", "SSPL-1.0"}
_PERMISSIVE_PREFIX = ("BSD-", "Apache-", "MIT", "ISC", "Zlib", "X11", "Python-", "PSF-")
_PERMISSIVE = {"0BSD", "BSL-1.0", "Unlicense", "CC0-1.0", "WTFPL", "BlueOak-1.0.0",
               "PostgreSQL", "NCSA", "Vim", "Bouncy-Castle", "bzip2-1.0.6", "curl",
               "libpng-2.0", "OpenSSL", "UPL-1.0", "MS-PL", "MS-RL", "AFL-3.0"}


def classify_license(license_id: str) -> str:
    """라이선스 id 하나를 대략의 의무 갈래로 나눈다 (정책 경고용 — 법률 해석이 아니다)."""
    base = license_id.rstrip("+")
    if base.startswith("LicenseRef-") or ":LicenseRef-" in base:
        return "custom"
    if base in _SPECIAL:
        return "unknown"
    if base in _NETWORK or base.startswith(_NETWORK_PREFIX):
        return "network-copyleft"
    if base in _STRONG or base.startswith(_STRONG_PREFIX):
        return "strong-copyleft"
    if base in _WEAK or base.startswith(_WEAK_PREFIX):
        return "weak-copyleft"
    if base in _RESTRICTED or base.startswith(_RESTRICTED_PREFIX):
        return "restricted"
    if base in _PERMISSIVE or base.startswith(_PERMISSIVE_PREFIX):
        return "permissive"
    if base.startswith("CC-BY-"):
        return "attribution"
    if base.startswith("GFDL-"):
        return "weak-copyleft"
    return "other"


@dataclass
class Token:
    kind: str      # '(' · ')' · 'AND' · 'OR' · 'WITH' · 'ID'
    text: str
    pos: int


def tokenize(expr: str) -> list[Token]:
    toks: list[Token] = []
    i = 0
    n = len(expr)
    while i < n:
        ch = expr[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "(":
            toks.append(Token("(", ch, i))
            i += 1
            continue
        if ch == ")":
            toks.append(Token(")", ch, i))
            i += 1
            continue
        if ch in "*&|/":
            raise LicenseExpressionError(f"SPDX 식에 쓸 수 없는 글자 {ch!r} (위치 {i})")
        j = i
        while j < n and not expr[j].isspace() and expr[j] not in "()":
            if expr[j] in "*&|/":
                raise LicenseExpressionError(f"SPDX 식에 쓸 수 없는 글자 {expr[j]!r} (위치 {j})")
            j += 1
        word = expr[i:j]
        if word in ("AND", "OR", "WITH"):
            toks.append(Token(word, word, i))
        else:
            toks.append(Token("ID", word, i))
        i = j
    return toks


@dataclass
class ExprResult:
    valid: bool
    error: str = ""
    ids: list[str] = field(default_factory=list)                 # id (base, '+' 제거)
    plus: list[str] = field(default_factory=list)
    exceptions: list[str] = field(default_factory=list)
    licenserefs: list[str] = field(default_factory=list)
    deprecated: list[str] = field(default_factory=list)
    unknown_ids: list[str] = field(default_factory=list)
    unknown_exceptions: list[str] = field(default_factory=list)
    noassertion: bool = False
    mixed_ops_unparenthesized: bool = False
    has_parens: bool = False
    required_classes: set[str] = field(default_factory=set)

    def classes(self) -> set[str]:
        out = set()
        for i in self.ids:
            out.add(classify_license(i))
        return out

    def to_dict(self) -> dict:
        return {"valid": self.valid, "error": self.error, "ids": self.ids,
                "exceptions": self.exceptions, "licenserefs": self.licenserefs,
                "deprecated": self.deprecated, "unknown_ids": self.unknown_ids,
                "unknown_exceptions": self.unknown_exceptions, "noassertion": self.noassertion,
                "mixed_ops_unparenthesized": self.mixed_ops_unparenthesized,
                "required_classes": sorted(self.required_classes)}


def _looks_like_license_ref(word: str) -> bool:
    return word.startswith("LicenseRef-") or ":LicenseRef-" in word


def parse_expression(expr: str) -> ExprResult:
    """SPDX 식을 읽고 결과를 돌려준다. 문법 오류는 valid=False + error."""
    if not isinstance(expr, str) or not expr.strip():
        return ExprResult(valid=False, error="SPDX 식이 비어 있다")
    text = expr.strip()
    if text in _SPECIAL:
        return ExprResult(valid=True, noassertion=True)
    try:
        toks = tokenize(text)
    except LicenseExpressionError as exc:
        return ExprResult(valid=False, error=exc.message)
    res = ExprResult(valid=True)
    res.has_parens = any(t.kind == "(" for t in toks)
    has_and = any(t.kind == "AND" for t in toks)
    has_or = any(t.kind == "OR" for t in toks)
    res.mixed_ops_unparenthesized = has_and and has_or and not res.has_parens
    pos = 0

    def peek() -> Token | None:
        return toks[pos] if pos < len(toks) else None

    def take() -> Token:
        nonlocal pos
        t = toks[pos]
        pos += 1
        return t

    def note_id(word: str, allow_exception: bool = False):
        plus = word.endswith("+")
        base = word[:-1] if plus else word
        if _looks_like_license_ref(base):
            res.licenserefs.append(base)
            return
        if base in _SPECIAL:
            raise LicenseExpressionError(f"{base} 는 식 안에 쓸 수 없다 — 단독으로만")
        if base not in LICENSE_IDS:
            if not allow_exception:
                # 대소문자만 다른 경우 힌트
                low = {k.lower(): k for k in LICENSE_IDS}
                if base.lower() in low:
                    raise LicenseExpressionError(
                        f"모르는 라이선스 id {base!r} — SPDX 정본은 {low[base.lower()]!r}")
                res.unknown_ids.append(base)
                return
        if plus and base not in LICENSE_IDS:
            res.unknown_ids.append(base)
            return
        if base in res.ids:
            return
        res.ids.append(base)
        if plus:
            res.plus.append(base)
            if base + "+" in DEPRECATED_REPLACEMENT:
                res.deprecated.append(base + "+")
            elif LICENSE_IDS.get(base):
                res.deprecated.append(base + "+")
        elif LICENSE_IDS.get(base):
            res.deprecated.append(base)

    def parse_primary() -> set[str]:
        t = peek()
        if t is None:
            raise LicenseExpressionError("식이 라이선스 id 로 끝나지 않는다")
        if t.kind == "(":
            take()
            inner = parse_or()
            closing = peek()
            if closing is None or closing.kind != ")":
                raise LicenseExpressionError(f"여는 괄호의 짝이 없다 (위치 {t.pos})")
            take()
            return inner
        if t.kind != "ID":
            raise LicenseExpressionError(f"{t.text!r} 가 라이선스 id 자리에 있다 (위치 {t.pos})")
        take()
        word = t.text
        m = _ID_RE.match(word)
        if not m:
            raise LicenseExpressionError(f"라이선스 id 모양이 아니다: {word!r} (위치 {t.pos})")
        note_id(word)
        if peek() is not None and peek().kind == "ID":
            # 괄호 없이 두 id 가 붙어 있다 → AND/OR 빠짐
            raise LicenseExpressionError(
                f"{word!r} 뒤에 {peek().text!r} — AND·OR 없이 두 id 가 붙었다 (위치 {peek().pos})")
        return {classify_license(word)}

    def parse_with() -> set[str]:
        classes = parse_primary()
        if peek() is not None and peek().kind == "WITH":
            take()
            e = peek()
            if e is None or e.kind != "ID":
                raise LicenseExpressionError("WITH 뒤 예외 id 가 없다")
            take()
            exc_word = e.text
            if exc_word not in EXCEPTION_IDS:
                res.unknown_exceptions.append(exc_word)
            else:
                if EXCEPTION_IDS.get(exc_word):
                    res.deprecated.append(exc_word)
                res.exceptions.append(exc_word)
        return classes

    def parse_and() -> set[str]:
        classes = parse_with()
        while peek() is not None and peek().kind == "AND":
            take()
            classes = classes | parse_with()
        return classes

    def parse_or() -> set[str]:
        branches = [parse_and()]
        while peek() is not None and peek().kind == "OR":
            take()
            branches.append(parse_and())
        # OR 가지 중 하나를 고를 수 있으니, 모든 가지에 공통인 갈래만 의무다
        required = set(branches[0])
        for b in branches[1:]:
            required &= b
        return required

    try:
        required = parse_or()
        if pos < len(toks):
            t = toks[pos]
            if t.kind == ")":
                raise LicenseExpressionError(f"닫는 괄호가 짝 없이 나온다 (위치 {t.pos})")
            raise LicenseExpressionError(f"식 뒤에 남는 토큰 {t.text!r} (위치 {t.pos})")
    except LicenseExpressionError as exc:
        return ExprResult(valid=False, error=exc.message,
                          mixed_ops_unparenthesized=res.mixed_ops_unparenthesized)
    res.required_classes = required
    return res


def rewrite_deprecated(expr: str) -> tuple[str, list[str]]:
    """폐기된 id 를 교체표대로 바꾼 식을 돌려준다 — 토크만 바꾸고 나머지 글자는 그대로."""
    if not isinstance(expr, str) or not expr.strip():
        return expr, []
    text = expr.strip()
    if text in _SPECIAL:
        return text, []
    try:
        toks = tokenize(text)
    except LicenseExpressionError:
        return expr, []
    out: list[str] = []
    changed: list[str] = []
    pos = 0
    for t in toks:
        # 토큰 앞의 공백을 보존한다
        out.append(text[pos:t.pos])
        pos = t.pos + len(t.text)
        if t.kind == "ID" and t.text in DEPRECATED_REPLACEMENT:
            out.append(DEPRECATED_REPLACEMENT[t.text])
            changed.append(t.text)
        elif t.kind == "ID" and t.text.endswith("+") and t.text[:-1] in DEPRECATED_REPLACEMENT:
            out.append(DEPRECATED_REPLACEMENT[t.text])
            changed.append(t.text)
        else:
            out.append(t.text)
    out.append(text[pos:])
    new = "".join(out)
    return new, changed
