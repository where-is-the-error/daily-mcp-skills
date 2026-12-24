"""감사 엔진 테스트 — 점수·판정·영역별 측정·보고서."""

from __future__ import annotations

import testkit as K
from systemd_guard import audit, bundle as B, report, rules
from systemd_guard import unitfile as U


def test_clean_unit_passes_with_zero_findings():
    result = K.audit_text()
    assert result.findings == []
    assert result.score == 100 and result.verdict == "pass"
    assert result.summary_line() == "점수 100/100 · 판정 통과 (막음 0 · 주의 0 · 참고 0 · 확인 0)"


def test_score_and_verdict_arithmetic():
    warn = K.audit_text(K.replace_line(K.CLEAN_UNIT, "ProtectHome=yes", "ProtectHome=no"))
    assert warn.score == 92 and warn.verdict == "warn" and len(warn.warns) == 1

    block = K.audit_text(K.replace_line(K.CLEAN_UNIT, "User=webapp", "User=root"))
    assert block.score == 75 and block.verdict == "hold" and len(block.blocks) == 1

    many = K.audit_text("\n".join([
        "[Service]", "Type=simple", "ExecStart=/bin/true", "User=root", "KillMode=none",
        "MemoryMax=1M", "MemoryHigh=2M", "CPUWeight=0", "StandardOutput=null"]))
    assert many.score == 0 and many.verdict == "hold"


def test_note_keeps_pass():
    text = K.remove_line(K.CLEAN_UNIT, "Documentation=https://example.com/docs")
    result = K.audit_text(text)
    assert result.score == 100 and result.verdict == "pass"
    assert "struct-documentation-missing" in result.rules_hit


def test_findings_carry_rule_metadata_and_location():
    text = K.replace_line(K.CLEAN_UNIT, "RestartSec=5s", "RestartSec=0.2")
    result = K.audit_text(text)
    f = next(f for f in result.findings if f.rule == "svc-restartsec-low")
    assert f.severity == "block" and f.file == "webapp.service" and f.line and f.title
    assert result.as_dict()["counts"]["block"] == 1


def test_sandbox_accepts_alternate_good_values():
    text = K.replace_line(K.CLEAN_UNIT, "ProtectSystem=strict", "ProtectSystem=full")
    text = K.replace_line(text, "PrivateTmp=yes", "PrivateTmp=disconnected")
    assert K.audit_text(text).findings == []


def test_sandbox_reports_weak_values():
    text = K.replace_line(K.CLEAN_UNIT, "ProtectSystem=strict", "ProtectSystem=no")
    text = K.replace_line(text, "DevicePolicy=closed", "DevicePolicy=auto")
    text = K.replace_line(text, "SystemCallArchitectures=native", "SystemCallArchitectures=x86-64")
    got = K.rules_of(text)
    assert {"sb-protect-system", "sb-device-policy", "sb-systemcall-architectures"} <= got


def test_sandbox_report_shape():
    b = K.clean_bundle()
    rep = audit.sandbox_report(b.effective())
    assert rep["ok"] == rep["total"] == 23 and rep["exposure_pct"] == 0
    b2 = K.make_bundle("[Service]\nType=simple\nExecStart=/bin/true\nUser=app\nGroup=app\n")
    rep2 = audit.sandbox_report(b2.effective())
    assert rep2["ok"] == 0 and rep2["exposure_pct"] == 100


def test_readwrite_paths_broad():
    text = K.replace_line(K.CLEAN_UNIT, "Environment=NODE_ENV=production",
                          "ReadWritePaths=/var /srv/webapp\nEnvironment=NODE_ENV=production")
    result = K.audit_text(text)
    assert "sb-readwrite-paths-broad" in result.rules_hit
    detail = next(f.detail for f in result.findings if f.rule == "sb-readwrite-paths-broad")
    assert "/var" in detail


def test_capability_rules():
    base = K.CLEAN_UNIT
    neg = K.replace_line(base, "CapabilityBoundingSet=CAP_NET_BIND_SERVICE", "CapabilityBoundingSet=~CAP_SYS_ADMIN")
    assert "cap-bounding-negated" in K.rules_of(neg)

    unknown = K.replace_line(base, "CapabilityBoundingSet=CAP_NET_BIND_SERVICE", "CapabilityBoundingSet=CAP_FLYING")
    assert "cap-bounding-unknown" in K.rules_of(unknown)

    fmt = K.replace_line(base, "CapabilityBoundingSet=CAP_NET_BIND_SERVICE", "CapabilityBoundingSet=NET_BIND_SERVICE")
    assert "cap-name-format" in K.rules_of(fmt)

    elevated = K.replace_line(base, "CapabilityBoundingSet=CAP_NET_BIND_SERVICE", "CapabilityBoundingSet=CAP_NET_ADMIN")
    assert "cap-bounding-elevated" in K.rules_of(elevated)

    ambient = K.replace_line(K.remove_line(base, "CapabilityBoundingSet=CAP_NET_BIND_SERVICE"),
                             "KeyringMode=private", "AmbientCapabilities=CAP_NET_BIND_SERVICE\nKeyringMode=private")
    got = K.rules_of(ambient)
    assert {"cap-bounding-missing", "cap-ambient-missing-bounding"} <= got

    outside = K.replace_line(base, "KeyringMode=private",
                             "AmbientCapabilities=CAP_NET_ADMIN\nKeyringMode=private")
    assert "cap-ambient-not-in-bounding" in K.rules_of(outside)

    adanger = K.replace_line(base, "CapabilityBoundingSet=CAP_NET_BIND_SERVICE",
                             "CapabilityBoundingSet=CAP_SYS_ADMIN\nAmbientCapabilities=CAP_SYS_ADMIN")
    assert "cap-ambient-dangerous" in K.rules_of(adanger)


def test_resource_rules():
    base = K.CLEAN_UNIT
    assert "res-memory-high-gt-max" in K.rules_of(
        K.replace_line(base, "MemoryHigh=384M", "MemoryHigh=1G"))
    assert "res-tasksmax-infinite" in K.rules_of(
        K.replace_line(base, "TasksMax=128", "TasksMax=infinity"))
    assert "res-limitnofile-low" in K.rules_of(
        K.replace_line(base, "LimitNOFILE=4096", "LimitNOFILE=512"))
    assert "res-limitcore-unlimited" in K.rules_of(
        K.replace_line(base, "LimitCORE=0", "LimitCORE=infinity"))
    assert "res-startlimit-interval-zero" in K.rules_of(
        K.replace_line(base, "StartLimitIntervalSec=300", "StartLimitIntervalSec=0"))
    assert "res-cpuweight-range" in K.rules_of(
        K.replace_line(base, "CPUWeight=100", "CPUWeight=0"))
    assert "res-oompolicy-continue" in K.rules_of(
        K.replace_line(base, "UMask=0027", "OOMPolicy=continue\nUMask=0027"))


def test_logging_rules():
    base = K.CLEAN_UNIT
    assert "log-stdout-null" in K.rules_of(K.replace_line(base, "StandardOutput=journal", "StandardOutput=null"))
    assert "log-stdout-syslog-legacy" in K.rules_of(K.replace_line(base, "StandardOutput=journal", "StandardOutput=syslog"))
    assert "log-stdout-inherit" in K.rules_of(K.replace_line(base, "StandardOutput=journal", "StandardOutput=inherit"))
    assert "log-stderr-inherit" in K.rules_of(K.replace_line(base, "StandardError=journal", "StandardError=inherit"))
    assert "log-levelmax-quiet" in K.rules_of(K.replace_line(base, "SyslogIdentifier=webapp", "LogLevelMax=err\nSyslogIdentifier=webapp"))
    assert "log-syslogidentifier-invalid" in K.rules_of(K.replace_line(base, "SyslogIdentifier=webapp", "SyslogIdentifier=my app!"))


def test_dependency_rules():
    base = K.CLEAN_UNIT
    assert "dep-requires-no-after" in K.rules_of(
        K.replace_line(base, "Wants=network-online.target", "Requires=db.service"))
    assert "dep-wants-no-after" in K.rules_of(
        K.remove_line(base, "After=network-online.target"))
    assert "dep-after-and-before" in K.rules_of(
        K.replace_line(base, "After=network-online.target", "After=network-online.target\nBefore=network-online.target"))
    assert "dep-self-reference" in K.rules_of(
        K.replace_line(base, "After=network-online.target", "After=webapp.service"))
    assert "dep-default-dependencies-no" in K.rules_of(
        K.replace_line(base, "Wants=network-online.target", "Wants=network-online.target\nDefaultDependencies=no"))
    assert "dep-network-target-only" in K.rules_of(
        K.replace_line(base, "After=network-online.target", "After=network.target"))


def test_install_rules():
    base = K.CLEAN_UNIT
    assert "inst-wantedby-missing" in K.rules_of(
        K.replace_line(base, "WantedBy=multi-user.target", "Also=other.service"))
    assert "inst-requiredby-used" in K.rules_of(
        K.replace_line(base, "WantedBy=multi-user.target", "RequiredBy=multi-user.target"))
    assert "inst-wantedby-not-target" in K.rules_of(
        K.replace_line(base, "WantedBy=multi-user.target", "WantedBy=webapp.service"))
    tmpl = base.replace("[Install]\nWantedBy=multi-user.target", "[Install]\nWantedBy=multi-user.target")
    assert "inst-template-no-default-instance" in K.rules_of(tmpl, name="worker@.service")


def test_file_rules_and_masked():
    assert "file-world-writable" in K.rules_of(mode=0o666)
    assert "file-group-writable" in K.rules_of(mode=0o664)
    assert "file-executable" in K.rules_of(mode=0o755)
    assert "file-mode-unusual" in K.rules_of(mode=0o600)
    assert K.audit_text(mode=0o644).findings == []
    b = K.make_bundle()
    b.masked = True
    assert "file-masked" in audit.audit_bundle(b).rules_hit


def test_dropin_file_rules():
    got = K.rules_of(dropins=[("notes.txt", "[Service]\nPrivateTmp=yes\n", "webapp.service.d")])
    assert "file-dropin-not-conf" in got
    got2 = K.rules_of(dropins=[("10-fix.conf", "[Service]\nPrivateTmp=yes\n", "other.service.d")])
    assert "file-dropin-dir-mismatch" in got2
    got3 = K.rules_of(dropins=[("10-fix.conf", "[Install]\nWantedBy=graphical.target\n", "webapp.service.d")])
    assert "struct-install-in-dropin" in got3


def test_specifier_rules_through_audit():
    base = K.CLEAN_UNIT
    assert "spec-unknown" in K.rules_of(K.replace_line(base, "Description=Example web app", "Description=100% %z"))
    assert "spec-dangling-percent" in K.rules_of(K.replace_line(base, "Description=Example web app", "Description=done 100%"))
    assert "spec-template-in-nontemplate" in K.rules_of(
        K.replace_line(base, "ExecStart=/usr/local/bin/webapp --config /etc/webapp/config.toml",
                       "ExecStart=/usr/local/bin/webapp --config /etc/webapp/%i.toml"))
    t = K.replace_line(base, "ExecStart=/usr/local/bin/webapp --config /etc/webapp/config.toml",
                       "ExecStart=/usr/local/bin/webapp --config /etc/webapp/%i.toml")
    assert "spec-template-in-nontemplate" not in K.rules_of(t, name="webapp@eu.service", instance="eu")


def test_exec_rules_through_audit():
    base = K.CLEAN_UNIT
    old = "ExecStart=/usr/local/bin/webapp --config /etc/webapp/config.toml"
    assert "exec-relative-path" in K.rules_of(K.replace_line(base, old, "ExecStart=./bin/webapp"))
    assert "exec-bare-name" in K.rules_of(K.replace_line(base, old, "ExecStart=webapp --x"))
    assert "exec-shell-metachar" in K.rules_of(K.replace_line(base, old, "ExecStart=/bin/echo a && b"))
    assert "exec-unbalanced-quote" in K.rules_of(K.replace_line(base, old, "ExecStart=/bin/echo 'a"))
    assert "exec-prefix-privileged" in K.rules_of(K.replace_line(base, old, "ExecStart=+/usr/local/bin/webapp"))
    assert "exec-prefix-ignore-failure" in K.rules_of(K.replace_line(base, old, "ExecStart=-/usr/local/bin/webapp"))
    assert "exec-prefix-argv0" in K.rules_of(K.replace_line(base, old, "ExecStart=@/usr/local/bin/webapp"))
    assert "exec-shell-wrapper" in K.rules_of(K.replace_line(base, old, "ExecStart=/bin/sh -c '/usr/local/bin/webapp --x'"))
    assert "exec-argv-empty" in K.rules_of(K.replace_line(base, old, "ExecStart=-@"))
    assert "exec-workingdir-relative" in K.rules_of(K.replace_line(base, "WorkingDirectory=/srv/webapp", "WorkingDirectory=srv/webapp"))
    assert "exec-envfile-relative" in K.rules_of(K.replace_line(base, "EnvironmentFile=-/etc/webapp/env", "EnvironmentFile=etc/webapp/env"))
    assert "exec-readwritepath-relative" in K.rules_of(K.replace_line(base, "Environment=NODE_ENV=production", "ReadWritePaths=var/lib/app\nEnvironment=NODE_ENV=production"))
    dup = K.replace_line(base, old, old + "\n" + old)
    assert "exec-duplicate-command" in K.rules_of(dup)
    assert "exec-rootdirectory-relative" in K.rules_of(K.replace_line(base, "WorkingDirectory=/srv/webapp", "RootDirectory=srv\nWorkingDirectory=/srv/webapp"))


def test_service_rules_through_audit():
    base = K.CLEAN_UNIT
    assert "svc-type-missing" in K.rules_of(K.remove_line(base, "Type=notify"))
    assert "svc-user-missing" in K.rules_of(remove_group(base))
    assert "svc-group-missing" in K.rules_of(K.remove_line(base, "Group=webapp"))
    assert "svc-restart-always" in K.rules_of(K.replace_line(base, "Restart=on-failure", "Restart=always"))
    assert "svc-restart-alias" in K.rules_of(K.replace_line(base, "Restart=on-failure", "Restart=yes"))
    assert "svc-watchdog-without-notify" in K.rules_of(K.replace_line(base, "Type=notify", "Type=simple"))
    assert "svc-watchdog-too-small" in K.rules_of(K.replace_line(base, "WatchdogSec=30s", "WatchdogSec=2s"))
    assert "svc-timeoutstart-zero" in K.rules_of(K.replace_line(base, "TimeoutStartSec=30s", "TimeoutStartSec=0"))
    assert "svc-timeoutstop-zero" in K.rules_of(K.replace_line(base, "TimeoutStopSec=30s", "TimeoutStopSec=0"))


def remove_group(text: str) -> str:
    """User 를 지우고 Group 도 지운 유닛 — svc-user-missing 만 보기 위해."""
    return K.remove_line(K.remove_line(text, "User=webapp"), "Group=webapp")


def test_service_rules_more():
    base = K.CLEAN_UNIT
    assert "svc-timeoutstop-long" in K.rules_of(K.replace_line(base, "TimeoutStopSec=30s", "TimeoutStopSec=600s"))
    assert "svc-timeoutstop-short" in K.rules_of(K.replace_line(base, "TimeoutStopSec=30s", "TimeoutStopSec=2s"))
    assert "svc-killmode-process" in K.rules_of(K.replace_line(base, "UMask=0027", "KillMode=process\nUMask=0027"))
    assert "svc-umask-loose" in K.rules_of(K.replace_line(base, "UMask=0027", "UMask=0002"))
    assert "svc-umask-loose" not in K.rules_of(K.replace_line(base, "UMask=0027", "UMask=0022"))
    assert "svc-standardinput-tty" in K.rules_of(K.replace_line(base, "StandardOutput=journal", "StandardInput=tty\nStandardOutput=journal"))
    assert "svc-guessmainpid-forking" in K.rules_of(
        K.replace_line(K.replace_line(base, "Type=notify", "Type=forking"), "UMask=0027", "GuessMainPID=no\nUMask=0027"))


def test_environment_secret_detail_masks_value():
    text = K.replace_line(K.CLEAN_UNIT, "Environment=NODE_ENV=production", "Environment=API_KEY=super-secret-value-123")
    result = K.audit_text(text)
    hit = [f for f in result.findings if f.rule == "svc-environment-secret"]
    assert hit and "API_KEY=***" in hit[0].detail
    assert "super-secret" not in hit[0].detail


def test_structure_rules():
    base = K.CLEAN_UNIT
    assert "struct-no-unit-section" in K.rules_of(base.replace("[Unit]\n", "", 1).replace("Description=Example web app\n", "").replace("Documentation=https://example.com/docs\n", ""))
    assert "struct-no-service-section" in K.rules_of("[Unit]\nDescription=x\n[Install]\nWantedBy=multi-user.target\n")
    assert "struct-no-install-section" in K.rules_of(base.replace("[Install]\nWantedBy=multi-user.target\n", ""))
    assert "struct-description-missing" in K.rules_of(K.remove_line(base, "Description=Example web app"))
    assert "struct-execstart-missing" in K.rules_of(K.remove_line(base, "ExecStart=/usr/local/bin/webapp --config /etc/webapp/config.toml"))
    assert "struct-execstart-only-reset" in K.rules_of(
        K.replace_line(base, "ExecStart=/usr/local/bin/webapp --config /etc/webapp/config.toml", "ExecStart="))
    assert "struct-type-unknown" in K.rules_of(K.replace_line(base, "Type=notify", "Type=magic"))
    assert "struct-multiple-execstart" in K.rules_of(
        K.replace_line(base, "ExecStart=/usr/local/bin/webapp --config /etc/webapp/config.toml",
                       "ExecStart=/usr/local/bin/webapp --config /etc/webapp/config.toml\nExecStart=/usr/local/bin/webapp --again"))
    oneshot = K.remove_line(K.replace_line(base, "Type=notify", "Type=oneshot"), "WatchdogSec=30s")
    assert K.audit_text(oneshot).rules_hit == set()
    assert "struct-unit-name-invalid" in K.rules_of(name="Bad Name!.service")


def test_parse_issues_flow_through_audit():
    result = K.audit_text("[Unit]\nDescription=x\n[Service]\nType=simple\nExecStart=/bin/true\nBrokenLine\n")
    assert "parse-no-equals" in result.rules_hit
    assert any(f.file == "webapp.service" for f in result.findings)


def test_compare_audits_counts():
    before = K.audit_text(K.replace_line(K.CLEAN_UNIT, "User=webapp", "User=root"))
    after = K.audit_text()
    cmp = audit.compare_audits(before, after)
    assert cmp["before_score"] == 75 and cmp["after_score"] == 100
    assert "svc-user-root" in cmp["resolved"] and cmp["new"] == []


def test_report_texts():
    b = K.make_bundle(K.replace_line(
        K.CLEAN_UNIT,
        "ExecStart=/usr/local/bin/webapp --config /etc/webapp/config.toml",
        "ExecStart=/usr/local/bin/webapp --config /etc/webapp/%i.toml"),
        name="worker@eu.service", instance="eu")
    eff_text = report.effective_text(b)
    assert "[Service]" in eff_text and "ExecStart=/usr/local/bin/webapp --config /etc/webapp/%i.toml" in eff_text
    assert "worker@eu.service:" in eff_text
    spec = report.specifier_report_text(b)
    assert "→ /usr/local/bin/webapp --config /etc/webapp/eu.toml" in spec
    parse = report.parse_report_text(b)
    assert "문법 — 파일 1개" in parse
    sandbox = report.sandbox_report_text(b)
    assert "노출 0%" in sandbox
    cap = report.capability_report_text(b)
    assert "CAP_NET_BIND_SERVICE" in cap
    res = report.resource_report_text(b)
    assert "MemoryMax=512M" in res
    log = report.logging_report_text(b)
    assert "StandardOutput=journal" in log and "값은 출력하지 않습니다" in log
    dep = report.dependency_report_text(b)
    assert "After: network-online.target" in dep
    inst = report.install_report_text(b)
    assert "WantedBy: multi-user.target" in inst
    ex = report.exec_report_text(b)
    assert "실행: /usr/local/bin/webapp" in ex and "argv:" in ex


def test_catalog_and_overview_counts_match_rules():
    text = report.catalog_text()
    c = rules.severity_counts()
    assert f"규칙 {rules.rule_count()}종" in text
    assert len(rules.RULES) == sum(rules.AREA_COUNTS.values())
    assert c["block"] + c["warn"] + c["note"] + c["hold"] == rules.rule_count()
    over = report.overview_text(25)
    assert "툴 25개" in over and "안 하는 것(한계)" in over
    assert rules.explain("svc-user-missing").startswith("svc-user-missing · 막음")
