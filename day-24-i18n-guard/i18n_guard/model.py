"""자료 구조 — 카탈로그·메시지·번역·발견·감사 결과."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

SEVERITY_ORDER = {"block": 0, "warn": 1, "info": 2}
SEVERITY_MARK = {"block": "■", "warn": "▲", "info": "·"}
SEVERITY_NAME = {"block": "막음", "warn": "주의", "info": "참고"}


@dataclass
class Translation:
    """한 로케일의 한 메시지. plural 은 po 면 '0','1' 인덱스, ICU 계열이면 범주 이름."""

    text: str | None = None
    present: bool = False
    state: str | None = None          # xcstrings: translated / new / needs_review / stale
    flags: set[str] = field(default_factory=set)
    plural: dict[str, str] = field(default_factory=dict)
    plural_kind: str = ""             # "index" | "category" | ""
    note: str = ""

    @property
    def is_empty(self) -> bool:
        return not (self.text or "").strip() and not any(v.strip() for v in self.plural.values())

    def merged_text(self) -> str:
        """비교용 — 단수 값, 없으면 복수형 값들을 이어 붙인다."""
        if self.text is not None:
            return self.text
        return " ".join(v for v in self.plural.values() if v)


@dataclass
class Message:
    key: str
    source: str | None = None
    source_plural: str | None = None
    context: str | None = None
    origin: str = ""
    translations: dict[str, Translation] = field(default_factory=dict)
    metadata: dict = field(default_factory=dict)

    def get(self, locale: str) -> Translation | None:
        return self.translations.get(locale)


@dataclass
class FileInfo:
    rel: str
    fmt: str
    locales: list[str] = field(default_factory=list)
    size: int = 0
    encoding: str = "utf-8"
    bom: bool = False
    crlf: bool = False
    error: str = ""
    messages: int = 0
    extra: dict = field(default_factory=dict)


@dataclass
class Catalog:
    root: Path
    source_locale: str = "en"
    messages: dict[str, Message] = field(default_factory=dict)
    locales: list[str] = field(default_factory=list)
    files: list[FileInfo] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    source_from_msgid: bool = False
    formats: list[str] = field(default_factory=list)
    glossary: dict | None = None
    budgets: dict | None = None
    duplicates: list[tuple[str, str]] = field(default_factory=list)

    @property
    def keys(self) -> list[str]:
        return list(self.messages)

    def translation_locales(self) -> list[str]:
        return [l for l in self.locales if l != self.source_locale]

    def locale_keys(self, locale: str) -> int:
        return sum(1 for m in self.messages.values() if (t := m.get(locale)) and t.present)

    def summary(self) -> dict:
        return {
            "root": str(self.root),
            "source": self.source_locale,
            "locales": len(self.locales),
            "messages": len(self.messages),
            "files": len(self.files),
            "formats": sorted(set(self.formats)),
        }


@dataclass
class Finding:
    rule: str
    severity: str
    locale: str
    key: str
    detail: str
    fix: str = ""
    data: dict = field(default_factory=dict)

    def line(self) -> str:
        return f"{SEVERITY_MARK.get(self.severity, '?')} [{self.locale or '-'}] {self.key} — {self.detail}"


@dataclass
class AuditResult:
    catalog: Catalog
    findings: list[Finding] = field(default_factory=list)
    score: int = 100
    verdict: str = "통과"
    stats: dict = field(default_factory=dict)

    def filtered(self, severity: str = "", rule: str = "", locale: str = "",
                 key: str = "") -> list[Finding]:
        items = self.findings
        if severity:
            items = [f for f in items if f.severity == severity]
        if rule:
            items = [f for f in items if f.rule == rule]
        if locale:
            items = [f for f in items if f.locale == locale]
        if key:
            items = [f for f in items if self._key_matches(f.key, key)]
        return items

    @staticmethod
    def _key_matches(left: str, right: str) -> bool:
        return left == right or left.endswith("\u0004" + right) or left.split("\u0004")[-1] == right

    def counts(self) -> dict[str, int]:
        out = {"block": 0, "warn": 0, "info": 0}
        for finding in self.findings:
            out[finding.severity] = out.get(finding.severity, 0) + 1
        return out

    def rules_hit(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for finding in self.findings:
            out[finding.rule] = out.get(finding.rule, 0) + 1
        return dict(sorted(out.items(), key=lambda item: (-item[1], item[0])))


def display_width(text: str) -> int:
    """UI 폭 — 동아시아 넓은 글자 2, 결합문자 0, 나머지 1."""
    width = 0
    for char in text:
        if unicodedata.combining(char):
            continue
        width += 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
    return width
