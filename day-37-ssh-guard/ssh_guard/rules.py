"""규칙 목록 — ssh-guard 가 재는 것 전부.

각 규칙은 `id · 영역 · 심각도 · 제목 · 할 일 · 근거` 를 갖는다.
심각도는 셋: **막음(block, −25)** · **주의(warn, −8)** · **참고(note, 0)**.
그리고 아직 모르는 것은 통과로 바꾸지 않는다는 표시로 **확인(hold, 0)** 이 있다 —
점수는 깎지 않지만 판정을 '보류' 로 만든다.
"""

from __future__ import annotations

from dataclasses import dataclass

BLOCK, WARN, NOTE, HOLD = "block", "warn", "note", "hold"
PENALTY = {BLOCK: 25, WARN: 8, NOTE: 0, HOLD: 0}
LABEL_KO = {BLOCK: "막음", WARN: "주의", NOTE: "참고", HOLD: "확인"}

SSHD_MAN = "sshd_config(5)"
SSH_MAN = "ssh_config(5)"
AK_MAN = "authorized_keys(5)"
KH_MAN = "sshd(8) SSH_KNOWN_HOSTS FILE FORMAT"
KEYGEN_MAN = "ssh-keygen(1)"
MOZILLA = "Mozilla Infosec SSH Guidelines"
OPENSSH = "OpenSSH 9.6 기본값"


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
    # ---------------------------------------------------------------- parse (10)
    _r("parse-empty", "parse", NOTE, "파일이 비어 있다", "정말 빈 파일인지 확인하세요 — 기본값으로 동작합니다", SSHD_MAN),
    _r("parse-malformed-line", "parse", WARN, "지시어에 값이 없거나 문법이 깨졌다", "`Keyword value` 형태로 고치세요 (따옴표·줄바꿈 확인)", SSHD_MAN),
    _r("parse-unknown-keyword", "parse", WARN, "sshd_config 에 없는 지시어 — 오타일 수 있다", "철자를 확인하세요. 모르는 지시어는 sshd 가 기동을 거부합니다", SSHD_MAN),
    _r("parse-unknown-client-keyword", "parse", WARN, "ssh_config 에 없는 지시어 — 오타일 수 있다", "철자를 확인하세요. ssh(1) 는 모르는 옵션을 경고하고 무시합니다", SSH_MAN),
    _r("parse-include-missing", "parse", WARN, "Include 대상 파일을 찾지 못했다", "경로·글롭을 확인하세요. sshd 는 상대 경로를 /etc/ssh 기준으로 풉니다", SSHD_MAN),
    _r("parse-duplicate-keyword", "parse", NOTE, "같은 지시어가 다시 나온다 — 첫 값만 적용", "앞선 값이 이깁니다. 덮으려는 값이라면 위치를 앞으로 옮기세요", SSHD_MAN),
    _r("parse-match-unevaluated", "parse", NOTE, "Match 조건을 평가하지 못했다 — 그 블록은 적용하지 않았다", "user·host·addr·lport 맥락을 주거나 `sshd -T -C user=…,host=…,addr=…` 로 확인하세요", SSHD_MAN),
    _r("parse-unknown-match-criteria", "parse", WARN, "알 수 없는 Match 조건", "지원 조건은 user·group·host·address·localport·localaddress·rdomain·all 입니다", SSHD_MAN),
    _r("parse-unterminated-quote", "parse", WARN, "닫히지 않은 따옴표", "값의 따옴표를 닫으세요. sshd 는 그 줄을 오류로 봅니다", SSHD_MAN),
    _r("parse-invalid-port", "parse", WARN, "Port 값이 1..65535 밖이다", "1~65535 정수로 고치세요", SSHD_MAN),

    # ------------------------------------------------------------ key parse (4)
    _r("key-invalid-format", "keyparse", BLOCK, "공개키를 읽지 못했다", "`ssh-ed25519 AAAA… comment` 한 줄 형식인지 확인하세요", KEYGEN_MAN),
    _r("key-invalid-base64", "keyparse", BLOCK, "공개키 base64 를 풀지 못했다", "키 blob 이 잘리지 않았는지 확인하세요 (여러 줄로 접히면 안 됩니다)", KEYGEN_MAN),
    _r("key-unsupported-type", "keyparse", WARN, "모르는 키 형식 — 판정하지 않는다", "OpenSSH 가 이해하는 형식인지 확인하세요. 판정하지 못한 키는 통과가 아닙니다", KEYGEN_MAN),
    _r("key-trailing-bytes", "keyparse", WARN, "키 blob 뒤에 남은 바이트가 있다", "키 파일을 다시 내보내세요 (`ssh-keygen -y -f key > key.pub`)", KEYGEN_MAN),

    # ------------------------------------------------------------- ak parse (2)
    _r("ak-invalid-line", "akparse", WARN, "authorized_keys 줄을 해석하지 못했다", "옵션의 공백·따옴표를 확인하세요. 옵션 안 따옴표는 닫혀야 합니다", AK_MAN),
    _r("ak-unknown-option", "akparse", WARN, "모르는 authorized_keys 옵션", "옵션 철자를 확인하세요. 모르는 옵션은 키를 거부하게 만듭니다", AK_MAN),

    # ------------------------------------------------------------- kh parse (1)
    _r("kh-invalid-line", "khparse", WARN, "known_hosts 줄을 해석하지 못했다", "`host[,host] keytype base64` 또는 `|1|salt|hash …` 형식인지 확인하세요", KH_MAN),

    # ---------------------------------------------------------------- sshd (33)
    _r("sshd-permit-root-yes", "sshd", BLOCK, "PermitRootLogin yes — root 비밀번호 로그인까지 열려 있다",
       "`PermitRootLogin prohibit-password`(권장) 또는 `no` 로 바꾸세요", f"{SSHD_MAN} · {MOZILLA}"),
    _r("sshd-password-auth-yes", "sshd", WARN, "PasswordAuthentication yes — 비밀번호 로그인이 열려 있다",
       "키 로그인을 확인한 뒤 `PasswordAuthentication no` 로 닫으세요 (병렬 경로 먼저)", MOZILLA),
    _r("sshd-kbdint-yes", "sshd", WARN, "KbdInteractiveAuthentication yes — PAM 경유 비밀번호가 열려 있다",
       "PAM 챌린지를 안 쓴다면 `KbdInteractiveAuthentication no` 로 닫으세요", SSHD_MAN),
    _r("sshd-empty-passwords", "sshd", BLOCK, "PermitEmptyPasswords yes — 빈 비밀번호 로그인",
       "`PermitEmptyPasswords no`", SSHD_MAN),
    _r("sshd-pubkey-disabled", "sshd", BLOCK, "PubkeyAuthentication no — 키 로그인이 꺼져 있다",
       "`PubkeyAuthentication yes` 로 켜고 키를 설치하세요", SSHD_MAN),
    _r("sshd-hostbased-enabled", "sshd", WARN, "HostbasedAuthentication yes — 호스트 기반 인증",
       "쓰지 않는다면 `HostbasedAuthentication no`", SSHD_MAN),
    _r("sshd-gssapi-enabled", "sshd", WARN, "GSSAPIAuthentication yes — Kerberos/GSSAPI 인증",
       "Kerberos 를 쓰지 않는다면 `GSSAPIAuthentication no`", SSHD_MAN),
    _r("sshd-authmethods-password", "sshd", WARN, "AuthenticationMethods 에 password 가 있다",
       "`AuthenticationMethods publickey` 또는 `publickey,password` 처럼 키를 앞에 두세요", SSHD_MAN),
    _r("sshd-max-auth-tries", "sshd", WARN, "MaxAuthTries 가 4 를 넘는다",
       "`MaxAuthTries 3`~`4` 로 낮추세요", MOZILLA),
    _r("sshd-login-grace-long", "sshd", WARN, "LoginGraceTime 이 60초를 넘는다",
       "`LoginGraceTime 30` (초) 로 줄이세요", SSHD_MAN),
    _r("sshd-login-grace-unlimited", "sshd", BLOCK, "LoginGraceTime 0 — 인증 없이 연결을 무한히 붙잡을 수 있다",
       "`LoginGraceTime 30` 으로 제한하세요", SSHD_MAN),
    _r("sshd-max-sessions-high", "sshd", NOTE, "MaxSessions 가 10 을 넘는다",
       "`MaxSessions 4`~`10` 으로 제한하세요", SSHD_MAN),
    _r("sshd-allow-users-missing", "sshd", WARN, "AllowUsers·AllowGroups 가 없다 — 모든 계정이 시도할 수 있다",
       "`AllowUsers admin` 또는 `AllowGroups ssh-users` 로 좁히세요", MOZILLA),
    _r("sshd-allow-users-root", "sshd", WARN, "AllowUsers 에 root 가 들어 있다",
       "비 root 관리자 계정으로 바꾸세요", MOZILLA),
    _r("sshd-allow-users-wildcard", "sshd", WARN, "AllowUsers·AllowGroups 에 와일드카드 패턴이 있다",
       "`*`·`?` 패턴을 지우고 계정 이름을 나열하세요", SSHD_MAN),
    _r("sshd-permit-user-environment", "sshd", WARN, "PermitUserEnvironment yes — 키 옵션으로 환경 변수 주입",
       "`PermitUserEnvironment no` — 필요하면 AllowUsersEnvironment 로 허용목록", SSHD_MAN),
    _r("sshd-ignore-rhosts-no", "sshd", WARN, "IgnoreRhosts no — .rhosts·.shosts 를 읽는다",
       "`IgnoreRhosts yes`", SSHD_MAN),
    _r("sshd-strict-modes-no", "sshd", BLOCK, "StrictModes no — 키 파일 권한 검사를 하지 않는다",
       "`StrictModes yes` 로 되돌리세요", SSHD_MAN),
    _r("sshd-usepam-no", "sshd", WARN, "UsePAM no — Ubuntu/Debian 기본은 yes",
       "배포판 기본과 같은지 확인하세요. no 로 바꾸면 계정 잠금·PAM 연동이 끊깁니다", SSHD_MAN),
    _r("sshd-akfile-outside-ssh", "sshd", WARN, "AuthorizedKeysFile 가 절대경로 또는 공유 경로",
       "기본 `.ssh/authorized_keys` 를 쓰거나 `.ssh` 아래 상대 경로로 두세요", SSHD_MAN),
    _r("sshd-x11-forwarding", "sshd", WARN, "X11Forwarding yes",
       "쓰지 않는다면 `X11Forwarding no`", SSHD_MAN),
    _r("sshd-allow-tcp-forwarding", "sshd", WARN, "AllowTcpForwarding yes — 서버를 경유지로 쓸 수 있다",
       "필요 없다면 `AllowTcpForwarding no` (또는 `local`)", SSHD_MAN),
    _r("sshd-gateway-ports", "sshd", BLOCK, "GatewayPorts yes/clientspecified — 원격 포트를 외부에 연다",
       "`GatewayPorts no`", SSHD_MAN),
    _r("sshd-permit-tunnel", "sshd", WARN, "PermitTunnel yes — tun/tap 터널 허용",
       "`PermitTunnel no`", SSHD_MAN),
    _r("sshd-agent-forwarding", "sshd", WARN, "AllowAgentForwarding yes — 에이전트를 서버로 전달",
       "쓰지 않는다면 `AllowAgentForwarding no`", SSHD_MAN),
    _r("sshd-usedns-yes", "sshd", NOTE, "UseDNS yes — 접속마다 역DNS 조회",
       "`UseDNS no` (로그인 지연을 줄입니다)", SSHD_MAN),
    _r("sshd-clientalive-zero", "sshd", WARN, "ClientAliveInterval 0 — 끊긴 세션을 정리하지 않는다",
       "`ClientAliveInterval 300` · `ClientAliveCountMax 2`", SSHD_MAN),
    _r("sshd-loglevel-low", "sshd", WARN, "LogLevel 이 QUIET/FATAL/ERROR — 로그인 기록이 거의 남지 않는다",
       "`LogLevel VERBOSE` (또는 INFO 이상)", SSHD_MAN),
    _r("sshd-banner-missing", "sshd", NOTE, "Banner 가 없다 — 로그인 고지 없음",
       "`Banner /etc/issue.net` 으로 고지문을 두세요 (법·규정 요구 시)", SSHD_MAN),
    _r("sshd-port-nonstandard", "sshd", NOTE, "Port 가 22 가 아니다 — ssh.socket·방화벽 확인 필요",
       "systemd socket activation 이 리스너를 쥐고 있으면 Port 변경만으로 옮겨지지 않습니다", SSHD_MAN),
    _r("sshd-listen-wildcard", "sshd", NOTE, "ListenAddress 가 0.0.0.0 / :: — 전체 인터페이스",
       "관리망 대역만 열 수 있으면 `ListenAddress` 를 좁히세요", SSHD_MAN),
    _r("sshd-subsystem-sftp-missing", "sshd", NOTE, "Subsystem sftp 가 없다 — SFTP 를 쓸 수 없다",
       "`Subsystem sftp internal-sftp`", SSHD_MAN),
    _r("sshd-deprecated-directive", "sshd", WARN, "폐기·구식 지시어를 쓰고 있다",
       "새 이름으로 바꾸세요 (ChallengeResponseAuthentication→KbdInteractiveAuthentication 등)", SSHD_MAN),
    _r("sshd-protocol-1", "sshd", BLOCK, "Protocol 1 — SSHv1 은 폐기됐다",
       "`Protocol 1` 줄을 지우세요 (OpenSSH 는 이미 지원하지 않습니다)", SSHD_MAN),

    # -------------------------------------------------------------- crypto (19)
    _r("crypto-kex-weak", "crypto", BLOCK, "KexAlgorithms 에 약한 키 교환(SHA-1·group1)이 있다",
       "sntrup761x25519-sha512@openssh.com,curve25519-sha256,diffie-hellman-group16-sha512,diffie-hellman-group-exchange-sha256 만 남기세요", MOZILLA),
    _r("crypto-ciphers-weak", "crypto", BLOCK, "Ciphers 에 약한 암호(3DES·RC4·CBC)가 있다",
       "chacha20-poly1305@openssh.com,aes256-gcm@openssh.com,aes128-gcm@openssh.com,aes256-ctr,aes128-ctr 만 남기세요", MOZILLA),
    _r("crypto-macs-weak", "crypto", BLOCK, "MACs 에 약한 MAC(MD5·96비트·non-ETM SHA-1)이 있다",
       "hmac-sha2-512-etm@openssh.com,hmac-sha2-256-etm@openssh.com,umac-128-etm@openssh.com 만 남기세요", MOZILLA),
    _r("crypto-hostkey-dsa", "crypto", BLOCK, "HostKey 에 DSA 호스트 키가 있다",
       "`HostKey /etc/ssh/ssh_host_ed25519_key` 와 RSA(3072+) 로 바꾸고 DSA 파일을 지우세요", SSHD_MAN),
    _r("crypto-hostkey-no-ed25519", "crypto", WARN, "HostKey 에 ed25519 호스트 키가 없다",
       "`ssh-keygen -t ed25519 -f /etc/ssh/ssh_host_ed25519_key` 후 `HostKey` 에 추가하세요", SSHD_MAN),
    _r("crypto-hostkey-rsa-only", "crypto", WARN, "RSA 호스트 키만 있다",
       "ed25519 호스트 키를 추가하세요", MOZILLA),
    _r("crypto-pubkey-ssh-rsa", "crypto", WARN, "PubkeyAcceptedAlgorithms 에 ssh-rsa(SHA-1 서명)가 있다",
       "`ssh-rsa` 를 빼세요 — RSA 키는 rsa-sha2-256/512 로 계속 씁니다", SSHD_MAN),
    _r("crypto-hostbased-ssh-rsa", "crypto", WARN, "HostbasedAcceptedAlgorithms 에 ssh-rsa·ssh-dss 가 있다",
       "`ssh-rsa`·`ssh-dss` 를 빼세요", SSHD_MAN),
    _r("crypto-casignature-ssh-rsa", "crypto", WARN, "CASignatureAlgorithms 에 ssh-rsa·ssh-dss 가 있다",
       "`ssh-rsa`·`ssh-dss` 를 빼세요 — CA 서명은 rsa-sha2-256/512", SSHD_MAN),
    _r("crypto-kex-no-modern", "crypto", NOTE, "KexAlgorithms 에 curve25519·sntrup 계열이 없다",
       "curve25519-sha256 또는 sntrup761x25519-sha512@openssh.com 을 넣으세요", MOZILLA),
    _r("crypto-ciphers-no-aead", "crypto", NOTE, "Ciphers 에 AEAD(chacha20-poly1305·AES-GCM)가 없다",
       "chacha20-poly1305@openssh.com 또는 aes256-gcm@openssh.com 을 넣으세요", MOZILLA),
    _r("crypto-macs-no-etm", "crypto", NOTE, "MACs 에 -etm 이 없다",
       "hmac-sha2-256-etm@openssh.com 같은 encrypt-then-MAC 만 남기세요", MOZILLA),
    _r("crypto-single-algorithm", "crypto", NOTE, "알고리즘 목록에 항목이 하나뿐이다",
       "하나만 두면 오래된 클라이언트가 접속하지 못합니다 — 최신 2~4개를 두세요", MOZILLA),
    _r("crypto-client-hostkey-weak", "crypto", BLOCK, "클라이언트 HostKeyAlgorithms 에 ssh-rsa·ssh-dss 가 있다",
       "`ssh-rsa`·`ssh-dss` 를 빼고 rsa-sha2-512,rsa-sha2-256,ssh-ed25519 을 두세요", SSH_MAN),
    _r("crypto-client-kex-weak", "crypto", BLOCK, "클라이언트 KexAlgorithms 에 약한 키 교환이 있다",
       "서버와 같은 최신 목록으로 바꾸세요", SSH_MAN),
    _r("crypto-client-ciphers-weak", "crypto", BLOCK, "클라이언트 Ciphers 에 약한 암호가 있다",
       "chacha20-poly1305@openssh.com,aes256-gcm@openssh.com,aes256-ctr 만 남기세요", SSH_MAN),
    _r("crypto-client-macs-weak", "crypto", BLOCK, "클라이언트 MACs 에 약한 MAC 이 있다",
       "hmac-sha2-512-etm@openssh.com,hmac-sha2-256-etm@openssh.com 만 남기세요", SSH_MAN),
    _r("crypto-client-pubkey-ssh-rsa", "crypto", WARN, "클라이언트 PubkeyAcceptedAlgorithms 에 ssh-rsa 가 있다",
       "`ssh-rsa` 를 빼세요 (rsa-sha2-256/512 로 동작합니다)", SSH_MAN),
    _r("crypto-client-single-algorithm", "crypto", NOTE, "클라이언트 알고리즘 목록에 항목이 하나뿐이다",
       "최신 2~4개를 두세요", SSH_MAN),

    # -------------------------------------------------------------- client (17)
    _r("client-strict-hostkey-no", "client", BLOCK, "StrictHostKeyChecking no/off — 호스트 키를 확인하지 않는다",
       "`StrictHostKeyChecking ask` 또는 `yes` 로 바꾸세요", SSH_MAN),
    _r("client-strict-hostkey-accept-new", "client", NOTE, "StrictHostKeyChecking accept-new — 처음 본 키를 묻지 않고 받는다",
       "TOFU 입니다. 중요한 호스트는 known_hosts 로 미리 받아 두세요", SSH_MAN),
    _r("client-knownhosts-devnull", "client", BLOCK, "UserKnownHostsFile /dev/null — 호스트 키를 기록하지 않는다",
       "기본 `~/.ssh/known_hosts` 로 되돌리세요", SSH_MAN),
    _r("client-forward-agent", "client", WARN, "ForwardAgent yes — 로컬 에이전트를 원격에 넘긴다",
       "꼭 필요할 때만 `-A` 를 쓰고 설정에서는 `ForwardAgent no`", SSH_MAN),
    _r("client-forward-x11", "client", WARN, "ForwardX11 yes",
       "`ForwardX11 no`", SSH_MAN),
    _r("client-proxycommand", "client", WARN, "ProxyCommand 를 쓴다 — 셸 문자열이 실행된다",
       "ProxyJump 를 선호하고 ProxyCommand 의 출처를 확인하세요", SSH_MAN),
    _r("client-user-root", "client", WARN, "User root 로 접속한다",
       "비 root 관리자 계정으로 바꾸고 sudo 를 쓰세요", MOZILLA),
    _r("client-identity-unencrypted", "client", BLOCK, "IdentityFile 이 암호 없는 개인키다",
       "`ssh-keygen -p -f <key>` 로 암호문을 걸거나 하드웨어 키를 쓰세요", KEYGEN_MAN),
    _r("client-identity-missing", "client", WARN, "IdentityFile 파일이 없다",
       "경로를 확인하세요 — ssh 는 없는 키를 조용히 건너뜁니다", SSH_MAN),
    _r("client-identity-perms", "client", BLOCK, "IdentityFile 권한이 느슨하다 (그룹·다른 사용자 접근)",
       "`chmod 600 <key>`", KEYGEN_MAN),
    _r("client-identitiesonly-missing", "client", WARN, "IdentityFile 을 지정했는데 IdentitiesOnly no — 에이전트 키를 모두 내민다",
       "`IdentitiesOnly yes` 를 함께 두세요", SSH_MAN),
    _r("client-identity-pub", "client", NOTE, "IdentityFile 이 .pub 를 가리킨다",
       "개인키 경로를 주세요 — ssh 는 .pub 를 키로 쓰지 않습니다", SSH_MAN),
    _r("client-serveralive-zero", "client", NOTE, "ServerAliveInterval 0 — 끊긴 연결을 감지하지 않는다",
       "`ServerAliveInterval 60` · `ServerAliveCountMax 3`", SSH_MAN),
    _r("client-controlmaster", "client", NOTE, "ControlMaster 를 쓴다 — 소켓을 공유한다",
       "ControlPath·ControlPersist 의 소유자·권한을 확인하세요", SSH_MAN),
    _r("client-star-first", "client", WARN, "Host * 블록이 먼저 나와 아래 Host 설정을 덮는다",
       "첫 값이 이깁니다 — 특정 Host 블록을 Host * 앞에 두세요", SSH_MAN),
    _r("client-alias-not-found", "client", NOTE, "지정한 별칭에 맞는 Host 블록이 없다",
       "Host 이름을 확인하세요. Host * 만 맞으면 기본값으로 동작합니다", SSH_MAN),
    _r("client-bad-port", "client", WARN, "Port 값이 1..65535 밖이다",
       "1~65535 정수로 고치세요", SSH_MAN),

    # ------------------------------------------------------ authorized_keys (16)
    _r("ak-unrestricted-key", "ak", WARN, "옵션 없는 키 — 전체 셸·포워딩을 허용한다",
       "필요 없으면 `restrict` 또는 `command=\"…\"` 로 좁히세요", AK_MAN),
    _r("ak-root-unrestricted", "ak", BLOCK, "root 의 authorized_keys 에 옵션 없는 키가 있다",
       "root 키는 `restrict,command=…` 또는 `from=…` 로 좁히고 비 root 계정으로 옮기세요", AK_MAN),
    _r("ak-from-wildcard", "ak", WARN, "from= 에 와일드카드·0.0.0.0/0 이 있다",
       "관리 IP 대역으로 좁히세요", AK_MAN),
    _r("ak-port-forwarding-open", "ak", WARN, "옵션은 있지만 포트 포워딩을 막지 않았다",
       "`no-port-forwarding` 또는 `restrict` 를 넣으세요", AK_MAN),
    _r("ak-agent-forwarding-open", "ak", NOTE, "에이전트 전달을 막지 않았다",
       "`no-agent-forwarding` 또는 `restrict`", AK_MAN),
    _r("ak-permitopen-any", "ak", BLOCK, "permitopen=\"any\" — 어디든 터널을 연다",
       "`permitopen=\"host:port\"` 로 좁히세요", AK_MAN),
    _r("ak-permitlisten-any", "ak", WARN, "permitlisten=\"any\" — 원격 리스너를 아무 포트나 연다",
       "`permitlisten=\"host:port\"` 로 좁히세요", AK_MAN),
    _r("ak-cert-authority", "ak", NOTE, "cert-authority 키 — 이 키로 서명한 인증서를 모두 신뢰한다",
       "CA 개인키 보관과 `principals=` 제한을 확인하세요", AK_MAN),
    _r("ak-weak-key-dss", "ak", BLOCK, "authorized_keys 에 DSA 키가 있다",
       "`ssh-keygen -t ed25519` 키로 바꾸세요", AK_MAN),
    _r("ak-rsa-small", "ak", BLOCK, "authorized_keys 에 2048비트 미만 RSA 키가 있다",
       "새 키(ed25519 또는 RSA 3072+)로 바꾸세요", KEYGEN_MAN),
    _r("ak-rsa-2048", "ak", NOTE, "RSA 2048 키 — 3072+ 또는 ed25519 권장",
       "당장 끊을 필요는 없지만 새 키는 ed25519 로", KEYGEN_MAN),
    _r("ak-duplicate-key", "ak", WARN, "같은 키 지문이 중복으로 들어 있다",
       "중복 줄을 지우세요 — `restrict` 한 줄이 나머지 자유 줄 때문에 무력해집니다", AK_MAN),
    _r("ak-empty-file", "ak", WARN, "authorized_keys 가 비어 있다 — 키 로그인이 불가능하다",
       "로그인할 공개키를 넣으세요. 비밀번호도 꺼져 있으면 잠깁니다", AK_MAN),
    _r("ak-expired-option", "ak", WARN, "expiry-time 이 지난 키",
       "지울 키인지 확인하세요", AK_MAN),
    _r("ak-environment-option", "ak", WARN, "environment= 옵션으로 환경 변수를 넣는다",
       "필요한 변수만 — 서버의 PermitUserEnvironment 와 별개로 동작합니다", AK_MAN),
    _r("ak-tunnel-option", "ak", WARN, "tunnel=\"n\" 옵션 — 터널 장치를 허용한다",
       "쓰지 않으면 지우세요", AK_MAN),
    _r("ak-line-too-long", "ak", NOTE, "authorized_keys 줄이 8KB 를 넘는다",
       "주석을 줄이세요 — 일부 sshd 는 긴 줄을 자릅니다", AK_MAN),

    # ---------------------------------------------------------- known_hosts (8)
    _r("kh-empty", "kh", NOTE, "known_hosts 가 비어 있다",
       "처음 접속할 때 키를 받게 됩니다 — 신뢰할 수 있는 경로로 받아 두세요", KH_MAN),
    _r("kh-host-missing", "kh", WARN, "지정한 호스트에 대한 호스트 키가 없다",
       "`ssh-keyscan` 으로 신뢰할 수 있는 경로에서 받거나 첫 접속에서 지문을 확인하세요", KH_MAN),
    _r("kh-weak-key", "kh", BLOCK, "known_hosts 에 DSA 또는 2048비트 미만 RSA 호스트 키가 있다",
       "서버 호스트 키를 교체하고 known_hosts 를 다시 받으세요", KH_MAN),
    _r("kh-rsa-2048", "kh", NOTE, "known_hosts 에 RSA 2048 호스트 키",
       "서버에 ed25519 호스트 키를 추가하세요", KH_MAN),
    _r("kh-wildcard-host", "kh", WARN, "known_hosts 호스트 패턴에 와일드카드가 있다",
       "`*`·`?` 항목은 아무 호스트나 이 키로 믿게 합니다", KH_MAN),
    _r("kh-conflict", "kh", WARN, "같은 호스트에 같은 형식의 키가 여럿이다 — 키 교체인지 중간자인지 확인 필요",
       "이전 키와 새 키를 비교하세요. 모르는 키면 그 줄을 지우고 지문을 확인하세요", KH_MAN),
    _r("kh-revoked", "kh", NOTE, "@revoked 항목이 있다",
       "폐기된 키입니다 — 정상", KH_MAN),
    _r("kh-cert-authority", "kh", NOTE, "@cert-authority 호스트 인증서 CA 가 있다",
       "CA 키가 맞는지 확인하세요", KH_MAN),

    # ----------------------------------------------------------------- key (17)
    _r("key-dss", "key", BLOCK, "DSA 키 — 폐기된 알고리즘",
       "ed25519 또는 RSA 3072+ 키로 바꾸세요", KEYGEN_MAN),
    _r("key-rsa-small", "key", BLOCK, "RSA 키가 2048비트 미만이다",
       "ed25519 또는 RSA 3072+ 키로 바꾸세요", KEYGEN_MAN),
    _r("key-rsa-2048", "key", NOTE, "RSA 2048 키 — 3072+ 또는 ed25519 권장",
       "당장 끊을 필요는 없지만 새 키는 ed25519 로", KEYGEN_MAN),
    _r("key-ecdsa-nist", "key", NOTE, "ECDSA NIST 곡선 키",
       "동작하지만 ed25519 를 권장합니다", MOZILLA),
    _r("key-cert-expired", "key", BLOCK, "인증서 유효기간이 지났다",
       "CA 에서 인증서를 다시 받으세요", KEYGEN_MAN),
    _r("key-cert-not-yet-valid", "key", WARN, "인증서 유효기간이 아직 시작되지 않았다",
       "시계·valid_after 를 확인하세요", KEYGEN_MAN),
    _r("key-cert-unbounded", "key", NOTE, "인증서에 유효기간 상한이 없다 (forever)",
       "짧은 유효기간으로 다시 발급하세요", KEYGEN_MAN),
    _r("key-cert-wildcard-principals", "key", WARN, "인증서 허용 주체에 와일드카드가 있다",
       "특정 계정 이름으로 좁히세요", KEYGEN_MAN),
    _r("key-cert-ca-weak", "key", WARN, "인증서 서명 CA 키가 약하다 (RSA<2048·DSA)",
       "CA 키를 ed25519 또는 RSA 3072+ 로 교체하세요", KEYGEN_MAN),
    _r("key-private-unencrypted", "key", BLOCK, "개인키에 암호가 없다",
       "`ssh-keygen -p -f <key>` 로 암호문을 거세요", KEYGEN_MAN),
    _r("key-private-cipher-weak", "key", WARN, "개인키 암호화에 약한 암호(CBC·3DES)를 쓴다",
       "`ssh-keygen -p -f <key>` 로 aes256-ctr/chacha20 으로 다시 감으세요", KEYGEN_MAN),
    _r("key-private-legacy-pem", "key", WARN, "옛 PEM 개인키 형식이다",
       "`ssh-keygen -p -f <key>` 로 OpenSSH 형식으로 바꾸세요", KEYGEN_MAN),
    _r("key-private-perms", "key", BLOCK, "개인키 파일을 그룹·다른 사용자가 읽을 수 있다",
       "`chmod 600 <key>` (디렉터리 700)", KEYGEN_MAN),
    _r("key-private-kdf-rounds", "key", WARN, "개인키 bcrypt 라운드가 16 미만이다",
       "`ssh-keygen -p -a 64 -f <key>` 처럼 라운드를 올리세요", KEYGEN_MAN),
    _r("key-private-comment-default", "key", NOTE, "개인키 comment 가 기본값(user@host)",
       "공개키의 comment 에 사용자·호스트 정보가 들어갑니다 — `-C` 로 바꾸세요", KEYGEN_MAN),
    _r("key-pair-mismatch", "key", BLOCK, "개인키 옆의 .pub 공개키와 내용이 다르다",
       "`ssh-keygen -y -f <key> > <key>.pub` 로 다시 만드세요", KEYGEN_MAN),
    _r("key-fido", "key", NOTE, "하드웨어 보안 키(FIDO) — verify-required 권장",
       "터치 확인(PIN)까지 요구하려면 `verify-required` 를 붙이세요", KEYGEN_MAN),

    # --------------------------------------------------------------- perms (6)
    _r("perm-ssh-dir-writable", "perms", BLOCK, "~/.ssh 디렉터리를 그룹·다른 사용자가 쓸 수 있다",
       "`chmod 700 ~/.ssh`", KEYGEN_MAN),
    _r("perm-ssh-dir-loose", "perms", WARN, "~/.ssh 디렉터리 권한이 700 보다 넓다",
       "`chmod 700 ~/.ssh`", KEYGEN_MAN),
    _r("perm-authorized-keys-writable", "perms", BLOCK, "authorized_keys 를 그룹·다른 사용자가 쓸 수 있다",
       "`chmod 600 ~/.ssh/authorized_keys` (디렉터리 700)", KEYGEN_MAN),
    _r("perm-config-writable", "perms", BLOCK, "설정 파일(group·other 쓰기 가능)을 바꿀 수 있다",
       "`chmod 644` · 소유자 root — sshd 는 소유자가 root 가 아니면 거부합니다", KEYGEN_MAN),
    _r("perm-known-hosts-writable", "perms", WARN, "known_hosts 를 그룹·다른 사용자가 쓸 수 있다",
       "`chmod 644 ~/.ssh/known_hosts`", KEYGEN_MAN),
    _r("perm-public-key-writable", "perms", WARN, "공개키 파일을 그룹·다른 사용자가 쓸 수 있다",
       "`chmod 644 <key>.pub`", KEYGEN_MAN),

    # ------------------------------------------------------------- lockout (7)
    _r("lockout-no-auth-method", "lockout", BLOCK, "Pubkey 와 Password 가 모두 꺼져 있다 — 아무도 로그인할 수 없다",
       "최소 하나를 켜세요. 키를 확인한 뒤에 Password 를 끄세요", SSHD_MAN),
    _r("lockout-password-off-no-key", "lockout", HOLD, "비밀번호를 꺼 두었는데 authorized_keys 를 확인하지 못했다 — 잠금 여부를 판정하지 않는다",
       "`authorized_keys` 를 함께 넣거나 서버에서 `sshd -T -C` 와 키 설치를 확인하세요", SSHD_MAN),
    _r("lockout-allowusers-only-root", "lockout", BLOCK, "AllowUsers 가 root 만 허용하는데 root 로그인이 막혀 있다",
       "비 root 관리자 계정을 AllowUsers 에 넣으세요", SSHD_MAN),
    _r("lockout-allowusers-excludes-user", "lockout", BLOCK, "AllowUsers·AllowGroups 가 지정한 사용자를 허용하지 않는다",
       "사용자를 AllowUsers/AllowGroups 에 넣거나 맥락 user 를 확인하세요", SSHD_MAN),
    _r("lockout-denyusers-user", "lockout", BLOCK, "DenyUsers 가 지정한 사용자를 거부한다",
       "DenyUsers·DenyGroups 를 확인하세요", SSHD_MAN),
    _r("lockout-password-only", "lockout", WARN, "키 로그인이 꺼져 있고 비밀번호만 남았다",
       "`PubkeyAuthentication yes` 로 키 경로를 먼저 여세요", SSHD_MAN),
    _r("lockout-port-socket", "lockout", NOTE, "Port 를 바꿨다 — ssh.socket·방화벽이 새 포트를 여는지 확인 필요",
       "`systemctl status ssh.socket` · `ss -ltnp` 로 실제 리스너를 확인하세요", "server-security-init-skill"),

    # ------------------------------------------------- 기타 안내(점수 무관 규칙 아님) 없음
]

RULES: dict[str, Rule] = {rule.id: rule for rule in _ALL}
AREAS = ["parse", "keyparse", "akparse", "khparse", "sshd", "crypto", "client", "ak", "kh", "key", "perms", "lockout"]
AREA_KO = {
    "parse": "파싱",
    "keyparse": "키 파싱",
    "akparse": "authorized_keys 파싱",
    "khparse": "known_hosts 파싱",
    "sshd": "sshd 정책",
    "crypto": "알고리즘",
    "client": "ssh 클라이언트",
    "ak": "authorized_keys",
    "kh": "known_hosts",
    "key": "키",
    "perms": "권한",
    "lockout": "잠금 위험",
}


def severity_counts() -> dict[str, int]:
    out = {BLOCK: 0, WARN: 0, NOTE: 0, HOLD: 0}
    for rule in RULES.values():
        out[rule.severity] += 1
    return out


def area_counts() -> dict[str, int]:
    out = {area: 0 for area in AREAS}
    for rule in RULES.values():
        out[rule.area] += 1
    return out


def rule_count() -> int:
    return len(RULES)


def catalog_lines(area: str | None = None) -> list[str]:
    areas = [area] if area else AREAS
    lines: list[str] = []
    for name in areas:
        rules = [r for r in _ALL if r.area == name]
        if not rules:
            continue
        lines.append(f"■ {AREA_KO[name]} ({name}) — {len(rules)}종")
        for rule in rules:
            lines.append(f"  [{rule.severity:5}] {rule.id}  {rule.title}")
    return lines


def explain(rule_id: str) -> str:
    rule = RULES.get(rule_id)
    if rule is None:
        return f"그런 규칙이 없습니다: {rule_id}"
    return "\n".join([
        f"{rule.id} · {AREA_KO[rule.area]}({rule.area}) · {LABEL_KO[rule.severity]} ({rule.severity}, −{PENALTY[rule.severity]})",
        f"제목: {rule.title}",
        f"할 일: {rule.hint}",
        f"근거: {rule.basis}",
    ])
