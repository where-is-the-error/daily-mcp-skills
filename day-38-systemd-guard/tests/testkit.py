"""테스트 도구 — 규칙을 하나도 안 건드리는 깨끗한 유닛과 짧은 감사 helper."""

from __future__ import annotations

from systemd_guard import audit, bundle as bundle_mod

CLEAN_UNIT = """[Unit]
Description=Example web app
Documentation=https://example.com/docs
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=300
StartLimitBurst=5

[Service]
Type=notify
User=webapp
Group=webapp
WorkingDirectory=/srv/webapp
ExecStart=/usr/local/bin/webapp --config /etc/webapp/config.toml
ExecReload=/bin/kill -HUP $MAINPID
Restart=on-failure
RestartSec=5s
TimeoutStartSec=30s
TimeoutStopSec=30s
WatchdogSec=30s
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectClock=yes
ProtectHostname=yes
ProtectProc=invisible
RestrictNamespaces=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes
MemoryDenyWriteExecute=yes
SystemCallArchitectures=native
SystemCallFilter=@system-service
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
DevicePolicy=closed
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
KeyringMode=private
PrivateUsers=yes
MemoryMax=512M
MemoryHigh=384M
TasksMax=128
LimitNOFILE=4096
LimitCORE=0
CPUWeight=100
UMask=0027
EnvironmentFile=-/etc/webapp/env
Environment=NODE_ENV=production
StandardOutput=journal
StandardError=journal
SyslogIdentifier=webapp

[Install]
WantedBy=multi-user.target
"""


def make_bundle(text: str = CLEAN_UNIT, name: str = "webapp.service", mode: int | None = None,
                dropins: list[tuple[str, str, str | None]] | None = None,
                instance: str | None = None) -> bundle_mod.Bundle:
    b = bundle_mod.Bundle()
    bundle_mod.load_unit_text(b, text, name=name)
    if mode is not None:
        b.mode = mode
    if instance is not None:
        b.instance = instance
    for filename, drop_text, folder in dropins or []:
        bundle_mod.load_dropin_text(b, drop_text, filename=filename, folder=folder)
    return b


def audit_text(text: str = CLEAN_UNIT, name: str = "webapp.service", mode: int | None = None,
               dropins: list[tuple[str, str, str | None]] | None = None,
               instance: str | None = None) -> audit.AuditResult:
    return audit.audit_bundle(make_bundle(text, name, mode, dropins, instance))


def clean_bundle(**kwargs) -> bundle_mod.Bundle:
    return make_bundle(**kwargs)


def rules_of(text: str = CLEAN_UNIT, **kwargs) -> set[str]:
    return audit_text(text, **kwargs).rules_hit


def replace_line(text: str, old: str, new: str) -> str:
    assert old in text, f"없는 줄: {old!r}"
    return text.replace(old, new, 1)


def remove_line(text: str, line: str) -> str:
    assert line in text, f"없는 줄: {line!r}"
    out = []
    for row in text.splitlines():
        if row == line:
            continue
        out.append(row)
    return "\n".join(out) + "\n"
