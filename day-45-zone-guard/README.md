# zone-guard — DNS 존 파일을 내보내기 전에 읽는 MCP

**레코드가 파싱된다고 존이 서비스되는 게 아니다.** BIND 마스터 파일(RFC 1035)을 읽어
**SOA 시계가 말이 되는지 · CNAME 과 다른 타입이 같은 이름에 서지 않는지 · 위임(zone cut)에
글루가 있는지 · SPF 조회가 10회를 넘지 않는지 · DNSSEC 서명이 아직 유효한지**를 재고,
뜻이 그대로인 것만 새 파일에 고쳐 다시 재는 MCP 서버입니다.

```
$ zone-guard check examples/before/example.com.zone
example.com.zone · origin example.com. · apex example.com. · 레코드 57 · 이름 28 · RRset 39 · 타입 13
점수 0/100 · 판정 보류 (막음 22 · 주의 38 · 참고 6 · 확인 0)

■ [addr-ipv4-invalid] A 레코드가 IPv4 주소 문법이 아니다 — '256.1.1.1' (옥텟 > 255) (line 41 · api.example.com.)
■ [caa-critical-unknown-tag] critical(128) CAA 인데 tag 를 모른다 — CA 가 발급을 거부한다 — flags 128 · tag 'unknown'
■ [cname-loop] CNAME 사슬에 순환이 있다 — loop1.example.com. → loop2.example.com. → loop1.example.com.
■ [mx-exchange-cname] MX 대상이 CNAME 이다 (RFC 2181) — target-cname.example.com. 는 CNAME
■ [name-doubled-origin] 상대 이름에 origin 이 한 번 더 붙는다 (뒤 점 빠짐) — 'www.example.com' → www.example.com.example.com.
■ [soa-rname-at-sign] SOA RNAME 에 @ 가 있다 — 점 표기의 메일 주소여야 한다 — 'admin@example.com.'
...
▲ [soa-refresh-lt-retry] SOA refresh 가 retry 보다 짧다 (RFC 1912: retry < refresh) — refresh 3600 < retry 7200
▲ [ttl-rrset-mixed] 같은 이름·타입(RRset) 안에서 TTL 이 다르다 — mail.example.com. A: TTL [30, 3600]
· [addr-ipv6-noncanonical] IPv6 표기가 정본(RFC 5952)이 아니다 — '2001:0DB8:0000:…:0001' → '2001:db8::1'
```

```
$ zone-guard check examples/after/example.com.zone
점수 100/100 · 판정 통과 (막음 0 · 주의 0 · 참고 0 · 확인 0)
```

```
$ zone-guard fix examples/before/example.com.zone --out /tmp/zone-fixed/example.com.zone
고쳤습니다 — /tmp/zone-fixed/example.com.zone · 레코드 57 → 54 · 자동 수정 7건
점수 0 → 0 · 판정 보류 → 보류
막음 22 → 22 · 주의 38 → 34 · 참고 6 → 2 · 확인 0 → 0
해결 5종(지적 7건) · 새로 생김 0종(지적 0건) · 남음 50종
  - 해결 [ttl-unit-format] TTL 이 1h30m 같은 단위 표기다 (초 숫자로 정규화)
  - 해결 [addr-ipv6-noncanonical] IPv6 표기가 정본(RFC 5952)이 아니다
  - 해결 [caa-value-unquoted] CAA 값을 따옴표 없이 썼다 (정본은 따옴표 표기)
  - 해결 [ds-digest-uppercase] DS digest 에 대문자 16진수가 있다
  - 해결 [hygiene-dup-record] 같은 owner·타입·RDATA 레코드가 겹친다
```

## 원본 2개 (실제 공개 저장소, 2026-12-31 확인)

| 원본 | 라이선스 | 별 · 최근 푸시 (확인 2026-12-31) | 가져온 설계 |
|---|---|---|---|
| [sickn33/agentic-awesome-skills — `skills/dns-management/SKILL.md`](https://github.com/sickn33/agentic-awesome-skills/blob/main/skills/dns-management/SKILL.md) (원저 [BagelHole/DevOps-Security-Agent-Skills `infrastructure/networking/dns-management`](https://github.com/BagelHole/DevOps-Security-Agent-Skills/tree/main/infrastructure/networking/dns-management)) — Agent Skill | **MIT** | ★56,033 · 2026-12-30 (원저 ★1,329 · 2026-05-22) | **존을 쓰기 전에 확인할 것.** 레코드 타입 표(A·AAAA·CNAME·MX·TXT·NS·SRV·CAA·PTR), **apex CNAME 은 RFC 1034 위반이라 alias 대상으로 푼다**, TTL 전략(변경 전에 먼저 낮춘다 — 이미 캐시된 TTL 은 안 줄어든다), 위임·권한 확인 후 쓰기, **DNSSEC 은 `+dnssec` 조회만으로 검증이 아니다(validator 필요)**, SPF·DKIM·DMARC 는 메일 사업자별 예시이고 정렬·보고 수신을 확인한다. 이 도구의 규칙은 이 지침을 기계 판정으로 옮긴 것이다. |
| [GitHub30/dns-mcp-server](https://github.com/GitHub30/dns-mcp-server) — MCP 서버(`fastmcp` + `dnspython`, `lookup_a_record`·`lookup_aaaa_record`·`lookup_mx_record`·`lookup_txt_record`·`lookup_ns_record`·`lookup_cname_record`·`lookup_ptr_record`·`lookup_any_record`, 전부 `readOnlyHint: True`) | **MIT** | ★2 · 2025-11-27 | **읽기 전용 조회 툴의 태도.** 레코드를 타입별로 답하고, 읽기만 하며(`readOnlyHint`), 조회 실패는 예외 대신 문자열로 돌려준다. 이 도구는 그 태도를 **네트워크 없이** 존 파일 자체에 옮겼다: 타입별 보고서·오류를 문장으로 돌려주는 읽기 전용 툴 24개, 실패해도 서버를 멈추지 않는다. 조회는 하지 않는다 — 파일만 읽는다. |

두 원본의 **코드를 복사하지 않았습니다.** 위의 두 태도(존을 쓰기 전에 확인할 것 · 읽기 전용 타입별 조회)만
가져와, 어느 쪽도 하지 않던 **176종 규칙 + 자동 수정(새 파일만) + MCP 24툴**을 새로 만들었습니다.
런타임 의존성은 `mcp` 하나이며, 네트워크를 쓰지 않고 아무것도 실행하지 않습니다.

## 무엇을 재는가 — 규칙 176종 (막음 82 · 주의 73 · 참고 19 · 확인 2)

점수는 `100 − 25×막음 − 8×주의`. **막음이나 확인(hold)이 하나라도 있으면 `보류`(exit 2)**, 주의만 있으면 `주의`(exit 1), 아니면 `통과`(exit 0)입니다.
막음은 **DNS 가 거부하거나 RFC 가 금지하거나 존이 스스로 모순되는 것**, 주의는 **정책·품질 위험**입니다.

| 영역 | 수 | 보는 것 | 예 |
|---|---|---|---|
| file (13) | 13 | 지시어 | `$ORIGIN` 절대 이름·`$TTL` 형식·바뀜 · `$INCLUDE`/`$GENERATE` 는 **확인(hold)** · 빈 파일 |
| syntax (14) | 14 | 문법 | 따옴표·괄호 · 타입/클래스 · RDATA 필드 수·숫자 범위 · TTL 토큰 · 소문자 타입 표기 |
| name (10) | 10 | 이름 | 라벨 63·전체 253옥텟 · 빈 라벨 · 이상한 문자 · `-` 가장자리 · 와일드카드 위치 · **origin 두 번 붙음** · 존 밖 owner |
| ttl (8) | 8 | TTL | $TTL 도 TTL 도 없음 · RRset 안 TTL 섞임 · 0 · 30초 미만/1주 초과 · 단위 표기 · 2^31-1 |
| soa (18) | 18 | SOA | 하나·apex·첫 레코드 · MNAME/RNAME · serial 날짜 모양 · refresh/retry/expire/minimum 관계(RFC 1912) |
| ns (6) | 6 | NS | apex NS · 하나뿐 · 루트·IP·CNAME 대상 · 주소 없는 대상 |
| deleg (5) | 5 | 위임·글루 | 위임 NS 하나 · **in-bailiwick 글루 없음** · 안 쓰이는 글루 · 가려진 데이터(occluded) · 중첩 cut |
| cname (13) | 13 | CNAME·DNAME | **apex CNAME** · 다른 타입과 공존 · 둘 이상 · 자기 참조 · 순환 · 4칸 넘는 사슬 · dangling · DNAME |
| addr (13) | 13 | A·AAAA | IPv4/IPv6 문법 · 앞자리 0 · family 불일치 · IPv4-mapped · 사설(1918·ULA)·루프백·링크로컬·CGNAT·0.0.0.0·멀티캐스트·브로드캐스트 · RFC 5952 정본 표기 |
| mx (5) | 5 | MX | null MX(0 .) 규칙 · 대상 CNAME·IP·주소 없음 |
| txt (20) | 20 | TXT·SPF·DMARC | 문자열 255옥텟 · SPF 중복·apex 밖·버전·all 없음·**+all**·조회 10회 초과·모르는 기구·ptr · MX 있는데 SPF/DMARC 없음 · DMARC 버전·p·pct·rua·CNAME |
| caa (8) | 8 | CAA | flags(0/128) · tag · 소문자 · 빈 값 · apex 밖 · iodef 스킴 · **critical+모르는 tag** · 따옴표 |
| srv (6) | 6 | SRV | owner `_service._proto.name` · proto · 대상 CNAME·주소 없음 · apex · 대상 `.` |
| ptr (4) | 4 | PTR | arpa 밖 owner · 대상 CNAME·없음 · apex |
| dnssec (31) | 31 | DS·DNSKEY·RRSIG·NSEC3PARAM | digest type/길이/hex/SHA-1 · alg 니모닉 포함 · DNSKEY ZONE bit·protocol·base64·RSA 1024비트 · RRSIG 시각·만료·inception·유효기간·labels·signer·original TTL·서명 base64 · NSEC3PARAM iterations·flags·salt |
| hygiene (2) | 2 | 중복·기타 | 겹치는 레코드 · 구조만 읽는 타입(HINFO·LOC·NAPTR·SVCB…)은 참고로 표시 |

**자동 수정 9종** — 사실을 지어내지 않고 기계적으로 정해지는 것만 새 파일에 씁니다:
소문자 owner / 타입·클래스 대문자 / TTL `1h` → 초 숫자 / IPv6 RFC 5952 정본 / DS digest 소문자 /
CAA tag 소문자 · 값 따옴표 / 정본 RDATA 로 같은 (owner·타입·RDATA) 중복 제거.
다시 읽어 (owner·타입·TTL·RDATA) 가 같음을 확인한 뒤 파일을 씁니다.
**문법이 깨진 레코드·TTL 이 없는 레코드가 있으면 다시 쓰지 않습니다.** 원본은 건드리지 않고 `--out` 이 이미 있으면 거부합니다.

## 실측 — 공개 존 파일 417개, 76,934 레코드 (2026-12-31, 원문은 저장소에 넣지 않음)

코퍼스(저장소마다 라이선스가 달라 저장소에 넣지 않습니다):
[IANA root zone](https://www.internic.net/domain/root.zone)(2026-12-31 받음, 2.2MB) ·
[CZ-NIC/knot](https://github.com/CZ-NIC/knot) 테스트 존 192개(GPL-3.0, 읽기만) ·
[NLnetLabs/nsd](https://github.com/NLnetLabs/nsd) `tpkg` 테스트 존 219개(BSD-3-Clause, 읽기만) ·
[rthalley/dnspython](https://github.com/rthalley/dnspython) `tests/example*` 5개(ISC).

| 코퍼스 | 파일 | 레코드 | 파싱 실패 | 막음 | 주의 | 참고 | 판정 | 속도 |
|---|---|---|---|---|---|---|---|---|
| **IANA root zone** | 1 | 24,893 | 0 | **0** | 13 | 7,831 | 주의 1 | 2.48초/파일 |
| knot 테스트 존 | 192 | 7,867 | 0 | 216 | 2,371 | 1,386 | 통과 9 · 주의 144 · 보류 39 | 3.9ms/파일 |
| nsd 테스트 존 | 219 | 43,284 | 0 | 185 | 2,598 | 7,839 | 주의 105 · 보류 114 | 13.6ms/파일 |
| dnspython 예제 | 5 | 890 | 0 | 57 | 205 | 224 | 보류 5 | 10.8ms/파일 |

- **루트 존은 막음 0** — 주의 13건은 전부 `ds-digest-sha1`(TLD 13곳이 아직 SHA-1 DS), 참고 7,831건은
  대부분 `addr-ipv6-noncanonical`(5,582 — 루트 글루가 `0:0:0:0` 꼴로 쓰인다) · `ds-digest-uppercase`(1,533) ·
  `deleg-glue-unused`(714 — NS 가 가리키지 않는 추가 글루).
- **knot 테스트 존 상위**: `deleg-glue-unused` 808 · `rrsig-validity-long` 684 · `ttl-too-low` 452 ·
  `addr-ipv6-noncanonical` 203 · `addr-private` 139 · `txt-string-too-long` 130 · `ns-apex-single` 109.
- **nsd 테스트 존 상위**: `file-origin-redefined` 2,638 · `name-uppercase` 2,584 · `deleg-glue-unused` 2,042 ·
  `rrsig-expired` 977(2014~2020년에 서명한 시험 존) · `ds-digest-uppercase` 216 · `hygiene-dup-record` 175.
- 이 테스트 존들은 **일부러 깨뜨린 것**(NS 없는 조각, 만료된 서명, 중복, TTL 0 …)을 많이 포함합니다 —
  보류 158개·주의 250개·통과 9개라는 분포가 그 성격을 그대로 보여 줍니다.
- 417개 전부 예외 없이 파싱·채점(충돌 0), 전체 약 6.3초.

## 독립 도구 대조 (`tools/crosscheck.py`, dnspython 2.9.2, 2026-12-31)

| 대조 | 결과 |
|---|---|
| **레코드** — 같은 파일을 우리 파서와 `dns.zone.from_text(origin=apex, check_origin=False)` 로 각각 읽어 (owner·타입·RDATA) 다중집합 비교 | dnspython 이 읽은 **391개** 파일 · 레코드 75,525개 중 **75,512개 일치 = 99.983%** · 파일 통째 일치 **368/391 = 94.12%** |
| **TTL** — 양쪽이 같은 레코드를 읽었을 때 TTL 비교 | **74,909/74,910 = 99.999%** — 1건은 파일 이름이 `ttl-mismatch.zone` 인 시험 존(같은 레코드를 TTL 다르게 두 번 쓴 의도적 위반) |
| **이름** — 우리가 막음하는 이름(label 63·전체 253·빈 라벨)을 `dns.name.from_text().to_wire()` 도 거부하나 | 서로 다른 owner **46,072개** 중 막음 3개 · dnspython 거부 3개 · **양쪽 일치 3/3** (우리만 0 · dnspython 만 0) |
| **타입표** | 우리 87개(위 9개 + dnspython 78개) vs dnspython 87개 — 우리만 있는 것: IANA 번호표에 있지만 dnspython 이 안 넣은 10개(ATMA·CLA·DOA·EID·IPN·NIMLOC·NSAP-PTR·RKEY·SINK·TALINK) · dnspython 만 있는 것: 메타 타입 10개(TYPE0·NONE·TKEY·TSIG·IXFR·AXFR·MAILB·MAILA·ANY) — 존 데이터 타입이 아니다 |

**dnspython 이 못 읽은 26개**(우리는 읽음): `unknown rdatatype` 7(knot 의 새 타입 `DELEG`·`DELEGPARAM`·`ALIAS`)
· `SyntaxError` 16(따옴표·라벨 63자 초과·hex 오류·SVCB 시험 벡터 등) · `non-origin SOA` 1 · `CNAMEAndOtherData` 2.
이 중 **18개는 우리가 막음(block)** 으로 잡고, 8개는 우리 규칙이 warn 까지만 판정한다(SVCB 시험 벡터·WKS·obsolete 타입·IPSECKEY 문법).

**파일 통째 일치가 아닌 23개**의 이유(전부 기록):
- **중복 레코드** — dnspython 은 같은 레코드를 합치고 우리는 그대로 둔다(`hygiene-dup-record` 로 지적). 예: `unmodified IN A 8.8.8.6` 두 줄, `futurama.com. NS ns1.futurama.org.` 두 줄, `duplicates.zone`(12줄).
- **CNAME/DNAME 여럿** — dnspython 의 존 모델은 같은 이름에 CNAME 하나만 남기고 합친다(우리는 둘 다 두고 `cname-multiple` 로 막음).
- **존 밖 레코드** — dnspython 은 버리고(`out-of-zone.zone`), 우리는 두고 `name-out-of-zone` 으로 막음.
- **RFC 3597 `\#` 제네릭 RDATA** — dnspython 은 풀어서 읽고(`unknown3 A \# 4 7f000002` → 127.0.0.2), 우리는 계산하지 않고 `syntax-rdata-arity` 로 막음(한계 절).

## 예제 before → after (`examples/before` → `examples/after`)

**before**: `example.com.` 57레코드(13타입) → **0/100 보류** (막음 22 · 주의 38 · 참고 6 · 규칙 55종 · 지적 66건)

- SOA serial `2026133001`(13월) · refresh 3600 < retry 7200 · minimum 0 · RNAME `admin@example.com.`(골뱅이)
- apex NS 가 IP 를 가리킴 · `ns2` 가 CNAME · MX 대상이 CNAME·IP·주소 없음 · `www` 에 CNAME+A 공존 · `loop1↔loop2` 순환 · `dangling2` 대상 `.`
- `256.1.1.1` · `010.1.1.1`(앞자리 0) · `10.0.0.5`/`192.168.1.10`/`fd00::1`(사설) · `fe80::1` · `::1` · `2001:0DB8:0000:…:0001`
- SPF 3개(중복) · `+all` · `foo:bar` · DMARC `p=bogus` · `pct=150` · `rua=` mailto 아님 · DMARC 2개 · CAA flags 3 · `isue` · 128+unknown · iodef 이메일 · 따옴표 없음
- DS digest 8자(기대 40) · SHA-1 · DNSKEY flags 0 · base64 아님 · RRSIG 만료(2020)·365일 · SRV 대상 CNAME · PTR owner arpa 밖 · `www.example.com` 뒤 점 빠짐 · 중복 3쌍

**after** → **100/100 통과** (막음 0 · 주의 0 · 참고 0 · 레코드 14)
비교: **해결 55종(지적 66건) · 새로 생김 0**.

**자동 수정(fix)** 은 before 에 7건을 적용합니다 → 레코드 57→54(중복 3 제거), 막음 22→22, 주의 38→34, 참고 6→2,
해결 5종(지적 7건). 막음은 **사람 몫으로 남습니다** — 값을 지어내지 않습니다.

자세한 목록은 [`examples/README.md`](examples/README.md).

## 한계 (판정하지 않는 것)

- **DNS 조회 없음(네트워크 없음).** 존이 실제로 위임됐는지·응답하는지는 모릅니다. 레코드를 상위·하위 존이나
  위임자(registrar)와 대조하지 않습니다 — 파일 하나만 봅니다.
- **서명 검증 없음.** RRSIG 의 시각·labels·signer 모양만 보고, 실제 암호 계산으로 서명을 검증하지 않습니다.
  DNSKEY↔DS key tag 일치·NSEC 체인 완결성도 보지 않습니다.
- **`$INCLUDE`·`$GENERATE` 는 펼치지 않습니다** — 통과가 아니라 `확인(hold)`(exit 2)으로 남깁니다.
- **RFC 3597 `\#` 제네릭 RDATA** 는 계산하지 않습니다(문법 수준도 읽지 않고 막음).
- 구조만 읽고 규칙으로 판정하지 않는 타입: HINFO·LOC·NAPTR·SVCB·HTTPS·URI 등(`hygiene-unchecked-type` 참고로 표시).
  SVCB 의 alpn/port/ipv4hint 같은 서비스 파라미터는 검증하지 않습니다.
- SPF 는 정적 평가만 합니다 — include 안으로 들어가 계산하지 않고, lookup 카운트는 기구 개수(1개=1회)로 셉니다
  (RFC 7208 의 void lookup·nested include 해석 없음). DKIM 은 레코드 이름을 선택자에서 알 수 없어 보지 않습니다.
- TTL·레코드 **값을 지어내지 않습니다.** `fix` 는 문법이 깨졌거나 TTL 이 없는 존을 다시 쓰지 않습니다.
- 형식이 깨진 이름의 라벨 문자 정책(`name-label-illegal-char`)은 RFC 1123 호스트 이름 기준의 주의입니다
  (DNS 자체는 RFC 2181 대로 어떤 옥텟도 허용).
- 존의 apex 는 `--origin` 인자 → SOA owner → 첫 `$ORIGIN` 순으로 정합니다. SOA owner 가 곧 apex 이므로
  origin 인자 없이 `$ORIGIN` 만으로는 `soa-not-apex` 를 알 수 없습니다(`--origin` 을 주면 판정합니다).

## 설치·사용

```bash
cd day-45-zone-guard
pip install -e ".[dev]"          # mcp, pytest (+ 대조용 선택: dnspython)
zone-guard catalog                 # 규칙 176종
zone-guard check examples/before/example.com.zone    # 0/100 · 보류 (exit 2)
zone-guard check examples/after/example.com.zone     # 100/100 · 통과 (exit 0)
zone-guard check examples/before/example.com.zone --areas --grouped
zone-guard check examples/before/example.com.zone --json
zone-guard file examples/before/example.com.zone     # origin·apex·지시어·타입 분포
zone-guard records examples/before/example.com.zone --type A
zone-guard mail examples/before/example.com.zone     # MX·SPF·DMARC 영역
zone-guard dnssec examples/before/example.com.zone   # DS·DNSKEY·RRSIG
zone-guard delegation examples/before/example.com.zone
zone-guard ttl examples/before/example.com.zone
zone-guard name WWW --origin example.com.
zone-guard ttlvalue 1h30m
zone-guard fix examples/before/example.com.zone --out /tmp/zone-fixed/example.com.zone
zone-guard compare examples/before/example.com.zone examples/after/example.com.zone
zone-guard diff examples/before/example.com.zone examples/after/example.com.zone
```

MCP 클라이언트 설정:

```json
{"mcpServers": {"zone-guard": {
  "command": "python", "args": ["-m", "zone_guard.server"],
  "env": {"ZONE_GUARD_DIR": "/path/to/zones"}}}}
```

### MCP 서버 (24 툴)

불러오기 — `reset` · `load_zone` · `load_text`
보기 — `stats` · `records_report` · `mail_report` · `dnssec_report` · `delegation_report` · `ttl_report` · `name_report`
채점 — `audit` · `release_gate` · `findings` · `audit_file` · `compare_audits` · `compare_zones` · `plan_fixes` · `write_fixed` · `diff_zones`
한 조각 — `check_name` · `check_ttl`
카탈로그 — `rule_catalog` · `explain_rule` · `overview`

`ZONE_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 밖으로 나가지 않습니다. 네트워크 없음 · 실행 없음 · 원본 불변.

## 테스트

```bash
python -m pytest                  # 338 passed
```

구성: 규칙 배터리 179(규칙 176종 1:1 트리거 + 케이스 1:1 확인 + 기본 존 깨끗함) · lexer 16 · names 19 ·
rdata 19 · zone 파서 19 · lint 케이스 30 · audit 9 · fix 9 · diff 2 · cli 12 · examples 5 · server 10(in-memory + **stdio 서브프로세스**) · tools 9.
`git archive` 로 뽑은 클린 트리에서도 같은 결과입니다.

## 파일 구조

```
day-45-zone-guard/
├── zone_guard/
│   ├── rule_defs.py      규칙 176종 (16영역 · 막음 82·주의 73·참고 19·확인 2)
│   ├── finding.py        Finding
│   ├── lexer.py          마스터 파일 렉서 (주석·따옴표·괄호·이스케이프·줄 번호)
│   ├── names.py          도메인 이름 (라벨·123 옥텟·이스케이프·절대/상대·wildcard)
│   ├── rdata.py          타입별 RDATA 파서 (SOA·NS·A·AAAA·CNAME·MX·TXT·SRV·CAA·DS·DNSKEY·RRSIG·NSEC·NSEC3·ZONEMD·TLSA·SSHFP…)
│   ├── types_data.py     IANA RDATA Type 번호표 87종 (생성 데이터)
│   ├── zone.py           존 모델·마스터 파일 파서 ($ORIGIN·$TTL·owner/TTL 상속·2-pass origin)
│   ├── lint.py           규칙 엔진 (176종)
│   ├── audit.py          점수·판정·통계·전후 비교
│   ├── fix.py            자동 수정 (새 파일만 · 왕복 확인)
│   ├── diff.py           두 존의 레코드 차이
│   ├── report.py · cli.py · server.py
├── tests/                14 파일 · 338 테스트
├── tools/                corpus_probe.py · crosscheck.py
├── examples/             before/ · after/ · README.md
├── work/                 corpus-report.json · crosscheck.json (실측 결과)
├── reels/                build_reels.py · build_audio.py · verify.py
├── reels-day45.mp4 · reels-day45-poster.png · instagram-caption.md
└── README.md · pyproject.toml
```

## 데이터 출처

- [sickn33/agentic-awesome-skills `skills/dns-management`](https://github.com/sickn33/agentic-awesome-skills/blob/main/skills/dns-management/SKILL.md) — MIT (원저 BagelHole/DevOps-Security-Agent-Skills). apex CNAME·TTL 전략·위임 확인·DNSSEC 검증·메일 레코드 지침의 근거.
- [GitHub30/dns-mcp-server](https://github.com/GitHub30/dns-mcp-server) — MIT. 타입별 읽기 전용 조회·문자열 오류 태도.
- [IANA DNS Parameters (RDATA Type)](https://www.iana.org/assignments/dns-parameters/) — 타입 번호표를 `zone_guard/types_data.py` 에 표로 옮겼다(판정용 데이터).
- 실측 코퍼스는 각 저장소의 라이선스(루트 존 · GPL-3.0 · BSD-3-Clause · ISC)를 따르며 **저장소에 넣지 않았다**.
