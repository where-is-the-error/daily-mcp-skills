"""버전 문자열과 범위 — npm semver · PyPI PEP 440 의 겹치는 부분만 정확히 다룬다.

이 파일이 하는 일은 두 가지다.

1. `parse` — "4.17.20", "1.26.4", "2.0.0-rc.1", "1.0.post1", "2024.1" 같은 문자열을
   비교 가능한 튜플로 바꾼다.
2. `parse_requirement` — "^(4.17.0)", "~=1.4.2", ">=1.0,<2.0", "1.x", "latest",
   "git+https://…", "file:../x" 같은 **요구사항**을 종류와 제약으로 나눈다.

여기서 판정하지 않는 것: 레지스트리에 실제로 존재하는 버전인지(그건 스냅샷이 안다),
그 버전이 안전한지(그건 OSV 스냅샷이 안다). 문자열 해석만 한다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# ------------------------------------------------------------------ 버전


@dataclass(frozen=True)
class Version:
    """비교 가능한 버전. release 는 0을 채워 비교하고, pre 는 최종판보다 작다."""

    raw: str
    epoch: int = 0
    release: tuple[int, ...] = ()
    pre: tuple = ()  # () 이면 최종판, ('rc', 1) 이면 그 앞
    post: int = -1

    def _key(self):
        release = self.release + (0,) * (6 - len(self.release))
        # 최종판(())이 사전판(('rc',1))보다 크다: () > (...) 이므로 부호를 뒤집는다
        pre_key = (1,) if not self.pre else (0,) + self.pre
        return (self.epoch, release, pre_key, self.post)

    def __lt__(self, other: "Version") -> bool:
        return self._key() < other._key()

    def __le__(self, other: "Version") -> bool:
        return self._key() <= other._key()

    def __gt__(self, other: "Version") -> bool:
        return self._key() > other._key()

    def __ge__(self, other: "Version") -> bool:
        return self._key() >= other._key()

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Version) and self._key() == other._key()

    def __hash__(self) -> int:
        return hash(self._key())

    @property
    def major(self) -> int:
        return self.release[0] if self.release else 0

    @property
    def minor(self) -> int:
        return self.release[1] if len(self.release) > 1 else 0

    @property
    def patch(self) -> int:
        return self.release[2] if len(self.release) > 2 else 0

    def __str__(self) -> str:
        return self.raw


_VERSION_RE = re.compile(
    r"^v?(?:(?P<epoch>\d+)!)?(?P<release>\d+(?:\.\d+)*)"
    r"(?:[-_.]?(?P<pre>a|alpha|b|beta|c|rc|pre|preview)[-_.]?(?P<prenum>\d+)?)?"
    r"(?:[-_.]?(?P<post>post|rev|r)[-_.]?(?P<postnum>\d+)?)?"
    r"(?:\+[0-9A-Za-z.\-]+)?$",
    re.IGNORECASE,
)

_PRE_ALIAS = {"a": "a", "alpha": "a", "b": "b", "beta": "b",
              "c": "rc", "rc": "rc", "pre": "rc", "preview": "rc"}


def parse(text: str) -> Version:
    """버전 문자열 하나. 해석할 수 없으면 ValueError."""
    raw = (text or "").strip()
    match = _VERSION_RE.match(raw)
    if not match:
        raise ValueError(f"버전으로 읽을 수 없습니다: {text!r}")
    release = tuple(int(part) for part in match.group("release").split("."))
    pre: tuple = ()
    if match.group("pre"):
        pre = (_PRE_ALIAS[match.group("pre").lower()], int(match.group("prenum") or 0))
    post = int(match.group("postnum") or 0) if match.group("post") else -1
    return Version(raw=raw, epoch=int(match.group("epoch") or 0), release=release, pre=pre, post=post)


def try_parse(text: str) -> Version | None:
    try:
        return parse(text)
    except ValueError:
        return None


def is_prerelease(version: Version) -> bool:
    return bool(version.pre)


def sort_versions(items: list[str]) -> list[str]:
    """해석 가능한 것만 오름차순으로. 해석 불가한 문자열은 뒤로."""
    parsed: list[tuple[Version, str]] = []
    broken: list[str] = []
    for item in items:
        version = try_parse(item)
        if version is None:
            broken.append(item)
        else:
            parsed.append((version, item))
    parsed.sort(key=lambda pair: pair[0])
    return [raw for _, raw in parsed] + sorted(broken)


# ------------------------------------------------------------------ 요구사항

EXACT = "exact"
RANGE = "range"
WILDCARD = "wildcard"
TAG = "tag"
GIT = "git"
URL = "url"
PATH = "path"
ALIAS = "alias"
UNSUPPORTED = "unsupported"

TAGS = {"latest", "next", "beta", "canary", "stable", "lts", "current"}


@dataclass
class Requirement:
    raw: str
    ecosystem: str
    kind: str
    constraints: list[tuple[str, str]] = field(default_factory=list)  # (연산자, 버전)
    target: str = ""  # alias/git/url 의 원래 값
    note: str = ""

    @property
    def pinned(self) -> bool:
        return self.kind == EXACT

    def label(self) -> str:
        return {
            EXACT: "정확히 고정",
            RANGE: "범위",
            WILDCARD: "와일드카드",
            TAG: "태그",
            GIT: "git 참조",
            URL: "URL 타르볼",
            PATH: "로컬 경로",
            ALIAS: "별칭",
            UNSUPPORTED: "해석 불가",
        }.get(self.kind, self.kind)


def _strip_prefix(text: str) -> str:
    value = text.strip()
    if value.startswith("v") and value[1:2].isdigit():
        value = value[1:]
    return value


def parse_requirement(spec: str, ecosystem: str) -> Requirement:
    """요구사항 문자열 하나를 해석한다. 모르는 형식도 버리지 않고 UNSUPPORTED 로 남긴다."""
    raw = (spec or "").strip()
    eco = ecosystem.lower()
    if eco == "npm":
        return _parse_npm(raw)
    return _parse_python(raw)


def _parse_npm(raw: str) -> Requirement:
    if not raw:
        return Requirement(raw, "npm", UNSUPPORTED, note="빈 문자열")
    lowered = raw.lower()
    if lowered.startswith("npm:"):
        rest = raw[4:]
        name, _, inner = rest.rpartition("@")
        return Requirement(raw, "npm", ALIAS, target=f"{name}@{inner}" if name else rest,
                           note="다른 패키지의 별칭")
    for prefix, kind in (("git+", GIT), ("git:", GIT), ("github:", GIT), ("gitlab:", GIT),
                         ("bitbucket:", GIT), ("gist:", GIT)):
        if lowered.startswith(prefix):
            return Requirement(raw, "npm", kind, target=raw, note="저장소 참조")
    if lowered.startswith(("file:", "link:", "portal:")):
        return Requirement(raw, "npm", PATH, target=raw, note="로컬 경로")
    if lowered.startswith(("http://", "https://")):
        return Requirement(raw, "npm", URL, target=raw, note="타르볼 URL")
    if lowered.startswith("workspace:"):
        return Requirement(raw, "npm", PATH, target=raw, note="워크스페이스 참조")
    if lowered in TAGS:
        return Requirement(raw, "npm", TAG, target=lowered, note="dist-tag")
    if lowered in {"*", "x", "X"}:
        return Requirement(raw, "npm", WILDCARD, note="모든 버전")

    parts = [part.strip() for part in raw.split("||")]
    constraints: list[tuple[str, str]] = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        hyphen = re.match(r"^(\S+)\s+-\s+(\S+)$", part)
        if hyphen:
            constraints.append((">=", _strip_prefix(hyphen.group(1))))
            constraints.append(("<=", _strip_prefix(hyphen.group(2))))
            continue
        for token in part.split():
            token = token.strip()
            if not token:
                continue
            match = re.match(r"^(\^|~>|~|>=|<=|>|<|=)?\s*(.+)$", token)
            if not match:
                return Requirement(raw, "npm", UNSUPPORTED, note=f"해석 못 한 토큰 {token!r}")
            operator = match.group(1) or "="
            value = _strip_prefix(match.group(2))
            expanded, kind = _expand_npm(operator, value)
            if kind == UNSUPPORTED:
                return Requirement(raw, "npm", UNSUPPORTED, note=f"해석 못 한 값 {value!r}")
            if kind == WILDCARD:
                return Requirement(raw, "npm", WILDCARD, note=f"{value} — 모든 패치/마이너")
            constraints.extend(expanded)

    if not constraints:
        return Requirement(raw, "npm", UNSUPPORTED, note="제약 없음")
    exact = len(constraints) == 1 and constraints[0][0] == "="
    return Requirement(raw, "npm", EXACT if exact else RANGE,
                       constraints=constraints,
                       note="정확히 한 버전" if exact else "범위")


def _expand_npm(operator: str, value: str) -> tuple[list[tuple[str, str]], str]:
    if value in {"*", "x", "X", ""}:
        return [], WILDCARD
    if any(ch in value for ch in "xX*"):
        pieces = value.split(".")
        while pieces and pieces[-1].lower() in {"x", "*"}:
            pieces.pop()
        if not pieces:
            return [], WILDCARD
        base = ".".join(pieces)
        if len(pieces) >= 3:
            return [("=", base)], RANGE
        upper = base.rsplit(".", 1)
        try:
            head = int(upper[0])
        except ValueError:
            return [], UNSUPPORTED
        if len(pieces) == 1:
            return [(">=", f"{head}.0.0"), ("<", f"{head + 1}.0.0")], RANGE
        return [(">=", f"{base}.0"), ("<", f"{head}.{int(upper[1]) + 1}.0")], RANGE
    version = try_parse(value)
    if version is None:
        return [], UNSUPPORTED
    if operator in {">=", "<=", ">", "<", "="}:
        return [(operator, value)], RANGE
    major, minor, patch, raw_release = version.major, version.minor, version.patch, version.release
    if operator == "^":
        if major > 0:
            upper = f"{major + 1}.0.0"
        elif minor > 0:
            upper = f"0.{minor + 1}.0"
        else:
            upper = f"0.0.{patch + 1}"
        return [(">=", value), ("<", upper)], RANGE
    if operator in {"~", "~>"}:
        if len(raw_release) == 1:
            return [(">=", value), ("<", f"{major + 1}.0.0")], RANGE
        return [(">=", value), ("<", f"{major}.{minor + 1}.0")], RANGE
    return [], UNSUPPORTED


def _parse_python(raw: str) -> Requirement:
    if not raw:
        return Requirement(raw, "pypi", UNSUPPORTED, note="빈 문자열")
    lowered = raw.lower()
    if lowered.startswith(("git+", "hg+", "svn+", "bzr+")):
        return Requirement(raw, "pypi", GIT, target=raw, note="저장소 참조")
    if lowered.startswith(("http://", "https://")):
        return Requirement(raw, "pypi", URL, target=raw, note="직접 URL")
    if lowered.startswith(("file:", "./", "../", "/")):
        return Requirement(raw, "pypi", PATH, target=raw, note="로컬 경로")
    if lowered in {"*", ""}:
        return Requirement(raw, "pypi", WILDCARD)

    constraints: list[tuple[str, str]] = []
    for part in re.split(r",(?![^()]*\))", raw):
        part = part.strip()
        if not part:
            continue
        match = re.match(r"^(===|==|!=|~=|>=|<=|>|<)\s*(.+)$", part)
        if not match:
            if part in TAGS:
                return Requirement(raw, "pypi", TAG, target=part, note="태그")
            return Requirement(raw, "pypi", UNSUPPORTED, note=f"해석 못 한 조각 {part!r}")
        operator, value = match.group(1), match.group(2).strip()
        if operator == "~=":
            version = try_parse(value)
            if version is None or len(version.release) < 2:
                return Requirement(raw, "pypi", UNSUPPORTED, note=f"~= 는 최소 두 자리 ({value})")
            upper = f"{version.major}.{version.minor + 1}.0"
            constraints.extend([(">=", value), ("<", upper)])
            continue
        if re.search(r"[*xX]", value):
            base = re.sub(r"[xX*]+$", "", value).rstrip(".")
            if not base:
                return Requirement(raw, "pypi", WILDCARD)
            constraints.append(("prefix", base + "."))
            continue
        if try_parse(value) is None:
            return Requirement(raw, "pypi", UNSUPPORTED, note=f"해석 못 한 값 {value!r}")
        constraints.append((operator, value)) if operator != "===" else constraints.append(("=", value))

    if not constraints:
        return Requirement(raw, "pypi", UNSUPPORTED, note="제약 없음")
    exact = len(constraints) == 1 and constraints[0][0] in {"=", "=="}
    return Requirement(raw, "pypi", EXACT if exact else RANGE, constraints=constraints,
                       note="정확히 한 버전" if exact else "범위")


def satisfies(version: Version, requirement: Requirement) -> bool:
    if requirement.kind == WILDCARD:
        return True
    if requirement.kind not in {EXACT, RANGE}:
        return False
    for operator, value in requirement.constraints:
        if operator == "prefix":
            if not version.raw.startswith(value):
                return False
            continue
        other = try_parse(value)
        if other is None:
            return False
        if operator in {"=", "=="} and not version == other:
            return False
        if operator == "!=" and version == other:
            return False
        if operator == ">=" and version < other:
            return False
        if operator == "<=" and version > other:
            return False
        if operator == ">" and version <= other:
            return False
        if operator == "<" and version >= other:
            return False
    return True


def resolve(available: list[str], requirement: Requirement) -> str | None:
    """범위를 만족하는 가장 높은 안정 버전. 정확히 고정이면 그 문자열 그대로."""
    if requirement.kind == EXACT:
        return requirement.constraints[0][1]
    if requirement.kind not in {RANGE, WILDCARD}:
        return None
    candidates = [(try_parse(raw), raw) for raw in available]
    candidates = [(version, raw) for version, raw in candidates if version is not None]
    matching = [(version, raw) for version, raw in candidates if satisfies(version, requirement)]
    if not matching:
        return None
    stable = [(version, raw) for version, raw in matching if not is_prerelease(version)]
    pool = stable or matching
    return max(pool, key=lambda pair: pair[0])[1]


def latest_stable(available: list[str]) -> str | None:
    candidates = [(try_parse(raw), raw) for raw in available]
    stable = [(version, raw) for version, raw in candidates if version is not None and not is_prerelease(version)]
    if not stable:
        return None
    return max(stable, key=lambda pair: pair[0])[1]
