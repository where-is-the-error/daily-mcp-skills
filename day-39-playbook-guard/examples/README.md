# examples — 같은 웹앱 배포를 before → after 로

`before/` 는 작은 Ansible 프로젝트 하나(`site.yml` + 역할 `webapp` + 인벤토리 + `ansible.cfg` +
`group_vars` + `requirements.yml`)이고, `after/` 는 같은 일을 하되 실행 전에 읽어야 하는 것을 고친 판입니다.
**이 예제는 실행하지 않고 읽기만 합니다** (`ansible-playbook`·`ansible-lint` 는 이 저장소가 아니라
직접 돌리는 검증 루프입니다).

## before → after 실측 (2026-12-25)

```
$ playbook-guard check examples/before
점수 0/100 · 판정 보류 (막음 21 · 주의 34 · 참고 31 · 확인 0)   ← 규칙 48종 적중
$ playbook-guard check examples/after
점수 100/100 · 판정 통과 (막음 0 · 주의 0 · 참고 18 · 확인 0)    ← 규칙 7종(전부 참고)
```

- 해결한 규칙 **41종** · 새로 생긴 규칙 0종.
- **자동 수정만**(`playbook-guard fix`) 두 파일에 적용: 자동 25건 → 규칙 **10종** 해결,
  막음 21 → 16 · 주의 34 → 13. 나머지는 값·권한·범위를 사람이 정해야 하는 것(비밀 값 vault,
  `hosts` 범위, `become` 범위, `failed_when` 등)이라 `harden_plan` 이 '사람'으로 나눕니다.

## before 에 심어 둔 것 (걸린 규칙 일부)

| 파일 | 심은 것 | 잡은 규칙 |
|---|---|---|
| `ansible.cfg` | `host_key_checking = False` · `remote_user = root` · `StrictHostKeyChecking=no` | `cfg-host-key-checking-off` · `cfg-remote-user-root` · `cfg-ssh-args-insecure` (막음) |
| `inventory/hosts.ini` | `ansible_user=root` · `ansible_password=…` 평문 | `inv-root-user` · `inv-plaintext-password` (막음) |
| `group_vars/all.yml` | `app_db_password`·`app_api_token` 평문 | `secret-var-plaintext` (막음) |
| `site.yml` | `hosts: all` · 플레이 전체 `become: yes` · `remote_user: root` · `vars_prompt` · 비밀을 찍는 `debug` | `play-hosts-all` · `become-play-level` · `play-remote-user-root` · `play-vars-prompt` · `secret-debug-secret` |
| `roles/webapp/tasks/main.yml` | `apt: state=latest` · `user: password` 평문 · `mode: 0644`(정수 420) · `mode: 644`(10진 644 = 0o1204) · `shell: ufw allow …` · `get_url` http + `validate_certs: false` · `command: … && …` + `ignore_errors` + `failed_when: false` · sudoers `lineinfile` 무검증 · sshd_config `copy` 무검증 · 없는 핸들러 `notify: reload webap` | `module-state-latest` · `module-user-password-plain` · `yaml11-mode-octal-int` · `yaml11-mode-bare-int` · `module-shell-where-command` · `module-get-url-http` · `module-tls-verify-off` · `module-command-metachar` · `task-ignore-errors` · `task-failed-when-false` · `module-lineinfile-sudoers-validate` · `module-copy-no-validate` · `handler-notify-missing` |

## after 에서 바꾼 것

- `ansible.cfg` — `host_key_checking = True` · `remote_user = deploy` · 안전한 `ssh_args`
- 인벤토리 — `ansible_user=deploy`, 비밀번호 없음
- `group_vars/all.yml` — `lookup('env', …)` 로 값 분리(vault·환경 변수)
- `site.yml` — `hosts: web` · `serial: 1` · 플레이 전체 `become` 제거(필요한 태스크에만) · `vars_prompt`·비밀 `debug` 제거 · `uri` 에 `validate_certs: true` + `until`/`retries` · `file` 에 `mode`
- `roles/webapp/` — FQCN · `state: present` · `mode: "0644"` 문자열 · `template` + `validate:` (sshd_config·sudoers) · `lineinfile` 에 `regexp` + `validate` · https + `checksum` · `command` + `creates` · `get_url` `mode: "0755"` · `ufw` 는 `community.general.ufw` + `loop` · 핸들러 2개와 `notify` 연결 · `defaults/main.yml` · `meta/argument_specs.yml` · `meta` 에 `min_ansible_version`·`platforms`

## 직접 해 보기

```bash
playbook-guard check examples/before --grouped --plan --verification
playbook-guard fix examples/before/site.yml --out /tmp/out/site.yml
playbook-guard catalog --area yaml11
```

> `fix` 는 **새 파일에만** 씁니다. 이미 있는 파일 경로를 주면 덮어쓰기를 거부합니다.
