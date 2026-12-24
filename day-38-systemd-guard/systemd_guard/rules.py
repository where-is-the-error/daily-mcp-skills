"""규칙 목록 — systemd-guard 가 재는 것 전부.

각 규칙은 `id · 영역 · 심각도 · 제목 · 할 일 · 근거` 를 갖는다.
심각도는 셋: **막음(block, −25)** · **주의(warn, −8)** · **참고(note, 0)**.
막음이 하나라도 있으면 판정은 '보류', 주의만 있으면 '주의', 아니면 '통과'.
"""

from __future__ import annotations

from dataclasses import dataclass

BLOCK, WARN, NOTE, HOLD = "block", "warn", "note", "hold"
PENALTY = {BLOCK: 25, WARN: 8, NOTE: 0, HOLD: 0}
LABEL_KO = {BLOCK: "막음", WARN: "주의", NOTE: "참고", HOLD: "확인"}

SYNTAX = "systemd.syntax(7)"
UNIT = "systemd.unit(5)"
SERVICE = "systemd.service(5)"
EXEC = "systemd.exec(5)"
KILL = "systemd.kill(5)"
RES = "systemd.resource-control(5)"
ANALYZE = "systemd-analyze(1) security"
FILE_PERMS = "systemd.unit(5) · 파일 권한"

AREA_ORDER = ["parse", "structure", "exec", "specifier", "service", "sandbox",
              "capability", "resource", "logging", "dependency", "install", "file"]
AREA_KO = {
    "parse": "문법", "structure": "구조", "exec": "실행", "specifier": "specifier",
    "service": "서비스", "sandbox": "샌드박스", "capability": "권한",
    "resource": "자원", "logging": "로깅", "dependency": "의존", "install": "설치",
    "file": "파일",
}


@dataclass(frozen=True)
class Rule:
    id: str
    area: str
    severity: str
    title: str
    hint: str
    basis: str

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "area": self.area,
            "severity": self.severity,
            "penalty": PENALTY[self.severity],
            "title": self.title,
            "hint": self.hint,
            "basis": self.basis,
        }


def _r(rule_id: str, area: str, severity: str, title: str, hint: str, basis: str) -> Rule:
    return Rule(rule_id, area, severity, title, hint, basis)


_ALL: list[Rule] = [
    # ---------------------------------------------------------------- parse (16)
    _r("parse-empty", "parse", NOTE, "유닛에 지시어가 하나도 없다",
       "정말 빈 파일인지 확인하세요 — 아무것도 하지 않습니다", SYNTAX),
    _r("parse-no-section", "parse", BLOCK, "섹션 밖에 지시어가 있다",
       "`[Unit]`·`[Service]`·`[Install]` 아래에 두세요. 섹션 밖 줄은 무시됩니다", SYNTAX),
    _r("parse-bad-section", "parse", BLOCK, "섹션 머리글이 깨졌다",
       "`[Service]` 처럼 여닫는 대괄호를 맞추세요", SYNTAX),
    _r("parse-unknown-section", "parse", WARN, "systemd 가 모르는 섹션이다",
       "섹션 이름 철자를 확인하세요 (예: [Service]). 모르는 섹션의 줄은 무시됩니다", SYNTAX),
    _r("parse-no-equals", "parse", BLOCK, "`Key=Value` 에 `=` 가 없다",
       "지시어는 `이름=값` 형태여야 합니다", SYNTAX),
    _r("parse-empty-key", "parse", BLOCK, "지시어 이름이 비어 있다",
       "`=값` 앞에 이름을 쓰세요", SYNTAX),
    _r("parse-unknown-key", "parse", WARN, "이 섹션에 없는 지시어 — 오타일 수 있다",
       "철자를 확인하세요. 모르는 지시어는 systemd 가 경고하고 무시합니다", SYNTAX),
    _r("parse-key-case", "parse", WARN, "지시어 대소문자가 다르다 — systemd 는 대소문자를 구분한다",
       "`ExecStart` 처럼 정확한 대소문자로 쓰세요", SYNTAX),
    _r("parse-bad-boolean", "parse", BLOCK, "불리언 값이 아니다",
       "yes/no · true/false · on/off · 1/0 중 하나로 쓰세요", SYNTAX),
    _r("parse-bad-timespan", "parse", BLOCK, "시간 값이 아니다",
       "`5s`·`1min 30s`·`infinity` 처럼 쓰세요 (맨 숫자만 쓰면 초)", SYNTAX),
    _r("parse-bad-size", "parse", BLOCK, "용량 값이 아니다",
       "`512M`·`1G`·`100K` 처럼 쓰세요 (기본 1024)", SYNTAX),
    _r("parse-duplicate-section", "parse", NOTE, "같은 섹션이 여러 번 나온다 — 합쳐진다",
       "한 섹션 안 내용을 한곳에 모으세요", SYNTAX),
    _r("parse-continuation-eof", "parse", WARN, "줄 끝 `\\` 로 이어지는 줄이 파일 끝에서 끊겼다",
       "이어진 마지막 줄을 확인하세요", SYNTAX),
    _r("parse-crlf", "parse", NOTE, "줄바꿈이 CRLF 다",
       "LF 로 저장하세요 (systemd 는 읽지만 도구마다 다릅니다)", SYNTAX),
    _r("parse-bom", "parse", NOTE, "파일 앞에 UTF-8 BOM 이 있다",
       "BOM 없이 저장하세요", SYNTAX),
    _r("parse-line-too-long", "parse", WARN, "한 줄이 4,096자를 넘는다",
       "줄을 나누거나 `EnvironmentFile=` 로 옮기세요", SYNTAX),

    # ------------------------------------------------------------ structure (11)
    _r("struct-no-unit-section", "structure", WARN, "`[Unit]` 섹션이 없다",
       "설명·의존·순서를 `[Unit]` 에 두세요", UNIT),
    _r("struct-no-service-section", "structure", BLOCK, ".service 인데 `[Service]` 가 없다",
       "`[Service]` 와 `ExecStart=` 를 넣으세요", SERVICE),
    _r("struct-no-install-section", "structure", WARN, "`[Install]` 이 없다 — enable 할 수 없다",
       "부팅 때 켜야 하면 `[Install]` 에 `WantedBy=multi-user.target`", UNIT),
    _r("struct-description-missing", "structure", WARN, "`Description=` 이 없다",
       "`Description=` 한 줄을 넣으세요 (systemctl status 에 나옵니다)", UNIT),
    _r("struct-documentation-missing", "structure", NOTE, "`Documentation=` 이 없다",
       "`Documentation=` 에 문서 주소를 넣으세요", UNIT),
    _r("struct-execstart-missing", "structure", BLOCK, "`ExecStart=` 가 없다",
       "실행할 명령을 `ExecStart=/절대경로 …` 로 넣으세요", SERVICE),
    _r("struct-execstart-only-reset", "structure", BLOCK, "`ExecStart=` 를 비웠는데 뒤에 명령이 없다",
       "빈 줄로 비운 뒤 새 `ExecStart=` 명령을 넣으세요", SERVICE),
    _r("struct-type-unknown", "structure", BLOCK, "`Type=` 값이 systemd 가 모르는 값이다",
       "simple·exec·forking·oneshot·dbus·notify·notify-reload·idle·watchdog 중 하나", SERVICE),
    _r("struct-multiple-execstart", "structure", BLOCK, "Type 이 oneshot 이 아닌데 `ExecStart` 가 여러 개다",
       "명령이 여러 개면 `Type=oneshot` 이거나 스크립트 하나로 묶으세요", SERVICE),
    _r("struct-install-in-dropin", "structure", WARN, "drop-in 의 `[Install]` 은 systemd 가 무시한다",
       "enable 설정은 원본 유닛의 `[Install]` 에 두세요", UNIT),
    _r("struct-unit-name-invalid", "structure", BLOCK, "유닛 이름이 systemd 규칙에 맞지 않다",
       "`이름.service` — 영문·숫자·`:_\\.@-` 만", UNIT),

    # ----------------------------------------------------------------- exec (13)
    _r("exec-relative-path", "exec", BLOCK, "ExecStart 경로가 절대 경로도, 이름만도 아니다",
       "`/usr/local/bin/app` 처럼 `/` 로 시작하거나 이름만 쓰세요 (`./app`·`bin/app` 는 안 됩니다)", EXEC),
    _r("exec-bare-name", "exec", NOTE, "실행 파일을 이름만 썼다 — systemd 검색 경로에서 찾는다",
       "검색 경로(/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin)에 있다고 보장하지 않으면 절대 경로로", EXEC),
    _r("exec-shell-metachar", "exec", WARN, "ExecStart 에 셸 연산자가 따옴표 밖에 있다",
       "systemd 는 셸을 거치지 않습니다 — 인자로 전달됩니다. 셸이 필요하면 스크립트 파일로", SERVICE),
    _r("exec-unbalanced-quote", "exec", BLOCK, "Exec 줄의 따옴표가 닫히지 않았다",
       "따옴표를 닫으세요", SERVICE),
    _r("exec-prefix-privileged", "exec", WARN, "`+`/`!`/`!!` 접두사 — User 를 정해도 root 로 돌거나 권한이 붙는다",
       "꼭 필요할 때만 쓰고 나머지 명령에서는 빼세요", EXEC),
    _r("exec-prefix-ignore-failure", "exec", WARN, "`-` 접두사 — 실패를 무시한다",
       "Pre/Post 에서 실패를 삼키면 서비스가 깨진 채 뜹니다", SERVICE),
    _r("exec-prefix-argv0", "exec", NOTE, "`@` 접두사 — argv[0] 이 달라진다",
       "argv[0] 을 바꾸려는 의도인지 확인하세요", SERVICE),
    _r("exec-shell-wrapper", "exec", WARN, "`/bin/sh -c`·`bash -c` 래퍼를 쓴다",
       "스크립트 파일을 ExecStart 로 직접 실행하세요", SERVICE),
    _r("exec-duplicate-command", "exec", WARN, "같은 Exec 명령이 두 번 있다",
       "중복 줄을 지우세요", SERVICE),
    _r("exec-workingdir-relative", "exec", BLOCK, "`WorkingDirectory=` 가 절대 경로가 아니다",
       "`/srv/app` 처럼 `/` 로 시작하세요 (`~` 는 안 됩니다)", EXEC),
    _r("exec-rootdirectory-relative", "exec", BLOCK, "`RootDirectory=` 가 절대 경로가 아니다",
       "`/` 로 시작하세요", EXEC),
    _r("exec-envfile-relative", "exec", WARN, "`EnvironmentFile=` 경로가 절대 경로가 아니다",
       "`/etc/app/env` 처럼 `/` 로 시작하세요", EXEC),
    _r("exec-readwritepath-relative", "exec", WARN, "`ReadWritePaths=` 등 경로가 절대 경로가 아니다",
       "`/var/lib/app` 처럼 절대 경로를 쓰세요", EXEC),
    _r("exec-argv-empty", "exec", BLOCK, "Exec 줄에 실행할 명령이 없다",
       "접두사만 남았습니다 — 명령을 쓰세요", SERVICE),

    # ------------------------------------------------------------ specifier (3)
    _r("spec-unknown", "specifier", WARN, "모르는 specifier(`%x`)를 썼다",
       "systemd.unit(5) 의 specifier 목록을 확인하세요 — 문자 그대로 쓰려면 `%%`", UNIT),
    _r("spec-dangling-percent", "specifier", BLOCK, "값이 `%` 로 끝난다",
       "literal `%` 는 `%%` 로 쓰세요", UNIT),
    _r("spec-template-in-nontemplate", "specifier", WARN, "템플릿이 아닌 유닛에서 `%i`/`%I` 를 쓴다",
       "인스턴스가 없어 빈 문자열이 됩니다 — `foo@.service` 템플릿으로 옮기세요", UNIT),

    # -------------------------------------------------------------- service (19)
    _r("svc-type-missing", "service", NOTE, "`Type=` 이 없다 — 기본 simple",
       "알림·워치독을 쓸 거면 `Type=notify` 를 명시하세요", SERVICE),
    _r("svc-user-missing", "service", BLOCK, "`User=` 가 없다 — root 로 실행된다",
       "`User=app` 처럼 전용 계정을 정하세요 (또는 `DynamicUser=yes`)", EXEC),
    _r("svc-user-root", "service", BLOCK, "`User=root` 를 직접 적었다",
       "전용 계정으로 바꾸세요", EXEC),
    _r("svc-group-missing", "service", WARN, "`User=` 는 있는데 `Group=` 이 없다",
       "`Group=app` 처럼 전용 그룹을 정하세요", EXEC),
    _r("svc-restart-always", "service", WARN, "`Restart=always` — 정상 종료 때도 다시 뜬다",
       "정상 종료를 허용하려면 `on-failure` 로", SERVICE),
    _r("svc-restartsec-low", "service", BLOCK, "`RestartSec=` 이 1초 미만 — 실패 루프",
       "`RestartSec=5s` 이상으로", SERVICE),
    _r("svc-restart-alias", "service", NOTE, "`Restart=yes` 는 `always` 의 옛 이름",
       "`Restart=on-failure` 같은 실제 값을 쓰세요", SERVICE),
    _r("svc-watchdog-without-notify", "service", WARN, "`WatchdogSec=` 이 있는데 Type 이 notify/watchdog 가 아니다",
       "`Type=notify` 로 바꾸거나 WatchdogSec 을 빼세요", SERVICE),
    _r("svc-watchdog-too-small", "service", WARN, "`WatchdogSec=` 이 10초 미만",
       "너무 짧으면 잠깐 멈춘 서비스가 죽습니다", SERVICE),
    _r("svc-timeoutstart-zero", "service", WARN, "`TimeoutStartSec=0` — 시작을 끝없이 기다린다",
       "`30s` 처럼 상한을 두세요", SERVICE),
    _r("svc-timeoutstop-zero", "service", WARN, "`TimeoutStopSec=0` — 종료를 끝없이 기다린다",
       "`30s` 처럼 상한을 두세요", SERVICE),
    _r("svc-timeoutstop-long", "service", WARN, "`TimeoutStopSec=` 이 300초 초과",
       "종료가 그만큼 걸리면 SIGTERM 처리를 먼저 보세요", SERVICE),
    _r("svc-timeoutstop-short", "service", NOTE, "`TimeoutStopSec=` 이 5초 미만",
       "정리할 시간이 부족할 수 있습니다", SERVICE),
    _r("svc-killmode-process", "service", WARN, "`KillMode=process` — 자식 프로세스가 남는다",
       "기본 `control-group` 으로", KILL),
    _r("svc-killmode-none", "service", BLOCK, "`KillMode=none` — 폐기된 값·프로세스가 남는다",
       "`KillMode=control-group` 으로", KILL),
    _r("svc-umask-loose", "service", WARN, "`UMask=` 가 그룹/세계 쓰기를 허용한다",
       "`UMask=0027` 이상으로", EXEC),
    _r("svc-environment-secret", "service", BLOCK, "`Environment=` 에 비밀이 평문으로 있다",
       "`EnvironmentFile=`(chmod 600) 로 옮기세요 — 값은 출력하지 않습니다", EXEC),
    _r("svc-standardinput-tty", "service", WARN, "`StandardInput=tty` — TTY 가 없으면 서비스가 안 뜬다",
       "`tty-force` 대신 `null` 이나 기본값으로", EXEC),
    _r("svc-guessmainpid-forking", "service", NOTE, "Type=forking 인데 `GuessMainPID=no`",
       "`PIDFile=` 을 두거나 GuessMainPID 를 켜세요", SERVICE),

    # -------------------------------------------------------------- sandbox (24)
    _r("sb-no-new-privileges", "sandbox", WARN, "NoNewPrivileges=yes 가 없다",
       "setuid 상승을 막습니다 — `NoNewPrivileges=yes`", EXEC),
    _r("sb-protect-system", "sandbox", WARN, "ProtectSystem 이 full/strict 가 아니다",
       "`ProtectSystem=strict` 로", EXEC),
    _r("sb-protect-home", "sandbox", WARN, "ProtectHome 이 yes 가 아니다",
       "`ProtectHome=yes`", EXEC),
    _r("sb-private-tmp", "sandbox", WARN, "PrivateTmp=yes 가 없다",
       "`PrivateTmp=yes`", EXEC),
    _r("sb-private-devices", "sandbox", WARN, "PrivateDevices=yes 가 없다",
       "`PrivateDevices=yes`", EXEC),
    _r("sb-protect-kernel-tunables", "sandbox", WARN, "ProtectKernelTunables=yes 가 없다",
       "`ProtectKernelTunables=yes`", EXEC),
    _r("sb-protect-kernel-modules", "sandbox", WARN, "ProtectKernelModules=yes 가 없다",
       "`ProtectKernelModules=yes`", EXEC),
    _r("sb-protect-kernel-logs", "sandbox", WARN, "ProtectKernelLogs=yes 가 없다",
       "`ProtectKernelLogs=yes`", EXEC),
    _r("sb-protect-control-groups", "sandbox", WARN, "ProtectControlGroups=yes 가 없다",
       "`ProtectControlGroups=yes`", EXEC),
    _r("sb-protect-clock", "sandbox", NOTE, "ProtectClock=yes 가 없다",
       "`ProtectClock=yes`", EXEC),
    _r("sb-protect-hostname", "sandbox", NOTE, "ProtectHostname=yes 가 없다",
       "`ProtectHostname=yes`", EXEC),
    _r("sb-protect-proc", "sandbox", NOTE, "ProtectProc=invisible 가 아니다",
       "`ProtectProc=invisible`", EXEC),
    _r("sb-restrict-namespaces", "sandbox", WARN, "RestrictNamespaces=yes 가 없다",
       "`RestrictNamespaces=yes`", EXEC),
    _r("sb-restrict-realtime", "sandbox", WARN, "RestrictRealtime=yes 가 없다",
       "`RestrictRealtime=yes`", EXEC),
    _r("sb-restrict-suid-sgid", "sandbox", WARN, "RestrictSUIDSGID=yes 가 없다",
       "`RestrictSUIDSGID=yes`", EXEC),
    _r("sb-lock-personality", "sandbox", WARN, "LockPersonality=yes 가 없다",
       "`LockPersonality=yes`", EXEC),
    _r("sb-memory-deny-write-execute", "sandbox", NOTE, "MemoryDenyWriteExecute=yes 가 없다",
       "JIT 없는 앱이면 `yes` — JIT 가 있으면 `no` 로 두세요", EXEC),
    _r("sb-systemcall-architectures", "sandbox", WARN, "SystemCallArchitectures=native 가 없다",
       "`SystemCallArchitectures=native`", EXEC),
    _r("sb-systemcall-filter", "sandbox", WARN, "SystemCallFilter 가 없다",
       "`SystemCallFilter=@system-service`", EXEC),
    _r("sb-restrict-address-families", "sandbox", WARN, "RestrictAddressFamilies 가 없다",
       "`RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6`", EXEC),
    _r("sb-device-policy", "sandbox", WARN, "DevicePolicy 가 closed/strict 가 아니다",
       "`DevicePolicy=closed`", EXEC),
    _r("sb-readwrite-paths-broad", "sandbox", WARN, "ReadWritePaths 에 넓은 경로가 있다",
       "`/var/lib/app` 처럼 필요한 폴더만", EXEC),
    _r("sb-keyring-mode", "sandbox", NOTE, "KeyringMode=private 가 아니다",
       "`KeyringMode=private`", EXEC),
    _r("sb-private-users", "sandbox", NOTE, "PrivateUsers=yes 가 아니다",
       "`PrivateUsers=yes` (권한 있는 바이너리가 필요하면 no)", EXEC),

    # ----------------------------------------------------------- capability (9)
    _r("cap-bounding-missing", "capability", WARN, "CapabilityBoundingSet 이 없다 — 모든 capability 가 열려 있다",
       "`CapabilityBoundingSet=` 을 비우거나 필요한 것만 남기세요", EXEC),
    _r("cap-bounding-dangerous", "capability", BLOCK, "CapabilityBoundingSet 에 위험한 capability 가 있다",
       "CAP_SYS_ADMIN·SYS_MODULE·SYS_PTRACE·SYS_RAWIO·SYS_BOOT·SYS_TIME·MAC_ADMIN·AUDIT_CONTROL·SETPCAP", EXEC),
    _r("cap-bounding-elevated", "capability", WARN, "CapabilityBoundingSet 에 권한을 키우는 capability 가 있다",
       "CAP_NET_ADMIN·NET_RAW·DAC_OVERRIDE·SETUID·SETGID·SYS_CHROOT·MKNOD·AUDIT_WRITE·CHOWN·FOWNER·KILL", EXEC),
    _r("cap-bounding-unknown", "capability", WARN, "모르는 capability 이름이다",
       "CAP_ 접두사와 대문자 이름을 확인하세요", EXEC),
    _r("cap-bounding-negated", "capability", WARN, "CapabilityBoundingSet 에 `~` 부정을 썼다",
       "`~` 는 '나열한 것만 빼고 전부' — 허용 목록으로 쓰세요", EXEC),
    _r("cap-ambient-dangerous", "capability", BLOCK, "AmbientCapabilities 에 위험한 capability 가 있다",
       "AmbientCapabilities 는 User 에게도 권한을 줍니다 — 빼세요", EXEC),
    _r("cap-ambient-not-in-bounding", "capability", BLOCK, "AmbientCapabilities 가 CapabilityBoundingSet 밖이다",
       "bounding 에도 넣거나 ambient 에서 빼세요", EXEC),
    _r("cap-ambient-missing-bounding", "capability", WARN, "AmbientCapabilities 가 있는데 CapabilityBoundingSet 이 없다",
       "bounding 을 명시하세요", EXEC),
    _r("cap-name-format", "capability", WARN, "capability 이름이 `CAP_` 로 시작하지 않는다",
       "`CAP_NET_BIND_SERVICE` 처럼", EXEC),

    # ------------------------------------------------------------- resource (9)
    _r("res-memory-max-missing", "resource", WARN, "MemoryMax 가 없다 — 메모리 폭주를 막을 상한이 없다",
       "`MemoryMax=512M` 처럼", RES),
    _r("res-memory-high-gt-max", "resource", BLOCK, "MemoryHigh 가 MemoryMax 보다 크다",
       "MemoryHigh ≤ MemoryMax 로", RES),
    _r("res-tasksmax-infinite", "resource", WARN, "TasksMax=infinity",
       "`TasksMax=128` 처럼 상한을 두세요", RES),
    _r("res-limitnofile-missing", "resource", NOTE, "LimitNOFILE 이 없다",
       "`LimitNOFILE=4096` 처럼 명시하세요", RES),
    _r("res-limitnofile-low", "resource", WARN, "LimitNOFILE 이 1024 미만",
       "1024 이상으로", RES),
    _r("res-limitcore-unlimited", "resource", NOTE, "LimitCORE=infinity — 코어 덤프가 디스크를 채울 수 있다",
       "`LimitCORE=0` 또는 크기 제한", RES),
    _r("res-startlimit-interval-zero", "resource", WARN, "StartLimitIntervalSec=0 — 재시작 제한이 없다",
       "`StartLimitIntervalSec=300` + `StartLimitBurst=5`", UNIT),
    _r("res-cpuweight-range", "resource", BLOCK, "CPUWeight/IOWeight 가 1..10000 밖이다",
       "1~10000 (기본 100)", RES),
    _r("res-oompolicy-continue", "resource", NOTE, "OOMPolicy=continue — OOM 킬 자체를 끄는 게 아니다",
       "한 프로세스만 죽고 나머지 프로세스는 계속 돈다는 뜻입니다", SERVICE),

    # -------------------------------------------------------------- logging (7)
    _r("log-stdout-null", "logging", WARN, "StandardOutput=null — 로그를 버린다",
       "`StandardOutput=journal` 로", EXEC),
    _r("log-stderr-inherit", "logging", NOTE, "StandardError=inherit 를 명시했다",
       "보통 StandardOutput 을 따릅니다 — 따로 받을 거면 명시하세요", EXEC),
    _r("log-syslogidentifier-missing", "logging", NOTE, "SyslogIdentifier 가 없다",
       "`SyslogIdentifier=app` 로 로그에서 찾기 쉽게", EXEC),
    _r("log-levelmax-quiet", "logging", WARN, "LogLevelMax 이 경고보다 높은 우선순위만 남긴다",
       "`LogLevelMax=notice` 이상으로 — 경고가 사라집니다", EXEC),
    _r("log-stdout-syslog-legacy", "logging", NOTE, "StandardOutput=syslog 는 옛 방식",
       "`journal` 을 쓰세요", EXEC),
    _r("log-stdout-inherit", "logging", NOTE, "StandardOutput=inherit",
       "서비스에서는 `journal` 이 기본입니다", EXEC),
    _r("log-syslogidentifier-invalid", "logging", WARN, "SyslogIdentifier 에 쓸 수 없는 문자가 있다",
       "영문·숫자·`._-` 만", EXEC),

    # ----------------------------------------------------------- dependency (6)
    _r("dep-requires-no-after", "dependency", WARN, "Requires= 가 있는데 After= 로 순서를 안 묶었다",
       "같은 유닛을 `After=` 에도 넣으세요 — Requires 는 순서를 정하지 않습니다", UNIT),
    _r("dep-wants-no-after", "dependency", NOTE, "Wants= 가 있는데 After= 가 없다",
       "Wants 는 순서를 정하지 않습니다", UNIT),
    _r("dep-after-and-before", "dependency", BLOCK, "같은 유닛을 After 와 Before 에 둘 다 넣었다",
       "한쪽만 남기세요", UNIT),
    _r("dep-self-reference", "dependency", BLOCK, "의존 목록에 자기 자신이 있다",
       "자기 이름을 빼세요", UNIT),
    _r("dep-default-dependencies-no", "dependency", WARN, "DefaultDependencies=no — 종료 순서에서 빠진다",
       "정말 필요한 유닛인지 확인하세요", UNIT),
    _r("dep-network-target-only", "dependency", NOTE, "After=network.target 만 있고 network-online.target 이 없다",
       "부팅 때 네트워크가 붙기 전에 뜰 수 있습니다 — `After=network-online.target`", UNIT),

    # --------------------------------------------------------------- install (4)
    _r("inst-wantedby-missing", "install", WARN, "`[Install]` 에 WantedBy/RequiredBy 가 없다",
       "`WantedBy=multi-user.target` 을 넣으세요", UNIT),
    _r("inst-requiredby-used", "install", NOTE, "RequiredBy= — 끄면 의존하는 유닛도 영향",
       "보통은 `WantedBy=` 로 충분합니다", UNIT),
    _r("inst-wantedby-not-target", "install", WARN, "WantedBy 대상이 `.target` 이 아니다",
       "`multi-user.target` 처럼 `.target` 으로 끝나야 합니다", UNIT),
    _r("inst-template-no-default-instance", "install", WARN, "템플릿 유닛에 [Install] 이 있는데 DefaultInstance 가 없다",
       "`DefaultInstance=` 를 정하거나 인스턴스를 직접 enable 하세요", UNIT),

    # ------------------------------------------------------------------ file (7)
    _r("file-world-writable", "file", BLOCK, "유닛 파일이 누구나 쓸 수 있다 (o+w)",
       "`chmod 644` · 소유자 root", FILE_PERMS),
    _r("file-group-writable", "file", WARN, "유닛 파일이 그룹 쓰기 가능 (g+w)",
       "`chmod 644`", "systemd.unit(5) · 파일 권한"),
    _r("file-executable", "file", NOTE, "유닛 파일에 실행 비트가 있다",
       "유닛 파일은 `chmod 644` 면 됩니다", "systemd.unit(5) · 파일 권한"),
    _r("file-mode-unusual", "file", NOTE, "유닛 파일 권한이 0644·0444·0640·0440 이 아니다",
       "`0644` 를 권장합니다", "systemd.unit(5) · 파일 권한"),
    _r("file-dropin-not-conf", "file", WARN, "drop-in 이름이 `.conf` 가 아니다 — systemd 가 무시한다",
       "`99-name.conf` 처럼 `.conf` 로 끝내세요", UNIT),
    _r("file-dropin-dir-mismatch", "file", WARN, "drop-in 폴더 이름이 유닛 이름과 다르다",
       "`<유닛이름>.d/파일.conf` 여야 적용됩니다", UNIT),
    _r("file-masked", "file", NOTE, "유닛이 masked(/dev/null) 상태다",
       "일부러 막은 것인지 확인하세요", UNIT),
]

RULES: dict[str, Rule] = {rule.id: rule for rule in _ALL}

assert len(RULES) == len(_ALL), "규칙 id 중복"

AREA_COUNTS: dict[str, int] = {area: 0 for area in AREA_ORDER}
for _rule in _ALL:
    AREA_COUNTS[_rule.area] += 1

SEVERITY_COUNTS: dict[str, int] = {BLOCK: 0, WARN: 0, NOTE: 0, HOLD: 0}
for _rule in _ALL:
    SEVERITY_COUNTS[_rule.severity] += 1


def rule_count() -> int:
    return len(RULES)


def severity_counts() -> dict[str, int]:
    return dict(SEVERITY_COUNTS)


def catalog_lines(area: str | None = None) -> list[str]:
    areas = [area] if area else AREA_ORDER
    lines: list[str] = []
    for a in areas:
        rules_in_area = [r for r in _ALL if r.area == a]
        if not rules_in_area:
            continue
        lines.append(f"── {a} ({AREA_KO.get(a, a)}) · {len(rules_in_area)}종")
        for r in rules_in_area:
            lines.append(f"  [{LABEL_KO[r.severity]}] {r.id} — {r.title}")
    return lines


def explain(rule_id: str) -> str:
    r = RULES[rule_id]
    return "\n".join([
        f"{r.id} · {LABEL_KO[r.severity]} (−{PENALTY[r.severity]}) · 영역 {r.area} ({AREA_KO.get(r.area, r.area)})",
        f"제목: {r.title}",
        f"할 일: {r.hint}",
        f"근거: {r.basis}",
    ])

