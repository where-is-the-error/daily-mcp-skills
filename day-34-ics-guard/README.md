# ics-guard — 캘린더 초대를 보내기 전에, 이 반복이 실제로 언제인지 재는 MCP

> **Day 34** · [0xmortuex/icskit-mcp](https://github.com/0xmortuex/icskit-mcp) × [sickn33/agentic-awesome-skills `icalendar-recurrence-audit`](https://github.com/sickn33/agentic-awesome-skills/tree/main/skills/icalendar-recurrence-audit)

"매주 09:00"은 매주 같은 순간이 아닙니다. 서머타임이 끼면 현지 벽시계는 09:00 그대로인데
UTC는 14:00Z → 13:00Z로 움직입니다. ics-guard 는 `.ics` 하나를 열어 줄바꿈·접기·필수 속성·
DTEND/DURATION·시간대·VTIMEZONE·RRULE·알림·참석자를 재고, 회차를 창 안에서 **현지 벽시계로**
펼쳐 UTC 순간·취소·덮어쓰기·서머타임 이동을 확인합니다. 읽지 못한 것은 통과가 아니라 **보류**입니다.

```
invite-bad.ics · 544B · VEVENT 1 · 반복 1 · 시간대 1
점수 0/100 · 판정 보류 (막음 3 · 주의 4 · 참고 2)

■ [missing-version] VERSION 이 없다
■ [dtend-and-duration] DTEND 와 DURATION 이 둘 다 있다
■ [tzid-with-z] UTC(Z) 값에 TZID 를 붙였다
▲ [bare-lf] … ▲ [bom-present] … ▲ [line-over-75-octets] … ▲ [missing-prodid] …
  → ics-guard fix examples/before/invite-bad.ics --out examples/after/invite-good.ics
점수 0 → 100 · 판정 보류 → 통과 · 해결 9개 · 의미 보존(회차 지문): O · 남은 규칙 0개
```

## 원본 2개 (실제 공개 저장소)

| 원본 | 라이선스 | ★ | 최근 푸시 | 가져온 설계 |
|---|---|---|---|---|
| [0xmortuex/icskit-mcp](https://github.com/0xmortuex/icskit-mcp) | MIT | 0 | 2026-11-06 | **직접 만든 RFC 5545 파서·서머타임이 정확한 반복** — 달력 라이브러리 없이 `.ics` 안의 VTIMEZONE(Outlook 의 `W. Europe Standard Time` 같은 이름 포함)과 IANA 시간대를 함께 읽고, 09:00 현지 시각을 유지한 채 UTC 가 움직이게 펼친다. 쓰기는 "요청하지 않은 것은 바이트째 그대로" 두고 원본을 건드리지 않는다. MCP 로컬 전용 |
| [sickn33/agentic-awesome-skills `icalendar-recurrence-audit`](https://github.com/sickn33/agentic-awesome-skills/tree/main/skills/icalendar-recurrence-audit) | MIT (리포) | 52,146 | 2026-12-19 | **읽기 전용 오프라인 반복 감사** — RRULE·RDATE·EXDATE·RECURRENCE-ID 덮어쓰기·`STATUS:CANCELLED`·TZID DST 전환·floating·종일을 창(window)과 회차 상한(max_occurrences) 안에서 펼쳐 활성/취소를 나누고 `local_iso`·`utc_iso`·`truncated` 를 돌려준다. 모르면 구조화된 오류, 원본 바이트 불변, 유지되는 라이브러리(icalendar·recurring-ical-events·dateutil)를 독립 기준으로 대조 (스킬 저자 Koushik-Katkam, 2026-12-01 추가) |

두 원본의 **코드는 한 줄도 복사하지 않았습니다**(License 표기만 남김). 아이디어만 조합해
RFC 5545 content-line 파서(줄 접기·인용 파라미터·컴포넌트 트리), RRULE 엔진(YEARLY…SECONDLY ·
BY*·BYSETPOS·WKST), VTIMEZONE 전환표(tzinfo), 회차 펼치기를 직접 구현했습니다.
런타임 의존성은 `mcp` 뿐이고, 대조에 쓴 icalendar·recurring-ical-events·python-dateutil 은
`crosscheck` 선택 의존성입니다. (원본 icskit-mcp 는 Day 15 의 subtitle-mcp 와 저자가 같지만 **다른 저장소**입니다.)

## 무엇을 재는가 — 규칙 110종 (막음 47 · 주의 44 · 참고 19)

| 영역 | 규칙 수 | 예 |
|---|---:|---|
| 컨테이너 `container` | 9 | `no-vcalendar`(못 읽으면 보류) · `missing-version` · `missing-prodid` · `method-unknown` · `nested-vcalendar` |
| 줄·인코딩 `fold` | 11 | `bare-lf` · `bom-present` · `line-over-75-octets`(한글은 글자당 3옥텟) · `content-line-malformed` · `name-lowercase` |
| 컴포넌트 `component` | 12 | `missing-uid` · `duplicate-uid` · `missing-dtstart` · `orphan-valarm` · `component-unclosed` |
| 시각·종료 `time` | 10 | `dtend-and-duration` · `dtend-before-dtstart` · `date-type-mismatch` · `all-day-multiday`(DTEND 는 제외 끝) |
| 시간대 `timezone` | 15 | `tzid-with-z` · `tzid-unknown` · `tzid-without-vtimezone` · `floating-time` · `dst-gap-time` · `dst-ambiguous-time` · `dst-shift-in-series` |
| 반복 `recurrence` | 27 | `rrule-count-and-until` · `rrule-until-not-utc` · `rrule-byday-number-invalid` · `rrule-empty-result` · `rrule-unsynced-dtstart` · `exdate-type-mismatch` · `recurrence-id-orphan` |
| 알림 `alarm` | 11 | `valarm-display-needs-description` · `valarm-trigger-related-end-needs-duration` · `valarm-repeat-without-duration` |
| 초대·참석자 `attendee` | 9 | `organizer-not-mailto` · `attendee-email-invalid` · `method-request-without-attendee` · `cancel-without-sequence` |
| 내용·첨부 `content` | 6 | `attach-url` · `url-with-userinfo` · `geo-format-invalid` · `description-long` |

점수 100 에서 **막음 −25 · 주의 −8 · 참고 0**, 막음이 하나라도 있으면 **보류**, 주의만 있으면 **주의**, 아니면 **통과**.
모르는 TZID·읽지 못한 파일·빈 결과는 통과로 바꾸지 않습니다.

## 회차 펼치기 — 현지 벽시계로 세고, 창과 상한으로 묶는다

- **벽시계 반복**: `DTSTART;TZID=America/New_York:20260302T090000` 주간 반복 → 3/2 `09:00 -0500` = `14:00Z`,
  3/9 `09:00 -0400` = `13:00Z`. 현지 09:00 은 그대로이고 UTC 순간만 오프셋만큼 움직입니다.
  `UNTIL` 은 UTC(`…Z`)면 순간으로 비교합니다(DST 를 넘어도 정확).
- **VTIMEZONE 직접 해석**: 표준/일광절약 하위 컴포넌트의 DTSTART·TZOFFSETFROM/TO·RRULE·RDATE 로 2100년까지
  전환표를 만들어 `tzinfo` 처럼 씁니다. TZID 가 IANA 이름이면 그 전환이 정의되지 않은 이전 시각은
  IANA 역사를 씁니다. 봄 전진 구멍(없는 시각)과 가을 되돌림 겹침(두 번 있는 시각)을 구분해 보고합니다.
- **경계**: 창 `[window_start, window_end)` · 끝이 열린 구간. 회차는 400일 창 탐침(정적 감사)과
  `max_occurrences` 상한으로만 펼치고 상한에 걸리면 `truncated: true`. COUNT 가 없는 긴 창은 기간을 건너뛰어 빠르게.
- **분류**: 활성/취소(`STATUS:CANCELLED` 마스터·회차), `RECURRENCE-ID` 덮어쓰기(옮기기·취소), `EXDATE`
  (DATE 만 적힌 EXDATE 는 그 현지 날짜를 뺌)·`RDATE`(VALUE=PERIOD 는 시작만), 종일(DTEND 제외 끝, 없으면 1일),
  떠 있는 시간(UTC 순간 없음 — 창 비교는 UTC 벽시계).

## 고치기 — 기계적으로 고칠 수 있는 것만, 새 파일에만

`fix` 는 정규화 사본을 **새 `.ics`** 로 씁니다(원본 덮어쓰기 거부 · 이미 있는 파일 거부).
BOM 제거 · CRLF · 75옥텟 접기 · 빈 줄 제거 · 속성 이름 대문자 · UTC(Z)/DATE 값의 TZID 제거 ·
DTEND 가 있으면 DURATION 제거 · VERSION/PRODID 보충만 합니다. **시각·반복 규칙·참석자 값은 바꾸지 않습니다.**
쓴 파일을 곧바로 다시 재서 전/후 점수·해결·남은 규칙을 보고하고, 일정마다 '회차 지문'(UID·제목·DTSTART·DTEND·
상태·RRULE·400일 회차 수·UTC 오프셋·첫 회차)을 비교해 `의미 보존: O/X` 를 적습니다.
구조가 깨진 파일(`content-line-malformed`·미닫힘 컴포넌트·잘못된 UTF-8 등)은 거부합니다.

## MCP 툴 20개

`open_calendar` · `open_calendar_text` · `calendar_report` · `audit_calendar` · `structure_report` ·
`fold_report` · `time_report` · `timezone_report` · `recurrence_report` · `alarm_report` ·
`attendee_report` · `occurrences` · `event_detail` · `timezone_matrix` · `fix_plan` ·
`write_fixed_calendar` · `compare_calendars` · `rule_catalog` · `explain_rule` · `overview`

```json
{"mcpServers": {"ics-guard": {
  "command": "python", "args": ["-m", "ics_guard.server"],
  "env": {"ICS_GUARD_DIR": "/path/to/calendars"}}}}
```

`ICS_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않습니다.

## 설치 · 실행

```bash
cd day-34-ics-guard
pip install -e ".[crosscheck,dev]"        # crosscheck: icalendar · recurring-ical-events · python-dateutil (대조용)

ics-guard check examples/before/invite-bad.ics                 # 0/100 · 보류 (막음 3)
ics-guard fix   examples/before/invite-bad.ics --out /tmp/invite-good.ics   # → 100/100 · 통과
ics-guard occurrences examples/cases/dst-series.ics --from 2026-03-01 --to 2026-03-25
ics-guard occurrences examples/cases/cancelled-override.ics --from 2026-11-01 --to 2026-12-15
ics-guard zones examples/cases/dst-series.ics --zones UTC,Asia/Seoul,America/New_York,Europe/Berlin
ics-guard compare examples/before/invite-bad.ics examples/after/invite-good.ics
ics-guard scan ./inbox --json
ics-guard rules --group timezone
ics-guard explain rrule-until-not-utc
```

JSON 출력: `ics-guard check FILE --json`, `occurrences … --json`. 파이썬 API: `ics_guard.audit_file(path)`,
`ics_guard.audit_bytes(raw)`, `ics_guard.expand_calendar(parsed, resolver, ws, we, max_occurrences)`,
`ics_guard.fix.write_fixed_calendar(audit, out)`.

## 구조

```
ics_guard/
  model.py        Property·Component·TEXT 이스케이프
  parser.py       RFC 5545 content line 파서 — 물리 줄(옥텟·CRLF/LF/CR)·접기·인용 파라미터·트리·이슈
  values.py       DATE/DATE-TIME·DURATION·RRULE 파싱과 조합 제약(UNTIL UTC·숫자 BYDAY·BYSETPOS 등)
  recurrence.py   RRULE 엔진(YEARLY…SECONDLY·BY*·BYSETPOS·WKST·COUNT/UNTIL·기간 건너뛰기·상한)
  tz.py           VTIMEZONE 전환표 → tzinfo, IANA 해석, 벽시계의 구멍/겹침 분류
  events.py       VEVENT/VALARM 사실 추출 (시간대 분류·알람 문제·참석자·첨부)
  occurrences.py  회차 펼치기(창·상한·EXDATE/RDATE/덮어쓰기/취소), 시간대 매트릭스
  rules.py        규칙 110종(그룹 9 · 심각도 · 괜찮은 조건 · 할 일)
  audit.py        측정 → 규칙 → 점수·판정·증거
  fix.py          정규화 사본·회차 지문·전/후 비교
  report.py       글·JSON 보고서(모든 보고서 끝에 한계)
  cli.py          check·fix·occurrences·zones·compare·scan·rules·explain
  server.py       MCP 툴 20개
examples/         before(0/100) · after(100/100) · cases(dst-series·floating·cancelled-override)
tools/            corpus_probe.py · crosscheck.py (공개 코퍼스 — 저장소에 넣지 않음)
reels/            build_reels.py · build_audio.py · verify.py (릴스·커버·Safe Zone 검증)
```

## 테스트

```
pytest  →  602 passed (2.2초):
  rule_battery 222 · rules 115 · values 59 · recurrence 42 · parser 33 · occurrences 27 · fix 19 ·
  report 19 · tz 17 · server 16 · audit 15 · cli 12 · examples 6
  (server 는 in-memory + stdio 서브프로세스 MCP 둘 다)
```

- **규칙 배터리**: 110종 각각에 대해 그 규칙이 걸리는 달력 하나(222개 파라미터 테스트) + 깨끗한 달력은 걸리는 것 0.
- **RFC 5545 §3.8.5.3 워크드 예제**(23개)를 그대로 테스트합니다.
- **예제**: `examples/before/invite-bad.ics` (0/100 보류) → `fix` → `examples/after/invite-good.ics` 와 **바이트까지 같은** 정규화 파일이 다시 만들어지고 100/100 통과.

## 실측 (2026-12-20, `work/` 는 저장소에 넣지 않음)

### 1) 공개 `.ics` 코퍼스 324개 — `tools/corpus_probe.py`

[collective/icalendar](https://github.com/collective/icalendar) 168 · [niccokunzmann/python-recurring-ical-events](https://github.com/niccokunzmann/python-recurring-ical-events) 107 ·
[kewisch/ical.js](https://github.com/kewisch/ical.js) 49 의 테스트 `.ics` (일부는 일부러 깨진 픽스처).

| | 결과 |
|---|---|
| 파일 | **324개 · 2.67MB · 324/324 처리** · 파일당 중앙 **0.36ms** (전체 1.66초) |
| VEVENT | **6,241** · RRULE 있는 일정 461 · VTIMEZONE 127 |
| 서머타임을 넘어 UTC가 움직이는 반복 | **94개** · 떠 있는 시간 19 · 가을 되돌림 겹침 1 · 봄 전진 구멍 0 |
| 판정 | 통과 10 · 주의 124 · 보류 190 (테스트 픽스처라 깨진 파일이 많음) · 점수 중앙 59 |
| 자주 걸린 규칙 | `bare-lf` 211 · `missing-prodid` 102 · `missing-dtstamp` 99 · `empty-calendar` 96 · `missing-version` 88 · `line-over-75-octets` 39 · `tzid-without-vtimezone` 28 · `dst-shift-in-series` 25 · `floating-time` 12 · `rrule-until-not-utc` 2 · `dtend-and-duration` 2 |
| Google 공개 휴일 피드 4개 (kr·us·uk·de, 522KB) | **1,309일정 · 통과 2 · 주의 2** (`line-over-75-octets`) · 30.9ms/파일(큰 파일) |

### 2) 독립 구현 대조 — `tools/crosscheck.py`

| 기준 | 결과 |
|---|---|
| icalendar 7.x — VEVENT 개수 (파싱된 310파일; 14개는 icalendar 도 거부) | **310/310 파일 · 6,212/6,212 일정** |
| icalendar — DTSTART 의 UTC 순간 (aware 시각 일정) | **5,222/5,222 (100%) 일치** |
| python-dateutil — RRULE 규칙별 첫 30회차 (naive 벽시계) | **173/173 (100%) 일치** |
| recurring-ical-events — 400일 창의 활성 회차 (aware·RRULE) | **236/236 시리즈 완전 일치** (9개 제외: 다중 RRULE·DATE 타입 EXDATE 등) |
| 덮어쓰기 시리즈 96개 중 취소 회차 대조 | 1/1 일치 |

### 3) 예제 전/후 — `examples/`

| | before `invite-bad.ics` | after `invite-good.ics` |
|---|---|---|
| 점수·판정 | **0/100 · 보류** (막음 3 · 주의 4 · 참고 2) | **100/100 · 통과** (0 · 0 · 0) |
| 줄·인코딩 | UTF-8 BOM · LF만 15줄 · SUMMARY 157옥텟(안 접음) · 빈 줄 1 · 소문자 이름 3 | BOM 없음 · CRLF · 모든 줄 ≤75옥텟 접기 |
| 컨테이너 | VERSION·PRODID 없음 | `VERSION:2.0` · `PRODID:-//ics-guard//normalize 1.0//KO` |
| 시각 | `DTSTART;TZID=Asia/Seoul:20261214T060000Z` · `DTEND`+`DURATION:PT1H` | `DTSTART:20261214T060000Z` · DTEND 만 (1시간) |
| 의미 | 06:00Z = 15:00 KST 매주 월요일 6회 | **같은 회차 6개 · UTC 오프셋 0 · 첫 2026-12-14T06:00Z** — 회차 지문 동일 |

- `examples/cases/dst-series.ics`: 100/100 통과 + `dst-shift-in-series`(참고) — NY 09:00 반복이 3/2 `14:00Z` → 3/9 `13:00Z`.
- `examples/cases/floating.ics`: 84/100 주의 — `floating-time` · `floating-recurring` (서울 09:00 = 뉴욕 19:00).
- `examples/cases/cancelled-override.ics`: 100/100 통과 + `recurrence-id-cancelled`(참고) — EXDATE 1개 제외 · RDATE 1개 추가 ·
  덮어쓰기로 12시 이동 · 취소 1회차는 활성 5개에서 빠짐.

## 릴스

`reels-day34.mp4` (1080×1920 · 20.5초 · H.264 High + AAC 48kHz 스테레오 · 1.49MB · **-15.2 LUFS · -3.1 dBTP** ·
faststart · 앞뒤 무음 0 · Safe Zone 13프레임 밝은 픽셀 0 · loop_gap 0.15) · 커버 `reels-day34-poster.png` ·
캡션 `instagram-caption.md` (학교명 해시태그 없음).
훅 `"매주 09:00"은 / 같은 순간이 아니다` + 판정 0→100, 마지막 프레임이 첫 프레임과 이어지는 루프.

## 한계

- 파일 안의 글자만 봅니다. 받는 사람의 캘린더 앱이 실제로 어떻게 보여 줄지(구현 차이·캐시·동기화)는 보증하지 않습니다.
- 떠 있는 시간(floating)과 종일 정렬은 UTC 순간이 없어 창 비교를 UTC 벽시계로 합니다.
- VTIMEZONE 전환표는 2100년까지 펼치고 그 뒤는 마지막 오프셋을 씁니다. 파일이 일부 기간의 전환만 정의하면
  그 이전 시각은 TZID 가 IANA 이름일 때 IANA 역사를 쓰고, 아니면 첫 전환의 TZOFFSETFROM 을 씁니다.
- 벤더 전용 확장(Outlook/Google 전용 반복), 초대 발송·수락·회신, 화면 품질, 악성 첨부 내용은 판정하지 않습니다.
- 지난 날짜의 발생 회차 전체를 한 번에 세지는 않고, 창과 회차 상한 안에서만 펼칩니다.
- **읽지 못한 것은 통과가 아닙니다.**

## 라이선스

MIT. 원본 2개(icskit-mcp MIT · icalendar-recurrence-audit MIT)의 설계 아이디어만 사용했고 코드는 복사하지 않았습니다.
교차 확인에 쓴 icalendar(BSD-2-Clause)·recurring-ical-events(MIT)·python-dateutil(Apache-2.0 / BSD-3-Clause)과
코퍼스는 저장소에 포함하지 않습니다.
