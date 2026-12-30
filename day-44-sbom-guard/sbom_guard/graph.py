"""의존성 그래프 분석 — CycloneDX `dependencies` 배열을 읽는다."""

from __future__ import annotations

from dataclasses import dataclass, field


def is_bom_link(ref: str) -> bool:
    """다른 BOM 의 요소를 가리키는 BOM-Link (urn:cdx:…) — 이 BOM 밖이라 판정하지 않는다."""
    return isinstance(ref, str) and ref.startswith("urn:cdx:")


@dataclass
class GraphReport:
    known: set[str] = field(default_factory=set)
    adjacency: dict[str, list[str]] = field(default_factory=dict)
    missing_ref_entries: list[int] = field(default_factory=list)          # dependencies[i] 에 ref 없음
    unknown_refs: list[tuple[int, str]] = field(default_factory=list)     # (i, ref)
    alias_refs: list[tuple[int, str, str, str]] = field(default_factory=list)  # (i, ref, alias, resolved)
    dangling: list[tuple[int, str, str]] = field(default_factory=list)    # (i, ref, target)
    dangling_alias: list[tuple[int, str, str, str]] = field(default_factory=list)  # (i, ref, target, resolved)
    self_loops: list[str] = field(default_factory=list)
    duplicate_edges: list[tuple[str, str]] = field(default_factory=list)
    duplicate_entries: list[str] = field(default_factory=list)
    cycles: list[list[str]] = field(default_factory=list)
    unlisted: list[str] = field(default_factory=list)
    unreachable: list[str] = field(default_factory=list)
    root: str | None = None
    root_missing: bool = False
    provides_unknown: list[tuple[str, str]] = field(default_factory=list)
    max_depth: int = 0

    @property
    def has_edges(self) -> bool:
        return any(v for v in self.adjacency.values())


def _find_cycles(adjacency: dict[str, list[str]], limit: int = 5) -> list[list[str]]:
    color: dict[str, int] = {}
    stack: list[str] = []
    cycles: list[list[str]] = []
    seen: set[tuple[str, ...]] = set()

    def dfs(u: str):
        color[u] = 1
        stack.append(u)
        for v in adjacency.get(u, []):
            if v == u:
                continue
            if color.get(v, 0) == 0:
                dfs(v)
            elif color.get(v) == 1:
                idx = stack.index(v)
                cyc = stack[idx:]
                # 회전·방향을 정규화해 같은 순환을 한 번만
                rots = [tuple(cyc[i:] + cyc[:i]) for i in range(len(cyc))]
                key = min(rots)
                if key not in seen:
                    seen.add(key)
                    if len(cycles) < limit:
                        cycles.append(list(key) + [key[0]])
        stack.pop()
        color[u] = 2

    for node in sorted(adjacency):
        if color.get(node, 0) == 0:
            dfs(node)
    return cycles


def _max_depth(adjacency: dict[str, list[str]]) -> int:
    """가장 긴 사슬의 깊이(간선 수). 순환이 있으면 DFS 중인 노드를 건너뛴다."""
    memo: dict[str, int] = {}
    visiting: set[str] = set()

    def depth(u: str) -> int:
        if u in memo:
            return memo[u]
        if u in visiting:
            return 0
        visiting.add(u)
        best = 0
        for v in adjacency.get(u, []):
            if v in visiting:
                continue
            best = max(best, 1 + depth(v))
        visiting.discard(u)
        memo[u] = best
        return best

    return max((depth(u) for u in adjacency), default=0)


def analyze(known_refs: dict[str, list[str]], dependencies: list, root: str | None) -> GraphReport:
    """known_refs: bom-ref → 별칭 목록(purl, name@version). dependencies: CycloneDX 배열."""
    rep = GraphReport(known=set(known_refs), root=root)
    alias_to_ref: dict[str, str] = {}
    for ref, aliases in known_refs.items():
        for a in aliases:
            if a and a not in known_refs and a not in alias_to_ref:
                alias_to_ref[a] = ref

    def resolve_alias(value: str) -> str | None:
        if value in rep.known:
            return value
        if value in alias_to_ref:
            return alias_to_ref[value]
        # purl 의 대소문자·정규화 차이를 조금 봐 준다
        low = value.strip()
        for a, r in alias_to_ref.items():
            if a.lower() == low.lower():
                return r
        return None

    if not isinstance(dependencies, list):
        dependencies = []

    seen_refs: set[str] = set()
    for i, entry in enumerate(dependencies):
        if not isinstance(entry, dict):
            rep.missing_ref_entries.append(i)
            continue
        ref = entry.get("ref")
        if not isinstance(ref, str) or ref == "":
            rep.missing_ref_entries.append(i)
            continue
        if ref in seen_refs:
            rep.duplicate_entries.append(ref)
        seen_refs.add(ref)
        resolved_ref = ref
        if ref not in rep.known and not is_bom_link(ref):
            r = resolve_alias(ref)
            if r is not None:
                rep.alias_refs.append((i, ref, ref, r))
                resolved_ref = r
            else:
                rep.unknown_refs.append((i, ref))
                resolved_ref = None
        deps = entry.get("dependsOn") or []
        if not isinstance(deps, list):
            deps = []
        if resolved_ref is not None:
            rep.adjacency.setdefault(resolved_ref, [])
        seen_edges: set[str] = set()
        for t in deps:
            if not isinstance(t, str):
                continue
            if t in seen_edges:
                rep.duplicate_edges.append((ref, t))
                continue
            seen_edges.add(t)
            if t == resolved_ref:
                rep.self_loops.append(resolved_ref or ref)
            if is_bom_link(t):
                if resolved_ref:
                    rep.adjacency[resolved_ref].append(t)
                continue
            if t in rep.known:
                if resolved_ref:
                    rep.adjacency[resolved_ref].append(t)
                continue
            r = resolve_alias(t)
            if r is not None:
                rep.dangling_alias.append((i, ref, t, r))
                if resolved_ref:
                    rep.adjacency[resolved_ref].append(r)
            else:
                rep.dangling.append((i, ref, t))
        provides = entry.get("provides") or []
        if isinstance(provides, list):
            for p in provides:
                if isinstance(p, str) and p not in rep.known and not is_bom_link(p):
                    if resolve_alias(p) is None:
                        rep.provides_unknown.append((ref, p))

    # 그래프에 전혀 나오지 않는 컴포넌트
    mentioned: set[str] = set(rep.adjacency)
    for targets in rep.adjacency.values():
        mentioned.update(targets)
    for i, entry in enumerate(dependencies):
        if isinstance(entry, dict) and isinstance(entry.get("ref"), str):
            mentioned.add(entry["ref"])
    rep.unlisted = sorted(r for r in rep.known if r not in mentioned)

    # 뿌리에서 닿지 않는 컴포넌트
    if root and root in rep.known:
        if root not in seen_refs and dependencies:
            rep.root_missing = True
        reached: set[str] = set()
        stack = [root]
        while stack:
            u = stack.pop()
            if u in reached:
                continue
            reached.add(u)
            for v in rep.adjacency.get(u, []):
                if v not in reached:
                    stack.append(v)
        rep.unreachable = sorted(r for r in rep.known if r not in reached)
    elif root and root not in rep.known:
        rep.root_missing = bool(dependencies)
    rep.cycles = _find_cycles(rep.adjacency)
    rep.max_depth = _max_depth(rep.adjacency)
    return rep
