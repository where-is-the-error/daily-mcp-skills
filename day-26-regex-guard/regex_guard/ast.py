"""정규식 AST — `re` 가 만든 구문 트리를 우리 모양으로 다시 세운다.

원본 엔진(`re._parser`)은 이미 정확한 파서다. 여기서는 그 결과를 **문자 집합·반복·분기**로
된 우리 노드로 옮기고, 그 위에서 '받아 주는 문자', '비어도 되는가', '몇 글자', '반복이 몇 겹'을
계산한다. 판정 로직은 전부 이 노드 위에서 돌아간다.
"""

from __future__ import annotations

import re
import warnings
from dataclasses import dataclass, field
from typing import Iterator, Sequence as TSequence

from .charset import CharSet, category, dot, MAX_CP


# ── 노드 ────────────────────────────────────────────────────────────────────
class Node:
    """모든 노드의 부모 — 방문·출력용."""

    __slots__ = ()


@dataclass(frozen=True)
class Lit(Node):
    """문자 한 개를 받는 집합."""
    cs: CharSet


@dataclass(frozen=True)
class Seq(Node):
    items: tuple[Node, ...]


@dataclass(frozen=True)
class Alt(Node):
    branches: tuple[Node, ...]


@dataclass(frozen=True)
class Rep(Node):
    body: Node
    min: int
    max: int | None          # None = 무한
    greedy: bool = True
    possessive: bool = False


@dataclass(frozen=True)
class Group(Node):
    body: Node
    index: int | None = None
    name: str | None = None
    atomic: bool = False


@dataclass(frozen=True)
class Look(Node):
    body: Node
    direction: int           # 1 = 앞(lookahead), -1 = 뒤(lookbehind)
    negative: bool = False


@dataclass(frozen=True)
class Anchor(Node):
    kind: str                # start/start_str/end/end_str/word/nonword/line...


@dataclass(frozen=True)
class Backref(Node):
    index: int | None = None
    name: str | None = None
    ignore_case: bool = False


@dataclass(frozen=True)
class Cond(Node):
    index: int
    yes: Node
    no: Node


@dataclass(frozen=True)
class Empty(Node):
    pass


# ── 파싱 결과 ───────────────────────────────────────────────────────────────
@dataclass
class Parsed:
    pattern: str
    flags: int
    root: Node
    error: str | None = None
    warnings: tuple[str, ...] = ()
    source_flags: int = 0

    @property
    def ok(self) -> bool:
        return self.error is None

    def flag_names(self) -> list[str]:
        names = []
        for bit, name in (
            (re.IGNORECASE, "IGNORECASE"),
            (re.MULTILINE, "MULTILINE"),
            (re.DOTALL, "DOTALL"),
            (re.VERBOSE, "VERBOSE"),
            (re.ASCII, "ASCII"),
            (re.LOCALE, "LOCALE"),
        ):
            if self.flags & bit:
                names.append(name)
        return names


def _cat(name: str, ascii_only: bool) -> CharSet:
    return category(name, ascii_only=ascii_only)


def _set_from_items(items, ascii_only: bool) -> CharSet:
    """`IN` 안쪽 항목들 → CharSet. NEGATE 는 마지막에 처리한다."""
    import re._constants as C

    acc = CharSet.empty()
    negate = False
    for op, av in items:
        if op is C.NEGATE:
            negate = True
        elif op is C.LITERAL:
            acc = acc.union(CharSet.char(av))
        elif op is C.RANGE:
            acc = acc.union(CharSet.of((av[0], av[1])))
        elif op is C.CATEGORY:
            acc = acc.union(_set_from_category(av, ascii_only))
        elif op is C.BIGCHARSET:
            for _block, chunk in av[1].items():
                for lo, hi in chunk:
                    acc = acc.union(CharSet.of((lo, hi)))
        elif op is C.CHARSET:  # pragma: no cover - 구형식
            for lo, hi in av:
                acc = acc.union(CharSet.of((lo, hi)))
        else:  # pragma: no cover - 방어
            raise ValueError(f"모르는 집합 항목: {op}")
    return acc.complement() if negate else acc


def _set_from_category(av, ascii_only: bool) -> CharSet:
    import re._constants as C

    if av in (C.CATEGORY_DIGIT, C.CATEGORY_UNI_DIGIT):
        return _cat("digit", ascii_only)
    if av in (C.CATEGORY_NOT_DIGIT, C.CATEGORY_UNI_NOT_DIGIT):
        return _cat("digit", ascii_only).complement()
    if av in (C.CATEGORY_SPACE, C.CATEGORY_UNI_SPACE):
        return _cat("space", ascii_only)
    if av in (C.CATEGORY_NOT_SPACE, C.CATEGORY_UNI_NOT_SPACE):
        return _cat("space", ascii_only).complement()
    if av in (C.CATEGORY_WORD, C.CATEGORY_UNI_WORD):
        return _cat("word", ascii_only)
    if av in (C.CATEGORY_NOT_WORD, C.CATEGORY_UNI_NOT_WORD):
        return _cat("word", ascii_only).complement()
    if av in (C.CATEGORY_LINEBREAK, C.CATEGORY_UNI_LINEBREAK):
        return _cat("linebreak", False)
    if av in (C.CATEGORY_NOT_LINEBREAK, C.CATEGORY_UNI_NOT_LINEBREAK):
        return _cat("linebreak", False).complement()
    if av in (C.CATEGORY_LOC_WORD,):
        return _cat("word", ascii_only=True)
    if av in (C.CATEGORY_LOC_NOT_WORD,):
        return _cat("word", ascii_only=True).complement()
    return CharSet.everything()  # pragma: no cover


_AT_KINDS = {
    "AT_BEGINNING": "start",
    "AT_BEGINNING_LINE": "start_line",
    "AT_BEGINNING_STRING": "start_str",
    "AT_END": "end",
    "AT_END_LINE": "end_line",
    "AT_END_STRING": "end_str",
    "AT_BOUNDARY": "word",
    "AT_NON_BOUNDARY": "nonword",
    "AT_UNI_BOUNDARY": "word",
    "AT_UNI_NON_BOUNDARY": "nonword",
    "AT_LOC_BOUNDARY": "word",
    "AT_LOC_NON_BOUNDARY": "nonword",
}


def _build(ops, ascii_only: bool, dotall: bool = False) -> Node:
    import re._constants as C

    items: list[Node] = []
    for op, av in ops:
        name = op.name
        if op is C.LITERAL:
            items.append(Lit(CharSet.char(av)))
        elif op is C.NOT_LITERAL:
            items.append(Lit(CharSet.char(av).complement()))
        elif op is C.ANY:
            items.append(Lit(dot(dotall)))
        elif op is C.ANY_ALL:
            items.append(Lit(dot(True)))
        elif op is C.IN:
            items.append(Lit(_set_from_items(av, ascii_only)))
        elif op is C.CATEGORY:
            items.append(Lit(_set_from_category(av, ascii_only)))
        elif op is C.BRANCH:
            branches = tuple(_build(branch, ascii_only, dotall) for branch in av[1])
            items.append(Alt(branches))
        elif op is C.SUBPATTERN:
            group, add_flags, _del_flags, sub = av
            body = _build(sub, ascii_only, dotall)
            items.append(Group(body, index=group))
        elif op is C.ATOMIC_GROUP:
            items.append(Group(_build(av, ascii_only, dotall), atomic=True))
        elif op in (C.MAX_REPEAT, C.MIN_REPEAT, C.POSSESSIVE_REPEAT):
            minimum, maximum, sub = av
            items.append(Rep(
                _build(sub, ascii_only, dotall),
                min=minimum,
                max=None if maximum in (C.MAXREPEAT, MAX_CP) else maximum,
                greedy=op is not C.MIN_REPEAT,
                possessive=op is C.POSSESSIVE_REPEAT,
            ))
        elif op is C.ASSERT:
            direction, sub = av
            items.append(Look(_build(sub, ascii_only, dotall), direction=direction, negative=False))
        elif op is C.ASSERT_NOT:
            direction, sub = av
            items.append(Look(_build(sub, ascii_only, dotall), direction=direction, negative=True))
        elif op is C.AT:
            items.append(Anchor(_AT_KINDS.get(av.name, "other")))
        elif op is C.GROUPREF:
            items.append(Backref(index=av if isinstance(av, int) else None,
                                 name=None if isinstance(av, int) else av))
        elif op is C.GROUPREF_EXISTS:
            group, yes, no = av
            items.append(Cond(group, _build(yes, ascii_only, dotall),
                              _build(no, ascii_only, dotall)))
        elif op is C.FAILURE:
            items.append(Empty())
        elif op is C.NEGATE:  # pragma: no cover - IN 안에서만
            continue
        else:  # pragma: no cover - 방어
            raise ValueError(f"모르는 opcode: {name}")
    if not items:
        return Empty()
    if len(items) == 1:
        return items[0]
    return Seq(tuple(items))


def _name_groups(node: Node, names: dict[int, str]) -> Node:
    """컴파일 결과의 groupindex 로 이름 있는 그룹을 표시한다."""
    if isinstance(node, Group):
        body = _name_groups(node.body, names)
        name = names.get(node.index) if node.index is not None else None
        return Group(body, index=node.index, name=name, atomic=node.atomic)
    if isinstance(node, Seq):
        return Seq(tuple(_name_groups(item, names) for item in node.items))
    if isinstance(node, Alt):
        return Alt(tuple(_name_groups(branch, names) for branch in node.branches))
    if isinstance(node, Rep):
        return Rep(_name_groups(node.body, names), node.min, node.max, node.greedy,
                   node.possessive)
    if isinstance(node, Look):
        return Look(_name_groups(node.body, names), node.direction, node.negative)
    if isinstance(node, Cond):
        return Cond(node.index, _name_groups(node.yes, names), _name_groups(node.no, names))
    return node


def parse(pattern: str, flags: int = 0) -> Parsed:
    """패턴 하나를 파싱한다. 컴파일 오류·경고도 함께 담는다."""
    import re._parser as parser

    if isinstance(pattern, bytes):  # pragma: no cover - 방어
        raise TypeError("bytes 패턴은 지원하지 않는다")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            sub = parser.parse(pattern, flags)
            effective = sub.state.flags
            ascii_only = bool(effective & re.ASCII) or bool(effective & re.LOCALE)
            root = _build(list(sub), ascii_only, bool(effective & re.DOTALL))
            try:
                names = {index: name for name, index in
                         re.compile(pattern, flags).groupindex.items()}
            except re.error:  # pragma: no cover - 파싱은 됐는데 컴파일 실패
                names = {}
            if names:
                root = _name_groups(root, names)
            error = None
        except Exception as exc:  # noqa: BLE001 - 오류 문구를 그대로 보고한다
            effective = flags
            root = Empty()
            error = str(exc)
        messages = tuple(str(w.message) for w in caught)
    return Parsed(pattern=pattern, flags=effective, root=root, error=error,
                  warnings=messages, source_flags=effective)


# ── 성질 계산 ───────────────────────────────────────────────────────────────
def walk(node: Node) -> Iterator[Node]:
    yield node
    if isinstance(node, Seq):
        for item in node.items:
            yield from walk(item)
    elif isinstance(node, Alt):
        for branch in node.branches:
            yield from walk(branch)
    elif isinstance(node, Rep):
        yield from walk(node.body)
    elif isinstance(node, Group):
        yield from walk(node.body)
    elif isinstance(node, Look):
        yield from walk(node.body)
    elif isinstance(node, Cond):
        yield from walk(node.yes)
        yield from walk(node.no)


def nullable(node: Node) -> bool:
    """빈 문자열을 받아 주는가 (모든 경로가 0글자)."""
    if isinstance(node, (Empty, Anchor, Look)):
        return True
    if isinstance(node, Lit):
        return False
    if isinstance(node, Backref):
        return True  # 참조한 그룹이 비면 빈 문자열을 받는다
    if isinstance(node, Seq):
        return all(nullable(item) for item in node.items)
    if isinstance(node, Alt):
        return any(nullable(branch) for branch in node.branches)
    if isinstance(node, Rep):
        return node.min == 0 or nullable(node.body)
    if isinstance(node, Group):
        return nullable(node.body)
    if isinstance(node, Cond):
        return nullable(node.yes) or nullable(node.no)
    return True  # pragma: no cover


def can_be_empty_only(node: Node) -> bool:
    """0글자만 받는가 (고정 0폭) — `^`, `(?=a)` 따위."""
    return nullable(node) and max_len(node) == 0


def first(node: Node) -> CharSet:
    if isinstance(node, Lit):
        return node.cs
    if isinstance(node, (Empty, Anchor, Look, Backref)):
        return CharSet.empty()
    if isinstance(node, Seq):
        acc = CharSet.empty()
        for item in node.items:
            acc = acc.union(first(item))
            if not nullable(item):
                break
        return acc
    if isinstance(node, Alt):
        acc = CharSet.empty()
        for branch in node.branches:
            acc = acc.union(first(branch))
        return acc
    if isinstance(node, Rep):
        return first(node.body)
    if isinstance(node, Group):
        return first(node.body)
    if isinstance(node, Cond):
        return first(node.yes).union(first(node.no))
    return CharSet.empty()  # pragma: no cover


def last(node: Node) -> CharSet:
    if isinstance(node, Lit):
        return node.cs
    if isinstance(node, (Empty, Anchor, Look, Backref)):
        return CharSet.empty()
    if isinstance(node, Seq):
        acc = CharSet.empty()
        for item in reversed(node.items):
            acc = acc.union(last(item))
            if not nullable(item):
                break
        return acc
    if isinstance(node, Alt):
        acc = CharSet.empty()
        for branch in node.branches:
            acc = acc.union(last(branch))
        return acc
    if isinstance(node, Rep):
        return last(node.body)
    if isinstance(node, Group):
        return last(node.body)
    if isinstance(node, Cond):
        return last(node.yes).union(last(node.no))
    return CharSet.empty()  # pragma: no cover


def alphabet(node: Node) -> CharSet:
    """패턴이 받아 주는 모든 문자."""
    acc = CharSet.empty()
    for sub in walk(node):
        if isinstance(sub, Lit):
            acc = acc.union(sub.cs)
    return acc


def min_len(node: Node) -> int:
    if isinstance(node, Lit):
        return 1
    if isinstance(node, (Empty, Anchor, Look, Backref)):
        return 0
    if isinstance(node, Seq):
        return sum(min_len(item) for item in node.items)
    if isinstance(node, Alt):
        return min((min_len(b) for b in node.branches), default=0)
    if isinstance(node, Rep):
        return node.min * min_len(node.body)
    if isinstance(node, Group):
        return min_len(node.body)
    if isinstance(node, Cond):
        return min(min_len(node.yes), min_len(node.no))
    return 0  # pragma: no cover


def max_len(node: Node) -> int | None:
    if isinstance(node, Lit):
        return 1
    if isinstance(node, (Empty, Anchor, Look)):
        return 0
    if isinstance(node, Backref):
        return None
    if isinstance(node, Seq):
        total = 0
        for item in node.items:
            sub = max_len(item)
            if sub is None:
                return None
            total += sub
        return total
    if isinstance(node, Alt):
        values = [max_len(b) for b in node.branches]
        return None if any(v is None for v in values) else max(values, default=0)
    if isinstance(node, Rep):
        body = max_len(node.body)
        if body is None:
            return None if node.max != 0 else 0
        return None if node.max is None else body * node.max
    if isinstance(node, Group):
        return max_len(node.body)
    if isinstance(node, Cond):
        values = [max_len(node.yes), max_len(node.no)]
        return None if any(v is None for v in values) else max(values)
    return None  # pragma: no cover


def star_height(node: Node, depth: int = 0) -> int:
    """반복 양화가 몇 겹으로 겹치는가 (`(a+)+` = 2겹)."""
    if isinstance(node, Rep):
        owns = 1 if node.max is None else 0
        here = depth + owns
        return max(here, star_height(node.body, here)) if owns else star_height(node.body, depth)
    best = depth
    for sub in _children(node):
        best = max(best, star_height(sub, depth))
    return best


def _children(node: Node) -> list[Node]:
    if isinstance(node, Seq):
        return list(node.items)
    if isinstance(node, Alt):
        return list(node.branches)
    if isinstance(node, Rep):
        return [node.body]
    if isinstance(node, Group):
        return [node.body]
    if isinstance(node, Look):
        return [node.body]
    if isinstance(node, Cond):
        return [node.yes, node.no]
    return []


def group_count(node: Node) -> int:
    return sum(1 for sub in walk(node) if isinstance(sub, Group) and sub.index is not None)


def has_backref(node: Node) -> bool:
    return any(isinstance(sub, Backref) for sub in walk(node))


def has_lookaround(node: Node) -> bool:
    return any(isinstance(sub, Look) for sub in walk(node))


def has_atomic(node: Node) -> bool:
    if isinstance(node, Group) and node.atomic:
        return True
    if isinstance(node, Rep) and node.possessive:
        return True
    return any(has_atomic(sub) for sub in _children(node))


def anchors(node: Node) -> list[str]:
    return [sub.kind for sub in walk(node) if isinstance(sub, Anchor)]


def example(node: Node) -> str:
    """이 노드가 받아 주는 가장 짧은 문자열 하나 (참고용, 정확한 최소값은 아님)."""
    if isinstance(node, Lit):
        return node.cs.sample() or "a"
    if isinstance(node, (Empty, Anchor, Look, Backref)):
        return ""
    if isinstance(node, Seq):
        return "".join(example(item) for item in node.items)
    if isinstance(node, Alt):
        return example(node.branches[0]) if node.branches else ""
    if isinstance(node, Rep):
        return example(node.body) * max(node.min, 1 if node.max is None else node.min)
    if isinstance(node, Group):
        return example(node.body)
    if isinstance(node, Cond):
        return example(node.yes)
    return ""  # pragma: no cover


def followers(root: Node, target: Node, after: CharSet | None = None) -> CharSet:
    """`target` 바로 뒤에 올 수 있는 문자 집합 (반복이면 한 바퀴 돌아 자기 앞으로도)."""
    after = after if after is not None else CharSet.empty()
    if root is target:
        return after
    if isinstance(root, Seq):
        acc = after
        result = CharSet.empty()
        for item in reversed(root.items):
            result = result.union(followers(item, target, acc))
            acc = acc.union(first(item)) if nullable(item) else first(item)
        return result
    if isinstance(root, Alt):
        result = CharSet.empty()
        for branch in root.branches:
            result = result.union(followers(branch, target, after))
        return result
    if isinstance(root, Rep):
        loop_back = first(root.body) if (root.max is None or root.max > 1) else CharSet.empty()
        return followers(root.body, target, after.union(loop_back))
    if isinstance(root, Group):
        return followers(root.body, target, after)
    if isinstance(root, Look):
        return followers(root.body, target, CharSet.empty())
    if isinstance(root, Cond):
        return followers(root.yes, target, after).union(followers(root.no, target, after))
    return CharSet.empty()


def prefix_example(root: Node, target: Node) -> str:
    """`target` 앞부분을 최소한으로 채운 문자열 (공격 문자열의 접두사)."""
    if root is target:
        return ""
    if isinstance(root, Seq):
        out = ""
        for item in root.items:
            if item is target or _contains(item, target):
                return out + prefix_example(item, target)
            out += example(item)
        return out
    if isinstance(root, Alt):
        for branch in root.branches:
            if _contains(branch, target):
                return prefix_example(branch, target)
        return ""
    if isinstance(root, (Rep, Group, Look, Cond)):
        for child in _children(root):
            if _contains(child, target):
                return prefix_example(child, target)
    return ""


def _contains(root: Node, target: Node) -> bool:
    return any(sub is target for sub in walk(root))


def top_level_anchored(node: Node) -> tuple[bool, bool]:
    """앞/뒤가 '입력 전체'에 고정돼 있는가(`\\A`/`\\Z` 또는 fullmatch 수준)."""
    root = node
    if isinstance(root, Group) and root.index is None:
        root = root.body
    if not isinstance(root, Seq):
        items = [root]
    else:
        items = list(root.items)
    start = bool(items) and isinstance(items[0], Anchor) and items[0].kind in ("start_str", "start")
    end = bool(items) and isinstance(items[-1], Anchor) and items[-1].kind in ("end_str", "end")
    return start, end


def _lit_repr(cs: CharSet) -> str:
    if cs.is_empty():
        return "[]"
    if cs.size() == 1 and cs.ranges[0][0] == cs.ranges[0][1]:
        cp = cs.ranges[0][0]
        if 0x20 <= cp < 0x7F:
            ch = chr(cp)
            return ch if ch.isalnum() else "\\" + ch
        return f"\\u{cp:04x}"
    samples = cs.samples(3)
    if cs.size() <= 3 and samples:
        return "[" + "".join(samples) + "]"
    return "[…]"


def render(node: Node) -> str:
    """사람이 읽을 축약형 — 원문 그대로가 아니라 '무엇이 겹쳤는지' 보여 주는 용도."""
    if isinstance(node, Lit):
        return _lit_repr(node.cs)
    if isinstance(node, Empty):
        return ""
    if isinstance(node, Seq):
        return "".join(render(item) for item in node.items)
    if isinstance(node, Alt):
        return "(?:" + "|".join(render(b) for b in node.branches) + ")"
    if isinstance(node, Rep):
        body = render(node.body)
        if not isinstance(node.body, (Lit, Group)):
            body = "(?:" + body + ")"
        span = "" if node.max is None else f"{{{node.min},{node.max}}}"
        if node.max is None:
            span = "*" if node.min == 0 else "+"
        elif node.max == 1 and node.min == 0:
            span = "?"
        elif node.max == 1 and node.min == 1:
            span = ""
        quant = span + ("?" if not node.greedy else "") + ("+" if node.possessive else "")
        return body + quant
    if isinstance(node, Group):
        inner = render(node.body)
        if node.atomic:
            return f"(?>{inner})"
        return f"({inner})"
    if isinstance(node, Look):
        lead = "(?<=" if node.direction < 0 else "(?="
        if node.negative:
            lead = "(?<!" if node.direction < 0 else "(?!"
        return lead + render(node.body) + ")"
    if isinstance(node, Anchor):
        return {
            "start": "^", "start_str": "\\A", "end": "$", "end_str": "\\Z",
            "start_line": "^", "end_line": "$", "word": "\\b", "nonword": "\\B",
        }.get(node.kind, "(anchor)")
    if isinstance(node, Backref):
        return f"\\{node.index}" if node.index is not None else f"(?P={node.name})"
    if isinstance(node, Cond):
        return f"(?({node.index}){render(node.yes)}|{render(node.no)})"
    return "?"  # pragma: no cover
