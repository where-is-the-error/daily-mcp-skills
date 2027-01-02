# Day 47 인스타그램 캡션 — redis-guard

- 영상: `reels-day47.mp4` (1080×1920 · 20.5초 · H.264 High + AAC 48kHz 스테레오 · -15.2 LUFS · 피크 -2 dBTP 이하 · faststart)
- 커버: `reels-day47-poster.png`
- 해시태그·본문에 학교명 없음

## 복사용 본문

```text
ACL 파일에 # 주석 한 줄 넣었더니 Redis 가 안 떴습니다 😅

Redis ACL 파일은 redis.conf 랑 규칙이 다릅니다.
# 줄이 있으면 "should start with user keyword" 로 읽기를 멈춥니다.
공개 *.acl 57개 중 15개(508줄)가 이 상태였습니다.

redis.conf 도 사람이 읽는 것과 Redis 가 읽는 것이 다릅니다.
· 줄 끝 # 은 주석이 아니라 값 (bind 127.0.0.1 # note → # 과 note 도 인자)
· 같은 지시어는 마지막 값만 남김 (port 6379 → port 6380)
· aclfile 과 user 줄을 같이 쓰면 시작 거부
· aclfile 에 user default 줄이 없으면 default 는 on nopass ~* &* +@all 그대로
· ~* 뒤에 ~app:* 를 더하면 Redis 가 거부
· user admin 을 두 번 쓰면 Redis 7+ 는 거부 (6.2 는 합쳐 읽음)

Day 47 · redis-guard — redis.conf 와 ACL 파일을 붙이기 전에 읽는 MCP
(읽기 전용 · 오프라인 · Redis 실행 없음 · 런타임 의존성 mcp 뿐)

무엇을 보나 — 규칙 133종 (막음 34 · 주의 58 · 참고 38 · 확인 3)
· file 23 — sdssplitargs 문법·따옴표/이스케이프·모르는 지시어·인자 수·save 오류·dbfilename 경로·include 순환·aclfile+user 충돌·중복 사용자
· net 11 — bind 0.0.0.0/*/::·bind 없음·protected-mode no·듣는 곳 없음·unixsocket 권한 777
· auth 10 — 원격에 열린 default nopass(막음)·약한/흔한 requirepass·requirepass 가 사라지는 조합·aclfile 에 default 줄 없음(막음)
· danger 12 — enable-debug/module/protected-configs·원격 default +@all·loadmodule·dir /tmp·maxmemory 0
· persist 12 — appendfsync no·AOF 자동 재작성 끔·rdbchecksum no·sanitize-dump-payload no·stop-writes no
· repl 8 · tls 6 · cluster 3 · hygiene 11 · acluser 37 — nopass·평문 비밀번호·흔한 비밀번호의 해시·~*/&*/+@all·관리자 등가·@dangerous 허용·키 없이 명령만·%R/%W 방향 때문에 막히는 명령·선택자·ACL 파일 주석 줄(막음)

ACL 판정은 Redis ACL DRYRUN 과 같은 질문에 답합니다
— 사용자 하나가 명령(카테고리·하위 명령·첫 인자)·키(글롭, %R/%W/%RW)·채널·선택자(...)를 쓸 수 있는지 계산.

점수 = 100 − 막음×25 − 주의×8 · 막음·확인 있으면 보류(exit 2)

예제 before → after
· before 0/100 보류 (막음 17 · 주의 72 · 지적 112 · 사용자 24명) → after 100/100 통과 (지적 0 · 사용자 4명)
· 자동 수정 17건: 평문 >비밀번호 → #<SHA-256> 3 · ACL 주석 줄 삭제 1 · protected-mode·enable-*·appendfsync·rdbchecksum·tcp-keepalive·unixsocketperm 등 13
· 다시 읽어 채점 · 사용자 뜻 지문 동일 · 원본 불변 · 새 폴더에만

실측 (2027-01-02, 원문은 저장소에 넣지 않음)
· 공개 redis.conf 130개 — 지시어 4,736 · 파싱 실패 0 · 1.74ms/파일
· 판정: 주의 70 · 보류 60 · 지적 막음 79 · 주의 481 · 참고 561
· 많은 것: sanitize-dump-payload no 130 · latency-monitor 0 130 · timeout 0 122 · maxmemory 0 104 · logfile "" 100 · default on+nopass 95 · 원격에 열린 default 50 · bind 0.0.0.0/* 42 · protected-mode no 39

독립 대조 — 진짜 Redis 8.0.2 서버를 띄워서
· ACL GETUSER 16/16 일치 · ACL DRYRUN 520/520 일치 (불일치 0)
· CONFIG GET 14개 설정 700/700 일치
· 공개 redis.conf 130개 시작 가능/불가 대조: 비교 87/87 일치 (환경에 없는 dir 43개 제외)
· 공개 *.acl 83개 읽힘/거부 대조: 83/83 일치

규칙 133종 · 툴 26개 · 테스트 358 passed
원본 2개: redis/mcp-redis (MIT, ★655) × skycat-jing/redisvet (MIT, ★0) — 코드 복사 0, 설계만

#Redis #Redis보안 #ACL #redisconf #데브옵스 #DevOps #서버보안 #인프라 #백엔드 #개발자 #MCP #ModelContextProtocol #보안점검 #클라우드 #SRE
```
