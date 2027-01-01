"""액션 표 — AWS Service Authorization Reference 의 액션 이름과 접근 수준.

`iam_guard/data/actions.tsv.gz` 는 AWS Service Authorization Reference 를 iann0036/iam-dataset
(MIT)이 모은 `aws/iam_definition.json` 에서 **액션 이름과 접근 수준만** 뽑아 만든 표다
(서비스 477 · 액션 24,104 · 2027-01-01). 원본 코드가 아니라 공개 사실 표다.

여기서 하는 일:
  · Action 문자열을 service:Action 패턴으로 읽는다 (`*`·`?` 와일드카드 포함)
  · 아는 액션인지·대소문자가 정본인지 본다
  · 와일드카드를 실제 액션 목록으로 펼쳐 개수와 접근 수준을 센다
  · 가까운 액션 이름을 찾아 준다 (s3:GetObjct → s3:GetObject)
"""

from __future__ import annotations

import fnmatch
import gzip
import os
from dataclasses import dataclass
from difflib import get_close_matches
from functools import lru_cache
from pathlib import Path

DATA_FILE = Path(__file__).resolve().parent / "data" / "actions.tsv.gz"

LEVEL_LABELS = {
    "L": "List",
    "R": "Read",
    "W": "Write",
    "P": "Permissions management",
    "T": "Tagging",
    "U": "Unknown",
}
LEVEL_ORDER = ("P", "R", "L", "W", "T", "U")
LEVEL_KO = {
    "L": "목록",
    "R": "읽기",
    "W": "쓰기",
    "P": "권한 관리",
    "T": "태그",
    "U": "모름",
}

# 서비스 전체를 열면 위험한 접두사 — 권한·비밀·조직
SENSITIVE_SERVICES = {
    "iam", "sts", "organizations", "kms", "secretsmanager", "ssm",
    "sso", "sso-directory", "identitystore", "account", "aws-portal",
    "billing", "federate", "cloudformation",
}


@dataclass(frozen=True)
class ActionEntry:
    name: str       # 정본 표기: s3:GetObject
    service: str    # 소문자 접두사
    action: str     # 정본 액션 이름
    levels: str     # 접근 수준 코드 (R, W, P …)

    def level_labels(self) -> list[str]:
        return [LEVEL_LABELS.get(c, c) for c in LEVEL_ORDER if c in self.levels]


@dataclass(frozen=True)
class Pattern:
    raw: str
    text: str
    valid: bool
    error: str
    error_kind: str          # "" | "syntax" | "chars"
    service: str
    action: str
    is_all: bool
    has_wildcard: bool
    wildcard_kind: str       # "" | "star" | "service" | "partial"
    service_case_ok: bool
    has_whitespace: bool


class ActionDB:
    def __init__(self, entries: list[ActionEntry], source: str, error: str | None = None) -> None:
        self.list = entries
        self.entries: dict[str, ActionEntry] = {e.name.lower(): e for e in entries}
        by_service: dict[str, list[ActionEntry]] = {}
        for e in entries:
            by_service.setdefault(e.service, []).append(e)
        for items in by_service.values():
            items.sort(key=lambda e: e.action.lower())
        self.by_service = by_service
        self.services = set(by_service)
        self.source = source
        self.error = error

    # ---------------------------------------------------------- 조회
    def lookup(self, name: str) -> ActionEntry | None:
        return self.entries.get(name.strip().lower())

    def has_service(self, service: str) -> bool:
        return service.lower() in self.services

    def service_actions(self, service: str) -> list[ActionEntry]:
        return self.by_service.get(service.lower(), [])

    def service_suggest(self, service: str, n: int = 3) -> list[str]:
        return get_close_matches(service.lower(), sorted(self.services), n=n, cutoff=0.6)

    def suggest(self, service: str, action: str, n: int = 3) -> list[str]:
        pool = self.by_service.get(service.lower())
        if pool:
            names = [e.action for e in pool]
            hit = get_close_matches(action, names, n=n, cutoff=0.6)
            if hit:
                return [f"{service.lower()}:{h}" for h in hit]
        key = f"{service.lower()}:{action}".lower()
        hit = get_close_matches(key, list(self.entries), n=n, cutoff=0.75)
        out: list[str] = []
        for h in hit:
            entry = self.entries.get(h)
            if entry:
                out.append(entry.name)
        return out

    def expand(self, service: str, action_glob: str) -> list[ActionEntry]:
        """서비스 안 액션 글로브를 실제 액션 목록으로 펼친다 (대소문자 무시)."""
        pool = self.by_service.get(service.lower())
        if not pool:
            return []
        glob = action_glob.lower()
        if glob in ("*", ""):
            return list(pool)
        if not any(c in glob for c in "*?"):
            entry = self.lookup(f"{service.lower()}:{action_glob}")
            return [entry] if entry else []
        return [e for e in pool if fnmatch.fnmatchcase(e.action.lower(), glob)]


def _parse_line(line: str) -> ActionEntry | None:
    if not line or line.startswith("#") or "\t" not in line:
        return None
    name, levels = line.split("\t", 1)
    if ":" not in name:
        return None
    service, action = name.split(":", 1)
    return ActionEntry(name=name, service=service.lower(), action=action, levels=levels.strip() or "U")


def load_db(path: str | os.PathLike | None = None) -> ActionDB:
    """액션 표를 읽는다. 파일이 없거나 깨지면 error 를 채운 빈 DB 를 돌려준다."""
    if path is None:
        env = os.environ.get("IAM_GUARD_ACTION_DB")
        target = Path(env).expanduser() if env else DATA_FILE
    else:
        target = Path(path)
    try:
        with gzip.open(target, "rt", encoding="utf-8") as handle:
            entries = []
            for line in handle:
                entry = _parse_line(line.rstrip("\n"))
                if entry:
                    entries.append(entry)
        if not entries:
            return ActionDB([], str(target), error="액션 표가 비었다")
        return ActionDB(entries, str(target), error=None)
    except FileNotFoundError:
        return ActionDB([], str(target), error=f"액션 표 파일이 없다: {target}")
    except (OSError, EOFError, UnicodeDecodeError) as exc:
        return ActionDB([], str(target), error=f"액션 표를 읽지 못했다: {exc}")


@lru_cache(maxsize=4)
def _cached(path_key: str | None) -> ActionDB:
    return load_db(path_key)


def get_db(path: str | os.PathLike | None = None) -> ActionDB:
    """기본 액션 표 (env `IAM_GUARD_ACTION_DB` 로 바꿀 수 있다)."""
    if path is not None:
        return load_db(path)
    return _cached(os.environ.get("IAM_GUARD_ACTION_DB"))


def reset_cache() -> None:
    _cached.cache_clear()


# ------------------------------------------------------------------ 패턴


def parse_pattern(raw: str) -> Pattern:
    """Action 문자열 하나를 읽는다. 자르지 않고 원문 그대로 판정한다."""
    text = raw.strip()
    has_ws = text != raw
    if text == "":
        return Pattern(raw, text, False, "빈 액션 문자열", "syntax", "", "", False, False, "", True, has_ws)
    if text == "*":
        return Pattern(raw, text, True, "", "", "", "", True, True, "star", True, has_ws)
    if text.count(":") != 1:
        return Pattern(raw, text, False, "service:Action 꼴이 아니다 (: 가 하나여야 한다)", "syntax",
                       "", "", False, False, "", True, has_ws)
    service_raw, action = text.split(":", 1)
    if service_raw == "" or action == "":
        return Pattern(raw, text, False, "서비스나 액션이 비었다", "syntax",
                       service_raw, action, False, False, "", True, has_ws)
    # 전체 서비스 와일드카드: service:*  (서비스 자리에 와일드카드가 오면 안 된다)
    if any(c in service_raw for c in "*?"):
        return Pattern(raw, text, False, "서비스 접두사에는 와일드카드를 쓸 수 없다", "chars",
                       service_raw, action, False, False, "", True, has_ws)
    allowed_service = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-")
    if any(c not in allowed_service for c in service_raw):
        return Pattern(raw, text, False, f"서비스 접두사에 허용 밖 문자: {service_raw!r}", "chars",
                       service_raw, action, False, False, "", True, has_ws)
    allowed_action = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789*?")
    bad = sorted({c for c in action if c not in allowed_action})
    has_wild = any(c in action for c in "*?")
    if bad:
        shown = "".join(bad)
        return Pattern(raw, text, False, f"액션에 허용 밖 문자: {shown!r}", "chars",
                       service_raw, action, False, has_wild, "", service_raw.islower(), has_ws)
    service = service_raw.lower()
    if action == "*":
        kind = "service"
    elif has_wild:
        kind = "partial"
    else:
        kind = ""
    return Pattern(raw, text, True, "", "", service, action, False, has_wild, kind,
                   service_raw == service, has_ws)


def expand_pattern(pattern: Pattern, db: ActionDB) -> list[ActionEntry]:
    """Pattern 을 실제 액션 목록으로 펼친다."""
    if not pattern.valid or pattern.is_all or not db.list:
        return []
    return db.expand(pattern.service, pattern.action)


def level_summary(entries: list[ActionEntry]) -> dict[str, int]:
    out = {c: 0 for c in LEVEL_ORDER}
    for e in entries:
        for c in e.levels:
            if c in out:
                out[c] += 1
    return {k: v for k, v in out.items() if v}


def sensitive_entries(entries: list[ActionEntry]) -> list[ActionEntry]:
    """권한 관리(P) 접근 수준을 가진 액션만."""
    return [e for e in entries if "P" in e.levels]
