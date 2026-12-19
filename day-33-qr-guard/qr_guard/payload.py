"""What is inside the code — structured payload builders and what a public code reveals.

Builders follow the conventions scanners expect (WIFI: escaping, vCard CRLF,
mailto query encoding) and the analyser reads the same fields back so the guard
can say what anyone with a phone camera would learn, and what a URL hides.
"""

from __future__ import annotations

import ipaddress
import re
import unicodedata
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, quote, urlsplit

SHORTENERS = {
    "bit.ly", "t.co", "goo.gl", "tinyurl.com", "ow.ly", "is.gd", "buff.ly", "cutt.ly",
    "rebrand.ly", "s.id", "url.kr", "me2.do", "vo.la", "han.gl", "buly.kr", "lnkd.in",
    "rb.gy", "shorturl.at", "t.ly", "tiny.cc", "kko.to", "naver.me", "urlzip.in", "도메인.kr",
}
TRACKING_KEYS = {"gclid", "fbclid", "msclkid", "yclid", "igshid", "mc_cid", "mc_eid", "_hsenc"}
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?82[-.\s]?)?0?1[016789][-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_IPV4_RE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")

KOREA = "Hangul"
LATIN = "LATIN"
CYRILLIC = "CYRILLIC"
GREEK = "GREEK"
CJK = "CJK"
SCRIPT_NAMES = {"LATIN": "라틴", "CYRILLIC": "키릴", "GREEK": "그리스", "HAN": "한자",
                "HIRAGANA": "히라가나", "KATAKANA": "가타카나", "HANGUL": "한글", "ARABIC": "아랍"}


@dataclass
class PayloadInfo:
    raw: str
    kind: str
    fields: dict = field(default_factory=dict)
    byte_len: int = 0
    char_len: int = 0
    scheme: str | None = None
    host: str | None = None
    url_risks: list[str] = field(default_factory=list)
    url_facts: dict = field(default_factory=dict)
    exposures: list[str] = field(default_factory=list)
    control_chars: bool = False
    notes: list[str] = field(default_factory=list)


# ------------------------------------------------------------------- builders

def _escape_wifi(value: str) -> str:
    out = []
    for ch in value:
        if ch in '\\;,:"':
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def _unescape_wifi(value: str) -> str:
    out = []
    escaped = False
    for ch in value:
        if escaped:
            out.append(ch)
            escaped = False
        elif ch == "\\":
            escaped = True
        else:
            out.append(ch)
    return "".join(out)


def _split_wifi(body: str) -> list[tuple[str, str]]:
    """Split WIFI: body on unescaped semicolons into key:value pairs."""
    items = []
    buf = []
    escaped = False
    for ch in body:
        if escaped:
            buf.append("\\" + ch)
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == ";":
            items.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    if buf:
        items.append("".join(buf))
    pairs = []
    for item in items:
        if ":" in item:
            key, val = item.split(":", 1)
            pairs.append((key.upper(), val))
    return pairs


def _vcard_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def build_payload(kind: str, params: dict | None = None) -> str:
    """Build a structured payload string from parameters (the qrzap-style half)."""
    params = dict(params or {})
    kind = kind.lower().strip()
    if kind == "url":
        url = str(params.get("url", "")).strip()
        if not url:
            raise ValueError("url 파라미터가 필요합니다")
        if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", url):
            url = "https://" + url
        return url
    if kind == "text":
        text = str(params.get("text", ""))
        if not text:
            raise ValueError("text 파라미터가 필요합니다")
        return text
    if kind == "wifi":
        ssid = str(params.get("ssid", ""))
        if not ssid:
            raise ValueError("ssid 파라미터가 필요합니다")
        auth_raw = str(params.get("auth", "WPA" if params.get("password") else "nopass")).upper()
        if auth_raw not in ("WPA", "WEP", "NOPASS", "WPA2-EAP", "SAE"):
            raise ValueError(f"지원하지 않는 인증 방식: {auth_raw}")
        auth = "nopass" if auth_raw == "NOPASS" else auth_raw
        parts = [f"WIFI:T:{auth}", f"S:{_escape_wifi(ssid)}"]
        if params.get("password"):
            parts.append(f"P:{_escape_wifi(str(params['password']))}")
        if params.get("hidden"):
            parts.append("H:true")
        if params.get("eap_identity"):
            parts.append(f"I:{_escape_wifi(str(params['eap_identity']))}")
        return ";".join(parts) + ";;"
    if kind == "vcard":
        fn = str(params.get("fn") or params.get("name") or "")
        if not fn:
            raise ValueError("fn(이름) 파라미터가 필요합니다")
        lines = ["BEGIN:VCARD", "VERSION:3.0"]
        if params.get("n"):
            lines.append("N:" + _vcard_escape(str(params["n"])))
        lines.append("FN:" + _vcard_escape(fn))
        for key, prop in (("org", "ORG"), ("title", "TITLE"), ("tel", "TEL"), ("email", "EMAIL"), ("url", "URL")):
            if params.get(key):
                lines.append(f"{prop}:" + _vcard_escape(str(params[key])))
        lines.append("END:VCARD")
        return "\r\n".join(lines)
    if kind in ("email", "mailto"):
        to = str(params.get("to", "")).strip()
        if not to or "@" not in to:
            raise ValueError("to(이메일 주소) 파라미터가 필요합니다")
        query = []
        for key, name in (("subject", "subject"), ("body", "body")):
            if params.get(key):
                query.append(f"{name}={quote(str(params[key]))}")
        return "mailto:" + to + ("?" + "&".join(query) if query else "")
    if kind == "tel":
        number = str(params.get("number", "")).strip()
        if not re.fullmatch(r"\+?[\d()\-.\s]{5,20}", number):
            raise ValueError("number(전화번호) 파라미터가 필요합니다")
        return "tel:" + number
    if kind == "sms":
        number = str(params.get("number", "")).strip()
        if not re.fullmatch(r"\+?[\d\-.\s]{5,20}", number):
            raise ValueError("number(전화번호) 파라미터가 필요합니다")
        body = str(params.get("body", ""))
        return f"SMSTO:{number}:{body}"
    if kind == "geo":
        try:
            lat = float(params["lat"])
            lon = float(params["lon"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("lat·lon 이 필요합니다")
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("위도·경도 범위가 아닙니다")
        return f"geo:{lat:.6f},{lon:.6f}"
    raise ValueError(f"알 수 없는 종류: {kind!r} (url·text·wifi·vcard·email·tel·sms·geo)")


# ---------------------------------------------------------------- analyser

def _script_of(ch: str) -> str | None:
    if not ch.isalpha():
        return None
    name = unicodedata.name(ch, "")
    for script in ("HANGUL", "HIRAGANA", "KATAKANA", "CYRILLIC", "GREEK", "ARABIC"):
        if script in name:
            return "HANGUL" if script == "HANGUL" else script
    if "LATIN" in name:
        return "LATIN"
    if "CJK" in name or "IDEOGRAPH" in name:
        return "HAN"
    return None


def _url_info(raw: str) -> tuple[dict, list[str]]:
    risks: list[str] = []
    info: dict = {}
    parts = urlsplit(raw)
    scheme = parts.scheme.lower()
    info["scheme"] = scheme
    host = parts.hostname or ""
    info["host"] = host
    if scheme == "http":
        risks.append("http")
    if not host:
        risks.append("malformed-url")
        return info, risks
    if "@" in parts.netloc:
        risks.append("userinfo")
        info["userinfo"] = True
    try:
        port = parts.port
    except ValueError:
        port = None
        risks.append("malformed-url")
    if port is not None and (scheme, port) not in (("http", 80), ("https", 443)):
        info["port"] = port
        risks.append("nonstandard-port")
    # IP literal / localhost
    is_ip = False
    try:
        ipaddress.ip_address(host.strip("[]"))
        is_ip = True
    except ValueError:
        is_ip = bool(_IPV4_RE.match(host))
    if is_ip:
        info["ip_literal"] = True
        risks.append("ip-literal")
    if host in ("localhost",) or host.endswith(".local") or host.endswith(".internal"):
        info["local_host"] = True
        risks.append("local-host")
    if "xn--" in host:
        info["punycode"] = True
        risks.append("punycode")
        try:
            decoded = host.encode("ascii").decode("idna")
            info["unicode_host"] = decoded
        except Exception:
            decoded = host
    else:
        decoded = host
    non_ascii = [ch for ch in decoded if ord(ch) > 127]
    if non_ascii:
        labels = decoded.split(".")
        core_labels = labels[:-1] if len(labels) > 1 else labels
        scripts: set[str] = set()
        mixed = False
        for label in core_labels:
            label_scripts = {s for s in (_script_of(ch) for ch in label) if s}
            if len(label_scripts) >= 2:
                mixed = True
            scripts |= label_scripts
        info["scripts"] = sorted(scripts)
        if mixed:
            risks.append("mixed-script")
        elif "LATIN" not in scripts or len(scripts) >= 1:
            risks.append("unicode-host")
    if host.lower() in SHORTENERS or host.lower().removeprefix("www.") in SHORTENERS:
        risks.append("shortener")
    if len(raw) >= 300:
        risks.append("long-url")
    query = parse_qsl(parts.query, keep_blank_values=True)
    keys = [k.lower() for k, _ in query]
    if any(k.startswith("utm_") or k in TRACKING_KEYS for k in keys):
        risks.append("tracking-params")
    info["query_keys"] = keys[:20]
    if parts.query and (_EMAIL_RE.search(parts.query) or _PHONE_RE.search(parts.query)):
        info["contact_in_query"] = True
    path = parts.path or ""
    if _EMAIL_RE.search(path) or _PHONE_RE.search(path):
        info["contact_in_path"] = True
    info["decoded_host"] = decoded
    info["url_len"] = len(raw)
    return info, risks


def _strip_secret_fields(kind: str, fields: dict) -> dict:
    """Mask secrets so a report never repeats them (presence + length only)."""
    out = dict(fields)
    for key in ("password", "otp_secret"):
        if key in out and out[key]:
            out[f"{key}_present"] = True
            out[f"{key}_length"] = len(str(out[key]))
            out.pop(key)
    return out


def analyze_payload(text: str) -> PayloadInfo:
    """Classify a decoded payload and list what it exposes / hides."""
    raw = text
    byte_len = len(raw.encode("utf-8", "replace"))
    info = PayloadInfo(raw=raw, kind="text", byte_len=byte_len, char_len=len(raw))
    info.control_chars = any((ord(ch) < 0x20 and ch not in "\r\n\t") or ord(ch) == 0x7F for ch in raw)
    upper = raw.upper()
    if raw.lower().startswith(("http://", "https://")):
        info.kind = "url"
        url_facts, risks = _url_info(raw)
        info.url_facts = url_facts
        info.url_risks = risks
        info.scheme = url_facts.get("scheme")
        info.host = url_facts.get("host")
        info.fields = {"host": info.host, "scheme": info.scheme}
        if "userinfo" in risks:
            info.exposures.append("url-credentials")
        if url_facts.get("contact_in_query") or url_facts.get("contact_in_path"):
            info.exposures.append("contact-in-url")
    elif upper.startswith("WIFI:"):
        info.kind = "wifi"
        pairs = _split_wifi(raw[5:])
        fields = {k: _unescape_wifi(v) for k, v in pairs}
        auth = fields.get("T", "nopass").upper()
        ssid = fields.get("S", "")
        password = fields.get("P", "")
        info.fields = _strip_secret_fields("wifi", {"auth": auth, "ssid": ssid, "password": password,
                                                    "hidden": fields.get("H", "false").lower() == "true"})
        if auth == "NOPASS" or not password:
            info.exposures.append("wifi-open")
        else:
            info.exposures.append("wifi-password")
            if auth == "WEP":
                info.exposures.append("wifi-wep")
        if auth == "WPA2-EAP":
            info.exposures.append("wifi-enterprise")
        info.notes.append("WIFI 페이로드 — 비밀번호는 보고서에 싣지 않습니다")
    elif upper.startswith("BEGIN:VCARD"):
        info.kind = "vcard"
        fields: dict = {"tel": 0, "email": 0, "org": False, "url": False, "adr": 0, "fn": None}
        for line in raw.splitlines():
            key, _, value = line.partition(":")
            key = key.split(";")[0].upper()
            value = value.strip()
            if key == "FN":
                fields["fn"] = value
            elif key == "TEL":
                fields["tel"] += 1
            elif key == "EMAIL":
                fields["email"] += 1
            elif key == "ORG":
                fields["org"] = bool(value)
            elif key == "URL":
                fields["url"] = bool(value)
            elif key == "ADR":
                fields["adr"] += 1
        info.fields = fields
        if fields["tel"] or fields["email"] or fields["adr"]:
            info.exposures.append("personal-contact")
        info.notes.append("vCard — 이름·연락처는 보고서에 일부만 표시")
    elif raw.lower().startswith("mailto:"):
        info.kind = "mailto"
        address = raw[7:].split("?", 1)[0]
        info.fields = {"address": address}
        info.exposures.append("email-address")
    elif raw.lower().startswith("tel:"):
        info.kind = "tel"
        info.fields = {"number": raw[4:]}
        info.exposures.append("phone-number")
    elif raw.lower().startswith(("smsto:", "sms:")):
        info.kind = "sms"
        body = raw.split(":", 2)[2] if raw.count(":") >= 2 else ""
        info.fields = {"number": raw.split(":", 2)[1] if raw.count(":") >= 2 else "",
                       "body_length": len(body)}
        info.exposures.append("phone-number")
    elif raw.lower().startswith("geo:"):
        info.kind = "geo"
        info.fields = {"coords": raw[4:].split("?", 1)[0]}
        info.exposures.append("geo-position")
    elif raw.lower().startswith("otpauth://"):
        info.kind = "otpauth"
        info.fields = {"type": raw.lower().split("://", 1)[1].split("/", 1)[0]}
        info.exposures.append("otp-secret")
    else:
        info.kind = "text"
        if _EMAIL_RE.search(raw):
            info.exposures.append("email-address")
        if _PHONE_RE.search(raw):
            info.exposures.append("phone-number")
    return info
