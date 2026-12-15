# docx-guard

**지운 줄은 파일에서 지워지지 않는다.** 제출 전에 DOCX 안을 읽어 **변경 기록 · 메모 · 숨은 글자 ·
문서 속성 · 바깥 참조 · 매크로 · 개인정보 · 사진 · 패키지 · 접근성**을 재고, 지울 수 있는 것은
지운 **새 파일**을 만들어 스스로 다시 잰다.

```
$ docx-guard check examples/before
점수 0/100 · 판정 보류 (막음 12 · 주의 25 · 참고 10)
application.docx · 파트 19개 · 10KB · 작성자 김병권

변경 내용 추적 — 남아 있는 편집 기록 — 7건
■ [rev-deleted-text] application.docx: 지운 글자 1덩이
    증거 게으르지만
■ [rev-present] application.docx: 변경 기록 3건 (추가 1 · 삭제 1 · 서식 1 · 이동 0)
■ [rev-view-markup-off] application.docx: w:revisionView markup=false — 표시만 꺼져 있다
    증거 기록을 확정한 것이 아니라 화면에서 감춘 것

메모 — 화면 밖에 붙은 말 — 6건
■ [cmt-present] application.docx: 메모 2개
    증거 면접 때 물어볼 것 — 연락은 010-3156-8044 결 / 이 문장은 빼는 게 좋겠습니다…
■ [cmt-sensitive] application.docx: 개인정보가 든 메모 1개

숨은 텍스트 — 보이지 않게 만든 글자 — 5건
■ [hid-vanish] application.docx: 숨은 텍스트 3곳
    증거 주민등록번호 900101-1234567 / 2차 면접은 12월 20일로 조정

바깥 참조 — 문서 밖을 가리키는 것 — 6건
■ [ext-attached-template] application.docx: 서식 파일을 밖에서 불러온다
    증거 C:\Users\kbg\AppData\Roaming\Microsoft\Templates\이력서.dotx
■ [ext-dde-field] application.docx: DDE 필드 1개
    증거 DDEAUTO Excel Sheet1
```

```
$ docx-guard check examples/after
점수 100/100 · 판정 통과 (막음 0 · 주의 0 · 참고 2)
```

```
$ docx-guard clean examples/before out.docx
전 0/100 보류 → 후 82/100 주의
고친 것 24가지 · 사라진 규칙 39 · 남은 규칙 8
  · word/document.xml: 변경 기록 확정 4건
  · word/document.xml: 숨은 글자 3개 삭제
  · docProps/core.xml: 작성자·저장자를 비우고 제목만 남김
  · 관계 제거 [attachedTemplate] C:\Users\kbg\…\이력서.dotx
  · 쓰지 않는 그림 삭제 word/media/김병권_증명사진.jpg

남은 것 — 사람이 정해야 하는 것
▲ [a11y-img-alt] 사진에 대체 텍스트가 없다
▲ [hid-white-text] 흰색 글자 1곳
```

`clean` 이 막음 12를 **0**으로 만들고도 82/100 인 이유는, 남은 8건이 **자동으로 손대면 내용이
바뀌는 것**이기 때문이다 — 대체 텍스트, 제목 스타일, 흰 글자, 숨긴 표 행, 사진의 촬영 정보.
이 도구는 그 자리에서 멈추고 무엇이 남았는지 말한다.

## 원본 2개

| 원본 | 라이선스 | 별 · 최근 푸시 (확인 2026-12-15) | 가져온 설계 |
|---|---|---|---|
| [UseJunior/safe-docx](https://github.com/UseJunior/safe-docx) — DOCX/ODF 를 읽고·비교하고·고치는 MCP+CLI | **Apache-2.0** | ★52 · 2026-12-15 | **"구조를 보존한 채 깨끗한 사본과 기록 사본을 따로 낸다."** 이 도구는 그 태도를 '고치기'로 옮겼다: 원본은 두고 **기록을 확정한 새 파일**을 쓰고, 쓴 뒤 스스로 다시 재서 사라진 규칙과 남은 규칙을 함께 보고한다. 두 문서 비교는 규칙 단위 비교(`compare`)로 바꿨다. |
| [knorq-ai/docx-mcp-server](https://github.com/knorq-ai/docx-mcp-server) — 읽기·편집·서식·메모를 도구로 나눈 MCP | **MIT** | ★13 · 2026-06-10 | **"메모·서식을 본문과 같은 무게로 다룬다."** 메모를 1급 개체로 읽어 작성자·이니셜·해결 여부·본문에서 끊긴 참조(고아)·메모 안의 개인정보까지 센다. 원본이 '메모를 고치는' 도구라면, 이 도구는 '메모가 남아 있는지 재는' 쪽이다. |

두 원본의 **코드를 복사하지 않았습니다.** 위의 두 태도(깨끗한 사본·다시 재기 / 메모를 1급으로)만
가져와, 어느 쪽도 하지 않던 **제출 전 감사**를 새로 만들었습니다. 이 도구는 원본을 고치지 않고,
매크로와 OLE 안쪽을 열지 않습니다.

## 무엇을 보나 — 열 영역, 규칙 87종

| 영역 | 규칙 | 보는 것 | 예 |
|---|---|---|---|
| 변경 내용 추적 | 12 | `w:ins` · `w:del` · `w:delText` · `*PrChange` · 설정 스위치 | 지운 문장이 `w:delText` 로 남음 · `revisionView markup=false` 는 표시만 끔 |
| 메모 | 9 | 작성자·이니셜·해결·고아·메모 속 개인정보 | 본문에서 참조가 끊긴 메모 · `commentsExtended` 없는 구형식 |
| 숨은 텍스트 | 7 | `w:vanish` · 흰 글자 · 1pt 이하 · 숨긴 표 행 | 숨긴 주민등록번호 · 배경에 묻힌 문장 |
| 문서 속성 | 14 | core·app·custom·rsid·docVars·미리보기 | 회사명 · 서식 파일 경로(`Template`) · 저장 12회 · 썸네일 |
| 바깥 참조 | 10 | 외부 관계·필드·로컬 경로·UNC | `INCLUDETEXT "C:\…"` · `DDEAUTO` · `attachedTemplate` |
| 매크로·개체 | 8 | `vbaProject` · OLE · ActiveX · 서명 · 보호 | `word/embeddings/oleObject1.bin` · `.docm` 설정 |
| 개인정보 | 6 | 주민번호·연락처·메일·계좌·주소·파일 이름 | 값은 **가려서** 남긴다(`900***`) |
| 사진·첨부 | 5 | 고아 그림·촬영 정보·크기·EMF·이름 | 지운 사진이 `media/` 에 남음 |
| 패키지 | 10 | 중복 항목·Content Types·없는 파트·깨진 XML | 관계가 가리키는 파트 부재 · ZIP 주석 |
| 접근성 | 6 | 대체 텍스트·제목 스타일·표 머리글·링크 글자·언어 | "여기" 링크 · 머리글 행 없는 표 |

점수는 **막음 10 · 주의 3 · 참고 0** 만큼 뺀다. 막음이 하나라도 있으면 `보류`, 주의만 있으면
`주의`, 둘 다 없으면 `통과`.

## 실측 ① 공개 DOCX 70개

Apache Tika 시험 문서 **66개**(Apache-2.0) + python-docx 시험 문서 **4개**(MIT)를 내려받아
(저장소에는 넣지 않음, `tools/fetch_corpus.py`) 전부 재봤다.

| 항목 | 값 |
|---|---|
| 문서 | **70개** (읽힘 68 · 잘린 파일 2개는 **읽지 못함 → 보류**) |
| 판정 | 주의 43 · 보류 27(읽지 못함 2 포함) · 통과 0 |
| 걸린 것 | 막음 **41** · 주의 **320** · 참고 **154** |
| 규모 | 문단 1,247 · 글자 100,734 · **8.9ms/문서** (70개 0.62초) |

문서 단위로 남아 있던 것:

| 무엇이 | 몇 개 문서 |
|---|---|
| 작성자 이름 | **42** |
| 회사명 | **14** |
| OLE 개체 | **11** |
| 대체 텍스트 없는 그림 | **11** |
| 바깥을 가리키는 관계 | 11 |
| 변경 기록 / 지운 글자 | **6 / 4** |
| 메모 (그중 미해결 3) | **5** |
| 숨은 글자 | 4 |
| 로컬 경로 | 5 |
| 매크로 | 1 |
| 쓰지 않는 그림(고아) | 1 |
| 미리보기 썸네일 | 3 |

많이 걸린 규칙 — `a11y-heading` 59 · `meta-title-default` 55 · `meta-app-template` 48 ·
`meta-lastby` 45 · `meta-creator` 42 · `meta-total-time` 38 · `meta-revision` 33.

## 실측 ② python-docx 를 정답지로 맞대기

우리가 XML 을 직접 읽어 뽑은 값과 python-docx 의 객체 모델을 같은 조건(본문 직계 문단·본문 표)에서
비교했다(`tools/crosscheck.py`). 코퍼스 70 + 예제 2 = **71개 중 69개 비교**(2개는 잘린 파일).

| 항목 | 일치 |
|---|---|
| 본문 문단 글자 | **63/69** (문단 467개) |
| 본문 표 개수·첫 칸 | **68/69** (표 28개) |
| core 속성 4개 (author·title·revision·last_modified_by) | 50/69 → **67/69** (python-docx 기본값 보정 후, 필드 276개) |
| 그림 수 | 60/69 |
| python-docx 가 본 문단을 모두 담은 문서 | 65/69 |

**어긋난 6건은 우리가 더 본 쪽이다.** python-docx 의 `paragraph.text` 는 `w:ins`(변경 기록의 추가
문장), `w:fldSimple`(필드 결과), 텍스트 상자 안의 글자를 건너뛴다. 예를 들어
`testWORD_2006ml.docx` 는 `…over the lazy brown <w:ins>dog</w:ins>` 인데 python-docx 는 "dog" 를
빼고 읽고, 우리는 Word 가 보여 주는 그대로 "dog" 를 포함한다. `testWORD_refFields.docx` 도
python-docx 는 "simple done", 우리는 필드 결과 "1" 을 포함한 "simple 1 done" 이다.
속성 쪽 차이는 python-docx 가 core.xml 이 빈 문서에 `python-docx`·`Word Document`·`revision 1`
이라는 **자기 기본값**을 채우기 때문이다(보정 후 67/69).

이 대조에서 **실제 버그 하나를 잡았다.** 텍스트 상자가 `mc:Choice`(wps)와 `mc:Fallback`(VML)에
두 번 들어 있는 파일에서 같은 문장을 두 번 세고 있었다(예: `Here is a text boxHere is a text box`).
글자를 셀 때 텍스트 상자 안쪽을 따로 세도록 고쳐 회귀 테스트를 붙였다.

## 실측 ③ 공개 문서를 실제로 고쳐 보기

읽히는 문서 69개 중 막음이 있던 **24개**를 `clean()` 으로 고쳐 새 파일을 쓰고 다시 쟀다
(`tools/clean_probe.py`). 원본은 건드리지 않는다.

| 항목 | 값 |
|---|---|
| 이미 깨끗해서 그대로 둔 문서 | 43 |
| 고친 문서 | **24** (실패 0) |
| 고친 파일이 python-docx 로 다시 열림 | **24/24** |
| 막음 | **38 → 2** |
| 남은 주의 | 36 (사람이 정할 것) |
| 보이는 글자 | 5,836 → 4,490 |
| 지운 숨은 글자 | 63곳 |
| 걸린 시간 | 1.36초 |

글자가 1,346자 줄어든 것은 대부분 **지워야 하는 글자**다 — `testWORD_emptyParaInTextbox.docx` 는
텍스트 상자 안의 숨은 문단 57곳(1,642자 → 358자)이 사라졌고, `testWORD_features.docx` 는 변경
기록의 지운 글자가 빠졌다. 남은 막음 2건은 **본문 글자 안에 박힌 경로**(`ext-local-path`)와
**여러 조각으로 쪼개진 `INCLUDETEXT` 필드**다 — 글자를 고치지 않는 이 도구가 손대면 내용이
바뀌므로, 지우지 않고 남겨서 보고한다.

## 안전

- **원본을 고치지 않는다.** `clean` 은 새 파일만 쓰고, 같은 경로에는 쓰지 않는다(MCP 툴이 거부).
- **읽지 못한 것은 통과로 바꾸지 않는다.** 잘린 파일·암호 걸린 패키지는 `보류`.
- **매크로·OLE 안쪽을 열지 않는다.** 있다는 사실과 파트 이름만 본다.
- **개인정보 값은 남기지 않는다.** 보고서에는 가린 값(`900***`, `go***@gmail.com`)과 개수만.
- MCP 서버는 `DOCX_GUARD_DIR` 밖의 경로를 거부한다.

## 설치·실행

```bash
cd day-29-docx-guard
pip install -e ".[dev]"

docx-guard check examples/before              # 0/100 · 보류 (exit 2)
docx-guard check examples/after               # 100/100 · 통과 (exit 0)
docx-guard check examples/before --area rev   # 영역 하나만
docx-guard clean examples/before out.docx     # 기록·메모·속성·바깥 참조를 지운 사본
docx-guard compare examples/before examples/after
docx-guard catalog --area cmt                 # 규칙 87종의 이유·고치는 법
python -m pytest                              # 693 passed
```

MCP 로 붙일 때:

```json
{"mcpServers": {"docx-guard": {
  "command": "python", "args": ["-m", "docx_guard.server"],
  "env": {"DOCX_GUARD_DIR": "/path/to/workspace"}}}}
```

### 툴 18개

`open_document` · `document_report` · `check_file` · `revision_report` · `comment_report` ·
`hidden_report` · `metadata_report` · `external_report` · `media_report` · `access_report` ·
`pii_report` · `structure_report` · `find_text` · `clean_document` · `compare_documents` ·
`rule_catalog` · `explain_rule` · `overview`

## 구조

```
docx_guard/
  package.py     ZIP·Content Types·관계 — 그릇을 읽는다(암호·중복·없는 파트)
  ooxml.py       문단·런·속성 — mc:Fallback 과 텍스트 상자를 두 번 세지 않는다
  revisions.py   변경 기록 · 설정 스위치
  comments.py    메모 · 해결 · 고아
  hidden.py      vanish · 흰 글자 · 1pt · 숨긴 행
  metadata.py    core · app · custom · rsid · docVars · 썸네일
  links.py       외부 관계 · 로컬 경로 · UNC · DDE/INCLUDE 필드
  media.py       고아 그림 · 촬영 정보 · 크기 · 이름
  access.py      대체 텍스트 · 제목 · 표 머리글 · 링크 글자 · 언어
  pii.py         형태 탐지와 가리기
  structure.py   패키지 무결성 · 매크로 · OLE · 서명 · 보호
  clean.py       기록 확정 · 메모 삭제 · 속성 비우기 · 바깥 참조 끊기 → 새 파일
  bundle.py      한 문서를 한 번에 재는 Audit
  rules.py       규칙 87종(무엇을·왜·어떻게 고치는지·걸리지 않은 기준)
  report.py      사람이 읽는 순서 · JSON
  cli.py         명령줄
  server.py      MCP 18툴
tests/           693 테스트 (in-memory MCP + stdio 서브프로세스 포함)
tools/           make_examples · fetch_corpus · corpus_probe · crosscheck · clean_probe
examples/        before/after — 같은 뼈대를 손으로 쓴 XML 로 만든 지원서
```

## 한계

- **PDF 로 바꾼 뒤의 모양**은 보지 않는다. 이 도구는 `.docx` 파일 안을 본다.
- **Word 화면을 흉내 내지 않는다.** '변경 내용 표시'를 켠 화면, 인쇄 결과, 페이지 나눔은 다르다.
- **이미지 안의 글자(OCR)·얼굴·서명 이미지**는 보지 않는다.
- **매크로·OLE 안쪽**은 열지 않는다 — 있다는 사실만 본다.
- 필드 명령이 **여러 조각으로 쪼개진 경우**(`w:instrText` 여러 개) 지우지 못할 수 있다.
- 본문 **글자 안의 경로·개인정보**는 지우지 않는다(내용이 바뀌므로). 찾아서 보고만 한다.
- `clean` 이 남기는 것은 **사람이 정할 것**이다 — 대체 텍스트, 제목 스타일, 흰 글자, 촬영 정보.
- 사진 메타데이터의 **상세 제거**는 [Day 17 `photo-guard`](../day-17-photo-guard/) 의 일이다.

## 라이선스

코드는 **MIT**. 참고한 원본은 [UseJunior/safe-docx](https://github.com/UseJunior/safe-docx)
(Apache-2.0), [knorq-ai/docx-mcp-server](https://github.com/knorq-ai/docx-mcp-server) (MIT)이며,
실측에 쓴 문서는 Apache Tika(Apache-2.0)와 python-docx(MIT) 시험 문서다(저장소에 넣지 않음).
