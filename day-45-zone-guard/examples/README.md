# 예제 — before → after

두 파일 모두 같은 존(`example.com.`)입니다. `before` 는 일부러 깨뜨린 존 파일이고,
`after` 는 바르게 고친 존 파일입니다.

| 파일 | 레코드 | 점수 · 판정 | 막음 | 주의 | 참고 | 걸린 규칙 |
|---|---|---|---|---|---|---|
| `before/example.com.zone` | 57 | **0/100 · 보류** | 22 | 38 | 6 | 55종 · 지적 66건 |
| `after/example.com.zone` | 14 | **100/100 · 통과** | 0 | 0 | 0 | 0 |

```
cd day-45-zone-guard
python -m zone_guard.cli check examples/before/example.com.zone --areas   # exit 2
python -m zone_guard.cli check examples/after/example.com.zone            # exit 0
python -m zone_guard.cli compare examples/before/example.com.zone examples/after/example.com.zone
#   → 해결 55종(지적 66건) · 새로 생김 0종
python -m zone_guard.cli fix examples/before/example.com.zone --out /tmp/zone-fixed/example.com.zone
#   → 자동 수정 7건 · 레코드 57 → 54 · 막음 22 → 22 · 주의 38 → 34 · 참고 6 → 2
#   → 해결 5종(지적 7건): ttl-unit-format · addr-ipv6-noncanonical · caa-value-unquoted ·
#                          ds-digest-uppercase · hygiene-dup-record(3)
```

## before 에 심어 둔 것 (영역별)

- **이름**: `www.example.com` 뒤 점 빠짐(origin 두 번) · `café`(비ASCII) · `bad--` · `under_score` · `a*b` · `x.*`
- **TTL**: RRset 안 TTL 섞임(`mail` A 30/3600) · TTL 0 · TTL 5 · `1h` 단위 표기 · 중복 레코드 3쌍
- **SOA**: serial `2026133001`(13월) · refresh 3600 < retry 7200 · minimum 0 · RNAME `admin@example.com.`(골뱅이)
- **NS**: NS 대상이 IP(`203.0.113.1`) · NS 대상이 CNAME(`ns2`) · NS 대상 주소 없음 · apex NS 중복
- **위임**: `sub` 위임 NS 1개(`deleg-ns-single`) · cut 위 TXT 가려짐(`sub` TXT → `deleg-occluded-data`) · 글루는 있음(`ns.sub` A)
- **CNAME·DNAME**: `www` 에 CNAME+A 공존 · `loop1↔loop2` 순환 · `dangling2` 대상 `.` · `dangling` 대상 없음(dangling) · `www2` 사슬
- **주소**: `256.1.1.1` · `010.1.1.1`(앞자리 0) · `10.0.0.5`/`192.168.1.10`/`fd00::1`(사설) · `fe80::1`(링크 로컬) · `::1`(루프백) · IPv6 비정본 표기
- **MX**: 대상이 CNAME · 대상이 IP · 대상에 A 없음 · 중복 MX
- **TXT·메일**: SPF 3개(중복) · `+all` · 모르는 기구 `foo:bar` · DMARC `p=bogus` · `pct=150` · `rua=` 에 `mailto:` 없음 · DMARC 2개
- **CAA**: flags 3 · 모르는 tag `isue` · critical(128)+모르는 tag · `iodef` 값이 이메일 그대로 · 따옴표 없음
- **SRV·PTR**: `_https._tcp` 가 CNAME 을 가리킴 · `_wrong`(owner 꼴 아님) · PTR owner 가 arpa 밖
- **DNSSEC**: DS digest 길이 8(기대 40) · SHA-1 · DNSKEY flags 0(ZONE bit 없음) · DNSKEY base64 아님 · RRSIG 만료(2020)·유효기간 365일·inception < expiration 아님

## after 가 100/100 인 이유

`after` 는 같은 이야기를 처음부터 바르게 쓴 존입니다 — SOA 시계(7200/900/1209600/600, serial
`2026123001`) · apex NS 2개(둘 다 주소 있음) · MX `mail.example.com.` + 주소 · SPF `v=spf1 mx -all` ·
DMARC `p=reject; rua=mailto:…` · CAA `0 issue "letsencrypt.org"` · `www` CNAME → apex ·
`_sip._tcp` SRV → `api.example.com.`(A·AAAA 있음). 막음·주의·참고가 하나도 없습니다.

## fix 는 무엇을 하고 무엇을 안 하나

`fix` 는 뜻이 그대로인 것만 새 파일에 씁니다(원본 불변): 소문자 이름 · 대문자 타입/클래스 ·
TTL 초 숫자 · 절대 이름(끝 점) · RFC 5952 IPv6 · 소문자 hex digest · 소문자 CAA tag · 따옴표 CAA 값 ·
정본 RDATA 로 같은 (owner·타입·RDATA) 중복 제거. 다시 읽어 (owner·타입·TTL·RDATA) 가 같음을 확인한 뒤
파일을 씁니다. 문법이 깨진 레코드·TTL 이 없는 레코드가 있으면 다시 쓰지 않습니다 — **값을 지어내지 않습니다.**
`before` 에서는 고칠 수 있는 7건(중복 3 포함)만 고쳐 막음 22건은 사람 몫으로 남습니다.
