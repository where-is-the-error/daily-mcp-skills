"""규칙 배터리 — 규칙 129종이 전부 실제로 걸리는지, 빠진 규칙이 없는지.

규칙 하나당 사례 하나. 깨끗한 유닛(CLEAN_UNIT)을 한 줄씩 바꿔 만든다.
"""

from __future__ import annotations

import pytest

import testkit as K
from systemd_guard import audit, rules

BASE = K.CLEAN_UNIT
EXEC = "ExecStart=/usr/local/bin/webapp --config /etc/webapp/config.toml"


def rep(old: str, new: str, text: str = BASE) -> str:
    return K.replace_line(text, old, new)


def rm(line: str, text: str = BASE) -> str:
    return K.remove_line(text, line)


def A(text: str = BASE, **kw) -> audit.AuditResult:
    return K.audit_text(text, **kw)


def dropin(filename: str = "10-fix.conf", text: str = "[Service]\nPrivateTmp=yes\n",
           folder: str | None = "webapp.service.d") -> audit.AuditResult:
    return K.audit_text(dropins=[(filename, text, folder)])


def masked() -> audit.AuditResult:
    b = K.make_bundle()
    b.masked = True
    return audit.audit_bundle(b)


CASES = {
    # parse
    "parse-empty": lambda: A(""),
    "parse-no-section": lambda: A("Description=x\n[Unit]\nDescription=y\n"),
    "parse-bad-section": lambda: A("[Unit\nDescription=x\n"),
    "parse-unknown-section": lambda: A("[Bogus]\nA=1\n" + BASE),
    "parse-no-equals": lambda: A(rep("Description=Example web app", "Description=Example web app\nBroken line")),
    "parse-empty-key": lambda: A(rep("Description=Example web app", "Description=Example web app\n=value")),
    "parse-unknown-key": lambda: A(rep("Description=Example web app", "Description=Example web app\nUnknownThing=1")),
    "parse-key-case": lambda: A(rep(EXEC, EXEC + "\nexecstart=/bin/true")),
    "parse-bad-boolean": lambda: A(rep("ProtectClock=yes", "ProtectClock=maybe")),
    "parse-bad-timespan": lambda: A(rep("RestartSec=5s", "RestartSec=soon")),
    "parse-bad-size": lambda: A(rep("MemoryMax=512M", "MemoryMax=lots")),
    "parse-duplicate-section": lambda: A(BASE + "\n[Service]\n"),
    "parse-continuation-eof": lambda: A("[Unit]\nDescription=x \\\n"),
    "parse-crlf": lambda: A(BASE.replace("\n", "\r\n")),
    "parse-bom": lambda: A("\ufeff" + BASE),
    "parse-line-too-long": lambda: A(rep("Description=Example web app", "Description=" + "x" * 4200)),

    # structure
    "struct-no-unit-section": lambda: A("[Service]" + BASE.split("[Service]", 1)[1]),
    "struct-no-service-section": lambda: A("[Unit]\nDescription=x\n[Install]\nWantedBy=multi-user.target\n"),
    "struct-no-install-section": lambda: A(BASE.replace("[Install]\nWantedBy=multi-user.target\n", "")),
    "struct-description-missing": lambda: A(rm("Description=Example web app")),
    "struct-documentation-missing": lambda: A(rm("Documentation=https://example.com/docs")),
    "struct-execstart-missing": lambda: A(rm(EXEC)),
    "struct-execstart-only-reset": lambda: A(rep(EXEC, "ExecStart=")),
    "struct-type-unknown": lambda: A(rep("Type=notify", "Type=magic")),
    "struct-multiple-execstart": lambda: A(rep(EXEC, EXEC + "\nExecStart=/usr/local/bin/webapp --again")),
    "struct-install-in-dropin": lambda: dropin(text="[Install]\nWantedBy=graphical.target\n"),
    "struct-unit-name-invalid": lambda: A(name="Bad Name!.service"),

    # exec
    "exec-relative-path": lambda: A(rep(EXEC, "ExecStart=./bin/webapp")),
    "exec-bare-name": lambda: A(rep(EXEC, "ExecStart=webapp --x")),
    "exec-shell-metachar": lambda: A(rep(EXEC, "ExecStart=/bin/echo a && b")),
    "exec-unbalanced-quote": lambda: A(rep(EXEC, "ExecStart=/bin/echo 'a")),
    "exec-prefix-privileged": lambda: A(rep(EXEC, "ExecStart=+/usr/local/bin/webapp")),
    "exec-prefix-ignore-failure": lambda: A(rep(EXEC, "ExecStart=-/usr/local/bin/webapp")),
    "exec-prefix-argv0": lambda: A(rep(EXEC, "ExecStart=@/usr/local/bin/webapp")),
    "exec-shell-wrapper": lambda: A(rep(EXEC, "ExecStart=/bin/sh -c '/usr/local/bin/webapp --x'")),
    "exec-duplicate-command": lambda: A(rep(EXEC, EXEC + "\n" + EXEC)),
    "exec-workingdir-relative": lambda: A(rep("WorkingDirectory=/srv/webapp", "WorkingDirectory=srv/webapp")),
    "exec-rootdirectory-relative": lambda: A(rep("WorkingDirectory=/srv/webapp", "RootDirectory=srv\nWorkingDirectory=/srv/webapp")),
    "exec-envfile-relative": lambda: A(rep("EnvironmentFile=-/etc/webapp/env", "EnvironmentFile=etc/webapp/env")),
    "exec-readwritepath-relative": lambda: A(rep("Environment=NODE_ENV=production", "ReadWritePaths=var/lib/app\nEnvironment=NODE_ENV=production")),
    "exec-argv-empty": lambda: A(rep(EXEC, "ExecStart=-@")),

    # specifier
    "spec-unknown": lambda: A(rep("Description=Example web app", "Description=100% %z")),
    "spec-dangling-percent": lambda: A(rep("Description=Example web app", "Description=done 100%")),
    "spec-template-in-nontemplate": lambda: A(rep(EXEC, "ExecStart=/usr/local/bin/webapp --config /etc/webapp/%i.toml")),

    # service
    "svc-type-missing": lambda: A(rm("Type=notify")),
    "svc-user-missing": lambda: A(rm("Group=webapp", rm("User=webapp"))),
    "svc-user-root": lambda: A(rep("User=webapp", "User=root")),
    "svc-group-missing": lambda: A(rm("Group=webapp")),
    "svc-restart-always": lambda: A(rep("Restart=on-failure", "Restart=always")),
    "svc-restartsec-low": lambda: A(rep("RestartSec=5s", "RestartSec=0.2")),
    "svc-restart-alias": lambda: A(rep("Restart=on-failure", "Restart=yes")),
    "svc-watchdog-without-notify": lambda: A(rep("Type=notify", "Type=simple")),
    "svc-watchdog-too-small": lambda: A(rep("WatchdogSec=30s", "WatchdogSec=2s")),
    "svc-timeoutstart-zero": lambda: A(rep("TimeoutStartSec=30s", "TimeoutStartSec=0")),
    "svc-timeoutstop-zero": lambda: A(rep("TimeoutStopSec=30s", "TimeoutStopSec=0")),
    "svc-timeoutstop-long": lambda: A(rep("TimeoutStopSec=30s", "TimeoutStopSec=600s")),
    "svc-timeoutstop-short": lambda: A(rep("TimeoutStopSec=30s", "TimeoutStopSec=2s")),
    "svc-killmode-process": lambda: A(rep("UMask=0027", "KillMode=process\nUMask=0027")),
    "svc-killmode-none": lambda: A(rep("UMask=0027", "KillMode=none\nUMask=0027")),
    "svc-umask-loose": lambda: A(rep("UMask=0027", "UMask=0002")),
    "svc-environment-secret": lambda: A(rep("Environment=NODE_ENV=production", "Environment=API_KEY=sk-live-abc")),
    "svc-standardinput-tty": lambda: A(rep("StandardOutput=journal", "StandardInput=tty\nStandardOutput=journal")),
    "svc-guessmainpid-forking": lambda: A(rep("UMask=0027", "GuessMainPID=no\nUMask=0027", rep("Type=notify", "Type=forking"))),

    # sandbox
    "sb-no-new-privileges": lambda: A(rm("NoNewPrivileges=yes")),
    "sb-protect-system": lambda: A(rm("ProtectSystem=strict")),
    "sb-protect-home": lambda: A(rm("ProtectHome=yes")),
    "sb-private-tmp": lambda: A(rm("PrivateTmp=yes")),
    "sb-private-devices": lambda: A(rm("PrivateDevices=yes")),
    "sb-protect-kernel-tunables": lambda: A(rm("ProtectKernelTunables=yes")),
    "sb-protect-kernel-modules": lambda: A(rm("ProtectKernelModules=yes")),
    "sb-protect-kernel-logs": lambda: A(rm("ProtectKernelLogs=yes")),
    "sb-protect-control-groups": lambda: A(rm("ProtectControlGroups=yes")),
    "sb-protect-clock": lambda: A(rm("ProtectClock=yes")),
    "sb-protect-hostname": lambda: A(rm("ProtectHostname=yes")),
    "sb-protect-proc": lambda: A(rm("ProtectProc=invisible")),
    "sb-restrict-namespaces": lambda: A(rm("RestrictNamespaces=yes")),
    "sb-restrict-realtime": lambda: A(rm("RestrictRealtime=yes")),
    "sb-restrict-suid-sgid": lambda: A(rm("RestrictSUIDSGID=yes")),
    "sb-lock-personality": lambda: A(rm("LockPersonality=yes")),
    "sb-memory-deny-write-execute": lambda: A(rm("MemoryDenyWriteExecute=yes")),
    "sb-systemcall-architectures": lambda: A(rm("SystemCallArchitectures=native")),
    "sb-systemcall-filter": lambda: A(rm("SystemCallFilter=@system-service")),
    "sb-restrict-address-families": lambda: A(rm("RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6")),
    "sb-device-policy": lambda: A(rm("DevicePolicy=closed")),
    "sb-readwrite-paths-broad": lambda: A(rep("Environment=NODE_ENV=production", "ReadWritePaths=/var\nEnvironment=NODE_ENV=production")),
    "sb-keyring-mode": lambda: A(rm("KeyringMode=private")),
    "sb-private-users": lambda: A(rm("PrivateUsers=yes")),

    # capability
    "cap-bounding-missing": lambda: A(rm("CapabilityBoundingSet=CAP_NET_BIND_SERVICE")),
    "cap-bounding-dangerous": lambda: A(rep("CapabilityBoundingSet=CAP_NET_BIND_SERVICE", "CapabilityBoundingSet=CAP_SYS_ADMIN")),
    "cap-bounding-elevated": lambda: A(rep("CapabilityBoundingSet=CAP_NET_BIND_SERVICE", "CapabilityBoundingSet=CAP_NET_ADMIN")),
    "cap-bounding-unknown": lambda: A(rep("CapabilityBoundingSet=CAP_NET_BIND_SERVICE", "CapabilityBoundingSet=CAP_FLYING")),
    "cap-bounding-negated": lambda: A(rep("CapabilityBoundingSet=CAP_NET_BIND_SERVICE", "CapabilityBoundingSet=~CAP_SYS_ADMIN")),
    "cap-ambient-dangerous": lambda: A(rep("KeyringMode=private", "AmbientCapabilities=CAP_SYS_ADMIN\nKeyringMode=private")),
    "cap-ambient-not-in-bounding": lambda: A(rep("KeyringMode=private", "AmbientCapabilities=CAP_NET_ADMIN\nKeyringMode=private")),
    "cap-ambient-missing-bounding": lambda: A(rep("KeyringMode=private", "AmbientCapabilities=CAP_NET_BIND_SERVICE\nKeyringMode=private", rm("CapabilityBoundingSet=CAP_NET_BIND_SERVICE"))),
    "cap-name-format": lambda: A(rep("CapabilityBoundingSet=CAP_NET_BIND_SERVICE", "CapabilityBoundingSet=NET_BIND_SERVICE")),

    # resource
    "res-memory-max-missing": lambda: A(rm("MemoryMax=512M")),
    "res-memory-high-gt-max": lambda: A(rep("MemoryHigh=384M", "MemoryHigh=1G")),
    "res-tasksmax-infinite": lambda: A(rep("TasksMax=128", "TasksMax=infinity")),
    "res-limitnofile-missing": lambda: A(rm("LimitNOFILE=4096")),
    "res-limitnofile-low": lambda: A(rep("LimitNOFILE=4096", "LimitNOFILE=512")),
    "res-limitcore-unlimited": lambda: A(rep("LimitCORE=0", "LimitCORE=infinity")),
    "res-startlimit-interval-zero": lambda: A(rep("StartLimitIntervalSec=300", "StartLimitIntervalSec=0")),
    "res-cpuweight-range": lambda: A(rep("CPUWeight=100", "CPUWeight=0")),
    "res-oompolicy-continue": lambda: A(rep("UMask=0027", "OOMPolicy=continue\nUMask=0027")),

    # logging
    "log-stdout-null": lambda: A(rep("StandardOutput=journal", "StandardOutput=null")),
    "log-stderr-inherit": lambda: A(rep("StandardError=journal", "StandardError=inherit")),
    "log-syslogidentifier-missing": lambda: A(rm("SyslogIdentifier=webapp")),
    "log-levelmax-quiet": lambda: A(rep("SyslogIdentifier=webapp", "LogLevelMax=err\nSyslogIdentifier=webapp")),
    "log-stdout-syslog-legacy": lambda: A(rep("StandardOutput=journal", "StandardOutput=syslog")),
    "log-stdout-inherit": lambda: A(rep("StandardOutput=journal", "StandardOutput=inherit")),
    "log-syslogidentifier-invalid": lambda: A(rep("SyslogIdentifier=webapp", "SyslogIdentifier=my app!")),

    # dependency
    "dep-requires-no-after": lambda: A(rep("Wants=network-online.target", "Requires=db.service")),
    "dep-wants-no-after": lambda: A(rm("After=network-online.target")),
    "dep-after-and-before": lambda: A(rep("After=network-online.target", "After=network-online.target\nBefore=network-online.target")),
    "dep-self-reference": lambda: A(rep("After=network-online.target", "After=webapp.service")),
    "dep-default-dependencies-no": lambda: A(rep("Wants=network-online.target", "Wants=network-online.target\nDefaultDependencies=no")),
    "dep-network-target-only": lambda: A(rep("After=network-online.target", "After=network.target")),

    # install
    "inst-wantedby-missing": lambda: A(rep("WantedBy=multi-user.target", "Also=other.service")),
    "inst-requiredby-used": lambda: A(rep("WantedBy=multi-user.target", "RequiredBy=multi-user.target")),
    "inst-wantedby-not-target": lambda: A(rep("WantedBy=multi-user.target", "WantedBy=webapp.service")),
    "inst-template-no-default-instance": lambda: A(name="worker@.service"),

    # file
    "file-world-writable": lambda: A(mode=0o666),
    "file-group-writable": lambda: A(mode=0o664),
    "file-executable": lambda: A(mode=0o755),
    "file-mode-unusual": lambda: A(mode=0o600),
    "file-dropin-not-conf": lambda: dropin(filename="notes.txt"),
    "file-dropin-dir-mismatch": lambda: dropin(folder="other.service.d"),
    "file-masked": masked,
}


def test_every_rule_has_a_case():
    assert set(CASES) == set(rules.RULES), (set(rules.RULES) - set(CASES), set(CASES) - set(rules.RULES))


@pytest.mark.parametrize("rule_id", sorted(rules.RULES))
def test_rule_fires_from_its_case(rule_id: str):
    result = CASES[rule_id]()
    assert rule_id in result.rules_hit, (
        f"{rule_id} 가 안 걸렸다 — 걸린 규칙: {sorted(result.rules_hit)}")


def test_battery_ids_are_registered_rules():
    assert all(rule_id in rules.RULES for rule_id in CASES)


def test_clean_unit_hits_none():
    result = A()
    assert result.rules_hit == set()
    assert result.score == 100 and result.verdict == "pass"
