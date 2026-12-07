# env-guard — 배포 전에, 이 앱이 무엇을 채워야 뜨는지 센다

**공개 자료 2개에서 설계만 가져와 만든 새 MCP 서버 (Day 21).**
`.env`·`.env.example`·compose·Kubernetes 매니페스트·Dockerfile·워크플로·소스가
**같은 키를 말하고 있는지** 규칙 **53종**으로 재고 **통과 / 주의 / 보류**로 판정합니다.
그리고 키 하나가 어느 층(層) 어디에 있는지를 **키 × 층 행렬**로 보여 줍니다.

```text
$ env-guard check examples/before --store examples/store.json --env production

env-guard — examples/before
층 9 · 선언된 키 15 · 코드가 읽는 자리 8 · 오브젝트 참조 4

점수 0/100 · 판정 보류 · 규칙 53종 확인
막음 22 · 주의 9 · 참고 1

■ 배포
  ■ env-not-gitignored  .env
     `.env` 가 `.gitignore` 로 덮이지 않습니다.
     → `.gitignore` 에 `.env` 와 `.env.*` 를 넣고 `!.env.example` 로 견본만 남긴다.
  ■ required-at-import  app/config.py:3
     `DATABASE_URL` 를 모듈 최상위에서 바로 읽습니다 (python).
     → 설정을 함수 안에서 읽거나, 검증을 시작 시점 한 곳으로 모은다.
  ■ compose-interpolation-undeclared  docker-compose.yml:13
     compose 의 `${API_PORT}` 를 선언한 층이 없습니다 — `up` 하면 빈 값이 들어갑니다.
  ■ k8s-secretref-key-missing  k8s/deployment.yaml:17
     `DATABASE_URL` 가 가리키는 Secret `shop-secrets` 에 `database_url` 키가 없습니다.
  ...
```

```text
$ env-guard check examples/after --store examples/store.json --env production --matrix

점수 100/100 · 판정 통과 · 규칙 53종 확인
막음 0 · 주의 0 · 참고 0

키                                  문서  로컬  compose  ConfigMap  Secret  워크로드  Dockerfile  워크플로  저장소  코드
----------------------------------  ----  ----  -------  ---------  ------  --------  ----------  --------  ------  ----
API_PORT                            예    예    ·        ·          ·       ·         예          ·         ·       기본값
DATABASE_URL                        예    예    ·        ·          ·       ·         ·           ·         ·       필수
JWT_SECRET                          예    예    ·        ·          ·       ·         ·           ·         ·       필수
NEXT_PUBLIC_STRIPE_PUBLISHABLE_KEY  예    예    ·        ·          ·       ·         ·           ·         ·       읽음
database_url                        ·     ·     ·        ·          예      ·         ·           ·         ·       ·
```

```text
$ env-guard compare examples/before examples/after --store examples/store.json --env production

고치기 전 → 후
  점수      0 → 100
  판정    보류 → 통과
  막음     22 →   0
  주의      9 →   0

해결된 것
  ✓ [public-prefix-secret] NEXT_PUBLIC_STRIPE_SECRET_KEY
  ✓ [example-value-real-secret] STRIPE_SECRET_KEY
  ✓ [k8s-secretref-key-missing] DATABASE_URL
  ✓ [env-dump] app/config.py
  ...
```

---

## 왜 이 도구가 필요한가 (규칙의 근거)

1. **`.env.example` 은 계약서인데, 그 계약서의 36%가 빈칸입니다.**
   공개 저장소 22곳의 견본 1,606개 키 중 **584개(36.4%)** 가 `KEY=` 로 비어 있었습니다.
2. **`KEY=` 는 '없음'이 아니라 '빈 문자열'입니다.** `os.environ["KEY"]` 는 `KeyError` 를 내지 않고,
   앱은 빈 값으로 뜹니다. "환경변수는 다 넣었는데 왜 안 되지"의 절반이 여기입니다.
3. **코드가 읽는 키와 견본이 어긋납니다.** 작은 공개 저장소 18곳을 실제로 감사했더니,
   코드가 읽는 69개 키 중 **22개(31.9%)** 가 `.env.example`·compose·매니페스트 어디에도 없었습니다.
4. **`NEXT_PUBLIC_`·`VITE_`·`EXPO_PUBLIC_` 값은 브라우저 번들에 그대로 들어갑니다.**
   접두사가 붙은 순간 비밀이 아니게 됩니다. `PUBLISHABLE`·`SITE_KEY` 처럼 공개가 정상인 이름은 뺍니다.
5. **견본에도 진짜 비밀처럼 보이는 값이 남습니다.** 7개 저장소에서 17개 —
   Stripe live 키 모양, JWT, PEM 개인키, 64자 hex 가 견본에 그대로 있었습니다 (값의 생김새만 본 결과).
6. **compose 의 `${VAR}` 는 선언이 아니라 참조입니다.** `.env` 에 없으면 빈 문자열이 들어가고,
   `${VAR:?설명}` 이면 `docker compose up` 이 그 자리에서 멈춥니다.
7. **`secretKeyRef.key` 하나가 틀리면 Pod 만 못 뜹니다.** Deployment 는 성공한 것처럼 보이고
   Pod 는 `CreateContainerConfigError` 로 남습니다.
8. **Secret 의 base64 는 암호화가 아닙니다.** `stringData` 는 평문이고, `data` 는 인코딩일 뿐입니다.
9. **Dockerfile 의 `ENV`·`ARG` 는 이미지 히스토리에 남습니다.** 멀티스테이지로 지워도 `docker history` 에 남습니다.
10. **모듈 최상위 `os.environ["X"]` 는 빌드·테스트·마이그레이션에서도 죽습니다.**
    앱을 띄우지 않는 단계에서 import 만 해도 실패합니다.
11. **`.env` 가 gitignore 에 없거나 이미 추적 중이면 gitignore 로 막을 수 없습니다.**
    추적 중이면 `git rm --cached` 가 필요하고, 이력의 값은 회전해야 합니다.
12. **저장소 토큰을 앱 `.env` 에 두면, 앱이 저장소 전체를 읽게 됩니다.**
    앱에는 필요한 값만 주입하고 토큰은 배포 파이프라인에 둡니다.

## 원본 2개 (설계만 가져왔고 코드는 복사하지 않았다)

| # | 원본 | 무엇을 가져왔나 | 라이선스 | 규모 | 최근 푸시 |
|---|---|---|---|---|---|
| 1 | [Infisical/infisical-mcp-server](https://github.com/Infisical/infisical-mcp-server) | **비밀은 (환경·폴더·키)로 주소가 정해진다**는 태도 · `INFISICAL_HOST_URL`·`INFISICAL_TOKEN` 같은 **저장소 인증 변수**를 앱 설정과 구분해 보는 시각 · 노출 도구를 줄이는 `--tools`/`--read-only` 사고 | Apache-2.0 | ★ 80 | 2026-11-13 |
| 2 | [hashicorp/vault-mcp-server](https://github.com/hashicorp/vault-mcp-server) | **경로로 저장소를 읽고, 경로 아래 키를 나열한다**는 방식 · "서버가 비밀을 LLM 에 노출할 수 있다"는 보안 경고를 **도구 설계의 제약**으로 삼는 태도 · stdio/HTTP 두 전송 | MPL-2.0 | ★ 68 | 2026-11-30 |

> 두 원본 모두 **비밀을 다루는 MCP 서버**입니다. 그래서 이 도구는 반대로 갑니다 —
> **값은 읽지 않고 이름만** 다룹니다. 저장소 API 를 부르지 않고, 키 이름 목록 파일만 받습니다.
> 원본 코드는 한 줄도 쓰지 않았고, 라이선스는 Apache-2.0·MPL-2.0 임을 적어 둡니다.

## 재는 것 — 규칙 53종

| 영역 | 수 | 예 |
|---|---|---|
| 문법 | 13 | `export FOO=` · `FOO = 1` · 값 뒤 `# 주석` · 중복 키 · 빈 값 · CRLF·BOM · `${}` 미정의 · 값 없는 키 |
| 계약 | 11 | 코드가 읽는데 없음 · 견본에만 있음 · 필수인데 빈 값 · `.env`↔견본 값 불일치 · 견본에 진짜 비밀 · URL 자격증명 · 대소문자만 다른 이름 |
| 비밀 | 12 | 공개 접두사 비밀 · 코드 기본값 비밀 · compose 하드코딩 · ConfigMap 의 비밀 · `stringData` 평문 · 코드 상수 · 환경변수 통째 출력 · `ENV`/`ARG` · CI echo · URL 자격증명 · 저장소 토큰 |
| 배포 | 12 | gitignore 없음 · git 추적 중 · `${VAR}` 미선언 · `env_file` 없음 · `envFrom` 대상 없음 · `secretKeyRef` 키 불일치 · 모듈 최상위 필수 읽기 · 운영 환경 파일 누락 |
| 저장소 | 5 | 목록에 값이 섞임(거부) · 저장소에만 있는 키 · 견본 비밀 키가 저장소에 없음 · 환경 없음 · 같은 키가 여러 경로 |

규칙 하나에 **왜 문제인지 · 고치는 방법 · 근거 링크**를 붙여 두고, `rule_catalog`·`explain_rule` 로 그 자리에서 꺼내 볼 수 있습니다.
이 도구는 **파일을 고치지 않습니다** — 대신 행렬·고칠 순서·`export` 초안으로 "고치면 어떻게 달라지는지"를 보여 줍니다.

## 툴 13개

```text
open_project · check · find_findings · key_matrix · key_detail
required_keys · unused_keys · store_compare · export_example
compare_projects · rule_catalog · explain_rule · overview
```

- **읽기**: `open_project`(폴더/파일 → 층·키·읽는 자리) · `key_detail` · `key_matrix` · `required_keys` · `unused_keys`
- **재기**: `check`(53종) · `find_findings`(심각도 이상만)
- **견주기**: `compare_projects`(전/후) · `store_compare`(저장소 키 이름 ↔ 견본)
- **쓰기**: `export_example`(코드가 읽는 키로 `.env.example` 초안 — **있는 파일은 덮지 않음**)
- **알아보기**: `rule_catalog` · `explain_rule` · `overview`

## 실측 ①: 공개 견본 22개 파일

`tools/fetch_corpus.py` 로 이름이 알려진 공개 저장소 35곳에 후보 경로를 시도해, **21곳에서 22개 파일**
(`.env.example` 계열)을 받았습니다 (파일은 `work/` 에만 두고 저장소에는 넣지 않습니다).

| 항목 | 값 |
|---|---|
| 파일 | **22개** · 키 **1,606개** (중앙값 31, 최대 579 — dify `api/.env.example`) |
| 빈 값 | **584개 (36.4%)** · 그런 파일 **18개** |
| 비밀처럼 보이는 값 | **17개 / 7개 파일** — Stripe live 키 모양·JWT·PEM 개인키·64자 hex |
| URL 안 아이디·비밀번호 | **6개 / 4개 파일** |
| 공개 접두사에 비밀 이름 | **7개 / 3개 파일** (`NEXT_PUBLIC_*`·`VITE_*`) |
| 중복 키 | **0개** — 공개된 견본은 문법이 깨끗합니다 |
| `export` 접두사 | **0개** |
| 설명 주석이 하나도 없는 파일 | **1개** |

> 견본은 **문법은 깨끗하고**(중복·export 0) **내용이 비어 있습니다**(36.4%). 이 도구가 실제로 잡는 것은
> 문법 오류보다 **빈칸과 층 사이의 어긋남**입니다.

## 실측 ②: 작은 공개 저장소 18곳 실제 감사

`gh search code filename:.env.example` 로 찾은 저장소 중 8MB 이하 18곳을 얕게 클론해
`check` 를 그대로 돌렸습니다 (node_modules·.venv 등은 건너뜁니다).

| 항목 | 값 |
|---|---|
| 저장소 | **18곳** (견본이 있는 곳 18) |
| 코드가 읽는 키 | **69개** |
| 그중 어느 층에도 없는 키 | **22개 (31.9%)** · 그런 저장소 **7곳** |
| 판정 | 막음 **41** · 주의 **41** · 통과 5곳 |
| 많이 걸린 규칙 | `key-declared-not-used` 127 · `key-used-not-declared` 22 · `dotenv-empty-value` 22 · `key-only-in-local-env` 7 · `ci-echo-secret` 6 |

> 절반 가까운 저장소(7/18)에서, 새로 클론한 사람이 견본만 보고는 채울 수 없는 키가 있었습니다.

## 실측 ③: python-dotenv 와 키 집합 대조

`tools/measure.py` 가 같은 22개 파일을 `python-dotenv` 로도 읽어 키 집합을 비교했습니다.

| 항목 | 값 |
|---|---|
| 비교한 키 | **1,606** (합집합) |
| 일치 | **1,606 (100.00%)** |
| 다른 파일 | **0** |

> 키를 **읽는** 부분은 구현체와 같습니다. 다른 것은 그 다음입니다 — 이 도구는 `export`·따옴표·`#`·중복·
> CRLF 처럼 **구현체마다 갈리는 자리**를 flag 로 남겨 판정합니다. (`AKIAIOSFODNN7EXAMPLE` 같은
> AWS 문서용 예시 키는 '자리표시자'로 알아봅니다.)

## 실측 ④: 예제 before → after

`tools/demo.py` — 같은 앱을 규칙에 맞게 고친 전/후입니다.

| | 전 | 후 |
|---|---|---|
| 점수·판정 | **0/100 · 보류** | **100/100 · 통과** |
| 막음 / 주의 / 참고 | **22 / 9 / 1** | 0 / 0 / 0 |
| `.env` gitignore | 없음 | `.env`·`.env.*` 무시, `!.env.example` |
| `NEXT_PUBLIC_*` 비밀 | 1개 | 0개 (공개 키만) |
| k8s `secretKeyRef` 불일치 | 1개 | 0개 |
| 환경변수 통째 출력 | `print(os.environ)` | 키만 골라 마스킹 |
| 모듈 최상위 필수 읽기 | 1개 | 0개 (함수 안에서) |

## 테스트

```text
$ python3 -m pytest
380 passed
```

`in-memory MCP` + **`stdio` 서브프로세스 MCP** 둘 다 붙여서 확인하고,
규칙 53종 전부에 **걸리는 예**를 짝지어 두었습니다 (`test_rules.py::TestCoverage` 가
예가 없는 규칙을 실패로 만듭니다). 대표 규칙에는 **안 걸리는 예**도 함께 두었습니다.

- `.env` 읽기: export·등호 공백·`#`·따옴표·줄 이어쓰기·중복·빈 값·CRLF·BOM·`${}` 미정의·값 없는 키
- 소스: `os.environ[]`/`getenv`·`process.env`·`import.meta.env`·Go·Ruby·PHP·셸(지역 변수 제외)
- 매니페스트: compose 환경/`env_file`/보간, k8s ConfigMap·Secret·`envFrom`·`secretKeyRef`, Dockerfile `ENV`/`ARG`, 워크플로 `env`
- 판정: 점수 가중치·바닥 0·판정 순서·종료 코드·행렬·고칠 순서·전후 비교
- 비밀: 마스킹이 보고서·JSON 어디에서도 값을 내보내지 않는지 (테스트가 실제로 문자열을 찾습니다)
- 파일 부작용: `export` 가 **있는 파일을 덮지 않는지**, `--force` 일 때만 쓰는지

## 한계 (모르는 것은 통과로 바꾸지 않는다)

- **코드는 정규식으로 훑습니다.** 컴파일러가 아닙니다. `os.environ[name]`·`process.env[name]` 같은
  동적 키는 '없다'고 하지 않고 따로 알립니다.
- **앱을 띄우지 않습니다.** 런타임에 값이 실제로 채워지는지, 값이 유효한지는 모릅니다.
- **비밀 저장소 API 를 부르지 않습니다.** 값 없는 키 목록 파일만 읽고, 값이 섞여 있으면 **읽기를 거부**합니다.
- **저장소 밖에서 만드는 Secret 은 '모른다'고 말합니다.** 매니페스트에 없으면 `k8s-secretref-missing`(주의)로 남깁니다.
- **Base 이미지가 쓰는 변수는 모릅니다.** 예: `POSTGRES_PASSWORD` 를 이미지가 읽는지 코드가 읽는지는
  `key-declared-not-used`(참고)로만 알립니다.
- **k8s 에 적용하지 않습니다.** 서버에 붙지 않고, 파일에 적힌 것만 봅니다.
- **`.env` 의 값은 보고서에 나가지 않습니다.** 값 비교(불일치)는 마스킹된 형태로만 적습니다.

## 설치

```bash
cd day-21-env-guard
pip install -e ".[dev]"

env-guard check examples/before --store examples/store.json --env production
env-guard check examples/after  --store examples/store.json --env production --matrix
env-guard key examples/before DATABASE_URL
env-guard required examples/before
env-guard unused examples/after
env-guard store examples/after --store examples/store.json
env-guard compare examples/before examples/after --store examples/store.json
env-guard export examples/before --out /tmp/.env.example
env-guard rules --area 비밀
env-guard explain public-prefix-secret
```

종료 코드: **0 통과 · 1 주의 · 2 보류 · 3 파일이 이미 있음 · 4 경로 없음**.

MCP 서버로:

```json
{"mcpServers": {"env-guard": {
  "command": "python", "args": ["-m", "env_guard.server"],
  "env": {"ENV_GUARD_DIR": "/path/to/repo"}}}}
```

`ENV_GUARD_DIR` 를 주면 경로가 그 폴더 안으로 제한됩니다.

## 실측 스크립트 (저장소에 데이터는 넣지 않습니다)

```bash
pip install python-dotenv        # 대조용 (배포물 의존성 아님)
python3 tools/fetch_corpus.py    # 공개 저장소에서 견본·작은 저장소 클론 (work/ 아래)
python3 tools/measure.py         # 견본 통계·18곳 감사·python-dotenv 대조
python3 tools/demo.py            # before → after
```

## 파일

```text
env_guard/
  dotenv.py      .env 문법 → 키·값·flag (export·공백·따옴표·중복·CRLF·BOM·${})
  code.py        소스 → 읽는 키 (python·js·ts·go·ruby·php·shell) + 동적 키·통째 출력·상수 비밀
  settings.py    compose · k8s(ConfigMap·Secret·워크로드) · Dockerfile · 워크플로 · gitignore
  store.py       저장소 키 목록 (값이 오면 거부)
  keys.py        이름·값의 모양 (비밀 이름·공개 접두사·자리표시자·마스킹)
  project.py     폴더 → 층 · 읽는 자리 · 오브젝트 참조 · git 상태
  rules.py       규칙 53종과 검사
  audit.py       점수·판정·키×층 행렬·고칠 순서·전후 비교
  report.py      사람이 읽는 글 · JSON · 행렬 · export 초안
  server.py      MCP 13툴 (stdio)            cli.py  CLI
tests/           380 passed (in-memory · stdio MCP 포함)
examples/        before · after · store.json · store-with-values.json
reels/           build_reels.py · build_audio.py · verify.py · fonts
reels-day21.mp4  1080×1920 · 20.5초 · H.264 High + AAC 48kHz · 직접 합성한 사운드
```

MIT License.
