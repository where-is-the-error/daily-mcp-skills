"""SPDX 표기 — 라이선스 문자열을 식으로 읽고, 정책에 맞대어 한 가지로 줄인다.

레지스트리가 주는 라이선스는 세 가지 모양으로 온다.

1. SPDX 식: `MIT`, `Apache-2.0`, `(MIT OR GPL-3.0-only)`, `GPL-2.0-only WITH Classpath-exception-2.0`
2. 자유 텍스트: `MIT License`, `BSD License`, `The Apache Software License, Version 2.0`
3. 비어 있음 / `UNKNOWN` / `SEE LICENSE IN LICENSE.txt`

여기서는 1을 제대로 읽고(AND/OR/WITH/괄호), 2를 **보수적으로** 1로 바꾸며,
3은 모른다고 말한다. 법률 판단은 하지 않는다 — 계열(copyleft 강도)만 나눈다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# ---------------------------------------------------------------- 계열

PUBLIC_DOMAIN = "public-domain"
PERMISSIVE = "permissive"
WEAK = "weak-copyleft"
STRONG = "strong-copyleft"
NETWORK = "network-copyleft"
SOURCE_AVAILABLE = "source-available"
PROPRIETARY = "proprietary"
UNKNOWN = "unknown"

FAMILY_ORDER = {
    PUBLIC_DOMAIN: 0,
    PERMISSIVE: 1,
    WEAK: 2,
    STRONG: 3,
    SOURCE_AVAILABLE: 4,
    NETWORK: 5,
    PROPRIETARY: 6,
    UNKNOWN: 7,
}

FAMILY_LABEL = {
    PUBLIC_DOMAIN: "퍼블릭 도메인",
    PERMISSIVE: "허용형",
    WEAK: "약한 카피레프트",
    STRONG: "강한 카피레프트",
    NETWORK: "네트워크 카피레프트",
    SOURCE_AVAILABLE: "소스 공개형(비OSI)",
    PROPRIETARY: "독점",
    UNKNOWN: "모름",
}

_FAMILY_BY_ID: dict[str, str] = {}


def _add(family: str, *ids: str) -> None:
    for item in ids:
        _FAMILY_BY_ID[item.upper()] = family


_add(PUBLIC_DOMAIN, "CC0-1.0", "UNLICENSE", "0BSD", "WTFPL", "CC-PDDC")
_add(PERMISSIVE, "MIT", "MIT-0", "APACHE-2.0", "APACHE-1.1", "BSD-2-CLAUSE", "BSD-3-CLAUSE",
     "BSD-3-CLAUSE-CLEAR", "ISC", "ZLIB", "BLUEOAK-1.0.0", "PSF-2.0", "PYTHON-2.0", "BSL-1.0",
     "MS-PL", "POSTGRESQL", "X11", "MIRROR", "MITNFA", "OFL-1.1", "CC-BY-4.0", "CC-BY-3.0",
     "APACHE-2.0-OR-MIT")
_add(WEAK, "LGPL-2.1-ONLY", "LGPL-2.1-OR-LATER", "LGPL-3.0-ONLY", "LGPL-3.0-OR-LATER",
     "MPL-2.0", "EPL-1.0", "EPL-2.0", "CDDL-1.0", "CDDL-1.1", "MS-RL")
_add(STRONG, "GPL-2.0-ONLY", "GPL-2.0-OR-LATER", "GPL-3.0-ONLY", "GPL-3.0-OR-LATER",
     "GPL-2.0+", "GPL-3.0+", "GFDL-1.3-ONLY", "GFDL-1.3-OR-LATER", "OSL-3.0")
_add(SOURCE_AVAILABLE, "SSPL-1.0", "BUSL-1.1", "ELASTIC-2.0", "COMMONS-CLAUSE", "POLYFORM-NONCOMMERCIAL-1.0.0")
_add(NETWORK, "AGPL-3.0-ONLY", "AGPL-3.0-OR-LATER", "AGPL-3.0+", "AGPL-1.0-ONLY", "GPL-3.0-WITH-AGPL-3.0")
_add(PROPRIETARY, "PROPRIETARY", "COMMERCIAL", "UNLICENSED")

# SPDX 가 폐기(deprecated)한 표기 — "only" 인지 "or-later" 인지 흐려진다
DEPRECATED_IDS = {
    "GPL-2.0": "GPL-2.0-only (또는 그 이후)",
    "GPL-3.0": "GPL-3.0-only (또는 그 이후)",
    "LGPL-2.1": "LGPL-2.1-only (또는 그 이후)",
    "LGPL-3.0": "LGPL-3.0-only (또는 그 이후)",
    "AGPL-3.0": "AGPL-3.0-only (또는 그 이후)",
    "GPL-2.0+": "GPL-2.0-or-later",
    "GPL-3.0+": "GPL-3.0-or-later",
    "AGPL-3.0+": "AGPL-3.0-or-later",
}

KNOWN_SPDX = set(_FAMILY_BY_ID) | {
    "GPL-2.0", "GPL-3.0", "LGPL-2.1", "LGPL-3.0", "AGPL-3.0",
    "CC-BY-SA-4.0", "CC-BY-NC-4.0", "CC-BY-NC-SA-4.0", "NCSA", "AFL-3.0", "ARTISTIC-2.0",
    "CECILL-2.1", "EUPL-1.2", "IPL-1.0", "MPL-1.1", "SENDMAIL", "OPENSSL", "CURL",
}

# 자유 텍스트 → SPDX. 확신하는 것만 적는다. 애매하면 여기 없다.
_FREE_TEXT = (
    (r"^mit\b|mit license|the mit license", "MIT"),
    (r"^apache[- ]?(software[- ]?)?(license)?[- ,]*v?2|apache 2", "Apache-2.0"),
    (r"^bsd[- ]?3|3-clause|new bsd|modified bsd", "BSD-3-Clause"),
    (r"^bsd[- ]?2|2-clause|simplified bsd", "BSD-2-Clause"),
    (r"^bsd\b|bsd license", "BSD-3-Clause"),
    (r"^apache software license", "Apache-2.0"),  # 많은 PyPI 패키지가 그냥 BSD 라고만 적는다
    (r"^isc\b", "ISC"),
    (r"^mpl[- ]?2|mozilla public license 2", "MPL-2.0"),
    (r"^lgpl|lesser general public", "LGPL-3.0-only"),
    (r"^agpl|affero", "AGPL-3.0-only"),
    (r"^gpl[- ]?v?3|gnu general public license v3", "GPL-3.0-only"),
    (r"^gpl[- ]?v?2|gnu general public license v2", "GPL-2.0-only"),
    (r"^gpl\b|gnu general public", "GPL-3.0-only"),
    (r"^psf|python software foundation", "PSF-2.0"),
    (r"^(the )?unlicense", "Unlicense"),
    (r"^cc0", "CC0-1.0"),
    (r"^sspl", "SSPL-1.0"),
    (r"^busl|business source", "BUSL-1.1"),
    (r"^elastic license", "Elastic-2.0"),
    (r"^zlib", "Zlib"),
    (r"^artistic", "Artistic-2.0"),
    (r"^epl|eclipse public", "EPL-2.0"),
    (r"^cddl", "CDDL-1.0"),
    (r"^eupl", "EUPL-1.2"),
)

_UNKNOWN_TOKENS = {"", "unknown", "none", "n/a", "na", "other", "see license", "proprietary"}


def normalization_note(raw: str) -> str:
    """자유 텍스트를 SPDX 로 바꿨을 때, 원문과 바꾼 값을 함께 남긴다."""
    text = (raw or "").strip()
    if not text:
        return ""
    canonical = from_free_text(text)
    return canonical if canonical and canonical.upper() != text.upper() else ""


def from_free_text(raw: str) -> str | None:
    text = (raw or "").strip()
    if not text:
        return None
    lowered = text.lower()
    if lowered.startswith("see license in") or lowered in _UNKNOWN_TOKENS:
        return None
    for pattern, spdx in _FREE_TEXT:
        if re.search(pattern, lowered):
            return spdx
    if re.fullmatch(r"[A-Za-z0-9.+\-() ]+", text) and text.upper() in KNOWN_SPDX:
        return text.upper() if text.upper() in {"MIT", "ISC"} else text
    return None


# ---------------------------------------------------------------- 식

@dataclass
class Expr:
    kind: str  # lic | and | or | with
    value: str = ""
    left: "Expr | None" = None
    right: "Expr | None" = None

    def licenses(self) -> list[str]:
        if self.kind == "lic":
            return [self.value]
        if self.kind == "with":
            return self.left.licenses() if self.left else []
        out: list[str] = []
        for side in (self.left, self.right):
            if side is not None:
                out.extend(side.licenses())
        return out

    def text(self) -> str:
        if self.kind == "lic":
            return self.value
        if self.kind == "with":
            return f"({self.left.text()} WITH {self.value})" if self.left else f"WITH {self.value}"
        joiner = " AND " if self.kind == "and" else " OR "
        return f"({self.left.text()}{joiner}{self.right.text()})"


class ParseError(ValueError):
    pass


_TOKEN = re.compile(r"\(|\)|[^\s()]+", re.UNICODE)


def parse_expression(raw: str) -> Expr:
    text = (raw or "").strip()
    if not text:
        raise ParseError("빈 라이선스")
    if text.upper() in {"UNKNOWN", "NONE", "N/A", "NOASSERTION"}:
        raise ParseError(f"값 없음: {text}")
    tokens = _TOKEN.findall(text)
    position = 0

    def peek() -> str | None:
        return tokens[position] if position < len(tokens) else None

    def take() -> str:
        nonlocal position
        if position >= len(tokens):
            raise ParseError("식이 일찍 끝났습니다")
        token = tokens[position]
        position += 1
        return token

    def parse_or() -> Expr:
        node = parse_and()
        while peek() and peek().upper() == "OR":
            take()
            node = Expr("or", left=node, right=parse_and())
        return node

    def parse_and() -> Expr:
        node = parse_with()
        while peek() and peek().upper() == "AND":
            take()
            node = Expr("and", left=node, right=parse_with())
        return node

    def parse_with() -> Expr:
        node = parse_atom()
        while peek() and peek().upper() == "WITH":
            take()
            exception = take()
            node = Expr("with", value=exception, left=node)
        return node

    def parse_atom() -> Expr:
        token = take()
        if token == "(":
            node = parse_or()
            if take() != ")":
                raise ParseError("괄호가 닫히지 않았습니다")
            return node
        if token == ")":
            raise ParseError("예상치 못한 ')'")
        if token.upper() in {"AND", "OR", "WITH"}:
            raise ParseError(f"연산자가 먼저 왔습니다: {token}")
        # 이미 SPDX id 면(폐기된 표기 포함) 자유 텍스트 변환을 거치지 않는다
        if token.upper() in KNOWN_SPDX or token.upper() in DEPRECATED_IDS:
            return Expr("lic", value=token)
        # LicenseRef-… 는 SPDX 표기이지만 표준 목록 밖이다
        canonical = from_free_text(token) or token
        return Expr("lic", value=canonical)

    node = parse_or()
    if position != len(tokens):
        raise ParseError(f"남은 토큰: {' '.join(tokens[position:])}")
    return node


# ---------------------------------------------------------------- 정책

@dataclass
class Policy:
    """프로젝트가 받아들이는 라이선스. 기본값은 'MIT 로 배포하는 앱'이다."""

    allow_families: tuple[str, ...] = (PUBLIC_DOMAIN, PERMISSIVE)
    warn_families: tuple[str, ...] = (WEAK,)
    block_families: tuple[str, ...] = (NETWORK, SOURCE_AVAILABLE, PROPRIETARY)
    allow_ids: tuple[str, ...] = ()
    block_ids: tuple[str, ...] = ()
    project_license: str = "MIT"

    def status_of(self, spdx_id: str) -> str:
        upper = spdx_id.upper()
        if upper in {item.upper() for item in self.block_ids}:
            return "block"
        if upper in {item.upper() for item in self.allow_ids}:
            return "ok"
        family = family_of(spdx_id)
        if family in self.block_families:
            return "block"
        if family in self.warn_families:
            return "warn"
        if family in self.allow_families:
            return "ok"
        return "warn"


def family_of(spdx_id: str) -> str:
    upper = (spdx_id or "").upper()
    if upper in _FAMILY_BY_ID:
        return _FAMILY_BY_ID[upper]
    if upper.startswith("AGPL"):
        return NETWORK
    if upper.startswith("LGPL"):
        return WEAK
    if upper.startswith("GPL"):
        return STRONG
    if upper.startswith("CC-BY-SA") or upper.startswith("CC-BY-NC"):
        return STRONG
    if upper.startswith("LICENSEREF-"):
        return UNKNOWN
    return UNKNOWN


_SEVERITY = {"ok": 0, "warn": 1, "block": 2}


@dataclass
class Verdict:
    status: str
    spdx: str
    ids: list[str] = field(default_factory=list)
    chosen: str = ""
    deprecated: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    alternatives: list[str] = field(default_factory=list)
    error: str = ""

    def families(self) -> list[str]:
        return sorted({family_of(item) for item in self.ids}, key=lambda name: FAMILY_ORDER.get(name, 99))


def evaluate(raw: str, policy: Policy | None = None) -> Verdict:
    policy = policy or Policy()
    text = (raw or "").strip()
    if not text:
        return Verdict("block", "", error="라이선스 없음")
    try:
        expr = parse_expression(text)
    except ParseError as exc:
        return Verdict("warn", text, error=str(exc))

    ids = expr.licenses()
    deprecated = [item for item in ids if item.upper() in DEPRECATED_IDS]
    unknown = [item for item in ids if item.upper() not in KNOWN_SPDX and not item.upper().startswith("LICENSEREF-")]

    # OR 는 고르면 되므로 가장 좋은 쪽, AND 는 둘 다 지켜야 하므로 가장 나쁜 쪽
    def walk(node: Expr) -> tuple[str, str, list[str]]:
        if node.kind == "lic":
            return policy.status_of(node.value), node.value, []
        if node.kind == "with":
            status, value, alternatives = walk(node.left)
            # 예외 조항이 붙으면 해석이 갈린다 — 한 단계 보수적으로
            if status == "ok":
                status = "warn"
            return status, value, alternatives
        left = walk(node.left)
        right = walk(node.right)
        if node.kind == "and":
            status = max(left[0], right[0], key=lambda item: _SEVERITY[item])
            chosen = left[1] if _SEVERITY[left[0]] >= _SEVERITY[right[0]] else right[1]
            return status, chosen, left[2] + right[2]
        status = min(left[0], right[0], key=lambda item: _SEVERITY[item])
        better = left if _SEVERITY[left[0]] <= _SEVERITY[right[0]] else right
        worse = right if better is left else left
        alternatives = left[2] + right[2] + [f"{worse[1]} ({worse[0]})"]
        return status, better[1], alternatives

    status, chosen, alternatives = walk(expr)
    if unknown and status == "ok":
        status = "warn"
    return Verdict(status, text, ids=ids, chosen=chosen, deprecated=deprecated,
                    unknown=unknown, alternatives=alternatives)


def describe(verdict: Verdict) -> str:
    if verdict.error and not verdict.ids:
        return verdict.error
    return verdict.spdx


def families_text(verdict: Verdict) -> str:
    return " · ".join(FAMILY_LABEL.get(name, name) for name in verdict.families()) or "모름"
