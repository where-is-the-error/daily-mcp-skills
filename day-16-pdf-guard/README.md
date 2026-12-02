# pdf-guard — 보내기 전에, 이 PDF 가 '무엇을 같이 보내는지' 잰다

**공개 MCP 2개를 섞어 만든 새 MCP 서버 (Day 16).**
PDF 한 개를 열어 **가린 척한 글자 · 흰 글자 · 2pt 미만 글자 · 메타데이터 · 첨부 · 꺼 둔 레이어 ·
번호 모양 · 글꼴 포함 · 쪽 크기·여백·해상도**를 규칙 **41종**으로 재고, **통과 / 주의 / 보류**로
판정한 뒤, **가린 글자를 새 파일에서 진짜로 지우고** 다시 재서 남은 것이 0인지 확인합니다.

```text
contract-leak.pdf — PDF 1.7 · 2쪽 · 26.1KB
글자 177자 · 이미지 1개 · 도형 4개 · 주석 2개 · 폼 칸 0개
메타데이터: title=근로 계약서 초안 · author=홍길동 · creator=HWP 2022
첨부 1개: memo.txt
덮인 글자 3곳 — 눈에 안 보이는데 파일에는 남아 있음
번호 모양: 주민등록번호 모양 1건 · 전화번호 1건 · 이메일 주소 1건

점수 0/100 · 판정 보류 · 규칙 36종 확인
막음 5 · 주의 6 · 참고 6

[막음]
  [1쪽] hidden-annot-text — Square 주석 아래 글자 18자가 남아 있습니다
      (71,232)–(313,251)pt · 렌더 std 0.0 · 샘플 '연락처••••••••'
      → 주석을 지워도 글자는 남습니다 — 글자를 지워야 합니다
  [1쪽] hidden-box-text — 가린 상자 안에 글자 15자가 그대로 있습니다
      검은 도형 rgb(0,0,0) · (142,208)–(228,224)pt · 렌더 std 0.0 · 샘플 '900••••••••'
  [1쪽] secret-pattern — 주민등록번호 모양 1건
  [1쪽] tiny-text — 12자가 2pt 미만
  [1쪽] white-text — 보이지 않는 흰 글자 16자
```

```text
$ pdf-guard redact examples/contract-leak.pdf --out 보낼것.pdf --contact --apply
지울 자리 5곳 · 1쪽 · 메타데이터도 비움 · 첨부도 버림
[1쪽]
  · (142,208)–(228,224) — 검은 도형 아래 글자가 남음 · 덮인 글자 15자
  · (71,232)–(313,253) — 주석이 덮은 글자가 남음 · 덮인 글자 18자
  · (111,269)–(212,283) — 연락처가 남음 · 이메일 hon••••••••
  · (72,387)–(229,403) — 흰 글자가 배경에 묻힘 · 덮인 글자 16자
  · (72,429)–(81,430) — 2pt 미만 글자 · 2pt 미만 글자 12자 — 복사하면 읽힘

저장: 보낼것.pdf
지운 자리 5곳 · 1쪽 · 사라진 글자 78자 · 지운 자리 밖에서 잃은 글자 0자
메타데이터 비움 · 첨부 1개 버림 · 크기 26.1KB → 23.6KB
지운 뒤 확인: 남은 글자 0 · 남은 번호 0

전 → 후 (contract-leak.pdf → 보낼것.pdf)
점수 0 → 76 · 판정 보류 → 주의
막음 5 → 0 · 주의 6 → 2
글자 177 → 99자
덮인 글자 후보 3 → 0곳
번호 모양 3 → 0건
```

> 재는 것은 **파일 안에 남은 것**입니다. 화면 캡처 이미지 안의 글자는 OCR 이 없어 읽지 않고,
> '주민등록번호 모양'은 모양만 보지 진짜 번호인지 검증하지 않습니다.
> 모르는 것은 통과로 바꾸지 않고 보고서에 그렇게 적습니다.

---

## 원본 2개

| 원본 | 라이선스 | 규모 (2026-12-02 확인) | 무엇을 가져왔나 |
|---|---|---|---|
| [I-CAN-hack/pdf-mcp](https://github.com/I-CAN-hack/pdf-mcp) — **MCP 서버** | **MIT** | ★ 83 · 포크 12 · 마지막 푸시 2026-11-16 · Python | **"쪽을 그림으로 그려 모델이 보게 한다"**는 태도와, PDF 를 *텍스트 추출*이 아니라 *쪽 단위 사실*로 다루는 구조. 검색만으로는 표·그림 속을 못 보므로 한 쪽을 PNG 로 렌더해 경로로 돌려주는 `render_page` 를 이 도구에도 넣었습니다. |
| [PSPDFKit/nutrient-pdf-mcp-server](https://github.com/PSPDFKit/nutrient-pdf-mcp-server) — **MCP 서버** | **MIT** | ★ 5 · 마지막 푸시 2026-11-23 · Python | **"문서를 탐색하고 설명한다"**는 질문 목록 — 페이지·텍스트·주석·폼·메타데이터를 나눠 읽고, 읽은 것을 근거로 답한다는 구성. 여기에 **'보내기 전 점검'**이라는 목적을 얹어, 읽기 도구를 판정·교정 도구로 바꿨습니다. |

원본 코드는 **한 줄도 복사하지 않았습니다.** 위 표는 두 저장소가 각각 고른 **질문**이고,
규칙 41종·점수·판정·지우기 계획·전후 확인은 이 저장소에서 새로 썼습니다
(`pdf_guard/inspect.py`, `rules.py`, `secrets.py`, `redact.py`, `report.py`).

### 원본과 다른 점 (왜 새로 만들었나)

- 원본 1은 **PDF 를 읽고 그리는** 도구이고, 원본 2는 **PDF 를 탐색하는** 도구입니다. 둘 다
  "이 파일을 남에게 보내도 되는가"에는 답하지 않습니다 — 글자가 잘 읽히고 구조가 멀쩡하면 통과입니다.
- 이 도구는 **읽기와 보내기 사이의 검사**를 맡습니다. 검은 사각형을 얹어 '가렸다'고 생각한 문서는
  화면에서는 가려져 있지만 파일에는 글자가 그대로 남아 복사·검색·AI 요약에 나옵니다.
  그래서 **파일 안에서 후보를 찾고, 그 자리를 실제로 렌더해 픽셀이 평평한지**를 함께 봅니다.
  둘 다 만족할 때만 '가려서 안 보이는데 남아 있다'고 말합니다.
- **가린 것과 지운 것을 구분합니다.** 원본들은 읽기만 하고, 지우는 일은 사용자가 다른 도구로 합니다.
  이 도구는 `redact_plan`(dry run) → `apply_redact`(새 파일에만) → `compare_pdfs`(다시 재기)로
  **지웠다는 사실을 스스로 확인**합니다. 원본 경로에는 절대 쓰지 않습니다.
- **보이는 글자는 건드리지 않습니다.** 검은 배경 위의 흰 라벨처럼 렌더에서 대비가 보이는 글자는
  후보에서 빼고 지우지 않습니다. 이 규칙이 없으면 논문 그림·표의 글자를 통째로 날립니다
  (아래 실측에서 공개 PDF 165곳 후보 중 실제로 안 보이는 것은 0곳이었습니다).

---

## 규칙 41종

규칙마다 **재는 것**과 **문제 아닌 때**(=`fine_when`)를 함께 적습니다. `pdf-guard rules` 로 전부 볼 수 있습니다.

| 묶음 | 규칙 |
|---|---|
| **노출** (16) | `hidden-box-text` `hidden-annot-text` `hidden-image-text` `white-text` `tiny-text` `offscreen-text` `metadata-author` `metadata-path` `metadata-draft` `xmp-history` `attachment` `hidden-layer` `secret-pattern` `contact-info` `form-values` `annotation-note` |
| **전달** (13) | `no-text-layer` `scan-page` `mixed-page-size` `not-a4` `mixed-orientation` `font-not-embedded` `file-too-large` `file-near-limit` `too-many-pages` `encrypted` `permissions-restricted` `blank-page` `low-dpi-image` |
| **읽기** (7) | `font-too-small` `text-clipped` `text-overlap` `low-contrast` `no-margin` `rotated-page` `dense-text` |
| **확인** (5) | `secret-after-redact` `text-lost` `metadata-after-redact` `page-count-changed` `size-changed` — 지운 뒤에만 돕니다 |

**점수**: 막음 25 · 주의 8 · 참고 2점씩. 같은 규칙이 100쪽에서 걸려도 감점은 한 번입니다.
막음이 하나라도 있거나 70점 미만이면 **보류**, 90점 미만이면 **주의**, 그 위는 **통과**.

**덮인 글자를 찾는 두 단계**

1. 파일 안에서: 어두운 채움 도형(밝기 ≤ 0.30, 40pt² 이상)·어두운 주석·불투명 이미지의 사각형 안에
   글자 중심이 들어 있는지. 흰 글자는 같은 높이끼리 줄로 묶어 후보로 삼습니다.
2. 화면에서: 그 사각형을 150DPI 로 렌더해 안쪽 픽셀의 표준편차가 3 미만이고 고유 색이 8 이하이면
   '평평하다'고 봅니다. 평평할 때만 "안 보이는데 남아 있다"고 말합니다.

---

## 실측

### 1) 예제 5개 (직접 만든 한국어 PDF — 이름·번호는 전부 지어낸 값)

| 파일 | 쪽 | 글자 | 덮인 글자(안 보임) | 막음 | 주의 | 참고 | 점수 · 판정 |
|---|---:|---:|---:|---:|---:|---:|---|
| `contract-leak.pdf` — 가린 척한 계약서 | 2 | 177 | 3곳 | 5 | 6 | 6 | **0 · 보류** |
| `contract-clean.pdf` — 같은 문서를 지운 판 | 2 | 99 | 0 | 0 | 2 | 4 | **76 · 주의** |
| `report-clean.pdf` — 문제 없는 보고서 | 2 | 1,618 | 0 | 0 | 0 | 0 | **100 · 통과** |
| `scan-only.pdf` — 이미지만 있는 스캔본 | 2 | 0 | 0 | 0 | 3 | 0 | **84 · 주의** |
| `planted-12.pdf` — 13쪽에 비밀 하나씩 심은 대조군 | 13 | 617 | 4곳 | 6 | 7 | 2 | **0 · 보류** |

- 대조군에 심은 규칙 **13개를 13개 모두** 잡았습니다 (`hidden-box-text` `white-text` `tiny-text`
  `hidden-annot-text` `metadata-author` `metadata-path` `metadata-draft` `xmp-history` `attachment`
  `hidden-layer` `form-values` `secret-pattern` `hidden-image-text`).
- 문제 없는 보고서는 **거짓 양성 0** — 41종 중 36종을 돌려 100점 통과였습니다.
- 계약서를 지운 판: 지운 자리 5곳 · 사라진 글자 78자 · **지운 자리 밖에서 잃은 글자 0자** ·
  첨부 1개 버림 · 26.1KB → 23.6KB. 남은 막음 0. 남은 주의 2개는 이 도구가 고치는 것이 아닙니다
  (쪽 크기 혼합, 꺼 둔 레이어의 글자 — 아래 한계 참고).

### 2) 공개 PDF 7개 (인터넷에서 받은 실제 문서, `tools/corpus_probe.py`)

| 파일 | 쪽 | MB | 글자 | 덮인 후보 | 안 보임 | 막음 | 주의 | 점수 |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| Attention Is All You Need (arXiv) | 15 | 2.1 | 38,450 | 148 | 0 | 0 | 2 | 78 |
| BERT (arXiv) | 16 | 0.7 | 62,048 | 4 | 0 | 0 | 6 | 88 |
| ResNet (arXiv) | 12 | 0.8 | 57,665 | 3 | 0 | 0 | 5 | 86 |
| GPT-4 Technical Report (OpenAI) | 100 | 5.0 | 278,252 | 10 | 0 | 0 | 14 | 70 |
| GDPR (EUR-Lex) | 88 | 0.9 | 356,314 | 0 | 0 | 0 | 2 | 82 |
| IRS Form 1040 | 2 | 0.3 | 9,911 | 0 | 0 | 0 | 1 | 86 |
| W3C dummy PDF | 1 | 0.01 | 14 | 0 | 0 | 0 | 1 | 92 |
| **합계** | **234** | **10.1** | **802,654** | **165** | **0** | **0** | **31** | — |

- 공개 문서 234쪽에서 **덮인 글자 후보 165곳**이 나왔지만, 렌더에서 대비가 보여 **실제로 안 보이는 것은 0곳**.
  후보의 대부분은 논문 그림 속 검은 막대와 그 위 라벨이었습니다. 이 0 이 이 도구의 안전장치입니다 —
  후보를 그대로 지웠다면 논문 그림의 글자 710자가 사라졌을 것입니다.
- 번호 모양 **10건**은 대부분 논문에 실린 저자 이메일(9건)과 숫자 덩어리 1건이었습니다.
  **모양으로 세는 것과 진짜 개인정보인 것은 다릅니다** — 이 도구는 앞의 것만 합니다.
- 공개 문서는 대체로 깨끗했습니다: 막음 0, 스캔 쪽 0, 첨부 0. 작성자가 남은 파일은 3/7.
- 받은 곳: `arxiv.org/pdf/1706.03762` · `arxiv.org/pdf/1810.04805` · `arxiv.org/pdf/1512.03385` ·
  `cdn.openai.com/papers/gpt-4.pdf` · `eur-lex.europa.eu` (CELEX:32016R0679) ·
  `irs.gov/pub/irs-pdf/f1040.pdf` · `w3.org` dummy.pdf. 파일 목록은 `tools/corpus-stats.json` 에 있습니다.

---

## 설치·사용

```bash
pip install -e ".[dev]"          # pymupdf, mcp, pytest, pillow, numpy
pdf-guard check 계약서.pdf                 # 재고 판정 (보류면 종료 코드 2)
pdf-guard hidden 계약서.pdf                # 덮여서 안 보이는데 남은 글자
pdf-guard secrets 계약서.pdf               # 번호 모양 — 값은 가려서
pdf-guard redact 계약서.pdf --out 보낼것.pdf --apply
pdf-guard compare 원본.pdf 보낼것.pdf      # 같은 규칙으로 전후 비교
pdf-guard render 계약서.pdf --page 1 --out-dir renders
pdf-guard rules --explain hidden-box-text
```

MCP 서버 (stdio, 툴 12개):

```json
{"mcpServers": {"pdf-guard": {
  "command": "python", "args": ["-m", "pdf_guard.server"],
  "env": {"PDF_GUARD_DIR": "/path/to/pdfs"}}}}
```

`open_pdf` → `check_pdf` / `find_problems` / `hidden_regions` / `secret_hits` /
`page_text` / `render_page` → `redact_plan` → `apply_redact` → `compare_pdfs`.

`PDF_GUARD_DIR` 를 주면 상대 경로가 그 폴더 안으로 제한됩니다.

---

## 한계 — 이 도구가 보지 않는 것

- **스캔 이미지 안의 글자는 읽지 않습니다**(OCR 없음). 이미지 *아래*에 남은 글자만 찾습니다.
- **번호의 진위를 검증하지 않습니다.** '주민등록번호 모양'은 정규식이 본 모양일 뿐입니다.
- **덮인 글자 판정은 150DPI 픽셀**입니다. 아주 얇은 선·반투명 덮개는 사람 눈과 다르게 판정될 수 있습니다.
- **꺼 둔 레이어(OCG)의 글자는 자동으로 지우지 않습니다.** 레이어 소속은 글자마다 알 수 없어,
  경고만 하고 사람이 원본 편집기에서 확인해야 합니다.
- **지운 자리에 무엇을 넣을지는 정하지 않습니다** — 마스킹 문구·서명·빈칸은 사람 몫입니다.
- 200쪽을 넘는 문서는 앞 200쪽만 봅니다(그 사실을 보고서에 적습니다).
- 암호가 걸린 PDF 는 열지 않고, 열 수 없다고 말합니다.

---

## 테스트

```bash
python3 -m pytest        # 258 passed
```

- `test_model` 38 · `test_secrets` 27 · `test_inspect` 36 · `test_rules` 45 ·
  `test_redact` 39 · `test_report` 26 · `test_cli` 23 · `test_server` 24
- 진짜 MCP 클라이언트로 **in-memory** 와 **stdio 서브프로세스** 양쪽에서 열고, 재고, 지우고, 비교합니다.
- 회귀 테스트: 검은 배경 위 흰 라벨은 '보이는 글자'라 계획에 들어가지 않습니다.

## 릴스

- `reels-day16.mp4` — 1080×1920 · H.264 High + AAC 48kHz 스테레오 · 20.5초 · -15.3 LUFS · -3.1 dBTP · 앞뒤 무음 없음 · Safe Zone 9프레임 밝은 픽셀 0
- `reels-day16-poster.png` — 커버
- `instagram-caption.md` — 복사용 캡션

## 라이선스

MIT. 원본 2개(`I-CAN-hack/pdf-mcp`, `PSPDFKit/nutrient-pdf-mcp-server`)도 MIT 이며,
이 저장소는 그 코드를 복사하지 않고 질문만 가져왔습니다.
