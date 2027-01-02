# daily-mcp-skills

**1일 1스킬** — 하루에 공개된 MCP/에이전트 스킬 **2개**를 골라 섞어, **새 MCP 하나**를
만들어 올리는 시리즈입니다. 매일 코드·README·테스트·릴스 영상까지 같이 올라갑니다.

> Two public MCP servers, mashed into one new tool a day.
> Code, README, tests and a 9:16 reel for every entry.

## 시리즈 규칙

1. **원본 2개는 실제 공개 저장소**에서 고르고, 출처·라이선스·URL을 README에 적는다.
2. 원본 코드를 복사하지 않고 **설계만 가져와** 새로 구현한다(라이선스 표기 필수).
3. **테스트가 실제로 통과**해야 올린다 — 문서만 있는 항목은 올리지 않는다.
4. 매일 `day-NN-슬러그/` 폴더 하나 + 릴스 영상 + 인스타 캡션.

## 목록

| Day | 조합 | 결과물 | 툴 | 테스트 | 릴스 |
|---|---|---|---|---|---|
| 01 | [Filesystem MCP](https://github.com/modelcontextprotocol/servers/tree/main/src/filesystem) + [Git MCP](https://github.com/modelcontextprotocol/servers/tree/main/src/git) | [`repo-context`](day-01-repo-context/) — 읽기 전용, 토큰 예산 저장소 맥락 팩 | 29 → 4 | 40 passed | 21.6s |
| 02 | [Fetch MCP](https://github.com/modelcontextprotocol/servers/tree/main/src/fetch) + [Memory MCP](https://github.com/modelcontextprotocol/servers/tree/main/src/memory) | [`web-memo`](day-02-web-memo/) — 한 번 읽고 **바뀐 줄만**, 메모는 기억 그래프에 | 10 → 5 | 117 passed | 21.5s |
| 03 | [Time MCP](https://github.com/modelcontextprotocol/servers/tree/main/src/time) + [SQLite MCP](https://github.com/modelcontextprotocol/servers-archived/tree/main/src/sqlite) | [`deadline-clock`](day-03-deadline-clock/) — 마감을 **시각+시간대**로, 남은 시간·D-day·평일 | 9 → 6 | 198 passed | 21.5s |
| 04 | [chrome-devtools-mcp 의 `a11y-debugging` 스킬](https://github.com/ChromeDevTools/chrome-devtools-mcp/tree/main/skills/a11y-debugging) + [Playwright MCP](https://github.com/microsoft/playwright-mcp) | [`a11y-lens`](day-04-a11y-lens/) — 브라우저 없이 **접근성 트리**와 WCAG 위반, 고친 뒤 확인 | 63+72 → 7 | 308 passed | 21.5s |
| 05 | [Figma-Context-MCP](https://github.com/GLips/Figma-Context-MCP) + [Stitch `design-md` 스킬](https://github.com/google-labs-code/stitch-skills/tree/main/plugins/stitch-utilities/skills/design-md) | [`design-spec`](day-05-design-spec/) — 디자인 파일에서 **색·간격·글자**를 세고 DESIGN.md | 2+1 → 8 | 321 passed | 21.5s |
| 06 | [Terraform MCP](https://github.com/hashicorp/terraform-mcp-server) + [AWS IaC MCP](https://github.com/awslabs/mcp/tree/main/src/aws-iac-mcp-server) | [`plan-guard`](day-06-plan-guard/) — apply 전에 plan: **사라지는 것·열린 포트·되돌리기** | 2 → 9 | 242 passed | 21.5s |
| 07 | [DBHub](https://github.com/bytebase/dbhub) + [Postgres MCP Pro](https://github.com/crystaldba/postgres-mcp) | [`migrate-guard`](day-07-migrate-guard/) — 마이그레이션 실행 전: **락·재작성·되돌리기** | 5+9 → 9 | 322 passed | 21.5s |
| 08 | [Excel MCP Server](https://github.com/haris-musa/excel-mcp-server) + [MarkItDown](https://github.com/microsoft/markitdown) | [`sheet-guard`](day-08-sheet-guard/) — 표를 쓰기 전에: **인코딩·소계 행·앞자리 0·칸 밀림** | 9 | 324 passed | 21.5s |
| 09 | [Grafana MCP](https://github.com/grafana/mcp-grafana) + [ClickHouse MCP](https://github.com/ClickHouse/mcp-clickhouse) | [`log-triage`](day-09-log-triage/) — 로그를 넘기기 전에: **서명·폭주·첫 오류·스택·마스킹** | 134+4 → 11 | 304 passed | 21.5s |
| 10 | [codebase-memory-mcp](https://github.com/DeusData/codebase-memory-mcp) + [GitHub MCP Server](https://github.com/github/github-mcp-server) | [`test-radar`](day-10-test-radar/) — 바뀐 코드에 **닿는 테스트만**, 확신 없으면 전체 실행 | 17+96 → 10 | 308 passed | 21.5s |
| 11 | [ffmpeg-skill](https://github.com/kajisho5/ffmpeg-skill) + [humanizer](https://github.com/blader/humanizer) | [`publish-guard`](day-11-publish-guard/) — 올리기 전 **파일 규격·음량·safe zone·AI 글투**, 고쳐도 사실은 안 지움 | 42+26 → 10 | 389 passed | 21.5s |
| 12 | [mcp-server-chart](https://github.com/antvis/mcp-server-chart) + [dataviz-skills `roast-my-chart`](https://github.com/holtzy/dataviz-skills/tree/main/roast-my-chart) | [`chart-guard`](day-12-chart-guard/) — 차트를 올리기 전, **축이 만드는 화면 비율 vs 실제 값 비율**·규칙 41종·125자 alt | 27+1 → 10 | 432 passed | 21.5s |
| 13 | [openapi-mcp-server](https://github.com/janwilmake/openapi-mcp-server) + [openapi-mcp-generator](https://github.com/harsha-iiiv/openapi-mcp-generator) | [`tool-budget`](day-13-tool-budget/) — 스펙을 툴로 옮기기 전, **툴 개수·토큰·이름 충돌·계약**을 재고 예산 안의 노출 계획 | 2+CLI → 11 | 339 passed | 21.5s |
| 14 | [OSV MCP](https://github.com/StacklokLabs/osv-mcp) + [npm registry MCP](https://github.com/YawLabs/npmjs-mcp) | [`dep-guard`](day-14-dep-guard/) — 설치 전에 **라이선스·취약점·설치 훅·이름 거리**, 모르면 '모른다'고 말한다 · 다음 안전 버전 | 3+64 → 11 | 430 passed | 21.5s |
| 15 | [subtitle-mcp](https://github.com/0xmortuex/subtitle-mcp) + [Miragea 세로 자막 스킬](https://github.com/yanghhu/miragea-voiceover-skills/tree/main/skills/koubo-ai-voiceover) | [`subtitle-guard`](day-15-subtitle-guard/) — 올리기 전에 자막이 **읽히는지**: 읽기 속도·줄·겹침·장면 경계, 기준 3가지(영화·세로·쇼츠), 시간과 줄만 고친다 | 10+1 → 11 | 309 passed | 21.5s |
| 16 | [I-CAN-hack/pdf-mcp](https://github.com/I-CAN-hack/pdf-mcp) + [nutrient-pdf-mcp-server](https://github.com/PSPDFKit/nutrient-pdf-mcp-server) | [`pdf-guard`](day-16-pdf-guard/) — 보내기 전에 PDF가 **무엇을 같이 보내는지**: 가린 척한 글자·흰 글자·첨부·꺼 둔 레이어, 지운 뒤 다시 재기 | 2 → 12 | 258 passed | 20.5s |
| 17 | [stass/exif-mcp](https://github.com/stass/exif-mcp) + [vgribok/exiftool-mcp-server](https://github.com/vgribok/exiftool-mcp-server) | [`photo-guard`](day-17-photo-guard/) — 사진을 보내기 전에 **무엇이 같이 가는지**: EXIF·XMP·IPTC·썸네일·EOI 뒤 덩어리, 픽셀은 그대로 | 2 → 12 | 312 passed | 20.5s |
| 18 | [awesome-copilot GitHub Actions 지침](https://github.com/github/awesome-copilot/blob/main/instructions/github-actions-ci-cd-best-practices.instructions.md) + [zizmor 감사 규칙](https://github.com/zizmorcore/zizmor/blob/main/docs/audits.md) | [`ci-guard`](day-18-ci-guard/) — 워크플로를 올리기 전에 **이 워크플로가 무엇을 할 수 있는지**: 권한·시크릿·공급망·주입, 셸에 닿는 남의 값은 인용부호까지 | 42+지침 → 13 | 464 passed | 20.5s |
| 19 | [ckreiling/mcp-server-docker](https://github.com/ckreiling/mcp-server-docker) + [docker/hub-mcp](https://github.com/docker/hub-mcp) | [`docker-guard`](day-19-docker-guard/) — 빌드 전에 **이 이미지가 무엇을 담는지**: 지운 파일이 레이어에 남는 것·ARG/ENV 자리·.dockerignore 의미, 컨텍스트 53% 줄이기 | 19+11 → 16 | 386 passed | 20.5s |
| 20 | [PhialsBasement/scheduler-mcp](https://github.com/PhialsBasement/scheduler-mcp) + [jolks/mcp-cron](https://github.com/jolks/mcp-cron) | [`cron-guard`](day-20-cron-guard/) — 캘린더에 넣기 전에 **이 cron이 실제로 언제 도는지**: 일+요일은 OR(61일)·31일은 다섯 달에 없음·6칸은 Quartz·GitHub은 UTC 5분, 다음 실행·한 해 달력·겹침 | 13+12 → 14 | 344 passed | 20.5s |
| 21 | [Infisical MCP](https://github.com/Infisical/infisical-mcp-server) + [Vault MCP](https://github.com/hashicorp/vault-mcp-server) | [`env-guard`](day-21-env-guard/) — 배포 전에 **이 앱이 무엇을 채워야 뜨는지**: `.env`·compose·k8s·코드의 키 × 층, 빈 값은 '없음'이 아니라 '빈 문자열', 코드가 읽는 69키 중 22키가 어디에도 없음, 값은 읽지 않고 이름만 | 2 → 13 | 380 passed | 20.5s |
| 22 | [nginx/nginx-mcp-js](https://github.com/nginx/nginx-mcp-js) + [YawLabs/caddy-mcp](https://github.com/YawLabs/caddy-mcp) | [`nginx-guard`](day-22-nginx-guard/) — 배포 전에 **이 요청이 어디로 가는지**: location은 먼저 쓴 게 아니라 종류·길이가 고른다 · `add_header` 상속이 부모를 지움 · alias `/files../` 탈출 · 정규식 `proxy_pass` URI는 기동 실패, 실제 nginx 1.26.3 39/39 대조 | 2 → 14 | 312 passed | 20.5s |
| 23 | [mugoosse/sitemap-mcp-server](https://github.com/mugoosse/sitemap-mcp-server) + [Theycallmeholla/schema-org-mcp](https://github.com/Theycallmeholla/schema-org-mcp) | [`index-guard`](day-23-index-guard/) — 올리기 전에 **검색이 이 글을 아는지**: 사이트맵(발견)·robots(허락)·schema.org(이해)와 셋이 같은 주소를 말하는가 · 공개 robots 10개 140회 판정 protego 140/140 · 사이트맵 2,605 URL 독립 집계 5/5 | 4+14 → 15 | 363 passed | 20.5s |
| 24 | [translated/lara-mcp](https://github.com/translated/lara-mcp) + [iamnotagentleman/localizable-xcstrings-mcp](https://github.com/iamnotagentleman/localizable-xcstrings-mcp) | [`i18n-guard`](day-24-i18n-guard/) — 배포 전에 **번역률이 아니라 출하 가능성**: String Catalog `new`/gettext `fuzzy` 는 소스를 출하 · 자리표시자·ICU·복수형·용어집 · 빠진 키만 원문으로 채우고 **번역 손실 0** · 공개 카탈로그 11개, polib 24,573 항목 대조 0 | 22+7 → 17 | 245 passed | 20.5s |
| 25 | [containers/kubernetes-mcp-server](https://github.com/containers/kubernetes-mcp-server) + [Flux159/mcp-server-kubernetes](https://github.com/Flux159/mcp-server-kubernetes) | [`k8s-guard`](day-25-k8s-guard/) — apply 전에 **문법이 아니라 결과**: selector가 안 맞으면 Endpoints 0 · `maxUnavailable`이 전부 내리는지 · PDB가 드레인을 막는지 · CRD보다 CR이 앞인지 · 공개 181문서(6.63MB) 실측, kubernetes-validate 대조 0, 변이 13/13 | 2 → 17 | 270 passed | 20.5s |
| 26 | [PatzEdi/MCPGex](https://github.com/PatzEdi/MCPGex) + [makenowjust-labs/recheck](https://github.com/makenowjust-labs/recheck) | [`regex-guard`](day-26-regex-guard/) — 붙이기 전에 **통과 범위와 시간**: `$`가 끝 개행을 통과 · `re.match`가 접두사만 봄 · `\d`가 아라비아 숫자 · `(a+)+$`가 1,408ms → `(a+)++$` 0.008ms · 공개 413패턴 + 라벨 23패턴 실측(정적 4/7, 측정 7/7) · regexploit 대조 | 1+1 → 18 | 369 passed | 20.5s |
| 27 | [call518/MCP-PostgreSQL-Ops](https://github.com/call518/MCP-PostgreSQL-Ops) + [jparkerweb/mcp-sqlite](https://github.com/jparkerweb/mcp-sqlite) | [`query-guard`](day-27-query-guard/) — 붙이기 전에 **이 쿼리가 무엇을 읽는지**: LIKE 'A%'는 SCAN·GLOB 'A*'는 SEARCH(대소문자) · `date(col)`·`col+0`은 인덱스 사망 · `LEFT JOIN`+WHERE는 INNER · 30만 행 전/후 2.7×(LIKE 1.2× vs GLOB 3.7×, ORDER BY 2,124×) · 공개 Chinook 41쿼리 예측 일치 43/52(놓친 경로 0) · 인덱스 쓰기 4.16× | 2 → 17 | 316 passed | 20.5s |
| 28 | [Wh1isper/mcp-email-server](https://github.com/Wh1isper/mcp-email-server) + [w0h1v/mcp-dnstwist](https://github.com/w0h1v/mcp-dnstwist) | [`send-guard`](day-28-send-guard/) — 보내기 전에 **이 메일이 통과하는지**: From·MAIL FROM·DKIM 정렬, SPF 조회 예산(10), DMARC·DKIM·MX·헤더·변형 도메인 사칭, 읽기 전용 · 공개 62도메인 656회 DoH 조회 dnspython 30/30·pyspf 57/57·checkdmarc 62/62·실제 메일 480/480 일치 · 예제 0→100 | 18 | 238 passed | 20.5s |
| 29 | [UseJunior/safe-docx](https://github.com/UseJunior/safe-docx) + [knorq-ai/docx-mcp-server](https://github.com/knorq-ai/docx-mcp-server) | [`docx-guard`](day-29-docx-guard/) — 제출 전에 **지운 줄이 남아 있는지**: 변경 기록·메모·숨은 글자·회사명·서식 경로·주민번호, 지울 수 있는 것은 지운 새 파일 + 다시 재기 · 공개 70개(막음 41 · 작성자 42 · 회사명 14 · 메모 5) · python-docx 대조 문단 63/69 · 24개 고쳐 막음 38→2 | 18 | 693 passed | 20.5s |
| 30 | [dullroar/gpx_mcp](https://github.com/dullroar/gpx_mcp) + [gps-track-toolkit](https://github.com/Din-es/agent-skills-marketplace/tree/main/plugins/gps-track-toolkit/skills/gps-track-toolkit) | [`gpx-guard`](day-30-gpx-guard/) — 올리기 전에 **시작한 자리가 남았는지**: 왕복·출발 머묾·재방문·작성자·기기·심박·경유지·속도 튐·여러 파일의 공통 시작 칸, 위치를 지운 새 파일 + 다시 재기 · 공개 75개(통과 0 · 앱 이름 74 · 시작 시각 35 · 왕복 3) · gpxpy 대조 점 75/75·거리 0.112% · 9개 다시 재서 4,095→1,873점 | 18 | 503 passed | 20.5s |
| 31 | [font-mcp-server](https://github.com/miruna23-08/font-mcp-server) + [FontLab MCP](https://github.com/Dithilli/fontlab-mcp-server) | [`font-guard`](day-31-font-guard/) — 올리기 전에 **이 글자가 나오는지, 이 라이선스로 되는지**: cmap 글자 하나·빈 윤곽·무게 합성·fsType·unicode-range, 고친 CSS 로 다시 재기 · 공개 폰트 15개(라이선스 문장 0/15 · 한글 전체 4/15 · 빈 글리프 116 · subset 청구 12,388자 중 112자 없음) · fontTools 95/95 · 렌더 7,272회 · 예제 0→100 | 11+38 → 18 | 256 passed | 20.5s |
| 32 | [tumf/mcp-shell-server](https://github.com/tumf/mcp-shell-server) + [bash-best-practices-skill](https://github.com/rokokol/bash-best-practices-skill) | [`shell-guard`](day-32-shell-guard/) — 실행하기 전에 **이 줄이 무엇을 실행하는지**: argv 로 본 인자 개수·`set -e` 가 꺼지는 세 자리·`rm -rf "$D"/*` 가 루트가 되는 순간·`local x=$(…)`·`sed -i`·`--help` 가 자기 파일을 읽는 문제, 고칠 수 있는 것만 고쳐 다시 재기 · 공개 100개(18,282줄·보류 67 · 중앙 36점) · shellcheck 동등 쌍 83.8% · bash 필드 387/387 · 예제 0→100 | 19 | 436 passed | 20.5s |
| 33 | [pranav-bhatkar/qrzap](https://github.com/pranav-bhatkar/qrzap) + [domdomegg/barcode-scanner-mcp](https://github.com/domdomegg/barcode-scanner-mcp) | [`qr-guard`](day-33-qr-guard/) — 인쇄·게시하기 전에 **이 QR 코드가 실제로 찍히는지**: 격자·여백(4모듈)·정정 수준·명암비·반전·URL 위험·WiFi 비밀번호 노출, 카메라 열화(축소·흐림·JPEG40·기울기 12°·대비 45%) 시험 × 디코더 셋(자체 격자 디코더·OpenCV·zxing), 읽은 내용 그대로 새 PNG 로 다시 인코딩·재감사 · 공개 QR 사진 180장(격자 판독 138·자체 vs zxing 99/99 일치·명암비 중앙 3.58) · Segno 226쌍 대조 불일치 0 · 왕복 131/131 · 정정 t 24/24 · 예제 0→100 | 64 | 677 passed | 20.5s |
| 34 | [0xmortuex/icskit-mcp](https://github.com/0xmortuex/icskit-mcp) + [icalendar-recurrence-audit](https://github.com/sickn33/agentic-awesome-skills/tree/main/skills/icalendar-recurrence-audit) | [`ics-guard`](day-34-ics-guard/) — 보내기 전에 **이 반복이 실제로 언제인지**: 현지 벽시계로 세는 RRULE 엔진(서머타임이면 09:00은 그대로, UTC 14:00Z→13:00Z) · DTEND+DURATION·UTC에 TZID·UNTIL 비UTC·떠 있는 시간·VTIMEZONE 구멍/겹침 · 회차를 창·상한으로 펼쳐 취소·덮어쓰기 구분, 정규화 사본은 새 파일에 쓰고 회차 지문으로 의미 보존 확인 · 공개 .ics 324개(VEVENT 6,241 · DST 넘는 반복 94) · icalendar DTSTART 5,222/5,222 · dateutil 173/173 · recurring-ical-events 236/236 · 예제 0→100 | 110 | 602 passed | 20.5s |
| 35 | [GitHub30/ssl-mcp-server](https://github.com/GitHub30/ssl-mcp-server) + [ssl-tls-management](https://github.com/sickn33/agentic-awesome-skills/tree/main/skills/ssl-tls-management) | [`cert-guard`](day-35-cert-guard/) — 붙이기 전에 **브라우저가 이 체인을 받아들이는지**: 리프 위치·서명 직접 검증(RSA PKCS#1·PSS·ECDSA P-256/384/521)·교차 서명 루트·AKI=SKI·pathLen·NameConstraints·SAN/와일드카드·398일·EKU serverAuth·SHA-1·약한 곡선 · 보낼 체인만 새 파일에 쓰고 지문 보존 확인 · 실사이트 60곳(통과 54·주의 6·보류 0·신뢰 60/60) · badssl 8곳 중 6곳 보류 · cryptography 필드 5,186 불일치 0·서명 141/141·openssl verify 65/65 · 예제 34→100 | 3+스킬 → 20 | 271 passed | 20.5s |
| 36 | [OwaspHeaders.Core `AgentSkill`](https://github.com/GaProgMan/OwaspHeaders.Core/tree/main/src/AgentSkill) + [pipeworx-io/mcp-owasp](https://github.com/pipeworx-io/mcp-owasp) | [`headers-guard`](day-36-headers-guard/) — 배포 전에 **브라우저가 이 헤더를 정말 그렇게 읽는지**: CSP 폴백(`script-src-elem→script-src→default-src`)·nonce/hash가 `'unsafe-inline'` 무시·`strict-dynamic`이 호스트 무시·정책 여러 개는 교집합 · HSTS·Set-Cookie(Secure/HttpOnly/SameSite/`__Host-`, 값은 가림)·프레임·CORS·COOP/COEP/CORP·노출·폐기 · 규칙 116종에 OWASP 분류·Cheat Sheet 인용 · 실사이트 79곳(통과 0·주의 19·보류 60, CSP 없음 34·unsafe-inline 15·쿠키 Secure 누락 20곳) · CSP 파서 대조 43정책·435지시어·952쿠키 필드 불일치 0 · 예제 0→100 | 4+스킬 → 21 | 365 passed | 20.5s |
| 37 | [DeerYang/server-security-init-skill](https://github.com/DeerYang/server-security-init-skill) + [tufantunc/ssh-mcp](https://github.com/tufantunc/ssh-mcp) | [`ssh-guard`](day-37-ssh-guard/) — 바꾸기 전에 **sshd가 이 설정을 정말 그렇게 읽는지**: 첫 값이 이김·Include·Match를 적용한 sshd -T식 유효 설정(`Match all`·조건부 Include) · OpenSSH 공개키 와이어 형식·인증서·openssh-key-v1 개인키(내용은 출력 안 함)·authorized_keys·known_hosts 직접 파싱 · 비밀번호를 껐는데 키가 확인되지 않으면 통과가 아니라 **보류** · 공개 sshd_config 34개(통과 0·주의 12·보류 22·PermitRootLogin yes 7·DSA HostKey 7)·ssh_config 24개(Strict no 7)·authorized_keys 144키(옵션 2개) · GitHub 공개키 102개 cryptography·paramiko 불일치 0 · 예제 0→100(해결 60) | 2 → 25 | 346 passed | 20.5s |
| 38 | [openSUSE/systemd-mcp](https://github.com/openSUSE/systemd-mcp) + [systemd-services 스킬](https://github.com/sickn33/agentic-awesome-skills/tree/main/plugins/agentic-awesome-skills/skills/systemd-services) | [`systemd-guard`](day-38-systemd-guard/) — 유닛 파일을 **systemd처럼**: 마지막 값·목록 누적·빈 값 비우기·drop-in 순서(`.d/*.conf`) · Exec 셸 없음(접두사·따옴표) · specifier 38종 · 샌드박스 23종(systemd-analyze security 항목) · capability·자원·로깅·의존·파일 권한 · `User=` 없으면 root·Environment 평문 비밀·`StartLimit*` 를 [Service] 에 적으면 무시 · 공개 유닛 123개(공식 63·검색 60 → 통과 3·보류 120, 공식 최고 44·하드닝 5종 평균 0.06/0.23개) · systemd C 벡터 114/114·configparser 673쌍 일치 · 예제 0→100(해결 35) | 8+스킬 → 25 | 343 passed | 20.5s |
| 39 | [YawLabs/ansible-mcp](https://github.com/YawLabs/ansible-mcp) + [ansible-verification-loop 스킬](https://github.com/konstruktoid/hardened-images/blob/master/.agents/skills/ansible-verification-loop/SKILL.md) | [`playbook-guard`](day-39-playbook-guard/) — 실행 전에 **Ansible이 이 플레이북을 어떻게 읽는지**: YAML 1.1(`mode: 644`→10진 644·`0755`→493·`1:30`→90·`off`→false·`state: no`→false) · play→block→role→task 상속(`become`·`when`·`tags`·`no_log`) · 자유 형식 인자 · 정적 include/역할·인벤토리 패턴 · 고민감 경로 11종 · 고민감 설정 validate · 공개 6개 저장소 35묶음(플레이북 186·태스크 1,233, 보류 33·주의 2·막음 134·`state: no` 9·8진 mode 32) · ansible syntax-check 105/105 일치 · ansible-lint 15프로젝트 파일 커버 69.3% · 예제 0→100(해결 41) | 11+스킬 → 28 | 275 passed | 20.5s |
| 40 | [pipeworx-io/mcp-jwt](https://github.com/pipeworx-io/mcp-jwt) + [NovaCode37/claude-security-skills `jwt-inspector` 스킬](https://github.com/NovaCode37/claude-security-skills/tree/main/skills/jwt-inspector) | [`oidc-guard`](day-40-oidc-guard/) — 믿기 전에 **이 JWT·발급자 설정이 무엇을 말하는지**: decoded ≠ verified(키가 없으면 **확인·hold**, 수락 안 함) · alg none·jku·x5u·jwk · HS*+비대칭 JWKS 혼동 · 중복 JSON 키·kid `../` · exp/nbf/iat/iss/aud 판정은 PyJWT와 같은 규칙 · JWKS 개인키 `d`·oct·1024비트·x5c 만료/불일치·alg↔kty · discovery issuer=조회 URL·PKCE S256·implicit·none/HS 서명 · RFC 9728 보호 리소스 · 기대 issuer·audience 는 토큰 밖에서 · 공개 IdP 41곳(문서 41·고유 40·키 184, 보류 31·주의 8·통과 2, PKCE 선언 없음 14·implicit 27·iss 파라미터 없음 31·x5c 만료 3·RSA 1024비트 2) · PyJWT 2.15.1 토큰 판정 1,764/1,764·헤더 1,758/1,758·변조 6/6·JWKS 필드/비트 불일치 0 · 예제 0→100(해결 63) | 1+스킬 → 24 | 339 passed | 20.5s |
| 41 | [prometheus/prometheus-mcp](https://github.com/prometheus/prometheus-mcp) + [victoriametrics-rules 스킬](https://github.com/VictoriaMetrics/skills/tree/main/plugins/query/skills/victoriametrics-rules) | [`alert-guard`](day-41-alert-guard/) — 붙이기 전에 **알림이 정말 오는지**: PromQL 직접 파서(함수 83종·타입·RE2·빈 선택자) · `sum(rate(x[30s]))` 창 < 4×scrape · `labels` 안 `$value`는 for가 안 끝남 · `histogram_quantile` `le` 없음 → NaN · 루트 매처 거부·자식이 부모 receiver 대체·`continue`는 형제로 · 억제 두 쪽 매치 제외(침묵된 source도 억제) · 규칙 207종 · 공개 규칙 70개(830규칙, 통과 11·주의 24·보류 35)·Alertmanager 36개(76라우트) · promtool 70/70·중복 lint 38/38·amtool 36/36·라우팅 70/70·실제 Alertmanager 4/4 일치 · 예제 0→100(해결 125) | 166+스킬 → 24 | 495 passed | 20.5s |
| 42 | [apollographql/skills](https://github.com/apollographql/skills) (`graphql-schema`·`graphql-operations`·`demand-control`) + [amanhammadK/graphql-schema-mcp](https://github.com/amanhammadK/graphql-schema-mcp) | [`graphql-guard`](day-42-graphql-guard/) — 배포 전에 **스키마와 쿼리가 정말 안전한지**: SDL·실행 문서 직접 파서(렉서·파서·변수·fragment 묶음 공유·응답 이름 병합) · 구조 33+설계 21+문서 41+비용 11+호환 26+정책 5=**규칙 137종**(막음 96·주의 28·참고 12·확인 1) · 정적 비용(필드 1·목록 배수·Connection edges 재배수 없음) · 깊이/별칭/루트/목록/introspection · 기준선 diff(출력 공변·입력 반공변, breaking/dangerous/compatible) · 자동 수정 6종(새 폴더만·원본 불변) · 공개 스키마 3종(GitHub 1,869타입·8,550필드 · GitLab 4,969·21,504 · Saleor 1,471·6,422, 구조 오류 0) · GitLab 쿼리 1,216개(파싱 1,215·오퍼레이션 1,017·감사 2.86초·47규칙·깊이 최대 12·비용 최대 3,147,049) · graphql-core 3.3.2 대조: SDL 62/62·스키마 수치 3/3·검증 1,214/1,215(99.92%, 불일치 1은 graphql-core introspection 깊이 가드)·픽스처 diff breaking 7쌍>0·호환 3쌍=0 · 예제 0→100(해결 63) | 146+0 → 22 | 207 passed | 20.5s |
| 43 | [github/awesome-copilot `protobuf-grpc-api-review` 스킬](https://github.com/github/awesome-copilot/tree/main/skills/protobuf-grpc-api-review) + [RustLangLatam/aip-proto](https://github.com/RustLangLatam/aip-proto) | [`proto-guard`](day-43-proto-guard/) — 배포 전에 **컴파일되는 것과 배포해도 되는 것이 같은지**: `.proto` 직접 파서·이름 해석·import 가시성 · 규칙 157종(파일·메시지·enum·gRPC·AIP·ProtoJSON/MCP 표면·기준선 diff) · 와이어/ProtoJSON/소스/동작 네 축 breaking/dangerous/compatible · ProtoJSON JSON Schema·MCP 툴 투영 · 공개 .proto 583개(파싱 실패 0·필드 18,660·lint 0.31ms/파일) · protoc libprotoc 35.1 대조 556/583 컴파일·필드 17,421/17,425(99.977%)·와이어 17/17 · 예제 0→100(해결 76종·자동 7건) | 2 skills → 22 | 334 passed | 20.5s |
| 44 | [CycloneDX/skills](https://github.com/CycloneDX/skills) + [voni1004-png/sbom-gate-mcp](https://github.com/voni1004-png/sbom-gate-mcp) | [`sbom-guard`](day-44-sbom-guard/) — 내보내기 전에 **필드가 아니라 관계를 본다**: CycloneDX 1.2~1.7·SPDX 2.2/2.3 직접 파서(purl·CPE·SPDX 식 OR 의무·그래프) · 규칙 146종(막음 55·주의 61·참고 28·확인 2) · 순환·끊긴 ref·별칭 자동수정 18종 · 공개 SBOM 496개(컴포넌트 11,955 · SHA-1/MD5 6,882 · invalid 135/140 막음) · 공식 스키마 427/451·cyclonedx-python-lib 451/451·purl 3,226/3,226 일치 · 예제 0→100(해결 90종) | 2 skills → 26 | 326 passed | 20.5s |
| 45 | [sickn33/agentic-awesome-skills `dns-management` 스킬](https://github.com/sickn33/agentic-awesome-skills/blob/main/skills/dns-management/SKILL.md) + [GitHub30/dns-mcp-server](https://github.com/GitHub30/dns-mcp-server) | [`zone-guard`](day-45-zone-guard/) — 내보내기 전에 **DNS 마스터 존 파일을 BIND처럼 읽는다**: $ORIGIN·$TTL·owner 상속·괄호·따옴표·이스케이프 직접 파서 · 규칙 176종(막음 82·주의 73·참고 19·확인 2) — apex CNAME·CNAME 공존·순환, 위임 글루·가려진 데이터, SOA 시계(RFC 1912), SPF 조회 10회·+all·DMARC, CAA critical, DS/DNSKEY/RRSIG/NSEC3PARAM · 자동 수정 9종(새 파일만·왕복 확인) · 공개 존 417개(루트 존 24,893레코드 막음 0 · 총 76,934레코드) · dnspython 2.9.2 대조 레코드 75,512/75,525(99.983%)·TTL 99.999%·이름 3/3 · 예제 0→100(해결 55종) | 1 skill+8 → 24 | 338 passed | 20.5s |
| 46 | [awslabs/iam-policy-autopilot](https://github.com/awslabs/iam-policy-autopilot) + [sickn33/agentic-awesome-skills `aws-iam-best-practices` 스킬](https://github.com/sickn33/agentic-awesome-skills/blob/main/skills/security/aws-iam-best-practices/SKILL.md) | [`iam-guard`](day-46-iam-guard/) — 붙이기 전에 **AWS IAM 정책 JSON 이 누구에게 무엇을 여는지**: 중복 키·Version·크기 상한·Effect·Action↔NotAction · 모르는 액션 제안(`s3:GetObjct`→`s3:GetObject`)·와일드카드 펼침(`iam:*` 227개·권한 관리 83) · ARN 모양·정책 변수 `${aws:username}` · 공개 `Principal "*"`·혼동된 대리인(`aws:SourceAccount`·`aws:SourceArn`·`:aud`·`:sub`) · 조건 키 오타·`0.0.0.0/0` · 관리자 `*`+`*`·PassRole 사슬·IAM 자기 상승 15종 · 규칙 128종(막음 52·주의 61·참고 14·확인 1) · 공개 AWS 관리형 정책 1,735개(문장 10,213 · 통과 17·주의 1,559·보류 159 · 점수 중앙 68 · 3.49ms/파일) · policyuniverse 문장 10,213/10,213=100%·문서 통째 100%·펼침 덮음 83.1% · parliament RESOURCE_STAR 그쪽만 0 · 예제 0→100(자동 9건·해결 39종) | 2 → 27 | 255 passed | 20.5s |
| 47 | [redis/mcp-redis](https://github.com/redis/mcp-redis) + [skycat-jing/redisvet](https://github.com/skycat-jing/redisvet) | [`redis-guard`](day-47-redis-guard/) — 붙이기 전에 **redis.conf 와 ACL 파일을 Redis 가 읽는 방식 그대로**: sdssplitargs(따옴표·이스케이프)·줄 머리 `#` 만 주석·include·마지막 값 · aclfile+`user` 충돌·중복 사용자(7.0+)·ACL 파일 `#` 주석 줄·해시 모양·`~*` 뒤 패턴·`&*` 뒤 채널·선택자 괄호 거부 · 원격에 열린 default nopass·약한/흔한 requirepass·requirepass 가 사라지는 조합 · enable-debug/module/protected-configs·loadmodule·dir /tmp·maxmemory 0 · appendfsync no·AOF 재작성 끔·rdbchecksum no·sanitize-dump-payload no · TLS cert/CA 없음·약한 암호 · 사용자별 nopass·평문·흔한 해시·`~*`/`&*`/`+@all`·관리자 등가·@dangerous/@admin·키 없이 명령만·%R/%W 방향 막힘·선택자 · 규칙 133종(막음 34·주의 58·참고 38·확인 3) · ACL DRYRUN 등가 판정(명령·키·채널) · 공개 redis.conf 130개(지시어 4,736 · 파싱 실패 0 · 1.74ms/파일 · 주의 70·보류 60) · *.acl 83개(Redis ACL 57개 중 40 읽힘·17 거부, 주석 15파일 508줄) · 실제 Redis 8.0.2 대조: ACL DRYRUN 520/520·GETUSER 16/16·CONFIG GET 700/700·공개 conf 87/87·*.acl 83/83 · 예제 0→100(자동 17건·해결 17종) | 2 → 26 | 358 passed | 20.5s |

## 다음 화 만드는 법 (Day 02~)

1. **공개 MCP/스킬 2개 선정** — `gh repo view`로 실제 존재·라이선스·툴 수를 확인한다.
2. **`day-NN-슬러그/` 폴더** — `repo_context` 같은 패키지 + `tests/` + README(출처 링크·라이선스·아키텍처·설치·실행·한계).
3. **테스트 통과** — `python -m pytest`. 통과 못 한 항목은 올리지 않는다.
4. **릴스** — 직전 Day의 `reels/build_reels.py`·`build_audio.py`를 복사해 문구만 교체 → `reels-dayNN.mp4`(1080×1920 · 15~25초 · 30fps · 사운드 포함).
5. **캡션** — `instagram-caption.md`에 본문·해시태그·업로드 체크리스트.
6. **목록 표에 한 줄 추가**하고 커밋. 커밋은 `feat(day-NN)` / `test(day-NN)` / `docs(day-NN)` / `content(day-NN)`으로 나눈다.

> 릴스 제작에는 `ffmpeg`가 필요하다. 없으면 `pip install imageio-ffmpeg`로 받은 바이너리 경로를 `ffmpeg`로 심볼릭 링크해 쓴다.

## Day 33 미리보기

```bash
cd day-33-qr-guard
pip install -e ".[probe,dev]"     # probe: opencv-python-headless · zxing-cpp (선택)
qr-guard check examples/before/poster-bad.png        # 0/100 · 보류 (막음 3)
qr-guard fix examples/before/poster-bad.png --out /tmp/poster.png   # → 100/100 · 통과
qr-guard check examples/after/poster-good.png --width-mm 60
qr-guard probe examples/after/poster-good.png --width-mm 60
qr-guard build --type wifi --params '{"ssid":"guest","password":"12345678"}' --out /tmp/wifi.png --verbose
python tools/corpus_probe.py --fetch               # zxing blackbox 180장 실측
python tools/segno_crosscheck.py                   # Segno 와 행렬 대조 (pip install segno)
python tools/roundtrip_probe.py                    # 자체 왕복 131 · 정정 한도 실험
```

```
poster-bad.png · 50×50 · 415B · 25×25 모듈 (버전 2) · L/3 · 모듈 2.00px
점수 0/100 · 판정 보류 (막음 3 · 주의 4 · 참고 1)

■ [cropped-symbol] 기호가 이미지 가장자리에 잘려 붙어 있다
■ [module-under-3px] 모듈이 3픽셀 미만이다
■ [quiet-zone-missing] 조용한 칸(여백)이 없다
▲ [ecc-l] · ▲ [inverted-code] · ▲ [colored-modules] · ▲ [colored-background]

before 0/100 보류 → after 100/100 통과 · 정정 L→Q · 모듈 2→8px · 여백 0→4모듈 · 내용 보존 O · 해결 7종
```

- 20개 툴: `open_image` · `open_payload` · `audit_image` · `geometry_report` · `format_report` ·
  `contrast_report` · `payload_report` · `decode_report` · `exposure_report` · `probe_report` ·
  `print_plan` · `fix_plan` · `write_fixed_image` · `build_payload_tool` · `make_qr` ·
  `compare_images` · `rule_catalog` · `explain_rule` · `overview` …
- 규칙 **64종**(막음 14 · 주의 42 · 참고 8) — QR 인코더·디코더·Reed–Solomon 을 ISO/IEC 18004 표에서 직접 구현
- 실측: 공개 QR 사진 180장 → 격자 판독 138(76.7%) · 자체 vs zxing 99/99 · 명암비 중앙 3.58 / Segno 226쌍 불일치 0 / 왕복 131/131 · 정정 t 24/24
- 안전: 원본 덮어쓰기 거부 · 내용 보존 확인 · 비밀번호는 보고서에 안 실음 · **읽지 못한 것은 통과가 아니다**
- 자세한 설명: [day-33-qr-guard/README.md](day-33-qr-guard/README.md)

## Day 32 미리보기

```bash
cd day-32-shell-guard
pip install -e ".[dev]"
shell-guard check examples/before/deploy.sh          # 0/100 · 보류 (막음 11)
shell-guard argv examples/before/deploy.sh --set 'DIR=/tmp/my build'
shell-guard fix examples/before/deploy.sh --out /tmp/fixed.sh
shell-guard check examples/after/deploy.sh           # 100/100 · 통과
python tools/bash_crosscheck.py                      # bash 와 인자 나누기 대조
python tools/shellcheck_crosscheck.py                # shellcheck 와 같은 줄 대조
```

```
cp -r $DIR/out/* $BUILD   DIR="/tmp/my build" 일 때
  → cp -r /tmp/my 'build/out/*' <값>     (인자 다섯 개, 의도한 경로가 아니다)

before 0/100 보류 (막음 11) → after 34/100 (자동으로 고친 것만) → 사람이 고친 파일 100/100
사라진 줄 0 · 규칙 99종 · 툴 19개
```

- 19개 툴: `open_script` · `list_commands` · `argv_preview` · `audit_script` ·
  `danger_report` · `fix_plan` · `write_fixed_script` …
- 안전: 원본 덮어쓰기 거부, 실행하지 않음, 값이 없으면 개수를 '모른다'로 남김
- 자세한 설명: [day-32-shell-guard/README.md](day-32-shell-guard/README.md)

## Day 30 미리보기

```bash
cd day-30-gpx-guard
pip install -e ".[dev]"
gpx-guard check examples/before            # 0/100 · 보류 (왕복·출발 머묾·작성자 이메일·기기 일련번호)
gpx-guard scrub examples/before out.gpx --radius 500 --strip-time
gpx-guard scan ~/tracks --tz Asia/Seoul    # 같은 100m 칸에서 시작하는 파일 찾기
```

```
전 0/100 보류 → 후 100/100 통과
점 922 → 671 (지운 251 · 남긴 비율 73%)
시작점 504m · 끝점 503m 옮겨짐 (가장 가까운 남은 점 501m / 반경 500m)
```

- 18개 툴: `open_track` · `track_report` · `privacy_report` · `routine_report` · `scan_folder` ·
  `home_candidates` · `scrub_track` · `verify_scrub` …
- 안전: 원본 덮어쓰기 거부, DOCTYPE 거부, 읽지 못한 파일은 보류, 좌표를 주소로 바꾸지 않음
- 자세한 설명: [day-30-gpx-guard/README.md](day-30-gpx-guard/README.md)

## Day 29 미리보기

```bash
cd day-29-docx-guard
pip install -e ".[dev]"
docx-guard check examples/before          # 0/100 · 보류 (exit 2)
docx-guard check examples/after           # 100/100 · 통과 (exit 0)
docx-guard check examples/before --area rev
docx-guard clean examples/before out.docx # 기록·메모·속성·바깥 참조를 지운 새 파일 + 다시 재기
docx-guard compare examples/before examples/after
python tools/corpus_probe.py              # 공개 70개
python tools/crosscheck.py                # python-docx 대조
python tools/clean_probe.py               # 실제로 24개 고쳐 보기
```

```text
점수 0/100 · 판정 보류 (막음 12 · 주의 25 · 참고 10)
■ [rev-deleted-text] 지운 글자 1덩이 — 증거 게으르지만
■ [rev-view-markup-off] w:revisionView markup=false — 표시만 꺼져 있다
■ [cmt-present] 메모 2개 · [cmt-sensitive] 개인정보가 든 메모 1개
■ [hid-vanish] 숨은 텍스트 3곳 — 주민등록번호 900101-1234567
■ [ext-attached-template] 서식 파일을 밖에서 불러온다 — C:\Users\kbg\…\이력서.dotx
■ [ext-dde-field] DDEAUTO Excel Sheet1 · [pii-rrn] 주민등록번호 900***
▲ [meta-company] 회사명 한빛소프트 · [media-orphan] 쓰지 않는 그림 1개(김병권_증명사진.jpg)
```

- 18개 툴: `open_document` · `document_report` · `check_file` · `revision_report` · `comment_report` · `hidden_report` · `metadata_report` · `external_report` · `media_report` · `access_report` · `pii_report` · `structure_report` · `find_text` · `clean_document` · `compare_documents` · `rule_catalog` · `explain_rule` · `overview`
- 규칙 **87종**(막음 20 · 주의 38 · 참고 29) — 영역 열 개: 변경 기록·메모·숨은 글자·문서 속성·바깥 참조·매크로/OLE·개인정보·사진·패키지·접근성
- 실측: **공개 DOCX 70개**(Tika 66 + python-docx 4) 8.9ms/문서 — 막음 41 · 작성자 42개 문서 · 회사명 14 · OLE 11 · 메모 5 · 변경 기록 6 / **python-docx 대조** 문단 63/69(467개) · 표 68/69 · 속성 67/69(보정) · 어긋난 6건은 python-docx 가 `w:ins`·필드 결과·텍스트 상자를 건너뛴 것 / **실제로 24개 고침** 막음 38→2 · 24/24 다시 열림 · 숨은 글자 63곳 제거
- 읽기 전용: 원본을 고치지 않고, 매크로·OLE 안쪽을 열지 않으며, 읽지 못한 것은 통과로 바꾸지 않는다. 개인정보 값은 가려서만 남긴다
- 자세한 설명: [day-29-docx-guard/README.md](day-29-docx-guard/README.md)

## Day 28 미리보기

```bash
cd day-28-send-guard
pip install -e ".[dev]"
send-guard check examples/before          # 0/100 · 보류 (exit 2)
send-guard check examples/after           # 100/100 · 통과
send-guard spf examples/before --records examples/before/domain.json
send-guard message examples/before/emails/reminder.eml
send-guard lookalike naver.com --live
python tools/measure.py                   # 62도메인 대조 + ham 120통 + 변형 도메인
```

```text
점수 0/100 · 판정 보류 (막음 7 · 주의 13 · 참고 6) · 메일 2통
■ [dmarc-p-none] mochidental.kr: `p=none` — 실패해도 그대로 전달된다
■ [spf-include-missing] include:mail.mochidental.kr 에 SPF 레코드가 없다 — PermError
■ [mx-cname] MX mail.mochidental.kr 가 CNAME(ghs.googlehosted.com) 을 가리킨다
■ [msg-link-mismatch] 글자는 `mochidental.kr` 인데 주소는 `mochidental.co.kr` 로 간다
```

- 18개 툴: `open_bundle` · `release_gate` · `list_messages` · `spf_report` · `dmarc_report` · `dkim_report` · `mx_report` · `message_report` · `alignment_report` · `address_report` · `lookalike_report` · `find_problems` · `compare_bundles` · `check_address` · `record_lookup` · `rule_catalog` · `explain_rule` · `overview`
- 규칙 **88종**(막음 37 · 주의 30 · 참고 21) — 레코드가 아니라 도착을 본다: `~all` 은 softfail 로 스팸함까지, include·a·mx·exists 합 10 넘으면 PermError, `redirect=` 뒤 `all` 은 무시. DMARC `p=none`·`pct=20`·외부 `rua` 무허락, DKIM `p=` 폐기·1024비트·`t=y`, MX→CNAME·null MX, 원클릭 수신거부, 보이는 글자와 다른 링크 도메인
- 실측: **공개 62도메인·656회 DoH 조회** — 레코드 30/30 vs dnspython · SPF 판정 57/57 vs pyspf · 레코드 성립 52/52 · DMARC 62/62·60/60 vs checkdmarc / **실제 ham 120통** 제목·보낸이·본문·첨부 480/480 vs mail-parser, 파싱 오류로 생긴 막음 0 / **naver.com 변형 40개 중 등록 21·DMARC 없이 메일 받는 것 8**
- 읽기 전용: 아무것도 보내지 않고 레코드도 바꾸지 않는다. DKIM 서명 검증·평판·SMTP 메일함 확인·매크로 확장은 하지 않는다고 말한다
- 자세한 설명: [day-28-send-guard/README.md](day-28-send-guard/README.md)

## Day 27 미리보기

```bash
cd day-27-query-guard
pip install -e ".[dev]"
query-guard check examples/before              # 86/100 · 보류 (exit 2)
query-guard check examples/after               # 100/100 · 통과
query-guard table examples/before orders       # 컬럼·인덱스·rowid 별칭
query-guard index examples/before --query latest-orders --measure
python tools/measure.py                        # Chinook 41쿼리 + 30만 행 + 쓰기 비용
```

- 17개 툴: `open_workspace` · `open_database` · `list_tables` · `table_report` · `list_queries` · `release_gate` · `check_query` · `explain_query` · `plan_report` · `find_problems` · `workload_report` · `suggest_indexes` · `measure_index` · `compare_queries` · `rule_catalog` · `explain_rule` · `overview`
- 규칙 **76종**(막음 16 · 주의 31 · 참고 29) — 문법이 아니라 계획을 본다: LIKE는 대소문자를 무시해 BINARY 인덱스를 못 쓰고 GLOB은 쓴다. 복합 인덱스 `(city,score)`에서 `score`만 조건이면 스캔(통계가 있으면 skip-scan `ANY`). `LEFT JOIN` 오른쪽에 WHERE를 걸면 INNER가 된다
- 실측: **Chinook 11테이블·41쿼리** 예측 대 실측 **43/52(82.7%)** — 어긋난 9건은 전부 조인 순서, **놓친 경로 0** / **합성 30만 행** 인덱스 전/후 **214.7ms → 78.6ms(2.7×)**, 결과 행 전부 같음 / **INSERT 10만 행** 인덱스 4개 **4.16×**, 크기 **2.88×**
- 읽기 전용: DB는 `mode=ro` + `PRAGMA query_only`, 인덱스는 `backup()` 메모리 사본에서만 만들고 잰다. 조인 순서·비용·동시성은 한계로 적었다

## Day 25 미리보기

```bash
cd day-25-k8s-guard
pip install -e ".[dev]"
k8s-guard check examples/before                # 25/100 · 보류 (exit 2)
k8s-guard check examples/after                 # 100/100 · 통과
k8s-guard network examples/before              # selector(app=web-app) → 워크로드 0개
k8s-guard compare examples/before examples/after
python tools/measure.py                        # 공개 181문서 + validate 대조 + 변이 13종
```

- 17개 툴: `open_bundle` · `release_gate` · `list_resources` · `find_problems` · `inspect_resource` · `workload_report` · `placement_report` · `network_report` · `config_report` · `storage_report` · `availability_report` · `security_report` · `apply_order` · `compare_bundles` · `rule_catalog` · `explain_rule` · `overview`
- 규칙 **89종**(막음 38 · 주의 34 · 참고 17) — 문법이 아니라 결과를 본다: selector ≠ 파드 레이블이면 Endpoints 0, `maxUnavailable` 2 / `replicas` 2 면 전부 내려감, PDB `minAvailable` = replicas 면 드레인 불가, `extensions/v1beta1` 은 1.16 에서 제거
- 실측: **12개 프로젝트 · 181문서 · 6.63MB** 파싱 181/181 · 4.3초 / **kubernetes-validate 181문서 대조 어긋난 판정 0** (RBAC `:` 오탐 4건을 고침) / **변이 13/13 탐지** / 예제 **25 → 100** (막음 10 → 0, 걸린 것 40 → 0)
- 읽기 전용: 클러스터·kubeconfig·네트워크를 쓰지 않고, 아무것도 적용·수정하지 않는다. Helm 렌더·애드미션·실제 스케줄은 한계로 적었다

## Day 24 미리보기

```bash
cd day-24-i18n-guard
pip install -e ".[dev]"
i18n-guard audit examples/broken --glossary examples/glossary.json --budgets examples/budgets.json
# 30/100 · 보류 (exit 2) — 막음 38 · 주의 5
i18n-guard audit examples/fixed  --glossary examples/glossary.json --budgets examples/budgets.json
# 100/100 · 통과
i18n-guard fix examples/broken --out /tmp/mochi-fixed   # 빠진 2키 추가 · 기존 번역 손실 0
i18n-guard compare examples/broken examples/fixed
python tools/measure.py     # 공개 번역 11개 실측 + polib·Babel 대조
```

- 17개 툴: `open_catalog` · `release_gate` · `list_locales` · `find_problems` · `inspect_key` · `state_report` · `placeholder_report` · `plural_report` · `glossary_report` · `length_report` · `consistency_report` · `fix_plan` · `apply_plan` · `compare_catalogs` · `rule_catalog` · `explain_rule` · `overview`
- 규칙 **64종**(커버리지 9 · 상태 8 · 구조 25 · 복수형 9 · 용어 3 · 길이 2 · 형식 5 · 일관성 3) — `new`/`fuzzy` 는 소스가 출하되고, `%@`·`{count}`·`other` 가 사라지면 깨진다. 빠진 키만 원문으로 채우고 **기존 번역은 바꾸지 않는다**
- 실측: 공개 카탈로그 **11개 · 33파일 · 8,976 메시지 · 99 로케일 항목** / .po **24,573 항목 polib 대조 0**, CLDR **331개 언어 Babel 대조 0** / twine 힌디어·러시아어 18키 중 13키가 `new` 인데 커버리지 100% / git de·ko 가 원문에 없던 `%s` 를 넣음 · pl `%.*s → %*.s` / Flutter ko 159키 중 11키 없음 / before → after **30 → 100** (막음 38 → 0)

## Day 23 미리보기

```bash
cd day-23-index-guard
pip install -e ".[dev]"
index-guard check examples/before                  # 0/100 · 보류 (exit 2)
index-guard check examples/after                   # 100/100 · 통과
index-guard resolve examples/before https://blog.example.com/guestbook
index-guard robots examples/before --url /guestbook
index-guard compare examples/before examples/after # 0 → 100 · 32개 해결
index-guard rules --area 연결
python tools/measure.py     # 공개 사이트 실측 (네트워크 필요)
python tools/build_vocab.py # schema.org 최신 어휘 재생성
```

```text
https://blog.example.com/guestbook
판정 색인 불가 — robots 가 막습니다
  ○ 발견 — 사이트맵 sitemap-posts.xml · lastmod 없음
  × 색인 — 차단 — `/guestbook` (* · 2번째 줄) · 가장 긴 일치 패턴 10자
  × 이해 — 이 URL 의 HTML 사본이 없습니다
```

- 15개 툴: `open_site` · `check` · `find_findings` · `resolve_url` · `list_sitemaps` · `sitemap_stats` · `robots_test` · `list_entities` · `validate_entity` · `cross_check` · `fix_plan` · `compare_sites` · `rule_catalog` · `explain_rule` · `overview`
- 규칙 **73종**(발견 24 · 색인 18 · 이해 26 · 연결 5) — 파일은 고치지 않고, 발견→색인→이해 어디서 멈추는지와 고칠 순서를 보여 줍니다
- 실측: 공개 robots **10개 · 140회 판정에 Scrapy `protego` 와 140/140 일치**(CPython `urllib` 과는 107/140 — `Disallow: /?` 를 `/` 로, `Allow :` 를 무시하는 quirk) / 사이트맵 **6개 · 2,605 URL 독립 집계 5/5** / 공개 글 4편 엔티티 18개를 **어휘 932타입·1,538속성**으로 대조 / before → after **0 → 100**

## Day 22 미리보기

```bash
cd day-22-nginx-guard
pip install -e ".[dev]"
nginx-guard check examples/before                  # 0/100 · 보류 (exit 2)
nginx-guard check examples/after                   # 100/100 · 통과
nginx-guard resolve examples/before --host shop.example.com --uri /api/v1/orders
nginx-guard headers examples/before --host shop.example.com --uri /api/x   # 상속으로 지워진 헤더
nginx-guard compare examples/before examples/after # 0 → 100 · 35개 해결
nginx-guard rules --area 라우팅                      # 규칙 66종
python tools/nginx_lab.py     # 실제 nginx 1.26.3 에 39요청 대조 (NGINX_BIN 필요)
python tools/measure.py       # 공개 설정 40개 · crossplane 대조
```

```text
요청 GET /api/v1/orders  Host: shop.example.com  → http://…:80
  server 선택: shop.example.com — 정확한 이름
  location 선택: ~^/api/v[0-9]+/   (후보 /api/ → ~^/api/v[0-9]+/)
결과  설정 오류 — 정규식 location 안의 proxy_pass 에는 URI 부분을 쓸 수 없습니다
```

- 14개 툴: `open_config` · `check` · `find_findings` · `resolve_request` · `list_servers` · `list_locations` · `header_flow` · `upstream_map` · `tls_summary` · `compare_configs` · `fix_plan` · `rule_catalog` · `explain_rule` · `overview`
- 규칙 **66종**(문법 10 · 라우팅 15 · 헤더 13 · TLS 10 · 한도 10 · upstream 6 · 관측 2) — 파일은 고치지 않고, 위치·넘기는 URI·헤더 흐름·고칠 순서로 보여 줍니다
- 실측: 실제 nginx **1.26.3 에 39/39 요청 일치** / 공개 설정 **40개·지시어 1,286** 중 39개 파싱·crossplane 38/39 / `alias` 탈출이 실제로 **200 SECRET** / before → after **0 → 100**

## Day 21 미리보기

```bash
cd day-21-env-guard
pip install -e ".[dev]"
env-guard check examples/before --store examples/store.json --env production   # 0/100 · 보류 (exit 2)
env-guard check examples/after  --store examples/store.json --env production   # 100/100 · 통과
env-guard key examples/before DATABASE_URL          # 어느 층 어느 줄에 있는지 (값은 가림)
env-guard matrix examples/after                     # 키 × 층 9열
env-guard compare examples/before examples/after --store examples/store.json
env-guard rules --area 비밀                          # 규칙 53종
env-guard export examples/before --out /tmp/.env.example   # 코드가 읽는 키로 초안 (새 파일에만)
python tools/measure.py        # 공개 견본 22개 · 18곳 감사 · python-dotenv 대조
```

```text
env-guard — examples/before
층 9 · 선언된 키 15 · 코드가 읽는 자리 8 · 오브젝트 참조 4

점수 0/100 · 판정 보류 · 규칙 53종 확인
막음 22 · 주의 9 · 참고 1

■ env-not-gitignored — `.env` 가 `.gitignore` 로 덮이지 않습니다
■ k8s-secretref-key-missing — `DATABASE_URL` 가 가리키는 Secret 에 `database_url` 키가 없습니다
■ public-prefix-secret — `NEXT_PUBLIC_STRIPE_SECRET_KEY` 는 클라이언트 번들에 들어갑니다
```

- 13개 툴: `open_project` · `check` · `find_findings` · `key_matrix` · `key_detail` · `required_keys` · `unused_keys` · `store_compare` · `export_example` · `compare_projects` · `rule_catalog` · `explain_rule` · `overview`
- 규칙 **53종**(문법 13 · 계약 11 · 비밀 12 · 배포 12 · 저장소 5) — 파일은 고치지 않고, 키 × 층 행렬·고칠 순서·초안으로 보여 줍니다
- 실측: 공개 견본 **22개·키 1,606개 중 584개(36.4%)가 빈칸** / 18곳 감사에서 **69키 중 22키가 문서에 없음** / python-dotenv 와 **1,606/1,606 일치** / before → after **0 → 100**

## Day 20 미리보기

```bash
cd day-20-cron-guard
pip install -e ".[dev]"
cron-guard check examples/crontab.before            # 22/100 · 보류 (exit 2)
cron-guard check examples/crontab.after             # 98/100 · 통과
cron-guard explain "0 0 1 * 1"                      # 매월 1일 또는 매주 월요일 → 1년 61일
cron-guard calendar examples/crontab.before --year 2027 --job "0 4 1"
cron-guard collisions examples/crontab.before --days 30
cron-guard compare examples/crontab.before examples/crontab.after
cron-guard workflow examples/nightly.before.yml     # */2 는 GitHub에서 예약되지 않음
python tools/crosscheck.py                          # croniter 와 9,230쌍 대조
```

```text
crontab.before — 사용자 crontab · 작업 8 · 표현 8 · TZ Asia/Seoul · 다음 2026-12-06T12:00+09:00

점수 22/100 · 판정 보류 · 규칙 58종 확인
막음 2 · 주의 6 · 참고 3

■ secret-in-command — 명령줄에 비밀 (줄 18)
▲ dom-dow-or — 일만 보면 1년 12회, 요일만 보면 52회인데 지금은 1년 61회 돕니다
▲ dom-31 — 31일이 없는 2·4·6·9·11월은 통째로 건너뜁니다
▲ crowd-minute — 가장 붐비는 때 12-07 04:00에 3개
```

- 14개 툴: `open_crontab` · `open_workflow` · `open_expression` · `check` · `find_problems` · `next_runs` · `calendar_report` · `collision_report` · `compare_refs` · `export_ics` · `explain_expression` · `rule_catalog` · `explain_rule` · `overview`
- 규칙 **58종**(문법 17 · 의미 7 · 시각 6 · 실행 11 · 파일 8 · GitHub 9) — 파일은 고치지 않고, 다음 실행·달력·겹침·`.ics`로 보여 줍니다
- 실측: 공개 워크플로 149 · cron 164개 중 **45.7%가 정각** / croniter와 **9,230쌍 95.25% 일치** / before → after **22 → 98**

## Day 19 미리보기

```bash
cd day-19-docker-guard
pip install -e ".[dev]"
docker-guard check examples/Dockerfile.before --context examples/context   # 0/100 · 보류 (exit 2)
docker-guard check examples/Dockerfile.context --context examples/context  # 98/100 · 통과
docker-guard image postgres.tar                    # 레이어·설정·지웠지만 남은 파일
docker-guard context . --with-suggestions          # 후보 .dockerignore 효과
docker-guard fix examples/Dockerfile.before --out before.fixed   # 플래그만, 새 파일에
docker-guard ignore examples/context --out .dockerignore.suggested
python tools/demo.py            # before → after 0 → 98
python tools/crosscheck.py      # hadolint 과 파일 단위 대조
python tools/image_probe.py     # 공개 이미지 5개 + '지운 비밀' 합성 이미지
```

```text
Dockerfile.before — Dockerfile · 스테이지 1 · 지시어 13 · RUN 7 · COPY/ADD 1
· 베이스 node:latest · 마지막 USER (없음=root) · 컨텍스트 파일 7개 / 1KB

점수 0/100 · 판정 보류 · 규칙 58종 확인
막음 7 · 주의 11 · 참고 7

■ context-secret-file — 컨텍스트로 나가는 비밀 파일 (.env · 120바이트)
■ copy-dot-secret — `COPY . .` 가 비밀 파일 2개를 이미지로 옮깁니다
■ env-secret-literal · ■ arg-secret-default · ■ perm-world-writable · ▲ user-root …
```

- 16개 툴: `open_dockerfile` · `open_context` · `open_image` · `check` · `find_problems` · `context_report` · `secret_report` · `layer_report` · `image_config` · `fix_plan` · `apply_fix` · `write_dockerignore` · `compare_reports` · `rule_catalog` · `explain_rule` · `overview`
- 규칙 **58종**(기반 4 · 사용자 4 · 비밀 9 · 컨텍스트 11 · 설치 13 · 레이어 3 · 실행 6 · 이미지 8) — 자동 수정은 **플래그 4종 + .dockerignore** 뿐
- 실측: 공개 Dockerfile **150개**(18개 저장소 · 지시어 2,519) → 주의 115 · 보류 24 · 통과 11 · 점수 중앙값 80 · **2.1ms/파일**
- hadolint 대조(7규칙): 88.0~99.3% 일치 — 어긋난 곳은 대부분 **heredoc RUN 안쪽**(hadolint 은 DL1000)
- 컨텍스트 36곳: **24.8MB → 11.6MB(53.4% 줄음)** · 비밀 이름 파일 4 → 0 · `.dockerignore` 있는 곳 8/36
- 이미지 5개: 레이어 다이제스트 **28/28 일치** · 지운 파일 1 · 5개 모두 root · **지운 .env 는 블롭에 그대로**
- 안전: 원본 불변(새 파일에만) · 값은 출력하지 않음(길이만) · 모르는 것은 통과로 바꾸지 않음

## Day 18 미리보기

```bash
cd day-18-ci-guard
pip install -e ".[dev]"
ci-guard check examples/pr-target-pwn.yml   # 0/100 · 보류 (exit 2)
ci-guard check examples/pr-before.yml       # 49/100 · 보류
ci-guard check examples/pr-after.yml        # 100/100 · 통과
ci-guard jobs examples/pr-before.yml        # 잡마다 권한·환경·시크릿
ci-guard uses examples/pr-before.yml        # 액션 고정 현황 (@v4 → 옮겨질 수 있음)
ci-guard inject examples/pr-target-pwn.yml  # 셸에 닿는 표현식의 출처·인용부호
ci-guard fix examples/fixable.yml --out fixable.min.yml   # 권한만, 새 파일에
ci-guard scan examples --sarif > ci.sarif   # GitHub code scanning 용
python tools/corpus_probe.py --dir corpus   # 공개 111개 실측
python tools/crosscheck.py --dir corpus     # 정규식 ↔ 파서
```

```text
pr-target-pwn.yml — PR labeler · 트리거 pull_request_target · 잡 1 · 단계 3 · 액션 2 (SHA 고정 0) · 시크릿 1곳

점수 0/100 · 판정 보류 · 규칙 62종 확인
막음 5 · 주의 4 · 참고 1

■ pr-target — pull_request_target 으로 돕니다
■ pr-target-secrets — PR 한 번에 시크릿이 보입니다 (시크릿 1곳: GITHUB_TOKEN)
■ pr-target-head — PR 머리를 그대로 받아 옵니다 (ref: ${{ github.event.pull_request.head.sha }})
■ inject-title — 제목이 셸로 들어갑니다 (줄 14)
■ inject-env-file — GITHUB_ENV 로 남의 글자 (줄 15, ${{ github.head_ref }})
▲ unpinned-tag — 태그로 고정 (@v4) · ▲ checkout-persist · ▲ permissions-missing
```

- 13개 툴: `open_workflow` · `check_workflow` · `find_problems` · `job_report` · `uses_report` · `injection_report` · `secret_report` · `rule_catalog` · `explain_rule` · `fix_plan` · `apply_fix` · `compare_workflows` · `overview`
- 규칙 **62종**(트리거 7 · 권한 8 · 공급 12 · 주입 11 · 셸 5 · 시크릿 6 · 산출물 4 · 러너 3 · 형식 6) — 규칙마다 **문제 아닌 때**(`fine_when`)
- 실측: 공개 워크플로 **111개**(잡 426 · 단계 2,649) · 액션 **1,351 중 SHA 고정 1,150 (85.1%)** · run 안 표현식 249곳 중 **남의 값이 셸로 155곳** · 판정 통과 32 / 주의 74 / 보류 5
- **정규식 ↔ 파서 교차검증**: `uses:` 1,419↔1,421 · 잡 424↔426(차이는 YAML 앵커와 잡 줄 주석) · 걸린 규칙 1,096건 줄 번호 어긋남 **0**
- 안전: 원본 불변(새 파일에만) · 고친 뒤 잡 구성·점수 재확인 · 액션 SHA 는 확인 없이 지어내지 않음 · SARIF 2.1.0
- 한계: 실행하지 않음 · 액션 내부 안 읽음 · 네트워크 없음 · 저장소 설정 모름 — **모르는 것을 통과로 바꾸지 않는다**

## Day 14 미리보기

```bash
cd day-14-dep-guard
pip install -e ".[dev]"
python -m dep_guard.fetch npm axios lodash --limit 40 --versions 0.21.4
dep-guard audit examples/portfolio-app/package.json      # 92/100 · 막음 (exit 2)
dep-guard check npm axios --spec 0.21.4
dep-guard upgrade npm axios 0.21.4                       # 0.28.0 (첫 수정) · 0.34.0 (같은 major)
dep-guard typosquat lodahs                               # lodash — 편집 거리 1
dep-guard license pypi ansible --allow GPL-3.0-or-later
python tools/probe_live.py                               # 살아 있는 API 실측
```

```text
매니페스트: examples/portfolio-app/package.json · npm · dev 2 · runtime 10

규칙 통과율 92/100 · 판정 막음 · 막음 3 · 주의 19 · 참고 21

설치 전에 고칠 것
  · axios 0.21.4 — HIGH GHSA-3g43-6gmg-66jw. axios Vulnerable to Credential Theft …
  · request 2.88.2 — 알려진 취약점 1건, 고친 버전이 없습니다 (MODERATE)

OSV × deps.dev — 9개 버전 조언 id 완전 일치 · 라이선스 12개 일치
인기 이름 255개 자기 점검 거짓 양성 0 · 심어 둔 오타 6/6
```

- 11개 툴: `read_manifest` · `audit` · `check_dependency` · `find_problems` · `license_policy` · `upgrade_path` · `typosquat_check` · `compare_versions` · `package_facts` · `rule_catalog` · `overview`
- 규칙 **46종**(라이선스 11 · 보안·버전 16 · 유지보수 8 · 공급망 8 · 매니페스트 3) — 규칙마다 **문제 아닌 때**(`fine_when`)
- **모르는 것을 통과로 바꾸지 않는다**: 스냅샷 없음 → 막음, OSV 미조회 → 주의
- 실측: 공개 패키지 **10종 1,900개 버전**(평균 90.9ms) · 예제 4종 판정 **92 / 97 / 99 / 82** · 오프라인 검사 **20~48ms**
- 읽기 전용 · 설치하지 않음 · 검사 중 네트워크 없음 · 코드 내용·lockfile·법률은 재지 않음

## Day 13 미리보기

```bash
cd day-13-tool-budget
pip install -e ".[dev]"
tool-budget surface examples/clean.json            # 툴 8개 · 923토큰 (창의 0.5%)
tool-budget check examples/bloated.json            # 54/100 · 보류 (exit 2)
tool-budget plan examples/bloated.json --strategy hybrid --k 8
tool-budget manifest examples/clean.json --strategy all | head -40
tool-budget drift examples/clean.json getProject response.json
python tools/corpus_probe.py                       # 공개 스펙 4종 실측
python tools/drift_live.py                         # 살아 있는 응답 3건 대조
```

```text
GitHub REST — 조작 1,281개
  전부 툴로:    1,281개 · 384,931토큰 — 200,000토큰 창의 192.5%
  auto(hybrid):    14개 ·  17,516토큰 — 22.0배 가벼움 · 덮은 조작 1,281 · 타입 남은 조작 12
  meta:             2개 ·  15,338토큰 — 타입 남은 조작 0 (action enum 이 1,281개 이름을 담는다)

Petstore 19 → 0.8% · Petstore v2 20 → 0.8% · Spotify 88 → 10.6% · GitHub 1,281 → 192.5%
```

- 11개 툴: `read_spec` · `search_endpoints` · `surface_report` · `find_problems` · `spec_check` · `plan_surface` · `tool_manifest` · `check_response` · `compare_plans` · `rule_catalog` · `overview`
- 규칙 45종(표면 16 · 이름 7 · 중복 7 · 계약 15), 규칙마다 **문제가 아닌 때**(`fine_when`)를 명시 — PATCH 본문, 작은 목록, 에러 공통 컴포넌트의 오판 가능성까지
- 실측: 공개 스펙 **4종**(OpenAPI 3.0 · 3.1 · Swagger 2.0) · 툴 정의 **1,408개**로 토큰 보정(4.438자/토큰) · 살아 있는 응답 **3건**(노드 761개) 중 **어긋난 자리 4곳**
- 예제: 깨끗한 스펙 **100/100 통과 · 걸린 규칙 0**, 나쁜 스펙 **54/100 보류 · 22종**
- 읽기 전용 · 스펙 파일 불변 · 요청을 보내지 않음 · 툴을 등록하지 않음(manifest 는 문자열)

## Day 12 미리보기

```bash
cd day-12-chart-guard
pip install -e ".[dev]"
chart-guard check examples/before.json         # 65/100 · 보류 (exit 2)
chart-guard distortion examples/before.json    # 화면 길이비 vs 실제 값 비율
chart-guard fix examples/before.json > /tmp/fixed.json
chart-guard check /tmp/fixed.json              # 100/100 · 통과
python tools/corpus_probe.py --dir <vega-lite>/examples/specs   # 공개 예제 820개 실측
python tools/render_check.py                   # 계산 vs matplotlib 픽셀 교차검증
```

```text
차트 검사 — 지역별 매출 (억원)

판정: 보류 (65/100) · 막음 1 · 주의 1 · 참고 4 · 규칙 41종 검사

숫자를 왜곡하는 것 (1)
  · 막대의 축을 0에서 자르지 않았다
    본 것: y축 하한 180 · 세종 210 → 서울 1,240 가 화면에서 35.33배, 실제 5.90배 (과장 6.0배)
    고치기: y축 하한을 0으로: 두 막대의 길이는 5.90배로 돌아간다(지금은 35.33배).

고치면 이렇게 바뀝니다
  · 축을 0으로 내리면 세종·서울 의 길이 비가 35.33배 → 5.90배가 됩니다
```

```text
공개 Vega-Lite 예제 820개:  읽음 665 · 판정 pass 534 · warn 129 · hold 2
  hold 2건은 둘 다 공식 듀얼축 예제 — 잡아야 할 것을 잡았다
  '0에서 시작한 차트를 잘렸다고 한' 거짓 양성 0
IBM 12개월 종가, y축 101:  85/100 · 보류 — "화면에서 101.10배, 실제 1.29배 (과장 78.6배)"
IBM 12개월 종가, y축 0:    100/100 · 통과 — 잃은 범주 0 · 잃은 값 0
```

- 10개 툴: `read_chart` · `describe_chart` · `distortion_report` · `find_problems` · `chart_check` · `fix_plan` · `alt_text` · `compare_charts` · `rule_catalog` · `overview`
- 규칙 41종(왜곡 12 · 형식 9 · 색 7 · 읽기 10 · 발행 3), 규칙마다 **문제가 아닌 때**(`fine_when`)를 명시
- 실측: 공개 예제 **820개 → 665개 판독** · matplotlib 렌더 픽셀과 **오차 1.90%(1px 양자화 허용 내)** · 실제 데이터 **IBM 12개월**
- 읽기 전용 · 스펙 파일 불변 · 차트를 그리지 않음 · 이미지 픽셀은 **읽지 않음**(한계 명시)

## Day 11 미리보기

```bash
cd day-11-publish-guard
pip install -e ".[dev]"
publish-guard check reels-day11.mp4 --caption instagram-caption.md --section auto
publish-guard rules            # 규칙 64종 (AI 글투 21종 포함)
python tools/audit.py --public samples/*.webm   # 릴스 10편 + 공개 표본 실측
```

```text
발행 전 검사 — reels-day11.mp4
  21.50초 · 1080×1920 (세로) · 30.00fps · h264 High · yuv420p
  소리: -15.1 LUFS (목표 -14.0 ±1.5) · 트루피크 -2.0 dBTP (한계 -1.0)
캡션: 11자 훅 · 1323자 전체 · 해시태그 5개

판정: 통과 (100/100)
  막음 0 · 주의 0 · 참고 1 · 상자 0개

플랫폼별
  YouTube Shorts: 통과 (100/100)
  Instagram Reels: 통과 (100/100)
  TikTok: 통과 (100/100)
```

```
Day 10 (test-radar):    30/100 · 보류   true-peak-over, caption-too-long ×2
Day 11 (publish-guard): 100/100 · 통과  상자 10개 · -15.1 LUFS · -2.0 dBTP
```

## Day 09 미리보기

```bash
cd day-09-log-triage
pip install -e ".[dev]"
log-triage read examples/api-after.log                    # 요약 + 상위 서명
log-triage compare examples/api-before.log examples/api-after.log
log-triage problems examples/messy-export.log             # 치명 있으면 exit 2
```

```text
↔ examples/api-before.log → examples/api-after.log
   창 30.0분 → 30.0분 · 레코드 1,429 → 1,448
   ERROR/CRITICAL 3 → 291 (0.1/분 → 9.7/분, 97.0배)
   새로 생김 2 · 사라짐 1 · 사라짐(드묾) 1 · 그대로 2
   + 새로 생김     0 → 291 (9.7/분)  PoolTimeoutError: could not get connection from pool <n> after <n>
   + 새로 생김     0 → 125 (4.2/분)  pool in_use=<n> wait_ms=<n>
   − 사라짐        3 →   0           ConnectionResetError: connection reset by peer
```

- 11개 툴: `read_logs` · `signature_report` · `rate_report` · `compare_logs` · `stack_report` · `timeline` · `find_text` · `redact_secrets` · `find_problems` · `rule_catalog` · `overview`
- 규칙 25종(시각·오프셋·레벨 표기·폭주·끊김·재시도·긴 줄·제어 문자·깨진 글자·비밀·개인정보…)
- 실측: 실제 공개 로그 **14종 28,000줄 → 26,357 레코드 · 버린 줄 0 · 파싱 717ms** (`tools/corpus_probe.py`)
- 읽기 전용 · 원본 불변 · 마스킹본은 새 파일 · **남은 비밀 0** 확인 · 판정 못 한 것은 결과에 표기

## Day 08 미리보기

```bash
cd day-08-sheet-guard
pip install -e ".[xlsx,dev]"
sheet-guard read examples/raw_population.csv        # 인코딩·머리글·열 요약
sheet-guard problems examples/raw_population.csv    # 규칙 위반 (치명 있으면 exit 2)
sheet-guard clean examples/raw_population.csv --out out/clean.csv
```

```text
📄 examples/raw_population.csv
   인코딩 CP949(확신 0.81) · 구분자 , · 48행 × 9열
   머리글 1줄, 앞머리 2줄 뺌
   판정: 치명 2 · 주의 9 · 참고 5

✅ 적용 완료 — 값 157칸 · 뺀 행 8개 · 격리 1행 · 새 열 면적_단위
🔍 정리 전 48행 → 정리 후 46행 · 짝지은 행 46 (95.8% 유지) · 값 손실 0
```

- 9개 툴: `read_table` · `profile_columns` · `find_problems` · `clean_plan` · `apply_plan` · `to_markdown` · `compare_tables` · `rule_catalog` · `overview`
- 규칙 35종(CP949·BOM·제목 줄·2줄 머리글·소계 행·앞자리 0·날짜 3종·천 단위 쉼표·값 안의 단위·전각 숫자·병합 칸·칸 밀림…)
- 실측: 행정안전부 주민등록 연령별 인구 **298행 × 79열** → 19,760칸 정리 · **값 손실 0** · 읽기 144ms
- 원본 불변 · `changes.csv` · 단위 열 보존 · 칸 밀린 행 격리 · 적용 뒤 `compare_tables` 로 대조

## Day 07 미리보기

```bash
cd day-07-migrate-guard
pip install -e ".[dev]"
migrate-guard summary examples/0012_add_email_verified.up.sql --baseline examples/schema.sql --rows examples/stats.json
migrate-guard rollout examples/0012_add_email_verified.up.sql --baseline examples/schema.sql --rows examples/stats.json
migrate-guard compare examples/0012_add_email_verified.up.sql examples/0012_add_email_verified.fixed.up.sql \
  --baseline examples/schema.sql --rows examples/stats.json
```

```text
# 0012_add_email_verified.up.sql
문장 8개 · 표 4개 · 판정 **보류** · 최대 잠금 12분 (events · ACCESS EXCLUSIVE)
- BEGIN…COMMIT 하나로 묶여 있음 → 락이 커밋까지 유지 (합계 13분)

치명: 3 → 0 · 심각: 8 → 0 · 락 유지 13분 → 0.02초 · 판정 보류 → 통과
```

- 9개 툴: `read_migration` · `list_statements` · `lock_report` · `risk_report` · `rollout_plan` · `rollback_plan` · `schema_change` · `compare_migrations` · `rule_catalog`
- 규칙 24종(조건 없는 UPDATE·휘발성 기본값 재작성·`SET NOT NULL` 스캔·트랜잭션 안 CONCURRENTLY·외래키 전체 검증…)
- 하는 일: 문장을 나누고(주석·문자열·`$$` 안의 `;` 무시) → PostgreSQL 락 모드와 비용을 붙이고 → 확장·백필·전환으로 다시 씀
- 실측: **실제 마이그레이션 241개 612문장**(mattermost) 예외 0 · 분류 밖 0 · SQLite 카탈로그 20컬럼 **불일치 0**
- 판정하지 않음: 실행 시간의 실측·지금 잡힌 락·복제 지연·데이터 분포(모델 가정을 결과에 명시)
- 자세한 설명: [day-07-migrate-guard/README.md](day-07-migrate-guard/README.md)

## Day 06 미리보기

```bash
cd day-06-plan-guard
pip install -e ".[dev]"
plan-guard risk examples/proposal-plan.json --fail-on 치명   # 판정 보류 · 치명 4 · 심각 2 (exit 2)
plan-guard risk examples/fixed-plan.json                     # 판정 통과 · 0건 (exit 0)
plan-guard compare examples/proposal-plan.json examples/fixed-plan.json
```

```text
판정 **보류** · 치명 4 · 심각 2 · 보통 0 · 참고 0 · 규칙 6종

**치명 · 관리 포트가 인터넷에 열림** — `aws_security_group.api`
- 근거: tcp · 22 · 열린 관리 포트 22(SSH) · 출처 0.0.0.0/0

**치명 · 데이터가 있는 리소스가 재생성됨** — `aws_db_instance.main`
- 근거: aws_db_instance · 재생성 · 바꾼 속성 storage_encrypted (데이터 리소스)

치명 4 → 0 · 사라지는 리소스 2 → 0 · 판정 보류 → 통과
```

- 9개 툴: `read_plan` · `list_changes` · `diff_resource` · `risk_report` · `apply_order` · `rollback_plan` · `compare_plans` · `redact_plan` · `rule_catalog`
- 규칙 15종(데이터 재생성·관리 포트 개방·공개 버킷·IAM `*`·암호화 끔·스냅샷 없이 삭제…) · **바뀐 것만** 잡는다
- 예제 plan 은 **terraform 1.9.8 이 실제로 계산**한 것 (state 는 스키마에 맞춰 만든 예제 — `examples/infra/README.md`)
- 같은 비밀번호가 plan 파일 **5곳**에 평문으로 있다 → `redact` 후 0회
- 판정하지 않음: 비용·apply 결과·drift·처음 보는 리소스 타입
- 자세한 설명: [day-06-plan-guard/README.md](day-06-plan-guard/README.md)

## Day 05 미리보기

```bash
cd day-05-design-spec
pip install -e ".[dev]"
design-spec audit examples/demo/before.json   # 0/100 · 위반 17건 · 규칙 12종
design-spec audit examples/demo/after.json    # 100/100 · 위반 0건
design-spec design-md examples/demo/after.json
```

```text
- 화면 1개 · 노드 34개 · 글자 14개 · 색 10종 · 크기 6단계 · 간격 값 7종 (기준 4px)
- 점수 **0/100** (심각) · 위반 **17건** (치명 6 · 심각 2 · 보통 9) · 규칙 12종

1. **contrast-text** 글자 대비 2.53:1 (필요 4.5:1) — 치명
   - `e12` Body > Card/Order > 금액 안내
     고치기: #6F7378 로 바꾸면 4.56:1
3. **touch-target** 누를 수 있는 요소가 250×32 — 최소 44×44 — 치명
```

- 8개 툴: `read_design` · `find_in_design` · `palette_report` · `scale_report` · `audit_design` · `fix_order` · `write_design_md` · `overview`
- 규칙 17종(글자 대비·터치 44·글자 겹침·넘침·간격 스케일·거의 같은 색·글자 단계·1px 어긋남…) · 점수는 **규칙 종류당 한 번**만 감점
- 색 역할 추정 · WCAG 대비 계산 · 기준 단위 추정 · **DESIGN.md 다섯 칸** 자동 작성
- 실측: 같은 화면을 고치자 0 → 100점, 색 10 → 6종, 크기 6 → 4단계, 반경 5 → 2종, 토큰 커버리지 40% → 100%
- 안전·정직: 그라디언트·이미지 위 대비와 `lineHeight: auto` 는 **판정하지 않는다고 말함**, 색 이름은 기하 규칙으로만
- 자세한 설명: [day-05-design-spec/README.md](day-05-design-spec/README.md)

## Day 04 미리보기

```bash
cd day-04-a11y-lens
pip install -e ".[dev]"
a11y-lens snapshot examples/demo/before.html --depth 3
a11y-lens audit    examples/demo/before.html --max-per-rule 2
a11y-lens verify   examples/demo/before.html --baseline demo --save   # 고치기 전
a11y-lens verify   examples/demo/after.html  --baseline demo          # 고친 뒤
```

```text
document "예제몰 – 로그인"
  heading "로그인" level=1 · ref=e4 · L14
  heading "회원" level=4 · ref=e5 · L15      ← h2 단계가 없다
  textbox type=email · ref=e6 · L17          ← 이름이 없다
```

- 7개 툴: `snapshot_page` · `find_in_snapshot` · `audit_page` · `audit_site` · `fix_plan` · `verify_fixes` · `overview`
- 규칙 20종(WCAG 2.2 A·AA) · 브라우저 없음 → **원본 줄 번호 + CSS 선택자** · CI 종료 코드
- 안전·정직: 색 대비·터치 크기·키보드 순서는 **판정하지 않는다고 말함**, JS 렌더링 없음, 점수는 규칙 종류 기준
- 실측: W3C 접근성 데모 0 → 96점, github.com/login 100점(거짓 양성 0), 정부24 1007요소 0.23초
- 자세한 설명: [day-04-a11y-lens/README.md](day-04-a11y-lens/README.md)

## Day 03 미리보기

```bash
cd day-03-deadline-clock
pip install -e ".[dev]"
deadline-clock add "공모전 제출" "내일 오후 6시"
deadline-clock add "해커톤 마감" "2026-11-21 18:00 UTC"
deadline-clock ls
```

```text
[등록] 해커톤 마감
  dl_357e75 · 2026-11-22(일) 03:00 KST · D-3 · 2일 17시간 남음
                     ↑ UTC 21일 18:00 = 한국 시간 22일 새벽 3시
```

- 6개 툴: `add_deadline` · `list_deadlines` · `deadline_status` · `mark_done` · `preview_when` · `overview`
- 안전: IANA 대소문자 엄격 · 서머타임 **두 번/없음**을 숨기지 않음 · 임의 SQL 없음 · 같은 마감 중복 차단
- 자세한 설명: [day-03-deadline-clock/README.md](day-03-deadline-clock/README.md)

## Day 02 미리보기

```bash
cd day-02-web-memo
pip install -e ".[dev]"
web-memo remember https://docs.example.com/changelog
web-memo remember https://docs.example.com/changelog   # 같은 내용 → "변경 없음"
web-memo changes  https://docs.example.com/changelog   # 바뀐 줄만
```

```markdown
# web-memo · PayFlow API 변경 이력
- 상태: 변경됨 · +4줄 / -2줄
- 이번 응답은 바뀐 부분만: 약 298 토큰 (전체 1,903 토큰 대신 1,605 토큰 절약)

## 바뀐 부분
@@ -117,7 +119,7 @@
- v2.3.0 — 결제 API 응답 필드 정리, 재시도 정책 문서화, 오류 코드 403 정비
+ v2.3.1 — 결제 API 응답 필드 정리(핫픽스), 재시도 정책 문서화, 오류 코드 403 정비
```

- 5개 툴: `remember_page` · `page_changes` · `recall` · `annotate` · `overview`
- 안전: robots.txt **longest-match**(직접 구현) · 사설망 차단(SSRF) · MIME/크기 상한 · JS 미실행
- 자세한 설명: [day-02-web-memo/README.md](day-02-web-memo/README.md)

## Day 01 미리보기

```bash
cd day-01-repo-context
pip install -e ".[dev]"
repo-context --root . pack repo_context --max-tokens 900
```

```markdown
# repo-context · `day-01-repo-context` / `repo_context`
> branch `main` · HEAD `...` · 커밋 5개 · 변경 0개

## 최근 커밋 …
## 핫 파일 (최근 20커밋에서 자주 바뀐 순) …
## TODO / FIXME …
```

- 4개 툴: `repo_overview` · `recent_changes` · `file_outline` · `context_pack`
- 안전: 샌드박스 경로 검증, 읽기 전용 git 허용 목록, `.env`/`*.pem` 차단
- 자세한 설명: [day-01-repo-context/README.md](day-01-repo-context/README.md)

## 라이선스

각 Day의 코드는 **MIT**. 참고한 원본 프로젝트의 라이선스는 해당 Day의 README에 표기합니다.
