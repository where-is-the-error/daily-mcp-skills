"""`uses:` 한 줄을 뜯는다 — 무엇을, 어디서, 얼마나 고정해서 부르는가.

`uses: actions/checkout@v4` 는 세 조각이다.
  · 무엇을  actions/checkout
  · 어디서  GitHub 마켓플레이스 (docker:// 면 이미지, ./ 면 이 저장소)
  · 고정    v4 — 태그다. 태그는 옮겨질 수 있다. 40자리 커밋 SHA 만 안 옮겨진다.

이 파일은 판정하지 않고 분류만 한다. '위험하다'는 rules.py 가 말한다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

SHA40 = re.compile(r"^[0-9a-f]{40}$")
SHORT_SHA = re.compile(r"^[0-9a-f]{7,39}$")
BRANCHES = {"main", "master", "head", "trunk", "develop", "dev", "next", "canary"}

# 자주 쓰는 액션과 지금의 메이저 (README 참고). 여기 없는 액션은 판정하지 않는다.
POPULAR_ACTIONS = {
    "actions/checkout": 4,
    "actions/setup-node": 4,
    "actions/setup-python": 5,
    "actions/setup-java": 4,
    "actions/setup-go": 5,
    "actions/setup-dotnet": 4,
    "actions/cache": 4,
    "actions/upload-artifact": 4,
    "actions/download-artifact": 4,
    "actions/github-script": 7,
    "actions/stale": 9,
    "actions/labeler": 5,
    "actions/dependency-review-action": 4,
    "actions/attest-build-provenance": 2,
    "docker/build-push-action": 6,
    "docker/login-action": 3,
    "docker/setup-buildx-action": 3,
    "docker/metadata-action": 5,
}

# 이보다 낮은 메이저는 '오래된 버전'으로 센다 (정확한 폐기일은 README 에 적었다)
DEPRECATED_BELOW = {
    "actions/checkout": 3,
    "actions/cache": 3,
    "actions/upload-artifact": 4,
    "actions/download-artifact": 4,
    "actions/setup-node": 4,
    "actions/setup-python": 5,
    "actions/setup-go": 5,
    "actions/github-script": 7,
}

OFFICIAL_OWNERS = {
    "actions", "github", "docker", "aws-actions", "azure", "google-github-actions",
    "hashicorp", "codecov", "coverallsapp", "gradle", "microsoft", "npm", "pnpm",
    "pypa", "ruby", "golang", "ossf", "step-security", "sigstore", "slackapi",
    "softprops", "peaceiris", "JamesIves", "crazy-max", "docker", "mheap",
}

OIDC_ACTIONS = (
    "configure-aws-credentials", "google-github-actions/auth", "azure/login",
    "attest", "sigstore", "github-codeql-action/upload-sarif",
)


@dataclass(frozen=True)
class ActionRef:
    raw: str
    kind: str                  # action | docker | local | expression | invalid
    owner: str = ""
    repo: str = ""
    subpath: str = ""
    ref: str = ""
    image: str = ""
    digest: str = ""
    reason: str = ""

    @property
    def name(self) -> str:
        if self.kind == "action":
            return f"{self.owner}/{self.repo}"
        if self.kind == "docker":
            return self.image
        return self.raw

    @property
    def pin(self) -> str:
        """어떻게 고정했나: sha | short-sha | tag | branch | digest | tagless | expression | local | none"""
        if self.kind == "docker":
            if self.digest:
                return "digest"
            return "tag" if self.ref else "tagless"
        if self.kind == "local":
            return "local"
        if self.kind == "expression":
            return "expression"
        if self.kind == "invalid":
            return "none"
        if SHA40.match(self.ref):
            return "sha"
        if SHORT_SHA.match(self.ref):
            return "short-sha"
        if self.ref.lower() in BRANCHES or self.ref.startswith("refs/heads/"):
            return "branch"
        if self.ref:
            return "tag"
        return "none"

    @property
    def pinned(self) -> bool:
        return self.pin in {"sha", "digest", "local"}

    @property
    def major(self) -> int | None:
        match = re.match(r"v?(\d+)", self.ref)
        return int(match.group(1)) if match else None


def parse_uses(value: str) -> ActionRef:
    raw = (value or "").strip()
    if not raw:
        return ActionRef(raw="", kind="invalid", reason="uses 가 비어 있습니다")
    if "${{" in raw:
        return ActionRef(raw=raw, kind="expression", reason="uses 에 표현식이 있습니다")
    if raw.startswith("docker://"):
        spec = raw[len("docker://"):]
        image, digest = spec, ""
        if "@sha256:" in spec:
            image, digest = spec.split("@", 1)
        tag = ""
        last = image.rsplit("/", 1)[-1]
        if ":" in last:
            tag = last.rsplit(":", 1)[1]
            image = image[: image.rfind(":")]
        return ActionRef(raw=raw, kind="docker", image=image, ref=tag,
                         digest=digest[7:] if digest.startswith("sha256:") else digest)
    # `$/x` 는 이 저장소의 실행 중인 커밋을 가리키는 표기다 (`. /x` 와 같은 뜻, 항상 고정)
    if raw.startswith("$/") or raw.startswith("./") or raw.startswith("../") or raw.startswith("/"):
        path = raw[1:] if raw.startswith("$/") else raw
        return ActionRef(raw=raw, kind="local", subpath=path)
    if "@" not in raw:
        return ActionRef(raw=raw, kind="invalid", reason="`@ref` 가 없습니다 — 실행되지 않습니다")
    left, ref = raw.rsplit("@", 1)
    parts = left.split("/")
    if len(parts) < 2 or not parts[0] or not parts[1]:
        return ActionRef(raw=raw, kind="invalid", reason="`owner/repo` 꼴이 아닙니다")
    return ActionRef(raw=raw, kind="action", owner=parts[0], repo=parts[1],
                     subpath="/".join(parts[2:]), ref=ref)


def is_oidc_action(value: str) -> bool:
    low = value.lower()
    return any(token.lower() in low for token in OIDC_ACTIONS)


def edit_distance(a: str, b: str) -> int:
    a, b = a.lower(), b.lower()
    if a == b:
        return 0
    if abs(len(a) - len(b)) > 2:
        return 99
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1,
                               previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def typosquat_of(action: str, owner: str) -> str:
    """유명 액션·소유자와 한두 글자 차이면 그 이름을 돌려준다 (아니면 빈 글자)."""
    repo = action.split("/")[-1]
    for known in POPULAR_ACTIONS:
        if action.lower() == known.lower():
            return ""
        known_owner, known_repo = known.split("/")[0], known.split("/")[-1]
        if edit_distance(repo, known_repo) == 0 and edit_distance(owner, known_owner) <= 1:
            return known
        if edit_distance(owner, known_owner) == 0 and edit_distance(repo, known_repo) <= 1:
            return known
    for official in OFFICIAL_OWNERS:
        if owner.lower() == official.lower():
            return ""
        if edit_distance(owner, official) <= 1:
            return official
    return ""


def looks_like_action(name: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", name))
