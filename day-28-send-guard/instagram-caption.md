메일 안 오면 스팸함부터 봅니다.
원인은 대개 레코드에 있습니다.

SPF 한 줄, DMARC 한 줄 걸었다고 끝이 아닙니다.

· `v=spf1 include:_spf.google.com ~all` — 맞는 서버는 통과, 틀린 서버도 "아마 아닐 것(~)"으로 스팸함까지 갑니다. 막으려면 `-all`.
· include·a·mx·exists 조회 합이 10번을 넘으면 받는 쪽은 PermError로 정합니다. 레코드가 아무리 좋아도 SPF가 없는 것과 같아집니다.
· `v=spf1`로 시작하는 TXT가 두 개면 둘 다 무시됩니다. 검증용 TXT와 SPF는 따로 두는 게 맞고, SPF끼리 두 개면 PermError입니다.
· DMARC `p=none`은 보고만 합니다. `pct=20`은 20%만 적용합니다. RFC 9989는 pct 태그 자체를 없앴습니다.
· `rua`를 다른 도메인으로 보내면서 `_report._dmarc.<내 도메인>` TXT를 안 만들면 보고가 버려집니다.
· DKIM `p=`가 비면 폐기된 키, `t=y`는 테스트 표시입니다. 서명 `h=`에 from이 없으면 From만 바꿔 끼우는 재전송이 됩니다.
· 2024년부터 Gmail·Yahoo는 대량 발송자에게 원클릭 수신거부를 요구합니다. `List-Unsubscribe`(https) + `List-Unsubscribe-Post: One-Click`.

메일 한 통은 세 도메인으로 인증됩니다
· From — 사람이 보는 발신자 (booking@mochidental.kr)
· 반송(MAIL FROM) — SPF가 보는 곳 (bounce@send.mochidental.kr)
· 서명(DKIM d=) — DKIM이 보는 곳 (d=mochidental.kr)
DMARC는 셋이 같은 조직인지 보고, 실패했을 때 버릴지(p)를 정합니다. 반송 도메인이 다른 조직이면 SPF가 통과해도 DMARC는 실패합니다.

공개 도메인 62개, DoH 656회 조회로 맞대 봤습니다
· 내 DoH 파서 vs dnspython — 같은 이름·타입 30개 RRset, 30/30 일치
· 내 SPF 판정 vs pyspf — 같은 IP 57/57 일치
· "레코드가 성립하는가"(한도·include·문법·중복) vs pyspf PermError — 52/52 일치. 매크로(%{i}) 10개는 내가 못 펴서 비교 제외, 그렇다고 말합니다.
· 내 DMARC 해석 vs checkdmarc — 레코드 유무 62/62, 정책 p 60/60 일치

실제 메일 120통(공개 ham 코퍼스)으로 파싱을 맞대 봤습니다
· 제목·보낸이·본문 파트·첨부 수 네 항목 모두 120/120 mail-parser와 일치
· 내 규칙을 돌리면 막음 3건 — 전부 List-Unsubscribe 없는 메일 목록. 지금 기준으로는 실제 문제입니다
· 파싱 오류 때문에 생긴 막음은 0건입니다

변형 도메인도 실제 DNS로 확인했습니다
naver.com 변형 40개를 만들면 21개가 등록되어 있고, 그중 8개는 MX가 있으면서 DMARC가 없거나 p=none입니다. 그 도메인에서 naver.com 이름으로 메일을 보낼 수 있다는 뜻입니다.
github.com은 40개 중 18개 등록, 2개가 그 상태였습니다.

예제 before → after
0/100 보류(막음 7 · 주의 13) → 100/100 통과(막음 0 · 주의 0)
include 두 개 + ~all → include 하나 -all, p=none → p=reject; sp=reject, 1024비트·t=y → 2048비트,
MX→CNAME 1개 → MX 2개, HTML만 + 링크 도메인 불일치 → text/plain + 같은 도메인 링크, mailto 수신거부만 → https + One-Click.

한계도 적어 뒀습니다
· DKIM 서명을 검증하지 않습니다. 공개키의 상태(폐기·비트·테스트 플래그)와 서명 헤더만 봅니다. 본문 정규화는 받는 쪽 일입니다.
· 받는 쪽 평판·콘텐츠 필터 점수는 모릅니다. "도착을 보장"하지 않고 "인증이 서는지"를 봅니다.
· SMTP로 메일함 존재를 확인하지 않습니다. 주소 문법·일회용/오타 목록만 봅니다.
· 매크로(%{i})는 펴지 않습니다. 못 편다고 말하고 넘어갑니다.
· 조직 도메인은 접미사 목록 근사(co.kr 등 40개)입니다.
· 아무것도 보내지 않고, 아무 레코드도 바꾸지 않습니다.

Day 28 · send-guard
규칙 88종(SPF 17 · DMARC 14 · DKIM 11 · MX 8 · 메일 23 · 주소 6 · 변형 4 · 정렬 5), MCP 툴 18개, 테스트 238개 통과.
코드와 실측은 GitHub에 있습니다.
github.com/where-is-the-error/daily-mcp-skills

#이메일인증 #SPF #DMARC #DKIM #메일발송 #스팸필터 #MCP #개발자 #백엔드개발 #사이드프로젝트
