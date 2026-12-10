# i18n-guard

**번역률 100%인데 앱은 영어로 뜬다.** 번역 파일을 배포하기 전에, 번역률이 아니라
**이대로 출하해도 되는지**를 재는 MCP 서버입니다.

- String Catalog 의 `new` 상태는 번역률 100%와 별개로 **소스 언어를 출하**합니다.
- gettext 의 `fuzzy` 도 기본 컴파일에서 빠져 소스가 나갑니다.
- 자리표시자(`%@`·`%s`·`{name}`)가 하나 사라지면 문장이 깨지고, 런타임에 따라 앱이 죽습니다.
- 러시아어 `few`, 아랍어 `two` 처럼 그 언어가 쓰는 복수형 범주가 없으면 `other` 로 떨어집니다.

`i18n-guard` 는 이 셋을 **커버리지·상태·구조·복수형·용어·길이·일관성**으로 나눠 재고,
`통과 / 주의 / 보류` 로 판정한 뒤, **빠진 키만 원문으로 채우는** 안전한 수정 계획을 냅니다.
기존 번역은 건드리지 않고, 원본 폴더도 고치지 않습니다.

```text
점수 30/100 · 판정 보류 (막음 38 · 주의 5 · 참고 5)
  · 원문이 그대로 나감: 7건
  · 깨지거나 오류: 18건
  · 용어·일관성: 19건
de  번역 24 / 없음 3 / 85.7%
ko  번역 26 / 빔 1 / 92.9%
■ [ko] Settings — 상태 new — 소스가 출하됨
■ [de] You have %lld notes — other 범주 없음
■ [ko] Delete "%@"? — 자리표시자 1개가 모두 사라짐
```

## 원본 2개

| 원본 | 라이선스 | 별 · 최근 푸시 (확인 2026-12-10) | 가져온 설계 |
|---|---|---|---|
| [translated/lara-mcp](https://github.com/translated/lara-mcp) — Lara Translate 공식 MCP | **MIT** | ★100 · 2026-11-30 | **용어집은 계약**이다. 용어 항목·금지 역어·번역 메모리를 번역 자체와 분리해 다룬다. 번역 결과보다 **용어 일관성**을 먼저 본다. |
| [iamnotagentleman/localizable-xcstrings-mcp](https://github.com/iamnotagentleman/localizable-xcstrings-mcp) — Apple String Catalog MCP | **MIT** | ★5 · 2025-11-29 | **상태와 구조를 보존**한다. 언어·키·기본 문자열을 먼저 읽고, 빠진 것만 채우며, 파일 구조를 깨지 않는다. |

두 원본의 **코드를 복사하지 않았습니다.** 위의 두 가지 태도(용어집=계약, 상태·구조 보존)만
가져와, 어느 쪽도 하지 않던 **출하 게이트**를 새로 만들었습니다. `lara-mcp` 는 번역 API 를
호출하고, `xcstrings-mcp` 는 OpenAI 로 번역해 파일에 씁니다 — 이 도구는 **네트워크도,
기계번역도 쓰지 않습니다.** 파일을 읽고, 규칙으로 재고, 빠진 키만 채웁니다.

## 무엇을 재나

| 층 | 보는 것 | 예 |
|---|---|---|
| 커버리지 | 키가 없음·빈 값·공백만·번역률 | Xcode 추출 뒤 번역이 없는 12개 키 |
| 상태 | String Catalog `new`/`needs_review`/`stale`, gettext `fuzzy`/미번역/obsolete | `new` 인데 값이 영어 그대로 |
| 구조 | printf·Python brace·ICU·HTML·URL·줄바꿈·앞뒤 공백 | `%@` 가 사라진 삭제 확인 문구 |
| 복수형 | CLDR 범주, gettext `msgstr[n]`, ICU `other` | 독일어 복수형에 `other` 없음 |
| 용어 | 용어집 역어·금지 역어·번역 금지어 | `note` 를 `노트` 대신 `메모` 로 |
| 길이 | UI 폭 예산(동아시아 넓은 글자 2) | 버튼 문구 38 > 예산 26 |
| 일관성 | 같은 원문의 다른 번역, 여러 언어가 같은 문장 | `Delete note` → `노트 삭제` / `메모 삭제` |
| 형식 | BOM·CRLF·UTF-8 아님·중복 키·파싱 오류 | 같은 키를 두 파일이 정의 |

## 설치

```bash
cd day-24-i18n-guard
pip install -e ".[dev]"          # mcp, pytest
pip install -e ".[measure]"      # 실측 재현: polib, babel
```

## CLI

```bash
i18n-guard audit examples/broken --glossary examples/glossary.json --budgets examples/budgets.json
# 점수 30/100 · 판정 보류 (exit 2)

i18n-guard audit examples/fixed --glossary examples/glossary.json --budgets examples/budgets.json
# 점수 100/100 · 판정 통과 (exit 0)

i18n-guard fix examples/broken --out /tmp/mochi-fixed
# 빠진 키 2개를 원문으로 추가, 기존 번역 손실 0

i18n-guard compare examples/broken examples/fixed
i18n-guard rules --area 복수형
i18n-guard rule state-new
```

종료 코드: `0` 통과 · `1` 주의 · `2` 보류 · `3` 오류. CI 에서 `i18n-guard audit locales/` 한 줄로
출하를 막을 수 있습니다.

## MCP

```json
{
  "mcpServers": {
    "i18n-guard": {
      "command": "python",
      "args": ["-m", "i18n_guard.server"],
      "env": { "I18N_GUARD_DIR": "/path/to/locales" }
    }
  }
}
```

`I18N_GUARD_DIR` 를 주면 경로가 그 폴더 안으로 제한됩니다. 툴 17개:

`open_catalog` · `release_gate` · `list_locales` · `find_problems` · `inspect_key` ·
`state_report` · `placeholder_report` · `plural_report` · `glossary_report` ·
`length_report` · `consistency_report` · `fix_plan` · `apply_plan` · `compare_catalogs` ·
`rule_catalog` · `explain_rule` · `overview`

- `open_catalog(path, source, glossary, budgets)` — 폴더를 열고 네 층을 읽습니다.
- `release_gate(path?)` — 점수·판정·영향별 요약(원문이 그대로 나감 / 깨지거나 오류 / 문법 / 용어 / 길이·형식).
- `inspect_key(key)` — 키 하나의 원문·로케일별 값·상태·발견.
- `fix_plan` → `apply_plan(out)` — **추가만** 합니다. 원본은 그대로, 새 폴더에만 씁니다.
  적용 뒤 다시 감사해 **기존 번역이 사라지거나 바뀐 것 0** 을 확인합니다.
- `compare_catalogs(before, after)` — 점수·해결된 규칙·잃은 번역.

## 읽는 형식

| 형식 | 확장자 | 로케일 | 비고 |
|---|---|---|---|
| gettext | `.po` | 헤더 `Language:` 또는 파일명/`ko/LC_MESSAGES` | `msgctxt`·`msgid_plural`·`#, fuzzy`·`#~ obsolete`·멀티라인 |
| Apple String Catalog | `.xcstrings` | `sourceLanguage` + `localizations` | `stringUnit.state`, `variations.plural`, `shouldTranslate`, `%#@arg@` substitutions |
| Apple legacy | `.strings` | `ko.lproj/` | `"key" = "value";` |
| JSON | `.json` | 파일명 | 중첩은 점 키로, 중복 키 검출 |
| Flutter | `.arb` | `@@locale` 또는 파일명 | `@key` 메타데이터 |

한 폴더에 여러 형식을 섞어도 키 하나로 합칩니다(예: JSON + xcstrings + po).
같은 키가 두 파일에 있으면 `duplicate-key` 로 막습니다.

## 규칙 64종

| 영역 | 수 | 예 |
|---|---|---|
| 커버리지 | 9 | `missing-key` · `empty-translation` · `untranslated-ratio` · `orphan-key` |
| 상태 | 8 | `state-new` · `state-needs-review` · `po-fuzzy` · `po-header-plural-mismatch` |
| 구조 | 25 | `placeholder-type` · `icu-syntax` · `icu-select-keys` · `html-unbalanced` · `control-char` |
| 복수형 | 9 | `plural-missing-other` · `plural-forms-short` · `plural-missing-category` |
| 용어 | 3 | `glossary-missing` · `glossary-forbidden` · `glossary-do-not-translate` |
| 길이 | 2 | `length-over-budget` · `length-over-budget-block` |
| 형식 | 5 | `duplicate-key` · `parse-error` · `bom` · `crlf` · `encoding-fallback` |
| 일관성 | 3 | `inconsistent-translation` · `identical-across-locales` · `locale-fallback` |

심각도는 **막음 34 · 주의 17 · 참고 13**. 점수는 막음 6점(최대 60)·주의 2점(최대 25)만
감점합니다 — 브랜드명처럼 원문과 같은 번역(`참고`)은 정상이라 100점을 막지 않습니다.

## 실측 (2026-12-10, 공개 코퍼스 11개)

`tools/measure.py` 로 내려받아 잰 값입니다(파일은 저장소에 넣지 않음).

| 코퍼스 | 파일 | 메시지 | 로케일 | 점수 | 판정 | 주로 걸린 것 |
|---|---:|---:|---:|---:|---|---|
| git `po/` (de·ko·pl·zh_CN) | 4 | 7,716 | 4 | 15 | 보류 | 키 없음 9,755 · 자리표시자 18 · 같은 원문 다른 번역 4 |
| Django `locale/` (9개 언어) | 9 | 356 | 9 | 15 | 보류 | 미번역 11 · 같은 원문 다른 번역 34 · 자리표시자 7 |
| `msasikanth/twine` xcstrings | 1 | 18 | 7 | 40 | 보류 | **`new` 26** (hi·ru 각 13/18) |
| `milanvarady/Applite` xcstrings | 1 | 269 | 7 | 78 | 주의 | 복수형 단수화 6 · 같은 원문 다른 번역 5 |
| `grishka/NearDrop` xcstrings | 1 | 14 | 18 | 100 | 통과 | 참고 12 (브랜드명) |
| `macadmins/nudge` xcstrings | 1 | 41 | 17 | 100 | 통과 | 참고 7 |
| `Marginal/QuickLookVideo` xcstrings | 1 | 15 | 19 | 28 | 보류 | 키 없음 71 (그리스어 3/15, 터키어 15/15) |
| `lo-cafe/winston` xcstrings | 1 | 322 | 4 | 32 | 보류 | 키 없음 457 (프랑스어 35/322) · stale 65 |
| `amannn/next-intl` 예제 JSON | 2 | 20 | 2 | 100 | 통과 | 참고 2 (URL) |
| Flutter `material_*.arb` | 8 | 159 | 8 | 18 | 보류 | 키 없음 52 (한국어 148/159) |
| `LibreScore/app-librescore` arb | 4 | 46 | 4 | 98 | 주의 | 같은 원문 다른 번역 1 |

합계 **파일 33개 · 메시지 8,976개(카탈로그별 고유 키 합) · 로케일 99개 항목**.

메시지 수는 카탈로그 하나에서 본 **고유 키**입니다. `.po` 는 로케일 파일이 따로라서
제공한 로케일들의 `msgid` 합집합을 세므로, git 한국어가 3,608/7,716(47%)처럼 보입니다
(가장 큰 독일어 파일은 5,819개). 같은 이유로 twine 의 `new` 26건은 hi·ru 각 13키입니다.

### 파서 대조

- **polib**: .po **13개 파일 · 24,573개 항목**을 같은 결과로 읽음 — 파일별 개수 불일치 **0**,
  단수 값 **23,921쌍 불일치 0**, 복수형 **386쌍 불일치 0**.
  (obsolete 는 양쪽 모두 제외해 비교)
- **Babel**: CLDR 복수형 표 **331개 언어**를 같은 표본(정수 0~999)으로 다시 계산 — **불일치 0**.

### 공개 번역에서 실제로 잡힌 것

- **git 독일어·한국어**: 원문에 자리표시자가 **없는데** 번역이 `%s` 를 넣었습니다.
  `cannot pread pack file` → `Kann Paketdatei %s nicht lesen`,
  `could not open temporary file` → `임시 파일을 열 수 없습니다: %s`.
  C 코드가 인자를 넘기지 않으면 `%s` 는 쓰레기 값을 읽습니다.
- **git 폴란드어**: `no such ref: %.*s` → `nie ma takiej referencji: %*.s` — 정밀도 `.*` 가
  폭 `*` 로 바뀌어 인자 하나가 사라졌습니다.
- **Django**: `January` 가 프랑스어 파일 안에서 `janvier`/`Janvier`, `April` 이 아랍어에서
  `إبريل`/`أبريل` 로 갈렸습니다(같은 원문 다른 번역 34건). 스페인어·한국어·아랍어에
  `- Select an option -` 등 미번역 11건.
- **twine**: 힌디어·러시아어가 18키 중 **13키를 `new` 상태로 영어 그대로** 갖고 있습니다.
  커버리지는 100%인데 화면에는 영어가 나가는, 이 도구가 노리는 바로 그 경우입니다.
- **Flutter material 한국어**: 159키 중 11키 없음(`licensesPackageDetailTextFew/Many/Two` 등).
- **next-intl 예제**: 100/100 — 거짓 양성 없이 통과.

### 예제 before → after

`examples/broken` 은 세 형식(JSON·xcstrings·po)에 일부러 문제를 심은 카탈로그입니다.

| | before | after(`examples/fixed`) |
|---|---:|---:|
| 점수 | **30/100** | **100/100** |
| 판정 | 보류 | 통과 |
| 막음 | 38 | 0 |
| 주의 | 5 | 0 |
| 원문이 그대로 나감 | 7 | 0 |
| 깨지거나 오류 | 18 | 0 |

`fix` 는 빠진 키 **2개**(독일어 `Sync failed`·`sync.status`)를 원문으로 추가하고,
**기존 번역 손실 0** 을 확인했습니다. 나머지 막음(자리표시자·복수형·용어)은 문장을 다시 써야
하므로 기계가 고치지 않고 `fix_plan` 에 규칙·자리·고치는 법으로 남깁니다.

## 테스트

```bash
python -m pytest        # 245 passed
```

- 형식 5종 파서(멀티라인·문맥·복수형·fuzzy·obsolete·BOM·CP949·중복 키)
- ICU 파서(중첩 plural/select, offset, `=N`, 구문 오류)
- 자리표시자 행렬(printf 위치·이름·타입, Apple `%#@arg@`, ICU 범주별, HTML 태그, CLI `<path>` 오탐 방지)
- 복수형(CLDR 331개 언어 표 무결성, gettext 인덱스, 범주 누락·초과, 한국어 단수 예외)
- 감사 규칙별 양성/음성, 점수·판정, 예제 30→100
- `apply_plan` 5형식(JSON·xcstrings·po·arb·strings), 원본 불변, 손실 0, 원본 안 출력 거부
- MCP **in-memory + stdio 서브프로세스** 양쪽 17툴, 샌드박스

## 한계

- **번역의 뜻·품질·문화 적합성은 판정하지 않습니다.** 기계번역도 하지 않습니다.
- **코드가 실제로 그 키를 쓰는지는 모릅니다** — 번역 파일만 봅니다. xcstrings 의
  `extractionState`/`stale` 은 참고만 합니다.
- 스크린샷·이미지 속 글자, 앱스토어 심사, 런타임 폰트·레이아웃은 모릅니다.
- **용어집·길이 예산을 주지 않으면** 그 두 검사는 건너뜁니다. 용어집의 역어가 옳은지는
  사용자가 정합니다.
- 복수형 표는 CLDR(정수 0~999 + 소수·백만)입니다. gettext 프로젝트가 관례적으로 다른
  `nplurals` 를 쓰면 형식 수가 달라질 수 있어, 헤더는 **CLDR 이 아니라 그 파일의 실제 형식 수**와
  비교합니다.
- `.xcstrings` 의 기기별(`device`) 변형은 첫 값만 읽고, `%#@arg@` substitutions 는
  **개수만** 견줍니다(범주별 문장 구조는 보지 않음).
- 원문이 없는 카탈로그(예: 번역 파일만 받은 경우)는 구조를 견줄 수 없어 `source-missing` 으로
  보류합니다.
- 점수는 휴리스틱입니다. `rule_catalog` 의 심각도·가중치를 프로젝트에 맞게 읽으세요.

## 구조

```text
i18n_guard/
  model.py        카탈로그·메시지·번역·발견
  parsers.py      po · xcstrings · json · arb · strings
  loader.py       폴더 → 카탈로그, 용어집·예산
  icu.py          ICU MessageFormat 최소 파서
  placeholders.py 자리표시자·태그·URL·공백 비교
  plural.py       CLDR 복수형 표(gettext 인덱스 포함)
  rules.py        규칙 64종
  audit.py        감사·점수·판정·비교
  fix.py          빠진 키만 추가, 손실 0 확인
  report.py       사람이 읽는 보고
  server.py       MCP 17툴
  cli.py          audit · fix · compare · rules
tools/
  build_cldr.py   Babel → data/plural_categories.json
  measure.py      공개 코퍼스 실측 + polib·Babel 대조
```

## 라이선스

이 저장소의 코드는 **MIT**. 원본 두 프로젝트는 각각 MIT 이며, 코드를 복사하지 않고
설계 아이디어만 참고했습니다(출처는 위 표). 실측에 쓴 공개 번역 파일은 각 프로젝트의
라이선스를 따르며 이 저장소에 포함하지 않습니다.
