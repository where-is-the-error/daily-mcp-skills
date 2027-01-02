"""redis.conf 를 Redis 가 읽는 방식 그대로 읽는다 — sdssplitargs · include · 마지막 값.

Redis 7/8 의 설정 로더가 하는 일만 흉내 냅니다:
  · 줄 앞 공백 뒤 `#` 으로 시작하는 줄만 주석이다 (줄 끝 `#` 은 주석이 아니라 값이다)
  · 한 줄을 sdssplitargs 로 나눈다 — 큰따옴표(\\xHH · \\n 등 이스케이프), 작은따옴표(\\' 만)
  · include 는 그 자리에서 펼친다
  · 같은 지시어가 여러 번 나오면 마지막 값이 이긴다 (save · user · rename-command · loadmodule 등은 쌓인다)
네트워크도 Redis 도 부르지 않습니다.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .commands import load_aliases, load_deprecated

MEMORY_UNITS = {
    "": 1, "b": 1,
    "k": 1000, "kb": 1024,
    "m": 1000 ** 2, "mb": 1024 ** 2,
    "g": 1000 ** 3, "gb": 1024 ** 3,
    "t": 1000 ** 4, "tb": 1024 ** 4,
}

# 한 줄에 한 번만 의미가 있는 지시어와, 여러 번 쌓이는 지시어
MULTI_DIRECTIVES = {"save", "user", "rename-command", "loadmodule", "client-output-buffer-limit"}
NOT_PARAMS = {"include", "user", "loadmodule", "rename-command"}

# 이 도구가 값을 모델링하는 지시어 — 종류(검증 방식)
SPEC_BOOL = "bool"
SPEC_INT = "int"
SPEC_PORT = "port"
SPEC_MEMORY = "memory"
SPEC_ENUM = "enum"
SPEC_STRING = "string"
SPEC_OCTAL = "octal"
SPEC_SPECIAL = "special"

# (종류, 최소 인자, 최대 인자, 추가 정보)
SPECS: dict[str, tuple[str, int, int, object]] = {
    # 네트워크
    "bind": (SPEC_SPECIAL, 1, 99, None),
    "port": (SPEC_PORT, 1, 1, None),
    "tls-port": (SPEC_PORT, 1, 1, None),
    "unixsocket": (SPEC_STRING, 1, 1, None),
    "unixsocketperm": (SPEC_OCTAL, 1, 1, None),
    "protected-mode": (SPEC_BOOL, 1, 1, None),
    "timeout": (SPEC_INT, 1, 1, (0, None)),
    "tcp-keepalive": (SPEC_INT, 1, 1, (0, None)),
    "maxclients": (SPEC_INT, 1, 1, (1, None)),
    # 인증
    "requirepass": (SPEC_STRING, 1, 1, None),
    "masterauth": (SPEC_STRING, 0, 1, None),
    "masteruser": (SPEC_STRING, 0, 1, None),
    "aclfile": (SPEC_STRING, 1, 1, None),
    "acl-pubsub-default": (SPEC_ENUM, 1, 1, ("allchannels", "resetchannels")),
    # 위험 명령 · 설정
    "enable-debug-command": (SPEC_ENUM, 1, 1, ("no", "yes", "local")),
    "enable-module-command": (SPEC_ENUM, 1, 1, ("no", "yes", "local")),
    "enable-protected-configs": (SPEC_ENUM, 1, 1, ("no", "yes", "local")),
    "lua-time-limit": (SPEC_INT, 1, 1, (0, None)),
    "proto-max-bulk-len": (SPEC_MEMORY, 1, 1, None),
    "maxmemory": (SPEC_MEMORY, 1, 1, None),
    "maxmemory-policy": (SPEC_ENUM, 1, 1, (
        "noeviction", "volatile-lru", "volatile-lfu", "volatile-random", "volatile-ttl",
        "allkeys-lru", "allkeys-lfu", "allkeys-random")),
    "dir": (SPEC_STRING, 1, 1, None),
    "loadmodule": (SPEC_SPECIAL, 1, 99, None),
    "rename-command": (SPEC_SPECIAL, 2, 2, None),
    # 영속화
    "save": (SPEC_SPECIAL, 0, 2, None),
    "appendonly": (SPEC_BOOL, 1, 1, None),
    "appendfsync": (SPEC_ENUM, 1, 1, ("always", "everysec", "no")),
    "appendfilename": (SPEC_STRING, 1, 1, None),
    "appenddirname": (SPEC_STRING, 1, 1, None),
    "dbfilename": (SPEC_STRING, 1, 1, None),
    "stop-writes-on-bgsave-error": (SPEC_BOOL, 1, 1, None),
    "rdbchecksum": (SPEC_BOOL, 1, 1, None),
    "rdbcompression": (SPEC_BOOL, 1, 1, None),
    "sanitize-dump-payload": (SPEC_ENUM, 1, 1, ("no", "yes", "clients")),
    "aof-use-rdb-preamble": (SPEC_BOOL, 1, 1, None),
    "aof-load-truncated": (SPEC_BOOL, 1, 1, None),
    "auto-aof-rewrite-percentage": (SPEC_INT, 1, 1, (0, None)),
    "auto-aof-rewrite-min-size": (SPEC_MEMORY, 1, 1, None),
    "replica-ignore-disk-write-errors": (SPEC_BOOL, 1, 1, None),
    # 복제
    "replicaof": (SPEC_SPECIAL, 2, 2, None),
    "replica-read-only": (SPEC_BOOL, 1, 1, None),
    "replica-priority": (SPEC_INT, 1, 1, (0, None)),
    "replica-serve-stale-data": (SPEC_BOOL, 1, 1, None),
    # TLS
    "tls-cert-file": (SPEC_STRING, 1, 1, None),
    "tls-key-file": (SPEC_STRING, 1, 1, None),
    "tls-ca-cert-file": (SPEC_STRING, 1, 1, None),
    "tls-ca-cert-dir": (SPEC_STRING, 1, 1, None),
    "tls-auth-clients": (SPEC_ENUM, 1, 1, ("yes", "no", "optional")),
    "tls-protocols": (SPEC_STRING, 1, 1, None),
    "tls-ciphers": (SPEC_STRING, 1, 1, None),
    "tls-ciphersuites": (SPEC_STRING, 1, 1, None),
    "tls-prefer-server-ciphers": (SPEC_BOOL, 1, 1, None),
    # 클러스터
    "cluster-enabled": (SPEC_BOOL, 1, 1, None),
    "cluster-node-timeout": (SPEC_INT, 1, 1, (1, None)),
    "cluster-require-full-coverage": (SPEC_BOOL, 1, 1, None),
    "cluster-allow-reads-when-down": (SPEC_BOOL, 1, 1, None),
    # 운영
    "daemonize": (SPEC_BOOL, 1, 1, None),
    "pidfile": (SPEC_STRING, 1, 1, None),
    "logfile": (SPEC_STRING, 1, 1, None),
    "loglevel": (SPEC_ENUM, 1, 1, ("debug", "verbose", "notice", "warning", "nothing")),
    "syslog-enabled": (SPEC_BOOL, 1, 1, None),
    "slowlog-log-slower-than": (SPEC_INT, 1, 1, (None, None)),
    "slowlog-max-len": (SPEC_INT, 1, 1, (0, None)),
    "latency-monitor-threshold": (SPEC_INT, 1, 1, (0, None)),
    "databases": (SPEC_INT, 1, 1, (1, None)),
}

BOOL_TRUE = {"yes"}
BOOL_FALSE = {"no"}

MEMORY_RE = re.compile(r"^(\d+(?:\.\d+)?)?([a-zA-Z]*)$")


@dataclass
class Directive:
    name: str
    raw_name: str
    args: list[str]
    line: int
    file: str
    raw: str


@dataclass
class ParseIssue:
    rule: str
    file: str
    line: int
    subject: str = ""
    detail: str = ""


@dataclass
class ConfDoc:
    name: str
    path: str | None
    directives: list[Directive] = field(default_factory=list)
    issues: list[ParseIssue] = field(default_factory=list)
    comments: list[tuple[str, int, str]] = field(default_factory=list)
    includes: list[dict] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    binary: bool = False
    empty: bool = False
    raw: str = ""  # 첫 파일 원문 (고치기용)
    raw_lines: list[str] = field(default_factory=list)

    def last(self, name: str) -> Directive | None:
        result = None
        for d in self.directives:
            if d.name == name:
                result = d
        return result

    def all(self, name: str) -> list[Directive]:
        return [d for d in self.directives if d.name == name]

    def first(self, name: str) -> Directive | None:
        for d in self.directives:
            if d.name == name:
                return d
        return None


def split_args(line: str) -> list[str] | None:
    """Redis sdssplitargs 그대로. 따옴표가 안 닫히면 None."""
    args: list[str] = []
    i = 0
    n = len(line)
    while True:
        while i < n and line[i] in " \t\n\r\v\f":
            i += 1
        if i >= n:
            return args
        inq = insq = False
        current: list[str] = []
        done = False
        while not done:
            c = line[i] if i < n else "\0"
            if inq:
                if c == "\\" and i + 1 < n and line[i + 1] == "x" and i + 3 < n \
                        and _is_hex(line[i + 2]) and _is_hex(line[i + 3]):
                    current.append(chr(int(line[i + 2:i + 4], 16)))
                    i += 3
                elif c == "\\" and i + 1 < n:
                    i += 1
                    e = line[i]
                    current.append({"n": "\n", "r": "\r", "t": "\t", "b": "\b", "a": "\a"}.get(e, e))
                elif c == '"':
                    if i + 1 < n and line[i + 1] not in " \t\n\r\v\f":
                        return None
                    done = True
                elif c == "\0":
                    return None
                else:
                    current.append(c)
            elif insq:
                if c == "\\" and i + 1 < n and line[i + 1] == "'":
                    i += 1
                    current.append("'")
                elif c == "'":
                    if i + 1 < n and line[i + 1] not in " \t\n\r\v\f":
                        return None
                    done = True
                elif c == "\0":
                    return None
                else:
                    current.append(c)
            else:
                if c in " \t\n\r\v\f\0":
                    done = True
                elif c == '"':
                    inq = True
                elif c == "'":
                    insq = True
                else:
                    current.append(c)
            if done:
                break
            i += 1
        args.append("".join(current))
        if i < n:
            i += 1


def _is_hex(ch: str) -> bool:
    return ch in "0123456789abcdefABCDEF"


def parse_memory(text: str) -> int | None:
    m = MEMORY_RE.match(text.strip())
    if not m:
        return None
    number, unit = m.group(1), m.group(2).lower()
    if number is None:
        return None
    if unit not in MEMORY_UNITS:
        return None
    if "." in number:
        value = float(number) * MEMORY_UNITS[unit]
        return int(value) if value == int(value) else None
    return int(number) * MEMORY_UNITS[unit]


def parse_bool(text: str) -> bool | None:
    t = text.strip().lower()
    if t in BOOL_TRUE:
        return True
    if t in BOOL_FALSE:
        return False
    return None


def parse_octal(text: str) -> int | None:
    try:
        value = int(text.strip(), 8)
    except ValueError:
        return None
    if value < 0 or value > 0o777:
        return None
    return value


def parse_int(text: str) -> int | None:
    try:
        return int(text.strip())
    except (ValueError, AttributeError):
        return None


def looks_like_inline_comment(d: Directive) -> bool:
    """줄 끝 `#` 은 Redis 에서 주석이 아니다 — 값의 일부로 읽힌다."""
    for arg in d.args[1:]:
        if arg == "#":
            return True
        if arg.startswith("#"):
            if d.name == "user" and _is_hash(arg):
                continue
            return True
    return False


def _is_hash(token: str) -> bool:
    return len(token) == 65 and token[0] in "#!" and all(c in "0123456789abcdef" for c in token[1:])


def _check_directive(d: Directive, db, speculative: bool = True) -> list[ParseIssue]:
    """값 검증 — Redis 가 설정 파일을 읽다 FATAL 로 거부하는 것들."""
    issues: list[ParseIssue] = []
    name = d.name
    deprecated = load_deprecated()
    if name in deprecated:
        issues.append(ParseIssue("file-deprecated-directive", d.file, d.line, name,
                                 f"'{d.raw_name}' 은 Redis 8 이 읽어 주지만 아무 일도 하지 않는 옛 지시어다"))
        return issues
    if name not in NOT_PARAMS and db is not None and db.params and not db.know_param(name):
        issues.append(ParseIssue("file-unknown-directive", d.file, d.line, name,
                                 f"Redis 에 없는 지시어 '{d.raw_name}'"))
        return issues
    spec = SPECS.get(name)
    if spec is None:
        return issues  # 아는 지시어지만 이 도구가 값을 검증하지는 않음
    kind, lo, hi, extra = spec
    n = len(d.args) - 1
    if name != "save" and (n < lo or n > hi):
        issues.append(ParseIssue("file-wrong-arity", d.file, d.line, name,
                                 f"'{d.raw_name}' 인자 {n}개 (기대 {lo}~{hi}개)"))
        return issues
    args = d.args[1:]
    if kind == SPEC_BOOL:
        if parse_bool(args[0]) is None:
            issues.append(ParseIssue("file-bad-bool", d.file, d.line, args[0],
                                     f"{name} 은 yes/no 만 받는다 — '{args[0]}'"))
    elif kind == SPEC_INT:
        val = parse_int(args[0])
        low, high = extra
        if val is None:
            issues.append(ParseIssue("file-bad-number", d.file, d.line, args[0],
                                     f"{name} 은 정수만 받는다 — '{args[0]}'"))
        elif (low is not None and val < low) or (high is not None and val > high):
            issues.append(ParseIssue("file-bad-number", d.file, d.line, args[0],
                                     f"{name} 허용 범위 밖 — {val}"))
    elif kind == SPEC_PORT:
        val = parse_int(args[0])
        if val is None or val < 0 or val > 65535:
            issues.append(ParseIssue("file-bad-number", d.file, d.line, args[0],
                                     f"{name} 은 0~65535 포트만 받는다 — '{args[0]}'"))
    elif kind == SPEC_OCTAL:
        if parse_octal(args[0]) is None:
            issues.append(ParseIssue("file-bad-number", d.file, d.line, args[0],
                                     f"{name} 은 8진수 권한(0~777)만 받는다 — '{args[0]}'"))
    elif kind == SPEC_MEMORY:
        if parse_memory(args[0]) is None:
            issues.append(ParseIssue("file-bad-memory", d.file, d.line, args[0],
                                     f"{name} 은 메모리 값이어야 한다 — '{args[0]}'"))
    elif kind == SPEC_ENUM:
        if args[0].lower() not in extra:
            issues.append(ParseIssue("file-bad-enum", d.file, d.line, args[0],
                                     f"{name} 은 {' · '.join(extra)} 중 하나여야 한다 — '{args[0]}'"))
    elif kind == SPEC_SPECIAL:
        if name == "save":
            if n == 1 and args[0] == "":
                pass
            elif n == 2:
                sec, changes = parse_int(args[0]), parse_int(args[1])
                if sec is None or changes is None or sec <= 0 or changes <= 0:
                    issues.append(ParseIssue("file-save-invalid", d.file, d.line, " ".join(args),
                                             f"save '{' '.join(args)}' — Redis 는 'Invalid save parameters' 로 거부한다"))
            else:
                issues.append(ParseIssue("file-save-invalid", d.file, d.line, " ".join(args),
                                         f"save 인자 {n}개 — Redis 는 '' 또는 '초 변경' 두 개만 받는다"))
        elif name == "rename-command":
            if db is not None and db.commands and not db.has(args[0]):
                issues.append(ParseIssue("file-rename-unknown", d.file, d.line, args[0],
                                         f"rename-command 원본 '{args[0]}' 은 Redis 에 없는 명령이다"))
            elif db is not None and db.commands and args[1] and db.has(args[1]):
                issues.append(ParseIssue("file-rename-collision", d.file, d.line, args[1],
                                         f"rename-command 대상 '{args[1]}' 은 이미 있는 명령이다"))
        elif name == "replicaof":
            if args[0].lower() != "no":
                port = parse_int(args[1])
                if port is None or port < 0 or port > 65535:
                    issues.append(ParseIssue("repl-replicaof-bad-port", d.file, d.line, args[1],
                                             f"replicaof 포트가 아니다 — '{args[1]}'"))
        elif name == "bind":
            for arg in args:
                if arg == "":
                    issues.append(ParseIssue("file-wrong-arity", d.file, d.line, "bind",
                                             "bind 에 빈 주소가 있다"))
                    break
        elif name == "loadmodule":
            if not args[0]:
                issues.append(ParseIssue("file-wrong-arity", d.file, d.line, "loadmodule",
                                         "loadmodule 에 빈 경로가 있다"))
    if name in ("dbfilename", "appendfilename") and "/" in args[0]:
        issues.append(ParseIssue("file-bad-filename", d.file, d.line, args[0],
                                 f"{name} 은 경로가 아니라 파일 이름만 받는다 — '{args[0]}'"))
    if name == "aclfile" and args[0] == "":
        issues.append(ParseIssue("file-wrong-arity", d.file, d.line, "aclfile",
                                 "aclfile 경로가 비어 있다"))
    return issues


def parse_config_text(text: str, name: str = "redis.conf", base_dir: str | None = None,
                      db=None, _loader=None, _seen: frozenset[str] = frozenset(),
                      _display: str | None = None) -> ConfDoc:
    """텍스트 한 벌을 읽는다. include 가 있으면 `_loader(path) -> (text, display)` 로 펼친다."""
    doc = ConfDoc(name=name, path=None)
    if _display is None:
        doc.files.append(name)
    raw_bytes = text.encode("utf-8", errors="surrogatepass")
    if "\x00" in text or _has_control(text):
        doc.binary = True
        doc.issues.append(ParseIssue("file-binary", name, 0, name, "NUL·제어문자 — Redis 는 텍스트 설정으로 읽지 못한다"))
    doc.raw = text
    doc.raw_lines = text.splitlines()
    lines = text.splitlines()
    if not any(l.strip() and not l.lstrip().startswith("#") for l in lines):
        doc.empty = True
        doc.issues.append(ParseIssue("file-empty", name, 0, name, "지시어가 하나도 없다"))
    for lineno, line in enumerate(lines, start=1):
        stripped = line.lstrip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            doc.comments.append((name, lineno, line))
            continue
        args = split_args(line)
        if args is None:
            doc.issues.append(ParseIssue("file-unbalanced-quote", name, lineno, line.strip()[:60],
                                         "따옴표가 닫히지 않았다 — Redis 는 'Unbalanced quotes' 로 거부한다"))
            continue
        if not args:
            continue
        raw_name = args[0]
        low = raw_name.lower()
        if low == "include":
            target = args[1] if len(args) > 1 else ""
            resolved = None
            text_in = None
            if _loader is not None:
                resolved, text_in, display = _loader(target, base_dir, _display or name)
            if resolved is None or text_in is None:
                doc.includes.append({"arg": target, "resolved": None, "line": lineno, "file": name})
                continue
            if resolved in _seen:
                doc.issues.append(ParseIssue("file-include-cycle", name, lineno, target,
                                             f"include 순환 — '{target}'"))
                continue
            doc.includes.append({"arg": target, "resolved": resolved, "line": lineno, "file": name})
            sub = parse_config_text(text_in, name=display, base_dir=os.path.dirname(resolved),
                                    db=db, _loader=_loader, _seen=_seen | {resolved}, _display=display)
            doc.directives.extend(sub.directives)
            doc.issues.extend(sub.issues)
            doc.comments.extend(sub.comments)
            doc.includes.extend(sub.includes)
            doc.files.extend(f for f in sub.files if f not in doc.files)
            continue
        aliases = load_aliases()
        canon = aliases.get(low, low)
        d = Directive(name=canon, raw_name=raw_name, args=args, line=lineno, file=name, raw=line)
        doc.directives.append(d)
        doc.issues.extend(_check_directive(d, db))
        if looks_like_inline_comment(d):
            doc.issues.append(ParseIssue("file-inline-comment", name, lineno, d.name,
                                         f"줄 끝 '#' 은 주석이 아니라 값으로 읽힌다 — '{line.strip()[:70]}'"))
    return doc


def _has_control(text: str) -> bool:
    return any(ord(ch) < 32 and ch not in "\n\r\t" for ch in text)


def parse_config_file(path: str | Path, db=None) -> ConfDoc:
    p = Path(path).expanduser().resolve()
    base = p.parent

    def loader(target: str, cur_dir: str | None, display: str):
        cands = []
        t = Path(target).expanduser()
        if t.is_absolute():
            cands.append(t)
        else:
            if cur_dir:
                cands.append(Path(cur_dir) / t)
            cands.append(base / t)
        for cand in cands:
            if cand.is_file():
                resolved = str(cand.resolve())
                try:
                    text = _read_text(cand)
                except OSError:
                    return None, None, None
                disp = os.path.relpath(resolved, base) if _is_under(resolved, base) else target
                return resolved, text, disp
        return None, None, None

    text = _read_text(p)
    doc = parse_config_text(text, name=p.name, base_dir=str(base), db=db, _loader=loader,
                            _seen={str(p)})
    doc.path = str(p)
    return doc


def parse_config_with_includes(text: str, name: str, files: dict[str, str], db=None) -> ConfDoc:
    """텍스트 안 include 를 메모리 사전(files)에서 펼친다 — 테스트·MCP 텍스트 입력용."""
    def loader(target: str, cur_dir: str | None, display: str):
        key = target.lstrip("./") if not target.startswith("/") else target
        if key in files:
            return key, files[key], key
        base = os.path.basename(target)
        if base in files:
            return base, files[base], base
        return None, None, None

    return parse_config_text(text, name=name, base_dir=None, db=db, _loader=loader, _seen=set())


def _read_text(path: Path) -> str:
    data = path.read_bytes()
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def _is_under(path: str, base: Path) -> bool:
    try:
        Path(path).resolve().relative_to(base)
        return True
    except ValueError:
        return False


# --------------------------------------------------------------------------- 유효 설정


def effective_config(doc: ConfDoc, db=None) -> dict[str, str]:
    """지시어를 Redis 처럼 접어서 지시어 이름 → 정규화 값."""
    eff: dict[str, str] = {}
    save_pairs: list[tuple[str, str]] | None = None  # None = 아직 안 나옴
    defaults = db.params if db is not None else {}
    for name in SPECS:
        if name in ("save", "loadmodule", "rename-command", "user", "bind"):
            continue
        if name in defaults:
            eff[name] = _normalize_default(name, defaults[name])
    bind_seen = False
    for d in doc.directives:
        name = d.name
        if name == "save":
            if len(d.args) == 2 and d.args[1] == "":
                save_pairs = []
            elif len(d.args) == 3:
                if save_pairs is None:
                    save_pairs = []
                save_pairs.append((d.args[1], d.args[2]))
            continue
        if name == "bind":
            eff[name] = " ".join(d.args[1:])
            bind_seen = True
            continue
        if name in ("user", "rename-command", "loadmodule"):
            continue
        if name in SPECS:
            eff[name] = normalize_value(name, d.args[1:])
        else:
            eff[name] = " ".join(d.args[1:])
    if save_pairs is not None:
        eff["save"] = " ".join(f"{a} {b}" for a, b in save_pairs)
    elif "save" in defaults:
        eff["save"] = _normalize_default("save", defaults["save"])
    if not bind_seen:
        eff["bind"] = _normalize_default("bind", defaults.get("bind", "* -::*"))
    eff["__bind_explicit__"] = "1" if bind_seen else "0"
    if eff.get("cluster-enabled") == "yes":
        eff["databases"] = "1"  # Redis 는 클러스터 모드에서 databases 를 1 로만 둔다
    return eff


def _normalize_default(name: str, value: str) -> str:
    if value == "":
        return ""
    spec = SPECS.get(name)
    if spec is None:
        return value
    kind = spec[0]
    if kind == SPEC_BOOL:
        b = parse_bool(value)
        return "yes" if b else "no"
    if kind == SPEC_INT:
        v = parse_int(value)
        return str(v) if v is not None else value
    if kind == SPEC_PORT:
        v = parse_int(value)
        return str(v) if v is not None else value
    if kind == SPEC_OCTAL:
        v = parse_octal(value)
        return str(v) if v is not None else value
    if kind == SPEC_MEMORY:
        v = parse_memory(value)
        return str(v) if v is not None else value
    if kind == SPEC_ENUM:
        return value.lower()
    return value


def normalize_value(name: str, args: list[str]) -> str:
    if not args:
        return ""
    spec = SPECS.get(name)
    if spec is None:
        return " ".join(args)
    kind = spec[0]
    a0 = args[0]
    if kind == SPEC_BOOL:
        b = parse_bool(a0)
        return "yes" if b else ("no" if b is False else a0)
    if kind in (SPEC_INT, SPEC_PORT):
        v = parse_int(a0)
        return str(v) if v is not None else a0
    if kind == SPEC_OCTAL:
        v = parse_octal(a0)
        return str(v) if v is not None else a0
    if kind == SPEC_MEMORY:
        v = parse_memory(a0)
        return str(v) if v is not None else a0
    if kind == SPEC_ENUM:
        return a0.lower()
    if kind == SPEC_SPECIAL and name == "bind":
        return " ".join(args)
    return " ".join(args)


def effective_with_defaults(doc: ConfDoc, db=None) -> dict[str, str]:
    return effective_config(doc, db)


def bind_addresses(eff: dict[str, str]) -> dict:
    """bind 목록을 해석한다. `-주소` 는 그 주소를 건너뛴다(Redis 7+).

    반환: {"explicit": bool, "active": [...], "wildcard_v4": bool, "wildcard_v6": bool,
           "loopback_only": bool, "public": [...]}
    """
    raw = eff.get("bind", "")
    tokens = raw.split() if raw else []
    explicit = "bind" in eff and eff.get("__bind_explicit__", "1") != "0"
    active: list[str] = []
    for tok in tokens:
        if tok.startswith("-"):
            continue
        active.append(tok)
    wildcard_v4 = any(t in ("*", "0.0.0.0", "0.0.0.0/0") for t in active)
    wildcard_v6 = any(t in ("::", "::*", "::/0") for t in active)
    public = []
    loop = True
    for t in active:
        if t in ("*", "0.0.0.0", "::", "::*", "0.0.0.0/0", "::/0"):
            loop = False
            continue
        if t.startswith("127.") or t in ("::1", "localhost"):
            continue
        loop = False
        public.append(t)
    return {
        "explicit": explicit, "active": active,
        "wildcard_v4": wildcard_v4, "wildcard_v6": wildcard_v6,
        "loopback_only": loop, "public": public,
    }
