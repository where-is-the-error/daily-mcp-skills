"""HTTP 응답 헤더 한 벌을 읽는다 — 원시 텍스트(`HTTP/1.1 200 OK` + `Name: value`) 또는 JSON.

헤더 이름은 대소문자를 구분하지 않는다. 같은 이름이 여러 번 오면 **리스트로 그대로 보관**한다
(Set-Cookie 는 합칠 수 없고, CSP 가 두 벌이면 둘 다 만족해야 하며, HSTS 가 둘이면 브라우저가 무시한다).
`curl -I` 처럼 응답 블록이 여러 개(리다이렉트 체인)면 **마지막 블록**을 최종 응답으로 쓴다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

# 사람이 읽는 출력·고친 파일에서 쓰는 표준 표기
CANONICAL = {
    "content-security-policy": "Content-Security-Policy",
    "content-security-policy-report-only": "Content-Security-Policy-Report-Only",
    "strict-transport-security": "Strict-Transport-Security",
    "x-frame-options": "X-Frame-Options",
    "x-content-type-options": "X-Content-Type-Options",
    "referrer-policy": "Referrer-Policy",
    "permissions-policy": "Permissions-Policy",
    "cross-origin-opener-policy": "Cross-Origin-Opener-Policy",
    "cross-origin-embedder-policy": "Cross-Origin-Embedder-Policy",
    "cross-origin-resource-policy": "Cross-Origin-Resource-Policy",
    "access-control-allow-origin": "Access-Control-Allow-Origin",
    "access-control-allow-credentials": "Access-Control-Allow-Credentials",
    "access-control-allow-methods": "Access-Control-Allow-Methods",
    "access-control-allow-headers": "Access-Control-Allow-Headers",
    "set-cookie": "Set-Cookie",
    "cache-control": "Cache-Control",
    "content-type": "Content-Type",
    "server": "Server",
    "x-powered-by": "X-Powered-By",
    "x-xss-protection": "X-XSS-Protection",
    "expect-ct": "Expect-CT",
    "public-key-pins": "Public-Key-Pins",
    "feature-policy": "Feature-Policy",
    "x-aspnet-version": "X-AspNet-Version",
    "x-aspnetmvc-version": "X-AspNetMvc-Version",
    "x-generator": "X-Generator",
    "vary": "Vary",
    "via": "Via",
}


def canonical_name(name: str) -> str:
    key = name.strip().lower()
    if key in CANONICAL:
        return CANONICAL[key]
    return "-".join(part.capitalize() for part in key.split("-") if part)


@dataclass
class Header:
    name: str  # 소문자
    value: str
    raw_name: str = ""

    def __post_init__(self) -> None:
        self.name = self.name.strip().lower()
        if not self.raw_name:
            self.raw_name = canonical_name(self.name)

    def line(self) -> str:
        return f"{canonical_name(self.name)}: {self.value}"


@dataclass
class HeaderSet:
    headers: list[Header] = field(default_factory=list)
    status_line: str | None = None
    blocks: int = 0
    source_format: str = "raw"  # raw | json | empty
    notes: dict = field(default_factory=lambda: {
        "obs_fold": 0, "malformed": 0, "body_skipped": False, "bom": False, "blocks": 0,
    })

    def get_all(self, name: str) -> list[str]:
        key = name.strip().lower()
        return [h.value for h in self.headers if h.name == key]

    def first(self, name: str, default: str = "") -> str:
        values = self.get_all(name)
        return values[0] if values else default

    def joined(self, name: str, sep: str = ", ") -> str:
        values = self.get_all(name)
        return sep.join(values)

    def has(self, name: str) -> bool:
        key = name.strip().lower()
        return any(h.name == key for h in self.headers)

    def count(self, name: str) -> int:
        return len(self.get_all(name))

    def names(self) -> list[str]:
        seen: list[str] = []
        for h in self.headers:
            if h.name not in seen:
                seen.append(h.name)
        return seen

    def remove(self, *names: str) -> int:
        keys = {n.strip().lower() for n in names}
        before = len(self.headers)
        self.headers = [h for h in self.headers if h.name not in keys]
        return before - len(self.headers)

    def set_single(self, name: str, value: str) -> None:
        """같은 이름을 모두 지우고 맨 뒤에 하나 둔다."""
        key = name.strip().lower()
        self.remove(key)
        self.headers.append(Header(key, value))

    def set_all(self, name: str, values: list[str]) -> None:
        key = name.strip().lower()
        index = next((i for i, h in enumerate(self.headers) if h.name == key), None)
        filtered = [h for h in self.headers if h.name != key]
        if index is None:
            index = len(filtered)
        for offset, value in enumerate(values):
            filtered.insert(min(index + offset, len(filtered)), Header(key, value))
        self.headers = filtered

    def to_text(self) -> str:
        lines: list[str] = []
        if self.status_line:
            lines.append(self.status_line)
        lines.extend(h.line() for h in self.headers)
        return "\n".join(lines) + "\n"


def _header_from_json_item(key: str, value) -> list[Header]:
    if isinstance(value, list):
        return [Header(key, str(v).strip()) for v in value]
    if value is None:
        return []
    return [Header(key, str(value).strip())]


def parse_headers_json(obj, name: str = "", raw: str = "") -> HeaderSet:
    headers: list[Header] = []
    if isinstance(obj, dict):
        if "headers" in obj and isinstance(obj["headers"], (dict, list)):
            obj = obj["headers"]
    if isinstance(obj, dict):
        for key, value in obj.items():
            if not isinstance(key, str) or not key.strip():
                continue
            headers.extend(_header_from_json_item(key, value))
    elif isinstance(obj, list):
        for item in obj:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                headers.extend(_header_from_json_item(str(item[0]), item[1]))
            elif isinstance(item, dict) and "name" in item and "value" in item:
                headers.extend(_header_from_json_item(str(item["name"]), item["value"]))
            else:
                raise ValueError("JSON 헤더 목록은 [[이름, 값], ...] 또는 [{'name','value'}] 여야 합니다")
    else:
        raise ValueError("JSON 헤더는 객체(이름 → 값/값 목록)여야 합니다")
    return HeaderSet(headers=headers, status_line=None, blocks=1 if headers else 0,
                     source_format="json", notes={"obs_fold": 0, "malformed": 0,
                                                  "body_skipped": False, "bom": False, "blocks": 1})


def parse_headers_text(text: str, name: str = "") -> HeaderSet:
    """원시 HTTP 응답 헤더 또는 JSON 문자열을 HeaderSet 으로."""
    if text is None:
        text = ""
    notes = {"obs_fold": 0, "malformed": 0, "body_skipped": False, "bom": False, "blocks": 0}
    working = text
    if working.startswith("\ufeff"):
        working = working[1:]
        notes["bom"] = True
    stripped = working.lstrip()
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            obj = None
        if obj is not None and isinstance(obj, (dict, list)):
            parsed = parse_headers_json(obj, name=name, raw=text)
            parsed.notes["bom"] = notes["bom"]
            return parsed

    normalized = working.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    blocks: list[tuple[str | None, list[Header]]] = []
    current_status: str | None = None
    current_headers: list[Header] = []
    started = False
    closed = False
    for line in lines:
        if line.strip() == "":
            if current_headers or current_status:
                blocks.append((current_status, current_headers))
                current_status, current_headers = None, []
                closed = True
            continue
        if line[:5].upper() == "HTTP/":
            if current_headers or current_status:
                blocks.append((current_status, current_headers))
            current_status = line.strip()
            current_headers = []
            started = True
            closed = False
            continue
        if closed:
            # 헤더 블록 뒤의 본문 — 읽지 않는다
            notes["body_skipped"] = True
            break
        if line[0] in " \t" and current_headers:
            last = current_headers[-1]
            last.value = (last.value + " " + line.strip()).strip()
            notes["obs_fold"] += 1
            continue
        if ":" in line:
            raw_name, value = line.split(":", 1)
            raw_name = raw_name.strip()
            if not raw_name or any(ch.isspace() for ch in raw_name):
                notes["malformed"] += 1
                continue
            current_headers.append(Header(raw_name, value.strip(), raw_name))
        else:
            notes["malformed"] += 1
    if current_headers or current_status:
        blocks.append((current_status, current_headers))

    notes["blocks"] = len(blocks)
    if not blocks:
        return HeaderSet(headers=[], status_line=None, blocks=0, source_format="empty", notes=notes)
    status_line, headers = blocks[-1]
    return HeaderSet(headers=headers, status_line=status_line, blocks=len(blocks),
                     source_format="raw", notes=notes)
