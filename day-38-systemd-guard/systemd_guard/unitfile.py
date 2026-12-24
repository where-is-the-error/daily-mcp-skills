"""systemd 유닛 파일 파서 — systemd.syntax(7)·systemd.unit(5)·systemd.exec(5) 대로 읽는다.

- 줄 끝 `\\` 이어쓰기(백슬래시가 공백이 된다, 이어진 주석 줄은 건너뛴다)
- `#` / `;` 주석, `[Section]`, `Key=Value` (앞뒤 공백 무시)
- 마지막 값이 이김 (단일 값) / 쌓이는 값(ExecStart·Environment·After …) · 빈 값으로 비우기
- drop-in(`<unit>.d/*.conf`) 을 파일 이름 순서로 덮어쓰기
- 불리언 · 시간 · 용량 · 유닛 이름 · specifier · Exec 줄을 systemd 규칙대로 해석
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from .catalog import (AUTOMOUNT_KEYS, DEVICE_KEYS, INSTALL_KEYS, MOUNT_KEYS, PATH_KEYS,
                      SCOPE_KEYS, SECTION_KEYS, SERVICE_KEYS, SLICE_KEYS, SOCKET_KEYS,
                      SPECIFIERS, SWAP_KEYS, TIMER_KEYS, UNIT_KEYS)

KNOWN_SECTIONS = frozenset(SECTION_KEYS)
ALL_KNOWN_KEYS = frozenset().union(*SECTION_KEYS.values())
KEY_CASE_MAP = {section: {k.lower(): k for k in keys} for section, keys in SECTION_KEYS.items()}

UNIT_SUFFIXES = ("service", "socket", "device", "mount", "automount", "swap",
                 "target", "path", "timer", "slice", "scope")
UNIT_NAME_RE = re.compile(
    r"^[A-Za-z0-9:_.\-\\]+(@[A-Za-z0-9:_.\-\\]*)?\.(" + "|".join(UNIT_SUFFIXES) + r")$")

# ---------------------------------------------------------------- 값 종류
BOOL_KEYS = frozenset({
    "NoNewPrivileges", "PrivateDevices", "ProtectKernelTunables",
    "ProtectKernelModules", "ProtectKernelLogs", "ProtectControlGroups", "ProtectClock",
    "ProtectHostname", "RestrictNamespaces", "RestrictRealtime", "RestrictSUIDSGID",
    "LockPersonality", "MemoryDenyWriteExecute", "DynamicUser", "RemainAfterExit",
    "GuessMainPID", "SendSIGHUP", "SendSIGKILL", "DefaultDependencies", "AllowIsolate",
    "IgnoreOnIsolate", "RefuseManualStart", "RefuseManualStop", "StopWhenUnneeded",
    "PrivateUsers",
})

TIME_KEYS = frozenset({
    "RestartSec", "TimeoutStartSec", "TimeoutStopSec", "TimeoutSec", "TimeoutAbortSec",
    "WatchdogSec", "RuntimeMaxSec", "StartLimitIntervalSec", "JobTimeoutSec",
    "JobRunningTimeoutSec", "RandomizedDelaySec", "RestartRandomizedDelaySec",
    "RestartMaxDelaySec", "AccuracySec", "TimeoutIdleSec", "TriggerLimitIntervalSec",
})

SIZE_KEYS = frozenset({
    "MemoryMax", "MemoryHigh", "MemoryLow", "MemoryMin", "MemorySwapMax", "LimitCORE",
    "LimitDATA", "LimitSTACK", "LimitAS", "LimitFSIZE", "LimitRSS", "LimitMEMLOCK",
    "LimitSIGPENDING", "LimitMSGQUEUE", "LimitLOCKS",
})

# 쌓이는 값 (여러 줄이 누적된다)
LIST_KEYS = frozenset({
    "ExecStart", "ExecStartPre", "ExecStartPost", "ExecCondition", "ExecReload",
    "ExecStop", "ExecStopPost", "Environment", "EnvironmentFile",
    "CapabilityBoundingSet", "AmbientCapabilities", "RestrictAddressFamilies",
    "SystemCallFilter", "ReadWritePaths", "ReadOnlyPaths", "InaccessiblePaths",
    "BindPaths", "BindReadOnlyPaths", "SupplementaryGroups", "DeviceAllow",
    "RestrictFileSystems", "OnFailure", "OnSuccess", "Wants", "Requires", "After",
    "Before", "BindsTo", "Requisite", "PartOf", "Conflicts", "Documentation",
    "WantedBy", "RequiredBy", "Also", "Alias", "ListenStream", "ListenDatagram",
    "ListenFIFO", "ListenSequentialPacket", "ListenNetlink", "ListenSpecial",
    "ListenMessageQueue", "ListenUSBFunction",
})

# 빈 값(`Key=`)으로 비울 수 있는 목록
RESET_KEYS = frozenset({
    "ExecStart", "ExecStartPre", "ExecStartPost", "ExecCondition", "ExecReload",
    "ExecStop", "ExecStopPost", "Environment", "EnvironmentFile",
    "CapabilityBoundingSet", "AmbientCapabilities", "RestrictAddressFamilies",
    "SystemCallFilter", "ReadWritePaths", "ReadOnlyPaths", "InaccessiblePaths",
    "BindPaths", "BindReadOnlyPaths", "SupplementaryGroups", "DeviceAllow",
    "RestrictFileSystems",
})

# ---------------------------------------------------------------- 불리언
_TRUE = {"1", "y", "yes", "true", "t", "on"}
_FALSE = {"0", "n", "no", "false", "f", "off"}


def parse_boolean(value: str) -> bool | None:
    v = value.strip().lower()
    if v in _TRUE:
        return True
    if v in _FALSE:
        return False
    return None


# ---------------------------------------------------------------- 시간 (systemd parse_sec)
_TIME_UNITS = {
    "us": 1e-6, "usec": 1e-6, "μs": 1e-6, "µs": 1e-6,
    "ms": 1e-3, "msec": 1e-3,
    "s": 1.0, "sec": 1.0, "second": 1.0, "seconds": 1.0,
    "m": 60.0, "min": 60.0, "minute": 60.0, "minutes": 60.0,
    "h": 3600.0, "hr": 3600.0, "hour": 3600.0, "hours": 3600.0,
    "d": 86400.0, "day": 86400.0, "days": 86400.0,
    "w": 7 * 86400.0, "week": 7 * 86400.0, "weeks": 7 * 86400.0,
    "M": 2629800.0, "month": 2629800.0, "months": 2629800.0,
    "y": 31557600.0, "year": 31557600.0, "years": 31557600.0,
}


def parse_sec(value: str) -> float | None:
    """systemd 의 parse_sec — 초 단위 float, `infinity` 는 math.inf, 실패는 None."""
    if value is None:
        return None
    t = value.strip()
    if not t:
        return None
    if t == "infinity":
        return math.inf
    total = 0.0
    i, n = 0, len(t)
    seen = False
    while i < n:
        while i < n and t[i] in " \t":
            i += 1
        if i >= n:
            break
        start = i
        if t[i] == "+":
            i += 1
        elif t[i] == "-":
            return None
        digits_before = 0
        while i < n and t[i].isdigit():
            i += 1
            digits_before += 1
        has_dot = False
        digits_after = 0
        if i < n and t[i] == ".":
            has_dot = True
            i += 1
            while i < n and t[i].isdigit():
                i += 1
                digits_after += 1
        if digits_before + digits_after == 0:
            return None
        if has_dot and digits_after == 0:
            return None
        num_text = t[start:i]
        if num_text in ("+", ""):
            return None
        # 단위 없이 바로 '.' 이 오면 숫자가 이어진 것 — 거부 ("12.34.56")
        if i < n and t[i] == ".":
            return None
        j = i
        while j < n and t[j] in " \t":
            j += 1
        unit_start = j
        while j < n and (t[j].isalpha() or t[j] in "μµ"):
            j += 1
        unit = t[unit_start:j]
        if unit:
            factor = _TIME_UNITS.get(unit)
            if factor is None:
                return None
            i = j
        else:
            factor = 1.0
            i = j
        try:
            total += float(num_text) * factor
        except ValueError:
            return None
        seen = True
    if not seen:
        return None
    if total > 2 ** 63 / 1e6:  # usec 오버플로 근사
        return None
    return total


# ---------------------------------------------------------------- 용량 (systemd parse_size)
_SIZE_EXP = {"B": 0, "K": 1, "M": 2, "G": 3, "T": 4, "P": 5, "E": 6}


def parse_size(value: str, base: int = 1024) -> int | None:
    if value is None:
        return None
    t = value.strip()
    if not t:
        return None
    total = 0.0
    last_exp = 100
    i, n = 0, len(t)
    seen = False
    while i < n:
        while i < n and t[i] in " \t":
            i += 1
        if i >= n:
            break
        start = i
        if t[i] == "-":
            return None
        if t[i] == "+":
            i += 1
        digits = 0
        while i < n and t[i].isdigit():
            i += 1
            digits += 1
        if i < n and t[i] == ".":
            i += 1
            while i < n and t[i].isdigit():
                i += 1
                digits += 1
        if digits == 0:
            return None
        num_text = t[start:i]
        j = i
        had_ws = False
        while j < n and t[j] in " \t":
            had_ws = True
            j += 1
        if j < n and t[j] in _SIZE_EXP:
            exp = _SIZE_EXP[t[j]]
            j += 1
        else:
            if had_ws:
                return None
            exp = 0
        if exp >= last_exp:
            return None
        last_exp = exp
        total += float(num_text) * (base ** exp)
        if total > 2 ** 64 - 1:
            return None
        i = j
        seen = True
    return int(total) if seen else None


def valid_size_value(value: str) -> bool:
    """용량 지시어 값 — parse_size, infinity, 또는 퍼센트(`90%`)."""
    v = value.strip()
    if v.lower() in ("infinity", "inf"):
        return True
    if re.match(r"^\d+(?:\.\d+)?%$", v):
        return True
    return parse_size(v) is not None


# ---------------------------------------------------------------- 유닛 이름
@dataclass(frozen=True)
class UnitName:
    full: str
    prefix: str
    instance: str | None
    suffix: str

    @property
    def is_template(self) -> bool:
        return self.instance is not None

    @property
    def is_template_body(self) -> bool:
        return self.instance == ""

    @property
    def base(self) -> str:
        return self.prefix if self.instance is None else f"{self.prefix}@{self.instance}"


def valid_unit_name(name: str) -> bool:
    if not name or len(name) > 256 or "/" in name or name.startswith("."):
        return False
    return bool(UNIT_NAME_RE.match(name))


def parse_unit_name(name: str) -> UnitName:
    m = re.match(r"^(.*)\.([a-z]+)$", name)
    if not m:
        return UnitName(name, name, None, "")
    base, suffix = m.group(1), "." + m.group(2)
    if "@" in base:
        prefix, instance = base.split("@", 1)
        return UnitName(name, prefix, instance, suffix)
    return UnitName(name, base, None, suffix)


def unescape_unit(text: str) -> str:
    """systemd-escape 의 unescape — `\\xHH` 와 `-`→`/` 를 푼다."""
    out = bytearray()
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 3 < n + 1 and text[i + 1:i + 2] == "x":
            hx = text[i + 2:i + 4]
            if len(hx) == 2 and all(c in "0123456789abcdefABCDEF" for c in hx):
                out.append(int(hx, 16))
                i += 4
                continue
        if ch == "-":
            out.append(ord("/"))
            i += 1
            continue
        out.extend(ch.encode("utf-8"))
        i += 1
    return out.decode("utf-8", errors="replace")


# ---------------------------------------------------------------- specifier
@dataclass
class SpecContext:
    unit_name: str = "app.service"
    working_directory: str | None = None
    runtime_dir: str = "/run"
    state_dir: str = "/var/lib"
    cache_dir: str = "/var/cache"
    log_dir: str = "/var/log"
    config_dir: str = "/etc"
    tmp_dir: str = "/tmp"
    var_tmp_dir: str = "/var/tmp"
    user: str = "root"
    group: str = "root"
    uid: int = 0
    gid: int = 0
    home: str = "/root"
    hostname: str = "<host>"
    machine_id: str = "<machine-id>"
    boot_id: str = "<boot-id>"
    kernel_release: str = "<kernel>"
    architecture: str = "x86-64"
    os_id: str = "linux"
    os_version: str = "<os-version>"
    build_id: str = "<build-id>"
    shell: str = "/bin/sh"
    fragment_path: str | None = None

    def values(self) -> dict[str, str]:
        frag = self.fragment_path or f"/etc/systemd/system/{parse_unit_name(self.unit_name).full}"
        un = parse_unit_name(self.unit_name)
        inst = un.instance or ""
        prefix_base = un.prefix
        final = prefix_base.rsplit("-", 1)[-1]
        if inst:
            filename = unescape_unit(inst)
            if not filename.startswith("/"):
                filename = "/" + filename
        else:
            raw = unescape_unit(prefix_base)
            filename = raw if raw.startswith("/") else "/" + raw
        fragment_dir = frag.rsplit("/", 1)[0] if "/" in frag else ""
        return {
            "a": self.architecture,
            "A": self.os_version,
            "b": self.boot_id,
            "B": self.build_id,
            "C": self.cache_dir,
            "d": f"{self.runtime_dir}/credentials/{un.full}",
            "D": "/usr/share",
            "E": self.config_dir,
            "f": filename,
            "g": self.group,
            "G": str(self.gid),
            "h": self.home,
            "H": self.hostname,
            "i": inst,
            "I": unescape_unit(inst),
            "j": final,
            "J": unescape_unit(final),
            "l": self.hostname.split(".")[0],
            "L": self.log_dir,
            "m": self.machine_id,
            "M": self.os_version,
            "n": un.full,
            "N": un.base,
            "o": self.os_id,
            "p": un.prefix,
            "P": unescape_unit(un.prefix),
            "q": self.hostname,
            "s": self.shell,
            "S": self.state_dir,
            "t": self.runtime_dir,
            "T": self.tmp_dir,
            "u": self.user,
            "U": str(self.uid),
            "v": self.kernel_release,
            "V": self.var_tmp_dir,
            "w": self.os_version,
            "W": self.os_version,
            "y": frag,
            "Y": fragment_dir,
        }


@dataclass
class SpecResult:
    text: str
    unknown: list[str] = field(default_factory=list)
    dangling: bool = False
    used: set[str] = field(default_factory=set)


def expand_specifiers(value: str, ctx: SpecContext) -> SpecResult:
    vals = ctx.values()
    out: list[str] = []
    unknown: list[str] = []
    used: set[str] = set()
    dangling = False
    i = 0
    n = len(value)
    while i < n:
        ch = value[i]
        if ch != "%":
            out.append(ch)
            i += 1
            continue
        if i + 1 >= n:
            dangling = True
            out.append("%")
            break
        nxt = value[i + 1]
        if nxt == "%":
            out.append("%")
            i += 2
            continue
        if nxt in vals:
            out.append(vals[nxt])
            used.add(nxt)
            i += 2
            continue
        unknown.append(nxt)
        out.append("%" + nxt)
        i += 2
    return SpecResult("".join(out), unknown, dangling, used)


# ---------------------------------------------------------------- Exec 줄
EXEC_PREFIX_CHARS = "@-:+!"
EXEC_METACHARS = ("&&", "||", "$(", "`", ";", "|", "&")


@dataclass
class ExecLine:
    raw: str
    prefixes: str = ""
    argv: list[str] = field(default_factory=list)
    unbalanced_quote: bool = False
    trailing_escape: bool = False
    metachars: list[str] = field(default_factory=list)

    @property
    def executable(self) -> str | None:
        return self.argv[0] if self.argv else None

    @property
    def args(self) -> list[str]:
        return self.argv[1:]


def parse_exec_line(value: str) -> ExecLine:
    """Exec*= 값 하나를 systemd 처럼 읽는다 (셸을 거치지 않는다)."""
    s = value
    i, n = 0, len(s)
    prefixes = ""
    while i < n and s[i] in EXEC_PREFIX_CHARS:
        prefixes += s[i]
        i += 1
    rest = s[i:]
    argv: list[str] = []
    metachars: list[str] = []
    cur: list[str] = []
    in_token = False
    unbalanced = False
    trailing_escape = False
    j, m = 0, len(rest)
    quote: str | None = None
    while j < m:
        ch = rest[j]
        if quote is None:
            if ch in " \t":
                if in_token:
                    argv.append("".join(cur))
                    cur = []
                    in_token = False
                j += 1
                continue
            if ch in "'\"":
                quote = ch
                in_token = True
                j += 1
                continue
            if ch == "\\":
                if j + 1 >= m:
                    trailing_escape = True
                    j += 1
                    continue
                cur.append(rest[j + 1])
                in_token = True
                j += 2
                continue
            for op in EXEC_METACHARS:
                if rest.startswith(op, j):
                    if op not in metachars:
                        metachars.append(op)
                    break
            cur.append(ch)
            in_token = True
            j += 1
            continue
        # 안에 있을 때
        if ch == quote:
            quote = None
            j += 1
            continue
        if quote == '"' and ch == "\\":
            if j + 1 >= m:
                trailing_escape = True
                j += 1
                continue
            esc = rest[j + 1]
            mapping = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"', "'": "'"}
            if esc in mapping:
                cur.append(mapping[esc])
                j += 2
                continue
            if esc == "x" and j + 3 < m and all(c in "0123456789abcdefABCDEF" for c in rest[j + 2:j + 4]):
                cur.append(chr(int(rest[j + 2:j + 4], 16)))
                j += 4
                continue
            cur.append(esc)
            j += 2
            continue
        cur.append(ch)
        j += 1
    if quote is not None:
        unbalanced = True
    if in_token:
        argv.append("".join(cur))
    return ExecLine(raw=value, prefixes=prefixes, argv=argv,
                    unbalanced_quote=unbalanced, trailing_escape=trailing_escape,
                    metachars=metachars)


# ---------------------------------------------------------------- 파일 파싱
@dataclass
class Directive:
    section: str
    key: str
    value: str
    source: str
    lineno: int
    kind: str = "unit"          # unit | dropin
    known: bool = True
    raw: str = ""

    def ref(self) -> str:
        return f"{self.source}:{self.lineno}"


@dataclass
class ParseIssue:
    rule: str
    detail: str
    source: str
    lineno: int


@dataclass
class ParsedFile:
    source: str
    directives: list[Directive] = field(default_factory=list)
    issues: list[ParseIssue] = field(default_factory=list)
    sections: list[str] = field(default_factory=list)
    kind: str = "unit"
    has_crlf: bool = False
    has_bom: bool = False
    had_continuation_eof: bool = False
    line_count: int = 0
    directive_count: int = 0

    def section_names(self) -> list[str]:
        seen: list[str] = []
        for name in self.sections:
            if name not in seen:
                seen.append(name)
        return seen

    def has_section(self, name: str) -> bool:
        return name in self.sections

    def section_directives(self, section: str) -> list[Directive]:
        return [d for d in self.directives if d.section == section]


def _odd_trailing_backslash(line: str) -> bool:
    count = 0
    for ch in reversed(line):
        if ch == "\\":
            count += 1
        else:
            break
    return count % 2 == 1


def parse_unit_text(text: str, source: str = "unit.service", kind: str = "unit") -> ParsedFile:
    parsed = ParsedFile(source=source, kind=kind)
    if text.startswith("\ufeff"):
        parsed.has_bom = True
        text = text[1:]
    if "\r\n" in text:
        parsed.has_crlf = True
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    parsed.line_count = len(lines)

    logical: list[tuple[int, str]] = []  # (시작 줄번호, 이어붙인 내용)
    idx = 0
    total = len(lines)
    while idx < total:
        raw = lines[idx]
        start = idx + 1
        stripped = raw.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith(";"):
            idx += 1
            continue
        buf = raw
        while _odd_trailing_backslash(buf):
            buf = buf[:-1] + " "
            idx += 1
            # 이어진 주석 줄은 건너뛴다 (systemd.syntax)
            while idx < total and lines[idx].strip().startswith(("#", ";")):
                idx += 1
            if idx >= total or all(not rest.strip() for rest in lines[idx:]):
                parsed.had_continuation_eof = True
                break
            buf += lines[idx]
        logical.append((start, buf))
        idx += 1

    current_section: str | None = None
    current_known = True
    section_counts: dict[str, int] = {}
    for lineno, line in logical:
        if len(line) > 4096:
            parsed.issues.append(ParseIssue("parse-line-too-long",
                                            f"{len(line)}자", source, lineno))
        s = line.strip()
        if s.startswith("["):
            m = re.match(r"^\[([^\[\]]+)\]\s*(?:[#;].*)?$", s)
            if not m:
                parsed.issues.append(ParseIssue("parse-bad-section", s[:60], source, lineno))
                continue
            name = m.group(1)
            if name.startswith("X-"):
                current_known = False  # systemd 가 완전히 무시하는 확장 섹션
            elif name not in KNOWN_SECTIONS:
                parsed.issues.append(ParseIssue("parse-unknown-section", name, source, lineno))
                current_known = False
            else:
                current_known = True
            current_section = name
            parsed.sections.append(name)
            section_counts[name] = section_counts.get(name, 0) + 1
            if section_counts[name] == 2:
                parsed.issues.append(ParseIssue("parse-duplicate-section",
                                                f"[{name}] 두 번째", source, lineno))
            continue
        if current_section is None:
            parsed.issues.append(ParseIssue("parse-no-section", s[:60], source, lineno))
            continue
        # Key=Value
        if "=" not in s:
            parsed.issues.append(ParseIssue("parse-no-equals", s[:60], source, lineno))
            continue
        key_raw, value = s.split("=", 1)
        key = key_raw.strip()
        value = value.strip()
        if not key:
            parsed.issues.append(ParseIssue("parse-empty-key", s[:60], source, lineno))
            continue
        known = current_known
        if key.startswith("X-"):
            known = False  # X- 접두사 옵션도 무시
        elif current_known:
            known_keys = SECTION_KEYS[current_section]
            if key in known_keys:
                known = True
            elif key.lower() in KEY_CASE_MAP[current_section]:
                parsed.issues.append(ParseIssue(
                    "parse-key-case", f"{key} — `{KEY_CASE_MAP[current_section][key.lower()]}`", source, lineno))
                known = False
            else:
                parsed.issues.append(ParseIssue("parse-unknown-key",
                                                f"[{current_section}] {key}", source, lineno))
                known = False
        if known and value != "":
            if key in BOOL_KEYS and parse_boolean(value) is None:
                parsed.issues.append(ParseIssue("parse-bad-boolean", f"{key}={value}", source, lineno))
            elif key in TIME_KEYS and parse_sec(value) is None:
                parsed.issues.append(ParseIssue("parse-bad-timespan", f"{key}={value}", source, lineno))
            elif key in SIZE_KEYS and not valid_size_value(value):
                parsed.issues.append(ParseIssue("parse-bad-size", f"{key}={value}", source, lineno))
        parsed.directives.append(Directive(
            section=current_section, key=key, value=value, source=source,
            lineno=lineno, kind=kind, known=known, raw=s))
        parsed.directive_count += 1

    if parsed.had_continuation_eof:
        parsed.issues.append(ParseIssue("parse-continuation-eof", "파일 끝에서 `\\`",
                                        source, len(lines)))
    if parsed.has_crlf:
        parsed.issues.append(ParseIssue("parse-crlf", "CRLF", source, 1))
    if parsed.has_bom:
        parsed.issues.append(ParseIssue("parse-bom", "UTF-8 BOM", source, 1))
    if parsed.directive_count == 0 and not parsed.issues:
        parsed.issues.append(ParseIssue("parse-empty", "지시어 0개", source, 1))
    return parsed


# ---------------------------------------------------------------- 유효 설정
@dataclass
class Effective:
    singles: dict[str, Directive] = field(default_factory=dict)
    lists: dict[str, list[Directive]] = field(default_factory=dict)
    reset_from: dict[str, Directive] = field(default_factory=dict)

    def has(self, key: str) -> bool:
        return key in self.singles or bool(self.lists.get(key))

    def get(self, key: str, default: str | None = None) -> str | None:
        d = self.singles.get(key)
        return d.value if d is not None else default

    def directive(self, key: str) -> Directive | None:
        return self.singles.get(key)

    def items(self, key: str) -> list[Directive]:
        return list(self.lists.get(key, []))

    def values(self, key: str) -> list[str]:
        return [d.value for d in self.lists.get(key, [])]

    def words(self, key: str) -> list[str]:
        out: list[str] = []
        for d in self.lists.get(key, []):
            out.extend(d.value.split())
        return out

    def ref(self, key: str) -> str:
        d = self.singles.get(key)
        if d is not None:
            return d.ref()
        items = self.lists.get(key) or []
        if items:
            return items[0].ref()
        return "-"


def resolve_effective(main: ParsedFile, dropins: list[tuple[str, ParsedFile]]) -> Effective:
    """원본 유닛 → drop-in 순서(파일 이름순)로 단일 값은 마지막, 목록은 누적."""
    eff = Effective()

    def apply(parsed: ParsedFile) -> None:
        for d in parsed.directives:
            if not d.known:
                continue
            if d.section == "Install" and parsed.kind == "dropin":
                continue  # systemd 는 drop-in 의 [Install] 을 무시한다
            if d.key in LIST_KEYS:
                if d.value == "" and d.key in RESET_KEYS:
                    eff.lists[d.key] = []
                    eff.reset_from[d.key] = d
                else:
                    eff.lists.setdefault(d.key, []).append(d)
            else:
                eff.singles[d.key] = d

    apply(main)
    for _, parsed in sorted(dropins, key=lambda pair: pair[0]):
        apply(parsed)
    return eff
