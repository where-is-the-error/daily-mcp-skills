# dep-guard — 새 의존성의 설치 버튼을 누르기 전에, 그 패키지가 무엇을 들고 오는지 잰다

**공개 MCP 2개를 섞어 만든 새 MCP 서버 (Day 14).**
매니페스트(`package.json` · `requirements.txt` · `pyproject.toml`)를 읽어, 의존성마다
**라이선스 · 취약점(OSV) · 유지보수 · 설치 훅 · 이름 유사성 · 핀 고정**을 규칙 **46종**으로 재고,
**막음 / 보류 / 통과**로 판정하며, 조언을 피하는 **가장 가까운 버전**을 찾아 줍니다.
검사는 스냅샷만 읽습니다 — 코드를 실행하지 않고, 설치하지 않고, 검사 중에 네트워크로 나가지 않습니다.

```text
매니페스트: examples/portfolio-app/package.json · npm · dev 2 · runtime 10
스냅샷이 있는 패키지 12/12

규칙 통과율 92/100 · 판정 막음 · 막음 3 · 주의 19 · 참고 21
의존성 12개 · 판정한 규칙 340회

설치 전에 고칠 것
  · axios 0.21.4 — HIGH GHSA-3g43-6gmg-66jw. axios Vulnerable to Credential Theft …
  · jsonwebtoken 8.5.1 — HIGH GHSA-8cf7-32gw-wr33. jsonwebtoken unrestricted key type …
  · request 2.88.2 — 알려진 취약점 1건, 고친 버전이 없습니다. 첫 번째 GHSA-p8p7-x288-28g6 (MODERATE).
```

```text
axios 0.21.4 → 안전한 다음 버전
  조언이 직접 말하는 수정 버전
    0.28.0  (스냅샷에 없음 — fetch 로 받아야 확인)
    0.30.3  (스냅샷에 있음)
  같은 major (덜 깨진다)
    0.34.0  (2026-09-16)
  major 를 넘는 안전 버전 (API 가 바뀔 수 있다)
    1.21.1  (2026-11-09)
```

> 재는 것은 레지스트리가 준 메타데이터와 OSV·deps.dev 조언 목록입니다.
> 패키지의 **코드가 안전한지**는 재지 않습니다 — 무엇을 확인했고 무엇을 확인하지 못했는지만 말합니다.

---

## 원본 2개

| 원본 | 라이선스 | 규모 (2026-11-30 확인) | 무엇을 가져왔나 |
|---|---|---|---|
| [StacklokLabs/osv-mcp](https://github.com/StacklokLabs/osv-mcp) | **Apache-2.0** | ★ 45 · 마지막 푸시 2026-11-24 · 툴 **3개**(버전/커밋으로 조회 · 배치 조회 · id 로 상세) | 취약점을 **패키지 이름이 아니라 (생태계, 이름, 버전)** 으로 묻는 태도. 조언에는 고친 버전(`fixed`)이 들어 있고, 그 값이 "다음에 무엇을 설치할지"의 근거가 된다. |
| [YawLabs/npmjs-mcp](https://github.com/YawLabs/npmjs-mcp) | **MIT** | ★ 6 · 마지막 푸시 2026-11-16 · 툴 **64개**(레지스트리 읽기·라이선스·보안 감사·의존성 분석·provenance·쓰기) | 레지스트리 메타데이터를 **판단의 재료**로 쓰는 태도: deprecated 표시, 설치 훅(`preinstall`/`install`/`postinstall`), 관리자 수, 버전별 라이선스, 직접 의존성 수. 읽기는 인증 없이 된다는 전제. |

원본 코드는 **한 줄도 복사하지 않았습니다.** 위 표는 두 저장소가 각각 고른 **질문**이고,
규칙 46종·점수·다음 버전 탐색·SPDX 해석·이름 거리 계산은 이 저장소에서 새로 썼습니다
(`dep_guard/rules.py`, `audit.py`, `spdx.py`, `typosquat.py`).

### 원본과 다른 점 (왜 새로 만들었나)

- 원본 1은 **취약점 하나**를, 원본 2는 **레지스트리 표면 전체**를 봅니다. 둘 다 "이걸 지금 설치해도 되나"라는
  한 질문에 답하지 않습니다 — 취약점이 없어도 AGPL 이면 배포할 수 없고, 라이선스가 MIT 여도
  `postinstall` 이 `curl | sh` 면 설치하는 순간 코드가 돕니다.
- 이 도구는 **여섯 축을 한 판정으로 접습니다**: 라이선스 · 취약점 · 버전/핀 · 유지보수 · 공급망 · 매니페스트.
- **모르는 것을 통과로 바꾸지 않습니다.** 스냅샷이 없으면 `package-not-found`(막음),
  그 버전을 OSV 에 물어보지 않았으면 `advisory-not-checked`(주의)로 말합니다.
  "조언 0건"과 "조회하지 않음"은 다른 사실입니다.
- **npm 과 PyPI 를 같은 규칙으로** 잽니다. 원본은 각각 한 생태계입니다.

---

## 툴 11개

| 툴 | 하는 일 |
|---|---|
| `read_manifest` | `package.json` · `requirements.txt` · `pyproject.toml` 을 읽어 의존성·묶음(runtime/dev/optional/peer)·해석 못 한 줄을 돌려주고 ref 를 준다 |
| `audit` | 의존성 전부에 규칙 46종 → 통과율·판정·막는 항목 (severity 필터, 정책 덮어쓰기) |
| `check_dependency` | 패키지 하나만 — 이름·범위·생태계로 |
| `find_problems` | 읽어 둔 매니페스트에서 걸린 항목만 (`block` · `warn` · `info`) |
| `license_policy` | 한 패키지의 버전별 라이선스를 허용/확인/막음으로 나눈다 (SPDX 식 해석) |
| `upgrade_path` | 조언·라이선스·deprecated 를 모두 피하는 가장 가까운 버전 + 조언이 말하는 수정 버전 |
| `typosquat_check` | 인기 이름과의 편집 거리·구분자·닮은꼴 글자, 스코프 혼동 |
| `compare_versions` | 같은 패키지의 두 버전 사이: 라이선스·의존성 수·관리자·설치 훅·조언 변화 |
| `package_facts` | 스냅샷에 적힌 사실만 (버전·날짜·라이선스·deprecated·훅·조언 수) |
| `rule_catalog` | 규칙 46종과 각 규칙의 `문제 아닌 때` |
| `overview` | 무엇을 하고 **무엇을 판정하지 않는지** |

### 규칙 46종 — 막음 12 · 주의 22 · 참고 12

| 장 | 수 | 예 |
|---|---|---|
| 라이선스 | 11 | `license-missing` · `license-network-copyleft`(AGPL·SSPL·BUSL) · `license-strong-copyleft`(GPL) · `license-weak-copyleft`(LGPL·MPL) · `license-source-conflict`(레지스트리 vs deps.dev) · `license-deprecated-id`(GPL-3.0 은 only 인지 or-later 인지 흐림) · `license-expression-complex`(`(MIT OR GPL-3.0-only)`) |
| 보안·버전 | 16 | `advisory-open`(고칠 버전 없음) · `advisory-fix-available` · `advisory-high`(CRITICAL·HIGH) · `advisory-malware` · `advisory-not-checked` · `version-yanked` · `version-wildcard` · `version-outdated-major` · `package-deprecated` |
| 유지보수 | 8 | `stale-release`(2년 넘게 릴리스 없음) · `single-maintainer` · `many-dependencies` · `requires-python-mismatch` · `low-adoption` |
| 공급망 | 8 | `typosquat-near-popular` · `scope-confusion` · `install-script` · `install-script-network`(curl·wget·eval) · `git-dependency` · `alias-dependency` |
| 매니페스트 | 3 | `duplicate-dependency`(두 묶음에 다른 범위) · `unparsed-requirement` · `missing-lockfile` |

규칙마다 **`fine_when`(문제가 아닌 때)** 이 있습니다. 예를 들어
`license-strong-copyleft` 는 프로젝트 정책이 GPL 을 허용하면 조용하고,
`advisory-open` 은 조언이 `withdrawn` 되었으면 넘어가며,
`missing-lockfile` 은 모두 정확히 고정된 requirements.txt 를 lock 으로 봅니다.
`single-maintainer` 는 npm 에서만 봅니다 — PyPI 메타데이터에는 관리자 목록이 없습니다.

### 점수와 판정

**적용된 규칙의 가중 통과율**입니다 (막음 6 · 주의 3 · 참고 1). 같은 규칙이 여러 번 걸려도 의존성마다 한 번입니다.
그래서 "통과율 92/100 · 판정 막음"이 가능합니다 — 대부분의 규칙은 지나가지만, 막는 항목 3개가 결정을 바꿉니다.
판단은 숫자가 아니라 **근거 문장**이 합니다. 모든 문장에 그 패키지의 버전·조언 id·고친 버전이 들어갑니다.

### 무엇을 '모른다'고 말하는가

| 상황 | 규칙 | 결과 |
|---|---|---|
| 스냅샷 없음 | `package-not-found` | 막음 — 확인하지 못한 것을 통과시키지 않는다 |
| 그 버전의 OSV 조회 없음 | `advisory-not-checked` | 주의 — '없다'가 아니라 '모른다' |
| lockfile 없음 | `missing-lockfile` | 참고 — 하위 의존성은 세지 못한다 |
| 라이선스 문자열 해석 실패 | `license-outside-policy` | 주의 — 직접 확인 |

---

## 설치 · 실행

```bash
pip install -e ".[dev]"

# 1) 스냅샷 받기 (네트워크 — 받은 시각이 파일에 적힌다)
python -m dep_guard.fetch npm express lodash --limit 60 --versions 4.17.20
python -m dep_guard.fetch pypi urllib3

# 2) 검사 (네트워크 없음)
dep-guard audit examples/portfolio-app/package.json
dep-guard audit examples/py-service/requirements.txt --severity block
dep-guard check npm axios --spec 0.21.4
dep-guard license pypi ansible --allow GPL-3.0-or-later
dep-guard upgrade npm axios 0.21.4
dep-guard typosquat lodahs
dep-guard diff npm axios 0.21.4 1.21.1
dep-guard rules | head -20
```

종료 코드: `0` 통과 · `1` 보류 · `2` 막음 · `3` 오류 — CI 에서 그대로 쓸 수 있습니다.

MCP 클라이언트 설정:

```json
{"mcpServers": {"dep-guard": {
  "command": "python", "args": ["-m", "dep_guard.server"],
  "env": {"DEP_GUARD_DATA": "/path/to/dep-guard/data/packages"}}}}
```

읽기 전용입니다. 매니페스트를 고치지 않고, 패키지를 설치하지 않고, 검사 중에 네트워크로 나가지 않습니다.
스냅샷을 새로 받는 것은 별도 명령(`dep_guard.fetch`)입니다.

---

## 테스트 — 430 passed

| 파일 | 수 | 무엇을 |
|---|---|---|
| `test_rules.py` | 117 | 규칙 46종 각각의 **걸리는 경우**와 **예외라서 걸리지 않아야 하는 경우**, 규칙 목록의 완전성 |
| `test_versions.py` | 76 | semver·PEP 440 파싱, `^`·`~`·`~=`·와일드카드·`||`·hyphen, 사전판 제외, 범위 해석 |
| `test_spdx.py` | 65 | SPDX 식(AND/OR/WITH/괄호), 자유 텍스트 매핑, 계열 분류, 정책 덮어쓰기, 폐기 표기 |
| `test_manifest.py` | 39 | package.json 4묶음, requirements(마커·해시·extras·`-r`), pyproject(PEP 621·groups·poetry), lockfile 판별 |
| `test_audit.py` | 33 | 가중 점수, 판정, 매니페스트 단위 규칙 중복 제거, 다음 버전·수정 힌트 |
| `test_server.py` | 31 | **in-memory + stdio** MCP 실행, 툴 11개 이름·호출·오류 경로 |
| `test_cli.py` | 25 | 종료 코드 0/1/2/3, 각 하위 명령, `--json` 스키마 |
| `test_typosquat.py` | 23 | Damerau–Levenshtein, 구분자·닮은꼴 글자, 스코프 혼동, `@types` 예외 |
| `test_store.py` | 21 | 스냅샷 왕복(조언·커버리지 플래그 포함), 이름 정규화, 깨진 파일 |

```bash
python3 -m pytest -q      # 430 passed
```

---

## 실측 — 살아 있는 API 로 지금 받아 잰 숫자 (2026-11-30)

`python tools/probe_live.py` → `tools/probe-result.json`

**1. 레지스트리 10종 · 버전 1,900개**

| | 패키지 | 버전 | 최신 | 응답 |
|---|---|---|---|---|
| npm | express · lodash · axios · request · left-pad | 290 · 117 · 148 · 126 · 15 | 5.3.0 · 4.18.1 · 1.21.1 · 2.88.2 · 1.3.0 | 85~138ms |
| PyPI | urllib3 · requests · pyyaml · ansible · django | 109 · 163 · 41 · 443 · 448 | 2.8.0 · 2.34.2 · 6.0.4 · 15.0.0 · 6.1.3 | 54~79ms |

평균 90.9ms · 총 1,900개 버전.

**2. OSV 와 deps.dev 가 서로를 확인하는가** — 같은 9개 버전에서 조언 id 집합을 맞대어 **9/9 완전 일치(100%)**.
라이선스는 레지스트리와 deps.dev 가 **12/12 일치(100%)**.
→ 두 출처가 어긋나는 경우는 이 표본에 없었습니다. 어긋나면 `license-source-conflict` 가 말합니다.

**3. 예제 4종 판정** (스냅샷만으로, 네트워크 없이)

| 예제 | 의존성 | 통과율 | 판정 | 막음·주의·참고 | 시간 |
|---|---|---|---|---|---|
| `portfolio-app` (2021년 스타일 12개) | 12 | 92/100 | 막음 | 3 · 19 · 21 | 48ms |
| `neutral-app` (최신 7개) | 7 | 97/100 | 막음 | 1 · 4 · 9 | 30ms |
| `py-service/requirements.txt` | 5 | 99/100 | 보류 | 0 · 1 · 1 | 20ms |
| `py-service/legacy-requirements.txt` | 7 | 82/100 | 막음 | 7 · 15 · 7 | 32ms |

**4. 이름 유사성** — 인기 이름 255개 **자기 점검 거짓 양성 0**, 실제 스냅샷 이름 27개 **오탐 0**,
심어 둔 오타 6개 **6/6 탐지**(`lodahs`→lodash, `expres`→express, `requsts`·`reqeusts`→requests,
`node_sass`→node-sass, `1odash`→lodash), `@evil/react` 스코프 혼동 탐지 · `@types/react` 예외.

**5. 실제로 걸린 것 (예제에서)**

- `axios 0.21.4` — 조언 23건, 가장 가까운 수정 0.28.0 (OSV), same-major 안전 후보 0.34.0
- `request 2.88.2` — deprecated + **고칠 버전이 없는 조언 1건** + 6년 넘게 릴리스 없음
- `node-sass 4.14.1` — deprecated · 설치 훅 `install, postinstall, prepublish` · 조언 1건
- `urllib3 1.26.4` — 조언 22건(가장 가까운 수정 1.26.5), `PyYAML 5.3.1` — CRITICAL 1건
- `ansible 2.9.0` — GPL-3.0-or-later(강한 카피레프트) + 고칠 수 없는 조언 2건

---

## 한계 — 이 도구가 판정하지 않는 것

- **코드**: 설치 스크립트의 본문·난독화·전송 코드를 실행하거나 읽지 않습니다. 훅이 있다는 사실과
  네트워크·동적 실행 문자열이 보인다는 사실까지만 말합니다.
- **하위 의존성**: lockfile 을 파싱하지 않습니다. 따라오는 패키지의 수·취약점은 세지 못합니다
  (`missing-lockfile` 이 그 사실을 말합니다). `many-dependencies` 는 직접 의존성 수만 셉니다.
- **법률**: 라이선스 '계열'만 나눕니다. 링크 방식·배포 형태에 따른 최종 판단은 사람과 변호사의 몫입니다.
- **사설 레지스트리**: 공개 레지스트리(npm · PyPI)만 봅니다.
- **시간**: 스냅샷을 받은 시각 이후의 변경(새 조언·새 버전·unpublish)은 모릅니다. `fetched_at` 을 함께 보세요.
- **악성 판정**: 이름이 비슷하다는 것은 '악성'이 아니라 '확인하라'는 뜻입니다. 인기 목록에 없는 이름은
  이 규칙이 침묵합니다.

---

## 구조

```text
day-14-dep-guard/
  dep_guard/{versions,spdx,models,manifest,resolve,store,fetch,rules,audit,report,cli,server}.py
  data/packages/{npm,pypi}/*.json      # 받은 시각이 적힌 스냅샷 (오프라인 검사용)
  examples/{portfolio-app,neutral-app,py-service}/…
  tools/{snapshot,probe_live}.py       # 스냅샷 생성 · 실측
  reels/{build_reels,build_audio}.py   # 릴스 생성기 (합성 사운드)
```

원본 2개는 Apache-2.0 · MIT 이고, 이 저장소의 코드는 MIT 입니다.
