"""이름이 비슷한가 — 편집 거리·구분자·닮은꼴 글자로만 잰다.

여기서 '악성'이라고 말하지 않는다. 말하는 것은 "이 이름은 인기 패키지 X 와 편집 거리 1인데
목록에 없는 이름"이라는 사실과, 그래서 **설치 전에 저장소를 직접 보라**는 요청이다.
"""

from __future__ import annotations

from .popular import POPULAR

_HOMOGLYPHS = (
    ("0", "o"), ("1", "l"), ("1", "i"), ("3", "e"), ("5", "s"), ("$", "s"),
    ("rn", "m"), ("vv", "w"), ("cl", "d"),
)


def distance(left: str, right: str, cap: int = 3) -> int:
    """Damerau–Levenshtein (전치 포함). cap 을 넘으면 cap+1 을 돌려준다."""
    if left == right:
        return 0
    if abs(len(left) - len(right)) > cap:
        return cap + 1
    previous_previous: list[int] = []
    previous = list(range(len(right) + 1))
    for i in range(1, len(left) + 1):
        current = [i] + [0] * len(right)
        for j in range(1, len(right) + 1):
            cost = 0 if left[i - 1] == right[j - 1] else 1
            current[j] = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            if (i > 1 and j > 1 and left[i - 1] == right[j - 2] and left[i - 2] == right[j - 1]):
                current[j] = min(current[j], previous_previous[j - 2] + 1)
        if min(current) > cap:
            return cap + 1
        previous_previous, previous = previous, current
    return previous[-1]


def normalize_separators(name: str) -> str:
    return name.replace("-", "").replace("_", "").replace(".", "").lower()


def homoglyph_variants(name: str) -> set[str]:
    variants = {name.lower()}
    lowered = name.lower()
    for a, b in _HOMOGLYPHS:
        if a in lowered:
            variants.add(lowered.replace(a, b))
        if b in lowered:
            variants.add(lowered.replace(b, a))
    return variants


def suspects(name: str, ecosystem: str) -> list[tuple[str, str]]:
    """(인기 패키지, 이유) 목록. 없으면 빈 목록."""
    eco = ecosystem.lower()
    popular = POPULAR.get(eco, ())
    lowered = name.lower()
    if lowered in popular:
        return []
    found: list[tuple[str, str]] = []

    stripped = normalize_separators(lowered)
    variants = homoglyph_variants(lowered)
    for candidate in popular:
        if candidate == lowered:
            continue
        if normalize_separators(candidate) == stripped and candidate != lowered:
            found.append((candidate, "구분자만 다른 이름"))
            continue
        if candidate in variants and candidate != lowered:
            found.append((candidate, "닮은꼴 글자(o↔0, l↔1, rn↔m)"))
            continue
        gap = distance(lowered, candidate, cap=2)
        if gap == 0:
            continue
        if gap == 1 and len(lowered) >= 4:
            found.append((candidate, "편집 거리 1"))
        elif gap == 2 and len(lowered) >= 8 and lowered[:1] == candidate[:1]:
            found.append((candidate, "편집 거리 2 (긴 이름)"))
    # 같은 인기 이름이 여러 이유로 걸리면 가장 짧은 이유 하나만
    best: dict[str, str] = {}
    for candidate, reason in found:
        best.setdefault(candidate, reason)
    ranked = sorted(best.items(), key=lambda pair: distance(lowered, pair[0]))[:3]
    return ranked


def scope_confusion(name: str, ecosystem: str) -> str | None:
    """`@scope/pkg` 의 pkg 가 인기 이름과 같으면 — 스코프를 확인해야 한다."""
    if ecosystem != "npm" or not name.startswith("@") or "/" not in name:
        return None
    if name.startswith("@types/"):
        return None  # DefinitelyTyped 는 이름이 같은 것이 정상이다
    bare = name.split("/", 1)[1].lower()
    if bare in POPULAR["npm"]:
        return bare
    return None
