# Day 45 인스타그램 캡션 — zone-guard

- 영상: `reels-day45.mp4` (1080×1920 · 20.5초 · H.264 High + AAC 48kHz 스테레오 · -15.2 LUFS · 피크 -3.4 dBTP · faststart)
- 커버: `reels-day45-poster.png`
- 해시태그·본문에 학교명 없음

## 복사용 본문

```text
레코드가 다 파싱돼도, 존은 안 뜬다 🔥

DNS 존 파일은 레코드 목록이 아니라 관계·시계·위임·약속입니다.

www2 CNAME www.example.com  ← 뒤 점이 없어 origin 이 한 번 더 붙는다
→ www.example.com.example.com. (name-doubled-origin · 막음)

www CNAME ns1  +  www A 203.0.113.5
→ CNAME 과 다른 타입은 같은 이름에 못 선다 (cname-coexist · 막음)

v=spf1 include:… include:… +all
→ 조회 10회 초과는 permerror · +all 은 모든 발신자 허용 (mail-spf-lookups-over-10 · 막음)

child IN NS ns.child   (ns.child A 없음)
→ in-bailiwick 위임 NS 의 글루가 없다 — 리졸버가 못 찾는다 (deleg-glue-missing · 막음)

Day 45 · zone-guard — DNS 마스터 존 파일을 내보내기 전에 읽는 MCP
(읽기 전용 · 네트워크 없음 · 실행 없음 · 런타임 의존성 mcp 뿐)

무엇을 보나 — 규칙 176종 (16영역 · 막음 82 · 주의 73 · 참고 19 · 확인 2)
· file 13 · syntax 14 — $ORIGIN·$TTL·괄호·따옴표·이스케이프 직접 파서 ($INCLUDE·$GENERATE 는 확인=hold)
· name 10 — 라벨 63옥텟·전체 253·빈 라벨·와일드카드 위치·origin 두 번 붙음·존 밖 owner
· ttl 8 — $TTL 도 TTL 도 없음 · RRset 안 TTL 섞임 · 0 · 30초 미만·1주 초과 · 2^31-1
· soa 18 — SOA 하나·apex·첫 레코드 · serial 날짜 모양 · refresh/retry/expire/minimum (RFC 1912)
· ns 6 · deleg 5 — apex NS · 루트·IP·CNAME 대상 · 위임 NS 하나 · in-bailiwick 글루 없음 · 가려진 데이터(occluded) · 중첩 cut
· cname 13 — apex CNAME · 다른 타입과 공존 · 둘 이상 · 자기 참조 · 순환 · 4칸 넘는 사슬 · dangling · DNAME
· addr 13 — IPv4/IPv6 문법 · 앞자리 0 · family 불일치 · IPv4-mapped · 사설·루프백·링크로컬·CGNAT·0.0.0.0·멀티캐스트 · RFC 5952 정본
· mx 5 — null MX(0 .) 규칙 · 대상 CNAME·IP·주소 없음
· txt 20 — TXT 255옥텟 · SPF 중복·apex 밖·버전·all 없음·+all·조회 10회·모르는 기구·ptr · MX 있는데 SPF/DMARC 없음 · DMARC p/ pct/ rua
· caa 8 — flags 0/128 · tag · 소문자 · 빈 값 · apex 밖 · iodef 스킴 · critical+모르는 tag · 따옴표
· srv 6 · ptr 4 — _service._proto.name · 대상 CNAME · arpa 밖 owner
· dnssec 31 — DS digest type/길이/hex/SHA-1 · DNSKEY ZONE bit·protocol·base64·RSA 1024비트 · RRSIG 시각·만료·inception·유효기간·labels·signer · NSEC3PARAM iterations·flags·salt
· hygiene 2 — 겹치는 레코드 · 구조만 읽는 타입(HINFO·LOC·NAPTR·SVCB…)은 참고 표시

점수 = 100 − 막음×25 − 주의×8 · 막음·확인 있으면 보류(exit 2)

실측 (2026-12-31, 원문은 저장소에 넣지 않음)
· 공개 존 417개 — IANA 루트 존 1 · knot 192 · nsd 219 · dnspython 5 · 레코드 76,934 · 파싱 실패 0
· 루트 존 24,893 레코드 → 막음 0 · 주의 13(전부 SHA-1 DS) · 참고 7,831(IPv6 비정본 5,582 등)
· 상위 적중: IPv6 비정본 5,818 · 추가 글루 3,564 · RRSIG 만료 1,037 · TTL 0/짧음 572
· 4.2ms/파일(knot) · 14.1ms/파일(nsd) · 2.76s/파일(루트 존)

독립 도구 대조 — dnspython 2.9.2
· dnspython 이 읽은 391개 파일 · 레코드 75,512/75,525 일치 (99.983%)
· 파일 통째 일치 368/391 (94.12%) · 차이 23은 중복 레코드 · CNAME/DNAME 여럿 · 존 밖 레코드 · RFC 3597 \#
· TTL 74,909/74,910 (99.999%) · 이름 46,072개 중 막음 3 = dnspython 거부 3
· dnspython 이 못 읽은 26개(새 타입 DELEG·ALIAS, 문법 오류)는 우리가 읽고 막는다

before → after
· before 0/100 보류 (막음 22 · 주의 38 · 참고 6, 규칙 55종·지적 66건)
· after 100/100 통과 (막음 0 · 주의 0 · 참고 0)
· 해결 55종(66건) · 새로 생김 0
· 자동 수정 7건: TTL 1h→3600 · IPv6 2001:0DB8…→2001:db8::1 · CAA 따옴표 · DS 소문자 · 중복 3쌍 제거
  → 레코드 57→54 · 막음 22→22 · 주의 38→34 · 참고 6→2 · 해결 5종(7건)
· 사람 몫: apex CNAME·순환·글루 없음·+all·만료된 RRSIG — 없는 것을 지어내지 않는다

판정하지 않는 것
· DNS 조회 없음(네트워크 없음) — 존이 실제로 위임됐는지 모른다
· 서명 검증 없음 — RRSIG 시각·모양만, 암호 계산은 안 한다
· $INCLUDE·$GENERATE 는 펼치지 않는다 — 통과가 아니라 확인(hold)
· HINFO·LOC·NAPTR·SVCB 는 구조만 · RFC 3597 \# 제네릭 RDATA 는 계산 안 함

존 파일은 남에게 보내는 약속입니다.
모르는 것은 통과로 바꾸지 않습니다.

#1일1스킬 #DNS #존파일 #BIND #네임서버 #DNSSEC #SPF #DMARC #CAA #MCP #ModelContextProtocol #개발자 #보안 #데브옵스 #인프라 #오픈소스 #프로그래밍 #1일1스킬Day45
```

## 업로드 체크리스트

- [ ] `reels-day45.mp4` 업로드 (20.5초 · 1080×1920 · 커버는 `reels-day45-poster.png`)
- [ ] 캡션 붙여넣기 — 학교명·학교 해시태그 없음 확인
- [ ] 공개 범위 확인
