"""규칙 엔진 — 유닛 묶음 하나를 재서 점수·판정·걸린 규칙을 낸다."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from . import bundle as bundle_mod
from . import unitfile as U
from .rules import AREA_ORDER, BLOCK, HOLD, LABEL_KO, NOTE, PENALTY, RULES, WARN

SEVERITY_ORDER = {BLOCK: 0, HOLD: 1, WARN: 2, NOTE: 3}

EXEC_KEYS = ("ExecStart", "ExecStartPre", "ExecStartPost", "ExecCondition",
             "ExecReload", "ExecStop", "ExecStopPost")
PATH_KEYS = ("ReadWritePaths", "ReadOnlyPaths", "InaccessiblePaths", "BindPaths", "BindReadOnlyPaths")

SERVICE_TYPES = frozenset({"simple", "exec", "forking", "oneshot", "dbus", "notify",
                           "notify-reload", "idle", "watchdog"})
RESTART_VALUES = frozenset({"no", "always", "on-success", "on-failure", "on-abnormal",
                            "on-abort", "on-watchdog", "yes"})

KNOWN_CAPS = frozenset({
    "CAP_CHOWN", "CAP_DAC_OVERRIDE", "CAP_DAC_READ_SEARCH", "CAP_FOWNER", "CAP_FSETID",
    "CAP_KILL", "CAP_SETGID", "CAP_SETUID", "CAP_SETPCAP", "CAP_LINUX_IMMUTABLE",
    "CAP_NET_BIND_SERVICE", "CAP_NET_BROADCAST", "CAP_NET_ADMIN", "CAP_NET_RAW",
    "CAP_IPC_LOCK", "CAP_IPC_OWNER", "CAP_SYS_MODULE", "CAP_SYS_RAWIO", "CAP_SYS_CHROOT",
    "CAP_SYS_PTRACE", "CAP_SYS_PACCT", "CAP_SYS_ADMIN", "CAP_SYS_BOOT", "CAP_SYS_NICE",
    "CAP_SYS_RESOURCE", "CAP_SYS_TIME", "CAP_SYS_TTY_CONFIG", "CAP_MKNOD", "CAP_LEASE",
    "CAP_AUDIT_WRITE", "CAP_AUDIT_CONTROL", "CAP_SETFCAP", "CAP_MAC_OVERRIDE",
    "CAP_MAC_ADMIN", "CAP_SYSLOG", "CAP_WAKE_ALARM", "CAP_BLOCK_SUSPEND", "CAP_AUDIT_READ",
    "CAP_PERFMON", "CAP_BPF", "CAP_CHECKPOINT_RESTORE",
})
DANGEROUS_CAPS = frozenset({
    "CAP_SYS_ADMIN", "CAP_SYS_MODULE", "CAP_SYS_PTRACE", "CAP_SYS_RAWIO", "CAP_SYS_BOOT",
    "CAP_SYS_TIME", "CAP_MAC_ADMIN", "CAP_AUDIT_CONTROL", "CAP_SETPCAP",
})
ELEVATED_CAPS = frozenset({
    "CAP_NET_ADMIN", "CAP_NET_RAW", "CAP_DAC_OVERRIDE", "CAP_DAC_READ_SEARCH", "CAP_SETUID",
    "CAP_SETGID", "CAP_SYS_CHROOT", "CAP_MKNOD", "CAP_AUDIT_WRITE", "CAP_AUDIT_READ",
    "CAP_CHOWN", "CAP_FOWNER", "CAP_KILL", "CAP_SYS_NICE", "CAP_SYS_RESOURCE", "CAP_SYSLOG",
    "CAP_BPF", "CAP_PERFMON", "CAP_CHECKPOINT_RESTORE", "CAP_SETFCAP", "CAP_LEASE",
    "CAP_LINUX_IMMUTABLE", "CAP_IPC_LOCK", "CAP_IPC_OWNER", "CAP_WAKE_ALARM",
    "CAP_BLOCK_SUSPEND", "CAP_SYS_PACCT", "CAP_NET_BROADCAST", "CAP_FSETID",
    "CAP_SYS_TTY_CONFIG", "CAP_MAC_OVERRIDE",
})

SECRET_NAME_RE = re.compile(
    r"(PASSWORD|PASSWD|PASS$|SECRET|TOKEN|API_?KEY|PRIVATE_?KEY|ACCESS_?KEY|CREDENTIAL|"
    r"AUTH|COOKIE|SESSION_?KEY|DSN|DATABASE_?URL)", re.IGNORECASE)
SECRET_VALUE_RE = re.compile(
    r"^(sk-|pk-|ghp_|gho_|github_pat_|xox[baprs]-|AKIA[0-9A-Z]{16}|AIza|-----BEGIN )")

LOG_LEVELS = {"emerg": 0, "alert": 1, "crit": 2, "err": 3, "warning": 4, "warn": 4,
              "notice": 5, "info": 6, "debug": 7}

BROAD_PATHS = frozenset({
    "", "/", "/etc", "/usr", "/usr/local", "/boot", "/home", "/root", "/lib", "/lib64",
    "/bin", "/sbin", "/var", "/opt", "/srv", "/proc", "/sys", "/dev", "/tmp",
})

SIMPLE_SANDBOX_YES = [
    ("sb-no-new-privileges", "NoNewPrivileges"),
    ("sb-private-tmp", "PrivateTmp"),
    ("sb-private-devices", "PrivateDevices"),
    ("sb-protect-kernel-tunables", "ProtectKernelTunables"),
    ("sb-protect-kernel-modules", "ProtectKernelModules"),
    ("sb-protect-kernel-logs", "ProtectKernelLogs"),
    ("sb-protect-control-groups", "ProtectControlGroups"),
    ("sb-protect-clock", "ProtectClock"),
    ("sb-protect-hostname", "ProtectHostname"),
    ("sb-restrict-namespaces", "RestrictNamespaces"),
    ("sb-restrict-realtime", "RestrictRealtime"),
    ("sb-restrict-suid-sgid", "RestrictSUIDSGID"),
    ("sb-lock-personality", "LockPersonality"),
    ("sb-memory-deny-write-execute", "MemoryDenyWriteExecute"),
    ("sb-private-users", "PrivateUsers"),
]

SANDBOX_TABLE = [
    ("sb-protect-system", "ProtectSystem", "full/strict"),
    ("sb-protect-home", "ProtectHome", "yes"),
    ("sb-protect-proc", "ProtectProc", "invisible"),
    ("sb-systemcall-architectures", "SystemCallArchitectures", "native"),
    ("sb-systemcall-filter", "SystemCallFilter", "@system-service"),
    ("sb-restrict-address-families", "RestrictAddressFamilies", "AF_UNIX AF_INET AF_INET6"),
    ("sb-device-policy", "DevicePolicy", "closed"),
    ("sb-keyring-mode", "KeyringMode", "private"),
]


@dataclass
class Finding:
    rule: str
    detail: str
    file: str | None
    line: int | None
    severity: str
    title: str
    hint: str

    def as_dict(self) -> dict:
        return {
            "rule": self.rule, "severity": self.severity, "title": self.title,
            "detail": self.detail, "file": self.file, "line": self.line, "hint": self.hint,
        }


@dataclass
class AuditResult:
    findings: list[Finding] = field(default_factory=list)
    score: int = 100
    verdict: str = "pass"      # pass | warn | hold
    counts: dict = field(default_factory=dict)
    area_counts: dict = field(default_factory=dict)

    @property
    def rules_hit(self) -> set[str]:
        return {f.rule for f in self.findings}

    @property
    def blocks(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == BLOCK]

    @property
    def warns(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == WARN]

    @property
    def notes(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == NOTE]

    @property
    def holds(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == HOLD]

    def verdict_ko(self) -> str:
        return {"pass": "통과", "warn": "주의", "hold": "보류"}[self.verdict]

    def summary_line(self) -> str:
        c = self.counts
        return (f"점수 {self.score}/100 · 판정 {self.verdict_ko()} "
                f"(막음 {c.get(BLOCK, 0)} · 주의 {c.get(WARN, 0)} · 참고 {c.get(NOTE, 0)} · "
                f"확인 {c.get(HOLD, 0)})")

    def as_dict(self) -> dict:
        return {
            "score": self.score,
            "verdict": self.verdict,
            "verdict_ko": self.verdict_ko(),
            "counts": dict(self.counts),
            "area_counts": dict(self.area_counts),
            "findings": [f.as_dict() for f in self.findings],
        }

    def by_severity(self) -> list[Finding]:
        return sorted(self.findings, key=lambda f: (SEVERITY_ORDER.get(f.severity, 9), f.rule))


def _finding(rule_id: str, detail: str, directive: U.Directive | None = None,
             file: str | None = None, line: int | None = None) -> Finding:
    rule = RULES[rule_id]
    if directive is not None:
        file = directive.source
        line = directive.lineno
    return Finding(rule=rule_id, detail=detail, file=file, line=line,
                   severity=rule.severity, title=rule.title, hint=rule.hint)


def _truthy(text: str | None) -> bool | None:
    if text is None:
        return None
    return U.parse_boolean(text)


# ------------------------------------------------------------------ parse
def audit_parse(bundle: bundle_mod.Bundle) -> list[Finding]:
    out: list[Finding] = []
    for issue in bundle.all_issues():
        out.append(_finding(issue.rule, issue.detail, file=issue.source, line=issue.lineno))
    return out


# ------------------------------------------------------------------ structure
def audit_structure(bundle: bundle_mod.Bundle, eff: U.Effective) -> list[Finding]:
    out: list[Finding] = []
    main = bundle.main
    name = bundle.resolved_unit_name()
    un = U.parse_unit_name(name)

    if main is not None and not main.has_section("Unit"):
        out.append(_finding("struct-no-unit-section", "[Unit] 섹션 없음",
                            file=main.source, line=None))
    if un.suffix == ".service" and (main is None or not main.has_section("Service")):
        out.append(_finding("struct-no-service-section", f"{name} 에 [Service] 섹션 없음",
                            file=main.source if main else None, line=None))
    if main is not None and not main.has_section("Install"):
        out.append(_finding("struct-no-install-section", "[Install] 섹션 없음",
                            file=main.source, line=None))
    desc = eff.get("Description")
    if not desc:
        out.append(_finding("struct-description-missing", "Description= 없음",
                            file=main.source if main else None))
    if not eff.has("Documentation"):
        out.append(_finding("struct-documentation-missing", "Documentation= 없음",
                            file=main.source if main else None))

    type_val = (eff.get("Type") or "simple").strip()
    if "Type" in eff.singles and type_val not in SERVICE_TYPES:
        out.append(_finding("struct-type-unknown", f"Type={type_val}", eff.directive("Type")))

    commands = [d for d in eff.items("ExecStart") if d.value.strip()]
    if type_val != "oneshot":
        if not commands and "ExecStart" not in eff.reset_from:
            out.append(_finding("struct-execstart-missing", "ExecStart= 없음",
                                file=main.source if main else None))
    if not commands and "ExecStart" in eff.reset_from:
        out.append(_finding("struct-execstart-only-reset", "ExecStart= 를 비우고 명령이 없음",
                            eff.reset_from["ExecStart"]))
    if len(commands) > 1 and type_val != "oneshot":
        out.append(_finding("struct-multiple-execstart", f"ExecStart {len(commands)}개 (Type={type_val})",
                            commands[1]))

    for d in bundle.dropins:
        if d.filename.endswith(".conf"):
            install_lines = d.parsed.section_directives("Install")
            if install_lines:
                out.append(_finding("struct-install-in-dropin", f"{d.filename} 의 [Install] 무시됨",
                                    install_lines[0]))

    if not U.valid_unit_name(name):
        out.append(_finding("struct-unit-name-invalid", name,
                            file=main.source if main else None))
    return out


# ------------------------------------------------------------------ exec
def audit_exec(bundle: bundle_mod.Bundle, eff: U.Effective) -> list[Finding]:
    out: list[Finding] = []
    seen_commands: dict[tuple[str, str], U.Directive] = {}

    for key in EXEC_KEYS:
        for d in eff.items(key):
            value = d.value.strip()
            if not value:
                continue
            line = U.parse_exec_line(value)
            if line.unbalanced_quote or line.trailing_escape:
                out.append(_finding("exec-unbalanced-quote", f"{key}={value[:80]}", d))
            if not line.argv:
                out.append(_finding("exec-argv-empty", f"{key}={value[:40]}", d))
                continue
            exe = line.argv[0]
            if exe.startswith("/"):
                pass
            elif "/" in exe:
                out.append(_finding("exec-relative-path", f"{key}: {exe}", d))
            else:
                out.append(_finding("exec-bare-name", f"{key}: {exe}", d))
            if line.metachars:
                out.append(_finding("exec-shell-metachar",
                                    f"{key}: {', '.join(line.metachars)}", d))
            base = exe.rsplit("/", 1)[-1]
            if base in ("sh", "bash", "dash", "zsh", "ksh") and "-c" in line.args:
                out.append(_finding("exec-shell-wrapper", f"{key}: {exe} -c", d))
            pf = line.prefixes
            if "+" in pf or "!" in pf:
                out.append(_finding("exec-prefix-privileged", f"{key}: {pf}{exe}", d))
            if "-" in pf:
                out.append(_finding("exec-prefix-ignore-failure", f"{key}: -{exe}", d))
            if "@" in pf:
                out.append(_finding("exec-prefix-argv0", f"{key}: @{exe}", d))
            sig = (key, value)
            if sig in seen_commands:
                out.append(_finding("exec-duplicate-command", f"{key} 중복: {value[:60]}", d))
            else:
                seen_commands[sig] = d

    wd = eff.get("WorkingDirectory")
    if wd is not None and wd.strip():
        core = wd.strip().lstrip("-")
        if not core.startswith("/"):
            out.append(_finding("exec-workingdir-relative", f"WorkingDirectory={wd}",
                                eff.directive("WorkingDirectory")))
    rd = eff.get("RootDirectory")
    if rd is not None and rd.strip():
        core = rd.strip().lstrip("-")
        if not core.startswith("/"):
            out.append(_finding("exec-rootdirectory-relative", f"RootDirectory={rd}",
                                eff.directive("RootDirectory")))
    for d in eff.items("EnvironmentFile"):
        for token in _split_words(d.value):
            core = token.lstrip("-")
            if core and not core.startswith("/"):
                out.append(_finding("exec-envfile-relative", f"EnvironmentFile={token}", d))
    for key in PATH_KEYS:
        for d in eff.items(key):
            for token in _split_words(d.value):
                core = token.lstrip("-+")
                if core and not core.startswith("/"):
                    out.append(_finding("exec-readwritepath-relative", f"{key}={token}", d))
    return out


def _split_words(value: str) -> list[str]:
    """따옴표를 존중하는 공백 나누기 (Environment= 등)."""
    out: list[str] = []
    cur: list[str] = []
    quote: str | None = None
    i = 0
    while i < len(value):
        ch = value[i]
        if quote is None and ch in " \t":
            if cur:
                out.append("".join(cur))
                cur = []
            i += 1
            continue
        if ch in "'\"" and quote is None:
            quote = ch
            i += 1
            continue
        if quote is not None and ch == quote:
            quote = None
            i += 1
            continue
        if ch == "\\" and i + 1 < len(value) and quote != "'":
            cur.append(value[i + 1])
            i += 2
            continue
        cur.append(ch)
        i += 1
    if cur:
        out.append("".join(cur))
    return out


# ------------------------------------------------------------------ specifier
def audit_specifiers(bundle: bundle_mod.Bundle, eff: U.Effective) -> list[Finding]:
    out: list[Finding] = []
    ctx = bundle.spec_context()
    un = U.parse_unit_name(bundle.resolved_unit_name())
    is_template_instance = un.instance is not None and un.instance != ""
    seen: set[tuple[str, str]] = set()

    def check(d: U.Directive) -> None:
        if not d.value or "%" not in d.value:
            return
        res = U.expand_specifiers(d.value, ctx)
        key = (d.source, str(d.lineno))
        if res.dangling and (key, "dangling") not in seen:
            seen.add((key, "dangling"))
            out.append(_finding("spec-dangling-percent", f"{d.key}={d.value[-40:]}", d))
        if res.unknown and (key, "unknown") not in seen:
            seen.add((key, "unknown"))
            letters = ", ".join(sorted(set(res.unknown)))
            out.append(_finding("spec-unknown", f"{d.key}: %{letters}", d))
        if not is_template_instance and ({"i", "I"} & res.used) and (key, "tmpl") not in seen:
            seen.add((key, "tmpl"))
            out.append(_finding("spec-template-in-nontemplate",
                                f"{d.key}: %i/%I (템플릿 아님)", d))

    for d in eff.singles.values():
        check(d)
    for items in eff.lists.values():
        for d in items:
            check(d)
    return out


# ------------------------------------------------------------------ service
def audit_service(bundle: bundle_mod.Bundle, eff: U.Effective) -> list[Finding]:
    out: list[Finding] = []
    main_src = bundle.main.source if bundle.main else None
    type_val = (eff.get("Type") or "").strip()
    if "Type" not in eff.singles:
        out.append(_finding("svc-type-missing", "Type= 없음 (기본 simple)", file=main_src))

    dynamic = _truthy(eff.get("DynamicUser")) is True
    user = eff.get("User")
    if user is None and not dynamic:
        out.append(_finding("svc-user-missing", "User= 없음", file=main_src))
    elif user is not None and user.strip() in ("root", "0") and not dynamic:
        out.append(_finding("svc-user-root", f"User={user}", eff.directive("User")))
    if user is not None and user.strip() not in ("root", "0") and not eff.get("Group"):
        out.append(_finding("svc-group-missing", f"User={user} · Group= 없음",
                            eff.directive("User")))

    restart = eff.get("Restart")
    if restart is not None:
        rv = restart.strip().lower()
        if rv == "yes":
            out.append(_finding("svc-restart-alias", "Restart=yes", eff.directive("Restart")))
        elif rv == "always":
            out.append(_finding("svc-restart-always", "Restart=always", eff.directive("Restart")))
        if rv not in ("no",):
            d = eff.directive("RestartSec")
            sec = U.parse_sec(d.value) if d is not None and d.value.strip() else 0.1
            if sec is not None and sec < 1.0:
                out.append(_finding("svc-restartsec-low",
                                    f"RestartSec={d.value if d else '기본 0.1s'}",
                                    d if d is not None else eff.directive("Restart")))

    ws = eff.get("WatchdogSec")
    if ws is not None and ws.strip():
        t = U.parse_sec(ws)
        if t is not None and not math.isinf(t):
            if type_val not in ("notify", "watchdog", "notify-reload"):
                out.append(_finding("svc-watchdog-without-notify",
                                    f"WatchdogSec={ws} · Type={type_val or 'simple'}",
                                    eff.directive("WatchdogSec")))
            if t < 10:
                out.append(_finding("svc-watchdog-too-small", f"WatchdogSec={ws}",
                                    eff.directive("WatchdogSec")))

    tss = eff.directive("TimeoutStartSec")
    if tss is not None and tss.value.strip():
        t = U.parse_sec(tss.value)
        if t is not None and (t == 0 or math.isinf(t)):
            out.append(_finding("svc-timeoutstart-zero", f"TimeoutStartSec={tss.value}", tss))
    tso = eff.directive("TimeoutStopSec")
    if tso is not None and tso.value.strip():
        t = U.parse_sec(tso.value)
        if t is not None:
            if t == 0 or math.isinf(t):
                out.append(_finding("svc-timeoutstop-zero", f"TimeoutStopSec={tso.value}", tso))
            elif t > 300:
                out.append(_finding("svc-timeoutstop-long", f"TimeoutStopSec={tso.value}", tso))
            elif t < 5:
                out.append(_finding("svc-timeoutstop-short", f"TimeoutStopSec={tso.value}", tso))

    km = eff.get("KillMode")
    if km is not None:
        if km.strip().lower() == "none":
            out.append(_finding("svc-killmode-none", "KillMode=none", eff.directive("KillMode")))
        elif km.strip().lower() == "process":
            out.append(_finding("svc-killmode-process", "KillMode=process", eff.directive("KillMode")))

    um = eff.get("UMask")
    if um is not None and um.strip():
        try:
            mask = int(um.strip(), 8)
        except ValueError:
            mask = None
        if mask is not None and ((~mask) & 0o022):
            out.append(_finding("svc-umask-loose", f"UMask={um}", eff.directive("UMask")))

    for d in eff.items("Environment"):
        for token in _split_words(d.value):
            if "=" not in token:
                continue
            name, val = token.split("=", 1)
            if SECRET_NAME_RE.search(name) or SECRET_VALUE_RE.match(val):
                out.append(_finding("svc-environment-secret", f"Environment: {name}=***", d))

    si = eff.get("StandardInput")
    if si is not None and si.strip().lower() in ("tty", "tty-force", "tty-fail"):
        out.append(_finding("svc-standardinput-tty", f"StandardInput={si}",
                            eff.directive("StandardInput")))
    if type_val == "forking" and _truthy(eff.get("GuessMainPID")) is False:
        out.append(_finding("svc-guessmainpid-forking", "Type=forking · GuessMainPID=no",
                            eff.directive("GuessMainPID")))
    return out


# ------------------------------------------------------------------ sandbox
def _sandbox_raw(eff: U.Effective, key: str) -> str | None:
    if key in U.LIST_KEYS:
        vals = [v.strip() for v in eff.values(key) if v.strip()]
        return " ".join(vals) if vals else None
    return eff.get(key)


def _sandbox_dir(eff: U.Effective, key: str) -> U.Directive | None:
    if key in U.LIST_KEYS:
        items = eff.items(key)
        return items[0] if items else None
    return eff.directive(key)


def _sandbox_state(eff: U.Effective, rule_id: str, key: str, good: str) -> tuple[bool, str]:
    raw = _sandbox_raw(eff, key)
    if raw is None or not raw.strip():
        return False, "없음"
    v = raw.strip()
    low = v.lower()
    if rule_id == "sb-protect-system":
        ok = low in ("full", "strict")
    elif rule_id == "sb-private-tmp":
        ok = low in ("yes", "true", "1", "on", "disconnected")
    elif rule_id == "sb-protect-home":
        ok = low in ("yes", "true", "tmpfs", "read-only", "1")
    elif rule_id == "sb-protect-proc":
        ok = low == "invisible"
    elif rule_id == "sb-keyring-mode":
        ok = low == "private"
    elif rule_id == "sb-systemcall-architectures":
        ok = "native" in low.split()
    elif rule_id == "sb-systemcall-filter":
        ok = bool(v.split())
    elif rule_id == "sb-restrict-address-families":
        ok = bool(v.split())
    elif rule_id == "sb-device-policy":
        ok = low in ("closed", "strict")
    else:
        ok = U.parse_boolean(v) is True
    return ok, v


def audit_sandbox(bundle: bundle_mod.Bundle, eff: U.Effective) -> list[Finding]:
    out: list[Finding] = []
    main_src = bundle.main.source if bundle.main else None

    for rule_id, key in SIMPLE_SANDBOX_YES:
        ok, raw = _sandbox_state(eff, rule_id, key, "yes")
        if not ok:
            d = _sandbox_dir(eff, key)
            detail = f"{key}={raw}" if raw != "없음" else f"{key} 없음"
            out.append(_finding(rule_id, detail, d, file=None if d else main_src))
    for rule_id, key, good in SANDBOX_TABLE:
        ok, raw = _sandbox_state(eff, rule_id, key, good)
        if not ok:
            d = _sandbox_dir(eff, key)
            detail = f"{key}={raw}" if raw != "없음" else f"{key} 없음"
            out.append(_finding(rule_id, detail, d, file=None if d else main_src))

    for d in eff.items("ReadWritePaths"):
        for token in _split_words(d.value):
            core = token.lstrip("-+").rstrip("/") or "/"
            if core in BROAD_PATHS:
                out.append(_finding("sb-readwrite-paths-broad", f"ReadWritePaths={token}", d))
    return out


# ------------------------------------------------------------------ capability
def audit_capability(bundle: bundle_mod.Bundle, eff: U.Effective) -> list[Finding]:
    out: list[Finding] = []
    main_src = bundle.main.source if bundle.main else None
    bounding_specified = eff.has("CapabilityBoundingSet") or ("CapabilityBoundingSet" in eff.reset_from)
    bounding_words = eff.words("CapabilityBoundingSet")
    bounding_dir = eff.items("CapabilityBoundingSet")
    ambient_dir = eff.items("AmbientCapabilities")
    ambient_words = eff.words("AmbientCapabilities")

    if not bounding_specified:
        out.append(_finding("cap-bounding-missing", "CapabilityBoundingSet 없음", file=main_src))

    negated = any(w.startswith("~") for w in bounding_words)
    if negated:
        out.append(_finding("cap-bounding-negated", "CapabilityBoundingSet=~…",
                            bounding_dir[0] if bounding_dir else None))
    bounding_set: set[str] = set()
    for d in bounding_dir:
        for word in d.value.split():
            w = word.lstrip("~").upper()
            if not w:
                continue
            if not w.startswith("CAP_"):
                out.append(_finding("cap-name-format", f"CapabilityBoundingSet: {word}", d))
                continue
            if w not in KNOWN_CAPS:
                out.append(_finding("cap-bounding-unknown", word, d))
                continue
            bounding_set.add(w)
    danger = sorted(bounding_set & DANGEROUS_CAPS)
    if danger:
        out.append(_finding("cap-bounding-dangerous", ", ".join(danger),
                            bounding_dir[0] if bounding_dir else None))
    elevated = sorted((bounding_set & ELEVATED_CAPS))
    if elevated:
        out.append(_finding("cap-bounding-elevated", ", ".join(elevated),
                            bounding_dir[0] if bounding_dir else None))

    ambient_set: set[str] = set()
    for d in ambient_dir:
        for word in d.value.split():
            w = word.strip().upper()
            if not w:
                continue
            if not w.startswith("CAP_"):
                out.append(_finding("cap-name-format", f"AmbientCapabilities: {word}", d))
                continue
            if w not in KNOWN_CAPS:
                continue
            ambient_set.add(w)
    if ambient_set:
        if not bounding_specified:
            out.append(_finding("cap-ambient-missing-bounding", ", ".join(sorted(ambient_set)),
                                ambient_dir[0]))
        adanger = sorted(ambient_set & DANGEROUS_CAPS)
        if adanger:
            out.append(_finding("cap-ambient-dangerous", ", ".join(adanger), ambient_dir[0]))
        if bounding_specified and not negated:
            outside = sorted(ambient_set - bounding_set)
            if outside:
                out.append(_finding("cap-ambient-not-in-bounding", ", ".join(outside), ambient_dir[0]))
    return out


# ------------------------------------------------------------------ resource
def audit_resource(bundle: bundle_mod.Bundle, eff: U.Effective) -> list[Finding]:
    out: list[Finding] = []
    main_src = bundle.main.source if bundle.main else None

    mm = eff.directive("MemoryMax")
    mm_size = U.parse_size(mm.value) if mm is not None and mm.value.strip() else None
    if mm is None or not mm.value.strip():
        out.append(_finding("res-memory-max-missing", "MemoryMax 없음", file=main_src))
    mh = eff.directive("MemoryHigh")
    if mm_size is not None and mh is not None and mh.value.strip():
        mh_size = U.parse_size(mh.value)
        if mh_size is not None and mh_size > mm_size:
            out.append(_finding("res-memory-high-gt-max",
                                f"MemoryHigh={mh.value} > MemoryMax={mm.value}", mh))
    tm = eff.get("TasksMax")
    if tm is not None and tm.strip().lower() in ("infinity", "inf"):
        out.append(_finding("res-tasksmax-infinite", "TasksMax=infinity", eff.directive("TasksMax")))
    nf = eff.directive("LimitNOFILE")
    if nf is None or not nf.value.strip():
        out.append(_finding("res-limitnofile-missing", "LimitNOFILE 없음", file=main_src))
    else:
        try:
            n = int(nf.value.strip())
        except ValueError:
            n = None
        if n is not None and n < 1024:
            out.append(_finding("res-limitnofile-low", f"LimitNOFILE={nf.value}", nf))
    lc = eff.get("LimitCORE")
    if lc is not None and lc.strip().lower() in ("infinity", "inf"):
        out.append(_finding("res-limitcore-unlimited", "LimitCORE=infinity", eff.directive("LimitCORE")))
    sli = eff.directive("StartLimitIntervalSec")
    if sli is not None and sli.value.strip():
        t = U.parse_sec(sli.value)
        if t is not None and t == 0:
            out.append(_finding("res-startlimit-interval-zero", f"StartLimitIntervalSec={sli.value}", sli))
    for key in ("CPUWeight", "IOWeight"):
        d = eff.directive(key)
        if d is not None and d.value.strip() and d.value.strip().lower() != "idle":
            try:
                v = int(d.value.strip())
            except ValueError:
                v = None
            if v is not None and not (1 <= v <= 10000):
                out.append(_finding("res-cpuweight-range", f"{key}={d.value}", d))
    oom = eff.get("OOMPolicy")
    if oom is not None and oom.strip().lower() == "continue":
        out.append(_finding("res-oompolicy-continue", "OOMPolicy=continue", eff.directive("OOMPolicy")))
    return out


# ------------------------------------------------------------------ logging
def audit_logging(bundle: bundle_mod.Bundle, eff: U.Effective) -> list[Finding]:
    out: list[Finding] = []
    main_src = bundle.main.source if bundle.main else None
    so = eff.directive("StandardOutput")
    if so is not None and so.value.strip():
        v = so.value.strip().lower()
        if v == "null":
            out.append(_finding("log-stdout-null", f"StandardOutput={so.value}", so))
        elif v.startswith("syslog"):
            out.append(_finding("log-stdout-syslog-legacy", f"StandardOutput={so.value}", so))
        elif v == "inherit":
            out.append(_finding("log-stdout-inherit", "StandardOutput=inherit", so))
    se = eff.directive("StandardError")
    if se is not None and se.value.strip().lower() == "inherit":
        out.append(_finding("log-stderr-inherit", "StandardError=inherit", se))
    si = eff.directive("SyslogIdentifier")
    if si is None or not si.value.strip():
        out.append(_finding("log-syslogidentifier-missing", "SyslogIdentifier 없음", file=main_src))
    elif not re.match(r"^[A-Za-z0-9._-]+$", si.value.strip()) or len(si.value.strip()) > 48:
        out.append(_finding("log-syslogidentifier-invalid", f"SyslogIdentifier={si.value}", si))
    lm = eff.directive("LogLevelMax")
    if lm is not None and lm.value.strip():
        raw = lm.value.strip().lower()
        level = LOG_LEVELS.get(raw)
        if level is None:
            try:
                level = int(raw)
            except ValueError:
                level = None
        if level is not None and level < 4:
            out.append(_finding("log-levelmax-quiet", f"LogLevelMax={lm.value}", lm))
    return out


# ------------------------------------------------------------------ dependency
def audit_dependency(bundle: bundle_mod.Bundle, eff: U.Effective) -> list[Finding]:
    out: list[Finding] = []
    name = bundle.resolved_unit_name()
    after = set(eff.words("After"))
    before = set(eff.words("Before"))
    requires = set(eff.words("Requires"))
    wants = set(eff.words("Wants"))
    deps = after | before | requires | wants
    if name in deps:
        out.append(_finding("dep-self-reference", f"{name} 가 자기 목록에 있음",
                            eff.directive("After") or eff.directive("Requires")))
    both = sorted(after & before)
    if both:
        out.append(_finding("dep-after-and-before", ", ".join(both), eff.directive("After")))
    miss_req = sorted(requires - after - {name})
    if miss_req:
        out.append(_finding("dep-requires-no-after", ", ".join(miss_req) + " (Requires 만)",
                            eff.directive("Requires")))
    miss_want = sorted(wants - after - requires - {name})
    if miss_want:
        out.append(_finding("dep-wants-no-after", ", ".join(miss_want) + " (Wants 만)",
                            eff.directive("Wants")))
    dd = eff.get("DefaultDependencies")
    if dd is not None and _truthy(dd) is False:
        out.append(_finding("dep-default-dependencies-no", "DefaultDependencies=no",
                            eff.directive("DefaultDependencies")))
    if "network.target" in after and "network-online.target" not in after:
        out.append(_finding("dep-network-target-only", "After=network.target",
                            eff.directive("After")))
    return out


# ------------------------------------------------------------------ install
def audit_install(bundle: bundle_mod.Bundle, eff: U.Effective) -> list[Finding]:
    out: list[Finding] = []
    main = bundle.main
    if main is None or not main.has_section("Install"):
        return out
    wanted = eff.words("WantedBy")
    required = eff.words("RequiredBy")
    install_dir = next((d for d in main.section_directives("Install")), None)
    if not wanted and not required:
        out.append(_finding("inst-wantedby-missing", "WantedBy/RequiredBy 없음", install_dir))
    if required:
        out.append(_finding("inst-requiredby-used", ", ".join(required),
                            eff.items("RequiredBy")[0] if eff.items("RequiredBy") else install_dir))
    not_target = [w for w in wanted if not w.endswith(".target")]
    if not_target:
        out.append(_finding("inst-wantedby-not-target", ", ".join(not_target),
                            eff.items("WantedBy")[0] if eff.items("WantedBy") else install_dir))
    un = U.parse_unit_name(bundle.resolved_unit_name())
    if un.instance == "" and wanted and not eff.get("DefaultInstance"):
        out.append(_finding("inst-template-no-default-instance", "DefaultInstance 없음",
                            install_dir))
    return out


# ------------------------------------------------------------------ file
def audit_file(bundle: bundle_mod.Bundle, eff: U.Effective) -> list[Finding]:
    out: list[Finding] = []
    src = bundle.main.source if bundle.main else bundle.unit_name
    if bundle.mode is not None:
        mode = bundle.mode
        if mode & 0o002:
            out.append(_finding("file-world-writable", f"mode {mode:04o}", file=src))
        elif mode & 0o020:
            out.append(_finding("file-group-writable", f"mode {mode:04o}", file=src))
        if mode & 0o111:
            out.append(_finding("file-executable", f"mode {mode:04o}", file=src))
        if mode not in (0o644, 0o444, 0o640, 0o440) and not (mode & 0o002 or mode & 0o020):
            out.append(_finding("file-mode-unusual", f"mode {mode:04o}", file=src))
    for d in bundle.dropins:
        if not d.filename.endswith(".conf"):
            out.append(_finding("file-dropin-not-conf", d.filename, file=d.parsed.source))
        expected = f"{bundle.unit_name}.d"
        if d.folder is not None and d.folder != expected:
            out.append(_finding("file-dropin-dir-mismatch",
                                f"{d.folder}/ (기대: {expected}/)", file=d.parsed.source))
    if bundle.masked:
        out.append(_finding("file-masked", "→ /dev/null", file=src))
    return out


# ------------------------------------------------------------------ 전체
def audit_bundle(bundle: bundle_mod.Bundle) -> AuditResult:
    eff = bundle.effective()
    findings: list[Finding] = []
    findings += audit_parse(bundle)
    findings += audit_structure(bundle, eff)
    findings += audit_exec(bundle, eff)
    findings += audit_specifiers(bundle, eff)
    findings += audit_service(bundle, eff)
    findings += audit_sandbox(bundle, eff)
    findings += audit_capability(bundle, eff)
    findings += audit_resource(bundle, eff)
    findings += audit_logging(bundle, eff)
    findings += audit_dependency(bundle, eff)
    findings += audit_install(bundle, eff)
    findings += audit_file(bundle, eff)

    counts = {BLOCK: 0, WARN: 0, NOTE: 0, HOLD: 0}
    area_counts: dict[str, int] = {a: 0 for a in AREA_ORDER}
    for f in findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
        area = RULES[f.rule].area
        area_counts[area] = area_counts.get(area, 0) + 1
    score = max(0, 100 - PENALTY[BLOCK] * counts[BLOCK] - PENALTY[WARN] * counts[WARN])
    if counts[BLOCK] or counts[HOLD]:
        verdict = "hold"
    elif counts[WARN]:
        verdict = "warn"
    else:
        verdict = "pass"
    ordered = sorted(findings, key=lambda f: (SEVERITY_ORDER.get(f.severity, 9), f.rule))
    return AuditResult(findings=ordered, score=score, verdict=verdict,
                       counts=counts, area_counts=area_counts)


def compare_audits(before: AuditResult, after: AuditResult) -> dict:
    b_hit = {f.rule for f in before.findings}
    a_hit = {f.rule for f in after.findings}
    resolved = sorted(b_hit - a_hit)
    new = sorted(a_hit - b_hit)
    remaining = sorted(a_hit)
    return {
        "before_score": before.score, "after_score": after.score,
        "before_verdict": before.verdict_ko(), "after_verdict": after.verdict_ko(),
        "resolved": resolved, "new": new, "remaining": remaining,
    }


def sandbox_report(eff: U.Effective) -> dict:
    """systemd-analyze security 처럼 하드닝 지시어를 항목별로 본다."""
    rows: list[dict] = []
    for rule_id, key in SIMPLE_SANDBOX_YES:
        ok, raw = _sandbox_state(eff, rule_id, key, "yes")
        rows.append({"directive": key, "value": raw, "ideal": "yes", "ok": ok})
    for rule_id, key, good in SANDBOX_TABLE:
        ok, raw = _sandbox_state(eff, rule_id, key, good)
        rows.append({"directive": key, "value": raw, "ideal": good, "ok": ok})
    ok_count = sum(1 for r in rows if r["ok"])
    return {"rows": rows, "ok": ok_count, "total": len(rows),
            "exposure_pct": round(100 * (len(rows) - ok_count) / len(rows))}
