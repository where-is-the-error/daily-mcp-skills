# 인스타 캡션 — Day 34 ics-guard

## 캡션 (그대로 복사)

캘린더 초대 — "매주 09:00"은 매주 같은 순간이 아닙니다.

서머타임이 끼면 현지 09:00은 그대로인데 UTC는 14:00Z → 13:00Z로 1시간 움직입니다.
반복 일정은 시각이 아니라 벽시계를 세기 때문입니다.

그래서 초대(.ics)를 보내기 전에 읽는 도구를 만들었습니다. 이름은 ics-guard.
규칙 110종 · 툴 20개. RFC 5545 파서 · RRULE 엔진 · VTIMEZONE 시간대를 직접 구현했습니다(런타임 의존성은 mcp 뿐).

무엇을 보나
· 줄·인코딩 — CRLF·BOM·75옥텟 접기(한글은 글자당 3옥텟)·제어 문자
· 컨테이너·컴포넌트 — VERSION·PRODID·UID·DTSTAMP·VALARM 위치
· 시각·종료 — DTEND와 DURATION 둘 다·DTEND<DTSTART·종일 DTEND는 제외 끝
· 시간대 — UTC(Z) 값에 TZID·모르는 TZID·VTIMEZONE 없음·떠 있는 시간·DST 구멍/겹침
· 반복 — COUNT와 UNTIL 둘 다·UNTIL 비UTC·BYDAY 숫자 위치·빈 결과·EXDATE/RDATE/RECURRENCE-ID
· 알림·초대·내용 — DISPLAY 설명·RELATED=END·mailto·외부 ATTACH

실측 (2026-12-20 · 공개 데이터, 저장소에는 안 넣음)
공개 .ics 324개 (icalendar · recurring-ical-events · ical.js 테스트 코퍼스)
→ VEVENT 6,241 · 반복 461 · VTIMEZONE 127 · DST를 넘어 UTC가 움직이는 반복 94 · 떠 있는 시간 19
→ 판정: 통과 10 · 주의 124 · 보류 190 · 파일당 중앙 0.36ms
독립 구현 대조 — icalendar 이벤트 수 6,212/6,212 · DTSTART UTC 5,222/5,222
python-dateutil 규칙 173/173 · recurring-ical-events 회차 236/236 · 불일치 0
Google 공개 휴일 피드 4개(1,309일정) → 통과 2 · 주의 2 (줄 75옥텟 초과)

고치는 건 새 파일에만
before 0/100 보류 → after 100/100 통과. BOM·LF·접기·TZID+Z·DTEND+DURATION·버전을 정규화하고
다시 재서 '회차 지문'(첫 회차·UTC 오프셋·개수)이 같은지 확인합니다. 원본 덮어쓰기 거부.
시각·반복 규칙은 도구가 바꾸지 않습니다.

판정하지 않는 것도 적어 둡니다. 받는 사람 캘린더 앱이 실제로 어떻게 보여 줄지,
떠 있는 시간·종일 정렬의 UTC 순간, VTIMEZONE 2100년 이후, 벤더 전용 반복,
초대 발송·수락은 보증하지 않습니다. 읽지 못한 것은 통과가 아닙니다.

초대 보내기 전에 한 번 재 보고 싶으면 저장해 두세요.
README에 CLI·MCP 붙이는 법·실측 표 다 있습니다.

#캘린더 #ICS #iCalendar #RFC5545 #MCP #ClaudeMCP #모델컨텍스트프로토콜 #개발자 #프로그래밍 #코딩 #서머타임 #타임존 #RRULE #데브툴 #자동화

## 업로드 체크리스트

- [ ] `reels-day34.mp4` (1080×1920 · 20.5초 · H.264 High + AAC 48kHz 스테레오 · 1.49MB · faststart)
- [ ] 커버: `reels-day34-poster.png`
- [ ] 캡션 위 블록 그대로 붙여넣기 (학교명·학교 해시태그 없음)
- [ ] 첫 프레임이 마지막 프레임과 같아 루프가 이어짐 (loop_gap 0.15)
- [ ] 음량 -15.2 LUFS · 트루피크 -3.1 dBFS · 앞뒤 무음 0
- [ ] Safe Zone: 상단 20%·하단 35%·우측 버튼 영역 밝은 픽셀 0 (최종 mp4 프레임 13장 확인)
