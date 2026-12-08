nginx location은 "먼저 쓴 것"이 이긴다고 생각하기 쉽다.
아니다. 종류와 길이가 고른다 — `=` → 가장 긴 prefix → `^~`면 정규식 금지 → 정규식은 쓴 순서대로.

Day 22 · nginx-guard
배포 전에 "이 요청이 어디로 가는지"를 계산하는 MCP를 만들었다.
설정은 건드리지 않고, server·location·upstream·넘기는 URI·실제로 붙는 헤더까지 보여 준다.

실제로 확인한 것들
· `location ~ ^/api/ { proxy_pass http://app/v1/; }` → nginx 1.26.3 기동 실패
· `location /files { alias /srv/www/files/; }` + `/files../secret.txt` → 200 SECRET
· server에 둔 add_header는 자식 location에 하나만 추가해도 전부 사라진다
· `add_header`는 `always` 없으면 404·500에서 빠진다
· `try_files $uri @missing` → 기동은 되고 요청은 500

공개 설정 40개(저장소 37곳, 지시어 1,286개)를 읽고 쟀다.
· add_header 상속으로 부모 헤더가 지워진 설정 11곳
· add_header에 always가 없는 자리 25곳
· HSTS 없는 TLS server 6곳

진짜 nginx 1.26.3을 띄워 15개 설정·39개 요청을 같은 입력으로 보내 대조했다 → 39/39 일치.
파서는 독립 구현 crossplane과 38/39 동일(템플릿 ${VAR} 1개 제외).
예제는 before 0/100 보류 → after 100/100 통과, 규칙 35개 해결.

규칙 66종 · MCP 툴 14개 · pytest 312.

한계도 적어 뒀다.
TLS는 규칙으로만 보고, map·if·변수는 아는 것만 계산한다. 모르는 변수는 "모른다"고 남긴다.

원본 2개는 설계만 참고했다.
· nginx/nginx-mcp-js (Apache-2.0) — 요청 속성으로 라우팅한다는 사고
· YawLabs/caddy-mcp (MIT) — 라우트 표를 방어적으로 읽고 바꾸기 전에 견주기

github.com/where-is-the-error/daily-mcp-skills/tree/main/day-22-nginx-guard

#nginx #MCP #서버 #리버스프록시 #보안 #백엔드 #개발 #1일1스킬 #파이썬
