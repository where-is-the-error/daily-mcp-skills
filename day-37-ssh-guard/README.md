# ssh-guard — SSH 설정을 sshd(8)·ssh(1) 처럼 읽고, 잠금 없이 조이는 MCP

> **Day 37** · [DeerYang/server-security-init-skill](https://github.com/DeerYang/server-security-init-skill) × [tufantunc/ssh-mcp](https://github.com/tufantunc/ssh-mcp)

비밀번호 로그인을 끄면 안전해 보입니다. 그런데 `PasswordAuthentication no` 만 넣고 키가 설치돼 있는지
확인하지 않으면 **아무도 로그인할 수 없는 서버**가 됩니다. 그리고 sshd 는 "적어 둔 줄"을 읽는 게 아니라
**규칙서**를 읽습니다 — 같은 지시어는 **먼저 나온 값**이 이기고, `Include` 는 그 자리에 파일을 끼워 넣고,
`Match` 뒤의 줄은 조건이 맞는 접속에만 적용되고 `Match all` 로 끝납니다. `sshd -T` 가 진실이고,
systemd `ssh.socket` 이 리스너를 쥐고 있으면 `Port` 를 바꿔도 실제로 옮겨지지 않습니다.

ssh-guard 는 sshd_config · ssh_config · authorized_keys · known_hosts · 공개키 · 개인키를
**OpenSSH 가 읽는 방식 그대로** 읽어 유효 설정을 계산하고, 규칙 **142종**으로 점수·판정(통과/주의/보류)을 냅니다.
고칠 수 있는 것은 **새 파일**에만 쓰고 다시 읽어 채점하며, 키가 확인되지 않은 채 비밀번호를 끄는 설정은
통과가 아니라 **보류(확인)** 로 둡니다. 개인키 내용은 읽어도 출력하지 않습니다.

```
$ ssh-guard check examples/before/sshd_config --ssh-config examples/before/ssh_config \
      --authorized-keys examples/before/authorized_keys --known-hosts examples/before/known_hosts \
      --key examples/before/id_ed25519_before --user root --host web1.example.com \
      --addr 203.0.113.10 --lport 22 --alias web1 --now 2026-12-23T00:00:00Z --grouped
sshd_config sshd_config (34줄 적용) · ssh_config ssh_config (별칭 web1) · authorized_keys authorized_keys(5키) · …
점수 0/100 · 판정 보류 (막음 24 · 주의 32 · 참고 8 · 확인 0)
── 막음 24건
  [sshd-permit-root-yes] PermitRootLogin yes (sshd_config:4)
  [crypto-kex-weak] diffie-hellman-group1-sha1(SHA-1), … (sshd_config:28)
  [ak-root-unrestricted] root 키 SHA256:… — 옵션 없음 (authorized_keys:1)
  …
$ ssh-guard check examples/after/…   # (chmod 600 examples/after/id_ed25519_after 후)
점수 100/100 · 판정 통과 (막음 0 · 주의 0 · 참고 0 · 확인 0)
before 0/100 보류 → after 100/100 통과 · 해결 60개 · 새로 생김 0개
```

## 원본 2개 (실제 공개 저장소)

| 원본 | 라이선스 | ★ | 최근 푸시 | 가져온 설계 |
|---|---|---|---|---|
| [DeerYang/server-security-init-skill](https://github.com/DeerYang/server-security-init-skill) (`server-security-init/SKILL.md`) | MIT | 41 | 2026-08-24 | **잠금 없이 조이는 순서** — 먼저 읽고, 병렬 접근 경로를 추가해 **별도 SSH 프로세스로 키 로그인을 확인한 뒤에만** 옛 경로를 닫는다. `sshd -T`·`sshd -T -C` 가 서버 쪽 진실, `ssh.socket` 은 `sshd_config` 와 별개로 리스너를 쥘 수 있다, 공개키는 `ssh-keygen -lf` 로 검증, 개인키·비밀은 출력하지 않는다, 손대기 전 백업과 되돌리기. 이 도구는 그 태도를 '사람의 절차'에서 **'파일 한 벌과 채점'** 으로 옮겨, 비밀번호를 끄고 키가 확인되지 않으면 통과가 아니라 **보류(확인)** 로 두고, 잠금 확인 순서(① 백업 → ② 병렬 경로 → ③ 확인 → ④ 닫기 → ⑤ 실제 상태 확인)를 `harden_plan` 으로 낸다 |
| [tufantunc/ssh-mcp](https://github.com/tufantunc/ssh-mcp) | MIT | 976 | 2026-12-19 | **설정을 OpenSSH 처럼 해석한다** — 첫 값이 이김(IdentityFile·CertificateFile 은 누적), `Host`/`Match` 패턴(대소문자·부정), `Include` 는 `Host` 블록 안에서 조건부, `%h %p %r %u %d` 토큰, 호스트 키 신뢰(핀·StrictHostKeyChecking), 키 파일 권한(개인키 0600)·설정 파일이 그룹/월드 쓰기면 거부, `.pub` 는 IdentityFile 로 쓰지 않음, 비밀번호를 CLI 인자로 남기지 않음, 출력에서 비밀을 지운다. 이 도구는 그 규칙을 클라이언트 `~/.ssh/config` 유효 설정과 호스트 키·알고리즘 검사로 옮겼다 |

두 원본의 **코드는 한 줄도 복사하지 않았습니다**(License 표기만). sshd_config·ssh_config 파서, OpenSSH 공개키
와이어 형식·인증서 파서, openssh-key-v1 개인키 메타데이터 리더, authorized_keys·known_hosts 파서, 규칙 142종과
보고서를 직접 구현했습니다. 런타임 의존성은 `mcp` 뿐입니다. 대조에 쓴 `cryptography`·`paramiko` 는 crosscheck 선택 의존성입니다.

## 무엇을 재는가 — 규칙 142종 (막음 39 · 주의 69 · 참고 33 · 확인 1)

| 영역 | 규칙 수 | 예 |
|---|---:|---|
| 파싱 `parse` | 10 | 빈 파일 · 값 없는 줄 · 모르는 지시어(오타) · Include 대상 없음 · 중복(첫 값만 적용) · 평가 못 한 Match · 알 수 없는 Match 조건 · 안 닫힌 따옴표 · Port 범위 |
| 키 파싱 `keyparse` | 4 | 읽지 못함 · base64 · 모르는 키 형식 · blob 뒤 남은 바이트 |
| authorized_keys 파싱 `akparse` | 2 | 해석 실패 · 모르는 옵션 |
| known_hosts 파싱 `khparse` | 1 | 해석 실패 · 모르는 @마커 |
| sshd 정책 `sshd` | 34 | PermitRootLogin yes(막음) · PermitEmptyPasswords yes(막음) · PubkeyAuthentication no(막음) · StrictModes no(막음) · GatewayPorts yes(막음) · LoginGraceTime 0(막음) · Protocol 1(막음) · PasswordAuthentication/KbdInteractive yes · MaxAuthTries>4 · AllowUsers 없음/root/와일드카드 · AuthorizedKeysFile 절대경로 · X11·TCP forwarding·tunnel·agent forwarding · UseDNS · ClientAliveInterval 0 · LogLevel ERROR · Banner 없음 · 폐기 지시어 · Subsystem sftp 없음 |
| 알고리즘 `crypto` | 19 | SHA-1 KEX(block) · CBC/3DES/RC4(block) · MD5/96비트 MAC(block) · DSA HostKey(block) · ed25519 HostKey 없음 · ssh-rsa 서명 허용 · Hostbased/CA 서명에 ssh-rsa · curve25519/AEAD/-etm 없음 · 항목 1개 · 클라이언트 쪽 5종 |
| ssh 클라이언트 `client` | 17 | StrictHostKeyChecking no/off(block) · UserKnownHostsFile /dev/null(block) · 암호 없는 IdentityFile(block) · 키 권한 느슨(block) · ForwardAgent/X11 · ProxyCommand · User root · IdentityFile 없음/.pub · IdentitiesOnly 없음 · Host * 가 먼저 |
| authorized_keys `ak` | 17 | 옵션 없는 키 · root 의 옵션 없는 키(block) · from="*" · 포워딩 열림 · permitopen="any"(block) · permitlisten="any" · cert-authority · DSA(block) · RSA<2048(block) · RSA2048 · 중복·빈 파일·만료·environment·tunnel·8KB 초과 |
| known_hosts `kh` | 8 | 비어 있음 · 지정 호스트 없음 · DSA/RSA<2048(block) · RSA2048 · 와일드카드 호스트 · 같은 호스트에 같은 형식 키 둘(중간자 확인) · @revoked · @cert-authority |
| 키 `key` | 17 | DSA(block) · RSA<2048(block) · RSA2048 · ECDSA NIST · 인증서 만료(block)/미래/무기한/와일드카드 주체/약한 CA · 개인키 암호 없음(block) · 약한 cipher · 옛 PEM · 개인키 권한(block) · bcrypt 라운드<16 · 기본 comment · .pub 불일치(block) · FIDO |
| 권한 `perms` | 6 | `.ssh` 가 쓰기 가능(block)/700 초과 · authorized_keys 쓰기 가능(block) · 설정 파일 쓰기 가능(block) · known_hosts/public key 쓰기 가능 |
| 잠금 `lockout` | 7 | 인증 방법 전부 꺼짐(block) · **비밀번호 꺼 두고 키 확인 불가(확인 → 보류)** · AllowUsers 가 root 만 + root 로그인 막힘(block) · AllowUsers 가 그 사용자를 안 허용(block) · DenyUsers(block) · 비밀번호만 남음 · Port 변경(ssh.socket) |

점수 100 에서 **막음 −25 · 주의 −8 · 참고 0 · 확인 0**. 막음이나 확인이 있으면 **보류**, 주의만 있으면 **주의**,
아니면 **통과**. 모르는 것·읽지 못한 것은 통과로 바꾸지 않습니다.

## sshd(8) 처럼 읽는다 — sshd -T 에 가깝게

- **형식**: `Key value` 와 `Key=value`, 키워드 대소문자 무시, 값 양끝 따옴표, 줄 앞 `#` 주석(값 뒤 `#` 는 값의 일부 — OpenSSH 와 같다).
- **첫 값이 이김**: 같은 지시어가 또 나오면 뒤엣것은 무시되고 `parse-duplicate-keyword` 로 표시. 목록으로 쌓이는 것(`Port`·`ListenAddress`·`HostKey`·`AllowUsers`·`Subsystem`·`AcceptEnv` …)은 모두 모읍니다.
- **Include**: 상대 경로는 포함한 파일의 폴더 기준으로 풉니다(OpenSSH 의 sshd 는 `/etc/ssh` 기준 — 오프라인 번들을 위한 차이, 한계 참고). `Match` 블록 안의 Include 는 그 조건을 물려받습니다. 글롭·깊이 16.
- **Match**: `User`·`Group`·`Host`·`Address`(CIDR·범위·`!` 부정)·`LocalPort`·`LocalAddress`·`RDomain`·`SessionType`·`Command`·`all`. 조건은 왼쪽부터, 첫 실패에서 멈춥니다. 맥락(`set_context`)이 없어 판단할 수 없는 조건은 **적용하지 않고** `parse-match-unevaluated` 로 표시합니다. `Match all` 이 조건부 블록을 끝냅니다.
- **기본값**: OpenSSH 9.6 기준 기본값(예: `PermitRootLogin prohibit-password`, `PasswordAuthentication yes`, `MaxAuthTries 6`, `LoginGraceTime 120`)으로 비어 있는 값을 채우고, 각 값의 출처(`파일:줄` 또는 `기본값`)를 남깁니다. 배포판이 바꾼 기본값은 `sshd -T` 로 확인해야 합니다.
- **폐기 지시어**: `ChallengeResponseAuthentication`→`KbdInteractiveAuthentication` 처럼 이름이 바뀐 것은 새 이름으로 적용하며 기록하고, 없어진 것(`RSAAuthentication`·`UseLogin` …)과 `Protocol 1` 은 따로 표시합니다.

## ssh(1) 처럼 읽는다 — 별칭 하나의 유효 설정(ssh -G 에 가깝게)

- `Host` 패턴(글롭, `!` 부정, 대소문자 구분)과 `Match host/originalhost/user/localuser/all` — 앞에서 실패하면 뒤 조건은 보지 않습니다. `exec`·`canonical`·`tagged` 는 판정하지 않고 표시만 합니다.
- 첫 값이 이기고 **IdentityFile · CertificateFile · LocalForward · RemoteForward · SendEnv** 만 누적. `Host *` 가 첫 Host 블록이면 경고(`client-star-first`) — 아래 Host 들의 같은 설정이 무시됩니다.
- `%h %n %p %r %u %d %%` 토큰과 `~/` 를 폅니다.

## 키 — 직접 읽고, 개인키 내용은 출력하지 않는다

- **공개키 와이어 형식**: `ssh-ed25519`, `ssh-rsa`, `ssh-dss`, `ecdsa-sha2-nistp256/384/521`, `sk-ssh-ed25519@openssh.com`, `sk-ecdsa-sha2-nistp256@openssh.com`, 그리고 `*-cert-v01@openssh.com` 사용자/호스트 인증서(직렬·키 ID·주체·유효기간·critical options·extensions·서명 CA).
- **지문**: `SHA256:` + base64(sha256(blob)) — `ssh-keygen -lf` 와 같은 값.
- **개인키**: `openssh-key-v1`(암호 유무·cipher·bcrypt 라운드·comment·공개부)와 옛 PEM(PKCS#1 RSA modulus 비트) 헤더를 읽습니다. **개인키 바이트는 저장하지도 출력하지도 않습니다** — 형식·비트·암호 유무·지문만.
- **authorized_keys**: 옵션(`from`, `command`, `restrict`, `no-port-forwarding`, `no-agent-forwarding`, `permitopen`, `permitlisten`, `cert-authority`, `environment`, `tunnel`, `expiry-time` …)을 따옴표 안 공백까지 파싱.
- **known_hosts**: 일반·`[host]:port`·해시(`|1|…` — 내용은 판정하지 않고 있다는 사실만)·`@revoked`·`@cert-authority`, 같은 호스트의 같은 형식 키 충돌.

## 잠금 — 통과로 바꾸지 않는 자리

- `PasswordAuthentication no` + `KbdInteractiveAuthentication no` 인데 `authorized_keys` 가 함께 오지 않았으면 **확인(hold) → 판정 보류**. 점수는 깎지 않지만 통과도 아닙니다. 키 파일이 비어 있으면 **막음**.
- `AllowUsers` 가 root 만 허용하는데 `PermitRootLogin no` 면 막음. 맥락 `user` 가 `AllowUsers`/`AllowGroups` 밖이면 막음, `DenyUsers` 에 들면 막음(그룹을 모르면 판정하지 않음).
- `Port` 를 바꿨으면 **ssh.socket·방화벽** 확인을 요구합니다(참고).

## 고치기 — 새 파일에만, 쓰고 다시 잰다

`write_hardened_sshd` 는 원본을 건드리지 않고 **하드닝 블록을 앞에 붙인 새 파일**을 씁니다(같은 경로·이미 있는 파일 거부, 덮어쓰기는 `overwrite`).
sshd_config 는 첫 값이 이기므로 앞에 붙은 값이 유효 설정이 됩니다(Ubuntu 의 `Include sshd_config.d/*.conf` 를 맨 위에 둔 drop-in 과 같은 효과).
`HostKey` 는 쌓이는 지시어라 앞에 붙여서는 DSA 호스트 키를 뺄 수 없으므로, 새 파일에서 그 줄만 지웁니다.
쓴 뒤 **그 파일을 다시 읽어** 전/후를 비교합니다(`before 0/100 보류 → after 100/100 통과 · 해결 60 · 새로 생김 0`).
`AllowUsers`·`ListenAddress`·HostKey 파일 교체처럼 서버 사정을 아는 값은 `harden_plan` 이 **사람 몫**으로 남깁니다.

## 실측 (2026-12-23 KST)

**공개 코퍼스** (`tools/corpus_probe.py` — GitHub 코드 검색으로 받아 분석만, 파일은 저장소에 안 넣음 · 맥락 `host=web1.example.com · addr=203.0.113.10 · lport=22`, sshd 는 `user` 없이):

| 대상 | 수 | 결과 |
|---|---:|---|
| sshd_config | **34개** (622줄, 파싱 문제 7건, 중앙 **0.12ms/파일**) | 통과 0 · 주의 12 · 보류 22 · 점수 중앙 **28** · 최고 84 · 평균 12.2규칙/파일 |
| ├ 자주 걸린 것 | | Banner 없음 31 · ClientAlive 0 30 · LoginGraceTime>60 30 · AllowTcpForwarding yes 29 · AllowAgentForwarding yes 29 · AllowUsers 없음 27 · 최대 인증 시도 27 · 폐기 지시어 27 |
| ├ 막음 | | **PermitRootLogin yes 7** · **DSA HostKey 7** · PasswordAuthentication yes 17(주의) · ed25519 HostKey 없음 6 |
| ssh_config | **24개** (별칭은 각 파일 첫 Host 패턴) | 통과 4 · 주의 13 · 보류 7 · 점수 중앙 72 · **StrictHostKeyChecking no 7** · UserKnownHostsFile /dev/null 3 · IdentityFile 없음 11 · IdentitiesOnly 없음 8 · User root 3 · `Host *` 먼저 6 |
| authorized_keys | **35개 144키** | 옵션이 붙은 키 **2개(1.4%)** · restrict 있는 키 **0** · DSA 3파일 · RSA<2048 4파일 · RSA 2048 23 · 옵션 없는 키 35/35파일 |

**독립 구현 대조** (`tools/crosscheck.py` — GitHub 사용자 57명의 공개 SSH 키, `github.com/<user>.keys`):

- 키 **102개** → 파싱 **102/102** · 오류 0 · `SHA256:` 지문 자체 검산 102/102 · 0.6ms
- `cryptography.load_ssh_public_key` 와 형식·비트 **101/101 일치**, `paramiko.PKey` 와 비트·MD5 지문 **101/101 일치** (둘 다 `sk-…` 1개는 라이브러리가 같은 형식으로 읽지 못해 제외)
- 개인키 5개(예제 2 + 합성 3) → `cryptography.load_ssh_private_key` 와 형식·비트·암호 유무 **5/5 일치**
- 구성: ssh-ed25519 67 · ssh-rsa 26 · ecdsa-sha2-nistp256 5 · nistp384 3 · sk-ecdsa-sha2-nistp256 1

**예제 before → after**: **0/100 보류**(막음 24 · 주의 32 · 참고 8 · 규칙 60종 적중) → **100/100 통과**(0건) · 해결 60 · 새로 생김 0.

**테스트**: `pytest` **346 passed** (`sshd_parse 31 · sshconfig 21 · keys 25 · crypto 9 · audit 29 · ak_kh 35 · lockout 12 · fix 8 · examples 4 · report_cli 15 · server 11(in-memory + stdio 서브프로세스) · rule_battery 146`). 규칙 142종 전부를 실제로 걸리게 하는 배터리가 규칙 목록과 1:1 인지 확인합니다. `git archive` 클린 트리에서도 346 passed.

## 한계 (판정하지 않는 것)

- **실제 서버에 접속하지 않습니다** — `sshd -T`·`sshd.socket`·방화벽·fail2ban·계정 상태는 이 도구가 모릅니다. `sshd -t` 문법 검사도 대신하지 않습니다.
- 비밀번호 강도·계정 잠금·키 소유자(uid)·접속 성공 여부·네트워크 경로는 판정하지 않습니다(파일 mode 만 봅니다).
- 상대 경로 `Include` 는 OpenSSH 라면 sshd 는 `/etc/ssh`, ssh 는 `~/.ssh` 기준이지만, 오프라인 번들을 위해 **포함한 파일의 폴더** 기준으로 풉니다. 절대 경로 Include 는 이 기기에 있을 때만 풀립니다.
- 기본값은 **OpenSSH 9.6** 기준이며 배포판이 바꾼 기본값은 반영하지 않습니다.
- `Match` 의 `exec`·`canonical`·`tagged`(클라이언트), `Group` 을 모르는 상태의 그룹 조건, 해시된 known_hosts 항목은 **판정하지 않고 표시만** 합니다.
- 인증서의 **서명은 검증하지 않습니다**(형식·유효기간·주체·CA 키 크기만). DSA 공개키의 비트는 p 크기입니다.
- 화면·터미널·비즈니스 로직, 키의 비밀성(유출 여부), SSH CA 정책은 판정하지 않습니다.

## MCP 붙이는 법

```json
{"mcpServers": {"ssh-guard": {
  "command": "python", "args": ["-m", "ssh_guard.server"],
  "env": {"SSH_GUARD_DIR": "/path/to/ssh-bundle"}}}}
```

`SSH_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않습니다.

**툴 25개**: `load_sshd` · `load_sshd_text` · `load_ssh_config` · `load_ssh_config_text` ·
`load_authorized_keys` · `load_authorized_keys_text` · `load_known_hosts` · `load_key` · `load_key_text` ·
`set_context` · `reset` · `effective_sshd` · `effective_ssh_config` · `audit` · `crypto_report` · `keys_report` ·
`authorized_keys_report` · `known_hosts_report` · `lockout_report` · `harden_plan` · `write_hardened_sshd` ·
`compare_audits` · `rule_catalog` · `explain_rule` · `overview`.

## CLI

```bash
pip install -e ".[dev]"
ssh-guard check examples/before/sshd_config --authorized-keys examples/before/authorized_keys --plan
ssh-guard check examples/after/sshd_config --ssh-config examples/after/ssh_config --effective
ssh-guard check bad.conf --write-sshd hardened.conf        # 새 파일만 · 원본 덮어쓰기 거부
ssh-guard catalog --area crypto
ssh-guard explain lockout-password-off-no-key
ssh-guard effective --sshd examples/after/sshd_config --ssh-config examples/after/ssh_config --alias web1
```

종료 코드: 0 통과 · 1 주의 · 2 보류.

## 폴더

```
ssh_guard/   rules.py · sshd.py · sshconfig.py · keys.py · crypto.py · bundle.py · audit.py · fix.py · report.py · cli.py · server.py
examples/    before/ · after/ · README.md (chmod 600 안내)
tests/       346개 (규칙 배터리 142 포함)
tools/       make_examples.py · corpus_probe.py · crosscheck.py
reels/       build_audio.py · build_reels.py · verify.py
reels-day37.mp4 · reels-day37-poster.png · instagram-caption.md
```

## 라이선스

이 Day 의 코드는 **MIT**. 원본 [DeerYang/server-security-init-skill](https://github.com/DeerYang/server-security-init-skill) (MIT) ·
[tufantunc/ssh-mcp](https://github.com/tufantunc/ssh-mcp) (MIT) 의 설계만 참고했고 코드는 복사하지 않았습니다.
