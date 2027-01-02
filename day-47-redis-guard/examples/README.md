# 예제 — before → after

`before` 는 일부러 망가뜨린 `redis.conf` + `users.acl`, `after` 는 같은 일을 처음부터 바르게 쓴 한 벌입니다.

| 묶음 | 지시어 | 사용자 | 점수 · 판정 | 막음 | 주의 | 참고 | 확인 | 지적 |
|---|---|---|---|---|---|---|---|---|
| `before/redis.conf` + `before/users.acl` | 48 | 24 (켜짐 23 · nopass 2) | **0/100 · 보류** | 17 | 72 | 23 | 0 | 112 |
| `after/redis.conf` + `after/users.acl` | 43 | 4 (켜짐 3) | **100/100 · 통과** | 0 | 0 | 0 | 0 | 0 |

```bash
cd day-47-redis-guard
python -m redis_guard.cli check examples/before --limit 12      # exit 2
python -m redis_guard.cli check examples/after                  # exit 0
python -m redis_guard.cli fix examples/before --dry             # 계획 17건
python -m redis_guard.cli fix examples/before --out /tmp/d47-fixed
#   → 자동 적용 17건(설정 13 · 평문→해시 3 · 주석 1) · 막음 17→16 · 주의 72→56 · 참고 23→21
#   → 해결 17종(지적 19건) · 새로 생김 0종 · 사용자 지문 동일
python -m redis_guard.cli diff examples/before examples/after
python -m redis_guard.cli acl-check app GET examples/after --keys app:1
```

## before 에 심어 둔 것

- **설정 문법/시작 거부**: `aclfile users.acl` 과 설정 안 `user legacy`·`user default` 줄을 함께(Redis 거부) ·
  `maxmemory 1gb # cap`(줄 끝 `#` 은 값 → 인자 수) · `save 900 1 # note`(Invalid save parameters) ·
  `fooobar yes`(Redis 에 없는 지시어) · `include missing.conf`(못 읽음) · `port` 두 번(마지막 값)
- **열림**: `bind 0.0.0.0` · `protected-mode no` · default on nopass `~* &* +@all` · `aclfile` 안 default nopass ·
  `requirepass admin1234`(약함·흔함 · aclfile 로 무시 · `user default` 줄이 덮음)
- **위험**: `enable-debug-command yes` · `enable-module-command local` · `enable-protected-configs yes` ·
  `lua-time-limit 30000` · `proto-max-bulk-len 2gb` · `loadmodule /usr/lib/redis/modules/bad.so` · `dir /tmp` · `maxmemory 0`
- **영속화·복제·클러스터·운영**: `appendonly yes`+`appendfsync no` · `auto-aof-rewrite-percentage 0` ·
  `stop-writes-on-bgsave-error no` · `rdbchecksum no` · `rdbcompression no` · `sanitize-dump-payload no` ·
  `aof-use-rdb-preamble no` · `aof-load-truncated yes` · `save 900 1 # note` · `replica-read-only no` ·
  `replicaof 127.0.0.1 6379` + `masterauth redis` · `replica-priority 0` · `replica-serve-stale-data no` ·
  `cluster-enabled yes` + `cluster-node-timeout 2000` + `cluster-require-full-coverage no` +
  `cluster-allow-reads-when-down yes` · `unixsocket /tmp/redis.sock` + `unixsocketperm 777` ·
  `acl-pubsub-default allchannels` · `daemonize yes`+`logfile ""` · `loglevel debug` · `timeout 0` ·
  `tcp-keepalive 0` · `maxclients 20000` · `slowlog-log-slower-than -1` · `latency-monitor-threshold 0`
- **ACL 파일 (`users.acl`)**: 첫 줄 `#` 주석(Redis 가 읽기를 멈춤) · 평문 `>admin1234`·`>app-password-1234`·`>password` ·
  흔한 비밀번호 `redis` 의 해시 · `#abcd` 모양 틀림 · `admin` 두 번 · user 아닌 줄 · 따옴표 오류 · 빈 이름 ·
  `~* ~app:*` · `&* &x` · `+gett` · `+@nosuch` · 토큰 `bogus` · 닫히지 않은 선택자 · `nopass` 사용자 ·
  켠 채 비밀번호 없음 · off 사용자 · 명령 없음 · 키 없이 `+get` · 채널 없이 `+publish` · `%R~r:*` 에 `+@write` ·
  사실상 전체 패턴 `~a*`·`&n*` · 선택자 `(+@all ~*)` · 명령 없는 선택자 · `+@dangerous` · 관리자 등가

## after 가 100/100 인 이유

- `bind 127.0.0.1` · `protected-mode yes` · `aclfile users.acl` · `acl-pubsub-default resetchannels` · `requirepass` 없음
- `aclfile` 에 `user default off` 를 먼저 두고, 사용자 셋만:
  `app` (`+@read +@write -@dangerous -@admin`, `~app:*`, `&app:events:*`) ·
  `reader` (`+@read -@dangerous -@admin`, `~read:*`) · `worker` (`+@read +@write -@dangerous -@admin`, `~jobs:*`, `&jobs:queue:*`)
  — 모두 SHA-256 해시 비밀번호, `resetchannels`, `-@all` 에서 시작
- 영속화 `appendfsync everysec` · `aof-load-truncated no` · `sanitize-dump-payload yes` · `rdbchecksum yes` · `save 900/300/60`
- `maxmemory 512mb` · `dir /var/lib/redis` · `logfile`/`pidfile` 설정 · `timeout 300` · `tcp-keepalive 300` ·
  `latency-monitor-threshold 100` · `slowlog-log-slower-than 10000` · `lua-time-limit 5000` · `proto-max-bulk-len 512mb` ·
  `enable-*-command no` · `unixsocketperm 700` · `cluster-enabled no`
