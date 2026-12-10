"""번역문이 원문의 '구조'를 지켰는지 — 자리표시자·태그·URL·줄바꿈·공백.

여기서는 판정만 하고, 고치지 않는다. 자리표시자를 기계가 고치면 문장이 망가진다.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from . import icu

_PRINTF = re.compile(
    r"%(?:\((?P<name>[A-Za-z_][\w]*)\))?(?:(?P<index>\d+)\$)?[-+0#']*(?P<width>\d+|\*)?"
    r"(?:\.(?P<precision>\d+|\*(?:\d+\$)?))?(?P<length>hh|h|ll|l|q|L|z|t|j)?(?P<conv>[@diouxXeEfFgGaAcsp%])"
)
_SIMPLE_BRACE = re.compile(r"(?<!\{)\{([A-Za-z_][\w.]*|\d*)\}(?!\})")
_HTML = re.compile(r"<\s*(?P<close>/?)\s*(?P<name>[A-Za-z][\w:-]*)(?P<attrs>[^<>]*?)(?P<self>/?)>")
_URL = re.compile(r"https?://[^\s<>\"']+")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_SUBST = re.compile(r"%#@(\w+)@")
_CONTROL = {"\u200b": "ZWSP", "\u200c": "ZWNJ", "\u200d": "ZWJ", "\u2060": "WJ",
            "\ufeff": "BOM"}
_PUNCT = ":"
_KNOWN_TAGS = {"a", "abbr", "b", "br", "button", "code", "del", "div", "em", "h1", "h2",
               "h3", "h4", "h5", "h6", "hr", "i", "img", "ins", "label", "li", "link", "mark",
               "ol", "p", "pre", "retry", "s", "small", "span", "strong", "sub", "sup", "table",
               "td", "th", "tr", "u", "ul", "br/", "wbr"}


@dataclass
class PrintfToken:
    raw: str
    name: str = ""
    index: str = ""
    length: str = ""
    conversion: str = ""

    @property
    def kind(self) -> str:
        return f"{self.length}{self.conversion}"

    @property
    def slot(self) -> str:
        return self.name or self.index or ""


@dataclass
class Signature:
    printf: list[PrintfToken] = field(default_factory=list)
    substitutions: list[str] = field(default_factory=list)
    literal_percent: bool = False
    braces: set[str] = field(default_factory=set)
    positional_braces: int = 0
    icu_structure: icu.Structure | None = None
    html: Counter = field(default_factory=Counter)
    html_unbalanced: list[str] = field(default_factory=list)
    urls: int = 0
    emails: int = 0
    newlines: int = 0
    leading_space: bool = False
    trailing_space: bool = False
    controls: list[str] = field(default_factory=list)
    ellipsis: str = ""
    punctuation: str = ""


def _printf_tokens(text: str) -> tuple[list[PrintfToken], bool]:
    tokens: list[PrintfToken] = []
    literal = False
    for match in _PRINTF.finditer(text or ""):
        if match.group("conv") == "%":
            literal = True
            continue
        tokens.append(PrintfToken(raw=match.group(0), name=match.group("name") or "",
                                  index=match.group("index") or "",
                                  length=match.group("length") or "",
                                  conversion=match.group("conv") or ""))
    return tokens, literal


def _html_tags(text: str, known: set[str] | None = None) -> tuple[Counter, list[str]]:
    counter: Counter = Counter()
    stack: list[str] = []
    unbalanced: list[str] = []
    matches = list(_HTML.finditer(text or ""))
    closers = {match.group("name").lower() for match in matches if match.group("close")}
    reference = {name.lower() for name in (known or set())}
    for match in matches:
        name = match.group("name").lower()
        closing = bool(match.group("close"))
        self_closing = bool(match.group("self")) or name in {"br", "hr", "img", "input", "meta", "link"}
        # CLI 문장의 <file>·<commit> 같은 괄호 표기를 태그로 세지 않는다
        if not (closing or self_closing or name in closers or name in reference
                or "=" in match.group("attrs")):
            continue
        counter[name] += 1
        if self_closing:
            continue
        if closing:
            if stack and stack[-1] == name:
                stack.pop()
            elif name in stack:
                unbalanced.append(f"</{name}> 순서")
                while stack and stack[-1] != name:
                    stack.pop()
                if stack:
                    stack.pop()
            else:
                unbalanced.append(f"</{name}> 짝 없음")
        else:
            stack.append(name)
    unbalanced.extend(f"<{name}> 닫히지 않음" for name in stack)
    return counter, unbalanced


def extract(text: str, known_tags: set[str] | None = None) -> Signature:
    text = text or ""
    signature = Signature()
    if icu.looks_icu(text):
        try:
            signature.icu_structure = icu.structure(text)
        except icu.IcuError:
            signature.icu_structure = None
    signature.printf, signature.literal_percent = _printf_tokens(_SUBST.sub(" ", text))
    signature.substitutions = _SUBST.findall(text)
    if not icu.looks_icu(text):
        for match in _SIMPLE_BRACE.finditer(text):
            name = match.group(1)
            if name:
                signature.braces.add(name)
            else:
                signature.positional_braces += 1
    signature.html, signature.html_unbalanced = _html_tags(text, known_tags)
    signature.urls = len(_URL.findall(text))
    signature.emails = len(_EMAIL.findall(text))
    signature.newlines = text.count("\n")
    signature.leading_space = bool(text[:1]) and text[:1].isspace()
    signature.trailing_space = bool(text[-1:]) and text[-1:].isspace()
    signature.controls = sorted({label for char, label in _CONTROL.items() if char in text})
    if "…" in text:
        signature.ellipsis = "…"
    elif "..." in text:
        signature.ellipsis = "..."
    stripped = text.rstrip()
    signature.punctuation = ":" if stripped.endswith(":") else ""
    return signature


@dataclass
class Issue:
    kind: str
    detail: str
    severity: str = "block"


def diff(source: str, target: str) -> list[Issue]:
    """원문 → 번역문. 구조가 어긋난 자리만."""
    if target is None or not target.strip():
        return []
    left = extract(source)
    right = extract(target, set(left.html))
    issues: list[Issue] = []

    if left.icu_structure is not None or right.icu_structure is not None:
        issues.extend(_diff_icu(left, right))
    elif left.printf or right.printf or left.substitutions or right.substitutions:
        issues.extend(_diff_printf(left, right))
    else:
        issues.extend(_diff_braces(left, right))

    missing_tags = left.html - right.html
    extra_tags = right.html - left.html
    if missing_tags:
        issues.append(Issue("html-missing", "태그 사라짐: " + ", ".join(
            f"<{name}>×{count}" for name, count in missing_tags.items())))
    if extra_tags:
        issues.append(Issue("html-extra", "태그 늘어남: " + ", ".join(
            f"<{name}>×{count}" for name, count in extra_tags.items())))
    if right.html_unbalanced and not left.html_unbalanced:
        issues.append(Issue("html-unbalanced", "태그 짝: " + ", ".join(right.html_unbalanced[:3])))

    if right.urls < left.urls:
        issues.append(Issue("url-missing", f"URL {left.urls}개 → {right.urls}개"))
    if right.emails < left.emails:
        issues.append(Issue("email-missing", f"이메일 {left.emails}개 → {right.emails}개"))

    if right.newlines != left.newlines:
        issues.append(Issue("newline", f"줄바꿈 {left.newlines} → {right.newlines}", "info"))
    if left.leading_space and not right.leading_space:
        issues.append(Issue("leading-space", "앞 공백이 사라짐", "warn"))
    if left.trailing_space and not right.trailing_space:
        issues.append(Issue("trailing-space", "끝 공백이 사라짐", "warn"))
    if right.controls and not left.controls:
        issues.append(Issue("control-char", "보이지 않는 문자: " + ", ".join(right.controls)))
    if left.ellipsis and right.ellipsis and left.ellipsis != right.ellipsis:
        issues.append(Issue("ellipsis", f"말줄임 {left.ellipsis} → {right.ellipsis}", "info"))
    if bool(left.punctuation) != bool(right.punctuation):
        detail = "끝 콜론이 사라짐" if left.punctuation else "끝에 콜론이 생김"
        issues.append(Issue("punctuation", detail, "info"))
    return issues


def _diff_printf(left: Signature, right: Signature) -> list[Issue]:
    issues: list[Issue] = []
    if left.substitutions or right.substitutions:
        # Apple 의 %#@arg1@ 은 substitutions 표를 가리킨다 — 개수만 견준다
        if len(left.printf) + len(left.substitutions) != len(right.printf) + len(right.substitutions):
            issues.append(Issue("printf-count",
                                f"인자 {len(left.printf) + len(left.substitutions)}개 → "
                                f"{len(right.printf) + len(right.substitutions)}개"))
        return issues
    if left.printf and not right.printf:
        issues.append(Issue("printf-count", f"자리표시자 {len(left.printf)}개가 모두 사라짐"))
        return issues
    if left.literal_percent and not right.literal_percent and right.printf:
        issues.append(Issue("printf-escape", "%% 가 % 로 바뀜(한 개가 자리표시자가 됨)"))
    if len(left.printf) != len(right.printf):
        issues.append(Issue("printf-count", f"자리표시자 {len(left.printf)}개 → {len(right.printf)}개"))

    source_kinds = [token.kind for token in left.printf]
    target_kinds = [token.kind for token in right.printf]
    source_named = {token.name: token.kind for token in left.printf if token.name}
    target_named = {token.name: token.kind for token in right.printf if token.name}
    if len(source_named) == len(left.printf) and len(target_named) == len(right.printf) \
            and source_named and target_named:
        # 이름이 붙은 자리표시자는 순서가 자유롭다 — 이름→타입만 견준다
        if set(source_named) != set(target_named):
            issues.append(Issue("printf-name", f"이름 있는 자리표시자 "
                                               f"{sorted(source_named)} → {sorted(target_named)}"))
        elif source_named != target_named:
            lost = {name: kind for name, kind in source_named.items()
                    if target_named.get(name) != kind}
            if lost:
                issues.append(Issue("printf-type", "이름 있는 자리표시자 타입이 다름: " +
                                    ", ".join(f"%({name}){kind}" for name, kind in lost.items())))
        return issues
    source_index = [token.index for token in left.printf]
    target_index = [token.index for token in right.printf]
    source_all_indexed = bool(source_index) and all(source_index) and len(source_index) == len(left.printf)
    target_all_indexed = bool(target_index) and all(target_index) and len(target_index) == len(right.printf)

    def kinds_issue() -> None:
        lost = Counter(source_kinds) - Counter(target_kinds)
        added = Counter(target_kinds) - Counter(source_kinds)
        if lost:
            issues.append(Issue("printf-type", "원문에 있던 " + ", ".join(
                f"%{kind}" for kind, _ in lost.items())))
        if added:
            issues.append(Issue("printf-type", "번역문에만 있는 " + ", ".join(
                f"%{kind}" for kind, _ in added.items())))

    if target_all_indexed:
        numbers = [int(index) for index in target_index]
        if sorted(numbers) != list(range(1, len(numbers) + 1)):
            issues.append(Issue("printf-index", f"위치 번호가 1~{len(numbers)} 가 아님: "
                                                   f"{', '.join(target_index)}"))
        elif source_all_indexed:
            mapping = {int(token.index): token.kind for token in left.printf}
            found = {int(token.index): token.kind for token in right.printf}
            if mapping != found:
                kinds_issue()
        else:
            # 원문은 순서대로, 번역문은 위치를 붙여 어순만 바꿨다 — 타입만 맞으면 된다
            if Counter(source_kinds) != Counter(target_kinds):
                kinds_issue()
    elif source_all_indexed and right.printf:
        if Counter(source_kinds) != Counter(target_kinds):
            kinds_issue()
    else:
        if source_kinds != target_kinds:
            if Counter(source_kinds) == Counter(target_kinds):
                issues.append(Issue("printf-type", "순서가 바뀜 — 위치 지정(%1$s)이 필요함"))
            else:
                kinds_issue()

    left_named = [token.name for token in left.printf if token.name]
    right_named = [token.name for token in right.printf if token.name]
    if left_named and Counter(left_named) != Counter(right_named):
        issues.append(Issue("printf-name", f"이름 있는 자리표시자 {left_named} → {right_named}"))
    return issues

def _diff_braces(left: Signature, right: Signature) -> list[Issue]:
    issues: list[Issue] = []
    missing = left.braces - right.braces
    extra = right.braces - left.braces
    if missing:
        issues.append(Issue("brace-missing", "중괄호 인자 사라짐: " + ", ".join(sorted(missing))))
    if extra:
        issues.append(Issue("brace-extra", "번역문에만 있는 인자: " + ", ".join(sorted(extra))))
    if left.positional_braces != right.positional_braces:
        issues.append(Issue("brace-count", f"빈 중괄호 {left.positional_braces} → "
                                           f"{right.positional_braces}"))
    return issues


def _diff_icu(left: Signature, right: Signature) -> list[Issue]:
    issues: list[Issue] = []
    if left.icu_structure is None:
        if right.icu_structure is not None:
            for name in sorted(right.icu_structure.args):
                issues.append(Issue("icu-arg-extra", f"원문에 없는 인자: {name}"))
        return issues
    if right.icu_structure is None:
        issues.append(Issue("icu-broken", "ICU 구조를 읽을 수 없음"))
        return issues
    l_args, r_args = left.icu_structure.args, right.icu_structure.args
    missing = set(l_args) - set(r_args)
    extra = set(r_args) - set(l_args)
    if missing:
        issues.append(Issue("icu-arg-missing", "인자 사라짐: " + ", ".join(sorted(missing))))
    if extra:
        issues.append(Issue("icu-arg-extra", "번역문에만 있는 인자: " + ", ".join(sorted(extra))))
    for name in set(l_args) & set(r_args):
        if l_args[name] != r_args[name]:
            issues.append(Issue("icu-arg-type",
                                f"'{name}' 타입 {l_args[name]} → {r_args[name]}"))
    l_opts, r_opts = left.icu_structure.options, right.icu_structure.options
    for name, keys in l_opts.items():
        if name not in r_opts:
            continue
        left_keys, right_keys = set(keys), set(r_opts[name])
        if l_args.get(name) == "select":
            if left_keys != right_keys:
                issues.append(Issue("icu-select-keys",
                                    f"'{name}' 선택지 {sorted(left_keys)} → {sorted(right_keys)}"))
        else:
            dropped = {key for key in left_keys - right_keys if key.startswith("=")}
            if dropped:
                issues.append(Issue("icu-plural-exact",
                                    f"'{name}' 정확값 범주 사라짐: {sorted(dropped)}", "warn"))
    return issues
