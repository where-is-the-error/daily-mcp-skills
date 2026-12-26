"""묶음 모델 — discovery 문서 · JWKS · 토큰들 · 검증 기준을 한 곳에 모은다."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import oidc as O
from .jwtcodec import ParsedToken, guess_kind, parse_token
from .jwks import JwksSet, parse_jwks

DEFAULT_WORDLIST = (
    "secret", "password", "123456", "changeme", "admin", "jwt", "token", "secretkey",
    "supersecret", "key", "your-256-bit-secret", "test", "qwerty", "letmein", "default",
    "root", "private", "s3cr3t", "password123", "secret123", "jwtsecret", "mysecret",
    "P@ssw0rd", "welcome", "1234567890", "password1", "iloveyou", "abc123", "qwerty123",
    "secret-key", "my-secret-key", "jwt-secret", "jwt_secret", "supersecretkey",
    "your-256-bit-secret-key", "your-384-bit-secret", "your-512-bit-secret",
    "keyboard cat", "shhhhh", "s3cr3t-k3y", "dev-secret", "test-secret", "local-secret",
)


@dataclass
class Expected:
    issuer: str | None = None
    audiences: list[str] = field(default_factory=list)
    client_id: str | None = None
    allowed_algs: list[str] | None = None
    max_lifetime_s: int = 86400
    leeway_s: int = 60
    now: int | None = None
    nonce: str | None = None
    max_age_s: int | None = None
    required_scopes: list[str] = field(default_factory=list)
    resource: str | None = None
    discovery_url: str | None = None
    hmac_secret: str | None = None

    def is_empty(self) -> bool:
        return not any([
            self.issuer, self.audiences, self.client_id, self.allowed_algs, self.required_scopes,
            self.nonce, self.max_age_s, self.resource, self.discovery_url, self.hmac_secret,
        ])

    @classmethod
    def from_dict(cls, data: dict) -> "Expected":
        def _list(value):
            if value is None:
                return []
            if isinstance(value, str):
                return [x.strip() for x in value.split(",") if x.strip()]
            if isinstance(value, (list, tuple)):
                return [str(x) for x in value]
            return []

        aud = data.get("audience", data.get("audiences"))
        return cls(
            issuer=data.get("issuer"),
            audiences=_list(aud),
            client_id=data.get("client_id"),
            allowed_algs=_list(data.get("allowed_algs")) or None,
            max_lifetime_s=int(data.get("max_lifetime_s", 86400)),
            leeway_s=int(data.get("leeway_s", 60)),
            now=int(data["now"]) if data.get("now") is not None else None,
            nonce=data.get("nonce"),
            max_age_s=int(data["max_age_s"]) if data.get("max_age_s") is not None else None,
            required_scopes=_list(data.get("required_scopes")),
            resource=data.get("resource"),
            discovery_url=data.get("discovery_url"),
            hmac_secret=data.get("hmac_secret"),
        )

    def to_dict(self) -> dict:
        out = {
            "issuer": self.issuer, "audience": list(self.audiences), "client_id": self.client_id,
            "allowed_algs": self.allowed_algs, "max_lifetime_s": self.max_lifetime_s,
            "leeway_s": self.leeway_s, "now": self.now, "nonce": self.nonce,
            "max_age_s": self.max_age_s, "required_scopes": list(self.required_scopes),
            "resource": self.resource, "discovery_url": self.discovery_url,
        }
        if self.hmac_secret:
            out["hmac_secret"] = "***"
        return out

    def resolved_now(self) -> int:
        return int(self.now) if self.now is not None else int(time.time())


@dataclass
class TokenEntry:
    label: str
    raw: str
    kind: str
    parsed: ParsedToken

    def header(self) -> dict:
        return self.parsed.header if isinstance(self.parsed.header, dict) else {}

    def payload(self) -> dict:
        return self.parsed.payload if isinstance(self.parsed.payload, dict) else {}


@dataclass
class Bundle:
    discovery: O.DiscoveryDoc | None = None
    discovery_source: str | None = None
    jwks: JwksSet | None = None
    jwks_source: str | None = None
    protected_resource: O.ProtectedResource | None = None
    tokens: list[TokenEntry] = field(default_factory=list)
    expected: Expected = field(default_factory=Expected)
    wordlist: list[str] | None = None
    files: dict[str, str] = field(default_factory=dict)

    def has_anything(self) -> bool:
        return bool(self.discovery or self.jwks or self.protected_resource or self.tokens)

    def normalized_wordlist(self) -> list[str]:
        return list(self.wordlist) if self.wordlist is not None else list(DEFAULT_WORDLIST)

    def token(self, label: str) -> TokenEntry:
        for t in self.tokens:
            if t.label == label:
                return t
        if not label and len(self.tokens) == 1:
            return self.tokens[0]
        raise KeyError(f"그런 토큰이 없습니다: {label} (불러온 토큰: {', '.join(t.label for t in self.tokens) or '없음'})")

    def summary(self) -> str:
        parts = []
        if self.discovery is not None:
            parts.append(self.discovery.summary())
        else:
            parts.append("discovery: 없음")
        parts.append(self.jwks.summary() if self.jwks is not None else "JWKS: 없음")
        parts.append(f"토큰 {len(self.tokens)}개" + (f" ({', '.join(t.label for t in self.tokens)})" if self.tokens else ""))
        if self.protected_resource is not None:
            parts.append(self.protected_resource.summary())
        return " · ".join(parts)


def parse_json_or_raw(text: str):
    try:
        return json.loads(text), True
    except (json.JSONDecodeError, ValueError):
        return text, False


def add_discovery_text(bundle: Bundle, text: str, source_url: str | None = None) -> O.DiscoveryDoc:
    obj, _ = parse_json_or_raw(text)
    bundle.discovery = O.DiscoveryDoc(raw=obj, source_url=source_url or bundle.expected.discovery_url)
    bundle.discovery_source = source_url or bundle.discovery.source_url
    bundle.files["discovery"] = text
    return bundle.discovery


def add_jwks_text(bundle: Bundle, text: str, source_url: str | None = None) -> JwksSet:
    obj, _ = parse_json_or_raw(text)
    bundle.jwks = parse_jwks(obj)
    bundle.jwks_source = source_url
    bundle.files["jwks"] = text
    return bundle.jwks


def add_protected_resource_text(bundle: Bundle, text: str, source_url: str | None = None) -> O.ProtectedResource:
    obj, _ = parse_json_or_raw(text)
    bundle.protected_resource = O.ProtectedResource(raw=obj, source_url=source_url)
    bundle.files["protected_resource"] = text
    return bundle.protected_resource


def add_token_text(bundle: Bundle, text: str, label: str = "", kind: str = "auto") -> TokenEntry:
    parsed = parse_token(text)
    if kind in ("auto", "", None):
        name = (label or "").lower()
        if "access" in name:
            kind = "access_token"
        elif "id" in name and "token" in name:
            kind = "id_token"
        else:
            kind = guess_kind(parsed)
    if kind not in ("id_token", "access_token", "token"):
        raise ValueError(f"알 수 없는 kind: {kind} — auto/id_token/access_token/token")
    label = label or f"token-{len(bundle.tokens) + 1}"
    for existing in bundle.tokens:
        if existing.label == label:
            existing.raw, existing.kind, existing.parsed = text, kind, parsed
            return existing
    entry = TokenEntry(label=label, raw=text, kind=kind, parsed=parsed)
    bundle.tokens.append(entry)
    return entry


_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*$|"
                       r"^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*\.[A-Za-z0-9_-]*$")


def _looks_like_token(text: str) -> bool:
    body = text.strip()
    if body.lower().startswith("bearer "):
        body = body[7:].strip()
    return bool(_TOKEN_RE.match(body))


def load_bundle_dir(bundle: Bundle, folder: Path) -> None:
    """폴더 하나를 묶음으로 읽는다 — expected.json · discovery · jwks · *.jwt · protected-resource."""
    folder = Path(folder)
    if not folder.is_dir():
        raise ValueError(f"{folder} 는 폴더가 아니다")
    json_files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".json")
    text_files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in (".jwt", ".txt"))

    for path in json_files:
        if path.name in ("expected.json", "verify.json"):
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                bundle.expected = Expected.from_dict(data)
                bundle.files["expected"] = path.read_text(encoding="utf-8")
    for path in json_files:
        text = path.read_text(encoding="utf-8")
        obj, ok = parse_json_or_raw(text)
        name = path.name.lower()
        if path.name in ("expected.json", "verify.json"):
            continue
        if ok and isinstance(obj, dict) and "keys" in obj and "issuer" not in obj:
            add_jwks_text(bundle, text)
        elif ok and isinstance(obj, dict) and "issuer" in obj:
            add_discovery_text(bundle, text, bundle.expected.discovery_url)
        elif ok and isinstance(obj, dict) and "authorization_servers" in obj:
            add_protected_resource_text(bundle, text)
        elif ok and isinstance(obj, dict) and "resource" in obj:
            add_protected_resource_text(bundle, text)
        elif "jwks" in name:
            add_jwks_text(bundle, text)
        elif "discovery" in name or "openid-configuration" in name:
            add_discovery_text(bundle, text, bundle.expected.discovery_url)

    for path in text_files:
        text = path.read_text(encoding="utf-8")
        name = path.name.lower()
        if path.name == "wordlist.txt":
            bundle.wordlist = [line.strip() for line in text.splitlines() if line.strip()]
            continue
        if not _looks_like_token(text):
            continue
        label = path.stem
        kind = "auto"
        if "access" in name:
            kind = "access_token"
        elif "id" in name:
            kind = "id_token"
        add_token_text(bundle, text.strip(), label=label, kind=kind)


def load_text_auto(bundle: Bundle, text: str, name: str, kind: str = "auto"):
    """이름·내용으로 종류를 정해 묶음에 더한다."""
    lowered = name.lower()
    if kind == "auto":
        if lowered.endswith(".token") or lowered.endswith(".jwt") or _looks_like_token(text):
            return add_token_text(bundle, text, label=Path(name).stem, kind="auto")
        if "expected" in lowered:
            bundle.expected = Expected.from_dict(json.loads(text))
            bundle.files["expected"] = text
            return bundle.expected
        obj, ok = parse_json_or_raw(text)
        if ok and isinstance(obj, dict):
            if "keys" in obj and "issuer" not in obj:
                return add_jwks_text(bundle, text)
            if "issuer" in obj:
                return add_discovery_text(bundle, text, bundle.expected.discovery_url)
            if "authorization_servers" in obj or ("resource" in obj and "bearer_methods_supported" in obj):
                return add_protected_resource_text(bundle, text)
    mapping = {
        "discovery": lambda: add_discovery_text(bundle, text),
        "jwks": lambda: add_jwks_text(bundle, text),
        "protected_resource": lambda: add_protected_resource_text(bundle, text),
        "token": lambda: add_token_text(bundle, text, label=Path(name).stem, kind="auto"),
    }
    if kind not in mapping:
        raise ValueError(f"알 수 없는 kind: {kind} — auto/discovery/jwks/protected_resource/token")
    return mapping[kind]()
