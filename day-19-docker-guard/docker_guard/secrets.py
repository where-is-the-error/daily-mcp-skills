"""비밀처럼 보이는 것 — 모양만 본다. 값은 들고 다니지 않는다.

세는 것: 알려진 접두사(AKIA·ghp_·sk-…), 개인키 블록, URL 안의 자격 증명,
이름이 비밀스러운 환경변수/ARG 의 '비어 있지 않은' 값, 그리고 길고 무작위해 보이는 문자열.

세지 않는 것: 값이 진짜 유효한지, 만료됐는지, 남의 것인지. 모양이 맞으면 '비밀일 수 있다'고 말한다.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .model import SecretHit

SECRET_NAME_RE = re.compile(
    r"(?i)(^|_)(pass(word|wd)?|secret|token|api[_-]?key|apikey|access[_-]?key|"
    r"private[_-]?key|credential|auth|bearer|session[_-]?key|signing[_-]?key|"
    r"client[_-]?secret|salt|dsn|database[_-]?url|conn(ection)?[_-]?string)s?($|_)"
)

PLACEHOLDERS = {
    "", "changeme", "change-me", "password", "passwd", "secret", "token", "example",
    "your_password", "your-password", "yourpassword", "placeholder", "dummy", "test",
    "xxxx", "xxxxxx", "todo", "none", "null", "nil", "false", "true", "0", "1",
    "your_token_here", "your_api_key", "redacted", "***", "******",
}

KNOWN = [
    ("aws", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "AWS 액세스 키"),
    ("github", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b"), "GitHub 토큰"),
    ("github", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"), "GitHub 토큰"),
    ("gitlab", re.compile(r"\bglpat-[A-Za-z0-9_-]{16,}\b"), "GitLab 토큰"),
    ("slack", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"), "Slack 토큰"),
    ("stripe", re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}\b"), "Stripe 키"),
    ("openai", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}\b"), "OpenAI 키"),
    ("google", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"), "Google API 키"),
    ("npm", re.compile(r"\bnpm_[A-Za-z0-9]{30,}\b"), "npm 토큰"),
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----"), "개인키 블록"),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"), "JWT"),
    ("telegram", re.compile(r"\b\d{8,10}:AA[A-Za-z0-9_-]{30,}\b"), "Telegram 봇 토큰"),
    ("discord", re.compile(r"https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\d+/[A-Za-z0-9_-]+"),
     "Discord 웹훅"),
]

URL_CRED_RE = re.compile(
    r"\b[a-zA-Z][a-zA-Z0-9+.-]*://[^\s:/@\"']+:([^\s@/\"']+)@[^\s\"']+"
)
ASSIGN_RE = re.compile(
    r"""(?im)^[\s{"',]*(?:export\s+|ENV\s+|ARG\s+)?([A-Za-z_][A-Za-z0-9_.-]*)["']?\s*[=:]\s*"""
    r"""("([^"]*)"|'([^']*)'|([^\s#;,}]+))"""
)
TOKEN_RE = re.compile(r"[A-Za-z0-9_+/=.-]{20,}")
HEX_RE = re.compile(r"^[0-9a-fA-F]+$")


def entropy(text: str) -> float:
    if not text:
        return 0.0
    counts: dict[str, int] = {}
    for char in text:
        counts[char] = counts.get(char, 0) + 1
    total = len(text)
    return -sum((n / total) * math.log2(n / total) for n in counts.values())


def is_placeholder(value: str) -> bool:
    text = value.strip().strip("\"'")
    if text.lower() in PLACEHOLDERS:
        return True
    if re.match(r"^\$[({]", text) or re.match(r"^\$[A-Za-z_]", text):   # $(cmd) · ${VAR} · $VAR
        return True
    if text.startswith("<") and text.endswith(">"):                  # <your-key>
        return True
    if re.fullmatch(r"%[a-z_]+%|__[A-Z_]+__", text):                 # %s · __TOKEN__
        return True
    if re.fullmatch(r"[xX*.·-]{3,}", text):
        return True
    if re.match(r"(?i)^(your|my|some|sample|example|test|fake|dummy)[-_ ]", text):
        return True
    if "$" in text and len(text) < 40 and re.search(r"\$\{?[A-Za-z_]", text):
        return True
    return False


def _redacted(kind: str, value: str) -> str:
    prefix = ""
    for name, regex, _ in KNOWN:
        match = regex.search(value)
        if match:
            prefix = match.group(0)[:4]
            break
    return f"{prefix}…({len(value)}자)"


def scan_text(text: str, where: str = "") -> list[SecretHit]:
    hits: list[SecretHit] = []
    covered: set[int] = set()
    for number, line in enumerate(text.splitlines(), start=1):
        for kind, regex, label in KNOWN:
            for match in regex.finditer(line):
                start = match.start()
                if start in covered:
                    continue
                covered.add(start)
                hits.append(SecretHit(kind=kind, name=label, line=number, where=where,
                                      value_len=len(match.group(0)),
                                      entropy=round(entropy(match.group(0)), 2),
                                      redacted=_redacted(kind, match.group(0))))
        for match in URL_CRED_RE.finditer(line):
            if match.start() in covered:
                continue
            covered.add(match.start())
            hits.append(SecretHit(kind="url", name="URL 안의 비밀번호", line=number, where=where,
                                  value_len=len(match.group(1)),
                                  entropy=round(entropy(match.group(1)), 2),
                                  redacted=f"…({len(match.group(1))}자)"))
        match = ASSIGN_RE.match(line)
        if match:
            name = match.group(1)
            value = match.group(3) or match.group(4) or match.group(5) or ""
            if SECRET_NAME_RE.search(name) and not is_placeholder(value) and len(value) >= 6:
                if not any(hit.line == number and hit.kind != "entropy" for hit in hits):
                    hits.append(SecretHit(kind="env", name=name, line=number, where=where,
                                          value_len=len(value),
                                          entropy=round(entropy(value), 2),
                                          redacted=_redacted("env", value)))
                    covered.update(range(match.start(), match.end()))
        for match in TOKEN_RE.finditer(line):
            token = match.group(0)
            if match.start() in covered or len(token) < 24:
                continue
            if any(char in token for char in "/@%:,;=[]()<>"):
                continue      # 경로·URL 조각은 비밀로 부르지 않는다
            if HEX_RE.match(token) and len(token) in {32, 40, 64}:
                continue      # 해시·커밋 SHA 는 비밀로 부르지 않는다
            if not (re.search(r"[a-z]", token) and re.search(r"[A-Z]", token)
                    and re.search(r"[0-9]", token)):
                continue
            if is_placeholder(token):
                continue
            if entropy(token) < 4.2:
                continue
            before = line[: match.start()]
            if not (SECRET_NAME_RE.search(before[-48:])
                    or re.search(r"(?i)(api[-_]?key|bearer|basic|token|secret|password|credential)"
                                 r"\s*[:=]?\s*[\"']?$", before)):
                continue      # 비밀이라는 문맥이 없으면 잡지 않는다
            covered.add(match.start())
            hits.append(SecretHit(kind="entropy", name="무작위로 보이는 문자열", line=number,
                                  where=where, value_len=len(token),
                                  entropy=round(entropy(token), 2),
                                  redacted=_redacted("entropy", token)))
    return hits


def scan_value(name: str, value: str, where: str, line: int = 0) -> SecretHit | None:
    """ENV/ARG 이름과 값 한 쌍 — 이름이 비밀스럽고 값이 비어 있지 않으면 잡는다."""
    if not SECRET_NAME_RE.search(name):
        return None
    if is_placeholder(value) or len(value.strip()) < 6:
        return None
    return SecretHit(kind="env", name=name, line=line, where=where,
                     value_len=len(value), entropy=round(entropy(value), 2),
                     redacted=_redacted("env", value))


def looks_secret_name(name: str) -> bool:
    return bool(SECRET_NAME_RE.search(name))
