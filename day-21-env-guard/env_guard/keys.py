"""키 이름과 값의 모양을 읽는 함수들.

값은 판정에만 쓰고, 밖으로 나갈 때는 mask_value() 를 지난다.
"""

from __future__ import annotations

import math
import re

# 값을 밖으로 내보내지 않는 이름들 — 이름 자체가 '값'이라는 뜻
SECRET_NAME_RE = re.compile(
    r"(?:^|_)(?:SECRET|TOKEN|PASSWORD|PASSWD|PWD|PRIVATE(?:_KEY)?|CREDENTIALS?|"
    r"API_?KEY|ACCESS_?KEY|SECRET_?KEY|SIGNING_?KEY|ENCRYPTION_?KEY|SALT|"
    r"AUTH|BEARER|WEBHOOK|DSN|CONNECTION_?STRING|CLIENT_?SECRET|SERVICE_?ROLE)(?:$|_)",
    re.I,
)
LOOSE_SECRET_NAME_RE = re.compile(r"(?:KEY|PASS|TOKEN|SECRET|AUTH|CRED)", re.I)
STRICT_SECRET_NAME_RE = re.compile(
    r"(?:^|_)(?:SECRET|TOKEN|PASSWORD|PASSWD|PWD|PRIVATE_KEY|API_KEY|ACCESS_KEY|SECRET_KEY|CLIENT_SECRET|CREDENTIALS?)(?:$|_)",
    re.I,
)

PUBLIC_PREFIXES = (
    "NEXT_PUBLIC_",
    "VITE_",
    "REACT_APP_",
    "EXPO_PUBLIC_",
    "NUXT_PUBLIC_",
    "GATSBY_",
    "VUE_APP_",
    "PUBLIC_",
    "STORYBOOK_",
)

KNOWN_PREFIXES = (
    ("sk_live_", "Stripe live secret key"),
    ("sk_test_", "Stripe test secret key"),
    ("rk_live_", "Stripe restricted key"),
    ("sk-ant-", "Anthropic API key"),
    ("sk-proj-", "OpenAI project key"),
    ("ghp_", "GitHub personal access token"),
    ("gho_", "GitHub OAuth token"),
    ("ghs_", "GitHub server token"),
    ("ghu_", "GitHub user token"),
    ("github_pat_", "GitHub fine-grained token"),
    ("glpat-", "GitLab personal access token"),
    ("xoxb-", "Slack bot token"),
    ("xoxp-", "Slack user token"),
    ("xoxa-", "Slack app token"),
    ("AKIA", "AWS access key id"),
    ("ASIA", "AWS temporary access key id"),
    ("AIza", "Google API key"),
    ("ya29.", "Google OAuth token"),
    ("SG.", "SendGrid API key"),
    ("hvs.", "HashiCorp Vault token"),
    ("hvb.", "HashiCorp Vault batch token"),
    ("npm_", "npm token"),
    ("pypi-", "PyPI token"),
    ("dckr_pat_", "Docker Hub token"),
    ("shpat_", "Shopify access token"),
    ("Bearer ", "Bearer 인증 헤더"),
    ("-----BEGIN", "PEM 개인키"),
)

PLACEHOLDER_RE = re.compile(
    r"^(?:|x+|\*+|\.+|<[^>]*>|changeme|change-me|change_me|your[-_].*|placeholder|"
    r"todo|dummy|example|sample|test|secret|password|pass|none|null|false|true|0|-)$",
    re.I,
)
URL_CRED_RE = re.compile(r"^[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@", re.I)
PLACEHOLDER_CREDENTIALS = {
    ("user", "password"), ("user", "pass"), ("username", "password"), ("user", "secret"),
    ("postgres", "postgres"), ("root", "root"), ("admin", "admin"), ("admin", "password"),
    ("test", "test"), ("example", "example"), ("app", "app"), ("guest", "guest"),
    ("postgres", "testpass"), ("user", "pass"), ("user", "test"), ("user", "dev"),
    ("admin", "secret"), ("postgres", "devpass"), ("postgres", "local"),
}
PLACEHOLDER_HINT_RE = re.compile(
    r"(?:insecure|replace[_-]?(?:with|me)|placeholder|change[_-]?me|example|dummy|"
    r"your[_-]|secret[_-]?value|todo|not[_-]?a[_-]?real)", re.I)
JWT_RE = re.compile(r"^eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}$")
HEX_RE = re.compile(r"^[0-9a-fA-F]{32,}$")
B64_RE = re.compile(r"^[A-Za-z0-9+/=_-]{32,}$")


def is_secret_name(key: str) -> bool:
    """이름만 보고 '값을 숨겨야 하는 키'인지 판단한다 (보수적으로 넓게)."""
    if SECRET_NAME_RE.search(key):
        return True
    return False


def is_loosely_secret_name(key: str) -> bool:
    return bool(LOOSE_SECRET_NAME_RE.search(key))


def is_strict_secret_name(key: str) -> bool:
    return bool(STRICT_SECRET_NAME_RE.search(key))


def is_publishable(key: str) -> bool:
    """공개되어도 되는 이름 — Stripe publishable, reCAPTCHA site key 등."""
    upper = key.upper()
    return any(tok in upper for tok in ("PUBLISHABLE", "PUBLIC_KEY", "SITE_KEY", "ANON_KEY"))


def public_prefix(key: str) -> str:
    upper = key.upper()
    for p in PUBLIC_PREFIXES:
        if upper.startswith(p):
            return p
    return ""


def looks_like_secret(value: str | None) -> bool:
    if not value:
        return False
    v = value.strip().strip("\"'")
    if not v or PLACEHOLDER_RE.match(v) or PLACEHOLDER_HINT_RE.search(v):
        return False
    if has_url_credentials(v):
        return True
    if JWT_RE.match(v):
        return True
    for prefix, _ in KNOWN_PREFIXES:
        if v.startswith(prefix):
            return True
    if HEX_RE.match(v) and len(v) >= 40:
        return True
    if B64_RE.match(v) and _entropy(v) >= 3.6 and len(v) >= 40:
        return True
    return False


def _entropy(s: str) -> float:
    if not s:
        return 0.0
    counts = {}
    for ch in s:
        counts[ch] = counts.get(ch, 0) + 1
    total = len(s)
    return -sum((c / total) * math.log2(c / total) for c in counts.values())


def secret_kind(value: str | None) -> str:
    """알려진 접두사면 그 이름을, 아니면 빈 문자열."""
    if not value:
        return ""
    v = value.strip().strip("\"'")
    for prefix, label in KNOWN_PREFIXES:
        if v.startswith(prefix):
            return label
    if URL_CRED_RE.match(v):
        return "URL 안의 아이디·비밀번호"
    if JWT_RE.match(v):
        return "JWT"
    return ""


def is_placeholder(value: str | None) -> bool:
    if value is None:
        return True
    v = value.strip().strip("\"'")
    return bool(PLACEHOLDER_RE.match(v) or PLACEHOLDER_HINT_RE.search(v))


def has_url_credentials(value: str | None) -> bool:
    if not value:
        return False
    v = value.strip().strip("\"'")
    if not URL_CRED_RE.match(v):
        return False
    m = re.match(r"^[a-z][a-z0-9+.-]*://([^/\s:@]+):([^/\s@]+)@", v, re.I)
    if m and (m.group(1).lower(), m.group(2).lower()) in PLACEHOLDER_CREDENTIALS:
        return False
    return True


def auth_in_url(value: str | None) -> str:
    """URL 안의 사용자 이름만 돌려준다 (비밀번호는 절대 돌려주지 않는다)."""
    if not value or not URL_CRED_RE.match(value.strip()):
        return ""
    m = re.match(r"^[a-z][a-z0-9+.-]*://([^/\s:@]+):", value.strip(), re.I)
    return m.group(1) if m else ""


def mask_value(value: str | None, key: str = "") -> str:
    """값을 밖으로 내보낼 때 쓰는 유일한 통로.

    비밀처럼 보이는 값은 **모양만** 남기고, 아니면 짧게 보여 준다.
    """
    if value is None:
        return "<선언만 됨>"
    if value == "":
        return "<빈 값>"
    if is_secret_name(key) or looks_like_secret(value) or has_url_credentials(value):
        kind = secret_kind(value)
        shape = f"{len(value)}자"
        if kind:
            return f"<가림: {kind}, {shape}>"
        return f"<가림: {shape}>"
    if len(value) > 40:
        return value[:24] + "…"
    return value


def normalize(key: str) -> str:
    return re.sub(r"[^A-Z0-9]", "_", key.upper())


def concept(key: str) -> str:
    """이름에서 흔한 접두사·접미사를 떼어 '같은 뜻'을 묶는 데 쓴다."""
    k = normalize(key)
    for prefix in ("NEXT_PUBLIC_", "VITE_", "REACT_APP_", "EXPO_PUBLIC_", "PUBLIC_", "APP_", "MY_"):
        if k.startswith(prefix):
            k = k[len(prefix):]
    for prefix in ("DATABASE_", "DB_", "POSTGRES_", "PG_", "MYSQL_"):
        if k.startswith(prefix):
            k = "DB_" + k[len(prefix):]
            break
    return k


def is_valid_key(key: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key))


def is_boolean_value(value: str | None) -> bool:
    return (value or "").strip().strip("\"'").lower() in {"1", "0", "true", "false", "yes", "no", "on", "off"}


def is_port_value(value: str | None) -> bool:
    v = (value or "").strip().strip("\"'")
    return v.isdigit() and 0 < int(v) < 65536
