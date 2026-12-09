"""schema.org 어휘 — 공식 배포본(932 타입 · 1,538 속성)을 그대로 읽는다.

원본(Theycallmeholla/schema-org-mcp)에서 가져온 태도는 '어휘를 캐시해 두고, 모르는 이름에는
가까운 후보를 대 주되 **모른다고 말한다**'는 것 하나다. 코드는 옮기지 않았다.
"""

from __future__ import annotations

import difflib
import json
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data" / "vocab.json"


def plain_type(value: str) -> str:
    """`schema:Article` · `https://schema.org/Article` · `Article` → `Article`."""
    text = str(value).strip()
    for prefix in ("schema:", "https://schema.org/", "http://schema.org/", "https://schema.org/", "/"):
        if text.startswith(prefix):
            text = text[len(prefix):]
            break
    return text


class Vocabulary:
    def __init__(self, payload: dict) -> None:
        self.types: dict[str, dict] = payload.get("types", {})
        self.properties: dict[str, dict] = payload.get("properties", {})
        self.source = payload.get("source", "")

    # ---------------------------------------------------------- 타입
    def has_type(self, name: str) -> bool:
        return plain_type(name) in self.types

    def ancestors(self, name: str) -> list[str]:
        name = plain_type(name)
        out: list[str] = []
        queue = list(self.types.get(name, {}).get("supers") or [])
        while queue:
            current = queue.pop(0)
            if current in out:
                continue
            out.append(current)
            queue.extend(self.types.get(current, {}).get("supers") or [])
        return out

    def chain(self, name: str) -> list[str]:
        """자기 자신 + 조상들."""
        name = plain_type(name)
        return [name] + self.ancestors(name)

    def superseded_by(self, name: str) -> str | None:
        return self.types.get(plain_type(name), {}).get("supersededBy")

    def comment(self, name: str) -> str:
        return self.types.get(plain_type(name), {}).get("comment", "")

    def children(self, name: str) -> list[str]:
        name = plain_type(name)
        return sorted(t for t, info in self.types.items() if name in (info.get("supers") or []))

    # ---------------------------------------------------------- 속성
    def has_property(self, name: str) -> bool:
        return name in self.properties

    def properties_for(self, type_name: str) -> list[str]:
        """이 타입(과 조상)에 정의된 속성 전부."""
        chain = set(self.chain(type_name))
        return sorted(name for name, info in self.properties.items()
                      if chain & set(info.get("domains") or []))

    def defined_on(self, type_name: str, prop: str) -> bool:
        info = self.properties.get(prop)
        if info is None:
            return False
        return bool(set(self.chain(type_name)) & set(info.get("domains") or []))

    def ranges(self, prop: str) -> list[str]:
        return list(self.properties.get(prop, {}).get("ranges") or [])

    def property_superseded_by(self, prop: str) -> str | None:
        return self.properties.get(prop, {}).get("supersededBy")

    def property_comment(self, prop: str) -> str:
        return self.properties.get(prop, {}).get("comment", "")

    # ---------------------------------------------------------- 제안
    def suggest_type(self, name: str, limit: int = 3) -> list[str]:
        return difflib.get_close_matches(plain_type(name), list(self.types), n=limit, cutoff=0.72)

    def suggest_property(self, name: str, type_name: str | None = None, limit: int = 3) -> list[str]:
        pool = self.properties_for(type_name) if type_name and self.has_type(type_name) else list(self.properties)
        close = difflib.get_close_matches(name, pool, n=limit, cutoff=0.72)
        if close:
            return close
        return difflib.get_close_matches(name, list(self.properties), n=limit, cutoff=0.8)

    def stats(self) -> dict[str, int]:
        return {"types": len(self.types), "properties": len(self.properties)}


@lru_cache(maxsize=4)
def load_vocab(path: str | None = None) -> Vocabulary:
    target = Path(path) if path else DATA
    return Vocabulary(json.loads(target.read_text(encoding="utf-8")))
