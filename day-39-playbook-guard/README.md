# playbook-guard — Ansible 플레이북을 실행하기 전에, 호스트에 닿기 전에 읽는 MCP

> **Day 39** · [YawLabs/ansible-mcp](https://github.com/YawLabs/ansible-mcp) × [konstruktoid/hardened-images `ansible-verification-loop` 스킬](https://github.com/konstruktoid/hardened-images/blob/master/.agents/skills/ansible-verification-loop/SKILL.md)

Ansible 은 YAML 1.1 파서로 플레이북을 읽습니다. 그래서 따옴표 없는 `mode: 0644` 는 **정수 420**,
`mode: 644` 는 **10진수 644 = 0o1204** 가 되고, `off`·`no` 는 문자열이 아니라 **불리언**이며,
`1:30` 은 **90**, `1.10` 은 **1.1** 이 됩니다. 그리고 태스크는 적어 둔 대로 도는 게 아니라
**play → block → role → task 로 상속된 유효값** 대로 돕니다 — `become`, `when`, `tags`, `no_log`,
`check_mode`, `environment`.

playbook-guard 는 Ansible 프로젝트 한 묶음(플레이북 + 역할 + `ansible.cfg` + 인벤토리 +
`requirements.yml` + 변수 파일)을 **실행하지 않고** 읽어, 정적 include/import/roles 를 묶음 안에서
풀고 고민감 경로를 표시한 뒤 규칙 **133종**으로 점수·판정(통과/주의/보류)을 냅니다.
고칠 수 있는 것은 **새 파일에만** 쓰고 다시 읽어 채점하며, 나머지는 '사람 몫'과
**저장소가 가진 도구로 하는 검증 계획**으로 남깁니다. 아무것도 실행하지 않습니다.

```
$ playbook-guard check examples/before
묶음: 파일 8개 (ansible.cfg 1 · 변수 1 · 역할 메타 1 · 요구사항 1 · 인벤토리 1 · 태스크 파일 1 · 플레이북 1 · 핸들러 파일 1) · 역할 1개 · 플레이 1개 · 태스크 16개 · 핸들러 1개
점수 0/100 · 판정 보류 (막음 21 · 주의 34 · 참고 31 · 확인 0)
  [cfg-host-key-checking-off] host_key_checking = False (ansible.cfg)
  [play-remote-user-root] remote_user: root (site.yml:2)
  [secret-var-plaintext] `app_db_password` 평문 — 값은 출력하지 않습니다 (group_vars/all.yml:2)
  [yaml11-mode-bare-int] mode: 644 → 10진 정수 644(0o1204) — `'0644'` (roles/webapp/tasks/main.yml:20)
  [module-command-metachar] command 에 셸 연산자: … && echo done (roles/webapp/tasks/main.yml:35)
  …

$ playbook-guard check examples/after
점수 100/100 · 판정 통과 (막음 0 · 주의 0 · 참고 18 · 확인 0)
```

## 원본 2개 (실제 공개 저장소, 2026-12-25 확인)

| 원본 | 라이선스 | ★ | 최근 푸시 | 가져온 설계 |
|---|---|---|---|---|
| [YawLabs/ansible-mcp](https://github.com/YawLabs/ansible-mcp) (TypeScript, 툴 11개) | MIT | 1 | 2026-12-24 | **YAML 1.1 aware** — Ansible 이 `off` 를 false 로, `0755` 를 493 으로 읽는다는 것을 알고 "틀렸을 수 있다"고 말한다 → 이 도구의 `yaml11` 영역 전체(따옴표 없는 8진·10진 mode, 60진, 1.10→1.1, 노르웨이 `NO`, 값 없는 null). **읽기 전용 by construction** — 플레이·`--check`·호스트 연결·볼트 해제를 하지 않는다 → 아무것도 실행하지 않고 묶음 밖은 `확인(hold)` 으로. **"유효하다고 말하지 않는다"** — 옵션 판단이 끝난 곳까지만 말하고 판단 못 한 곳을 이름으로 댄다 → 카탈로그 밖 모듈은 `module-unknown`(확인), 묶음 밖 역할·동적 include 는 확인. **인벤토리 변수는 이름만/가림** → 비밀 값은 읽되 출력하지 않는다. `ansible_module_doc`·`ansible_check_task_args` 의 관점(설치된 것 기준 확인, 별칭·필수 인자·선택지·`mode: 0755`) → 모듈 카탈로그와 필수 인자 `yaml11-empty-value`. |
| [konstruktoid/hardened-images `ansible-verification-loop` 스킬](https://github.com/konstruktoid/hardened-images/blob/master/.agents/skills/ansible-verification-loop/SKILL.md) (SKILL.md) | Apache-2.0 | 94 | 2026-12-24 | **편집만으로 끝났다고 말하지 않는다 — 저장소가 실제로 가진 도구(molecule·tox·ansible-lint·Makefile·CI)로 검증 루프를 돈다** → `verification_plan`(저장소 도구를 찾아 `--syntax-check` → lint → `--check --diff` → 카나리 1대 → 멱등성 재실행 changed=0 → 서비스·로그). **SSH·sudo·PAM·audit·SELinux/AppArmor·방화벽·마운트·sysctl·서비스·인증 인접 태스크는 문서와 무관하게 고민감** → `sensitive` 영역(11종)과 검증 계획의 '카나리 한 대'. **`argument_specs`·`meta/platforms`·기본값을 같이 갱신** → 역할 계약 규칙(`dep-role-argument-specs-missing`·`dep-role-meta-*`). **고치기 전에 대상·범위를 보고, 저장소 관례를 먼저 잰다** → 읽기 먼저(`audit`) · `harden_plan` 의 자동/사람 분리 · 원본 덮어쓰기 거부. |

두 원본의 **코드는 한 줄도 복사하지 않았습니다**(라이선스 표기만). YAML 1.1 노드 파서, 모델, 규칙 133종,
고치기, 보고서를 직접 구현했습니다. 런타임 의존성은 `mcp` 와 (이미 Ansible 생태계 기본인) `PyYAML` 뿐입니다.

## 무엇을 재는가 — 규칙 133종 (막음 33 · 주의 54 · 참고 39 · 확인 7)

| 영역 | 규칙 수 | 예 |
|---|---:|---|
| 문법·구조 `parse` | 14 | YAML 오류·여러 문서·최상위가 목록 아님 · **중복 키(마지막이 이김)** · 병합 키 `<<` · BOM·CRLF·탭 · 모르는 플레이 키 · **hosts 없음** · 빈 플레이 · 안 닫힌 Jinja |
| YAML 1.1 `yaml11` | 8 | **`mode: 644` → 10진 644(막음)** · 따옴표 없는 `0755` → 493 · `1:30` → 90 · 문자열 자리 `no`/`off` → false · **`state: no` → false(막음)** · `1.10` → 1.1 · **`NO` → false** · 값 없는 null |
| 플레이 `play` | 10 | `hosts: all` · `remote_user: root`(막음) · 이름·`serial` 없음 · `strategy: free` · `connection: local`+become · 인벤토리에 없는 그룹(확인) · `gather_facts: false` · `max_fail_percentage: 0` · `vars_prompt` |
| 권한 `become` | 7 | 플레이 전체 `become` · `become_user` 없음 · `become_method: su` · **평문 become 비밀번호(막음)** · `delegate_to: localhost`+become · root 불필요 모듈에 become · `become_user: root` |
| 태스크 `task` | 17 | name 없음 · `ignore_errors` · **`failed_when: false`(막음)** · `changed_when: false` · `check_mode: false` · `when` 에 `{{ }}` · `with_items` · `until`/`retries` 짝 · `local_action` · **모듈 둘 이상(막음)** · 모듈 없음(막음) · 모르는 `meta` · `register` 미사용 · `async`+`poll: 0` |
| 모듈 `module` | 26 | **`include` 제거됨(막음)** · FQCN 아님 · 카탈로그 밖(확인) · **`command` 에 셸 연산자(막음)** · 셸 기능 없는 `shell` · 파이프+pipefail 없음 · `command` 의 `~` · `raw`·`script` · `state: latest` · `apt upgrade` · **세계 쓰기 mode(막음)** · recurse+권한 · **sudoers·sshd_config 무검증(막음)** · lineinfile regexp 없음 · get_url http · **`validate_certs: false`(막음)** · checksum 없음 · **user password 평문(막음)** · **cron name 없음(막금)** · debug 빈 값 · 상대 `chdir` · **mode 없음** |
| 멱등성 `idempotency` | 7 | 명령에 `creates`·`removes`·`changed_when` 없음 · `changed_when: true` · `copy: content:` · `unarchive` `creates` 없음 · `git` HEAD · `pip` 고정 없음 · `file: touch` |
| 비밀 `secret` | 10 | **변수 파일 평문(막음)** · **인라인 평문(막음)** · **인벤토리 평문(막음)** · **`debug` 가 비밀을 찍음(막음)** · `set_fact` 비밀 · `no_log` 누락 · `environment` 비밀 · `uri` Authorization · **개인키 본문(막음)** · `lookup('pipe')` |
| 핸들러 `handler` | 5 | notify 대상 없음 · 안 쓰는 핸들러 · **name 없는 핸들러(막음)** · 동적 notify(확인) · 이름 중복 |
| 역할·의존 `dependency` | 10 | 묶음 밖 역할(확인) · meta 없음 · platforms·min_ansible_version 없음 · defaults 없음 · `argument_specs.yml` 없음 · `requirements.yml` version 없음 · requirements 없음 · **include/import 파일 없음(막음)** · 동적 include(확인) |
| 설정·인벤토리 `config` | 8 | **`host_key_checking = False`(막음)** · **`StrictHostKeyChecking=no`(막음)** · inventory 경로 없음(확인) · vault_password_file 없음(확인) · **인벤토리 root 접속(막음)** · **평문 비밀번호(막음)** · cfg remote_user root(막음) · ansible.cfg 없음 |
| 민감 경로 `sensitive` | 11 | sshd · sudo · PAM/계정 · 감사 · SELinux/AppArmor · 방화벽 · 마운트 · sysctl/모듈 · systemd · cron · 커널/부트 (전부 참고 — 바꾸기 전후 검증을 요구) |

점수 100 에서 **막음 −25 · 주의 −8 · 참고·확인 0**. 막음이나 확인이 있으면 **보류**, 주의만 있으면 **주의**, 아니면 **통과**.
카탈로그 밖 모듈·묶음 밖 역할·동적 include·빈 인벤토리는 통과로 바꾸지 않습니다.

## Ansible 처럼 읽는다

- **YAML 1.1 노드 트리** — `yaml.compose` 로 줄 번호·열·따옴표 스타일·해석된 태그(bool/int/float/null)를 단 노드를 만든다.
  중복 키는 **마지막 값**을 쓰고(Ansible/PyYAML 과 같이) 앞의 것을 `parse-duplicate-key` 로 표시한다.
  블록 스칼라(`|`·`>`)는 Jinja 개수 검사에서 뺀다(JSON 중괄호 오탐 방지).
- **자유 형식 인자** — `copy: src=a dest=/b mode=0644` 같은 free-form `k=v` 를 shlex 로 나눠 모듈 인자로 넣는다.
  `command: /bin/x --y creates=/tmp/z chdir=/srv` 는 명령 문자열과 `creates`·`chdir` 를 분리한다.
- **플레이 순서** — `pre_tasks` → `roles`(의존성 먼저, 사이클은 멈춤) → `tasks` → `post_tasks`, 핸들러는 플레이 것과 역할 것.
  `block`·`rescue`·`always` 는 컨텍스트를 물려 펼친다.
- **상속** — play → block → role → task 순서로 `become`·`become_user`·`become_method`·`when`·`tags`·`no_log`·
  `check_mode`·`delegate_to`·`environment`·`vars` 를 계산한다(`effective_task` 로 유효값과 출처를 본다).
- **정적 include/import** — `include_tasks`·`import_tasks`·`include_role`·`import_role`·`import_playbook`·`vars_files`
  를 묶음 안에서 풀어(확장자 없으면 `.yml/.yaml/.json` 도 시도) **그 자리에** 펼치고 상속을 물려준다.
  없는 파일은 막음(`dep-ref-missing-file`), `{{ }}` 경로는 확인(`dep-ref-dynamic`).
- **인벤토리** — INI(`[group]`·`[group:vars]`·`[group:children]`·호스트 인라인 `k=v`)와 YAML 인벤토리,
  여러 인벤토리는 합집합. 패턴 `all`·그룹·`a:b`·`!제외`·`*`·`group[0]` 을 해석하고, 그룹이 없으면 확인(hold).
- **ansible.cfg** — INI 를 키 소문자 그대로 읽어 `host_key_checking`·`remote_user`·`inventory`·`vault_password_file`·
  `ssh_args` 를 검사한다.
- **역할 자체가 저장소인 경우** — 루트에 `tasks/main.yml` 이 있으면 저장소 이름의 역할로 인식한다.

## 실측 (2026-12-25 KST, 원문은 저장소에 넣지 않음)

**공개 코퍼스** (`tools/corpus_probe.py` — GitHub 에서 받아 분석만 : ansible/ansible-examples ·
geerlingguy/ansible-for-devops · kubernetes-sigs/kubespray · geerlingguy/internet-pi ·
geerlingguy/ansible-role-nginx · konstruktoid/hardened-images):

| 대상 | 수 | 결과 |
|---|---:|---|
| 프로젝트 묶음 (가장 가까운 `ansible.cfg`·`roles`·`inventory` 루트) | **35개** | 파일 1,258개 로드 · 오류 0 · **9ms/프로젝트** · 전체 3.0초 |
| 플레이북 / 플레이 / 태스크 / 핸들러 / 역할 | **186 / 300 / 1,233 / 68 / 109** | 보류 33 · 주의 2 · 통과 0 · 점수 중앙 0 · 최고 100(`hardened-images/config` — 대신 확인 37) |
| 걸린 것 합계 | 막음 134 · 주의 1,960 · 참고 1,143 · 확인 272 | |
| 막음 상위 | | `play-remote-user-root` 33 · `secret-var-plaintext` 30 · `task-failed-when-false` 21 · `secret-inline-plaintext` 12 · `cfg-host-key-checking-off` 9 · `yaml11-bool-as-state` 9 · `module-include-removed` 8 · `module-tls-verify-off` 5 |
| 주의 상위 | | `module-unqualified` 1,171 · `become-user-missing` 263 · `dep-role-not-in-bundle`(확인) 209 · `idem-command-no-creates` 142 · `module-file-mode-missing` 101 · `play-name-missing` 138 · `task-with-items` 109 |
| YAML 1.1 함정 | | 따옴표 없는 8진 `mode` **32** · `state: no` 같은 불리언 state **9** · 빈 파일 14 · 빈 플레이 3 · hosts 없음 1 · 안 닫힌 Jinja 1(kubespray `fedora-coreos.yml` — 실제 버그) |
| 고민감 경로 | **127태스크** | 방화벽 61 · SELinux/AppArmor 33 · systemd 22 · 마운트 4 · cron 4 · SSH 2 · sudo 1 |

**독립 구현과 대조** (`tools/crosscheck.py` — `ansible-core` 2.21.7 · `ansible-lint` 26.11.1, 2026-12-25):

- **`ansible-playbook --syntax-check` 188개 플레이북**: 일치 **105** · 환경 제한(역할·컬렉션 미설치 — 우리는 확인(hold)으로 잡음)
  **83** · 판정 가능 105개 중 **100.0% 일치** · 우리만 막음 **0** · 설명 안 되는 불일치 **0** · 중앙 313ms.
- **`ansible-lint --offline` 15개 프로젝트(1,032 이슈)**: 겹치는 규칙의 `(규칙, 파일)` 쌍을 파일 단위로 비교해
  lint **150** · 우리 **254** · 둘 다 **104** → lint 커버리지 **69.3%**. 규칙별 —
  `risky-file-permissions` 16/14/8 · `no-changed-when` 20/25/17 · `command-instead-of-shell` 12/14/11 ·
  `fqcn[action-core]` 62/73/41 · `risky-octal` 1/8/1 · `package-latest` 3/4/3 · `syntax-check[unknown-module]` 24/20/17.
  차이는 주로 lint 가 알려진 주의 규칙(인자 나열·이름 대소문자 등)까지 넓게 잡고, 우리는 `get_url`·`unarchive` 같은
  일부 모듈의 mode 누락을 보지 않는 데서 나온다.

**예제 before → after**: **0/100 보류**(막음 21 · 주의 34 · 참고 31 · 규칙 48종) → **100/100 통과**(막음 0 · 주의 0 ·
참고 18 · 규칙 7종) · **해결 41종** · 새로 생김 0. 자동 수정만 두 파일에 적용하면 **자동 25건 → 규칙 10종 해결**,
막음 21→16 · 주의 34→13 — 남은 것은 비밀 값(vault)·`hosts` 범위·`become` 범위·`failed_when` 같은 **사람 몫**.

**테스트**: `pytest` **275 passed** (`yaml11 39 · model 34 · rule_battery 135(규칙 133 전부 1:1) · audit 18 ·
fix 12 · report_cli 14 · examples 6 · server 12(in-memory + stdio 서브프로세스) · tools 5`).
`git archive` 클린 트리에서도 275 passed.

## 고치기 — 새 파일에만, 쓰고 다시 잰다

- 자동으로 고치는 것: 짧은 모듈 이름 → FQCN · `shell`(셸 기능 없음) → `ansible.builtin.command` ·
  따옴표 없는 8진/10진 `mode` → `'0644'` · `state: latest` → `present` · `validate_certs: false` → `true` ·
  `get_url` http → https · 민감 설정(sudoers·sshd_config) `validate:` 추가 · 비밀 인자 태스크에 `no_log: true`.
- 줄 번호·열을 YAML 노드에서 가져와 **토큰만 바꾸거나 줄을 끼워 넣는다** — 주석·들여쓰기·줄바꿈을 그대로 둔다.
  흐름 스타일(`{...}`)·자유 형식 인자처럼 안전하게 못 고치는 것은 건너뛰고 `skipped` 에 남긴다.
- 원본 덮어쓰기 거부(이미 있는 파일은 `FileExistsError`) · 출력은 `.yml/.yaml` · 쓰고 clone 을 다시 읽어 채점한 뒤
  `compare_audits` 로 **해결·새로 생김·남음**을 센다.
- `harden_plan` 은 자동/사람을 나눈다 · `verification_plan` 은 저장소에 **실제로 있는** molecule·tox·ansible-lint·
  Makefile·GitHub Actions 를 찾아 `--syntax-check` → lint → `--check --diff` → 카나리 1대 → 멱등성 재실행(changed=0) →
  서비스·로그 순서를 만든다. **이 도구는 그 명령을 실행하지 않는다.**

## 한계 (판정하지 않는 것)

- `ansible-playbook`·`ansible-lint`·`molecule` 을 **실행하지 않는다** — 실제로 도는지·결과는 판정하지 않는다.
- **묶음 밖** — 동적 include, 외부 컬렉션 역할, 인벤토리 밖 호스트, 설치된 컬렉션 버전의 모듈 옵션·기본값은
  풀지 못해 `확인(hold)` 으로 남긴다(통과로 바꾸지 않는다).
- **YAML 병합 키 `<<`** 로 펼쳐진 값·앵커 별칭의 최종 모양은 판정하지 않는다(`parse-merge-key`).
- 호스트의 실제 상태(파일·서비스·방화벽 규칙)와 실행 결과, `--check` 가 실제로 바꿀 내용은 판정하지 않는다.
- 비밀 값은 읽되 **출력하지 않는다** — 볼트 안 값이 안전한지·복호화되는지는 판정하지 않는다.
- 카탈로그는 `ansible.builtin` 70개 + 다른 컬렉션 63개 이름 기준이며, 버전에 따라 옵션이 달라질 수 있다.

## MCP 붙이는 법

```json
{"mcpServers": {"playbook-guard": {
  "command": "python", "args": ["-m", "playbook_guard.server"],
  "env": {"PLAYBOOK_GUARD_DIR": "/path/to/ansible-project"}}}}
```

`PLAYBOOK_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않습니다.

**툴 28개**: `reset` · `load_project` · `load_playbook_text` · `load_file_text` · `project_report` · `list_plays` ·
`list_tasks` · `get_task` · `yaml_report` · `play_report` · `become_report` · `module_report` · `secret_report` ·
`idempotency_report` · `handler_report` · `dependency_report` · `config_report` · `sensitivity_report` ·
`verification_plan` · `audit` · `findings` · `harden_plan` · `write_hardened_playbook` · `compare_audits` ·
`find_in_project` · `rule_catalog` · `explain_rule` · `overview`.

## CLI

```bash
pip install -e ".[dev]"
playbook-guard check examples/before --grouped --plan --verification
playbook-guard check examples/after --json
playbook-guard fix examples/before/site.yml --out /tmp/out/site.yml   # 새 파일만 · 원본 덮어쓰기 거부
playbook-guard catalog --area yaml11
playbook-guard explain yaml11-mode-bare-int
playbook-guard overview
```

종료 코드: 0 통과 · 1 주의 · 2 보류.

## 폴더

```
playbook_guard/  catalog.py(키워드·모듈·민감 경로) · rules.py(133) · yaml11.py · model.py · audit.py · fix.py · report.py · cli.py · server.py
examples/        before/ · after/ — 같은 웹앱 배포를 고친 판 · README.md
tests/           275개 (규칙 배터리 133 포함)
tools/           corpus_probe.py · crosscheck.py
reels/           build_audio.py · build_reels.py · verify.py
reels-day39.mp4 · reels-day39-poster.png · instagram-caption.md
```

## 라이선스

이 Day 의 코드는 **MIT**. 원본 [YawLabs/ansible-mcp](https://github.com/YawLabs/ansible-mcp) (MIT) ·
[konstruktoid/hardened-images `ansible-verification-loop`](https://github.com/konstruktoid/hardened-images/blob/master/.agents/skills/ansible-verification-loop/SKILL.md) (Apache-2.0) 의 설계만 참고했고 코드는 복사하지 않았습니다.
모듈·키워드 이름 카탈로그는 Ansible community documentation 의 이름만 옮긴 데이터입니다.
공개 저장소 원문은 내려받아 분석만 하고 저장소에 넣지 않았습니다.
