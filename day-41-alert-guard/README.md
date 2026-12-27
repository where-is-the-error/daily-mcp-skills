# alert-guard — Prometheus 규칙·Alertmanager 설정을 붙이기 전에, 알림이 울리기 전에 읽는 MCP

> **Day 41** · [prometheus/prometheus-mcp](https://github.com/prometheus/prometheus-mcp) × [VictoriaMetrics/skills `victoriametrics-rules` 스킬](https://github.com/VictoriaMetrics/skills/tree/main/plugins/query/skills/victoriametrics-rules)

규칙 파일이 **읽히는 것**과 **알림이 제대로 오는 것**은 다릅니다. `promtool check rules` 가 통과해도
`sum(rate(x[30s]))` 는 scrape 간격 15초에서 표본이 두 개 안 모여 표본 경계마다 0 이 되고,
`labels: {value: "{{ $value }}"}` 는 값이 바뀔 때마다 **새 알림**을 만들어 `for` 가 영영 끝나지 않습니다.
`histogram_quantile` 에 `le` 가 남지 않으면 전부 NaN 이고, `alertname` 을 `labels` 에 적으면 조용히 덮입니다.
Alertmanager 는 더 어렵습니다 — 루트 라우트에 매처를 두면 설정이 거부되고, 자식이 맞으면 부모 `receiver`
는 쓰이지 않으며, `continue: true` 는 **형제** 라우트로 넘어가고, source·target 양쪽에 맞는 알림은 서로를
억제하지 않습니다.

alert-guard 는 규칙 YAML · Alertmanager 설정 · 알림 목록 · 침묵 목록 · 기준(policy) 한 묶음을
**네트워크·실행 없이** 읽어, PromQL 을 직접 파싱하고, Alertmanager `route.go`·`inhibit.go` 규칙 그대로
라우팅·억제·침묵을 계산하고, 규칙 **207종**으로 점수·판정(통과/주의/보류)을 냅니다. 확인하지 못한 것
(다른 파일의 녹화 규칙 등)은 통과가 아니라 **확인(hold)** 으로 남깁니다. 뜻이 보존되는 자동 수정만
**새 파일에** 쓰고 다시 읽어 채점합니다.

```
$ alert-guard check examples/before --limit 8
규칙 파일 1개 · 그룹 3 · 규칙 52 · Alertmanager: 라우트 9 · 수신자 8 · 억제 4 · 시간 간격 2 · 알림 8개 · 침묵 6개
점수 0/100 · 판정 보류 (막음 61 · 주의 122 · 참고 103 · 확인 0)
  [bundle-yaml-duplicate-key] `summary` (줄 23) (rules.yml)
  [group-name-duplicate] `api-alerts` (rules.yml · 그룹 api-alerts (줄 389))
  [template-value-in-label] labels.value: labels 에 `$value` (rules.yml · 그룹 api-alerts · alert high_error_rate (줄 15))
  [expr-empty-selector] 선택자의 모든 매처가 빈 값을 맞힌다 … (rules.yml · 그룹 api-alerts · alert EmptyMatcher (줄 83))
  [am-root-route-matchers] 루트 라우트에 매처가 있다 (alertmanager.yml · route …)
  [sim-route-unmatched] 맞는 라우트가 없다 (alert[3] DiskFull)
  …

$ alert-guard check examples/after
규칙 파일 1개 · 그룹 3 · 규칙 9 · Alertmanager: 라우트 4 · 수신자 4 · 억제 1 · 시간 간격 1 · 알림 4개 · 침묵 1개
점수 100/100 · 판정 통과 (막음 0 · 주의 0 · 참고 3 · 확인 0)
```

(점수는 `100 − 막음×25 − 주의×8`, 0 아래로 안 내려갑니다. `before` 는 막음 61건이라 0/100 입니다.)

## 원본 2개 (실제 공개 저장소, 2026-12-27 확인)

| 원본 | 라이선스 | ★ | 최근 푸시 | 가져온 설계 |
|---|---|---|---:|---|
| [prometheus/prometheus-mcp](https://github.com/prometheus/prometheus-mcp) (MCP 서버, Go) | Apache-2.0 | 166 | 2026-12-22 | **읽기만 하는 규칙·알림 도구** — `list_rules`·`list_alerts`·`tsdb_stats` 로 규칙 그룹·평가 health·발화 상태를 먼저 읽는다 → `list_rules`·`rule_report`·`simulate`. 서버에 심긴 **`review-prometheus-rules` 런북**의 관점: 규칙 health·항상 빈 규칙·녹화 규칙 후보·증상 기반 알림·`for` 와 탐지 속도의 균형·`summary`/`description`/런북 채우기·**`level:metric:operations` 이름 규칙**·`promtool` 로 검증 → 규칙 207종의 `rule-*`·`record-*` 절반과 `verification_plan`. 위험한 툴은 기본 꺼 둔다(다른 날 MCP 들과 같은 \"작은 읽기 툴\" 원칙) → 이 도구에는 쓰기·실행 툴이 없다. |
| [VictoriaMetrics/skills `victoriametrics-rules` 스킬](https://github.com/VictoriaMetrics/skills/tree/main/plugins/query/skills/victoriametrics-rules) (SKILL.md + references) | Apache-2.0 | 66 | 2026-12-16 | **규칙을 쓰기 전에 확인하는 순서** — ① 식을 먼저 돌려 빈 결과가 아닌지(빈 식은 영영 안 울린다), ② **임계치를 식 안에** 넣는다, ③ **`labels` 에 `$value` 금지** (값마다 새 알림 → `for` 안 쌓임), ④ 모든 알림에 `dashboard` 주석(라벨을 URL 에), ⑤ `health`·`lastError` 를 `state` 와 함께 본다, ⑥ `for`·`keep_firing_for` 는 \"조건이 참인 동안 유지/사라진 뒤 유지\", ⑦ `ALERTS`·`ALERTS_FOR_STATE` 로 이력·재발견 · `promtool`/`vmalert -dryRun` 로 검증 → `expr-no-comparison`·`template-value-in-label`·`rule-dashboard-missing`·`rule-for-shorter-than-interval`·`verification_plan`·`expr-absent-plain`. |

두 원본의 **코드는 한 줄도 복사하지 않았습니다**(라이선스 표기만). PromQL 렉서·파서·타입 검사, YAML
로더(중복 키·줄 번호), 템플릿 검사, Alertmanager 매처·라우트·억제·침묵, 고치기, 보고서를 직접
구현했습니다. 런타임 의존성은 `mcp` 와 `PyYAML` 뿐입니다(`pytest` 는 개발용, `promtool`·`amtool`·
`alertmanager` 는 대조용 바이너리).

## 무엇을 재는가 — 규칙 207종 (막음 109 · 주의 61 · 참고 36 · 확인 1)

| 영역 | 규칙 수 | 예 |
|---|---:|---|
| 파일·문법 `bundle` | 16 | 빈 파일 · 탭 들여쓰기 · **중복 YAML 키(마지막 값이 이김)** · BOM · 1MB 초과 · **모르는 최상위 키(Prometheus 는 엄격히 거부)** · `groups` 없음 · PrometheusRule CRD 통째로 |
| 규칙 그룹 `group` | 15 | 같은 파일 **그룹 이름 중복(promtool 거부)** · `interval` 파싱/0/15초 미만 · `limit` 0 · 그룹 labels · **음수 `query_offset`(거부)** · `concurrency` 같은 모르는 필드(**막음**) · `partial_response_strategy` |
| 규칙 공통 `rule` | 39 | `alert`+`record` 둘 다/둘 다 없음 · 이름 PascalCase · **녹화 규칙의 `for`·`keep_firing_for`(promtool 거부)** · 예약 라벨 `alertname`·`__name__`·`alertstate` · **중복 규칙(promtool duplicate-rules 와 같은 기준: 이름+그룹·규칙 라벨)** · 같은 알림 이름 다른 식 · `for` 없음/0/주기보다 짧음/배수 아님/24시간 초과 · `keep_firing_for` 짧음 · `severity` 없음/빈 값 · `summary`·`description`·`runbook_url`·`dashboard` 없음 |
| PromQL 식 `expr` | 39 | 파싱 실패 11종(괄호·중괄호·대괄호·문자열·토큰·EOF·**모르는 함수**·인자 개수·**인자 종류**·정규식·기간) · **RE2 가 싫어하는 lookahead·역참조** · 스칼라 비교 `bool` 누락 · 집합 연산에 스칼라 · **빈 값을 맞히는 선택자**(`{job=~".*"}`) · 같은 라벨 매처 중복/충돌 · 비교 없는 알림식 · `sum(x > 0)` 거르기 · **게이지에 `rate()`** · 창 < scrape / < 2×scrape / < 4×scrape · 긴 `irate` · 맨 `absent()` · `absent_over_time` 짧은 창 · **`histogram_quantile` 에 `le` 없음** · 분위수 위치 수 · `_bucket` 아님 · 그룹 없는 집계 · `offset`·`@` · `topk` · `label_replace` · step 없는 서브쿼리 |
| 템플릿 `template` | 12 | `{{` 닫힘 · 빈 템플릿 · **`labels` 안 `$value`** · 식이 안 만드는 `$labels.X` · `$label.`·`$labels.foo-bar` · 모르는 변수 · `if`/`range`/`end` 짝 · **Prometheus 에 없는 템플릿 함수(막음 — promtool 거부)** · `query` 함수 · `$value` 에 humanize 없음 · 라벨 안 제어문 · 500자 초과 주석 |
| 녹화 규칙 의존 `record` | 6 | 스칼라 식 · **같은 그룹 뒤쪽 녹화 규칙 참조(1주기 늦은 값)** · **이 묶음에 정의가 없는 녹화 규칙(확인·hold)** · 안 쓰는 녹화 규칙 · **순환** · 알림과 같은 식 |
| Alertmanager 설정 `am_route` | 52 | 루트 receiver 없음/매처 있음/시간 간격(go 코드 그대로) · 수신자 중복·정의 안 됨·연동 없음·**모르는 필드(막음)** · **telegram `chat_id` 문자열 같은 필드 형 오류(막음)** · webhook url 없음/형식/`http://` · **URL 안 비밀(긴 토큰 경로·`token=`·`user:pass@`, 값은 가림)** · slack `api_url` 없음 · email `to`·SMTP 없음 · 매처 문법/정규식/RE2 · `=~".*"` · **예전 `match`/`match_re`** · `group_by` 잘못/중복/`...` 혼용/빈 목록/`alertname` 없음 · 기간 파싱/0/`repeat`<`group`/`group_wait`>`group_interval` · 자식 매처 없음 · `continue` · 깊이 · 시간 간격 미정의 · 시간 간격 중복/형식 · 억제 source·target 없음 · `equal` 이름 · **source=target** · 예전 `source_match*` · `resolve_timeout` · `templates` |
| 시뮬레이션 `am_sim` | 19 | 알림 목록 형식/`alertname` 없음/중복 · **어느 라우트에도 안 맞음(막음)** · 기본 수신자로 · `continue` 로 여러 수신자 · 묶음 라벨 없음 · 침묵 형식/빈 매처(**모두 침묵**)/뒤집힌 시각/만료/예정/7일 초과/만든 사람 없음 · **알림이 침묵됨·억제됨** · **source·target 양쪽에 맞는 알림 class** |
| 기준·옵션 `policy` | 9 | scrape·evaluation 간격 파싱 · **scrape 간격 기본 15초 가정 명시** · 요구 라벨/주석 · **금지 수신자** · severity 별 최소 `for` · 최대 `for` · `now` 고정 안 함 |

막음이나 확인이 하나라도 있으면 **보류**, 주의만 있으면 **주의**, 아니면 **통과**.
카탈로그 밖·묶음 밖·확인 못 한 것은 통과로 바꾸지 않습니다.

## 어떻게 읽는가

- **PromQL** — 직접 쓴 렉서·Pratt 파서로 식을 AST 로 읽습니다: 벡터 선택자(따옴표 UTF-8 메트릭 이름·매처 4종),
  행렬 선택자·서브쿼리(`[1h:5m]`), `offset`·`@`(선택자·범위·서브쿼리), 함수 **83종**(인자 개수·종류: 범위 벡터·
  벡터·스칼라·문자열, 실험 함수 표시), 집계 14종(`by`/`without` 앞뒤 어느 쪽이든), 이항 연산자 우선순위
  (`^` 오른쪽 결합, 단항 `-` 는 `^` 보다 낮게), `bool`·`on`/`ignoring`·`group_left/right`, 키워드 대소문자 무시.
  Prometheus 파서가 거부하는 정적 타입 오류(스칼라 비교 `bool` 누락, 집합 연산에 스칼라, `rate()` 에 벡터,
  범위 벡터에 집계, 빈 값을 맞히는 선택자)를 같은 자리에서 막습니다. 정규식은 RE2 가 받는지(lookahead·역참조
  금지)와 Python `re` 문법을 함께 봅니다. 매처 정규식은 **전체 앵커**(`api` 는 `api-1` 에 안 맞음).
- **출력 라벨 추정** — `sum by (job) (…)` 은 `closed={job}`(그 밖의 라벨은 없다), `without (instance)` 는
  `instance` 만 확실히 빠짐, `absent(up{job="api"})` 는 `{job}`, `histogram_quantile` 은 `le` 를 뺌, `on(L)`
  이항 연산은 `closed=L`. 이 정보로 주석 템플릿이 **빈 값으로 렌더링될 라벨**을 잡습니다.
- **YAML** — `yaml.compose` 로 경로별 줄 번호를 남기고, 매핑 생성자를 바꿔 **중복 키**를 모읍니다(마지막 값이
  이기되 앞의 것을 표시). 탭 들여쓰기·BOM·크기·비UTF-8 도 따로 표시합니다. 숫자 `expr` 는 Go YAML 처럼 문자열로
  읽습니다. `groups:` 빈 값은 0개 규칙으로 읽습니다(Prometheus 와 같음).
- **템플릿** — Go 템플릿을 렌더링하지 않고 `{{ … }}` 조각만 봅니다: 제어문 스택(`if`/`range`/`with`/`end`),
  선언 변수(`$k, $v :=`), 전역 변수, `$labels.X` 형식, Prometheus FuncMap + Go 내장 함수 목록, `$value` 금지 규칙.
  템플릿 밖의 `}}` 는 글자로 봅니다(JSON 패치 조각 등).
- **Alertmanager 라우팅** — `dispatch/route.go` 의 `Route.Match` 를 그대로 옮겼습니다: 자식 중 맞는 것을 먼저 찾고,
  맞은 자식이 `continue: true` 가 아니면 거기서 멈춥니다. **자식이 하나도 안 맞으면 그 노드 자신이 맞고**, 자식이
  맞으면 부모 `receiver` 는 쓰지 않습니다. `group_by`·`group_wait`·`group_interval`·`repeat_interval` 은 지정 안 하면
  부모를 물려받고, 루트 기본값은 `30s / 5m / 4h`·묶음 라벨 없음(`DefaultRouteOpts`)입니다.
- **억제** — `inhibit/inhibit.go`·`inhibit/cache.go` 그대로: source 매처에 맞는 **firing** 알림이 target 매처에 맞는
  알림을 억제하되, target 이 source 매처에도 맞으면 **target 매처에 맞는 source 는 제외**(두 쪽 매치 제외 — 자기를
  억제하지 않음). `equal` 라벨이 없는 알림은 빈 문자열로 비교합니다. **침묵된 source 도 억제원이 됩니다**(실제
  Alertmanager 0.35.1 로 확인).
- **침묵** — 매처 전체가 맞고 `startsAt ≤ now < endsAt` 인 침묵만 효력이 있습니다. `now` 를 기준에 고정하지 않으면
  현재 시각으로 계산하고 그 사실을 참고로 남깁니다.

## 실측 (2026-12-27 KST, 원문은 저장소에 넣지 않음)

**공개 코퍼스** (`tools/corpus_probe.py` — GitHub 코드 검색으로 찾은 `.yml`/`.yaml`, 템플릿·예제 파일 제외,
400KB 이하, 내려받아 분석만):

| 대상 | 수 | 결과 |
|---|---:|---|
| 규칙 파일 | **70개** (818,873바이트) | 그룹 **110** · 규칙 **830** (알림 472 · 녹화 358) · 식 830 (파싱 실패 11) |
| 판정 (규칙만, scrape 15s·eval 1m 가정) | 70 | **통과 11 · 주의 24 · 보류 35** · 막음 137 · 주의 509 · 참고 1,442 · 확인 13 · 걸린 규칙 49종 · **0.67ms/파일**(중앙 0.17ms) |
| 상위 적중 | | `rule-dashboard-missing` **465** · `rule-runbook-missing` **449** · `record-unused` 208 · `rule-record-name-convention` 190 · `template-humanize-missing` 89 · `bundle-rules-unknown-top-key` **75** · `template-annotation-too-long` 64 · `expr-no-comparison` 49 · `expr-aggregation-no-grouping` 45 · `rule-for-missing` 42 · `rule-alert-name-style` 31 · `template-label-absent` 22 · `rule-duplicate-exact` 21 |
| 파싱 실패 11(사람이 확인) | | Loki LogQL(`\|= "error" \| logfmt`) 3 · Helm 템플릿 `{{ .Values… }}` 1 · `change()≠changes()` 1 · 서브쿼리 괄호/step 누락 2 · 집계에 범위 벡터 1 · `(3d + 1h)` 시험용 식 1 · step 생략 등 — **promtool 도 전부 거부** |
| Alertmanager 설정 | **36개** | 라우트 **76** · 수신자 **62** · 억제 **29** · 시간 간격 0 · **통과 7 · 주의 14 · 보류 15** · 막음 56 · 주의 40 · 참고 165 · 걸린 규칙 22종 |
| AM 상위 적중 | | `am-legacy-match` **32** · `am-receiver-empty` **25** · `am-inhibit-legacy-match` **21** · `am-route-group-by-no-alertname` 21 · `am-matcher-syntax` **18** · `am-unknown-top-key` **16** · `am-route-continue` 13 · `am-webhook-url-insecure` 8 · `am-webhook-url-invalid` 7 · `am-parse-error` 5 |

(규칙 코퍼스는 규칙 파일만 넣었으므로 `bundle-no-alertmanager` 70건이 함께 셌고, AM 코퍼스는 설정만 넣어
`bundle-no-rules`·`bundle-no-alerts` 가 함께 셌습니다. 판정에는 참고가 영향을 주지 않습니다.)

**독립 구현과 대조** (`tools/crosscheck.py`, promtool **3.17.0** · amtool **0.35.1** · Alertmanager **0.35.1**):

- **promtool ↔ 우리 통과/실패 — 70/70 일치(100%)**. 우리 '구조적 막음'(bundle·group·rule·expr·template·record
  영역의 막음, duplicate-exact·record-cycle 제외) ↔ `promtool check rules` 종료 코드. 불일치 0.
  이 대조에서 잡아 고친 것: Prometheus 가 **모르는 필드**(그룹 `concurrency`·`source_tenants`, 최상위 `apiVersion`)를
  거부 → 막음으로 올림 · 모르는 **템플릿 함수**(`humanizeSeconds`) → 막음 · **음수 `query_offset`** → 막음 ·
  녹화 규칙의 `for` → 막음 · 템플릿 밖 `}}`(JSON 조각)는 오류가 아님 · 숫자 `expr` 는 유효 · `groups:` 빈 값은 0규칙.
- **중복 규칙 lint — 38/38 일치**(`promtool check rules --lint=all --lint-fatal` 를 돌릴 수 있는 파싱 성공 파일만).
  promtool 의 중복 키는 **(이름, 그룹+규칙 라벨)** 이고 식·주석은 보지 않는다는 것을 `cmd/promtool/main.go`
  `checkDuplicates` 에서 확인해 그 기준으로 맞췄습니다.
- **amtool check-config ↔ 우리 am_route 막음 — 36/36 일치(100%)**. 보안 권고(`am-url-secret`·`am-webhook-url-insecure`)는
  amtool 이 보지 않으므로 구조 검증에서 제외했습니다. 이 대조에서 `telegram_configs.chat_id: "<CHAT_ID>"` 같은
  **수신자 필드 형 오류**(amtool: `cannot unmarshal !!str into int64`)를 잡는 규칙을 추가했습니다.
- **라우팅 — 22개 설정 · 70개 라벨 조합 `amtool config routes test` 와 70/70 일치(100%)**. `continue` 형제·
  자식이 부모 receiver 를 대체하는 경우·기본 수신자 모두 포함.
- **실제 Alertmanager 0.35.1 — 예제 `after` 의 설정·알림 4개를 POST 해 `/api/v2/alerts` 와 대조 4/4 일치**
  (HighLatency→api-team, HighErrorRate→slack·억제 1, NodeDown→pager, HostDiskFull→slack·억제 1). 이어서
  `NodeDown` 침묵을 API 로 만든 뒤: NodeDown silencedBy 1 **그리고 HostDiskFull inhibitedBy 1 유지** —
  "침묵된 source 도 억제한다"는 모델이 실제와 같음을 확인했습니다.

**예제 before → after**: **0/100 보류**(막음 61 · 주의 122 · 참고 103 · 걸린 규칙 127종) → **100/100 통과**(막음 0 · 주의 0 ·
참고 3: `am-route-continue`, `sim-alert-inhibited` ×2). **해결 125종 · 새로 생김 0종 · 남음 2종**.
자동 수정만 적용하면 — 규칙 파일 **4곳 변경**(`$value` 라벨 2개를 주석으로, `alertname` 라벨 제거, 녹화 규칙 `for` 제거)으로
**막음 61→56 · 해결 5종**(`template-control-in-label` 도 함께), Alertmanager **2곳 변경**(`match`·`source_match` →
`matchers`·`source_matchers`)으로 **참고 103→101 · 해결 2종**. 임계치·`for`·수신자·키 교체처럼 판단이 필요한 것은
`harden_plan` 이 사람 몫으로 남깁니다.

**테스트**: `pytest` **495 passed** (`rule_battery 209(규칙 207 전부 1:1 + 카탈로그 검사 + 깨끗한 기준선) · promql 84 ·
alertmanager 43 · duration 40 · templates 25 · report_cli 21 · audit_scenarios 16 · rulefile 16 · fix 16 · server 10(in-memory +
**stdio 서브프로세스**) · examples 9 · tools 6`). `git archive` 클린 트리에서도 495 passed.

## 고치기 — 새 파일에만, 쓰고 다시 잰다

- **규칙 YAML**: 알림 `labels` 안의 `$value` → 주석 `value: "{{ $value | humanize }}"` 로 옮김 · 알림 `labels.alertname`
  제거(Prometheus 가 덮어씀) · 녹화 규칙의 `for`·`keep_firing_for` 제거 · 이름·라벨이 같은 중복 규칙 뒤엣것 제거.
  **`for` 추가·임계치 변경·이름 고치기는 하지 않습니다**(뜻이 바뀝니다).
- **Alertmanager**: 예전 `match`·`match_re` → `matchers`, `source_match*`·`target_match*` → `*_matchers` (뜻 보존).
- 원본 덮어쓰기 거부(`FileExistsError`) · 출력은 `.yml`/`.yaml` · 쓰고 다시 읽어 채점한 뒤 `compare_audits` 로
  **해결·새로 생김·남음**을 셉니다. `verification_plan` 은 promtool check rules → `--lint=all` → amtool check-config →
  amtool routes test → 실제 Alertmanager 억제·침묵 → `promtool test rules` → `/api/v1/rules` health 순서를 만듭니다.
  **이 도구는 그 명령을 실행하지 않습니다.**

## 한계 (판정하지 않는 것)

- **아무것도 실행하지 않습니다** — Prometheus·Alertmanager·promtool·amtool 을 부르지 않고 텍스트만 읽습니다.
- **쿼리를 평가하지 않습니다** — 시계열 값·임계치의 적절함·알림이 정말 발화하는지·녹화 규칙이 실제로 시리즈를 만드는지는 판정하지 않습니다.
- `scrape_interval` 을 주지 않으면 **15초로 가정**합니다 — 창 길이 경고는 그 가정 위에서 계산합니다.
- **다른 파일·다른 Prometheus 의 녹화 규칙**은 확인하지 못합니다 — `확인(hold)` 으로 남깁니다.
- Go 템플릿을 **렌더링하지 않습니다** — 문법·변수·함수 이름·라벨 참조만 봅니다.
- Alertmanager 수신자 종류마다의 **모든 필수 필드를 검사하지는 않습니다**(webhook·slack·email·telegram 의 흔한 형 오류와
  일부 필드만). 실제 발송·타임아웃·재시도·명령 템플릿 파일(`templates:`) 내용은 보지 않습니다.
- 시간 간격(`time_intervals`)의 **효력 시각(요일·시간대)을 계산하지 않습니다** — 정의·이름·형식만 봅니다.
- 침묵·억제는 알림 목록에 있는 라벨만으로 계산합니다. 억제원이 그 자리에서 실제로 firing 인지는 환경 몫입니다.

## MCP 붙이는 법

```json
{"mcpServers": {"alert-guard": {
  "command": "python", "args": ["-m", "alert_guard.server"],
  "env": {"ALERT_GUARD_DIR": "/path/to/alert-bundle"}}}}
```

`ALERT_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않습니다.

**툴 24개**: `reset` · `load_bundle` · `load_rules` · `load_alertmanager` · `load_alerts` · `load_silences` · `set_policy` ·
`list_rules` · `expr_report` · `rule_report` · `audit` · `findings` · `route_tree` · `route_simulate` · `simulate` ·
`inhibit_report` · `silence_report` · `harden_plan` · `write_fixed` · `compare_audits` · `verification_plan` ·
`rule_catalog` · `explain_rule` · `overview`

## 빠른 시작

```bash
cd day-41-alert-guard
pip install -e ".[dev]"
alert-guard check examples/before --grouped --limit 40                  # 0/100 · 보류 (막음 61)
alert-guard check examples/after --rules --routes --simulate --plan --verification   # 100/100 · 통과
alert-guard expr 'sum by (job) (rate(http_requests_total[5m])) > 0.05' --scrape 15s
alert-guard route examples/after/alertmanager.yml --label alertname=HighLatency --label severity=critical --label team=api --label job=api
alert-guard fix examples/before/rules.yml --out /tmp/rules-fixed.yml    # 자동 4곳 · 해결 5종
alert-guard fix examples/before/alertmanager.yml --out /tmp/am-fixed.yml # 자동 2곳 · 해결 2종
alert-guard catalog --area expr
python -m alert_guard.server                                            # MCP (stdio)

python tools/corpus_probe.py --save /tmp/alert-guard-corpus             # 공개 70+36개 실측 (work/corpus-report.json)
python tools/crosscheck.py --corpus /tmp/alert-guard-corpus \
    --promtool /path/promtool --amtool /path/amtool --alertmanager /path/alertmanager   # work/crosscheck.json
python reels/build_audio.py && python reels/build_reels.py && python reels/verify.py
```

```
before 예제(0/100 보류 · 막음 61 · 걸린 규칙 127)  →  after 예제(100/100 통과 · 참고 3) · 해결 125종 · 새로 생김 0
공개 규칙 70개 · 그룹 110 · 규칙 830(알림 472·녹화 358) · 식 830(실패 11) → 통과 11 · 주의 24 · 보류 35
  runbook 없음 449 · dashboard 없음 465 · 녹화 규칙 안 씀 208 · 이름 규칙 위반 190 · humanize 없음 89
  모르는 그룹 필드 75 · 비교 없는 알림식 49 · 그룹 없는 집계 45 · for 없음 42 · 중복 규칙 21
공개 Alertmanager 36개 · 라우트 76 · 수신자 62 · 억제 29 → 통과 7 · 주의 14 · 보류 15
  예전 match 32 · 빈 수신자 25 · 예전 inhibit_match 21 · alertname 없는 group_by 21 · 매처 문법 18 · 모르는 키 16
promtool 3.17.0: 통과/실패 70/70 · 중복 lint 38/38 · amtool 0.35.1: 설정 36/36 · 라우팅 70/70 · 실제 Alertmanager 4/4
```

- 24개 툴 · 규칙 **207종**(막음 109 · 주의 61 · 참고 36 · 확인 1) · 영역 9개
- 안전: **네트워크 없음** · **실행 없음** · 원본 불변·새 파일만 · URL 비밀은 가려서 보고 · 확인 못 한 녹화 규칙은 **hold**
- 자세한 설명: 위 본문 · 예제: [examples/README.md](examples/README.md)

## 라이선스

이 Day 의 코드는 **MIT**. 참고한 원본 프로젝트의 라이선스는 위 표에 표기합니다(둘 다 Apache-2.0).
