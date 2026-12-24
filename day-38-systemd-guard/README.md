# systemd-guard — 유닛 파일을 systemd 처럼 읽고, systemd-analyze security 처럼 노출도를 재는 MCP

> **Day 38** · [openSUSE/systemd-mcp](https://github.com/openSUSE/systemd-mcp) × [systemd-services 스킬](https://github.com/sickn33/agentic-awesome-skills/tree/main/plugins/agentic-awesome-skills/skills/systemd-services)

`User=` 한 줄이 없으면 서비스는 **root**로 뜹니다. 그런데 유닛 파일은 "적어 둔 줄"을 읽는 게 아니라
**유효 설정**을 읽습니다 — 같은 단일 값은 **마지막**이 이기고, `ExecStart`·`Environment` 같은 목록은 **쌓이다가**
빈 값(`Environment=`)으로 비워지고, `<유닛>.d/*.conf` **drop-in** 이 파일 이름 순으로 덮습니다.
`ExecStart=` 는 셸을 거치지 않고(`;`·`&&` 는 인자로 전달), `StartLimitBurst=` 를 `[Service]` 에 적으면
systemd 는 `[Unit]` 에서만 읽기 때문에 **조용히 무시**합니다.

systemd-guard 는 유닛 파일 한 벌(원본 + drop-in + 파일 권한)을 **systemd 가 읽는 방식 그대로** 해석해 유효 설정을
계산하고, 규칙 **129종**으로 점수·판정(통과/주의/보류)을 냅니다. 샌드박스 지시어 23종은 `systemd-analyze security`
의 항목을 본뜬 자체 노출 % 로 따로 보여 줍니다.
고칠 수 있는 것은 **새 drop-in**(또는 새 유닛 파일)에만 쓰고 다시 읽어 채점하며, 원본 덮어쓰기는 거부합니다.
비밀 값은 읽되 **출력하지 않습니다**.

```
$ systemd-guard check examples/before/webhook-relay.service
webhook-relay.service · 원본 examples/before/webhook-relay.service (15개 지시어) · 권한 0644
점수 0/100 · 판정 보류 (막음 5 · 주의 22 · 참고 10 · 확인 0)
  [cap-bounding-dangerous] CAP_SYS_ADMIN (examples/before/webhook-relay.service:11)
  [svc-environment-secret] Environment: API_KEY=*** (examples/before/webhook-relay.service:9)
  [svc-killmode-none] KillMode=none (examples/before/webhook-relay.service:15)
  [svc-restartsec-low] RestartSec=0.2 (examples/before/webhook-relay.service:13)
  [svc-user-missing] User= 없음 (examples/before/webhook-relay.service)
  …

$ systemd-guard fix examples/before/webhook-relay.service \
      --out /tmp/out/webhook-relay.service.d/99-systemd-guard.conf \
      --user webhook --group webhook --memory-max 512M
새 파일: /tmp/out/webhook-relay.service.d/99-systemd-guard.conf
자동 수정 38개: User=webhook, Group=webhook, Restart=on-failure, RestartSec=5s, …
before 0/100 보류 → after 100/100 통과
해결 35개 · 새로 생김 0개 · 남음 2개
  [dep-network-target-only] After=network.target
  [struct-documentation-missing] Documentation= 없음
```

## 원본 2개 (실제 공개 저장소)

| 원본 | 라이선스 | ★ | 최근 푸시 | 가져온 설계 |
|---|---|---|---|---|
| [openSUSE/systemd-mcp](https://github.com/openSUSE/systemd-mcp) (Go, 툴 8개) | MIT | 14 | 2026-11-27 | **메모리에 뜬 유닛 vs 디스크의 유닛 파일**을 나눠 본다(`list_loaded_units`·`list_unit_files`·enablement 상태) → 이 도구는 디스크의 유닛 파일과 drop-in·권한만 본다. **읽기는 기본 허용, 쓰기는 권한을 통과해야 한다**(stdio 는 polkit, HTTP 는 OAuth2 스코프 `mcp:read`/`mcp:write`, `--enabled-tools` 로 노출 제한) → 읽기 전용 기본 · 쓰기는 새 파일만 · 영역별 report 툴. **결과마다 `host` 를 붙인다** → 모든 보고서에 출처(`파일:줄`)를 붙인다. **journal 접근이 줄면 그 사실을 출력에 알린다** → 판정하지 못한 것은 한계로 출력한다. |
| [sickn33/agentic-awesome-skills `systemd-services`](https://github.com/sickn33/agentic-awesome-skills/tree/main/plugins/agentic-awesome-skills/skills/systemd-services) (SKILL.md, 원출처 BagelHole/DevOps-Security-Agent-Skills) | MIT | 54,709 | 2026-12-23 | **유닛 한 벌의 구조**(`[Unit]`·`[Service]`·`[Install]`, `Type=notify`·`WatchdogSec` 은 앱이 지원해야 한다)와 **하드닝 지시어**(`NoNewPrivileges`·`ProtectSystem=strict`·`ProtectHome`·`PrivateTmp`·`ReadWritePaths`·`CapabilityBoundingSet=`·`AmbientCapabilities=`) · **예제는 그대로 쓸 수 있는 drop-in 이 아니다 → `systemd-analyze verify` 로 검증** · **로그·Environment 에 비밀이 있을 수 있다** · **바꾸기 전에 대상·범위를 확인하고 백업**(`harden_plan` 의 ①백업 ⑤적용) · drop-in override(`limits.conf`) · cgroup 자원 제한과 `OOMPolicy=continue` 의 뜻(킬 자체를 끄는 게 아니다). |

두 원본의 **코드는 한 줄도 복사하지 않았습니다**(라이선스 표기만). 유닛 파서, 불리언·시간·용량 파서,
specifier 38종, Exec 줄 해석기, 규칙 129종과 보고서를 직접 구현했습니다. 런타임 의존성은 `mcp` 뿐입니다.
지시어 이름 카탈로그는 `systemd.directives(7)`·`systemd.unit(5)` 최신 문서에서 **이름만** 추출한 데이터입니다.

## 무엇을 재는가 — 규칙 129종 (막음 32 · 주의 67 · 참고 30)

| 영역 | 규칙 수 | 예 |
|---|---:|---|
| 문법 `parse` | 16 | 섹션 밖 지시어 · 깨진 섹션 · 모르는 섹션/지시어 · 대소문자 오타(`execstart`) · 불리언·시간·용량 값을 못 읽음 · 중복 섹션 · 줄 끝 `\` 가 EOF 에서 끊김 · CRLF · BOM · 4,096자 초과 |
| 구조 `structure` | 11 | `[Service]` 없음 · `Description=` 없음 · `ExecStart=` 없음/비우기만 · 모르는 `Type=` · **oneshot 이 아닌데 `ExecStart` 가 여러 개(막음)** · drop-in 의 `[Install]` 은 무시됨 · 잘못된 유닛 이름 |
| 실행 `exec` | 14 | `./bin/app` 같은 깜빡한 상대 경로(막음) · 이름만 쓴 Exec(참고, 검색 경로) · 셸 연산자(`;`·`&&`·`\|`·`$(`) · 안 닫힌 따옴표(막음) · `+`/`!`/`@`/`-` 접두사 · `/bin/sh -c` 래퍼 · 같은 Exec 두 번 · `WorkingDirectory`·`EnvironmentFile`·`ReadWritePaths` 상대 경로 |
| specifier | 3 | 모르는 `%z` · 값이 `%` 로 끝남(막음) · 템플릿 아닌 유닛의 `%i`/`%I` |
| 서비스 `service` | 19 | **`User=` 없음(root)·`User=root`(막음)** · `Group=` 없음 · `Restart=always`·`Restart=yes` · **`RestartSec<1s`(막음)** · `WatchdogSec` 인데 `Type` 이 notify 아님 · `TimeoutStart/StopSec=0`·300초 초과·5초 미만 · `KillMode=none`(막음)/`process` · `UMask` 가 쓰기를 허용 · **`Environment=` 에 평문 비밀(막음, 값은 가림)** · `StandardInput=tty` · `Type=forking`+`GuessMainPID=no` |
| 샌드박스 `sandbox` | 24 | `NoNewPrivileges` · `ProtectSystem=full/strict` · `ProtectHome` · `PrivateTmp`(disconnected 허용) · `PrivateDevices` · `ProtectKernelTunables/Modules/Logs` · `ProtectControlGroups` · `ProtectClock` · `ProtectHostname` · `ProtectProc=invisible` · `RestrictNamespaces` · `RestrictRealtime` · `RestrictSUIDSGID` · `LockPersonality` · `MemoryDenyWriteExecute` · `SystemCallArchitectures=native` · `SystemCallFilter` · `RestrictAddressFamilies` · `DevicePolicy=closed` · `ReadWritePaths` 넓은 경로 · `KeyringMode=private` · `PrivateUsers` |
| 권한 `capability` | 9 | `CapabilityBoundingSet` 없음 · **위험 capability(막음: SYS_ADMIN·SYS_MODULE·SYS_PTRACE·SYS_RAWIO·SYS_BOOT·SYS_TIME·MAC_ADMIN·AUDIT_CONTROL·SETPCAP)** · 권한을 키우는 capability · 모르는 이름 · `~` 부정 · **AmbientCapabilities 위험/`bounding` 밖(막음)** · bounding 없이 ambient · `CAP_` 접두사 누락 |
| 자원 `resource` | 9 | `MemoryMax` 없음 · **`MemoryHigh>MemoryMax`(막음)** · `TasksMax=infinity` · `LimitNOFILE` 없음/1024 미만 · `LimitCORE=infinity` · `StartLimitIntervalSec=0` · **`CPUWeight/IOWeight` 1..10000 밖(막음)** · `OOMPolicy=continue` |
| 로깅 `logging` | 7 | `StandardOutput=null` · `StandardError=inherit` · `SyslogIdentifier` 없음/잘못된 문자 · `LogLevelMax=err` 이하 · `syslog`·`inherit` |
| 의존 `dependency` | 6 | `Requires` 에 `After` 없음 · `Wants` 에 `After` 없음 · **`After` 와 `Before` 동시(막음)** · **자기 참조(막음)** · `DefaultDependencies=no` · `network.target` 만 |
| 설치 `install` | 4 | `WantedBy` 없음 · `RequiredBy` 사용 · `WantedBy` 가 `.target` 아님 · 템플릿에 `DefaultInstance` 없음 |
| 파일 `file` | 7 | **o+w 유닛 파일(막음)** · g+w · 실행 비트 · 0644/0444/0640/0440 밖 · drop-in 이 `.conf` 아님 · `<유닛>.d` 폴더 이름 불일치 · masked |

점수 100 에서 **막음 −25 · 주의 −8 · 참고 0**. 막음이 있으면 **보류**, 주의만 있으면 **주의**, 아니면 **통과**.
모르는 지시어·읽지 못한 것은 통과로 바꾸지 않습니다.

## systemd 처럼 읽는다

- **형식** — `Key=Value`(앞뒤 공백 무시), `#`/`;` 주석, `[Section]`, 줄 끝 `\` 는 **공백으로 바뀌어** 다음 줄과 이어지고
  (이어진 주석 줄은 건너뜀), `X-` 접두사 섹션·옵션은 systemd 처럼 **조용히 무시**합니다.
- **지시어 카탈로그** — `systemd.directives(7)` 최신 문서에서 뽑은 560여 지시어로 섹션별 오타를 잡습니다.
  섹션에 없는 지시어(예: `[Service]` 의 `StartLimitBurst`·`PermissionsStartOnly`)는 `parse-unknown-key`.
- **유효 설정** — 원본 → drop-in(`<유닛>.d/*.conf`, 파일 이름순) 순서로 적용.
  단일 값은 **마지막이 이김**, 목록(`ExecStart`·`Environment`·`CapabilityBoundingSet`·`After` …)은 **누적**,
  빈 값은 `ExecStart`·`Environment`·`CapabilityBoundingSet`·`RestrictAddressFamilies` 등에서 **목록을 비움**.
  drop-in 의 `[Install]` 은 systemd 처럼 무시하고, `.conf` 가 아니거나 폴더 이름이 다른 drop-in 은 적용하지 않습니다.
- **값 해석** — 불리언(21개 벡터), 시간(`5s500ms`·`1min 30s`·`infinity`·`3.1s.2`…), 용량(`512M`·`3.5G3B`·`90%`·`infinity`)
  모두 systemd 의 C 파서 의미를 따릅니다.
- **specifier** — `systemd.unit(5)` 의 38종을 맥락(유닛 이름·인스턴스·런타임 디렉터리…)으로 펼쳐 보여 주고,
  모르는 것·끝의 `%`·템플릿 아닌 유닛의 `%i` 를 잡습니다.
- **Exec 줄** — 접두사 `@ - : + !` 를 떼고 따옴표·이스케이프를 지켜 argv 로 나눕니다. **셸을 거치지 않으므로**
  따옴표 밖 `;`·`&&`·`|`·`$(`·백틱은 인자로 전달된다고 표시합니다.

## 실측 (2026-12-24 KST)

**공개 코퍼스** (`tools/corpus_probe.py` — GitHub 로 받아 분석만, 파일은 저장소에 안 넣음):

| 대상 | 수 | 결과 |
|---|---:|---|
| systemd/systemd **공식 units** | **63개** (762 지시어, **0.086ms/파일**) | 보류 60 · 주의 3 · 통과 0 · 점수 중앙 0 · 최고 **44** · 평균 0.7 · `User=` 있음 3/63 · 하드닝 5종 평균 **0.06개** |
| ├ 자주 걸린 것 | | `NoNewPrivileges` 없음 63 · `MemoryMax` 없음 63 · `DevicePolicy` 없음 63 · `SyslogIdentifier` 없음 63 · `LimitNOFILE` 없음 63 · `PrivateUsers` 없음 63 |
| ├ 파싱 문제 | | **1건 / 1파일** — `systemd-sysinstall.service` 가 `FailureAction=halt` 를 `[Service]` 에 적음(문서상 `[Unit]` 지시어) |
| **GitHub 코드 검색 표본** (6개 검색어, 중복 제거) | **60개** (644 지시어, **0.093ms/파일**) | 보류 60 · 주의 0 · 통과 0 · 점수 중앙 0 · `User=` 있음 24/60 · 하드닝 5종 평균 **0.23개** |
| ├ 걸린 함정 | | **`StartLimitInterval(Sec)`·`StartLimitBurst` 를 `[Service]` 에 적은 파일 5개** · `PermissionsStartOnly`(폐기) 4개 · `X-Fleet` 섹션 1개(이제 systemd 처럼 무시) |
| ├ 파싱 문제 | | **11건 / 7파일** — 전부 모르는 지시어(값 오류 0) |
| 합계 | **123개** (1,406 지시어) | 통과 3(전부 공식 units) · 보류 120 · 파싱 문제 12건 |

**독립 구현 대조** (`tools/crosscheck.py`):

- **systemd 자체 C 테스트 벡터 114/114 일치, 불일치 0** — `test-parse-util.c` 의 `parse_boolean` **21**,
  `parse_size` IEC **27** + SI **27**, `test-time-util.c` 의 `parse_sec` **39**
- Python 표준 `configparser` 로 공식 units 63개를 다시 읽어 **(섹션, 지시어) 673쌍 63/63 파일 일치**

**예제 before → after**: **0/100 보류**(막음 5 · 주의 22 · 참고 10) → **100/100 통과**(참고 2만 남음 — `dep-network-target-only` ·
`struct-documentation-missing`, 사람이 정할 값이라 자동으로 안 고침) · **해결 35** · 새로 생김 0 · `--full` 새 유닛 파일 하나로도 100.

**테스트**: `pytest` **343 passed** (`parse 150 · audit 25 · rule_battery 132(규칙 129 전부 1:1) · fix 9 · report_cli 9 ·
examples 5 · server 13(in-memory + stdio 서브프로세스)`). `git archive` 클린 트리에서도 343 passed.

## 고치기 — 새 파일에만, 쓰고 다시 잰다

- `write_hardened_dropin` 은 원본을 건드리지 않고 `<유닛>.d/99-systemd-guard.conf` 를 씁니다(있는 파일 덮어쓰기 거부).
  `User`·`Group`·`MemoryMax` 는 **사람이 정하고 인자로** 받습니다 — 자동으로 계정을 지어내지 않습니다.
- 비밀 `Environment=` 는 목록을 비우고 안전한 항목만 다시 씁니다 · 비밀은 `EnvironmentFile=-/etc/<이름>/env` 로 안내하고
  **비밀 값은 drop-in 에도 로그에도 남기지 않습니다**.
- `CapabilityBoundingSet` 은 누적 목록이라 **빈 줄(`CapabilityBoundingSet=`)로 먼저 비운 뒤** 안전한 capability 만 남깁니다.
- drop-in 을 얹은 사본으로 다시 채점하고 `compare_audits` 로 **해결·새로 생김·남음**을 셉니다. `--full` 은 유효 설정을 합쳐
  **새 유닛 파일 하나**로 다시 씁니다.
- `harden_plan` 은 ①백업 → ②새 drop-in → ③다시 읽어 채점 → ④`systemd-analyze verify` → ⑤`daemon-reload`·`restart` →
  ⑥`systemctl status`·`journalctl` 순서와 **자동/사람 몫**을 나눕니다.

## 한계 (판정하지 않는 것)

- **실제 systemd 가 이 유닛을 받아들이는지** — `systemd-analyze verify`·`security` 는 이 도구 밖입니다(미리보기로만 안내).
- `ExecStart` 경로·바이너리의 존재·실행 권한, `EnvironmentFile` 안의 내용.
- `User`/`Group` 계정·그룹이 실제로 있는지, 의존 유닛(`Requires`·`Wants`)이 있는지.
- 런타임 상태 — `systemctl status`·`journalctl`·실제 메모리 사용량·cgroup.
- systemd 버전별로 새로 생긴 지시어는 '모르는 지시어' 로 표시될 수 있습니다(카탈로그는 latest 문서 기준).
- 샌드박스 노출 % 는 `systemd-analyze security` 의 항목을 본뜬 **자체 계측**이며 systemd 의 점수와 같은 값이 아닙니다.

## MCP 붙이는 법

```json
{"mcpServers": {"systemd-guard": {
  "command": "python", "args": ["-m", "systemd_guard.server"],
  "env": {"SYSTEMD_GUARD_DIR": "/path/to/unit-files"}}}}
```

`SYSTEMD_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않습니다.

**툴 25개**: `reset` · `load_unit` · `load_unit_text` · `load_dropin` · `load_dropin_text` · `set_context` ·
`effective_unit` · `parse_report` · `exec_report` · `specifier_report` · `sandbox_report` · `capability_report` ·
`resource_report` · `logging_report` · `dependency_report` · `install_report` · `audit` · `findings` · `harden_plan` ·
`write_hardened_dropin` · `write_hardened_unit` · `compare_audits` · `rule_catalog` · `explain_rule` · `overview`.

## CLI

```bash
pip install -e ".[dev]"
systemd-guard check examples/before/webhook-relay.service --plan --sandbox
systemd-guard check examples/before/webhook-relay.service \
    --dropin examples/after/webhook-relay.service.d/99-systemd-guard.conf
systemd-guard fix examples/before/webhook-relay.service --out hardened.conf \
    --user webhook --group webhook --memory-max 512M        # 새 파일만 · 원본 덮어쓰기 거부
systemd-guard fix examples/before/webhook-relay.service --out new.service \
    --user webhook --group webhook --full                   # 새 유닛 파일 하나로
systemd-guard effective examples/before/webhook-relay.service \
    --dropin examples/after/webhook-relay.service.d/99-systemd-guard.conf
systemd-guard catalog --area sandbox
systemd-guard explain svc-user-missing
```

종료 코드: 0 통과 · 1 주의 · 2 보류. 옆에 `<유닛>.d/` 폴더가 있으면 자동으로 읽습니다(`--no-auto-dropins` 로 끔).

## 폴더

```
systemd_guard/  catalog.py(지시어 이름) · rules.py · unitfile.py · bundle.py · audit.py · fix.py · report.py · cli.py · server.py
examples/       before/webhook-relay.service · after/webhook-relay.service.d/99-systemd-guard.conf · README.md
tests/          343개 (규칙 배터리 129 포함)
tools/          corpus_probe.py · crosscheck.py
reels/          build_audio.py · build_reels.py · verify.py
reels-day38.mp4 · reels-day38-poster.png · instagram-caption.md
```

## 라이선스

이 Day 의 코드는 **MIT**. 원본 [openSUSE/systemd-mcp](https://github.com/openSUSE/systemd-mcp) (MIT) ·
[systemd-services 스킬](https://github.com/sickn33/agentic-awesome-skills/tree/main/plugins/agentic-awesome-skills/skills/systemd-services) (MIT) 의 설계만 참고했고 코드는 복사하지 않았습니다.
지시어 이름 카탈로그는 systemd 문서(`systemd.directives(7)`·`systemd.unit(5)`)에서 이름만 추출했습니다.
