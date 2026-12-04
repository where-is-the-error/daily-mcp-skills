# ci-guard — 워크플로를 올리기 전에, 이 워크플로가 '무엇을 할 수 있는지' 잰다

**공개 자료 2개에서 설계만 가져와 만든 새 MCP 서버 (Day 18).**
워크플로 파일 하나를 열어 **트리거 · GITHUB_TOKEN 권한 · 액션 공급망 · 셸 주입 · 시크릿 · 산출물 · 러너**를
규칙 **62종**으로 재고 **통과 / 주의 / 보류**로 판정합니다. 그리고 **권한만 새 파일에서 기계적으로 고친 뒤**
같은 규칙으로 다시 재서 전/후를 보여 줍니다.

```text
$ ci-guard check examples/pr-target-pwn.yml

pr-target-pwn.yml — PR labeler · 트리거 pull_request_target · 잡 1 · 단계 3 · 액션 2 (SHA 고정 0) · 시크릿 1곳 · 권한 없음 (저장소 기본값)

점수 0/100 · 판정 보류 · 규칙 62종 확인
막음 5 · 주의 4 · 참고 1
영역: 트리거 3 · 권한 1 · 공급 2 · 주입 2 · 산출물 1 · 러너 1

■ pr-target — pull_request_target 으로 돕니다
    on · 줄 3 · pull_request_target
■ pr-target-head — PR 머리를 그대로 받아 옵니다
    잡 label · 단계 1 · 줄 10 · ref: ${{ github.event.pull_request.head.sha }}
■ inject-title — 제목이 셸로 들어갑니다
    잡 label · 단계 2 · 줄 14 · ${{ github.event.pull_request.title }}
    | echo "PR title: ${{ github.event.pull_request.title }}"
▲ unpinned-tag — 태그로 고정 (@v4)
    잡 label · 단계 1 · 줄 10 · actions/checkout@v4
· timeout-missing — 시간 제한이 없습니다
```

```text
$ ci-guard check examples/pr-before.yml      # 49점 · 보류 (제목 주입 + 권한 없음 + @v4 + 체크아웃 토큰)
$ ci-guard check examples/pr-after.yml       # 100점 · 통과 (env 로 넘김 · 권한 · SHA · persist-credentials: false)
```

---

## 왜 이 도구가 필요한가 (규칙의 근거)

1. **`${{ }}` 는 셸보다 먼저, 글자로 바뀐다.** `run:` 은 표현식을 치환한 **뒤** 셸에 넘어갑니다.
   `echo "${{ github.event.pull_request.title }}"` 는 제목이 `$(…)` 를 품고 있으면 그대로 실행합니다.
   큰따옴표는 셸이 나중에 해석하는 것이라 이미 들어간 `$( )` 를 막지 못합니다. **홑따옴표만** 막습니다.
2. **`pull_request_target` 은 base 에서 돌지만 시크릿과 쓰기 토큰을 들고 돈다.** 여기서 PR 머리를
   체크아웃하면 남의 코드가 내 시크릿을 든 러너에서 실행됩니다(pwn request).
3. **`permissions` 를 안 적으면 저장소 기본값**을 쓴다. 오래된 저장소는 write-all 이다.
   반대로 한 번이라도 적으면 **적지 않은 스코프는 none** 이 된다.
4. **태그는 고정이 아니다.** `@v4` 는 옮겨질 수 있고, 40자리 커밋 SHA 만 안 옮겨진다.
   (`$/경로`·`./경로` 는 저장소 안이라 항상 실행 중인 커밋을 가리킨다.)
5. **체크아웃은 토큰을 `.git/config` 에 남긴다.** 그 폴더를 산출물로 올리면 토큰이 산출물에 들어간다.
6. **`$GITHUB_ENV` 에 쓴 값은 다음 단계의 환경변수**가 된다. 남의 값이 줄바꿈을 품으면 그 줄이 새 변수가 된다.

## 원본 2개 (설계만 가져왔고 코드는 복사하지 않았다)

| # | 원본 | 무엇을 가져왔나 | 라이선스 | 규모 | 최근 푸시 |
|---|---|---|---|---|---|
| 1 | [github/awesome-copilot — `github-actions-ci-cd-best-practices.instructions.md`](https://github.com/github/awesome-copilot/blob/main/instructions/github-actions-ci-cd-best-practices.instructions.md) | **에이전트 지침** 문서. "가변 태그를 쓰지 않는다 · GITHUB_TOKEN 은 최소 권한 · 시크릿은 로그로 내보내지 않는다 · OIDC 로 열쇠 없는 인증 · 캐시·동시성·산출물" — 규칙의 **권고 기준**을 여기서 가져옴 | MIT | ★ 41,816 | 2026-12-03 |
| 2 | [zizmorcore/zizmor — `docs/audits.md`](https://github.com/zizmorcore/zizmor/blob/main/docs/audits.md) | **감사 규칙 분류** 43종 중 `template-injection`·`dangerous-triggers`·`unpinned-uses`·`excessive-permissions`·`artipacked`·`cache-poisoning`·`github-env`·`secrets-inherit`·`overprovisioned-secrets` 등의 **관점과 이름**을 참고 | MIT | ★ 7,239 | 2026-12-02 |
| 참고 | [semgrep/mcp](https://github.com/semgrep/mcp) | **MCP 서버 쪽 설계**: 규칙 기반 스캔 · 심각도 · "찾기만 하고 조용히 고치지 않는다" · 게이트 판정 | MIT | ★ 688 | 2025-10-28 |

> 이 시리즈는 보통 **공개 MCP 서버/스킬 2개**를 섞습니다. Day 18 의 원본 2는 MCP 서버가 아니라
> **정적 분석기의 규칙 목록**이고, 원본 1도 MCP 서버가 아니라 **Copilot 이 읽는 에이전트 지침**입니다.
> 유형을 숨기지 않고 적습니다 — 가져온 것은 셋 다 **설계와 관점**뿐, 코드는 한 줄도 복사하지 않았습니다.
> (MCP 서버로서의 형태는 참고 항목인 semgrep/mcp 를 따랐습니다.)

### 원본과 다른 점 (왜 새로 만들었나)

- **실행하지 않는다.** zizmor 는 Rust CLI, semgrep 은 룰 엔진을 부른다. 여기는 YAML 을 직접 읽어
  오프라인·의존성 없이(파이썬 + PyYAML) 같은 관점을 잰다. CI 안에서 돌리기 쉽다.
- **줄 번호와 문장을 같이 낸다.** finding 마다 파일의 몇 번째 줄인지, 그 줄이 무엇인지 적는다.
  SARIF 2.1.0 으로도 낸다 — GitHub code scanning 에 그대로 올릴 수 있다.
- **셸 주입을 '인용부호 상태'까지 본다.** 홑따옴표 안이면 셸이 건드리지 않으므로 막지 않는다.
  env 로 한 번 옮겨 담은 값(오염 전파)도 따라간다.
- **고치기는 권한 두 가지뿐, 새 파일에만.** 액션 SHA 는 네트워크 없이 확인할 수 없으므로 지어내지 않는다.

## 규칙 62종

| 영역 | 수 | 무엇을 보나 | 예 |
|---|---|---|---|
| 트리거 | 7 | 누가 이 워크플로를 깨우나 | `pr-target` · `pr-target-secrets` · `workflow-run-chain` · `issue-comment-shell` |
| 권한 | 8 | GITHUB_TOKEN 이 무엇을 할 수 있나 | `permissions-missing` · `permissions-write-all` · `contents-write-on-pr` · `permission-typo` |
| 공급 | 12 | 액션을 어디서 얼마나 고정해 부르나 | `unpinned-tag` · `unpinned-branch` · `typosquat` · `local-action-missing` · `uses-expression` |
| 주입 | 11 | 남의 글자가 셸·환경변수로 들어가나 | `inject-title` · `inject-branch` · `inject-env-file` · `env-taint` |
| 셸 | 5 | 셸을 쓰는 습관 | `curl-pipe-shell` · `secret-echo` · `pipefail-missing` |
| 시크릿 | 6 | 시크릿이 어디로 가나 | `secrets-inherit` · `secret-in-if` · `hardcoded-credential` |
| 산출물 | 4 | 산출물·캐시로 무엇이 새나 | `artifact-git` · `checkout-persist` · `cache-in-pr-target` |
| 러너 | 3 | 어느 기계에서 도나 | `self-hosted` · `runs-on-unknown` · `timeout-missing` |
| 형식 | 6 | 읽히는가, 겹치지 않는가 | `unparsable` · `duplicate-key` · `needs-unknown` |

심각도는 셋: **막음 20종 · 주의 31종 · 참고 11종**. 점수는 100 에서 막음 25 · 주의 8 · 참고 2 를 뺀다.
**막음이 하나라도 있으면 점수가 90이어도 판정은 보류**다. 규칙마다 `왜 / 문제 아닌 때 / 고치기`를 함께 적었다
(`ci-guard explain unpinned-tag`).

## 툴 13개 (MCP)

| 툴 | 하는 일 |
|---|---|
| `open_workflow` | 파일을 읽고 ref 를 준다 (원본은 쓰지 않음) |
| `check_workflow` | 규칙 62종 → 점수·판정 |
| `find_problems` | 걸린 것만 (기본 막음 등급) |
| `job_report` | 잡마다 환경·권한·시간·시크릿·단계 |
| `uses_report` | 부르는 액션과 고정 방식 |
| `injection_report` | 셸에 닿는 표현식의 출처·인용부호·줄 |
| `secret_report` | 시크릿이 지나는 자리 |
| `rule_catalog` / `explain_rule` | 규칙 목록 / 규칙 하나의 뜻 |
| `fix_plan` | 자동(권한) / 수동(SHA) 제안 |
| `apply_fix` | 새 파일에 적용 후 다시 재서 비교 |
| `compare_workflows` | 전/후 점수·규칙 차이 |
| `overview` | 이 서버가 서는 자리와 못 하는 것 |

## 검증

### 테스트 **464 passed**

```text
$ python -m pytest
464 passed in 6.8s
```

- 규칙 62종 **전부**에 "이 워크플로에서 걸린다"는 예를 붙여 두고 매번 확인한다 (`tests/test_catalog_coverage.py`).
  새 규칙에 예가 없으면 그 테스트가 먼저 깨진다.
- 오탐 방지도 테스트한다: 홑따옴표 안 표현식 · SHA 고정 · `persist-credentials: false` · 정적 행렬 ·
  `::add-mask::` · `$GITHUB_OUTPUT` 로 보내는 echo · 파이프로 넘기는 시크릿.
- MCP 서버는 in-memory 클라이언트와 **stdio 실제 기동** 두 방법으로 13개 툴을 모두 부른다.

### 실측① — 공개 워크플로 **111개**

공개 저장소 20곳의 `.github/workflows` 에서 받아 재었다 (받은 곳·주소는 `corpus/manifest.json`,
`tools/fetch_corpus.py` 로 재현).

| 항목 | 값 |
|---|---|
| 파일 | **111** (읽힘 111 · 읽기 실패 **0**) |
| 잡 / 단계 / run 단계 | **426** / **2,649** / **1,295** |
| `uses:` 액션 | **1,351** |
| 그중 SHA 고정 | **1,150 (85.1%)** |
| run 안의 `${{ }}` | **249** |
| 그중 남의 값이 셸로 닿는 자리 | **155** |
| 판정 | 통과 **32** · 주의 **74** · 보류 **5** |
| 점수 | 평균 **68.6** · 중앙값 **82** · 0점 11 |
| 걸린 규칙 | 31/62종 · 막음 **9** · 주의 **474** · 참고 **613** |

많이 걸린 규칙: `timeout-missing` 243 · `unpinned-tag` 199 · `checkout-persist` 122 ·
`pipefail-missing` 95 · `inject-unquoted` 92 · `deprecated-action` 55 · `secrets-inherit` 40 ·
`inject-output` 37 · `runs-on-unknown` 27 · `unknown-owner` 27 · `env-taint` 25.

막음 9건은 전부 `pr-target`(5) 과 `pr-target-secrets`(4) 다 — 큰 저장소들도 라벨링·알림용으로
`pull_request_target` 을 시크릿과 함께 쓴다. (그 5개 파일이 '보류'다.)

### 실측② — 같은 것을 두 방법으로 세기 (교차검증)

정규식으로 센 수와 파서가 만든 수를 맞대어 본다 (`tools/crosscheck.py`).

| 무엇 | 정규식 | 파서 | 일치한 파일 |
|---|---|---|---|
| `uses:` | 1,419 | 1,421 | 110/111 |
| 잡 이름 | 424 | 426 | 109/111 |
| 걸린 규칙의 줄 번호가 파일 안·`${{ }}` 포함 | — | 1,096건 | **어긋남 0건** |

차이 2+2 는 둘 다 설명된다.
· `microsoft/vscode` 의 `component-fixtures.yml` 은 **YAML 앵커**로 같은 단계(`&image-node`)를
  두 잡이 함께 쓴다 — 줄은 12개, 실제 실행 단계는 14개.
· `python/cpython` 의 `all-required-green:  # This job does nothing…`, `vercel/next.js` 의
  `test-dev: # TODO` — 잡 이름 줄에 **주석**이 붙어 정규식이 놓쳤다(파서는 읽는다).

### 실측③ — 예제 before → after

| 파일 | 점수 | 판정 | 막음 | 주의 |
|---|---|---|---|---|
| `examples/pr-before.yml` | **49** | 보류 | 1 (`inject-title`) | 3 (`permissions-missing`·`unpinned-tag`·`checkout-persist`) |
| `examples/pr-after.yml` | **100** | 통과 | 0 | 0 |

`fix` 는 권한만 자동으로 고친다: `pr-target-pwn.yml` 에 적용하면 막음 5 → 5, 주의 4 → 3 —
**권한을 고쳐도 pwn request 는 안 없어진다**는 것을 숫자로 보여 준다. 나머지는 사람이 고칠 몫이다.

### 실측④ — 실측이 도구를 고친 경우

처음 규칙은 `$/경로` 를 "읽을 수 없는 uses"로 막았다. 코퍼스에서 CPython·Next.js·Vite·Home Assistant 가
그 표기를 쓰길래 확인해 보니, GitHub 의 **저장소 루트 표기**(실행 중인 커밋을 가리켜 항상 고정)였다.
그래서 로컬 액션으로 읽게 고쳤고, 막음 84건이 사라졌다 — **지어낸 규칙을 코퍼스가 반박한 셈**이다.

## 안전 장치

- **원본을 쓰지 않는다.** `fix` 는 새 파일에만 쓰고, 같은 이름이 이미 있으면 거부한다.
- **고친 뒤 스스로 확인한다.** 다시 읽어 ①읽히는지 ②잡·단계 구성이 같은지 ③점수가 안 내려갔는지.
  하나라도 어긋나면 파일을 쓰지 않고 멈춘다.
- **SHA 를 지어내지 않는다.** 네트워크를 쓰지 않으므로 태그→SHA 확인은 사람이 한다. 확인 명령만 준다.
- 판정은 셋뿐이고 exit code 가 같다: 통과 0 · 주의 1 · 보류 2 (읽기 실패 3).

## 한계

- **워크플로를 실행하지 않는다.** 정적으로만 센다 — "이렇게 하면 무엇이 실행되는가"의 근사다.
- **액션 안쪽 코드를 읽지 않는다.** 부르는 쪽의 고정 여부만 본다(composite action 내부는 안 본다).
- **네트워크를 쓰지 않는다.** 태그가 지금 어느 SHA 인지, 그 SHA 가 진짜인지 확인하지 않는다.
- **저장소 설정을 모른다.** 기본 GITHUB_TOKEN 권한·포크 정책·environment 승인 규칙은 파일 밖에 있다.
- **표현식의 타입·문법을 전부 검증하지 않는다.** 그건 actionlint 의 일이다.
- **비밀값이 유효한지 확인하지 않는다.** 모양만 본다(마스킹해서 보여 준다).
- `inject-*` 는 **문자열 대입**을 본다. 값이 숫자·SHA 처럼 안전한 모양이어도 '남의 값'이면 막음으로 센다 —
  모르는 것을 통과로 바꾸지 않는다는 쪽을 택했다.

## 설치 · 실행

```bash
cd day-18-ci-guard
pip install -e ".[dev]"

ci-guard check .github/workflows/ci.yml      # 점수·판정 (exit 0/1/2)
ci-guard scan .github/workflows --sarif > ci.sarif
ci-guard jobs ci.yml                          # 잡마다 권한·환경·시크릿
ci-guard uses ci.yml                          # 액션 고정 현황
ci-guard inject ci.yml                        # 셸에 닿는 표현식
ci-guard secrets ci.yml
ci-guard rules --domain 주입                  # 규칙 목록
ci-guard explain env-taint                    # 규칙 하나의 뜻
ci-guard plan ci.yml                          # 자동/수동 제안
ci-guard fix ci.yml --out ci.min.yml          # 권한만, 새 파일에
ci-guard compare ci.yml ci.min.yml            # 다시 재서 비교
ci-guard pin ci.yml                           # 태그→SHA 확인 명령
```

MCP 로 붙이기:

```json
{"mcpServers": {"ci-guard": {
  "command": "python", "args": ["-m", "ci_guard.server"],
  "env": {"CI_GUARD_DIR": "/path/to/repo"}}}}
```

`CI_GUARD_DIR` 를 주면 상대 경로가 그 폴더 안으로 제한된다.

### 실측 재현

```bash
python3 tools/fetch_corpus.py --out corpus --limit 6   # 공개 워크플로 받기 (gh 로그인 필요)
python3 tools/corpus_probe.py --dir corpus             # 규칙 62종으로 재기
python3 tools/crosscheck.py --dir corpus               # 정규식 ↔ 파서 교차검증
python3 reels/build_audio.py && python3 reels/build_reels.py && python3 reels/verify.py
```

## 폴더

```text
day-18-ci-guard/
  ci_guard/
    yamlload.py   # on: 을 불리언으로 안 읽기, 줄 번호, 겹친 키, 앵커·병합
    model.py      # Workflow·Job·Step (판정하지 않음)
    parse.py      # 트리거 네 모양, 잡·단계, 재사용 워크플로
    refs.py       # uses: 분류 (action/docker/local/expression), 고정 방식, typosquat
    shell.py      # ${{ }} 자리·출처·인용부호·싱크, 오염 전파, 셸 습관
    perms.py      # 스코프·값
    rules.py      # 규칙 62종 (왜/문제 아닌 때/고치기)
    audit.py      # 점수·판정·여러 파일·비교
    report.py     # 글·JSON·SARIF
    fix.py        # 권한만, 새 파일에, 스스로 확인
    server.py     # MCP 13툴 (stdio·in-memory)
    cli.py        # 명령줄
  tests/          # 464
  tools/          # fetch_corpus · corpus_probe · crosscheck
  examples/       # good · fixable · pr-target-pwn · pr-before · pr-after
  reels/          # build_reels · build_audio · verify
  reels-day18.mp4 · reels-day18-poster.png · instagram-caption.md
```

## 라이선스

이 패키지의 코드는 MIT (저장소 LICENSE). 원본 2개(github/awesome-copilot, zizmorcore/zizmor)와
참고 1개(semgrep/mcp)는 모두 MIT 이며, **설계·관점만 참고하고 코드는 복사하지 않았다.**
가져온 관점은 위 표에 적었다.
