"""Set-Cookie 를 읽는다 — **값은 출력하지 않는다**(길이만). 이름·속성·수명·크기만 본다.

Set-Cookie 는 다른 헤더와 달리 합칠 수 없다 — 한 줄에 쿠키 하나다.
속성 이름은 대소문자를 구분하지 않는다(`SameSite`=`samesite`). 브라우저가 무시하는
모르는 속성은 `unknown_attrs` 에 모아 둔다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

TOKEN_RE = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")
SESSION_RE = re.compile(r"(sess|sid|token|auth|jwt|login|remember|csrf)", re.IGNORECASE)
KNOWN_ATTRS = {
    "expires", "max-age", "domain", "path", "secure", "httponly", "samesite",
    "partitioned", "priority", "comment", "version",
}
SAMESITE_VALID = {"strict", "lax", "none"}
MAX_AGE_LIMIT = 400 * 86400  # Chrome 상한 400일
MAX_COOKIE_BYTES = 4096
PUBLIC_SUFFIXES = {
    "com", "net", "org", "io", "co", "kr", "jp", "cn", "uk", "de", "fr", "info", "dev", "app",
    "co.kr", "or.kr", "go.kr", "ac.kr", "ne.kr", "re.kr", "co.uk", "co.jp", "com.au", "com.cn",
}


@dataclass
class Cookie:
    raw: str
    name: str = ""
    value_len: int = 0
    value_preview: str = ""
    valid_pair: bool = True
    secure: bool = False
    httponly: bool = False
    partitioned: bool = False
    samesite: str | None = None
    samesite_raw: str | None = None
    domain: str | None = None
    path: str | None = None
    max_age: int | None = None
    expires: datetime | None = None
    expires_raw: str | None = None
    priority: str | None = None
    unknown_attrs: list[str] = field(default_factory=list)
    duplicate_attrs: list[str] = field(default_factory=list)
    invalid_attrs: list[str] = field(default_factory=list)
    size: int = 0
    has_control_value: bool = False

    @property
    def session_like(self) -> bool:
        return bool(SESSION_RE.search(self.name or ""))

    @property
    def domain_stripped(self) -> str | None:
        if self.domain is None:
            return None
        return self.domain.lstrip(".").lower() or None

    def expired(self, now: datetime) -> bool:
        if self.max_age is not None and self.max_age <= 0:
            return True
        if self.expires is not None and self.expires <= now:
            return True
        return False

    def lifetime_seconds(self, now: datetime) -> float | None:
        if self.max_age is not None:
            return float(self.max_age)
        if self.expires is not None:
            return (self.expires - now).total_seconds()
        return None

    def attributes_text(self) -> str:
        parts = []
        if self.domain:
            parts.append(f"Domain={self.domain}")
        if self.path:
            parts.append(f"Path={self.path}")
        if self.expires is not None:
            parts.append("Expires=" + self.expires.strftime("%Y-%m-%dT%H:%M:%SZ"))
        if self.max_age is not None:
            parts.append(f"Max-Age={self.max_age}")
        if self.secure:
            parts.append("Secure")
        if self.httponly:
            parts.append("HttpOnly")
        if self.samesite_raw is not None:
            parts.append(f"SameSite={self.samesite_raw}")
        if self.partitioned:
            parts.append("Partitioned")
        if self.priority:
            parts.append(f"Priority={self.priority}")
        return " · ".join(parts) if parts else "(속성 없음)"


def parse_cookie(raw: str) -> Cookie:
    cookie = Cookie(raw=raw.strip(), size=len(raw.strip().encode("utf-8")))
    parts = raw.split(";")
    head = parts[0].strip() if parts else ""
    if "=" in head:
        name, value = head.split("=", 1)
        cookie.name = name.strip()
        value = value.strip()
        cookie.value_len = len(value)
        cookie.value_preview = "«빈 값»" if not value else f"«{len(value)}자 가림»"
        cookie.has_control_value = any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value)
    else:
        cookie.name = head
        cookie.valid_pair = False
        cookie.value_preview = "«가림»"
    if not cookie.name:
        cookie.valid_pair = False

    seen: set[str] = set()
    for part in parts[1:]:
        part = part.strip()
        if not part:
            cookie.invalid_attrs.append("(빈 속성)")
            continue
        if "=" in part:
            key, val = part.split("=", 1)
            key = key.strip().lower()
            val = val.strip()
        else:
            key, val = part.lower(), None
        if key in seen:
            cookie.duplicate_attrs.append(key)
            continue
        seen.add(key)
        if key == "secure":
            if val is None:
                cookie.secure = True
            else:
                cookie.invalid_attrs.append(part)
        elif key == "httponly":
            if val is None:
                cookie.httponly = True
            else:
                cookie.invalid_attrs.append(part)
        elif key == "partitioned":
            if val is None:
                cookie.partitioned = True
            else:
                cookie.invalid_attrs.append(part)
        elif key == "samesite":
            cookie.samesite_raw = val
            cookie.samesite = (val or "").strip().lower() or None
        elif key == "domain":
            cookie.domain = (val or "").strip()
        elif key == "path":
            cookie.path = (val or "").strip()
        elif key == "max-age":
            try:
                cookie.max_age = int((val or "").strip())
            except ValueError:
                cookie.invalid_attrs.append(f"max-age={val}")
        elif key == "expires":
            cookie.expires_raw = val
            try:
                moment = parsedate_to_datetime(val or "")
                if moment.tzinfo is None:
                    moment = moment.replace(tzinfo=timezone.utc)
                cookie.expires = moment.astimezone(timezone.utc)
            except (TypeError, ValueError, IndexError):
                cookie.invalid_attrs.append(f"expires={val}")
        elif key == "priority":
            cookie.priority = (val or "").strip().lower() or None
        elif key in KNOWN_ATTRS:
            pass
        else:
            cookie.unknown_attrs.append(part)
    return cookie


def parse_cookies(header_values: list[str]) -> list[Cookie]:
    return [parse_cookie(v) for v in header_values]


def valid_cookie_name(name: str) -> bool:
    return bool(name) and bool(TOKEN_RE.match(name))


def is_public_suffix(domain: str) -> bool:
    stripped = domain.lstrip(".").lower()
    return stripped in PUBLIC_SUFFIXES or "." not in stripped


def domain_covers(host: str, domain: str) -> bool:
    """쿠키 Domain 이 요청 호스트를 덮는가 (호스트 또는 상위 도메인)."""
    host = host.lower().strip(".")
    dom = domain.lstrip(".").lower().strip(".")
    if not dom:
        return False
    return host == dom or host.endswith("." + dom)
