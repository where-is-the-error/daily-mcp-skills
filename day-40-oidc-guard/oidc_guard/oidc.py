"""OIDC Discovery 문서와 RFC 9728 보호 리소스 메타데이터를 읽는 도우미."""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlsplit

WELL_KNOWN_OIDC = "/.well-known/openid-configuration"
WELL_KNOWN_AS = "/.well-known/oauth-authorization-server"

ENDPOINT_KEYS = (
    "authorization_endpoint", "token_endpoint", "userinfo_endpoint", "jwks_uri",
    "registration_endpoint", "revocation_endpoint", "introspection_endpoint",
    "end_session_endpoint", "frontchannel_logout_uri", "check_session_iframe",
    "pushed_authorization_request_endpoint", "device_authorization_endpoint",
    "backchannel_authentication_endpoint", "par_endpoint",
)
HTTP_FORBIDDEN_KEYS = (
    "jwks_uri", "authorization_endpoint", "token_endpoint", "userinfo_endpoint",
    "registration_endpoint",
)
HTTP_WARN_KEYS = (
    "introspection_endpoint", "revocation_endpoint", "end_session_endpoint",
    "frontchannel_logout_uri", "check_session_iframe", "pushed_authorization_request_endpoint",
    "device_authorization_endpoint", "backchannel_authentication_endpoint", "par_endpoint",
)


def split_url(url: object):
    if not isinstance(url, str) or not url:
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if not parts.scheme or not parts.netloc:
        return None
    return parts


def is_url(url: object) -> bool:
    return split_url(url) is not None


def is_localhost(host: str | None) -> bool:
    if not host:
        return False
    host = host.lower().strip("[]")
    return host == "localhost" or host.startswith("127.") or host in ("::1", "0.0.0.0")


def scheme_of(url: object) -> str | None:
    parts = split_url(url)
    return parts.scheme.lower() if parts else None


def origin_of(url: object) -> str | None:
    parts = split_url(url)
    if not parts:
        return None
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}"


def is_https(url: object, allow_localhost: bool = True) -> bool:
    parts = split_url(url)
    if not parts:
        return False
    if parts.scheme.lower() == "https":
        return True
    return allow_localhost and parts.scheme.lower() == "http" and is_localhost(parts.hostname)


def derive_issuer_from_url(url: str | None) -> str | None:
    """조회한 discovery URL 에서 문서가 말해야 하는 issuer 를 뺀다 (OIDC Discovery 1.0 §4.3)."""
    if not url:
        return None
    u = url.strip()
    if u.endswith(WELL_KNOWN_OIDC):
        return u[: -len(WELL_KNOWN_OIDC)]
    if u.endswith(WELL_KNOWN_AS):
        return u[: -len(WELL_KNOWN_AS)]
    marker = WELL_KNOWN_AS + "/"
    idx = u.find(marker)
    if idx > 0:
        return u[:idx] + "/" + u[idx + len(marker):]
    return None


@dataclass
class DiscoveryDoc:
    raw: object
    source_url: str | None = None

    def is_dict(self) -> bool:
        return isinstance(self.raw, dict)

    def get(self, key: str, default=None):
        return self.raw.get(key, default) if isinstance(self.raw, dict) else default

    def issuer(self) -> str | None:
        v = self.get("issuer")
        return v if isinstance(v, str) and v else None

    def jwks_uri(self) -> str | None:
        v = self.get("jwks_uri")
        return v if isinstance(v, str) and v else None

    def str_list(self, key: str) -> list[str] | None:
        v = self.get(key)
        if not isinstance(v, list):
            return None
        return [str(x) for x in v]

    def endpoints(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for key in ENDPOINT_KEYS:
            v = self.get(key)
            if isinstance(v, str) and v:
                out[key] = v
        return out

    def pkce_methods(self) -> list[str] | None:
        v = self.get("code_challenge_methods_supported")
        if not isinstance(v, list):
            return None
        return [str(x) for x in v]

    def summary(self) -> str:
        if not self.is_dict():
            return f"discovery: JSON {type(self.raw).__name__}"
        issuer = self.issuer() or "(issuer 없음)"
        eps = len(self.endpoints())
        return f"discovery: issuer {issuer} · endpoint {eps}개 · PKCE {self.pkce_methods()}"


@dataclass
class ProtectedResource:
    raw: object
    source_url: str | None = None

    def is_dict(self) -> bool:
        return isinstance(self.raw, dict)

    def get(self, key: str, default=None):
        return self.raw.get(key, default) if isinstance(self.raw, dict) else default

    def resource(self) -> str | None:
        v = self.get("resource")
        return v if isinstance(v, str) and v else None

    def auth_servers(self) -> list[str]:
        v = self.get("authorization_servers")
        if not isinstance(v, list):
            return []
        return [str(x) for x in v]

    def bearer_methods(self) -> list[str] | None:
        v = self.get("bearer_methods_supported")
        if not isinstance(v, list):
            return None
        return [str(x) for x in v]

    def scopes(self) -> list[str] | None:
        v = self.get("scopes_supported")
        if not isinstance(v, list):
            return None
        return [str(x) for x in v]

    def summary(self) -> str:
        if not self.is_dict():
            return f"protected-resource: JSON {type(self.raw).__name__}"
        return (f"protected-resource: resource {self.resource() or '(없음)'} · "
                f"인가 서버 {len(self.auth_servers())}개")
