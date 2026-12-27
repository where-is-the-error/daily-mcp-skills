# examples — before(0/100 보류) → after(100/100 통과)

같은 서비스(`api`·`infra` 팀)의 규칙·Alertmanager 설정을 두 벌로 둡니다. 모든 값은 예제용입니다.

| 파일 | 무엇 |
|---|---|
| `rules.yml` | 규칙 그룹 — 녹화 규칙(`api-recording`)과 알림 규칙(`api-alerts`·`node-alerts`) |
| `alertmanager.yml` | 라우트 트리·수신자·억제 규칙·시간 간격 |
| `alerts.yaml` | 시뮬레이션용 알림 4개(라벨·상태) |
| `silences.yaml` | 침묵 1개 (정기 점검, `policy.now` 에서 활성) |
| `policy.yaml` | 기준 — scrape 15s · eval 1m · now `2026-12-26T00:00:00Z` · 요구 라벨 `team` · 요구 주석 `runbook_url` · 금지 수신자 `blackhole` · 최대 `for` 2h · severity 별 최소 `for`(critical 2m·warning 1m) |

## before 가 일부러 가진 문제 (규칙 127종 · 막음 61 · 주의 122 · 참고 103)

- **파일·그룹** — 최상위 `defaults`(모르는 키) · `summary` 중복 키 · 그룹 `api-alerts` 두 번 · `limit: 0` ·
  `query_offset: -5m` · `concurrency`(VictoriaMetrics 필드) · `partial_response_strategy: ignore` · 잘못된 그룹 라벨 ·
  `interval: 0s` 인 빈 그룹
- **규칙·식** — `high_error_rate`(이름 형식) · `for: 300`(단위 없음) · `alertname` 라벨 · `severity: ""` ·
  괄호/문자열/대괄호/중괄호/토큰/함수/인자/기간 오류 11종 · RE2 lookahead · 빈 선택자 `{job=~".*"}` · 스칼라 비교 ·
  집합 연산에 스칼라 · `rate()` 에 벡터 · `topk` · `offset` · `label_replace` · step 없는 서브쿼리 · 게이지에 `rate()` ·
  창 30s(4×15s 미만) · `histogram_quantile` 에 `le` 없음·분위수 95·`_bucket` 아님 · 그룹 없는 집계 · `sum(x > 0)` 거르기 ·
  충돌·중복 매처 · `for: 0s`·30s·`for` 없음 · `keep_firing_for` 오류·짧음 · 녹화 규칙 `for`·`bad_record_name`·스칼라 식 ·
  뒤쪽 녹화 규칙 참조 · 순환(`cycle:a`↔`cycle:b`) · `alert`+`record` 둘 다 · 둘 다 없음 · 같은 이름 다른 식 · 중복 규칙
- **템플릿** — `labels.value: "{{ $value }}"` · `labels.env` 의 `if` 제어문 · `$labels.job` 이 없는 집계에서 참조 ·
  `$label.job` · `$extra` · `{{ }}` · 닫히지 않은 `{{` · `humanizeSeconds`(없는 함수) · `query` 함수
- **Alertmanager** — `resolve_timeout: 5x` · 루트 매처 · 9개 라우트: 예전 `match` · `continue` · 정의 안 된
  `mute_time_intervals` · 매처 없는 자식 · 비어 있는 `group_by` · `=~".*"` · RE2 lookahead · 매처 문법 오류 ·
  `repeat < group` · `group_wait > group_interval` · 금지 수신자 `blackhole` · 모르는 필드 · 수신자 중복 `default` ·
  빈 수신자 `slack` · `url` 없는 webhook · `not a url` · `http://` webhook · Slack 웹훅 토큰 평문 · `api_url` 없는 slack ·
  email `to` 없음·SMTP 없음 · `send_resolved: 'yes'`(형 오류) · `slack_config`(오타 키) · 억제 `equal` 오류·target 없음·
  예전 `source_match` · source=target · 시간 간격 중복·`25:00`·`funday` · `templates` 문자열
- **시뮬레이션** — 중복 알림 · `alertname` 없는 알림 · 매핑 아닌 알림 · 어느 라우트에도 안 맞는 알림(루트 매처) ·
  침묵 매처 없음·뒤집힌 시각·만료·예정·7일 초과·만든 사람 없음 · DiskFull 이 침묵되고 NodeDown 에 억제됨

## after (막음 0 · 주의 0 · 참고 3)

- 녹화 규칙 4개(`job:http_requests:rate5m` 등)를 먼저 정의하고 알림이 그 이름을 참조합니다. 알림 5개 모두
  `for` ≥ 2m(주기 1m 의 배수) · `severity` · `team`(그룹 라벨) · `summary` · `description` · `runbook_url` · `dashboard`.
- `histogram_quantile(0.95, sum by (le, job) (rate(…_bucket[5m])))` · `absent(up{job="api"})` ·
  `{{ $value | humanizePercentage }}` / `humanizeDuration`.
- 라우트: 루트 `default`(매처 없음) → `severity="critical"` → `pager`(continue) → 자식 `team="api"` → `api-team`,
  `severity=~"warning|info"` → `slack`. `api_url_file` 로 비밀을 파일에. 억제 `critical → warning` · `equal: [job]`.
- 시뮬레이션: HighLatency→api-team · HighErrorRate→slack(억제 ← HighLatency) · NodeDown→pager ·
  HostDiskFull→slack(억제 ← NodeDown). 침묵 `s-maint-1` 은 지금 활성이지만 이 알림들에는 맞지 않습니다.
- 남는 참고 3건: `am-route-continue`(의도) · `sim-alert-inhibited` ×2(의도).

## 실행

```bash
cd day-41-alert-guard
python -m alert_guard.cli check examples/before --grouped --limit 40   # 0/100 · 보류
python -m alert_guard.cli check examples/after                         # 100/100 · 통과 (참고 3)
python -m alert_guard.cli check examples/before --simulate --routes
python -m alert_guard.cli check examples/before --plan --verification

# 자동 수정본을 새 파일로 (원본 불변)
python -m alert_guard.cli fix examples/before/rules.yml --out /tmp/rules-fixed.yml        # 4곳 · 막음 61→56
python -m alert_guard.cli fix examples/before/alertmanager.yml --out /tmp/am-fixed.yml    # 2곳 · 참고 103→101
```

`promtool check rules examples/after/rules.yml` → `SUCCESS: 9 rules found` ·
`amtool check-config examples/after/alertmanager.yml` → `SUCCESS` ·
`amtool config routes test` 의 수신자(api-team·slack·pager·slack)가 시뮬레이션과 같습니다.
`before` 는 promtool·amtool 둘 다에서 거부됩니다.
