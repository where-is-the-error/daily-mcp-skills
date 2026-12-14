# send-guard

**레코드가 있다고 메일이 도착하지 않는다.** 보내기 전에 `SPF·DMARC·DKIM·MX` 와 메일 한 통의
모양을 읽어, **이 메일이 받는 쪽에서 인증되는지 · 실패하면 버려지는지 · 이 도메인을 사칭할 수
있는지**를 레코드와 증거로 재는 MCP 서버입니다.

```
$ send-guard check examples/before
점수 0/100 · 판정 보류 (막음 7 · 주의 13 · 참고 6) · 메일 2통
도메인 mochidental.kr · 셀렉터 default · 레코드 10개 · 저장 시각 2026-12-14T03:00:00Z

도메인 —
■ [dmarc-p-none] mochidental.kr: `p=none` — 실패해도 그대로 전달된다
    증거 v=DMARC1; p=none; rua=mailto:dmarc@mochidental.kr
■ [spf-multiple] mochidental.kr: v=spf1 레코드가 2개다 — 받는 쪽은 PermError
■ [spf-include-missing] mochidental.kr: include:mail.mochidental.kr 에 SPF 레코드가 없다 — PermError
■ [mx-cname] mochidental.kr: MX mail.mochidental.kr 가 CNAME(ghs.googlehosted.com) 을 가리킨다 — RFC 2181 금지
■ [msg-link-mismatch] [모치치과] ★예약 확정★ …: 글자는 `mochidental.kr` 인데 주소는 `mochidental.co.kr` 로 간다
▲ [spf-all-softfail] mochidental.kr: `~all` — 틀린 서버도 버려지지 않는다
▲ [dkim-key-1024] mochidental.kr: [default] RSA 1024비트
```

```
$ send-guard check examples/after
점수 100/100 · 판정 통과 (막음 0 · 주의 0 · 참고 3) · 메일 2통
```

## 원본 2개

| 원본 | 라이선스 | 별 · 최근 푸시 (확인 2026-12-14) | 가져온 설계 |
|---|---|---|---|
| [Wh1isper/mcp-email-server](https://github.com/Wh1isper/mcp-email-server) — IMAP/SMTP 메일 MCP | **BSD-3-Clause** | ★434 · 2026-12-13 | **보내기 전에 멈추는 자리와, 계정별 수신/발신 능력을 나눈다.** 이 도구는 그 '보내기 전'을 메일이 아니라 **레코드** 쪽으로 옮겼다: 계정 대신 도메인(`open_bundle`), 초안 대신 검사(`release_gate`), 수신자 허용 목록 대신 보낼 주소 검사(`address_report`). 발송 도구는 두지 않았다. |
| [w0h1v/mcp-dnstwist](https://github.com/w0h1v/mcp-dnstwist) — dnstwist 를 감싼 MCP | **MIT** | ★52 · 2026-12-10 | **도메인의 변형을 만들어 '등록됐는지'만 본다.** dnstwist 의 변형 알고리즘(빼기·바꾸기·동형문자·비트 뒤집기·TLD)을 직접 구현하고, 각 변형에 **MX 가 있는데 DMARC 가 없으면 사칭 가능**이라는 판정을 더했다(`lookalike_report`). 원본의 `mxcheck`(메일을 가로챌 수 있는가)를 인증 쪽으로 옮긴 셈이다. |

두 원본의 **코드를 복사하지 않았습니다.** 위의 두 태도(보내기 전 게이트 · 변형 도메인 열거)만
가져와, 어느 쪽도 하지 않던 **메일 도달 가능성 검사**를 새로 만들었습니다. 원본 둘은 메일을
보내거나 변형을 스캔하지만, 이 도구는 **아무것도 보내지 않고 레코드만 읽습니다.**

## 무엇을 보나 — 여덟 영역, 규칙 88종

| 영역 | 보는 것 | 예 |
|---|---|---|
| SPF (17) | 문법·조회 예산·IP 판정 | `include` 11개면 PermError · `~all` 은 softfail · `redirect=` 뒤 `all` 은 무시 |
| DMARC (14) | 정책·보고·상속 | `p=none` 은 아무것도 안 막음 · `pct=20` 은 80% 무적용 · 외부 `rua` 는 `_report._dmarc` 허락 필요 |
| DKIM (11) | 셀렉터·키 상태·서명 헤더 | `p=` 가 비면 폐기 · 1024비트 · `t=y` 테스트 플래그 · `h=` 에 from 이 없으면 재전송 가능 |
| MX (8) | 받을 수 있는가 | null MX(`0 .`) · MX→CNAME 금지 · 주소 없는 MX · 백업 없음 |
| 메일 (23) | 헤더·MIME·링크·첨부 | HTML 만 있는 본문 · 보이는 글자와 링크 도메인 불일치 · 원클릭 수신거부 없음 · `invoice.pdf.exe` |
| 주소 (6) | 보내기 전에 알 수 있는 것 | 일회용 도메인 · `gmial.com` 오타 · `info@` 역할 주소 |
| 변형 도메인 (4) | 사칭 표면 | 등록된 변형 · DMARC 없이 메일을 받는 변형 |
| 정렬 (5) | 세 도메인이 같은 곳인가 | 반송 도메인 ≠ From · 서명 도메인 ≠ From · 무료 메일 From |

점수는 **막음 10 · 주의 3 · 참고 0** 만큼 빼고, 막음이 하나라도 있으면 `보류`(exit 2)입니다.

## 다섯 가지 오해

1. **"SPF 한 줄 걸면 끝"** — `v=spf1 include:_spf.google.com ~all` 은 맞는 서버만 통과시키지만,
   틀린 서버도 **softfail** 로 두어 스팸함까지 갑니다. 사칭을 막으려면 `-all` 이고, 그 전에
   include 조회가 **10번**을 넘으면 레코드 전체가 **PermError** 로 아무 일도 하지 않습니다.
2. **"DMARC 레코드가 있으니 보호된다"** — `p=none` 은 보고만 합니다. `pct=20` 은 20%만 적용합니다.
   `rua` 를 다른 도메인으로 보내면서 `_report._dmarc.<내 도메인>` TXT 를 안 만들면 **보고가
   버려집니다.** (RFC 9989 는 `pct` 자체를 없앴습니다 — 최신 수신자는 무시합니다.)
3. **"DKIM TXT 만 있으면 서명된다"** — `p=` 가 비면 폐기된 키이고, `t=y` 는 수신자가 실패를
   무시해도 된다는 표시입니다. 서명 `h=` 에 `from` 이 없으면 From 만 바꿔 끼우는 재전송이 됩니다.
4. **"From 도메인만 인증하면 된다"** — DMARC 는 **반송(MAIL FROM)** 과 **서명(d=)** 을 From 과
   비교합니다. ESP 반송 주소가 다른 조직이면 SPF 가 통과해도 DMARC 는 실패합니다.
5. **"메일 내용은 상관없다"** — 2024년부터 Gmail·Yahoo 는 대량 발송자에게 **원클릭
   수신거부**(`List-Unsubscribe` https + `List-Unsubscribe-Post`)를 요구합니다. 없으면 스팸함
   이동·거부가 늘고 신고율이 도메인 평판을 깎습니다.

## 설치

```bash
cd day-28-send-guard
pip install -e ".[dev]"          # mcp, pytest
send-guard rules                 # 규칙 88종
send-guard check examples/before # 0/100 · 보류 (exit 2)
send-guard check examples/after  # 100/100 · 통과 (exit 0)
```

MCP 클라이언트 설정:

```json
{"mcpServers": {"send-guard": {
  "command": "python", "args": ["-m", "send_guard.server"],
  "env": {"SEND_GUARD_DIR": "/path/to/workspace"}}}}
```

## 쓰는 법

```bash
send-guard check examples/before               # 점수·판정·걸린 것 (보류 → exit 2)
send-guard check examples/after --json         # 기계가 읽는 형태 (통과 → exit 0)
send-guard domains examples/after              # SPF·DMARC·DKIM·MX + include 사슬
send-guard message examples/before/emails/reminder.eml
send-guard spf examples/before --records examples/before/domain.json --ip 203.0.113.5
send-guard spf naver.com --live                # 실제 DNS(DoH)
send-guard compare examples/before examples/after
```

```
$ send-guard spf examples/before --records examples/before/domain.json
# include 사슬
include:_spf.google.com (0회)
include:mail.mochidental.kr (SPF 없음)
# SPF mochidental.kr — 조회 2/10 · void 0/2 · IP 항 0개
■ [spf-multiple] …
■ [spf-include-missing] include:mail.mochidental.kr 에 SPF 레코드가 없다 — PermError
```

```
$ send-guard lookalike naver.com --live
변형 40개를 만들었고, 등록된 것 21개 · DMARC 로 막지 못하는 것 8개
· [look-registered] naver.com: 2naver.com 가 등록되어 있다 (addition)
```

### 열여덟 툴

`open_bundle` · `release_gate` · `list_messages` · `spf_report` · `dmarc_report` ·
`dkim_report` · `mx_report` · `message_report` · `alignment_report` · `address_report` ·
`lookalike_report` · `find_problems` · `compare_bundles` · `check_address` · `record_lookup` ·
`rule_catalog` · `explain_rule` · `overview`

## 예제 — 전 → 후

`examples/before` 는 작은 치과가 흔히 하는 실수 일곱 가지를 모은 것입니다.

| | before | after |
|---|---|---|
| SPF | `include:mail.<도메인>`(SPF 없음) + `~all`, 레코드 2개 | `include:_spf.<도메인> -all`, 레코드 1개 |
| DMARC | `p=none` | `p=reject; sp=reject; adkim=s` |
| DKIM | `default` 1024비트, `t=y` | `google` 2048비트 |
| MX | MX→CNAME, 하나뿐 | Google Workspace 2개 |
| 메일 | HTML 만 · `mochidental.kr` 글자에 `mochidental.co.kr` 링크 · Message-ID 없음 | text/plain + HTML · 같은 도메인 https 링크 · 원클릭 수신거부 |
| 주소 | `minsu.kim@gmial.com`, `info@` | 개인 주소 |
| 변형 | `mochidental.com` 이 DMARC 없이 메일 수신 | 변형 도메인도 `p=reject` |

```
$ send-guard compare examples/before examples/after
전  0/100 · 보류 (막음 7 · 주의 13)
후  100/100 · 통과 (막음 0 · 주의 0)
해결 23건 · 남음 2건(등록된 변형 도메인 — 사실은 그대로) · 새로 생김 0건
```

### 스크립트

```bash
python tools/measure.py --fetch     # 공개 도메인 62개 레코드를 실제 DNS 로 수집(tools/corpus)
python tools/measure.py             # 저장된 코퍼스로 대조 재현(네트워크 없음)
python tools/measure.py --messages 120 --lookalike-live
```

## 실측 (2026-12-14)

**공개 도메인 62개 · DoH 656회 조회** (Google 2024 대량 발송자 규칙의 대상이 되는 큰 서비스들 +
국내 서비스). `tools/corpus/domains-2026-12-14.json` 에 레코드를 그대로 저장해 두어 오프라인으로
같은 계산을 다시 할 수 있습니다.

| 대조 | 결과 |
|---|---|
| 내 DoH 파서 vs **dnspython** (`dns.query.https`) — 같은 이름·타입 30개 RRset | **30/30 일치, 차이 0** |
| 내 SPF 판정 vs **pyspf** (같은 IP `198.51.100.9`) | **57/57 일치** |
| "레코드가 성립하는가"(한도 초과·include 없음·문법·중복) vs pyspf PermError | **52/52 일치** · 매크로(`%{…}`) 10개는 비교 불가(내 도구는 매크로를 펴지 않는다) |
| 내 DMARC 해석 vs **checkdmarc** — 레코드 유무 62개 · 정책 `p` 60개 | **62/62 · 60/60 일치** |

**실제 메일 120통** (Apache SpamAssassin 공개 코퍼스 `20030228_easy_ham`) — 제목·보낸이·본문
파트·첨부 수 네 항목을 **mail-parser** 와 비교해 **각 120/120 일치**. 이 코퍼스에 내 규칙을 돌린
결과: 막음 3건(모두 `List-Unsubscribe` 없는 메일 목록 — 지금 기준으로는 실제 문제), 주의 71건
(대부분 2003년 메일이라 원클릭 수신거부 규정 이전). **파싱 오류로 생긴 막음은 0건**입니다.

**변형 도메인 40개씩 실제 DNS 로 확인**:

| 도메인 | 만든 변형 | 등록됨 | DMARC 로 못 막음 |
|---|---|---|---|
| `naver.com` | 40 | 21 | **8** |
| `github.com` | 40 | 18 | 2 |

`naver.com` 의 변형 21개가 등록되어 있고 그중 8개는 MX 가 있으면서 DMARC 가 없거나 `p=none`
입니다 — 그 도메인에서 `naver.com` 이름으로 메일을 보낼 수 있다는 뜻입니다.

## 안전

- **아무것도 보내지 않는다.** SMTP 연결·발송 도구가 없다.
- **아무 레코드도 바꾸지 않는다.** DNS 는 읽기만 하고(DoH 443), 존 편집 도구가 없다.
- **메일 파일은 읽기만 한다.** 첨부를 실행하지 않고, HTML 을 렌더하지 않는다.
- `SEND_GUARD_DIR` 를 주면 경로가 그 밖으로 나가지 않는다.

## 한계 (도구가 스스로 말하는 것)

- **DKIM 서명을 검증하지 않는다** — 공개키의 상태(폐기·비트·테스트 플래그)와 서명 헤더만 본다.
  본문 정규화(canonicalization)와 실제 검증은 받는 쪽 일이다.
- **받는 쪽 평판·콘텐츠 필터 점수는 모른다.** "도착한다"를 보장하지 않고, "인증이 서는지"를 본다.
- **SMTP 로 메일함 존재를 확인하지 않는다** — 주소 문법·일회용/오타 목록만 본다.
- **매크로(`%{i}` 등)를 펴지 않는다** — 매크로가 든 레코드는 '펴지 못한다'고 말하고 넘어간다.
- **조직 도메인은 접미사 목록 근사**다(`co.kr` 등 40개) — Public Suffix List 전체가 아니다.
- **ptr 메커니즘은 세기만 하고 역방향 조회를 하지 않는다.**
- 변형 도메인은 **만든 목록 안에서만** 판정한다 — 모든 변형을 만들 수는 없다.

## 구조

```
send_guard/
  dns.py        DoH(JSON) 리졸버 + 저장된 레코드 리졸버, CNAME 추적
  spf.py        문법·조회 예산(10/2)·IP 판정
  dmarc.py      정책·보고 주소·하위 도메인 상속·정렬
  dkim.py       셀렉터·공개키(DER 로 비트 수)·서명 헤더
  mx.py         null MX·CNAME·주소 없는 호스트·백업
  message.py    헤더·MIME·링크·첨부·대량 발송 요건
  address.py    문법·역할·일회용·오타
  lookalike.py  변형 생성·등록·DMARC 확인
  alignment.py  From · 반송 · 서명 d= 정렬
  bundle.py     domain.json + emails 묶음 검사, 전/후 비교
  report.py     사람이 읽는 순서, JSON
  cli.py        명령줄(종료 코드 0/1/2)
  server.py     MCP 서버(툴 18)
tools/measure.py         실측·대조 스크립트
tools/corpus/            실측한 레코드(2026-12-14)
examples/before, after   같은 도메인의 고치기 전/후
```

## 라이선스

이 코드는 **MIT**. 원본 2개는 각각 BSD-3-Clause(`mcp-email-server`), MIT(`mcp-dnstwist`)이며
코드를 복사하지 않고 설계만 가져왔습니다. 실측에 쓴 `Apache SpamAssassin` 공개 코퍼스는 연구용
공개 데이터이고, 저장소에 포함하지 않습니다(스크립트가 내려받습니다).
