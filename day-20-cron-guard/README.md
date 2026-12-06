# cron-guard — 캘린더에 넣기 전에, 이 cron 이 '실제로 언제 도는지' 센다

**공개 자료 2개에서 설계만 가져와 만든 새 MCP 서버 (Day 20).**
crontab·GitHub Actions 워크플로·표현 하나를 열어 **문법 · 의미 · 시각 · 실행 · 파일 · GitHub**을
규칙 **58종**으로 재고 **통과 / 주의 / 보류**로 판정합니다. 그리고 **다음 실행 · 한 해 달력 · 겹침**을
직접 계산해, 적힌 시각과 실제로 도는 날이 어떻게 다른지 보여 줍니다.

```text
$ cron-guard check examples/crontab.before

crontab.before — 사용자 crontab · 작업 8 · 표현 8 · TZ Asia/Seoul · 다음 2026-12-06T12:00:00+09:00

점수 22/100 · 판정 보류 · 규칙 58종 확인
막음 2 · 주의 6 · 참고 3

■ secret-in-command — 명령줄에 비밀 (줄 18) — 명령에 `ghp_` 모양의 값이 그대로 있습니다
■ six-fields — 6·7칸 (Quartz) (줄 15) — 칸이 6개입니다 — cron 은 5칸입니다
▲ dom-dow-or — 일과 요일은 AND가 아니라 OR (줄 9) — 일만 보면 1년 12회, 요일만 보면 52회인데
   지금은 1년 61회 돕니다
▲ dom-31 — 31일은 다섯 달에 없다 (줄 12) — 2·4·6·9·11월은 통째로 건너뜁니다
▲ crowd-minute — 같은 분에 여러 작업 — 가장 붐비는 때 12-07 04:00에 3개
```

```text
$ cron-guard check examples/crontab.after      # 고친 뒤
점수 98/100 · 판정 통과 (참고 1 — 실행 시간을 모르는 작업 5개)

$ cron-guard calendar examples/crontab.before --year 2027 --job "0 4 1"
0 4 1 * 1  매월 1일 또는 매주 월요일 04:00 — 2027년
  실행 61회 · 실행하는 날 61일 · 도는 달 12/12
  1월 ██████████·· 5
  ...
  일과 요일이 동시에 맞은 날 3일: 02-01, 03-01, 11-01
  가장 긴 공백: 7일 (01-04 → 01-11)

$ cron-guard explain "0 0 31 * *"
0 0 31 * *  →  매월 31일 00:00
다음 실행: 2026-12-31T00:00:00+09:00 (Asia/Seoul)
  ▲ dom-31 — 31일이 없는 2·4·6·9·11월은 통째로 건너뜁니다
```

---

## 왜 이 도구가 필요한가 (규칙의 근거)

1. **일(day-of-month)과 요일(day-of-week)을 둘 다 적으면 AND 가 아니라 OR 입니다.**
   `0 4 1 * 1` 은 "매월 1일이면서 월요일"이 아니라 **"매월 1일 또는 매주 월요일"** 입니다.
   2027년에는 12회 + 52회 − 겹친 3회 = **61일** 돕니다. 의도한 12일의 다섯 배입니다.
2. **`*/2` 같은 간격은 '제한'으로 보는 구현과 '별표'로 보는 구현이 갈립니다.**
   Vixie cron 은 `*` 로 시작하면 star 로 보고 요일과 AND, croniter 는 제한으로 보고 OR 입니다.
   이 도구는 Vixie 를 따르고, 그 사실을 아래 대조표에 적었습니다 — 한쪽이 틀린 게 아니라 **구현체가 다릅니다.**
3. **31일은 다섯 달에 없습니다.** `0 0 31 * *` 는 2·4·6·9·11월을 통째로 건너뛰어 1년에 7번입니다.
   월말 정산이 2월·4월에 조용히 사라집니다.
4. **2월 29일은 4년에 한 번, 2100년에는 없습니다.** 그레고리력의 100·400 규칙 때문입니다.
5. **6칸은 cron 이 아니라 Quartz(또는 robfig/cron)입니다.** 초 칸을 붙인 `0 0 9 * * *` 을
   cron 은 읽지 못합니다 — 이 시리즈의 원본 `jolks/mcp-cron` 도 **초 칸이 있는 6칸**을 씁니다.
6. **`#` 은 줄 맨 앞에서만 주석입니다.** `0 3 * * * /bin/backup.sh # 매일` 의 `# 매일` 은
   명령의 인자로 넘어갑니다. `crontab` 파일에서 흔한 실수입니다.
7. **첫 `%` 뒤는 명령이 아니라 표준입력입니다.** `date +%Y` 는 `date +` 만 실행합니다. `\%` 로 써야 합니다.
8. **GitHub Actions 의 schedule 은 항상 UTC 이고, 가장 짧은 간격이 5분입니다.**
   `0 9 * * *` 는 한국 시간 18:00 이고, `*/2 * * * *` 는 아예 예약되지 않습니다.
   저장소에 60일 활동이 없으면 schedule 이 꺼집니다.
9. **cron 은 앞 실행이 끝나기를 기다리지 않습니다.** 5분마다 도는 작업이 20분 걸리면
   동시에 4개가 돕니다 — `flock` 을 직접 걸지 않는 한.
10. **서머타임에는 없는 시각과 겹치는 시각이 생깁니다.** 02:30 은 봄에 사라지고, 01:30 은 가을에 두 번 있습니다.
    구현체마다 다르게 처리하므로, 이 도구는 **없는 시각은 건너뛰고 겹치는 시각은 한 번** 센다고 적었습니다.

## 원본 2개 (설계만 가져왔고 코드는 복사하지 않았다)

| # | 원본 | 무엇을 가져왔나 | 라이선스 | 규모 | 최근 푸시 |
|---|---|---|---|---|---|
| 1 | [PhialsBasement/scheduler-mcp](https://github.com/PhialsBasement/scheduler-mcp) | **예약을 '읽는 대상'으로 다루는 태도**: `list_tasks`·`get_task` 로 먼저 보고, `add_*` 로 종류를 나눠 받고, 실행 이력을 남긴다 | MIT | ★ 59 | 2025-07-24 |
| 2 | [jolks/mcp-cron](https://github.com/jolks/mcp-cron) | **작업 객체에 `lastRun`·`nextRun` 을 함께 담아** 다음 실행을 미리 보여 주는 방식 · `enabled` 로 켜고 끄는 상태 · **초 칸이 있는 6칸 cron(robfig/cron v3)** 이라는 사실 자체 | AGPL-3.0 | ★ 28 | 2026-09-04 |
| 참고 | [pallets-eco/croniter](https://github.com/pallets-eco/croniter) | **대조용 계산기** — 다음 실행을 독립 구현과 9,230쌍 비교하는 데만 씁니다. 배포물에 넣지 않습니다 | MIT | ★ 568 | 2026-12-04 |

> 원본 2개는 **MCP 서버**입니다. 검사 기준의 근거는 `man 5 crontab`(Vixie)·POSIX·GitHub Actions 문서·
> `zoneinfo` 입니다. 원본 코드는 한 줄도 쓰지 않았고, 라이선스는 각각 MIT·AGPL-3.0 임을 적어 둡니다.

## 재는 것 — 규칙 58종

| 영역 | 수 | 예 |
|---|---|---|
| 문법 | 17 | 6칸·`?`/`L`/`W`/`#`·범위 밖 값·`*/0`·거꾸로 된 범위·모르는 매크로·`\%` |
| 의미 | 7 | **일+요일 OR**·31일이 없는 달·2월 29일·영원히 안 도는 표현·매분 실행 |
| 시각 | 6 | UTC 표기·`CRON_TZ` 없음·서머타임 gap/fold·자정·정각 몰림 |
| 실행 | 11 | `@reboot` 뿐·출력이 메일로·상대 경로·명령줄 비밀·`sudo`·잠금 없음·실행 시간 ≥ 주기 |
| 파일 | 8 | 명령 뒤 `#`·중복 줄·20개 초과·빈 파일·CRLF·주석 처리된 일정·사용자 칸·`=` 공백 |
| GitHub | 9 | 5분 미만·UTC·`concurrency` 없음·60일 뒤 꺼짐·여러 schedule·`timeout` 없음·schedule 없음 |

규칙 하나에 **왜 문제인지 · 고치는 방법 · 근거**를 붙여 두고, `rule_catalog`·`explain_rule` 로 그 자리에서 꺼내 볼 수 있습니다.
이 도구는 **파일을 고치지 않습니다** — 대신 다음 실행·달력·겹침·`.ics` 로 "고치면 어떻게 달라지는지"를 보여 줍니다.

## 툴 14개

```text
open_crontab · open_workflow · open_expression
check · find_problems · next_runs · calendar_report · collision_report
compare_refs · export_ics
explain_expression · rule_catalog · explain_rule · overview
```

- **읽기**: `open_crontab`(사용자/시스템 자동 판별) · `open_workflow`(`on.schedule`) · `open_expression`
- **재기**: `check`(58종) · `find_problems` · `next_runs` · `calendar_report`(한 해) · `collision_report`(같은 분·실행 시간)
- **견주기**: `compare_refs`(전/후 30일) · `export_ics`(다음 실행을 **새 파일**로)
- **알아보기**: `explain_expression`(사람의 말 + UTC 환산) · `rule_catalog` · `explain_rule` · `overview`

## 실측 ①: 공개 워크플로 149개

`tools/fetch_corpus.py` 로 공개 저장소 15곳의 `.github` 만 얕게 받아, `on.schedule.cron` 을 모았습니다
(파일은 저장소에 넣지 않습니다).

| 항목 | 값 |
|---|---|
| 워크플로 | **149개** (schedule 이 있는 것) · cron **164개** · 고유 표현 **101개** |
| 분이 0 | **75개 (45.7%)** — 절반 가까이가 정각에 몰립니다 |
| `concurrency` 없음 | **70 / 149 (47.0%)** — schedule 은 지연될 수 있어 앞 실행과 겹칩니다 |
| schedule 2개 이상 | 12개 워크플로 |
| 5분 미만 간격 | 0개 (GitHub 이 거부하므로 당연합니다) |
| 일+요일 동시 지정 | 0개 · 31일 지정 0개 |
| 가장 많이 쓴 표현 | `매일 00:00` 12회 · `매일 07:00` 10회 · `매일 08:29` 8회 |

> 공개 워크플로는 **문법은 깨끗하고**(0건) **시각이 몰려 있습니다**(45.7%). 이 도구가 실제로 잡는 것은
> 문법 오류보다 **겹침과 시간대**입니다.

## 실측 ②: 공개 crontab 28개

`gh search code filename:crontab` 로 받은 31개 중, cron 문법이 아닌 문서·게임 서버 설정 3개를 빼고 셌습니다.

| 항목 | 값 |
|---|---|
| 파일 | **28개** · 작업 **162개** · `@reboot` 1개 |
| 문법 오류 | **0건** — 공개된 crontab 은 대체로 문법을 지킵니다 |
| 분이 0 | **65개 (40.1%)** |
| 일+요일 동시 지정 | 0개 · 31일 지정 0개 (`0 0 31 * *` 같은 줄은 공개된 파일에 없었습니다) |

## 실측 ③: croniter 와 9,230쌍 대조

`tools/crosscheck.py` — 공개 표현 164개 + 무작위 생성 300개, 각각 다음 20회를 같은 시작 시각에서 비교했습니다.

| 시간대 | 비교한 쌍 | 일치 | 표현 단위 일치 | 어긋난 까닭 |
|---|---|---|---|---|
| Asia/Seoul (서머타임 없음) | 9,230 | **8,792 (95.25%)** | **441 / 464** | 전부 `*/N` 일 칸 해석 차이 (23개) |
| America/New_York (있음) | 9,230 | **8,781 (95.14%)** | 440 / 464 | `*/N` 23개 + **서머타임 gap 1개** |

어긋난 자리는 **의도한 차이**였습니다.
- `* * */2 * 1` 같은 표현: 우리는 Vixie 처럼 `*/2` 를 star 로 보아 **요일과 AND**, croniter 는 제한으로 보아 **OR**.
  어느 쪽이 맞다기보다 **구현체가 다릅니다** — 그래서 도구가 그 사실을 `dom-dow-or` 규칙에 적습니다.
- `30 2 * * *` (뉴욕): 3월 8일 02:30 은 존재하지 않습니다. 우리는 **건너뛰고 다음 날**로,
  croniter 는 **03:00 으로 밀어서** 답합니다.

## 실측 ④: 예제 before → after

`tools/demo.py` — 같은 파일을 고치기 전/후로 재고, 앞으로 30일을 비교했습니다.

| | 전 | 후 |
|---|---|---|
| 점수·판정 | **22/100 · 보류** | **98/100 · 통과** |
| 막음 / 주의 | **2 / 6** | **0 / 0** |
| 2027년 `0 4 1 * 1` 실행일 | **61일** | 12일 (`0 4 1 * *`) |
| 앞으로 30일 실행 시각(분) | **1,693** | 1,088 |
| 같은 분에 시작하는 순간 (30일) | **302** | 68 |
| 최대 동시 실행 | **3** | 2 |

## 테스트

```text
$ python3 -m pytest
344 passed
```

`in-memory MCP` + **`stdio` 서브프로세스 MCP** 둘 다 붙여서 확인하고,
규칙 58종 전부에 **걸린 예**를 짝지어 두었습니다 (`test_rules.py::TestCoverage` 가
예가 없는 규칙을 실패로 만듭니다). 대표 규칙에는 **안 걸리는 예**도 함께 두었습니다.

- 표현 읽기: 칸·이름·범위·간격(`5/15` = 5,20,35,50)·`*/0`·6칸·Quartz 기호·매크로·`@reboot`
- 실행 시각: 일+요일 OR(61일)·31일(5개월 빠짐)·2월 29일·2100년·서머타임 gap/fold·다음 실행의 '초과' 조건
- 파일: 환경변수·`CRON_TZ`·`# duration:`·`%`(stdin)·시스템 crontab 의 사용자 칸·6칸 줄 추정·CRLF·`=` 공백
- 겹침: 같은 분 3개·실행 시간 20분/주기 5분 → 동시 4개·쌍 겹침·시간 모르는 작업은 세지 않음
- 내보내기: UTC 변환·이스케이프·`# duration` 으로 DTEND·**있는 파일은 덮어쓰지 않음**

## 한계 (모르는 것은 통과로 바꾸지 않는다)

- **cron 을 실제로 돌려 보지 않습니다.** 시각을 계산할 뿐입니다.
- **서버의 시간대와 cron 구현체를 모릅니다.** `CRON_TZ` 가 없으면 서버 기본값을 가정하고, 그 사실을 규칙으로 알립니다.
  같은 표현도 DST 에서 구현체마다 다르게 돕니다 — 우리 선택(건너뛰기·한 번)은 README 에 적었습니다.
- **작업의 실제 실행 시간을 모릅니다.** `# duration: 45m` 주석이 있을 때만 겹침을 셉니다.
- **이 파일 안에서만 겹침을 봅니다.** 다른 서버·다른 crontab 과의 충돌은 모릅니다.
- **GitHub Actions 의 실제 실행 지연·비활성 여부는 모릅니다.** API 를 부르지 않습니다.
- **사용자 crontab 과 시스템 crontab 을 경로로 가릅니다.** 경로가 다르면 `system=yes/no` 로 지정해야 합니다.
- 6칸 줄은 **여섯 번째 칸이 값처럼 생겼을 때만** 추정합니다 — 애매한 줄은 5칸으로 읽습니다.

## 설치

```bash
cd day-20-cron-guard
pip install -e ".[dev]"

cron-guard check examples/crontab.before
cron-guard next examples/crontab.after --count 3
cron-guard calendar examples/crontab.before --year 2027 --job "0 4 1"
cron-guard collisions examples/crontab.before --days 30
cron-guard compare examples/crontab.before examples/crontab.after
cron-guard explain "0 0 1 * 1"
cron-guard workflow .github/workflows/nightly.yml
cron-guard ics examples/crontab.after --out runs.ics
cron-guard rules --area 의미
```

종료 코드: **0 통과 · 1 주의 · 2 보류** (셸에서 바로 쓰도록).

MCP 서버로:

```json
{"mcpServers": {"cron-guard": {
  "command": "python", "args": ["-m", "cron_guard.server"],
  "env": {"CRON_GUARD_DIR": "/path/to/repo"}}}}
```

## 실측 스크립트 (저장소에 데이터는 넣지 않습니다)

```bash
pip install croniter               # crosscheck 의 대조용 (배포물 의존성 아님)
python3 tools/fetch_corpus.py      # 공개 저장소에서 워크플로·crontab 만 받아 옴
python3 tools/corpus_probe.py      # 164개 표현·28개 파일을 재고 통계
python3 tools/crosscheck.py        # croniter 와 9,230쌍 대조 (croniter 는 대조용)
python3 tools/demo.py              # before → after, 달력, 겹침
```

## 파일

```text
cron_guard/
  cron.py        표현 → 칸·값·매크로 (Vixie 의미론) · 다음 실행 · 달력 · 사람의 말
  crontab.py     crontab → 환경변수·주석·실행 시간·`%`·사용자 칸
  workflow.py    GitHub Actions → on.schedule · concurrency · jobs
  calendar.py    한 해 달력에서 도는 날·빈 달·가장 긴 공백
  collision.py   같은 분에 시작하는 작업 · 실행 시간이 겹치는 구간
  rules.py       규칙 58종과 검사
  audit.py       점수·판정·전후 비교
  report.py      사람이 읽는 글 · JSON
  ics.py         다음 실행 → .ics (새 파일에만)
  server.py      MCP 14툴 (stdio)          cli.py  CLI
tests/           344 passed (in-memory · stdio MCP 포함)
examples/        crontab.before · crontab.after · nightly.before.yml · nightly.after.yml
reels/           build_reels.py · build_audio.py · verify.py · fonts
reels-day20.mp4  1080×1920 · 20.5초 · H.264 High + AAC 48kHz · 직접 합성한 사운드
```

MIT License.
