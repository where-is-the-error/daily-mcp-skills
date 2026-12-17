# font-guard

**폰트를 바꿨는데 한 글자만 네모가 됐다면, 그건 폰트가 아니라 파일과 CSS 가 서로 다른 말을
하고 있기 때문입니다.** font-guard 는 웹폰트를 올리기 전에 **이 사이트가 쓰는 글자를 그 폰트가
정말 그릴 수 있는지 · 이 라이선스로 웹에 올려도 되는지 · CSS 가 파일과 같은 말을 하는지**를
재고, CSS 로 고칠 수 있는 것은 **고친 새 CSS 로 다시 재서** 보여 줍니다.

```
$ font-guard check examples/before/fonts.css --html examples/before/index.html
점수 0/100 · 판정 보류 (막음 8 · 주의 11 · 참고 8)
Hanul Sans · 파일 4개(읽음 3) · 쓰는 글자 39자 · 덮음 92.3% · 빠짐 3자

형식 — 이 파일을 브라우저가 열 수 있나 — 5건
■ [fmt-legacy-format] Hanul Sans 700: EOT/SVG 폰트를 가리킨다
    증거 format: embedded-opentype
■ [fmt-unreadable] Hanul Sans 700: 폰트로 열 수 없다
    증거 파일이 없습니다 (hanul-sans-700.eot)

글자 — 이 사이트의 글자를 그릴 수 있나 — 5건
■ [cov-missing-text] Hanul Sans: 쓰는 글자를 폰트가 덮지 못한다
    증거 3자 / 39자 · ·—₩
▲ [cov-missing-currency] Hanul Sans: 통화 기호가 빠졌다
    증거 1자 · ₩

글리프 — 글자가 있다는데 실제로 그려지나 — 2건
■ [gly-empty-glyph] Hanul Sans 500: 글자가 비어 있다
    증거 1자 · 0

무게·기울기 — CSS 가 부르는 모양이 있나 — 3건
■ [wt-css-vs-face] Hanul Sans 500: CSS 무게와 파일 무게가 다르다
    증거 CSS 500 vs 파일 400 (Regular)
▲ [wt-no-bold] Hanul Sans: 굵은 글씨를 쓸 파일이 없다
    증거 굵은 태그 1곳인데 bold face 없음

라이선스 — 웹에 올려도 되나 — 1건
■ [lic-no-embedding] Legacy Display 700: 임베드를 금지한 폰트다
    증거 fsType 0x0002 — 설치 가능한 임베드만

CSS — @font-face 가 파일과 같은 말을 하나 — 9건
■ [css-range-narrow] Hanul Sans 500: unicode-range 밖의 글자를 폰트가 갖고 있다
    증거 13자 · %,-01234 …+5
■ [css-src-missing] Hanul Sans 700: src 의 파일을 쓸 수 없다
    증거 파일이 없습니다 (hanul-sans-700.eot)
▲ [css-no-display] Hanul Sans 500: font-display 가 없다
```

```
$ font-guard check examples/after/fonts.css --html examples/after/index.html
점수 100/100 · 판정 통과 (막음 0 · 주의 0 · 참고 5)
Hanul Sans · 파일 2개(읽음 2) · 쓰는 글자 39자 · 덮음 100.0%
```

같은 화면·같은 글인데 **0점 보류 → 100점 통과**입니다. 바뀐 것은 폰트 파일(빠진 글자를 채운
서브셋, 무게가 맞는 파일, 임베드가 허락된 파일)과 CSS(무게·`font-display`·`unicode-range`·
폴백 스택)입니다.

```
$ font-guard fix examples/before/fonts.css --out /tmp/fixed.css
고칠 것 21종 (CSS 9 · 파일 10 · 콘텐츠 2)
…
새 CSS: /tmp/fixed.css
  - Hanul Sans 500: font-weight 500 → 400
  - Hanul Sans 500: font-display 없음 → swap
  - Hanul Sans 500: unicode-range 를 실제 덮는 범위로 넓혔습니다
  - Hanul Sans 500: 같은 무게·기울기·범위의 중복 선언을 뺐습니다
  - Hanul Sans 700: 쓸 수 있는 src 가 없어 블록을 뺐습니다
  - font-family 'Hanul Sans' → 'Hanul Sans', system-ui …
전 0/100 hold → 후 0/100 hold
사라진 규칙 9종: css-no-display, css-no-fallback, css-range-narrow, css-src-missing,
                 css-src-no-format, fmt-legacy-format, fmt-unreadable, wt-css-vs-face,
                 wt-duplicate-face
남은 규칙 12종: cov-hangul-partial, cov-missing-currency, cov-missing-punct,
                cov-missing-text, cov-system-fallback, css-no-preload, fmt-no-woff2,
                gly-digits-nontabular, gly-empty-glyph, lic-no-embedding,
                met-vmetrics-missing, wt-no-bold
```

**CSS 로 고칠 수 있는 9종은 고쳤지만 점수는 그대로 0점입니다.** 글자가 없는 것과 라이선스가
막는 것은 CSS 로 못 고치기 때문입니다 — 도구가 "고쳤습니다"라고 말하지 않는 자리가 여기입니다.

## 원본 2개

| 원본 | 라이선스 | 별 · 최근 푸시 (확인 2026-12-17) | 가져온 설계 |
|---|---|---|---|
| [miruna23-08/font-mcp-server](https://github.com/miruna23-08/font-mcp-server) — Google Fonts 검색 · 로컬 폰트 파일 검사 · CSS 생성 · 페어링 추천을 하는 MCP(툴 11개) | **MIT** | ★0 · 2026-07-07 | **"폰트는 쓰는 쪽과 짝지어 읽는다."** 이 원본은 `name`(13=라이선스, 4=전체 이름) · `cmap`(글자→글리프) · `OS/2`(무게) · `fvar`(축) · `GSUB` 를 읽어 **AI 가 쓸 수 있는 dict** 로 바꾸고, 그 값을 그대로 `@font-face` CSS 로 만들어 줍니다. 이 도구는 그 태도를 이어받아 **CSS 와 폰트를 같은 자리에서** 재고, 폰트 쪽 값(글자·무게·라이선스)과 CSS 쪽 값(무게·`unicode-range`·`font-display`)이 어긋난 자리를 찾습니다. 이름 ID 표와 "파일 하나를 속성으로 요약한다"는 모양도 여기서 왔습니다. |
| [Dithilli/fontlab-mcp-server](https://github.com/Dithilli/fontlab-mcp-server) — FontLab 의 PythonQt API 로 글리프를 만들고 고치는 MCP(툴 38개 + 리소스) | **MIT** | ★8 · 2025-10-15 | **"폰트는 글리프 단위로 다룬다."** 이 원본은 폰트를 통짜 이미지가 아니라 **글리프 하나하나**의 목록으로 읽고, 글리프를 만들고 옮기고 내보냅니다. 이 도구는 그래서 `cmap` 의 매핑을 "글자 수"로 뭉개지 않고 **글자 하나 → 글리프 하나**로 내려가, 그 글리프의 윤곽이 비었는지(`loca`+`glyf`) · 폭이 0 인지(`hmtx`)까지 봅니다. "어느 글자가 비었나"를 그 글자의 이름으로 말하는 것도 여기서 왔습니다. |

두 원본의 **코드를 복사하지 않았습니다.** 위의 두 태도(쓰는 쪽과 짝지어 읽기 / 글리프 단위로
내려가기)만 가져와, 어느 쪽도 하지 않던 **출하 전 감사**를 새로 만들었습니다. 이 도구는 폰트를
고치지 않고, 원본 CSS 를 덮어쓰지 않으며, 읽지 못한 파일을 통과로 바꾸지 않습니다.

## 무엇을 보나 — 일곱 영역, 규칙 73종

| 영역 | 규칙 | 무엇을 재나 |
|---|---|---|
| `format` | 9 | TTF·OTF·TTC·WOFF·WOFF2 를 **직접** 읽어 용기·필수 표·손상·크기를 봅니다. EOT/SVG 는 최신 브라우저가 무시합니다 |
| `coverage` | 15 | 이 사이트가 쓰는 **글자 하나하나**를 `cmap` 과 맞댑니다. 숫자·한글 음절·문장부호·통화·화살표·이모지·자모·사설영역·`.notdef` 매핑까지 무리별로 셉니다 |
| `glyph` | 6 | `cmap` 이 있다고 끝이 아닙니다. `loca`+`glyf` 로 **윤곽이 빈 글리프**, 폭 0, 숫자 폭이 고른지, 매핑되지 않은 글리프 비율을 봅니다 |
| `metric` | 9 | UPM, `typo` vs `win` 지표(Windows 에서 위가 잘리는지), 줄 간격, cap/x 높이, 이탤릭 각도, 세로쓰기 지표 |
| `weight` | 10 | CSS 가 부르는 무게·기울기가 **파일에도 있는지**. 없으면 브라우저가 합성 볼드를 만듭니다. 가변축 범위 밖도 잡습니다 |
| `license` | 10 | `fsType` 비트(임베드 금지·미리보기만·비트맵만), 라이선스 문장·URL·저작권·제작자 ID, OFL 예약 이름 |
| `css` | 14 | `src` 순서·`format()` 힌트·`local()`·`font-display`·`unicode-range` 문법과 **실제 덮는 범위**·폴백 스택·원격 호스트·`preload` |

점수는 **막음 −25 · 주의 −8 · 참고 0**, 판정은 막음이 하나라도 있으면 **보류**입니다.
참고는 "알고 있으면 되는 것"이라 점수에서 빼지 않습니다.

`font-guard catalog` 로 73종을 다 볼 수 있고, `font-guard explain cov-missing-text` 는
그 규칙이 **왜 있는지 · 언제 괜찮은지 · 어떻게 고치는지**를 말합니다.

## 툴 18개 (MCP)

`open_font` · `font_report` · `open_site` · `site_report` · `audit_site` · `coverage_report` ·
`license_report` · `metrics_report` · `weight_report` · `glyph_report` · `fix_plan` ·
`write_fixed_css` · `write_required_chars` · `compare_css` · `compare_fonts` · `rule_catalog` ·
`explain_rule` · `overview`

```bash
pip install -e .
font-guard check site/fonts.css --html site/index.html
python3 -m font_guard.server          # MCP (stdio)
```

## 실측 — 공개 폰트 15개, 우리가 쓴 글 829자

`tools/corpus_probe.py` 는 Google Fonts 에서 **실제 폰트 파일**(한글 6가족 · 라틴 8가족,
총 6.2MB)과 **실제 글**을 받아 잽니다. 내려받은 파일은 저장소에 넣지 않습니다.

| | 값 |
|---|---|
| 폰트 파일 | **15개 · 14가족 · 6.2MB** (전부 WOFF1, Safari UA 로 단일 파일) |
| `fsType` | **전부 0**(임베드 제한 없음) — 공개 폰트는 여기서 막히지 않습니다 |
| 라이선스 **문장**(name ID 13) | **15/15 없음** — 이름·URL·저작권은 있는데 조건 문장만 빠져 있습니다 |
| UPM | 1000 · 2000 · 2048 |
| 한글 음절 11,172 전체를 덮는 폰트 | **4/15** (나눔고딕 400·700, Noto Sans KR, 고운돋움) |
| 표시용 폰트(도현·주아·검은고딕)의 한글 음절 | 21.2% · 21.9% · 23.1% (2,500~3,100 글리프) |
| 매핑됐지만 윤곽이 빈 글리프 | 15개 폰트 합계 **116개** |
| WOFF 파싱 중앙값 | **11.1ms** (394KB~7.2MB 파일) |

**이 시리즈가 공개한 인스타 캡션 30편(829자)을 폰트에 넣어 봤습니다.**

| 폰트 | 덮음 | 빠진 글자 |
|---|---|---|
| Noto Sans KR | 820/829 (98.9%) | 9 — 이모지 5 · 기타 3 · 변형선택자 1 |
| 고운돋움 | 817/829 (98.6%) | 12 |
| 나눔고딕 400·700 | 811/829 (97.8%) | 18 — 기호 9 · 이모지 6 · 자모 2 · 변형선택자 1 |
| 도현 | 809/829 (97.6%) | 20 — 기호 7 · 이모지 6 · **문장부호 3** · 자모 2 |
| 검은고딕 | 797/829 (96.1%) | 32 — 기호 15 · 이모지 7 · **문장부호 4** · 화살표 2 |
| 주아 | 796/829 (96.0%) | 33 — 기호 15 · 이모지 6 · **문장부호 4** · 화살표 2 |

**한국어 위키백과 '한글' 문서(881자)에서는 차이가 벌어집니다**: Noto Sans KR **0자 빠짐**,
나눔고딕 **148자 빠짐**(한자 144 · 결합문자 2), 도현 160자, 주아 169자.
"한글 폰트"라고 다 같은 폰트가 아니라는 것이 숫자로 나옵니다.

### unicode-range 는 약속이 아니라 **창(window)** 이다

Google Fonts 는 나눔고딕을 **92개**, 고운돋움을 **95개** `@font-face` 로 쪼개 보냅니다.
그중 80개 파일을 받아 청구된 범위를 하나하나 확인했습니다.

| | 값 |
|---|---|
| 검사한 subset 파일 | **80개** |
| 그 CSS 가 청구한 글자 | **12,388자** |
| 청구했는데 **파일에 없는** 글자가 있는 파일 | **4개** (합계 112자 — 전부 CJK 호환 한자 `U+F9CA…`) |
| 범위 **밖**인데 파일에 들어 있는 글자 | **240자** (파일마다 3자 — `!` `"` `#`) |

즉 `unicode-range` 는 **"이 파일을 불러도 되는 글자"** 를 정할 뿐, 그 글자가 있다는 보장이
아닙니다. 범위 안이라도 글리프가 없으면 두부가 되고, 범위 밖이면 브라우저는 그 파일을 부르지
않습니다 — 이 도구의 `css-range-narrow` 와 `cov-notdef-mapped` 가 그 두 경우입니다.

### 독립 구현 대조

| 대조 | 결과 |
|---|---|
| **fontTools** 와 cmap 매핑 집합 | **95/95 파일 완전 일치** (글자 88,609자) |
| fontTools 와 UPM · 무게 · fsType · 글리프 수 · 패밀리 이름 · 한글 음절 수 | **각 95/95 일치** |
| **PIL(FreeType) 렌더** 로 "있다/없다" 확인 | **7,272회 전부 일치** (15폰트 중 3폰트는 `.notdef` 가 아무것도 안 그려 제외) |

렌더 대조는 이렇게 합니다: 글자마다 그림을 그려 **`.notdef`(U+10FFFD)와 같은 그림**이면 두부로
봅니다. 우리가 "있다"고 한 글자가 두부로 나온 경우 0회, "없다"고 한 글자가 그려진 경우 0회였습니다.

## 한계 — 판정하지 않는 것

* **CFF(OTF) 윤곽과 WOFF2 의 변형된 `glyf`** 는 풀지 않습니다. 그 경우 빈 글리프 검사는
  `gly-not-checkable`(참고)로 남고, 통과로 바꾸지 않습니다. (WOFF2 의 `cmap`·`name`·`OS/2` 는
  brotli 를 직접 풀어 읽습니다.)
* 화면에 **그려진 디자인 품질**(자간·형태·힌팅), 브라우저별 합성 볼드의 정도는 재지 않습니다.
* **라이선스의 법적 해석**은 하지 않습니다. `fsType` 비트와 파일 안 문장을 사실대로 보여 줄 뿐입니다.
* **원격 URL** 폰트는 내려받지 않습니다(경로와 호스트만 알려 줍니다).
* 서브셋 도구가 만든 **글리프 순서·GSUB 대체**의 옳고 그름은 판정하지 않습니다.
* 글자 커버리지는 **유니코드 코드포인트 단위**입니다. 언어별 변형(`locl`)은 보지 않습니다.

## 파일 구조

```
font_guard/
  sfnt.py      TTF·OTF·TTC·WOFF·WOFF2 용기에서 표 꺼내기 (brotli 직접)
  tables.py    head·hhea·maxp·OS/2·post·fvar·GSUB/GPOS·hmtx
  cmap.py      포맷 0·4·6·12·13 → 문자→글리프 (하위 표 선택 규칙)
  names.py     name 표(13=라이선스, 0=저작권, 16=패밀리) 언어 우선순위
  glyphs.py    loca+glyf 로 빈 글리프, hmtx 로 폭 0·숫자 폭
  text.py      쓰는 글 → 무리(숫자·한글·자모·문장부호·통화·이모지)
  css.py       @font-face 여섯 약속(src·weight·style·unicode-range·display·family)
  site.py      CSS·글·폰트를 물려 덮음·폴백 사슬·닿지 않는 글자
  rules.py     규칙 73종 (일곱 영역) + 평가
  audit.py     점수·판정·전후 비교
  fix.py       CSS 로 고칠 것/파일을 바꿔야 할 것 + 고친 CSS 쓰기
  report.py    화면 문장
  cli.py · server.py · bundle.py
tests/         256 passed (컨테이너 17 · 표 34 · 글 42 · CSS 30 · 사이트 14 ·
               규칙 66(73종 전부 걸림) · 감사 13 · 고치기 11 · CLI 12 · 서버 10 · 예제 7)
tools/         corpus_probe · crosscheck · render_probe · demo
examples/      before(0점) · after(100점) · make_examples.py(합성 폰트 생성)
```

`examples/` 의 폰트는 **이 저장소가 만든 합성 폰트**입니다(글리프는 세모). 실제 폰트를 넣지
않았고, 어떤 폰트도 복사하지 않았습니다.

## 재현

```bash
pip install -e ".[dev]"
pytest -q
python3 tools/corpus_probe.py      # Google Fonts 실측 (내려받은 파일은 /workspace/.tmp-d31)
python3 tools/crosscheck.py        # fontTools 대조
python3 tools/render_probe.py      # PIL 렌더 대조
python3 tools/demo.py              # before → CSS만 → after
```

## 라이선스

이 저장소의 코드는 MIT. 원본 두 MCP 는 각각 MIT 이며, 코드를 복사하지 않고 설계만 참고했습니다.
`examples/` 의 폰트는 이 저장소가 FontBuilder 로 생성한 합성 폰트(MIT)입니다.
