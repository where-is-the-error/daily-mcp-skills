"""Strict-Transport-Security 를 읽는다 — max-age·includeSubDomains·preload, 그리고 중복 헤더."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

DIGITS = re.compile(r"^\d+$")


@dataclass
class HstsInfo:
    present: bool = False
    values: list[str] = field(default_factory=list)
    max_age: int | None = None
    max_age_present: bool = False
    max_age_invalid: bool = False
    include_subdomains: bool = False
    preload: bool = False
    unknown_directives: list[str] = field(default_factory=list)
    duplicate_headers: bool = False
    empty: bool = False
    directives_duplicate: list[str] = field(default_factory=list)

    @property
    def ok_max_age(self) -> int:
        return self.max_age or 0


def parse_hsts(header_values: list[str]) -> HstsInfo:
    info = HstsInfo(present=bool(header_values), values=list(header_values))
    if not header_values:
        return info
    info.duplicate_headers = len(header_values) > 1
    raw = header_values[0].strip()
    if not raw:
        info.empty = True
        return info
    seen: set[str] = set()
    for part in raw.split(";"):
        part = part.strip()
        if not part:
            continue
        if "=" in part:
            key, val = part.split("=", 1)
            key = key.strip().lower()
            val = val.strip().strip('"')
        else:
            key, val = part.lower(), None
        if key in seen:
            info.directives_duplicate.append(key)
            continue
        seen.add(key)
        if key == "max-age":
            info.max_age_present = True
            if val is not None and DIGITS.match(val):
                info.max_age = int(val)
            else:
                info.max_age_invalid = True
        elif key == "includesubdomains":
            info.include_subdomains = True
        elif key == "preload":
            info.preload = True
        else:
            info.unknown_directives.append(part)
    if not info.max_age_present:
        info.max_age_invalid = False  # 'max-age-missing' 가 따로 다룬다
    return info
