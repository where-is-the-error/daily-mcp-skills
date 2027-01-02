"""규칙 표 — redis.conf · ACL 파일 하나하나에서 Redis 가 거부하거나 열어 두는 것을 잡는다."""

from __future__ import annotations

from dataclasses import dataclass

AREA_ORDER = ("file", "net", "auth", "danger", "persist", "repl", "tls", "cluster", "hygiene", "acluser")
AREA_LABEL = {
    "file": "파일·문법",
    "net": "네트워크",
    "auth": "인증",
    "danger": "위험 명령·설정",
    "persist": "영속화",
    "repl": "복제",
    "tls": "TLS",
    "cluster": "클러스터",
    "hygiene": "운영",
    "acluser": "사용자·권한",
}
SEVERITY_ORDER = ("block", "warn", "note", "hold")
SEVERITY_LABEL = {"block": "막음", "warn": "주의", "note": "참고", "hold": "확인"}
SEVERITY_GLYPH = {"block": "■", "warn": "▲", "note": "·", "hold": "?"}
SCORE_PENALTY = {"block": 25, "warn": 8, "note": 0, "hold": 0}


@dataclass(frozen=True)
class RuleDef:
    id: str
    area: str
    severity: str
    title: str
    looks: str
    fixable: bool = False


def _r(id, area, severity, title, looks, fixable=False):
    return RuleDef(id, area, severity, title, looks, fixable)


RULES: tuple[RuleDef, ...] = (
    # ------------------------------------------------------------------ file (22)
    _r("file-unreadable", "file", "hold", "파일을 읽지 못했다",
       "경로가 없거나 읽을 수 없어 그 파일은 판정하지 않는다"),
    _r("file-empty", "file", "warn", "지시어가 하나도 없다",
       "빈 설정 파일 — Redis 는 기본값으로 뜬다(기본 default 사용자는 nopass)"),
    _r("file-binary", "file", "block", "NUL·제어문자가 든 파일이다",
       "Redis 는 설정을 UTF-8 텍스트 줄로 읽는다 — NUL 이 있으면 줄이 잘린다"),
    _r("file-unbalanced-quote", "file", "block", "따옴표가 닫히지 않았다",
       "sdssplitargs 가 Unbalanced quotes 로 설정 파일 읽기를 멈춘다"),
    _r("file-unknown-directive", "file", "block", "Redis 에 없는 지시어다",
       "Redis 8 은 Unresolved Configuration 으로 시작을 거부한다(6.x 는 Bad directive)"),
    _r("file-wrong-arity", "file", "block", "지시어 인자 수가 틀리다",
       "Redis 가 wrong number of arguments 로 거부한다"),
    _r("file-bad-bool", "file", "block", "yes/no 자리에 다른 값이다",
       "Redis 가 argument must be 'yes' or 'no' 로 거부한다"),
    _r("file-bad-number", "file", "block", "정수·포트·권한 자리에 숫자가 아니거나 범위 밖이다",
       "Redis 가 숫자 파싱에서 거부한다 (포트 0~65535, unixsocketperm 0~777)"),
    _r("file-bad-memory", "file", "block", "메모리 값이 아니다",
       "Redis 가 argument must be a memory value 로 거부한다 (1gb · 512mb · 1k …)"),
    _r("file-bad-enum", "file", "block", "허용된 값 목록에 없다",
       "loglevel · appendfsync · maxmemory-policy · enable-*-command 등이 정해진 값 밖이다"),
    _r("file-save-invalid", "file", "block", "save 인자가 틀리다",
       "Redis 가 Invalid save parameters 로 거부한다 — 'save <초> <변경>' 또는 'save \"\"' 만 받는다"),
    _r("file-bad-filename", "file", "block", "파일 이름 자리에 경로가 들어 있다",
       "dbfilename · appendfilename 은 경로를 받지 않는다 — Redis 가 거부한다"),
    _r("file-inline-comment", "file", "warn", "줄 끝 '#' 은 주석이 아니다",
       "redis.conf 의 주석은 줄 머리 '#' 뿐 — 줄 끝 '#' 은 값으로 읽혀 인자 수·파싱을 깬다"),
    _r("file-include-unresolved", "file", "note", "include 한 파일을 함께 읽지 못했다",
       "그 안의 설정은 판정 밖 — Redis 가 실제로는 그 파일을 읽는다(없으면 시작 거부)"),
    _r("file-include-cycle", "file", "block", "include 가 순환한다",
       "자기 자신을 다시 include 해 설정 읽기가 끝나지 않는다"),
    _r("file-aclfile-and-user", "file", "block", "aclfile 과 설정 안 `user` 줄을 함께 쓴다",
       "Redis 가 'define either an ACL file or declare users directly ... but not both' 로 시작을 거부한다"),
    _r("file-aclfile-unresolved", "file", "hold", "aclfile 을 찾지 못했다",
       "aclfile 경로의 파일을 함께 넘기지 않아 사용자를 판정할 수 없다 — 확인(hold)으로 남긴다"),
    _r("file-user-duplicate", "file", "block", "같은 사용자를 설정에 두 번 선언했다",
       "Redis 7+ 는 Duplicate user found 로 시작을 거부한다 (6.2 는 합쳐 읽는다)"),
    _r("file-duplicate-directive", "file", "note", "같은 지시어가 여러 번 나온다",
       "Redis 는 마지막 값을 쓴다 — 앞의 값은 조용히 버려진다"),
    _r("file-rename-unknown", "file", "block", "rename-command 원본 명령이 없다",
       "Redis 가 No such command in rename-command 로 거부한다"),
    _r("file-rename-collision", "file", "block", "rename-command 대상 이름이 이미 있다",
       "Redis 가 Target command name already exists 로 거부한다"),
    _r("file-deprecated-directive", "file", "note", "Redis 8 이 아직 읽지만 아무 일도 하지 않는 지시어다",
       "옛 이름 — Redis 8 은 받아 주고 값을 무시한다(list-max-ziplist-* · io-threads-do-reads · lua-replicate-commands)"),
    _r("file-dataset-missing", "file", "hold", "명령·파라미터 표를 읽지 못했다",
       "표가 없으면 모르는 지시어·명령을 판정하지 않고 확인(hold)으로 남긴다"),

    # ------------------------------------------------------------------ net (12)
    _r("net-bind-wildcard", "net", "warn", "모든 IPv4 주소에 연다",
       "bind 에 * 또는 0.0.0.0 — 모든 네트워크에서 접속할 수 있다"),
    _r("net-bind-wildcard-v6", "net", "warn", "모든 IPv6 주소에 연다",
       "bind 에 :: 또는 ::* (앞에 '-' 를 붙인 -::* 는 건너뛴다)"),
    _r("net-bind-missing", "net", "warn", "bind 가 없다 — 기본값은 모든 주소",
       "Redis 8 기본 bind 는 '* -::*' — protected-mode 가 막는 것은 비밀번호가 없을 때뿐이다"),
    _r("net-bind-public", "net", "note", "루프백이 아닌 주소를 직접 bind 한다",
       "그 주소에 닿는 누구나 포트를 본다 — 방화벽·보안 그룹이 필요하다"),
    _r("net-protected-mode-no", "net", "warn", "protected-mode no",
       "비밀번호 없이 모든 주소에 열렸을 때 Redis 가 거부하던 안전장치를 끈다"),
    _r("net-no-listener", "net", "block", "듣는 포트도 소켓도 없다",
       "port 0 · tls-port 0 · unixsocket 없음 — Redis 가 아무 연결도 받지 않는다"),
    _r("net-port-zero", "net", "warn", "TCP 포트가 0 이다",
       "port 0 — tls-port 나 unixsocket 이 받는다(둘 다 없으면 net-no-listener)"),
    _r("net-unixsocket-world", "net", "warn", "unixsocket 권한에 다른 사용자 비트가 있다",
       "unixsocketperm 의 0o007 비트 — 로컬의 누구나 소켓에 접속할 수 있다"),
    _r("net-unixsocket-group", "net", "note", "unixsocket 권한에 그룹 비트가 있다",
       "unixsocketperm 0o070 — 같은 그룹 사용자가 접속할 수 있다"),
    _r("net-unixsocket-tmp", "net", "warn", "unixsocket 을 공용 임시 디렉터리에 둔다",
       "/tmp · /var/tmp · /dev/shm — 심볼릭 링크·선점 공격에 노출된다"),
    _r("net-unixsocket-perm-missing", "net", "note", "unixsocket 에 권한을 지정하지 않았다",
       "기본 unixsocketperm 0 은 chmod 를 하지 않는다 — 프로세스 umask 를 따라간다"),

    # ------------------------------------------------------------------ auth (13)
    _r("auth-open-remote", "auth", "block", "비밀번호 없이 네트워크에 열려 있다",
       "default 사용자가 on+nopass 이고 원격에서 닿는 bind 인데 protected-mode 도 막지 못한다"),
    _r("auth-open-protected-only", "auth", "warn", "protected-mode 에만 기대고 있다",
       "bind 를 쓰지 않았고 비밀번호도 없다 — protected-mode yes 가 비루프백을 거부하지만 한 줄 바꾸면 열린다"),
    _r("auth-default-off-no-login", "auth", "warn", "default 가 꺼졌는데 로그인할 사용자가 없다",
       "default off 이고 비밀번호를 가진 켜진 사용자가 없다 — 아무도 접속할 수 없다"),
    _r("auth-requirepass-empty", "auth", "warn", "requirepass 가 빈 문자열이다",
       "비밀번호를 지운 것과 같다 — default 사용자가 nopass 가 된다"),
    _r("auth-requirepass-weak", "auth", "warn", "requirepass 가 짧거나 단순하다",
       "16자 미만이거나 글자 종류가 2가지 이하 — 무작위 16자 이상을 권한다"),
    _r("auth-requirepass-common", "auth", "warn", "requirepass 가 흔히 쓰는 말이다",
       "사전에 있는 흔한 비밀번호 — 목록과 대조해 잡는다"),
    _r("auth-requirepass-shadowed", "auth", "warn", "requirepass 와 `user default` 줄이 함께 있다",
       "user default 줄이 default 사용자를 처음부터 다시 만들어 requirepass 가 사라진다"),
    _r("auth-default-off-with-requirepass", "auth", "block", "default 가 꺼진 채 requirepass 를 걸었다",
       "user default off + requirepass — 그 비밀번호로 AUTH 해도 WRONGPASS 가 난다"),
    _r("auth-requirepass-with-aclfile", "auth", "warn", "requirepass 가 조용히 쓰이지 않는다",
       "aclfile 을 읽으면 default 사용자를 다시 만들기 때문에 requirepass 는 무시된다"),
    _r("auth-aclfile-default-open", "auth", "block", "aclfile 에 default 사용자가 없다",
       "default 는 내장값(on nopass ~* &* +@all) 그대로 남는다 — 사용자를 만들어도 서버는 활짝 열려 있다"),

    # ------------------------------------------------------------------ danger (12)
    _r("danger-enable-debug-yes", "danger", "warn", "enable-debug-command yes",
       "원격 클라이언트가 DEBUG 를 쓸 수 있다 — 서버를 멈추거나 메모리를 흔들 수 있다"),
    _r("danger-enable-debug-local", "danger", "note", "enable-debug-command local",
       "로컬 연결만 DEBUG — 운영 중에는 no 가 낫다"),
    _r("danger-enable-module-yes", "danger", "warn", "enable-module-command yes",
       "원격 클라이언트가 MODULE LOAD 로 네이티브 코드를 적재할 수 있다"),
    _r("danger-enable-module-local", "danger", "note", "enable-module-command local",
       "로컬 연결만 MODULE — 운영 중에는 no 가 낫다"),
    _r("danger-enable-protected-configs-yes", "danger", "warn", "enable-protected-configs yes",
       "원격 클라이언트가 CONFIG SET dir 같은 보호된 설정을 바꿀 수 있다 — 파일 쓰기로 이어진다"),
    _r("danger-enable-protected-configs-local", "danger", "note", "enable-protected-configs local",
       "로컬 연결만 보호된 CONFIG — 운영 중에는 no 가 낫다"),
    _r("danger-default-allcommands-remote", "danger", "warn", "원격에 열린 default 가 전체 명령을 쓴다",
       "비밀번호가 있어도 default 가 +@all 이고 bind 가 원격에 닿는다 — 관리자 한 벌 자격 증명"),
    _r("danger-lua-time-limit-high", "danger", "note", "lua-time-limit 이 5000ms 보다 크다",
       "오래 도는 스크립트가 서버를 오래 붙잡는다 — 기본 5000ms"),
    _r("danger-proto-max-bulk-len-high", "danger", "note", "proto-max-bulk-len 이 512mb 보다 크다",
       "한 연결이 큰 덩어리를 보내 메모리를 잡을 수 있다 — 기본 512mb"),
    _r("danger-loadmodule-present", "danger", "warn", "loadmodule 로 네이티브 모듈을 적재한다",
       "모듈 코드는 판정하지 않는다 — 경로·출처·버전을 사람이 확인해야 한다"),
    _r("danger-dir-unsafe", "danger", "warn", "작업 디렉터리가 루트이거나 공용 임시 디렉터리다",
       "dir 가 / · /tmp · /var/tmp · /dev/shm — 덤프·AOF 가 남의 손에 닿기 쉽다"),
    _r("danger-maxmemory-zero", "danger", "warn", "maxmemory 가 0 — 메모리 상한이 없다",
       "메모리가 차면 Redis 가 아닌 커널이 프로세스를 죽인다 — 512mb 같은 상한을 둔다"),

    # ------------------------------------------------------------------ persist (12)
    _r("persist-appendfsync-no", "persist", "warn", "appendonly yes 인데 appendfsync no",
       "OS 가 쓸 때만 디스크로 간다 — 최대 30초 유실"),
    _r("persist-appendfsync-always", "persist", "note", "appendfsync always",
       "쓰기마다 fsync — 안전하지만 느리다(지연에 민감하면 everysec)"),
    _r("persist-stop-writes-no", "persist", "warn", "stop-writes-on-bgsave-error no",
       "RDB 저장이 실패해도 쓰기를 계속 받는다 — 백업이 멈춘 줄 모르게 된다"),
    _r("persist-rdbchecksum-no", "persist", "warn", "rdbchecksum no",
       "깨진 RDB 를 불러와도 검사를 하지 않는다"),
    _r("persist-rdbcompression-no", "persist", "note", "rdbcompression no",
       "덤프가 커진다 — CPU 와 디스크 사용량을 맞바꾼다"),
    _r("persist-sanitize-dump-payload-no", "persist", "note", "sanitize-dump-payload no",
       "RESTORE 가 받은 페이로드를 검사하지 않는다 — 기본값이 no 다"),
    _r("persist-aof-rdb-preamble-no", "persist", "note", "aof-use-rdb-preamble no",
       "AOF 재작성·복구가 더 느려진다 — 기본 yes"),
    _r("persist-aof-load-truncated-yes", "persist", "note", "aof-load-truncated yes",
       "잘린 AOF 를 그대로 불러 일부만 있는 상태로 뜬다 — no 면 시작을 멈춘다"),
    _r("persist-aof-rewrite-off", "persist", "warn", "appendonly yes 인데 자동 재작성이 꺼져 있다",
       "auto-aof-rewrite-percentage 0 — AOF 가 무한히 커진다"),
    _r("persist-no-persistence", "persist", "note", "어떤 영속화도 켜지 않았다",
       "save \"\" + appendonly no — 캐시로 쓰는 것이면 괜찮다"),
    _r("persist-save-too-frequent", "persist", "note", "save 간격이 10초 미만이다",
       "짧은 간격의 RDB 저장은 디스크와 CPU 를 붙잡는다"),
    _r("persist-replica-ignore-disk-errors", "persist", "warn", "replica-ignore-disk-write-errors yes",
       "복제본이 디스크 쓰기에 실패해도 조용히 계속 간다 — 재시작 때 비동기화를 모른다"),

    # ------------------------------------------------------------------ repl (7)
    _r("repl-replica-read-only-no", "repl", "warn", "replica-read-only no",
       "복제본에 클라이언트가 직접 쓸 수 있다 — 마스터와 갈라진다"),
    _r("repl-replicaof-no-masterauth", "repl", "warn", "replicaof 인데 masterauth 가 없다",
       "마스터가 비밀번호를 요구하면 복제가 SYNC 를 못 한다"),
    _r("repl-masterauth-weak", "repl", "warn", "masterauth 가 짧거나 흔하다",
       "16자 미만이거나 흔한 말 — 복제 채널 자격 증명"),
    _r("repl-masteruser-without-masterauth", "repl", "note", "masteruser 만 있고 masterauth 가 없다",
       "비밀번호가 없으면 masteruser 는 쓰이지 않는다"),
    _r("repl-replica-priority-zero", "repl", "note", "replica-priority 0",
       "이 복제본은 절대 마스터로 승격되지 않는다 — 의도한 것인지 확인"),
    _r("repl-replicaof-loopback", "repl", "note", "replicaof 대상이 로컬이다",
       "127.0.0.1 · ::1 · localhost — 같은 호스트의 다른 인스턴스나 사이드카인지 확인"),
    _r("repl-replicaof-bad-port", "repl", "block", "replicaof 포트가 숫자가 아니다",
       "Redis 가 Invalid master port 로 거부한다"),
    _r("repl-serve-stale-data-no", "repl", "note", "replica-serve-stale-data no",
       "복제가 끊긴 동안 모든 읽기가 오류를 돌려준다 — 의도한 것인지 확인"),

    # ------------------------------------------------------------------ tls (6)
    _r("tls-port-without-cert", "tls", "block", "tls-port 인데 인증서·키가 없다",
       "Redis 가 'No tls-cert-file configured' / TLS 설정 실패로 시작을 멈춘다"),
    _r("tls-ca-missing", "tls", "block", "tls-auth-clients 가 켜져 있는데 CA 가 없다",
       "tls-ca-cert-file 도 tls-ca-cert-dir 도 없으면 Redis 가 TLS 설정 실패로 시작을 멈춘다"),
    _r("tls-auth-clients-no", "tls", "warn", "tls-auth-clients no",
       "클라이언트 인증서를 요구하지 않는다 — TLS 로 들어오는 누구나 서버 인증서만 확인하고 붙는다"),
    _r("tls-auth-clients-optional", "tls", "note", "tls-auth-clients optional",
       "클라이언트 인증서가 있으면 확인하지만 없어도 받는다"),
    _r("tls-protocols-old", "tls", "warn", "tls-protocols 에 TLSv1 · TLSv1.1 이 있다",
       "오래된 TLS 버전 — TLSv1.2 이상만 허용한다"),
    _r("tls-ciphers-weak", "tls", "warn", "tls-ciphers 에 약한 암호가 있다",
       "RC4 · 3DES · NULL · EXPORT · MD5 · CBC 계열 — 현대 목록에서 뺀다"),

    # ------------------------------------------------------------------ cluster (3)
    _r("cluster-node-timeout-low", "cluster", "warn", "cluster-node-timeout 이 5000ms 보다 짧다",
       "네트워크가 잠깐 흔들려도 노드가 죽은 것으로 판단한다 — 기본 15000"),
    _r("cluster-require-full-coverage-no", "cluster", "note", "cluster-require-full-coverage no",
       "일부 슬롯이 죽어도 클러스터가 응답을 계속 받는다"),
    _r("cluster-allow-reads-when-down-yes", "cluster", "warn", "cluster-allow-reads-when-down yes",
       "클러스터가 내려간 상태에서도 읽기를 받는다 — 낡은 값을 보여줄 수 있다"),

    # ------------------------------------------------------------------ hygiene (11)
    _r("hyg-daemonize-no-logfile", "hygiene", "warn", "daemonize yes 인데 logfile 이 비어 있다",
       "데몬으로 뜨면 stdout 이 사라져 로그를 잃는다"),
    _r("hyg-logfile-empty", "hygiene", "note", "logfile 이 비어 있다",
       "stdout 으로 간다 — systemd·컨테이너면 괜찮다"),
    _r("hyg-daemonize-no-pidfile", "hygiene", "note", "daemonize yes 인데 pidfile 이 비어 있다",
       "초기화 스크립트가 PID 를 찾지 못한다"),
    _r("hyg-loglevel-debug", "hygiene", "note", "loglevel debug",
       "모든 명령을 기록한다 — 값·비밀번호가 로그에 남을 수 있다"),
    _r("hyg-loglevel-nothing", "hygiene", "note", "loglevel nothing",
       "로그를 하나도 남기지 않는다 — 장애 때 볼 것이 없다"),
    _r("hyg-slowlog-disabled", "hygiene", "note", "slowlog-log-slower-than 이 음수다",
       "슬로우 로그를 아예 끈다"),
    _r("hyg-slowlog-threshold-high", "hygiene", "note", "slowlog-log-slower-than 이 100ms 보다 크다",
       "느린 명령을 거의 잡지 못한다 — 기본 10000µs"),
    _r("hyg-latency-monitor-off", "hygiene", "note", "latency-monitor-threshold 0",
       "지연 모니터가 꺼져 있다 — 100 같은 값을 두면 늦은 요청이 기록된다"),
    _r("hyg-timeout-zero", "hygiene", "note", "timeout 0",
       "놀고 있는 연결을 닫지 않는다 — 연결을 오래 잡는 클라이언트가 자원을 쥔다"),
    _r("hyg-tcp-keepalive-zero", "hygiene", "warn", "tcp-keepalive 0",
       "끊긴 상대를 감지하지 않는다 — 기본 300초"),
    _r("hyg-maxclients-high", "hygiene", "note", "maxclients 가 10000 보다 크다",
       "열 수 있는 파일 수 한도에 걸려 클라이언트를 거절할 수 있다 — ulimit 과 함께 본다"),

    # ------------------------------------------------------------------ acluser (38)
    _r("acl-default-nopass", "acluser", "warn", "default 사용자가 on+nopass 다",
       "누구나 default 로 붙는다 — 비밀번호나 aclfile 로 default 를 닫는다"),
    _r("acl-user-nopass", "acluser", "warn", "켜진 사용자가 nopass 다",
       "사용자 이름만 알면 비밀번호 없이 로그인한다"),
    _r("acl-user-on-no-password", "acluser", "warn", "켜진 사용자에 비밀번호가 없다",
       "on 인데 nopass 도 아니고 비밀번호 해시도 없어 — 아무도 그 이름으로 로그인할 수 없다"),
    _r("acl-user-off", "acluser", "note", "꺼진 사용자다",
       "정의돼 있지만 off — 의도한 것인지 확인"),
    _r("acl-user-no-commands", "acluser", "note", "켜진 사용자에게 허용된 명령이 없다",
       "-@all 뿐 — 붙어도 아무 명령을 못 한다"),
    _r("acl-plaintext-password", "acluser", "warn", "비밀번호가 평문 `>비밀번호` 로 적혀 있다",
       "파일에 원문이 남는다 — `#<SHA-256>` 해시로 바꾼다(자동 수정 가능)"),
    _r("acl-password-short", "acluser", "warn", "평문 비밀번호가 16자 미만이다",
       "짧은 비밀번호 — 16자 이상 무작위로"),
    _r("acl-password-common", "acluser", "warn", "평문 비밀번호가 흔히 쓰는 말이다",
       "사전에 있는 흔한 비밀번호"),
    _r("acl-hash-weak", "acluser", "warn", "비밀번호 해시가 흔한 비밀번호의 SHA-256 이다",
       "해시를 대조하면 그대로 드러난다 — 흔한 말을 바꾼다"),
    _r("acl-hash-invalid", "acluser", "block", "비밀번호 해시 모양이 틀리다",
       "# · ! 뒤에는 소문자 16진수 64자만 — Redis 가 거부한다"),
    _r("acl-allkeys", "acluser", "warn", "사용자가 모든 키(~*)에 접근한다",
       "allkeys — 키 이름 범위를 앱이 쓰는 접두사로 좁힌다"),
    _r("acl-allkeys-readonly", "acluser", "note", "사용자가 모든 키를 읽기만 한다(%R~*)",
       "쓰기는 없지만 모든 키를 읽는다 — 범위를 좁힌다"),
    _r("acl-allchannels", "acluser", "warn", "사용자가 모든 채널(&*)에 접근한다",
       "allchannels — 앱이 쓰는 채널 패턴으로 좁힌다"),
    _r("acl-allcommands", "acluser", "warn", "사용자가 모든 명령(+@all)을 쓴다",
       "allcommands — 필요한 카테고리·명령만 + 로 준다"),
    _r("acl-admin-equivalent", "acluser", "warn", "사용자가 관리자와 같다",
       "모든 명령 + 모든 키 — 최소권한이 아니다"),
    _r("acl-dangerous-allowed", "acluser", "warn", "위험(@dangerous) 명령이 허용된다",
       "FLUSHALL · CONFIG SET · DEBUG · KEYS · EVAL · MODULE 같은 위험 명령 — 목록과 개수를 적는다"),
    _r("acl-admin-allowed", "acluser", "warn", "관리(@admin) 명령이 허용된다",
       "SHUTDOWN · CONFIG · ACL · CLIENT · SLOWLOG 같은 관리 명령 — 목록과 개수를 적는다"),
    _r("acl-command-unknown", "acluser", "block", "Redis 에 없는 명령·하위 명령을 허용했다",
       "Redis 가 'Unknown command or category name in ACL' 로 사용자 선언을 거부한다"),
    _r("acl-category-unknown", "acluser", "block", "모르는 카테고리를 허용했다",
       "Redis 가 'Unknown command or category name in ACL' 로 사용자 선언을 거부한다"),
    _r("acl-user-token-unknown", "acluser", "block", "사용자 줄에 알 수 없는 토큰이 있다",
       "Redis 가 Syntax error 로 사용자 선언을 거부한다"),
    _r("acl-selector-unbalanced", "acluser", "block", "선택자의 괄호가 닫히지 않았다",
       "Redis 가 'Unmatched parenthesis in acl selector' 로 거부한다"),
    _r("acl-pattern-after-allkeys", "acluser", "block", "~* 뒤에 키 패턴을 더했다",
       "Redis 가 'Adding a pattern after the * pattern ... is not valid' 로 거부한다 — resetkeys 를 먼저"),
    _r("acl-channel-after-allchannels", "acluser", "block", "&* 뒤에 채널 패턴을 더했다",
       "Redis 가 'Adding a pattern after the * pattern ... is not valid' 로 거부한다 — resetchannels 를 먼저"),
    _r("acl-key-pattern-broad", "acluser", "warn", "키 패턴이 사실상 모든 키다",
       "와일드카드 앞 글자가 3자 미만(예: ~a*) — 범위를 좁힌다"),
    _r("acl-channel-pattern-broad", "acluser", "warn", "채널 패턴이 사실상 모든 채널이다",
       "와일드카드 앞 글자가 3자 미만(예: &a*) — 범위를 좁힌다"),
    _r("acl-commands-without-keys", "acluser", "warn", "키가 필요한 명령이 있는데 키 패턴이 없다",
       "키 패턴이 하나도 없으면 그 명령은 키 권한에서 막힌다 — 허용한 것이 아무 효과가 없다"),
    _r("acl-pubsub-without-channels", "acluser", "warn", "pub/sub 명령이 있는데 채널 패턴이 없다",
       "채널 패턴이 하나도 없으면 PUBLISH·SUBSCRIBE 가 채널 권한에서 막힌다"),
    _r("acl-keyflags-block-commands", "acluser", "warn", "키 패턴 방향(%R/%W)이 막는 명령이 있다",
       "읽기 전용 패턴만 있는데 쓰기 명령을 허용했거나 그 반대 — 그 명령은 키에서 막힌다"),
    _r("acl-file-comment-line", "acluser", "block", "ACL 파일에 '#' 주석 줄이 있다",
       "Redis 의 ACL 파일은 빈 줄만 허용한다 — 주석 줄이 있으면 'should start with user keyword' 로 읽기를 멈춘다"),
    _r("acl-file-not-user-line", "acluser", "block", "ACL 파일 줄이 user 로 시작하지 않는다",
       "Redis 가 'should start with user keyword followed by the username' 으로 거부한다"),
    _r("acl-file-duplicate-user", "acluser", "block", "ACL 파일에 같은 사용자가 두 번 있다",
       "Redis 가 'Duplicate user ... found' 로 읽기를 멈춘다"),
    _r("acl-file-syntax", "acluser", "block", "ACL 파일 줄을 토큰으로 나누지 못했다",
       "따옴표가 닫히지 않았다 — Redis 가 Syntax error 로 거부한다"),
    _r("acl-file-empty", "acluser", "note", "ACL 파일에 사용자가 하나도 없다",
       "빈 ACL 파일 — default 는 내장값 그대로 남는다"),
    _r("acl-selector-broad", "acluser", "warn", "선택자가 사실상 관리자다",
       "선택자 안에서 모든 명령 + 모든 키를 허용했다"),
    _r("acl-selector-no-commands", "acluser", "note", "선택자에 허용한 명령이 없다",
       "키·채널만 있고 + 명령이 없다 — 선택자가 아무것도 허용하지 않는다"),
    _r("acl-pubsub-default-allchannels", "acluser", "warn", "acl-pubsub-default allchannels",
       "새 사용자가 기본으로 모든 채널(&*)을 받는다 — Redis 7+ 기본은 resetchannels"),
    _r("acl-user-empty-name", "acluser", "block", "사용자 이름이 비어 있다",
       "user \"\" — Redis 는 받지만 이름 없는 사용자라 관리·감사가 되지 않는다"),
)

RULE_MAP = {r.id: r for r in RULES}
RULE_COUNT = len(RULES)


def count_by_severity() -> dict[str, int]:
    out = {s: 0 for s in SEVERITY_ORDER}
    for r in RULES:
        out[r.severity] += 1
    return out


def count_by_area() -> dict[str, int]:
    out = {a: 0 for a in AREA_ORDER}
    for r in RULES:
        out[r.area] += 1
    return out


def get_rule(rule_id: str) -> RuleDef | None:
    return RULE_MAP.get(rule_id)
