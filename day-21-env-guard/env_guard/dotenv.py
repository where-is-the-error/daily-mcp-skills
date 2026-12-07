"""dotenv(.env·.env.example) 읽기.

값의 의미는 해석하지 않고 '쓴 그대로' 담는다. 대신 구현체마다 달라지는 자리를
flag 로 남겨 규칙이 판정하게 한다. (python-dotenv / Docker --env-file / Node dotenv 는
같은 파일을 서로 다르게 읽는다 — 그 차이가 이 도구가 재는 것이다.)
"""

from __future__ import annotations

import re
from pathlib import Path

from .model import Entry, Layer, EXAMPLE, LOCAL

KEY_RE = re.compile(r"^(?P<export>export\s+)?(?P<key>[^=\s]+)(?P<space>\s*)=(?P<rest>.*)$")
EXPANSION_RE = re.compile(r"\$(?:\{(?P<braced>[A-Za-z_][A-Za-z0-9_]*)\}|(?P<bare>[A-Za-z_][A-Za-z0-9_]*))")


def classify_name(path: Path) -> str:
    """이 파일이 '문서용 견본'인지 '실제 값'인지."""
    name = path.name.lower()
    if any(tag in name for tag in (".example", ".sample", ".template", ".tmpl", ".dist", ".defaults")):
        return EXAMPLE
    return LOCAL


def parse_dotenv(text: str, path: str = ".env", kind: str | None = None, name: str | None = None) -> Layer:
    kind = kind or (EXAMPLE if any(t in Path(path).name.lower() for t in (".example", ".sample", ".template", ".dist")) else LOCAL)
    layer = Layer(name=name or path, kind=kind, path=path)
    if text.startswith("\ufeff"):
        layer.meta["bom"] = True
        text = text[1:]
    if "\r\n" in text:
        layer.meta["crlf"] = True
    if text and not text.endswith("\n"):
        layer.meta["no_final_newline"] = True

    lines = text.splitlines()
    seen: dict[str, int] = {}
    i = 0
    while i < len(lines):
        raw = lines[i]
        lineno = i + 1
        i += 1
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue

        # 줄 끝 \ 는 다음 줄과 이어진다
        multiline = False
        while stripped.endswith("\\") and i < len(lines):
            stripped = stripped[:-1] + lines[i].strip()
            i += 1
            multiline = True

        m = KEY_RE.match(stripped)
        if not m:
            entry = Entry(key=stripped[:60], value=None, line=lineno, raw=raw)
            entry.flags.add("no-equals")
            layer.entries.append(entry)
            continue

        key = m.group("key")
        rest_raw = m.group("rest")
        rest = rest_raw.strip()
        entry = Entry(key=key, line=lineno, raw=raw)
        if m.group("export"):
            entry.flags.add("export")
        if m.group("space") or rest_raw[:1] == " ":
            entry.flags.add("space-around")
        if multiline:
            entry.flags.add("multiline")
        if key.strip("\"'") != key:
            entry.flags.add("quoted-key")
            key = key.strip("\"'")
            entry.key = key
        elif not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            entry.flags.add("invalid-key")
        if key and key != key.upper():
            entry.flags.add("lowercase")

        value, quote, inline_comment = _split_value(rest)
        if quote:
            entry.flags.add(f"{quote}-quoted")
        if inline_comment:
            entry.flags.add("inline-comment")
        if rest == "":
            entry.flags.add("empty")
        if value == "":
            entry.flags.add("empty")
        if "\\n" in value and quote == "double":
            entry.flags.add("escaped-newline")
        entry.value = value

        for em in EXPANSION_RE.finditer(value):
            ref = em.group("braced") or em.group("bare")
            layer.meta.setdefault("expansions", []).append((lineno, key, ref))

        if key in seen:
            entry.flags.add("duplicate")
            layer.meta.setdefault("duplicates", []).append((key, seen[key], lineno))
        seen.setdefault(key, lineno)
        layer.entries.append(entry)

    layer.meta["keys"] = len(layer.entries)
    return layer


def _split_value(rest: str) -> tuple[str, str, bool]:
    """(값, 따옴표 종류, 인라인 주석 여부)."""
    if not rest:
        return "", "", False
    if rest[0] in "\"'":
        q = "single" if rest[0] == "'" else "double"
        end = _closing_quote(rest, rest[0])
        if end is None:
            return rest[1:], q, False
        return rest[1:end], q, False
    # 따옴표 없음 — ' #' 뒤는 주석 (python-dotenv 는 값에서 떼고, Docker --env-file 은 값에 넣는다)
    comment_at = rest.find(" #")
    if comment_at >= 0:
        return rest[:comment_at].rstrip(), "", True
    return rest.strip(), "", False


def _closing_quote(s: str, quote: str) -> int | None:
    escaped = False
    for i in range(1, len(s)):
        ch = s[i]
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch == quote:
            return i
    return None


def read_dotenv(path: Path, root: Path | None = None) -> Layer:
    with path.open("r", encoding="utf-8", errors="replace", newline="") as fh:
        text = fh.read()
    rel = str(path.relative_to(root)) if root and path.is_relative_to(root) else str(path)
    return parse_dotenv(text, rel, classify_name(path), name=path.name)
