"""고치기 — 원본은 건드리지 않고 drop-in(또는 새 유닛 파일)을 써서 다시 잰다."""

from __future__ import annotations

import math
import os
from pathlib import Path

from . import audit as audit_mod
from . import bundle as bundle_mod
from . import unitfile as U
from .rules import RULES

ALLOWED_SUFFIXES = (".conf", ".service", ".txt", ".unit")

HARDENING = [
    ("NoNewPrivileges", "yes"),
    ("ProtectSystem", "strict"),
    ("ProtectHome", "yes"),
    ("PrivateTmp", "yes"),
    ("PrivateDevices", "yes"),
    ("ProtectKernelTunables", "yes"),
    ("ProtectKernelModules", "yes"),
    ("ProtectKernelLogs", "yes"),
    ("ProtectControlGroups", "yes"),
    ("ProtectClock", "yes"),
    ("ProtectHostname", "yes"),
    ("ProtectProc", "invisible"),
    ("RestrictNamespaces", "yes"),
    ("RestrictRealtime", "yes"),
    ("RestrictSUIDSGID", "yes"),
    ("LockPersonality", "yes"),
    ("MemoryDenyWriteExecute", "yes"),
    ("SystemCallArchitectures", "native"),
    ("SystemCallFilter", "@system-service"),
    ("RestrictAddressFamilies", "AF_UNIX AF_INET AF_INET6"),
    ("DevicePolicy", "closed"),
    ("KeyringMode", "private"),
    ("PrivateUsers", "yes"),
]

HUMAN_RULES = {
    "parse-no-section", "parse-bad-section", "parse-no-equals", "parse-empty-key",
    "parse-unknown-section", "parse-unknown-key", "parse-key-case", "parse-bad-boolean",
    "parse-bad-timespan", "parse-bad-size", "exec-relative-path", "exec-bare-name", "exec-shell-metachar",
    "exec-unbalanced-quote", "exec-prefix-privileged", "exec-prefix-ignore-failure",
    "exec-shell-wrapper", "exec-duplicate-command", "exec-workingdir-relative",
    "exec-rootdirectory-relative", "exec-envfile-relative",
    "exec-readwritepath-relative", "exec-argv-empty", "svc-watchdog-without-notify",
    "svc-standardinput-tty", "svc-guessmainpid-forking", "svc-environment-secret",
    "cap-ambient-dangerous", "cap-ambient-not-in-bounding", "cap-ambient-missing-bounding",
    "cap-name-format", "cap-bounding-unknown", "res-memory-high-gt-max",
    "sb-readwrite-paths-broad", "dep-requires-no-after", "dep-wants-no-after",
    "dep-after-and-before", "dep-self-reference", "dep-default-dependencies-no",
    "dep-network-target-only", "inst-wantedby-missing", "inst-requiredby-used",
    "inst-wantedby-not-target", "inst-template-no-default-instance",
    "struct-install-in-dropin", "struct-unit-name-invalid", "struct-type-unknown",
    "struct-multiple-execstart", "struct-execstart-missing", "struct-execstart-only-reset",
    "spec-unknown", "spec-dangling-percent", "spec-template-in-nontemplate",
    "file-world-writable", "file-group-writable", "file-mode-unusual", "file-masked",
    "file-dropin-not-conf", "file-dropin-dir-mismatch",
}


def _safe_env_tokens(eff: U.Effective) -> list[str]:
    """Environment= 에서 비밀로 보이는 항목을 뺀 나머지 (값은 출력하지 않는다)."""
    safe: list[str] = []
    for d in eff.items("Environment"):
        for token in audit_mod._split_words(d.value):
            if "=" not in token:
                continue
            name, val = token.split("=", 1)
            if audit_mod.SECRET_NAME_RE.search(name) or audit_mod.SECRET_VALUE_RE.match(val):
                continue
            safe.append(token)
    return safe


def _has_secret_env(eff: U.Effective) -> bool:
    for d in eff.items("Environment"):
        for token in audit_mod._split_words(d.value):
            if "=" not in token:
                continue
            name, val = token.split("=", 1)
            if audit_mod.SECRET_NAME_RE.search(name) or audit_mod.SECRET_VALUE_RE.match(val):
                return True
    return False


def _safe_caps(eff: U.Effective) -> list[str]:
    out: list[str] = []
    for word in eff.words("CapabilityBoundingSet"):
        w = word.lstrip("~").upper()
        if not w.startswith("CAP_") or w not in audit_mod.KNOWN_CAPS:
            continue
        if w in audit_mod.DANGEROUS_CAPS or w in audit_mod.ELEVATED_CAPS:
            continue
        if w not in out:
            out.append(w)
    return out


def build_dropin(bundle: bundle_mod.Bundle, result: audit_mod.AuditResult,
                 user: str | None = None, group: str | None = None,
                 memory_max: str = "512M", deny_write_execute: bool = True) -> tuple[str, list[str]]:
    """고칠 수 있는 것만 모은 drop-in 텍스트. 사람이 정해야 하는 값은 인자로 받는다."""
    eff = bundle.effective()
    hit = result.rules_hit
    name = bundle.resolved_unit_name()
    un = U.parse_unit_name(name)
    lines: list[str] = [
        f"# systemd-guard — {name} 하드닝 drop-in (Day 38)",
        "# 원본 유닛은 건드리지 않는다. 이 파일을 <유닛이름>.d/99-systemd-guard.conf 로 두세요.",
        "# 사람이 확인할 것: 계정(User/Group) · MemoryMax 값 · JIT 앱이면 MemoryDenyWriteExecute=no",
        "[Service]",
    ]
    auto: list[str] = []

    def add(key: str, value: str) -> None:
        lines.append(f"{key}={value}")
        auto.append(f"{key}={value}")

    # 계정
    if user:
        if hit & {"svc-user-missing", "svc-user-root", "spec-template-in-nontemplate"}:
            add("User", user)
        elif eff.get("User") != user and (hit & {"svc-user-missing", "svc-user-root"}):
            add("User", user)
    if group:
        if "svc-group-missing" in hit or (user and not eff.get("Group")):
            add("Group", group)
    elif user and "svc-group-missing" in hit:
        add("Group", user)

    # 수명
    if hit & {"svc-restart-always", "svc-restart-alias"}:
        add("Restart", "on-failure")
    if "svc-restartsec-low" in hit:
        add("RestartSec", "5s")
    if "svc-timeoutstart-zero" in hit:
        add("TimeoutStartSec", "30s")
    if hit & {"svc-timeoutstop-zero", "svc-timeoutstop-long", "svc-timeoutstop-short"}:
        add("TimeoutStopSec", "30s")
    if hit & {"svc-killmode-none", "svc-killmode-process"}:
        add("KillMode", "control-group")
    if "svc-umask-loose" in hit:
        add("UMask", "0027")

    # 로그
    if hit & {"log-stdout-null", "log-stdout-syslog-legacy", "log-stdout-inherit"}:
        add("StandardOutput", "journal")
    if "log-syslogidentifier-missing" in hit or "log-syslogidentifier-invalid" in hit:
        add("SyslogIdentifier", un.prefix[:40])
    if "log-levelmax-quiet" in hit:
        add("LogLevelMax", "notice")

    # 비밀 Environment → 비우고 안전한 항목만 다시
    if _has_secret_env(eff):
        lines.append("Environment=")
        auto.append("Environment= (비밀 항목 제거)")
        safe = _safe_env_tokens(eff)
        if safe:
            add("Environment", " ".join(safe))
        add("EnvironmentFile", "-" + f"/etc/{un.prefix}/env")

    # 자원
    if "res-memory-max-missing" in hit and memory_max:
        add("MemoryMax", memory_max)
    if "res-tasksmax-infinite" in hit:
        add("TasksMax", "512")
    if "res-limitnofile-missing" in hit or "res-limitnofile-low" in hit:
        add("LimitNOFILE", "4096")
    if "res-limitcore-unlimited" in hit:
        add("LimitCORE", "0")
    if "res-startlimit-interval-zero" in hit:
        add("StartLimitIntervalSec", "300")
    if "res-cpuweight-range" in hit:
        add("CPUWeight", "100")

    # capability — 누적 목록이므로 빈 줄로 먼저 비운다
    if hit & {"cap-bounding-missing", "cap-bounding-dangerous", "cap-bounding-elevated",
              "cap-bounding-unknown", "cap-bounding-negated"}:
        lines.append("CapabilityBoundingSet=")
        auto.append("CapabilityBoundingSet= (비우기)")
        safe = _safe_caps(eff)
        if safe:
            add("CapabilityBoundingSet", " ".join(safe))

    # 샌드박스
    for key, value in HARDENING:
        if key == "MemoryDenyWriteExecute" and not deny_write_execute:
            continue
        rule_id = _hardening_rule(key)
        if rule_id in hit or not eff.has(key):
            if rule_id in hit:
                add(key, value)
    return "\n".join(lines) + "\n", auto


def _hardening_rule(key: str) -> str | None:
    mapping = {
        "NoNewPrivileges": "sb-no-new-privileges", "ProtectSystem": "sb-protect-system",
        "ProtectHome": "sb-protect-home", "PrivateTmp": "sb-private-tmp",
        "PrivateDevices": "sb-private-devices",
        "ProtectKernelTunables": "sb-protect-kernel-tunables",
        "ProtectKernelModules": "sb-protect-kernel-modules",
        "ProtectKernelLogs": "sb-protect-kernel-logs",
        "ProtectControlGroups": "sb-protect-control-groups",
        "ProtectClock": "sb-protect-clock", "ProtectHostname": "sb-protect-hostname",
        "ProtectProc": "sb-protect-proc", "RestrictNamespaces": "sb-restrict-namespaces",
        "RestrictRealtime": "sb-restrict-realtime",
        "RestrictSUIDSGID": "sb-restrict-suid-sgid", "LockPersonality": "sb-lock-personality",
        "MemoryDenyWriteExecute": "sb-memory-deny-write-execute",
        "SystemCallArchitectures": "sb-systemcall-architectures",
        "SystemCallFilter": "sb-systemcall-filter",
        "RestrictAddressFamilies": "sb-restrict-address-families",
        "DevicePolicy": "sb-device-policy", "KeyringMode": "sb-keyring-mode",
        "PrivateUsers": "sb-private-users",
    }
    return mapping.get(key)


def _dropin_name(bundle: bundle_mod.Bundle) -> str:
    return "99-systemd-guard.conf"


def reaudit_with_dropin(bundle: bundle_mod.Bundle, text: str) -> audit_mod.AuditResult:
    """원본 묶음을 건드리지 않고 drop-in 텍스트를 얹어 다시 잰다."""
    clone = _clone_bundle(bundle)
    bundle_mod.load_dropin_text(clone, text, filename=_dropin_name(bundle),
                                folder=f"{bundle.unit_name}.d", source="<제안 drop-in>")
    return audit_mod.audit_bundle(clone)


def _clone_bundle(bundle: bundle_mod.Bundle) -> bundle_mod.Bundle:
    clone = bundle_mod.Bundle(unit_name=bundle.unit_name, name_explicit=True)
    clone.main = bundle.main
    clone.dropins = list(bundle.dropins)
    clone.mode = None
    clone.masked = bundle.masked
    clone.instance = bundle.instance
    clone.context = dict(bundle.context)
    return clone


def write_hardened_dropin(bundle: bundle_mod.Bundle, result: audit_mod.AuditResult,
                          path: str | Path, user: str | None = None, group: str | None = None,
                          memory_max: str = "512M", deny_write_execute: bool = True,
                          overwrite: bool = False) -> dict:
    target = Path(path).expanduser()
    if target.suffix not in ALLOWED_SUFFIXES:
        raise ValueError("출력은 .conf · .service · .txt 로 주세요")
    if target.exists() and not overwrite:
        raise FileExistsError(f"{target} 가 이미 있습니다 — 덮어쓰지 않습니다")
    if target.exists() and target.suffix in (".service",) and bundle.main is not None:
        try:
            if target.resolve() == Path(bundle.main.source).resolve():
                raise ValueError("원본 유닛 파일은 덮어쓰지 않습니다")
        except OSError:
            pass
    text, auto = build_dropin(bundle, result, user=user, group=group,
                              memory_max=memory_max, deny_write_execute=deny_write_execute)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    after = reaudit_with_dropin(bundle, text)
    return {"path": str(target), "text": text, "auto": auto, "before": result, "after": after}


def build_hardened_unit(bundle: bundle_mod.Bundle, result: audit_mod.AuditResult,
                        user: str | None = None, group: str | None = None,
                        memory_max: str = "512M", deny_write_execute: bool = True) -> tuple[str, list[str]]:
    """유효 설정을 새 유닛 파일 하나로 다시 쓴다. 원본은 건드리지 않는다."""
    eff = bundle.effective()
    hit = result.rules_hit
    name = bundle.resolved_unit_name()

    # drop-in 텍스트에서 값을 뽑아 덮어쓸 지시어로 쓴다
    dropin_text, auto = build_dropin(bundle, result, user=user, group=group,
                                     memory_max=memory_max, deny_write_execute=deny_write_execute)
    overrides: dict[str, list[str]] = {}
    for line in dropin_text.splitlines():
        if not line or line.startswith("#") or line.startswith("["):
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        overrides.setdefault(key, []).append(value)

    # 원본 유닛의 섹션·키 순서를 유지한다
    sections: list[str] = []
    order: dict[str, list[str]] = {}
    files = bundle.all_files()
    for parsed in files:
        for d in parsed.directives:
            if not d.known or (d.section == "Install" and parsed.kind == "dropin"):
                continue
            if d.section not in order:
                order[d.section] = []
                sections.append(d.section)
            if d.key not in order[d.section]:
                order[d.section].append(d.key)
    for key in overrides:
        if "Service" not in order:
            order["Service"] = []
            sections.append("Service")
        if key not in order["Service"]:
            order["Service"].append(key)

    lines: list[str] = [
        f"# systemd-guard — {name} 새 유닛 파일 (원본은 그대로 둡니다) · Day 38",
    ]
    list_keys = U.LIST_KEYS
    for section in sections:
        lines.append(f"[{section}]")
        for key in order[section]:
            if section == "Service" and key in overrides and key not in list_keys:
                value = overrides[key][-1]
                lines.append(f"{key}={value}")
                continue
            if key in list_keys:
                if key == "Environment" and section == "Service" and _has_secret_env(eff):
                    safe = _safe_env_tokens(eff)
                    if safe:
                        lines.append("Environment=" + " ".join(safe))
                    continue
                if key == "CapabilityBoundingSet" and section == "Service" and overrides.get("CapabilityBoundingSet"):
                    vals = [v for v in overrides["CapabilityBoundingSet"] if v]
                    if vals:
                        lines.append("CapabilityBoundingSet=" + " ".join(vals))
                    else:
                        lines.append("CapabilityBoundingSet=")
                    continue
                if section == "Service" and key in overrides:
                    for v in overrides[key]:
                        if v.strip():
                            lines.append(f"{key}={v}")
                    continue
                items = [d.value for d in eff.items(key) if d.value.strip()]
                for v in items:
                    lines.append(f"{key}={v}")
            else:
                val = eff.get(key)
                if val is None or not str(val).strip():
                    continue
                if section == "Service" and key in overrides:
                    val = overrides[key][-1]
                lines.append(f"{key}={val}")
        lines.append("")
    text = "\n".join(lines).rstrip() + "\n"
    return text, auto


def write_hardened_unit(bundle: bundle_mod.Bundle, result: audit_mod.AuditResult,
                        path: str | Path, user: str | None = None, group: str | None = None,
                        memory_max: str = "512M", deny_write_execute: bool = True,
                        overwrite: bool = False) -> dict:
    target = Path(path).expanduser()
    if target.suffix not in ALLOWED_SUFFIXES:
        raise ValueError("출력은 .service · .conf · .txt 로 주세요")
    if target.exists() and not overwrite:
        raise FileExistsError(f"{target} 가 이미 있습니다 — 덮어쓰지 않습니다")
    if bundle.main is not None:
        try:
            if target.resolve() == Path(bundle.main.source).resolve():
                raise ValueError("원본 유닛 파일은 덮어쓰지 않습니다")
        except OSError:
            pass
    text, auto = build_hardened_unit(bundle, result, user=user, group=group,
                                     memory_max=memory_max, deny_write_execute=deny_write_execute)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    clone = bundle_mod.Bundle(unit_name=bundle.unit_name, name_explicit=True)
    clone.instance = bundle.instance
    clone.context = dict(bundle.context)
    bundle_mod.load_unit_text(clone, text, source=str(target))
    after = audit_mod.audit_bundle(clone)
    return {"path": str(target), "text": text, "auto": auto, "before": result, "after": after}


def harden_plan(bundle: bundle_mod.Bundle, result: audit_mod.AuditResult) -> dict:
    """안전한 순서와 자동/사람 몫을 나눈다."""
    hit = result.rules_hit
    auto_rules = sorted(r for r in hit if r not in HUMAN_RULES)
    human_rules = sorted(r for r in hit if r in HUMAN_RULES)
    steps = [
        "① 백업 — 원본 유닛과 drop-in 폴더를 복사해 둔다",
        "② 새 drop-in 작성 — write_hardened_dropin 으로 <유닛>.d/99-systemd-guard.conf (원본 불변)",
        "③ 다시 읽어 채점 — compare_audits 로 before/after 와 남은 규칙 확인",
        "④ 검증 — systemd-analyze verify <유닛> (이 도구 밖 · 실제 systemd 필요)",
        "⑤ 적용 — systemctl daemon-reload && systemctl restart <유닛>",
        "⑥ 실제 확인 — systemctl status · journalctl -u <유닛> (이 도구 밖)",
    ]
    return {
        "auto_rules": auto_rules,
        "human_rules": human_rules,
        "auto_count": len(auto_rules),
        "human_count": len(human_rules),
        "steps": steps,
        "human_titles": [RULES[r].title for r in human_rules],
    }
