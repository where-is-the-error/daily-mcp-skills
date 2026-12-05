# docker-guard — 빌드하기 전에, 이 이미지가 '무엇을 담게 되는지' 잰다

**공개 자료 2개에서 설계만 가져와 만든 새 MCP 서버 (Day 19).**
Dockerfile·빌드 컨텍스트·이미지 tar 를 열어 **기반 이미지 · 사용자 · 비밀 · 컨텍스트 · 설치 · 레이어 · 실행**을
규칙 **58종**으로 재고 **통과 / 주의 / 보류**로 판정합니다. 그리고 **플래그와 .dockerignore 만 새 파일에 고친 뒤**
같은 규칙으로 다시 재서 전/후를 보여 줍니다.

```text
$ docker-guard check examples/Dockerfile.before --context examples/context

Dockerfile.before — Dockerfile · 스테이지 1 · 지시어 13 · RUN 7 · COPY/ADD 1
· 베이스 node:latest · 마지막 USER (없음=root) · 컨텍스트 파일 7개 / 1KB

점수 0/100 · 판정 보류 · 규칙 58종 확인
막음 7 · 주의 11 · 참고 7

■ context-secret-file — 컨텍스트로 나가는 비밀 파일
    .env · 빌드 데몬으로 보내집니다 — 환경변수 파일 (120바이트)
■ copy-dot-secret — `COPY . .` 가 비밀 파일까지 옮깁니다
    COPY . · COPY . . 가 비밀 파일 2개를 이미지로 옮깁니다: .env, .npmrc
■ user-root-explicit / perm-world-writable / env-secret-literal / arg-secret-default …
```

```text
$ docker-guard check examples/Dockerfile.context --context examples/context   # 고친 뒤
점수 98/100 · 판정 통과 (참고 1 — 다이제스트로 고정하라는 안내)

$ docker-guard image postgres_16-alpine.tar
레이어 10개 · 283.7MB · 파일 3,864 · User (비어 있음=root) · 다이제스트 대조 10/10 — 일치
지웠지만 레이어에 남은 파일 1개 (앞 레이어에서 꺼낼 수 있습니다)
```

---

## 왜 이 도구가 필요한가 (규칙의 근거)

1. **레이어는 지우는 게 아니라 덮습니다.** `RUN rm .env` 는 앞 레이어를 지우지 않고 whiteout 한 줄을
   새 레이어에 더합니다. `docker save` 로 이미지를 풀면 앞 레이어 블롭에서 그 파일을 **그대로 꺼낼 수 있습니다.**
   (예제 `demo-deleted-secret`: 최종 파일 시스템에 `.env` 없음 · 블롭에 55바이트 그대로.)
2. **`ARG`·`ENV` 는 이미지에 남는 자리가 다릅니다.** `ARG` 값은 `history.created_by` 에, `ENV` 값은
   `config.Env` 에 남습니다. 지워서 다시 빌드하지 않으면 둘 다 남습니다.
3. **`.dockerignore` 는 루트만 잡지 않습니다 — 정확히는 `*` 가 `/` 를 넘지 않습니다.** `*.env` 는 루트만,
   `**/.env*` 는 어느 깊이든 잡습니다. 패턴에 `/` 가 없어도 부모 디렉터리 이름이 맞으면 아래 전체가 걸립니다.
4. **`Dockerfile` 과 `.dockerignore` 는 빼도 보내집니다.** 그래서 "컨텍스트에서 지웠다"가 "안 보낸다"가 아닙니다.
5. **`USER` 가 없으면 베이스 이미지 기본값**을 씁니다. 이 파일만 보고 root 라고 단정할 수 없어서,
   명시적 `USER root` 는 **막음**, `USER` 없음은 **주의**로 나눴습니다.
6. **`COPY --from=builder / /app`** 은 빌드 도구·캐시·중간 산출물까지 최종 이미지로 옮깁니다.
7. **`curl … | sh`** 는 받은 것이 무엇인지 확인할 지점이 없습니다. 체크섬이 없으면 그대로 실행됩니다.

## 원본 2개 (설계만 가져왔고 코드는 복사하지 않았다)

| # | 원본 | 무엇을 가져왔나 | 라이선스 | 규모 | 최근 푸시 |
|---|---|---|---|---|---|
| 1 | [ckreiling/mcp-server-docker](https://github.com/ckreiling/mcp-server-docker) | **MCP 서버 설계**: `plan → apply` 두 단계 · **위험한 옵션은 도구가 거부**한다(`--privileged`·`--cap-add` 미지원) · "민감한 값은 도구·모델에 넘기지 않는다"는 전제 · 자원은 목록 대신 템플릿으로 좁혀 읽기 | GPL-3.0 | ★ 762 | 2026-08-07 |
| 2 | [docker/hub-mcp](https://github.com/docker/hub-mcp) | **MCP 서버 설계**: **태그와 다이제스트를 나눠** 다룬다 · 태그 존재/상세(`read_repository_tag`)를 먼저 확인 · 검색은 좁힌 파라미터로 | Apache-2.0 | ★ 173 | 2026-10-14 |
| 참고 | [hadolint/hadolint](https://github.com/hadolint/hadolint) | **검사 항목의 관점** (DL3002·DL3008·DL3009·DL3018·DL3025·DL3042·DL4006·DL3059). 코드는 쓰지 않았고, 대조에만 씁니다 (아래 실측) | GPL-3.0 | ★ 12,564 | 2026-10-19 |
| 참고 | [immanuwell/dockerfile-roast](https://github.com/immanuwell/dockerfile-roast) | **규칙 묶음의 관점** (보안·재현성·크기·캐시·패키지 설치·런타임) | MIT | ★ 1,156 | 2026-11-29 |

> 원본 2개는 **MCP 서버**입니다. 검사 항목의 근거는 Docker 문서(.dockerignore·Dockerfile reference)와
> OCI 이미지 규격(whiteout·manifest·diff_ids)입니다. hadolint 는 **대조용**으로만 쓰고 배포물에 넣지 않습니다.

## 재는 것 — 규칙 58종

| 영역 | 수 | 예 |
|---|---|---|
| 기반 | 4 | 태그 없음·`:latest`·다이제스트 없음·**지원 종료 버전**(표 기준일 2026-12-05) |
| 사용자 | 4 | `USER` 없음(주의)·**`USER root`(막음)**·sudo·`chmod 777` |
| 비밀 | 9 | ARG 기본값·ARG 선언·ENV 값·명령 안의 토큰·URL 자격 증명·비밀 파일 COPY·시크릿 마운트 없음 |
| 컨텍스트 | 11 | `.dockerignore` 없음·**비밀 이름 파일이 전송됨**·`COPY . .` 누출·`.git`·부산물·100MB 초과·`ADD` 원격 URL |
| 설치 | 13 | `--no-install-recommends`·apt 목록 지우기·update 분리·upgrade·버전 고정(apt/apk/pip)·`npm ci`·`curl \| sh`·체크섬 없음 |
| 레이어 | 3 | **다른 RUN 에서 지운 파일**·의존성 설치보다 앞선 `COPY .`·연속 RUN |
| 실행 | 6 | CMD 없음·shell 형식 CMD·HEALTHCHECK·WORKDIR·`pipefail`·빌더 전체 복사 |
| 이미지 | 8 | **config 의 root**·**config.Env 비밀**·**history 비밀**·**지웠지만 남은 파일**·비밀 파일·크기·레이어 수·**다이제스트 불일치** |

규칙 하나에 **왜 문제인지 · 고치는 방법 · 기계적으로 고쳐도 되는지**를 붙여 두고,
`rule_catalog`·`explain_rule` 로 그 자리에서 꺼내 볼 수 있습니다.
자동 수정은 **뜻이 안 바뀌는 4가지**(apt `--no-install-recommends`, apt 목록 지우기, apk `--no-cache`,
pip `--no-cache-dir`)와 **새 `.dockerignore`** 뿐입니다. `USER`·비밀·COPY 범위는 사람이 판단합니다.

## 툴 16개

```text
open_dockerfile(context=…) · open_context · open_image
check · find_problems · context_report · secret_report · layer_report · image_config
fix_plan · apply_fix · write_dockerignore · compare_reports
rule_catalog · explain_rule · overview
```

- **읽기**: `open_dockerfile`(컨텍스트 함께) · `open_context`(폴더가 데몬으로 무엇을 보내는지) ·
  `open_image`(`docker save` tar · OCI 레이아웃)
- **재기**: `check`(58종) · `find_problems` · `context_report` · `secret_report` · `layer_report` · `image_config`
- **고치기**: `fix_plan`(dry run) → `apply_fix`(새 파일, 다시 재서 비교) · `write_dockerignore`(후보만)
- **알아보기**: `rule_catalog` · `explain_rule` · `overview`

## 실측 ①: 공개 Dockerfile 150개

`tools/fetch_corpus.py` 로 GitHub 코드 검색에서 모은 **18개 저장소 150개 Dockerfile**
(파일은 저장소에 넣지 않습니다).

| 항목 | 값 |
|---|---|
| 파일 | **150개** · 지시어 **2,519** · 스테이지 평균 **2.1** |
| 판정 | **주의 115 · 보류 24 · 통과 11** · 점수 중앙값 **80** |
| 걸린 규칙 | **34종 / 58종** |
| 시간 | **0.32초** (2.1ms/파일) |
| 가장 많이 걸린 것 | `base-no-digest` 144 · `no-healthcheck` 138 · **USER 없음 114** · `no-workdir` 76 · `apt-unpinned` 73 |

### hadolint 과 같은 파일을 두 번 재 보니

`tools/crosscheck.py` — 같은 의미의 규칙만 골라 파일 단위로 대조했습니다.

| 규칙 | 둘 다 | 우리만 | hadolint만 | 일치율 |
|---|---|---|---|---|
| USER root (DL3002) | 1 | 0 | 1 | **99.3%** |
| apt 버전 고정 (DL3008) | 41 | 13 | 2 | **90.0%** |
| apt 목록 지우기 (DL3009) | 13 | 16 | 2 | **88.0%** |
| apk 버전 고정 (DL3018) | 32 | 4 | 5 | **94.0%** |
| pip --no-cache-dir (DL3042) | 2 | 5 | 2 | **95.3%** |
| CMD/ENTRYPOINT JSON (DL3025) | 7 | 2 | 5 | **95.3%** |
| pipefail (DL4006) | 44 | 1 | 1 | **98.7%** |

어긋난 자리는 대부분 **의도한 차이**였습니다.
- `apt-no-clean`·`pip-no-cache` 의 '우리만' 여럿은 **heredoc `RUN <<EOF` 안쪽**입니다.
  hadolint 2.15 는 이 파일들에 `DL1000`(문법 오류)을 냈고(코퍼스 18건), 이 도구는 본문을 읽습니다.
- `xx-apt-get install` 같은 **다른 도구 이름 안의 글자**는 처음엔 같이 잡혔다가, 경계를 고쳐 뺐습니다.
  `uv pip install` 도 마찬가지입니다(uv 는 `--no-cache` 를 씁니다).
- `many-run` 은 hadolint `DL3059`(2개 이상·모든 스테이지)와 정의가 달라 표에서 뺐습니다 —
  이 도구는 **마지막 스테이지의 붙어 있는 RUN 3개 이상**만 봅니다.

## 실측 ②: 공개 폴더 36곳을 빌드 컨텍스트로

`docker/awesome-compose` 를 클론해, Dockerfile 이 있는 폴더마다 `docker build <폴더>` 를 했다고 치고 셌습니다
(`tools/context_probe.py`, 파일은 저장소에 넣지 않습니다).

| 항목 | 값 |
|---|---|
| 컨텍스트 | **36곳** (저장소 루트 포함) · 보내지는 파일 **919개** · **24.8MB** |
| `.dockerignore` 가 있는 곳 | **8 / 36** |
| 후보 `.dockerignore` 적용 | **24.8MB → 11.6MB (53.4% 줄음)** · 남는 비밀 이름 파일 **0개** |
| 가장 큰 컨텍스트 | 저장소 루트 하나가 **18.4MB** (`.git` 포함) |

여기서 규칙 하나를 고쳤습니다. 처음엔 **이름만 보고** `.npmrc` 11개를 "비밀"로 셌는데,
내용을 보니 전부 `ignore-scripts=true` 였습니다. 그래서 `.npmrc`·`.netrc`·`.pypirc`·`.htpasswd` 는
**내용에 `_auth`·token·password 가 있을 때만** 비밀로 부릅니다. (이름만 세는 도구는 여기서 11건 오탐입니다.)

## 실측 ③: 공개 이미지 5개를 풀어서

Docker 데몬 없이 registry v2 API 로 받아 `docker save` 모양으로 다시 담아 읽었습니다 (`tools/pull_image.py`).

| 이미지 | 레이어 | 크기 | 파일 | 지운 파일 | 비밀 이름 | 다이제스트 | 시간 |
|---|---|---|---|---|---|---|---|
| alpine:3.20 | 1 | 7.7MB | 517 | 0 | 0 | 1/1 | 37ms |
| nginx:1.27-alpine | 8 | 47.3MB | 2,208 | 0 | 0 | 8/8 | 186ms |
| node:22-slim | 5 | 221.7MB | 7,292 | 0 | 0 | 5/5 | 634ms |
| postgres:16-alpine | 10 | 283.7MB | 3,864 | **1** | 0 | 10/10 | 1.7초 |
| python:3.12-slim | 4 | 117.8MB | 5,573 | 0 | 0 | 4/4 | 0.4초 |

- 레이어 다이제스트 **28/28 일치** — 레이어를 읽는 방식이 config 의 `rootfs.diff_ids` 와 맞습니다.
- 공개 이미지 5개 모두 **`config.User` 가 비어 있습니다(root)** → 판정 보류. 사실과 일치합니다.
- 실제로 지워진 파일은 postgres 의 **1개**(`usr/lib/libz.so.1.3.2`)였습니다.
  공개 이미지는 비밀을 지우고 남기는 일이 드물어, **지운 비밀**은 합성 이미지로 따로 증명했습니다:
  최종 파일 시스템에 `.env` 없음 · 앞 레이어 블롭에 55바이트 그대로 · 판정 **보류**(`image-deleted-file`).

## 실측 ④: 예제 before → after

`tools/demo.py` — `examples/context`(가짜 `.env`·`.npmrc`·`node_modules`·`dist`)를 그대로 씁니다.

| | 전 | 후 |
|---|---|---|
| 점수·판정 | **0/100 · 보류** | **98/100 · 통과** |
| 막음 | **7** | **0** |
| 걸린 규칙 | 25 | 1 (다이제스트 안내) |
| 컨텍스트 파일 | 7 | 4 |
| 보내지는 비밀 이름 파일 | **2** (`.env`·`.npmrc`) | **0** |

## 테스트

```text
$ python3 -m pytest tests
386 passed
```

`in-memory MCP` + **`stdio` 서브프로세스 MCP** 둘 다 붙여서 확인하고,
규칙 58종 전부에 **걸리는 예 / 안 걸리는 예**를 짝지어 두었습니다 (`test_catalog.py` 가
테스트가 닿지 않는 규칙을 실패로 만듭니다).

- Dockerfile 읽기: 이어짐·주석·`# escape=`·`# syntax=`·heredoc·JSON 형식·플래그·스테이지·`${}` 확장
- `.dockerignore`: Docker 문서의 패턴 표(`*/temp*`·`*/*/temp*`·`temp?`)·`!` 예외·부모 일치·마지막 일치
- 이미지: docker save · OCI 레이아웃 · whiteout(file/opaque) · `diff_ids` 대조 · gzip 레이어
- 고치기: 원본 불변 · 새 파일 · '잃은 것' 0(스테이지·베이스·지시어 수·CMD·COPY 대상)

## 한계 (모르는 것은 통과로 바꾸지 않는다)

- **빌드하지 않습니다.** Docker 데몬도 부르지 않고, 이미지도 만들지 않습니다 — 파일만 읽습니다.
- **이미지 안쪽을 실행해 보지 않습니다.** 파일 목록과 설정만 봅니다.
- **베이스 이미지의 내용·기본 사용자를 모릅니다.** 그래서 `USER` 없음은 '주의'이지 'root' 단정이 아닙니다.
- **비밀값이 진짜 유효한지 확인하지 않습니다.** 모양만 보고, 값은 **출력하지 않습니다**(길이만).
- 이미지 안 **임의 파일의 내용**은 보지 않습니다 — 설정 파일(`.env`·`config.*`·`*.ini` 등)만 봅니다.
  소스·문서까지 훑으면 오탐이 쏟아집니다(node:22-slim 에서 npm 문서·소스가 만든 오탐 38건을 지웠습니다).
- 태그가 지금 어느 다이제스트인지 **네트워크로 확인하지 않습니다**. 확인 명령만 알려 줍니다.
- `.dockerignore` 는 Docker 문서의 규칙대로 구현했지만 BuildKit 의 일부 예외(원격 컨텍스트·named context)는
  다루지 않습니다.

## 설치

```bash
cd day-19-docker-guard
pip install -e ".[dev]"

docker-guard check Dockerfile --context .
docker-guard check image.tar
docker-guard context . --with-suggestions
docker-guard fix Dockerfile --out Dockerfile.fixed
docker-guard ignore . --out .dockerignore.suggested
docker-guard rules --area 비밀
```

MCP 서버로:

```json
{"mcpServers": {"docker-guard": {
  "command": "python", "args": ["-m", "docker_guard.server"],
  "env": {"DOCKER_GUARD_DIR": "/path/to/repo"}}}}
```

## 실측 스크립트 (저장소에 데이터는 넣지 않습니다)

```bash
python3 tools/fetch_corpus.py      # 공개 저장소에서 Dockerfile 만 받아 옴
python3 tools/corpus_probe.py      # 150개를 재고 규칙별 통계
python3 tools/crosscheck.py        # hadolint 과 파일 단위 대조 (hadolint 는 대조용)
python3 tools/context_probe.py     # 실제 폴더를 빌드 컨텍스트로 보고 잰다
python3 tools/pull_image.py alpine:3.20 python:3.12-slim
python3 tools/image_probe.py       # 이미지 5개 + '지운 비밀' 합성 이미지
python3 tools/demo.py              # before → after
```

## 파일

```text
docker_guard/
  dockerfile.py   Dockerfile → 지시어·스테이지·변수 (BuildKit heredoc·플래그 포함)
  ignore.py       .dockerignore 패턴·컨텍스트 걷기·후보 생성·비밀 파일 판별
  secrets.py      비밀 모양(접두사·URL·이름+값·문맥 있는 엔트로피) · 값은 저장하지 않음
  rules.py        규칙 58종과 검사 (Dockerfile·컨텍스트·이미지)
  image.py        docker save · OCI · whiteout · diff_ids 대조
  audit.py        점수·판정·전후 비교
  fix.py          플래그 4종 + .dockerignore (원본 불변)
  report.py       사람이 읽는 글 · JSON
  server.py       MCP 16툴 (stdio)          cli.py  CLI
tests/            386 passed (in-memory · stdio MCP 포함)
examples/         before · after · context(가짜 비밀) · Dockerfile.context
reels/            build_reels.py · build_audio.py · verify.py · fonts
reels-day19.mp4   1080×1920 · 20.5초 · H.264 High + AAC 48kHz · -15.0 LUFS · -3.3 dBTP · 앞뒤 무음 0
```

MIT License.
