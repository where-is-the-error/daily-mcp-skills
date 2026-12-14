"""DNS 읽기 — 실제 DNS(DoH)와, 저장해 둔 레코드(픽스처)를 같은 얼굴로.

이 도구는 **읽기만** 한다. 존을 고치지 않고, 메일을 보내지 않는다.
실제 조회는 DNS over HTTPS(JSON)로 443 하나만 쓴다 — 방화벽에서 53번이 막힌 곳에서도 읽힌다.
"""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Iterable

DEFAULT_DOH = "https://cloudflare-dns.com/dns-query"
RRTYPES = {"A": 1, "CNAME": 5, "MX": 15, "TXT": 16, "AAAA": 28}


class DnsError(RuntimeError):
    pass


@dataclass(frozen=True)
class Mx:
    preference: int
    host: str

    def __str__(self) -> str:
        return f"{self.preference} {self.host}"


def normalize(name: str) -> str:
    """이름을 소문자·점 없음으로. 루트(`.`)는 그대로 둔다."""
    name = name.strip().lower()
    if name in {".", ""}:
        return "."
    return name.rstrip(".")


def split_txt(data: str) -> str:
    """DoH JSON 의 TXT 한 줄을 문자열로. `"a" "b"` 는 붙여 읽는다(RFC 7208 §3.3)."""
    data = data.strip()
    strings = re.findall(r'"((?:[^"\\]|\\.)*)"', data)
    if not strings:
        return data
    joined = "".join(strings)
    return joined.replace('\\"', '"').replace("\\\\", "\\")


class Resolver:
    """이름 → 레코드. 조회 수를 세고, 같은 질문은 다시 하지 않는다."""

    kind = "base"

    def __init__(self) -> None:
        self.queries = 0
        self.cache: dict[tuple[str, str], Any] = {}
        self.errors: list[str] = []

    # -- 하위 클래스가 채운다 ------------------------------------------------
    def _fetch(self, name: str, rr: str) -> Any:  # pragma: no cover - 인터페이스
        raise NotImplementedError

    def _get(self, name: str, rr: str) -> Any:
        key = (normalize(name), rr)
        if key in self.cache:
            return self.cache[key]
        self.queries += 1
        try:
            value = self._fetch(key[0], rr)
        except DnsError as exc:
            self.errors.append(f"{key[0]} {rr}: {exc}")
            value = [] if rr != "CNAME" else None
        self.cache[key] = value
        return value

    # -- 읽기 ---------------------------------------------------------------
    def txt(self, name: str) -> list[str]:
        return list(self._follow(name, "TXT"))

    def mx(self, name: str) -> list[Mx]:
        return list(self._get(name, "MX") or [])

    def a(self, name: str) -> list[str]:
        return list(self._follow(name, "A"))

    def aaaa(self, name: str) -> list[str]:
        return list(self._follow(name, "AAAA"))

    def _follow(self, name: str, rr: str) -> list[str]:
        """CNAME 사슬을 따라간다(최대 5칸) — 실제 리졸버처럼."""
        seen: list[str] = []
        current = normalize(name)
        for _ in range(5):
            direct = self._get(current, rr) or []
            if direct:
                return list(direct)
            target = self.cname(current)
            if not target or target in seen:
                return list(direct)
            seen.append(current)
            current = target
        return []

    def cname(self, name: str) -> str | None:
        return self._get(name, "CNAME") or None

    def addresses(self, name: str) -> list[str]:
        return self.a(name) + self.aaaa(name)

    def has_any(self, name: str) -> bool:
        return bool(self.addresses(name) or self.mx(name) or self.txt(name)
                    or self.cname(name))

    def spf_records(self, name: str) -> list[str]:
        return [value for value in self.txt(name) if value.lower().startswith("v=spf1")]

    def summary(self) -> dict[str, Any]:
        return {"kind": self.kind, "queries": self.queries, "errors": list(self.errors)}


class FixtureResolver(Resolver):
    """저장해 둔 레코드로 답한다. 테스트·재현·CI 는 이쪽만 쓴다(네트워크 없음)."""

    kind = "fixture"

    def __init__(self, records: dict[str, dict[str, Any]], meta: dict[str, Any] | None = None):
        super().__init__()
        self.records = {normalize(name): value for name, value in records.items()}
        self.meta = dict(meta or {})

    def _fetch(self, name: str, rr: str) -> Any:
        entry = self.records.get(name, {})
        value = entry.get(rr)
        if rr == "CNAME":
            return normalize(value) if value else None
        if rr == "MX":
            out = []
            for item in value or []:
                if isinstance(item, dict):
                    out.append(Mx(int(item["preference"]), normalize(item["host"])))
                else:
                    pref, host = str(item).split(None, 1)
                    out.append(Mx(int(pref), normalize(host)))
            return sorted(out, key=lambda m: m.preference)
        return list(value or [])

    def summary(self) -> dict[str, Any]:
        base = super().summary()
        base["names"] = len(self.records)
        base["fetched_at"] = self.meta.get("fetched_at")
        return base


class LiveResolver(Resolver):
    """DNS over HTTPS(JSON). 실제 레코드를 읽는다 — 읽기만 한다."""

    kind = "live"

    def __init__(self, url: str = DEFAULT_DOH, timeout: float = 6.0):
        super().__init__()
        self.url = url
        self.timeout = timeout

    def _fetch(self, name: str, rr: str) -> Any:
        if name == ".":
            return None if rr == "CNAME" else []
        query = urllib.parse.urlencode({"name": name, "type": rr})
        request = urllib.request.Request(f"{self.url}?{query}",
                                         headers={"accept": "application/dns-json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except Exception as exc:  # 네트워크·HTTP·JSON 모두 같은 얼굴로
            raise DnsError(f"{type(exc).__name__}: {exc}") from exc
        status = payload.get("Status", 0)
        if status not in (0, 3):  # 3 = NXDOMAIN
            raise DnsError(f"DNS Status {status}")
        answers = payload.get("Answer") or []
        if rr == "CNAME":
            for answer in answers:
                if answer.get("type") in (5, "5"):
                    return normalize(str(answer.get("data", "")))
            return None
        if rr == "MX":
            out = []
            for answer in answers:
                if answer.get("type") not in (15, "15"):
                    continue
                data = str(answer.get("data", "")).strip()
                pref, host = data.split(None, 1)
                out.append(Mx(int(pref), normalize(host)))
            return sorted(out, key=lambda m: m.preference)
        if rr in ("A", "AAAA"):
            return [str(answer.get("data", "")).strip() for answer in answers
                    if answer.get("type") in (RRTYPES[rr], str(RRTYPES[rr]))]
        return [split_txt(str(answer.get("data", ""))) for answer in answers
                if answer.get("type") in (16, "16")]


def load_records(path: str) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """`domain.json` 의 `records` 와 나머지 메타를 나눠 읽는다."""
    with open(path, encoding="utf-8") as handle:
        payload = json.load(handle)
    records = payload.pop("records", {})
    return records, payload


def make_resolver(kind: str, path: str | None = None) -> Resolver:
    if kind == "live":
        return LiveResolver()
    if not path:
        raise ValueError("fixture 리졸버는 레코드 파일이 필요합니다")
    records, meta = load_records(path)
    return FixtureResolver(records, meta)


def flatten(records: Iterable[tuple[str, Iterable[str]]]) -> dict[str, list[str]]:
    """(이름, 값들) 목록을 이름별로 합친다 — 픽스처를 만들 때 쓴다."""
    out: dict[str, list[str]] = {}
    for name, values in records:
        out.setdefault(normalize(name), []).extend(values)
    return out
