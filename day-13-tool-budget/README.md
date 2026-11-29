# tool-budget — 스펙의 모든 엔드포인트를 MCP 툴로 만들기 전에, 표면에 값을 매긴다

**공개 MCP 2개를 섞어 만든 새 MCP 서버 (Day 13).**
OpenAPI 스펙(3.0 · 3.1 · Swagger 2.0)을 읽어 **"전부 툴로 만들면" 몇 개·몇 토큰인지 재고**,
규칙 **45종**으로 이름 충돌·중복·입력 폭발·계약(에러·인증·페이지)·응답 드리프트를 짚은 뒤,
**예산(툴 40개 · 20,000토큰) 안에서 타입을 가장 많이 남기는 노출 계획**과 그 **툴 정의 JSON**을 돌려줍니다.

```text
GitHub REST API — 조작 1,281개
  전부 툴로:  1,281개 · 384,931토큰 — 200,000토큰 창의 192.5%
  auto(hybrid):  14개 ·  17,516토큰 — 22.0배 가벼움 · 덮은 조작 1,281 · 타입 남은 조작 12
```

> 재는 것은 스펙의 선언과, 넘겨준 응답 한 건입니다. API 가 실제로 어떻게 도는지는 재지 않습니다.

---

## 원본 2개

| 원본 | 라이선스 | 규모 (2026-11-29 확인) | 무엇을 가져왔나 |
|---|---|---|---|
| [janwilmake/openapi-mcp-server](https://github.com/janwilmake/openapi-mcp-server) | **MIT** | ★ 906 · 마지막 푸시 2026-07-07 · 툴 **2개**(`getApiOverview`·`getApiOperation`) | 큰 스펙을 **메타툴 2개**로 접는 태도: ① 어떤 스펙인지 찾고 ② 쉬운 말로 요약을 받고 ③ 필요한 조작만 자세히 본다. 툴을 조작 수만큼 늘리지 않는다는 답. |
| [harsha-iiiv/openapi-mcp-generator](https://github.com/harsha-iiiv/openapi-mcp-generator) | **MIT** | ★ 645 · 마지막 푸시 2026-11-19 · 스펙 1개 → 서버 1개(stdio · SSE · HTTP · Workers) | 반대쪽 답: **조작 1개 = 툴 1개**, 요청이 나가기 전에 **JSON Schema 로 입력을 검증**한다. 타입이 살아 있는 대신 표면이 커진다. |

원본 코드는 **한 줄도 복사하지 않았습니다.** 위 표는 두 저장소가 각각 고른 *답*이고,
규칙 45종·비용 계산·계획 알고리즘은 이 저장소에서 새로 썼습니다(`tool_budget/rules.py`, `plan.py`, `sizing.py`).

### 원본과 다른 점 (왜 새로 만들었나)

- 원본 1은 **하나의 답**(메타툴)을, 원본 2는 **다른 답**(전부 개별 툴)을 줍니다. 둘 다 "언제 그 답이 맞는지"를 재지 않습니다.
- 이 도구는 **둘 다 만들어 보고 숫자로 비교**합니다: 툴 개수, 정의를 직렬화한 글자·토큰, 덮은 조작, **조작별 타입이 남은 조작 수**.
- 그리고 **예산**을 겁니다. 예산은 도구의 선언값(툴 40개 · 20,000토큰)이고, 넘으면 넘는다고 말합니다 — 메타툴도 공짜가 아닙니다(GitHub: action enum 1,281개만으로 15,338토큰).
- 마지막으로 **응답 드리프트**를 봅니다. 스펙이 낡았는지, 응답이 스펙을 벗어났는지 — 넘겨준 응답 한 건으로만.

---

## 툴 11개 · 규칙 45종

| 툴 | 하는 일 |
|---|---|
| `read_spec` | 스펙(JSON/YAML 문자열 또는 파일)을 읽어 조작·태그·보안을 사실로 돌려주고 ref 를 준다 |
| `search_endpoints` | 이름·경로·요약·태그에서 말로 조작을 찾는다 |
| `surface_report` | **전부 툴로 만들면** 툴 몇 개·몇 토큰인지 재고 예산과 맞댄다 |
| `find_problems` | 규칙 45종을 걸어 걸린 것만 (severity 필터) |
| `spec_check` | 한 번에 — 점수·판정·결론·막는 항목 |
| `plan_surface` | `all`·`grouped`·`hybrid`·`meta`·`auto` 계획 — 예산 안에서 타입을 가장 많이 남기는 것 |
| `tool_manifest` | 계획의 툴 정의(name·description·inputSchema) JSON — 등록하지 않고 문자열로만 |
| `check_response` | 실제 응답 한 건을 스펙 스키마에 맞대어 **드리프트**를 짚는다 |
| `compare_plans` | 두 전략 비교 — 툴·토큰 변화, 타입이 남은 조작, 잃은 조작 |
| `rule_catalog` | 규칙 목록과 각 규칙의 `보는 것`·`문제 아닌 때` |
| `overview` | 무엇을 하고 무엇을 **판정하지 않는지** |

### 규칙 45종 — 막음 7 · 주의 19 · 참고 19

| 장 | 수 | 예 |
|---|---|---|
| 표면 | 16 | `tool-count-over-budget` · `tool-count-extreme` · `context-cost-over-budget` · `context-cost-dominates` · `every-endpoint-exposed` · `description-empty` · `description-too-long` · `param-count-explosion` · `schema-depth-over` · `freeform-object-param` · `unbounded-array-param` · `boolean-flag-param` · `default-hidden` … |
| 이름 | 7 | `tool-name-collision`(정규화 후 같은 이름) · `tool-name-too-long` · `tool-name-vague` · `tool-name-versioned` · `path-param-undeclared` · `path-verb` · `deep-path` |
| 중복 | 7 | `near-duplicate-tools`(자카드 0.86↑) · `version-alias` · `crud-overexposure` · `list-search-overlap` · `deprecated-exposed` · `duplicate-operation` · `no-tags` |
| 계약 | 15 | `no-error-schema` · `auth-undeclared` · `destructive-without-warning` · `no-pagination` · `unbounded-response` · `body-required-missing` · `rate-limit-undeclared` · `idempotency-missing` · `error-shape-inconsistent` · `single-value-enum` · `untyped-param` … |

규칙마다 **`fine_when`(문제가 아닌 때)** 이 있습니다. 예를 들어 `body-required-missing` 은 **PATCH** 를 보지 않고
(보낸 필드만 바꾸는 것이 정상), `no-pagination` 은 서버가 작은 목록만 준다고 스펙에 적혀 있으면 넘어갑니다.
`no-4xx-at-all` 은 스펙이 에러를 공통 컴포넌트로만 두는 경우 **이 규칙이 오판할 수 있다**고 스스로 적습니다.

### 점수

**통과한 규칙의 가중 비율**(막음 3 · 주의 2 · 참고 1). 같은 규칙이 100번 걸려도 한 번입니다.
판정은 **막음 → 보류 / 주의 → 주의 / 그 외 → 통과**. 점수는 편의이고, 판단은 **근거 문장**이 합니다 —
모든 항목에 이 스펙의 숫자가 들어갑니다.

---

## 설치 · 실행

```bash
pip install -e ".[dev]"

tool-budget surface examples/clean.json          # 툴 8개 · 923토큰 (창의 0.5%)
tool-budget check examples/bloated.json          # 54/100 · 보류 (exit 2)
tool-budget plan examples/bloated.json --strategy hybrid --k 8
tool-budget manifest examples/clean.json --strategy all | head -40
tool-budget drift examples/clean.json getProject response.json
tool-budget rules | head -20
tool-budget search examples/clean.json "run"
```

MCP 클라이언트 설정:

```json
{"mcpServers": {"tool-budget": {
  "command": "python", "args": ["-m", "tool_budget.server"],
  "env": {"TOOL_BUDGET_ROOT": "/path/to/specs"}}}}
```

읽기 전용입니다. 스펙 파일을 고치지 않고, API 로 요청을 보내지 않고(응답은 넘겨받은 것만 검사),
툴 정의를 어디에도 등록하지 않습니다. `tool_manifest` 가 돌려주는 것은 **문자열**입니다.

---

## 테스트 — 339 passed

| 파일 | 수 | 무엇을 |
|---|---|---|
| `test_rules.py` | 98 | 규칙 45종 각각의 **걸리는 경우**와 **예외라서 걸리지 않아야 하는 경우**, 깨끗한 스펙의 거짓 양성 0 |
| `test_spec.py` | 49 | OpenAPI 3.0 · 3.1 · Swagger 2.0, `$ref`(파라미터·스키마·모델), `allOf` 합치기, 순환·외부 ref 경고 |
| `test_server.py` | 43 | **in-memory + stdio** MCP 실행, 툴 11개 이름·호출·오류 경로 |
| `test_drift.py` | 32 | 필수·타입·enum·null·미선언 필드, `nullable`·`exclusiveMinimum` 변환 |
| `test_plan.py` | 41 | 네 전략의 비용·커버리지·겹침, `auto` 선택, manifest, 비교 |
| `test_sizing.py` | 30 | 이름 정규화, 입력 스키마, 설명 규칙, 토큰 실측/추정 |
| `test_check.py` | 24 | 점수 가중치, 판정, 규칙 하나가 죽어도 계속, 보고 문장 |
| `test_cli.py` | 22 | 종료 코드 0/1/2/3, 각 하위 명령 출력 |

```bash
python3 -m pytest -q      # 339 passed
```

---

## 실측 — 실제 공개 스펙 4종 · 실제 응답 3건

### ① 공개 스펙 4종 (`tools/corpus_probe.py`)

스펙 파일은 내려받아 **읽기만** 하고 저장소에 넣지 않았습니다(`tools/.cache/`, 결과 JSON 만 커밋).

| 스펙 | 형식 | 조작 | 전부 툴로 | 토큰 | 창의 | auto | 판정 |
|---|---|---:|---:|---:|---:|---|---|
| Petstore v3 | OpenAPI 3.0.4 | 19 | 19 | 1,627 | 0.8% | `all` | 85/100 주의 |
| Petstore v2 | Swagger 2.0 | 20 | 20 | 1,609 | 0.8% | `all` | 78/100 주의 |
| Spotify | OpenAPI 3.0 | 88 | 88 | 21,245 | 10.6% | `grouped` | 64/100 보류 |
| GitHub REST | OpenAPI 3.0.3 | **1,281** | **1,281** | **384,931** | **192.5%** | `hybrid` | 37/100 보류 |

**표본이 가르쳐 준 것**: 19개짜리 API 는 전부 노출해도 된다(0.8%). 88개부터는 예산을 넘기 시작하고(10.6%),
1,281개는 **컨텍스트 창 두 개**가 필요하다 — 툴 목록을 만들기도 전에 대화가 끝난다.
GitHub 에서 `hybrid` 는 **14개로 줄이면서 1,281개를 다 덮고**, 조작별 타입 스키마는 12개만 남깁니다.
`meta` 는 2개로 더 줄지만(15,338토큰) **타입이 0개**가 됩니다 — action enum 이 1,281개 이름을 담기 때문입니다.

### ② 토큰 보정 (`tools/token_calibration.py`)

툴 정의 **1,408개**를 `tiktoken` cl100k_base 로 세고 글자/토큰 비를 쟀습니다 — **중앙값 4.438자/토큰**.
tiktoken 이 없는 환경의 폴백 상수는 이 값(`4.4`)이고, 출력은 항상 **실측인지 추정인지** 밝힙니다.

### ③ 실제 응답 대조 (`tools/drift_live.py`)

| API | 조작 | 응답 노드 | 어긋난 자리 |
|---|---|---:|---|
| Petstore v3 (살아 있는 공개 서버) | `GET /pet/findByStatus` | 428 | **2** — 118번째 개체에 `photoUrls`(필수) 없음 · `tags[0]` 이 객체가 아니라 문자열 |
| GitHub REST | `repos/get` | 139 | 0 |
| GitHub REST | `issues/list-for-repo` | 194 | **2** — 두 이슈 모두 `state_reason: null` 인데 스펙 enum 은 `["completed","reopened","not_planned","duplicate"]` |

GitHub 의 `state_reason` 은 **nullable 선언이 빠진** 실제 스펙 결함입니다. 이 도구는 "응답이 틀렸다"가 아니라
"스펙과 응답이 다르다"고 말하고, 고칠 곳은 보통 스펙이라고 적습니다.

### ④ 예제 before → after (`tools/demo.py`)

```text
① examples/bloated.json — 조작 20개
   점수 54/100 · 판정 hold · 규칙 22종 걸림 · 건수 49
   결론: 경로 파라미터가 선언되지 않았다 — GET /orders/{orderId} 의 {orderId} 이 parameters 에 없다
② 전부 툴로 만들면   20개 ·   740토큰
   grouped            9개 · 1,379토큰 · 타입 남은 조작 2
   hybrid            10개 ·   584토큰 · 타입 남은 조작 8
   meta               2개 ·   536토큰 · 타입 남은 조작 0
⑤ examples/clean.json — 8개 · 100/100 · 통과 · 걸린 규칙 0종 (거짓 양성 0)
⑥ GitHub REST — 1,281개 · 384,931토큰 (192.5%) → auto(hybrid) 14개 · 17,516토큰 (22.0배)
```

`bloated` 는 예산 안이라 `auto` 가 `all` 을 고릅니다 — **예산이 남으면 타입을 버릴 이유가 없습니다.**
줄이는 것은 예산을 넘을 때입니다.

---

## 구조

```text
tool_budget/
  spec.py      스펙 → 조작 (3.0 · 3.1 · Swagger 2.0, $ref·allOf, 경고 남기기)
  sizing.py    툴 정의(JSON Schema) · 토큰 실측/추정 · 이름 정규화 · 유사도
  plan.py      all · grouped · hybrid · meta · auto, manifest, 전후 비교
  rules.py     규칙 45종 (doc · fine_when · check)
  check.py     규칙 실행 · 점수(가중 비율) · 판정 · 건너뛴 규칙
  drift.py     응답 한 건 vs 스펙 스키마 (nullable 변환 포함)
  report.py / cli.py / server.py / store.py / lookup.py / types.py
tools/         corpus_probe(공개 스펙 4종) · token_calibration · drift_live · demo
examples/      bloated(54/100) · clean(100/100)
tests/         339 tests
```

## 한계 — 이 도구가 **판정하지 않는** 것

모든 툴 출력 하단과 `overview` 에 같은 문장이 붙습니다.

- **API 가 실제로 그렇게 동작하는지** — 스펙의 선언과 넘겨준 응답 한 건만 봅니다. 호출해 보지 않습니다.
- **호출 빈도·중요도** — 스펙에 없습니다. 그래서 `hybrid` 의 개별 툴은 **부작용 없는 읽기, 인자 적은 순**이라는
  규칙으로만 고르고, 그 규칙을 출력에 적습니다. 빈도를 아는 척하지 않습니다.
- **모델이 실제로 툴을 고르는 정확도** — 이름·설명·개수로 계산할 뿐, 모델을 돌려 보지 않습니다.
  `near-duplicate-tools` 는 단어 자카드 유사도이고, 설명이 짧으면 과대평가됩니다.
- **토큰** — tiktoken 이 있으면 실측, 없으면 글자 수 추정(4.4자≈1토큰)이고 어느 쪽인지 함께 적습니다.
- **컨텍스트 창** — 200,000토큰을 가정합니다. 다른 모델이면 비율이 달라집니다.
- **깊은 스키마** — 스키마 하나당 노드 6,000개·`$ref` 깊이 8에서 자르고, 잘랐다고 경고합니다. 그 아래는 검사하지 않습니다.
- **에러를 공통 컴포넌트로만 두는 스펙** — `no-4xx-at-all` 이 오판할 수 있다고 규칙에 적었습니다.
- 스펙 파일을 고치지 않고, 요청을 보내지 않고, 툴을 등록하지 않습니다.

## 라이선스

MIT. 원본 2개도 MIT 이며, 코드는 복사하지 않고 설계만 참고했습니다(위 표).
