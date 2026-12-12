"""정적 위험 후보 — 엔진을 돌리기 전에 '겹치는 반복'을 찾는다.

백트래킹 폭발은 한 문장으로 줄어든다. **같은 문자를 두 겹으로 셀 수 있으면** 엔진은
경우의 수를 다 try 한다. `(a+)+` 는 `a` 를 바깥 반복과 안쪽 반복이 둘 다 먹을 수 있어서
`aaaa…!` 에서 지수적으로 늘어난다. `(ab+)+` 는 안쪽이 `b`, 바깥이 다시 `a` 로 시작하므로
겹치지 않는다 — 이 차이를 계산으로 가른다.

여기서 내는 것은 **후보**다. 실제 폭발 여부는 measure 가 자식 프로세스에서 잰다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import ast
from .charset import CharSet

KILLERS = "!#Z_-\n\t ="


def _unwrap(node: ast.Node) -> ast.Node:
    while isinstance(node, ast.Group) and not node.atomic:
        node = node.body
    return node


@dataclass(frozen=True)
class Candidate:
    kind: str
    severity: str            # block | warn | info
    label: str               # 겹친 노드의 축약형
    body: str
    loop: CharSet
    index: int
    note: str
    nested: int = 1

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "severity": self.severity,
            "label": self.label,
            "body": self.body,
            "loop": (self.loop.sample() or "?"),
            "index": self.index,
            "note": self.note,
            "nested": self.nested,
        }


def _is_growing(node: ast.Rep) -> bool:
    return node.max is None or node.max > 1


def _protected(root: ast.Node | None, target: ast.Node) -> bool:
    """원자 그룹/소유 양화 안쪽은 백트래킹이 끊긴다 — 후보에서 뺀다."""
    if root is None:
        return False
    for sub in ast.walk(root):
        if isinstance(sub, ast.Group) and sub.atomic and ast._contains(sub.body, target):
            return True
        if isinstance(sub, ast.Rep) and sub.possessive and ast._contains(sub.body, target):
            return True
    return False


def _deepest_repeat(node: ast.Node) -> int:
    best = 0
    for sub in ast.walk(node):
        if isinstance(sub, ast.Rep) and _is_growing(sub):
            best = max(best, 1 + _deepest_repeat(sub.body))
    return best


def _branches_share_string(a: ast.Node, b: ast.Node) -> tuple[bool, str]:
    """두 갈래가 같은 문자열을 받아 줄 수 있는가 — 근사."""
    a, b = _unwrap(a), _unwrap(b)
    if isinstance(a, ast.Lit) and isinstance(b, ast.Lit):
        overlap = a.cs.intersect(b.cs)
        if overlap.size() > 0:
            return True, overlap.sample() or ""
        return False, ""
    if isinstance(a, ast.Seq) and isinstance(b, ast.Seq):
        shared = 0
        for x, y in zip(a.items, b.items):
            ok, _ = _branches_share_string(x, y)
            if not ok:
                return False, ""
            shared += 1
        if shared and (shared == len(a.items) or shared == len(b.items)):
            return True, ""
        return False, ""
    if isinstance(a, ast.Lit) and isinstance(b, ast.Seq) and b.items:
        head = _unwrap(b.items[0])
        if isinstance(head, ast.Lit) and a.cs.overlaps(head.cs):
            return True, (a.cs & head.cs).sample() or ""
        return False, ""
    if isinstance(b, ast.Lit) and isinstance(a, ast.Seq) and a.items:
        return _branches_share_string(b, a)
    if isinstance(a, (ast.Group, ast.Rep)) and isinstance(b, (ast.Group, ast.Rep)):
        left = _unwrap(a.body if isinstance(a, ast.Rep) else a)
        right = _unwrap(b.body if isinstance(b, ast.Rep) else b)
        return _branches_share_string(left, right)
    if ast.example(a) == ast.example(b) and ast.example(a) != "":
        return True, ast.example(a)
    return False, ""


def _optional_chain(items: tuple[ast.Node, ...]) -> int:
    best = run = 0
    for item in items:
        if isinstance(item, ast.Rep) and item.min == 0 and item.max == 1:
            run += 1
            best = max(best, run)
        else:
            run = 0
    return best


def _bounded_product(node: ast.Node) -> int:
    """중첩 유한 반복의 경우의 수 상한 (a{1,1000}){1,1000} = 10^6."""
    if isinstance(node, ast.Rep):
        own = 1 if node.max is None else max(node.max, 1)
        inner = 1
        for sub in ast.walk(node.body):
            if isinstance(sub, ast.Rep) and sub is not node:
                inner = max(inner, 1 if sub.max is None else max(sub.max, 1))
        return own * inner
    best = 1
    for sub in ast.walk(node):
        if isinstance(sub, ast.Rep) and sub is not node:
            best = max(best, _bounded_product(sub))
    return best


def _alts_with_context(root: ast.Node, loop_first: CharSet):
    """Seq 안의 Alt 마다 (Alt, 앞쪽 first 집합, 뒤쪽 first 집합) 을 낸다."""
    result = []
    if isinstance(root, ast.Seq):
        for position, item in enumerate(root.items):
            before = CharSet.empty()
            for previous in root.items[:position]:
                before = before.union(ast.first(previous))
            after = CharSet.empty()
            for following in root.items[position + 1:]:
                after = after.union(ast.first(following))
            if position == len(root.items) - 1:
                after = after.union(loop_first)
            inner = _unwrap(item)
            if isinstance(inner, ast.Alt):
                result.append((inner, before, after))
            result.extend(_alts_with_context(item, loop_first))
    else:
        for child in ast._children(root):
            result.extend(_alts_with_context(child, loop_first))
    return result


def candidates(parsed: ast.Parsed) -> list[Candidate]:
    """정적 후보 목록 — 노드 순서대로."""
    root = parsed.root
    found: list[Candidate] = []
    nodes = list(ast.walk(root))
    seen: set[tuple[str, int]] = set()

    def add(kind: str, severity: str, node: ast.Node, loop: CharSet, note: str,
            index: int, nested: int = 1) -> None:
        key = (kind, index)
        if key in seen:
            return
        seen.add(key)
        found.append(Candidate(
            kind=kind, severity=severity, label=ast.render(node),
            body=ast.render(getattr(node, "body", node)),
            loop=loop, index=index, note=note, nested=nested,
        ))

    for index, node in enumerate(nodes):
        if not isinstance(node, ast.Rep) or not _is_growing(node):
            continue
        if node.possessive or _protected(root, node.body):
            continue
        body = _unwrap(node.body)
        inner_alphabet = ast.alphabet(node.body)

        # ① 중첩 반복 — 안쪽 반복 문자를 바깥 반복이 또 먹을 수 있나
        for inner in ast.walk(node.body):
            if not isinstance(inner, ast.Rep) or not _is_growing(inner):
                continue
            if inner is node or inner.possessive or _protected(node.body, inner.body):
                continue
            loop = ast.alphabet(inner.body)
            if loop.is_empty() or ast.min_len(inner.body) == 0:
                continue
            after = ast.followers(node.body, inner).union(ast.first(node.body))
            overlap = loop.intersect(after)
            if overlap.is_empty():
                continue
            depth = 1 + _deepest_repeat(inner.body)
            severity = "warn"
            add("nested-repeat", severity, node, overlap,
                f"안쪽 `{ast.render(inner)}` 가 먹는 문자를 바깥 반복이 또 먹는다", index,
                nested=depth)
            break

        # ② 겹치는 갈래를 반복 — (a|ab)*, (\d|\w)*
        if isinstance(body, ast.Alt) and not _protected(node.body, node.body):
            pass
        if isinstance(body, ast.Alt):
            pairs = [(body.branches[i], body.branches[j])
                     for i in range(len(body.branches))
                     for j in range(i + 1, len(body.branches))]
            for left, right in pairs:
                ok, _sample = _branches_share_string(left, right)
                if not ok:
                    continue
                loop = ast.first(left).intersect(ast.first(right))
                if loop.is_empty():
                    loop = ast.first(left).union(ast.first(right))
                add("ambiguous-alternation", "warn", node, loop,
                    f"갈래 `{ast.render(left)}` 와 `{ast.render(right)}` 가 같은 문자열을 받는다",
                    index)
                break

        # ②-b 파서가 접어 놓은 갈래 — `a(?:|a)` 는 (a|aa) 다
        for alt, before, after in _alts_with_context(node.body, ast.first(node.body)):
            if not any(ast.nullable(branch) for branch in alt.branches):
                continue
            others = [branch for branch in alt.branches if not ast.nullable(branch)]
            for branch in others:
                head = ast.first(branch)
                overlap = head.intersect(before.union(after))
                if overlap.is_empty():
                    continue
                add("ambiguous-alternation", "warn", node, overlap,
                    f"`{ast.render(alt)}` 의 빈 갈래와 `{ast.render(branch)}` 가 같은 글자에서 갈린다",
                    index)
                break

        # ③ 비어도 되는 몸통을 반복 — (a*)*, (\s?)*
        if ast.nullable(node.body):
            has_inner_rep = any(isinstance(s, ast.Rep) and _is_growing(s)
                                for s in ast.walk(node.body))
            add("nullable-repeat", "warn", node, inner_alphabet,
                "반복 몸통이 빈 문자열을 받을 수 있다 — 엔진이 0글자 반복을 계속 시도한다",
                index)

        # ④ 참조를 반복 — (\w+)\1+ 는 길이를 알 수 없다
        if any(isinstance(s, ast.Backref) for s in ast.walk(node.body)):
            add("backref-repeat", "warn", node, inner_alphabet,
                "역참조가 반복 안에 있다 — 반복 길이를 미리 셀 수 없다", index)

        # ⑤ 유한하지만 경우의 수가 큰 중첩 — (a{1,1000}){1,1000}
        if node.max is not None:
            product = _bounded_product(node)
            if product >= 100_000:
                add("huge-bounded-repeat", "warn", node, inner_alphabet,
                    f"유한 반복 두 겹의 경우의 수 상한 {product:,}", index)

    # ⑥ 나란한 무한 반복 — \d+\d+, .*.*
    for index, node in enumerate(nodes):
        if not isinstance(node, ast.Seq):
            continue
        for i in range(len(node.items) - 1):
            left, right = node.items[i], node.items[i + 1]
            if not (isinstance(left, ast.Rep) and isinstance(right, ast.Rep)):
                continue
            if not (_is_growing(left) and _is_growing(right)):
                continue
            loop = ast.last(left.body).intersect(ast.first(right.body))
            if loop.is_empty():
                continue
            add("adjacent-repeat", "warn", node, loop,
                f"`{ast.render(left)}` 와 `{ast.render(right)}` 가 같은 문자를 나눠 먹는다", index)

    # ⑦ 물음표 사슬 — a?a?a?a?a?a?b
    for index, node in enumerate(nodes):
        if isinstance(node, ast.Seq):
            chain = _optional_chain(node.items)
            if chain >= 5:
                add("optional-chain", "warn", node, ast.alphabet(node),
                    f"선택({chain}개)이 줄줄이 붙어 경우의 수가 곱해진다", index)

    # ⑧ 점별 탐색 — .* 뒤에 리터럴
    for index, node in enumerate(nodes):
        if not isinstance(node, ast.Seq):
            continue
        for i, item in enumerate(node.items[:-1]):
            if not isinstance(item, ast.Rep) or not _is_growing(item):
                continue
            body = _unwrap(item.body)
            if not (isinstance(body, ast.Lit) and body.cs == ast.dot(False)):
                continue
            add("dotstar-gap", "info", node, ast.first(node),
                "`.*` 가 실패할 때마다 처음부터 다시 훑는다 (search 기준)", index)

    return found


def risk_level(items: list[Candidate]) -> str:
    order = {"block": 3, "warn": 2, "info": 1}
    best = "info"
    for item in items:
        if order.get(item.severity, 0) > order.get(best, 0):
            best = item.severity
    return best if items else "none"


def star_height(parsed: ast.Parsed) -> int:
    return ast.star_height(parsed.root)


def killer_char(parsed: ast.Parsed, loop: CharSet, after: CharSet | None = None) -> str:
    """반복이 먹지 못하면서 '거의 맞은' 입력을 만드는 문자."""
    avoid = loop
    if after is not None and not after.is_empty():
        avoid = loop.union(after)
    for ch in KILLERS:
        if not avoid.contains(ord(ch)):
            return ch
    for cp in range(0x21, 0x250):
        if not avoid.contains(cp):
            try:
                return chr(cp)
            except ValueError:  # pragma: no cover
                continue
    return "!"  # pragma: no cover


def compile_flags(parsed: ast.Parsed) -> int:
    return parsed.flags


def method_for(where: str) -> str:
    return {"fullmatch": "fullmatch", "match": "match", "sub": "sub",
            "findall": "findall", "search": "search"}.get(where, "search")
