"""Package URL (purl) 파서 — https://github.com/package-url/purl-spec 의 설계를 직접 구현.

`pkg:type/namespace/name@version?qualifiers#subpath` 을 읽는다.
문법 오류는 PurlError.kind 로 나눠 돌려준다:
  syntax · encoding · subpath · name · type · qualifier
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .errors import PurlError

_HEX = set("0123456789abcdefABCDEF")
_TYPE_RE = re.compile(r"^[A-Za-z0-9.+-]+$")
_KEY_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def percent_decode(s: str, what: str = "요소") -> str:
    """엄격한 퍼센트 디코딩 — 잘못된 % 뒤 16진수·비UTF-8 이면 PurlError(kind=encoding)."""
    out = bytearray()
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "%":
            if i + 2 >= n:
                raise PurlError(f"{what}의 '%' 뒤에 16진수 두 자리가 없다: {s!r}", "encoding")
            h = s[i + 1:i + 3]
            if len(h) != 2 or h[0] not in _HEX or h[1] not in _HEX:
                raise PurlError(f"{what}에 잘못된 퍼센트 인코딩 %{h}: {s!r}", "encoding")
            out.append(int(h, 16))
            i += 3
        else:
            out.extend(ch.encode("utf-8"))
            i += 1
    try:
        return out.decode("utf-8")
    except UnicodeDecodeError:
        raise PurlError(f"{what}의 퍼센트 인코딩이 UTF-8 이 아니다: {s!r}", "encoding")


@dataclass
class Purl:
    type: str                       # 소문자 정본
    type_raw: str = ""
    namespace: str | None = None
    name: str = ""
    version: str | None = None
    qualifiers: dict[str, str] = field(default_factory=dict)
    qualifier_order: list[str] = field(default_factory=list)
    subpath: str | None = None
    raw: str = ""

    @property
    def type_case_ok(self) -> bool:
        return not self.type_raw or self.type_raw == self.type_raw.lower()

    @property
    def qualifiers_sorted(self) -> bool:
        return self.qualifier_order == sorted(self.qualifier_order)

    def canonical(self, *, lowercase_type: bool = True) -> str:
        t = self.type.lower() if lowercase_type else self.type
        out = f"pkg:{t}/"
        if self.namespace:
            out += "/".join(_encode(seg) for seg in self.namespace.split("/")) + "/"
        out += _encode(self.name)
        if self.version is not None:
            out += "@" + _encode(self.version)
        if self.qualifiers:
            pairs = []
            for k in sorted(self.qualifiers):
                pairs.append(f"{k}={_encode(self.qualifiers[k])}")
            out += "?" + "&".join(pairs)
        if self.subpath:
            out += "#" + "/".join(_encode(seg) for seg in self.subpath.split("/"))
        return out

    def to_dict(self) -> dict:
        return {"type": self.type, "namespace": self.namespace, "name": self.name,
                "version": self.version, "qualifiers": dict(self.qualifiers),
                "subpath": self.subpath}


_SAFE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._~-")


def _encode(s: str) -> str:
    out = []
    for b in s.encode("utf-8"):
        ch = chr(b)
        if ch in _SAFE:
            out.append(ch)
        else:
            out.append(f"%{b:02X}")
    return "".join(out)


def parse_purl(raw: str) -> Purl:
    """purl 문자열 하나를 읽는다. 문법이 아니면 PurlError."""
    if not isinstance(raw, str) or not raw:
        raise PurlError("purl 이 비어 있다", "syntax")
    s = raw.strip()
    if s != raw:
        raise PurlError(f"purl 앞뒤에 공백이 있다: {raw!r}", "syntax")
    if not s.startswith("pkg:"):
        raise PurlError(f"scheme 이 pkg: 가 아니다: {raw!r}", "syntax")
    if any(ch.isspace() for ch in s):
        raise PurlError(f"purl 에 공백이 있다 — 퍼센트 인코딩해야 한다: {raw!r}", "encoding")
    rest = s[4:]
    # subpath (fragment) — 먼저 떼어낸다
    subpath_raw = None
    if "#" in rest:
        rest, subpath_raw = rest.split("#", 1)
    qual_raw = None
    if "?" in rest:
        rest, qual_raw = rest.split("?", 1)
    # type
    if "/" in rest:
        type_raw, path = rest.split("/", 1)
    else:
        type_raw, path = rest, ""
    if not type_raw:
        raise PurlError(f"type 이 없다: {raw!r}", "type")
    if not _TYPE_RE.match(type_raw):
        raise PurlError(f"type 에 허용되지 않는 글자가 있다: {type_raw!r}", "type")
    if not path:
        raise PurlError(f"name 이 없다: {raw!r}", "name")
    # name / version — 마지막 '/' 뒤 조각이 name[@version]
    segs = path.split("/")
    if any(seg == "" for seg in segs):
        raise PurlError(f"경로에 빈 칸이 있다: {raw!r}", "syntax")
    last = segs[-1]
    ns_segs = segs[:-1]
    version_raw = None
    if "@" in last:
        name_part, version_raw = last.rsplit("@", 1)
        if not name_part:
            raise PurlError(f"name 이 없다: {raw!r}", "name")
        if version_raw == "":
            raise PurlError(f"@ 뒤 version 이 비어 있다: {raw!r}", "syntax")
    else:
        name_part = last
    name = percent_decode(name_part, "name")
    if not name or "/" in name:
        raise PurlError(f"name 이 비었거나 '/' 를 담고 있다: {raw!r}", "name")
    version = percent_decode(version_raw, "version") if version_raw is not None else None
    if version is not None and ("/" in version or version == ""):
        raise PurlError(f"version 이 비었거나 '/' 를 담고 있다: {raw!r}", "syntax")
    namespace = None
    if ns_segs:
        decoded = [percent_decode(seg, "namespace") for seg in ns_segs]
        for seg in decoded:
            if seg in (".", "..") or "/" in seg or seg == "":
                raise PurlError(f"namespace 에 . · .. · 빈 칸이 있다: {raw!r}", "subpath")
        namespace = "/".join(decoded)
    qualifiers: dict[str, str] = {}
    order: list[str] = []
    if qual_raw is not None:
        if qual_raw == "":
            raise PurlError(f"'?' 뒤 qualifier 가 비어 있다: {raw!r}", "qualifier")
        for pair in qual_raw.split("&"):
            if "=" not in pair:
                raise PurlError(f"qualifier 에 '=' 가 없다: {pair!r}", "qualifier")
            k, v = pair.split("=", 1)
            if not k or not _KEY_RE.match(k):
                raise PurlError(f"qualifier 키가 잘못됐다: {pair!r}", "qualifier")
            if v == "":
                raise PurlError(f"qualifier 값이 비어 있다: {pair!r}", "qualifier")
            key = k.lower()
            if key in qualifiers:
                raise PurlError(f"qualifier 키가 두 번 나온다: {key}", "qualifier")
            qualifiers[key] = percent_decode(v, "qualifier")
            order.append(key)
    subpath = None
    if subpath_raw is not None:
        if subpath_raw == "":
            raise PurlError(f"'#' 뒤 subpath 가 비어 있다: {raw!r}", "subpath")
        parts = subpath_raw.split("/")
        for part in parts:
            if part in ("", ".", ".."):
                raise PurlError(f"subpath 에 . · .. · 빈 칸이 있다: {raw!r}", "subpath")
            dec = percent_decode(part, "subpath")
            if dec in ("", ".", "..") or "/" in dec:
                raise PurlError(f"subpath 에 . · .. · 빈 칸이 있다: {raw!r}", "subpath")
        subpath = "/".join(parts)
    return Purl(type=type_raw.lower(), type_raw=type_raw, namespace=namespace, name=name,
                version=version, qualifiers=qualifiers, qualifier_order=order,
                subpath=subpath, raw=raw)


def looks_like_purl(s: str) -> bool:
    return isinstance(s, str) and s.startswith("pkg:")
