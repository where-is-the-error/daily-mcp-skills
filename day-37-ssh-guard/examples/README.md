# examples — before / after

| 파일 | before (위험) | after (안전) |
|---|---|---|
| `sshd_config` | PermitRootLogin yes · PermitEmptyPasswords yes · GatewayPorts yes · StrictModes no · SHA-1 KEX · 3DES-CBC · hmac-md5 … | 키 전용 · AllowUsers admin · 하드닝 알고리즘 · 배너 · ClientAlive |
| `ssh_config` | `Host *` 먼저 · StrictHostKeyChecking no · UserKnownHostsFile /dev/null · ForwardAgent yes · User root · 약한 알고리즘 | `Host web1` 만 · StrictHostKeyChecking ask · IdentitiesOnly yes · 암호화된 키 |
| `authorized_keys` | 옵션 없는 키 · from="*" · permitopen="any" · DSA · RSA 1024 · 중복 | `restrict,from="203.0.113.10"` + ed25519 |
| `known_hosts` | RSA 1024 · 와일드카드 호스트 · 같은 호스트에 다른 키 둘 · @revoked | `web1.example.com` ed25519 하나 |
| `id_ed25519_*` | 암호 없는 개인키 · 권한 0644 (예제에서는 chmod 644) | 암호 있는 개인키(aes256-ctr) · 0600 |

`after/id_ed25519_after` 의 암호는 예제용 공개 문자열 `ssh-guard-example` 이다.
git 은 실행 비트만 기억하므로 clone 뒤에는 다음을 한 번 실행한다:

    chmod 600 examples/after/id_ed25519_after examples/before/id_ed25519_before

확인:

    python3 -m ssh_guard.cli check examples/before/sshd_config --ssh-config examples/before/ssh_config \
        --authorized-keys examples/before/authorized_keys --known-hosts examples/before/known_hosts \
        --key examples/before/id_ed25519_before --key examples/before/id_ed25519_before.pub \
        --user root --host web1.example.com --addr 203.0.113.10 --lport 22 --alias web1 \
        --now 2026-12-23T00:00:00Z

    python3 -m ssh_guard.cli check examples/after/sshd_config --ssh-config examples/after/ssh_config \
        --authorized-keys examples/after/authorized_keys --known-hosts examples/after/known_hosts \
        --key examples/after/id_ed25519_after --key examples/after/id_ed25519_after.pub \
        --user admin --host web1.example.com --addr 203.0.113.10 --lport 22 --alias web1 \
        --now 2026-12-23T00:00:00Z
