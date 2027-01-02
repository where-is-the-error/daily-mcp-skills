# redis-guard — redis.conf 와 ACL 파일을 붙이기 전에 읽는 MCP

**Redis 가 읽어 주는지, 그리고 이대로 띄우면 누가 무엇을 할 수 있는지.**
`redis.conf` 와 ACL 파일(`*.acl` · 설정 안 `user` 줄)을 Redis 8 이 읽는 방식 그대로 해석해
**Redis 가 시작을 거부할 것인지 · 비밀번호 없이 열리는지 · 어떤 사용자가 어떤 명령·키·채널을
쓸 수 있는지**를 계산하고, 뜻이 그대로인 것만 새 파일에 고쳐 다시 잽니다. 오프라인 · 읽기 전용 ·
Redis 실행 없음 · 런타임 의존성 `mcp` 뿐.

```
$ redis-guard check examples/after
redis.conf + users.acl · 지시어 43개 · 사용자 4명(켜짐 3 · 비밀번호 3 · nopass 0) · 규칙 133종
점수 100/100 · 판정 통과 (막음 0 · 주의 0 · 참고 0 · 확인 0)

걸린 규칙이 없습니다.
```

```
$ redis-guard check examples/before --limit 8
redis.conf + users.acl · 지시어 48개 · include 1개(못 읽음 1) · 사용자 24명(켜짐 23 · 비밀번호 20 · nopass 2) · 규칙 133종
점수 0/100 · 판정 보류 (막음 17 · 주의 72 · 참고 23 · 확인 0)

■ [file-aclfile-and-user] aclfile 과 설정 안 `user` 줄을 함께 쓴다 — Redis 가 'define either an ACL file or declare users directly ... but not both' 로 시작을 거부한다 (redis.conf:8 · user)
■ [file-wrong-arity] 지시어 인자 수가 틀리다 — 'maxmemory' 인자 3개 (기대 1~1개) (redis.conf:17 · maxmemory)
■ [file-save-invalid] save 인자가 틀리다 — save 인자 4개 — Redis 는 '' 또는 '초 변경' 두 개만 받는다 (redis.conf:19 · 900 1 # note)
■ [file-unknown-directive] Redis 에 없는 지시어다 — Redis 에 없는 지시어 'fooobar' (redis.conf:50 · fooobar)
■ [auth-open-remote] 비밀번호 없이 네트워크에 열려 있다 — default 사용자가 on+nopass 인데 bind 가 원격 주소를 포함한다 — 비밀번호 없이 네트워크에서 누구나 붙는다 (users.acl:2 · default)
■ [acl-file-comment-line] ACL 파일에 '#' 주석 줄이 있다 — ACL 파일의 '#' 줄 — Redis 는 'should start with user keyword' 로 읽기를 멈춘다 (users.acl:1 · # Day 47 before — users.acl …)
■ [acl-file-duplicate-user] ACL 파일에 같은 사용자가 두 번 있다 — 'admin' 이 3줄에 이미 있다 — Redis 는 Duplicate user 로 읽기를 멈춘다 (users.acl:4 · admin)
■ [acl-pattern-after-allkeys] ~* 뒤에 키 패턴을 더했다 — '~*' 뒤에는 키 패턴을 더할 수 없습니다 — Redis 가 거부한다 (users.acl:19 · oops)
… 나머지 104건 (--limit 112 또는 --severity·--area 로 좁혀 보기)
```

```
$ redis-guard acl-check app SET examples/after --keys app:1 --args "app:1 v"
ACL CHECK — app · SET app:1 v · 키 app:1 → 허용 (허용 · root · 규칙 +@write)
$ redis-guard acl-check app SET examples/after --keys read:1 --args "read:1 v"
ACL CHECK — app · SET read:1 v · 키 read:1 → 거부 (키 'read:1' 에 쓰기 권한이 없다 · 규칙 +@write)
$ redis-guard user worker examples/after --limit 6
사용자 worker · on · 비밀번호 해시 1개 · 출처 users.acl:4
  키: ~jobs:*
  채널: &jobs:queue:*
  명령 규칙: -@all +@read +@write -@dangerous -@admin
  쓸 수 있는 명령 197개 (하위 포함) — 키 필요 178 · pubsub 0 · 위험 0 · 관리 0
    명령: append, bitcount, bitfield, bitfield_ro, bitop, bitpos …
```

```
$ redis-guard fix examples/before --out /tmp/redis-fixed
새 파일에 썼습니다 — /tmp/redis-fixed/redis.conf, /tmp/redis-fixed/users.acl · 자동 적용 17건
점수 0 → 0 · 판정 보류 → 보류
막음 17 → 16 · 주의 72 → 56 · 참고 23 → 21 · 확인 0 → 0
해결 17종(지적 19건) · 새로 생김 0종 · 남음 70종
뜻 확인: 바뀐 설정 지시어 13개 · 사용자 지문 동일
```

## 원본 2개 (실제 공개 저장소, 2027-01-02 확인)

| 원본 | 라이선스 | 별 · 최근 푸시 (확인 2027-01-02) | 가져온 설계 |
|---|---|---|---|
| [redis/mcp-redis](https://github.com/redis/mcp-redis) — 공식 Redis MCP 서버 (Python) | **MIT** | ★655 · 2026-12-21 | **읽기 먼저·범위를 좁혀 읽기·툴 표면을 좁히기.** `type` 으로 키 모양을 먼저 보고, `scan_keys` 는 `KEYS` 대신 `SCAN` 커서로 나눠 읽고(응답 상한), `server_management` 는 `INFO`·`CLIENT LIST` 같은 읽기만 한다. **도구 표면은 ACL 과 별개**라는 지적 — "Redis ACL 은 서버가 *실행할* 수 있는 것을 제한하지, 서버가 *제공하는* 툴을 바꾸지 않는다" → `MCP_REDIS_ALLOWED_TOOLS` 허용 목록(모르는 이름·빈 값이면 시작을 멈춤)을 이 도구의 `REDIS_GUARD_ALLOWED_TOOLS` 로 옮겼다. `annotations.py` 의 태도(프로토콜 기본값은 조심스럽지 않다 — `readOnlyHint` 를 안 붙이면 고객이 파괴적 도구로 본다)도 가져와 이 서버는 전부 읽기 전용(새 파일 쓰기만 예외)으로 둔다. |
| [skycat-jing/redisvet](https://github.com/skycat-jing/redisvet) — redis.conf·ACL 정적 검토 (Python 표준 라이브러리) | **MIT** | ★0 · 2026-12-26 | **서버에 붙지 않고 파일만 읽어 여는 것을 잡는 태도.** 뒤에서 `bind` 모든 인터페이스 · 비밀번호 없음 · `default` on+nopass · `~*`/`&*`/`+@all` · 평문 ACL 비밀번호 · 위험 명령 · `protected-mode no` · `enable-debug-command yes` 같은 18개 규칙, “`#` 은 줄 머리에서만 주석(줄 끝 `#` 은 값)”, “마지막 값이 이긴다”, “비밀번호 값은 출력하지 않는다”를 가져와 규칙 133종·실제 Redis 의미론·자동 수정·MCP 로 넓혔다. |

두 원본의 **코드를 복사하지 않았습니다.** 위 두 태도(먼저 읽고·좁혀 읽고·제공할 툴을 좁히는 MCP /
파일에만 대고 Redis 를 열지 않는 정적 검토)만 가져와, 어느 쪽도 하지 않던
**규칙 133종 + Redis ACL DRYRUN 등가 계산 + 뜻 보존 자동 수정 + MCP 26툴**을 새로 만들었습니다.

**사실 표 두 가지**는 Redis 8.0.2 (Debian `redis-server 8.0.2-3+deb13u3`) 서버를 띄워 읽은 공개 사실만
옮겼습니다 — Redis 코드는 포함하지 않았습니다(Redis 8 은 RSALv2/SSPLv1/AGPLv3). `ACL CAT`·`COMMAND LIST`·
`COMMAND INFO` 로 뽑은 **명령 394개(상위 265 · 하위 129)와 카테고리 21개**, `CONFIG GET *` 로 뽑은
**파라미터 203개와 기본값**, `config.c` 가 받아 주는 옛 이름(별칭 22)과 무시하는 옛 지시어 4개.
표가 없으면 모르는 지시어·명령을 판정하지 않고 **확인(hold)** 으로 남깁니다.

## 무엇을 재는가 — 규칙 133종 (막음 34 · 주의 58 · 참고 38 · 확인 3)

점수는 `100 − 25×막음 − 8×주의`. **막음이나 확인(hold)이 하나라도 있으면 `보류`(exit 2)**,
주의만 있으면 `주의`(exit 1), 아니면 `통과`(exit 0)입니다.
**막음**은 "Redis 가 시작을 거부하거나, 이대로 띄우면 비밀번호 없이 열리거나 관리자와 같아진다";
**주의**는 좁히지 않은 권한·약한 스위치·흔한 비밀번호; **참고**는 기본값·스타일; **확인**은
오프라인으로 판정하지 못하는 것(못 읽은 파일·표 없음)입니다.

| 영역 | 수 | 보는 것 | 예 |
|---|---|---|---|
| file (23) | 23 | sdssplitargs 문법 · 지시어 표 | 따옴표 안 닫힘 · 모르는 지시어(Redis 8 거부) · 인자 수 · yes/no · 숫자·포트·메모리 · enum · `save 0 0` · `dbfilename` 에 경로 · 줄 끝 `#` 은 주석이 아님 · include 못 읽음·순환 · aclfile+`user` 충돌(시작 거부) · 같은 사용자 두 번(Redis 7+) · `rename-command` 모르는 명령·이름 충돌 · 무시되는 옛 지시어 |
| net (11) | 11 | 어디에 듣는가 | `bind 0.0.0.0`·`*`·`::` · bind 없음(기본 `* -::*`) · 공인 주소 bind · `protected-mode no` · 듣는 곳 없음(`port 0` + 소켓 없음) · unixsocket 0o007/0o070·임시 디렉터리·권한 미지정 |
| auth (10) | 10 | 비밀번호 없이 닿는가 | **원격에 열린 default on+nopass(막음)** · protected-mode 에만 기대기 · 로그인할 사용자 없음 · `requirepass ""`·약함·흔함 · `requirepass`+`user default`(비밀번호 사라짐) · `user default off`+`requirepass`(AUTH 해도 WRONGPASS · 막음) · aclfile+requirepass(무시됨) · **aclfile 에 default 줄 없음(내장 default 가 활짝 · 막음)** |
| danger (12) | 12 | 위험한 문 | `enable-debug-command`·`enable-module-command`·`enable-protected-configs` yes/local · 원격에 열린 default `+@all` · `lua-time-limit` > 5000 · `proto-max-bulk-len` > 512mb · `loadmodule` · `dir /`·`/tmp` · `maxmemory 0` |
| persist (12) | 12 | 잃어도 되는가 | `appendonly yes`+`appendfsync no`/always · `auto-aof-rewrite-percentage 0` · `stop-writes-on-bgsave-error no` · `rdbchecksum no` · `rdbcompression no` · `sanitize-dump-payload no`(기본 no) · `aof-use-rdb-preamble no` · `aof-load-truncated yes` · 영속화 없음 · `save` 간격 10초 미만 · replica 디스크 오류 무시 |
| repl (8) | 8 | 복제 | `replica-read-only no` · replicaof 인데 `masterauth` 없음·약함 · `masteruser` 만 · `replica-priority 0` · 로컬 replicaof · `replicaof` 포트가 숫자 아님(막음) · `replica-serve-stale-data no` |
| tls (6) | 6 | TLS 설정 | `tls-port` 인데 cert/key 없음(막음) · CA 없음(막음 · Redis 8 이 TLS 설정 실패로 멈춤) · `tls-auth-clients no`/optional · TLSv1/1.1 · 약한 암호(RC4·3DES·NULL·MD5·CBC…) |
| cluster (3) | 3 | 클러스터 | `cluster-node-timeout` < 5000 · `require-full-coverage no` · `allow-reads-when-down yes` |
| hygiene (11) | 11 | 운영 | daemonize+로그 없음·pidfile 없음 · logfile 빈 값 · `loglevel debug`/nothing · slowlog 음수·> 100ms · latency-monitor 0 · `timeout 0` · `tcp-keepalive 0` · `maxclients` > 10000 |
| acluser (37) | 37 | 사용자 하나하나 | `nopass` · on 인데 비밀번호 없음 · off · 명령 없음 · 평문 `>`·16자 미만·흔한 말·흔한 말의 해시 · **해시 모양 틀림(막음)** · `~*`·`%R~*`·`&*`·`+@all`·관리자 등가 · `@dangerous`/`@admin` 허용 목록 · 모르는 명령·카테고리·토큰(막음) · 선택자 괄호(막음) · `~*` 뒤 패턴·`&*` 뒤 채널(막음) · 사실상 전체 키/채널 패턴 · 키 없이 키 명령 허용 · 채널 없이 pub/sub 허용 · `%R`/`%W` 방향 때문에 막히는 명령 · ACL 파일 주석 줄(막음 — Redis 는 `#` 줄에서 읽기를 멈춘다)·user 아닌 줄·중복 사용자·따옴표 오류 · 빈 이름(막음) · 선택자 관리자·명령 없음 · `acl-pubsub-default allchannels` |

**ACL 판정은 Redis `ACL DRYRUN` 과 같은 질문에 답합니다.** 사용자 하나에 대해
명령(`+@cat` · `+cmd` · `+cmd|하위명령` · `+cmd|첫인자`) · 키(`~` · `%R~` · `%W~` · `%RW~`, Redis 글롭) ·
채널(`&`) · 선택자(`(...)`, root 와 OR)를 순서대로 적용해(마지막으로 맞는 규칙이 이김)
`acl_check` 가 허용/거부와 근거(층·규칙·이유)를 돌려줍니다.

**자동 수정** — 사실을 지어내지 않고 기계적으로 정해지는 17건(예제 기준)만 새 폴더에 씁니다:
평문 `>비밀번호` → `#<SHA-256>`(같은 비밀번호, 파일에 원문만 사라짐) · ACL 파일의 `#` 주석 줄 삭제 ·
`protected-mode no→yes` · `enable-*-command yes/local→no` · `replica-read-only no→yes` ·
`appendfsync no→everysec` · `stop-writes-on-bgsave-error no→yes` · `rdbchecksum no→yes` ·
`sanitize-dump-payload no→yes` · `tcp-keepalive 0→300` · `unixsocketperm` → 700 ·
`acl-pubsub-default allchannels→resetchannels` · `cluster-allow-reads-when-down yes→no`.
고친 뒤 **다시 읽어 채점**하고, 바뀐 설정이 자동 수정한 지시어뿐인지 · 사용자 뜻 지문(해시 집합·키·채널·
규칙·선택자, 원문 없이)이 같은지 확인한 뒤에만 씁니다. 원본 불변 · 이미 있는 디렉터리 거부.

## 실측 — 공개 redis.conf 130개 · *.acl 83개 (2027-01-02, 원문은 저장소에 넣지 않음)

GitHub 코드 검색(`gh search code`)으로 모은 공개 파일 213개(`tools/corpus_probe.py`, 파일은 저장소 밖).

| 항목 | 값 |
|---|---|
| redis.conf | **130개** · 지시어 **4,736개** · 파싱 실패 **0** · **1.74ms/파일** (전체 459ms) |
| 판정 | 통과 0 · **주의 70 · 보류 60** · 확인(hold) 5개 파일 |
| 지적 | 막음 **79** · 주의 **481** · 참고 **561** · 확인 **5** |
| 상위 규칙 | `sanitize-dump-payload no` 130 · `latency-monitor-threshold 0` 130 · `timeout 0` 122 · `maxmemory 0` 104 · `logfile ""` 100 · `acl-default-nopass` 95 · `bind` 없음 51 · **원격에 열린 default 50** · `bind 0.0.0.0/*` 42 · 무시되는 옛 지시어 40 · `protected-mode no` 39 · 약한 requirepass 31 |
| *.acl | 83개 중 Redis ACL 형식 **57개** — 그대로 읽히는 파일 **40** · 거부될 파일 **17** |
| ACL 파일의 현실 | **주석(`#`) 줄이 있는 파일 15개(508줄)** — Redis 는 ACL 파일의 주석을 읽지 않고 거부한다 · user 아닌 줄 29 · 모양 틀린 해시 15 · 모르는 토큰 4 · 모르는 명령 2 · 중복 사용자 1 |

## 독립 구현 대조 — 실제 Redis 8.0.2 서버 (`tools/crosscheck.py`)

Redis 바이너리는 저장소에 넣지 않았습니다. Debian 패키지(`redis-server_8.0.2-3+deb13u3_amd64.deb`)를
풀어 `REDIS_GUARD_REDIS_SERVER` 로 주고, 진짜 서버를 unix 소켓으로 띄워 맞댔습니다.

| 대조 | 결과 |
|---|---|
| **ACL 구조** — 합성 사용자 15명을 `ACL GETUSER` 와 (켬/끔 · nopass · 해시 목록 · 키 토큰 · 채널 토큰 · 선택자 키/채널) | **16/16 일치 · 불일치 0** |
| **ACL 권한** — 15명 × 40가지 명령/키/채널을 `ACL DRYRUN` 과 비교 | **520/520 일치 · 불일치 0** (off 사용자 1명 40건은 DRYRUN 이 enabled 를 보지 않아 비교에서 뺌) |
| **유효 설정** — 14개 설정 × 지시어 50개를 `CONFIG GET` 과 비교 (마지막 값·별칭·메모리·bool·enum·save·replicaof) | **700/700 일치 · 불일치 0** |
| **공개 redis.conf 130개** — 실제 Redis 8.0.2 로 띄워 보고 "시작 가능/불가" 예측과 대조 | 시작 84 · 실패 46. 이 환경에 없는 `dir`·include 경로 때문에 실패한 43개는 제외 → **비교 87개 전부 일치(87/87 · 불일치 0)**. 그 밖에 실패 3개(무시 못 하는 지시어 1 · 기타 설정 오류 2)는 우리가 막음으로 예측 |
| **공개 *.acl 83개** — 실제 Redis 8.0.2 에 `aclfile` 로 읽혀 보고 읽힘/거부 예측과 대조 | 수락 40 · 거부 43 → **83/83 일치 · 불일치 0** |

대조에서 잡아 고친 것: `allcommands`·`nocommands` 별칭 토큰 · `>` 빈 비밀번호 · `~*`/`&*` 반복 허용 ·
Redis 8 이 받아 주는 옛 지시어(`list-max-ziplist-*`·`io-threads-do-reads`…)와 별칭(`slaveof`→`replicaof` 등) ·
클러스터 모드에서 `databases` 는 1. Redis 6.2 는 같은 `user` 줄을 합쳐 읽지만(직접 확인) 이 도구는
Redis 7.0+ 처럼 **중복 사용자 줄을 거부**로 봅니다.

## 예제  before → after

`examples/before` (0/100 · 보류 · 막음 17·주의 72·참고 23 · 지적 112 · 지시어 48 · 사용자 24) →
`examples/after` (100/100 · 통과 · 지적 0 · 지시어 43 · 사용자 4).
before 는 aclfile 과 `user` 줄을 함께 쓰고 · 모르는 지시어 · 줄 끝 `#`(인자 수·save 오류) · ACL 파일 첫 줄 주석 ·
평문·짧은·흔한 비밀번호 · 흔한 비밀번호의 해시 · 해시 모양 오류 · `~*` 뒤 패턴 · `&*` 뒤 채널 · 모르는 명령·
카테고리·토큰 · 닫히지 않은 선택자 · 중복 사용자 · user 아닌 줄 · 따옴표 오류 · 빈 이름 · `nopass`/off/비번 없음 ·
키·채널·방향 없이 명령만 허용 · 관리자 등가 · 위험/관리 명령 전체 · `acl-pubsub-default allchannels` 등을 심었습니다.
after 는 `bind 127.0.0.1` · `protected-mode yes` · `aclfile users.acl`(주석 없음) · `default off` ·
`app`·`reader`·`worker` 세 사용자(SHA-256 해시, `-@all +@read/+@write -@dangerous -@admin`, 접두사 키·채널) · 영속화·관찰 값.

```
$ redis-guard fix examples/before --out /tmp/redis-fixed
자동 적용 17건 (설정 13 · 평문→해시 3 · 주석 줄 삭제 1) · 해결 17종(지적 19건) · 새로 생김 0종
막음 17 → 16 · 주의 72 → 56 · 참고 23 → 21 · 남음 70종 (사람 몫: bind·nopass·~*·중복·모르는 것)
```

## MCP 툴 26개

`load_config` · `load_text` · `reset` · `stats` · `bind_report` · `effective_config_report` ·
`directives_report` · `users_report` · `acl_explain` · `acl_check` · `acl_list` · `command_info` ·
`command_search` · `categories_report` · `audit` · `release_gate` · `findings` · `area_report` ·
`audit_file` · `plan_fixes` · `write_fixed` · `compare_audits` · `compare_bundles` · `rule_catalog` ·
`explain_rule` · `overview`

```json
{"mcpServers": {"redis-guard": {
  "command": "python", "args": ["-m", "redis_guard.server"],
  "env": {"REDIS_GUARD_DIR": "/path/to/redis-configs"}}}}
```

- `REDIS_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않습니다.
- `REDIS_GUARD_ALLOWED_TOOLS="audit,acl_check"` 처럼 주면 그 툴만 등록합니다 — 모르는 이름·빈 값이면
  시작을 멈춥니다(redis/mcp-redis 의 허용 목록과 같은 태도).
- Claude Desktop·Cursor 등 MCP 클라이언트는 stdio(`python -m redis_guard.server`)로 붙습니다.

## CLI

```bash
pip install -e ".[dev]"
redis-guard check examples/before --areas --limit 20      # exit 2 보류
redis-guard check examples/after                          # exit 0 통과
redis-guard gate examples/before --json                   # 판정만
redis-guard fix examples/before --dry                     # 계획만
redis-guard fix examples/before --out /tmp/redis-fixed    # 새 폴더에 쓰고 다시 채점
redis-guard diff examples/before examples/after           # 유효 설정·사용자·채점 비교
redis-guard acl-check app GET examples/after --keys app:1
redis-guard acl-check app CONFIG examples/after --args "GET maxmemory"
redis-guard user worker examples/after                    # 사용자 유효 권한
redis-guard users examples/after · acl-list examples/after · effective examples/after · directives examples/after
redis-guard rules --area acluser · explain acl-file-comment-line · overview · stats examples/after
```

## 한계 (판정하지 않는 것)

- **Redis 를 실행하지 않습니다** — 실행 중인 메모리·복제 지연·네트워크 접근성·실제 로그인은 모릅니다.
  `ACL DRYRUN` 등가 계산은 파일의 규칙만 봅니다(off 사용자는 로그인 불가로 거부).
- 모듈(`loadmodule`) 코드·경로의 파일 내용은 보지 않습니다(존재만 주의로).
- TLS 인증서·키 파일의 유효성·만료·체인은 보지 않습니다(지시어와 파일 이름만).
- 비밀번호 강도는 45개 흔한 비밀번호 목록과 길이·글자 종류까지만 봅니다.
- 표는 **Redis 8.0.2 스냅샷** — 그 뒤에 생긴 명령은 모른다고 막고(막음), 그 전에 지워진 지시어는
  Redis 8 기준으로 판단합니다. Redis 6.2 의 `user` 줄 합치기·기본 채널 동작은 다릅니다(7.0+ 기준).
- include 의 상대 경로는 설정 파일 폴더 기준으로 찾습니다(Redis 는 프로세스 cwd 기준).
- `PSUBSCRIBE` 채널 패턴은 인자를 리터럴로 글로브 매칭합니다(Redis 내부의 패턴 포함 관계는 단순화).
- `fix` 는 사람이 정해야 하는 것(열림·비밀번호 선택·`~*` 좁히기·중복 정리)은 하지 않습니다.
- 표를 읽지 못하면 모르는 지시어·명령을 판정하지 않고 확인(hold)으로 남깁니다.

## 테스트 — 358 passed

`rule_battery 135`(규칙 133종 1:1 트리거 + 커버리지 + after 무결) · `conf 67` · `acl 52` ·
`audit 25` · `acl_check 15` · `cli 11` · `fix 10` · `report 10` · `server 10`(in-memory + stdio 서브프로세스
+ 툴 허용 목록) · `commands 9` · `examples 5` · `tools 5`. `git archive HEAD` 로 만든 깨끗한 트리에서도
같은 358 passed. 실측·대조 도구는 `tools/corpus_probe.py`(코퍼스 필요) · `tools/crosscheck.py`(Redis 8 바이너리 필요).

## 라이선스

이 Day 의 코드는 **MIT**. 원본 두 저장소(redis/mcp-redis · skycat-jing/redisvet)는 MIT 이며,
사실 표의 출처인 Redis 8.0.2 는 RSALv2/SSPLv1/AGPLv3 — 코드는 쓰지 않고 명령 이름·카테고리·기본값만
사실로 옮겼습니다.
