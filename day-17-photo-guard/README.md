# photo-guard — 사진을 보내기 전에, 이 사진이 '무엇을 같이 보내는지' 잰다

**공개 MCP 2개를 섞어 만든 새 MCP 서버 (Day 17).**
사진 한 장을 열어 **EXIF · XMP · 확장 XMP · IPTC · PNG 글 칸 · JPEG 주석 · EOI 뒤 붙은 덩어리**를 읽고,
그 안의 **위치·사람·기기·시간·편집 이력과 파일 속 두 번째 사진(썸네일)**을 규칙 **48종**으로 잰 뒤
**통과 / 주의 / 보류**로 판정합니다. 그리고 **새 파일에서 메타데이터 칸만 지우고**,
*남은 필드 0* 과 *픽셀 동일*을 스스로 다시 재서 확인합니다.

```text
home-gps.jpg — JPEG · 26,782B · 900×1200 (1.1MP) · 메타데이터 필드 44개
위치 37.50000,126.80000 (EXIF) · 촬영 2024:11:21 14:02:33 · Canon EOS R6

점수 0/100 · 판정 보류 · 규칙 48종 확인
막음 6 · 주의 13 · 참고 13
영역: 위치 9 · 사람 6 · 기기 6 · 시간 4 · 사본 2 · 편집 3 · 형식 2

[막음]
  [기기] serial-number — 기기·렌즈 일련번호
      BodySerialNumber=SN-0421-8877 · LensSerialNumber=LN-1123 · ImageUniqueID=0123456789abcdef…
      → 일련번호는 '이 사진과 저 사진이 같은 사람 것'을 잇는 데 쓰입니다. (EXIF 칸을 지웁니다.)
  [사람] owner-name — 카메라 소유자 이름
      CameraOwnerName=홍길동
      → CameraOwnerName/OwnerName 은 기기에 입력해 둔 실명입니다. (EXIF·XMP 칸을 지웁니다.)
  [사본] thumbnail-differs — 썸네일이 본 사진과 다름
      본 사진과 다른 장면 · 내용차 44.9 · 비율 0.75 vs 0.75
      → 자르거나 가린 뒤에도 썸네일은 자르기 전 장면을 보여 줍니다 — '가렸는데 남은' 것과 같습니다.
  [사본] thumbnail-present — EXIF 안의 작은 사본(썸네일)
      1,189B · image/jpeg
      → 파일 하나에 사진이 두 장 들어 있습니다. 썸네일에도 같은 장면이 담깁니다.
  [위치] gps-exif — EXIF 에 위경도
      37.500000, 126.800000 · 샘플 '37°30'00.0"N 126°47'60.0"E'
      → 집·회사에서 찍은 사진이면 그 좌표가 파일에 그대로 들어 있습니다. 화면에는 안 보입니다.
  [위치] gps-xmp — XMP 에 위경도
      37.500000, 126.800000
      → XMP 는 EXIF 와 다른 칸이라, EXIF 만 지우는 도구로는 이 좌표가 남습니다.
```

```text
$ photo-guard plan examples/home-gps.jpg
  · EXIF 1개 · 2,115B — 메타데이터
  · XMP 1개 · 932B — 메타데이터
  · IPTC 1개 · 128B — 메타데이터
  · COM 1개 · 49B — 메타데이터
남김: JFIF (색에 필요)
회전 보정: 픽셀을 돌려 저장합니다 — 다시 인코딩(품질 95), 완전 동일 아님
지울 바이트 합계 3,224B / 26,782B
원본은 그대로 둡니다 — 새 파일 이름을 주세요.

$ photo-guard strip examples/home-gps.jpg --out 보낼것.jpg
저장: 보낼것.jpg
지운 칸 4개 · 메타데이터 3,224B
크기 26,782B → 37,716B (재인코딩으로 +10,934B)
회전 보정으로 다시 인코딩 — 보이는 사진 기준 픽셀 평균 차이 0.00/255 (품질 95, 완전 동일 아님)

전 → 후
점수 0 → 100 · 판정 보류 → 통과
막음 6 → 0 · 주의 13 → 0
메타데이터 필드 44 → 0
위경도 있음 → 없음
회전 보정: 픽셀을 돌려 다시 인코딩했습니다(품질 95)

$ photo-guard compare examples/home-gps.jpg 보낼것.jpg
점수 0 → 100 · 판정 보류 → 통과
막음 6 → 0 · 주의 13 → 0
메타데이터 필드 44 → 0
크기 26,782B → 37,716B
위경도 EXIF + XMP → 없음
픽셀 동일(회전 보정 후 · 재인코딩)
```

> 재는 것은 **파일에 남은 것**입니다. HEIC·AVIF·TIFF 는 읽지 않고(보류), MakerNote 안쪽은
> 해석하지 않으며, 화면 속 글자(OCR)와 얼굴은 판정하지 않습니다. **모르는 것은 통과로 바꾸지 않고
> 보고서에 그렇게 적습니다** — `overview`·`check_photo` 출력 하단에 매번 함께 나옵니다.

---

## 원본 2개

| 원본 | 라이선스 | 규모 (2026-12-03 확인) | 무엇을 가져왔나 |
|---|---|---|---|
| [stass/exif-mcp](https://github.com/stass/exif-mcp) — **MCP 서버** | **BSD-2-Clause** | ★ 40 · 포크 8 · 마지막 푸시 2025-11-14 · TypeScript | **"칸(segment)별로 나눠 묻는다"** — EXIF/XMP/ICC/IPTC/JFIF 를 한 덩어리로 던지지 않고 따로 읽고, 방향·GPS·썸네일을 각각의 질문으로 꺼내는 구성. 외부 실행 파일 없이 **완전 오프라인**으로 읽는다는 태도. |
| [vgribok/exiftool-mcp-server](https://github.com/vgribok/exiftool-mcp-server) — **MCP 서버** | **ISC** | ★ 3 · 포크 1 · 마지막 푸시 2026-10-24 · TypeScript | **"도구는 질문 모양이어야 한다"** — 전체 태그 덤프(`all_or_some`)가 아니라 *위치*, *시각*, *위치+시각* 처럼 목적에 맞춘 4개의 좁은 툴. 그리고 exiftool 을 실행할 때의 보안 고지 — 이 도구는 **외부 프로그램을 실행하지 않고** 바이트를 직접 읽습니다. |

원본 코드는 **한 줄도 복사하지 않았습니다.** 위 표는 두 저장소가 각각 고른 **질문**이고,
TIFF/IFD 파서·XMP 파서·IPTC 8BIM 파서·PNG/WebP 칸 처리·규칙 48종·점수·지우기 계획·전후 확인은
이 저장소에서 새로 썼습니다 (`photo_guard/exif.py`, `xmp.py`, `iptc.py`, `png.py`, `webp.py`,
`rules.py`, `strip.py`, `pixels.py`).

### 원본과 다른 점 (왜 새로 만들었나)

- 원본 1은 **사진을 분석하는** 도구, 원본 2는 **사진의 위치·시각을 꺼내는** 도구입니다.
  둘 다 "이 파일을 남에게 보내도 되는가"에는 답하지 않습니다 — 읽히고 좌표가 나오면 끝입니다.
- 이 도구는 **보내기 직전의 검사**를 맡습니다. 그래서 읽는 것의 목록이 다릅니다:
  *화면에 안 보이는데 파일에 남는 것* — 검게 칠한 게 아니라 **썸네일**에 남은 원본 장면,
  EXIF 를 지워도 **XMP 에 한 번 더** 적힌 좌표, 사진이 끝난 **EOI 뒤에 붙은 덩어리**.
- **지우는 것과 남기는 것을 나눕니다.** ICC 색 프로파일과 Adobe APP14 는 정보가 아니라 **색**이라
  남깁니다(지우면 색이 바뀝니다). 회전 표시(Orientation)는 지우기 전에 **픽셀을 돌려** 저장하고,
  돌리지 않으면 "사진이 눕습니다"라고 보고합니다.
- **지웠다는 사실을 스스로 확인합니다.** `strip_plan`(dry run) → `apply_strip`(새 파일에만) →
  `compare_photos`(같은 규칙으로 다시 재기). 원본 경로에는 절대 쓰지 않습니다.

---

## 규칙 48종

| 영역 | 수 | 예 |
|---|---|---|
| 위치 | 10 | `gps-exif` · `gps-xmp` · `gps-extended-xmp` · `gps-altitude` · `gps-precision` · `location-iptc` |
| 사람 | 6 | `owner-name` · `artist-copyright` · `iptc-byline` · `caption-text` · `user-comment` · `keywords` |
| 기기 | 6 | `serial-number` · `image-unique-id` · `host-computer` · `maker-notes` · `device-model` · `device-software` |
| 시간 | 4 | `taken-at` · `time-with-offset` · `time-mismatch` · `gps-time-utc` |
| 사본 | 4 | `thumbnail-present` · `thumbnail-differs` · `thumbnail-large` · `png-exif` |
| 편집 이력 | 8 | `edit-history` · `creator-tool` · `xmp-extended` · `trailing-data` · `jpeg-comment` · `xmp-unparsed` |
| 형식·색 | 10 | `orientation-not-normal` · `icc-profile`(keep) · `adobe-app14`(keep) · `png-text` · `webp-metadata` · `unsupported-format` |

- 심각도: **막음 7 · 주의 22 · 참고 19**. 점수 = 100 − (막음 20 · 주의 6 · 참고 1), 0에서 멈춤.
  판정: 막음 또는 읽지 못함 → **보류**, 주의 → **주의**, 나머지 → **통과**.
- 규칙마다 `lesson`(왜 문제인가) · `fine_when`(문제가 **아닌** 때) · `fix`(지울지 남길지)를 함께 적었습니다.
  예: 썸네일은 **회전해서 같으면 같은 장면**으로 봅니다 — 비율만 다른 작은 원본을 '자른 사진'으로
  오판하지 않으려고 0/90/180/270° 중 가장 가까운 값으로 비교합니다.

## 툴 12개

`open_photo` · `check_photo` · `find_problems` · `where_and_when` · `device_report` ·
`thumbnail_report` · `list_fields` · `strip_plan` · `apply_strip` · `compare_photos` ·
`rule_catalog` · `overview`

---

## 검증

### 테스트 **312 passed**

```text
jpeg 23 · exif 29 · xmp 20 · iptc 10 · png 16 · webp 10 · model 28 · rules 74
audit 10 · strip 23 · report 24 · cli 17 · server 28
```

`test_server.py` 는 **진짜 MCP 클라이언트**로 in-memory 와 **stdio 서브프로세스** 양쪽에서
툴 목록·검사·계획·적용·비교·경로 제한을 호출합니다. 테스트용 사진은 모두 **합성**입니다
(이름 '홍길동', 좌표 37.5,126.8 — 실제 사람·장소와 무관).

### 실측① — 공개 사진 **130장**

| 표본 | 장 | 위경도 | 썸네일 | 썸네일≠본사진 | 일련번호 | 이름·저작자 | 필드 합계 → 지운 뒤 | 픽셀 동일 |
|---|---|---|---|---|---|---|---|---|
| [ianare/exif-samples](https://github.com/ianare/exif-samples) `jpg/` | 89 | 17 | 53 | 3 | 4 | 12 | 2,749 → **0** | **89/89** |
| [exiftool/exiftool](https://github.com/exiftool/exiftool) `t/images` | 41 | 6 | 29 | 1 | 3 | 10 | 1,496 → **0** | **41/41** |
| 합계 | **130** | **23** | **82** | **4** | **7** | **22** | **4,245 → 0** | **130/130** |

- 지운 뒤 **남은 필드 0** 인 사진 **130/130**. 회전 보정으로 다시 인코딩한 사진 19장(그 외 111장은
  엔트로피 데이터를 그대로 옮겨 **바이트 단위 픽셀 동일**).
- 메타데이터는 파일의 **2.9%** (41,010,360B 중 1,176,772B). 한 장 최대 **43,390B**(삼성 디지캠),
  한 장 최대 **85필드**.
- 판정 분포: **보류 89 · 주의 32 · 통과 9**. 지우기 **중앙값 4.5ms**(최대 3.6초 — 4,000만 화소 사진).
- 원본 파일은 저장소에 넣지 않았습니다: 내려받아 임시 폴더에서 재고 지웠습니다
  (`tools/corpus_probe.py`). 표본의 좌표·이름은 README에 옮기지 않습니다.

**정직하게 적는 빈칸**: 이 표본 130장 중 **XMP 에 따로 좌표가 든 사진은 0장**이었습니다. 흔한 일은
아니지만, 있으면 EXIF 만 지우는 도구로는 남습니다 — 그 경우는 합성 예제(`examples/home-gps.jpg`)로
재현했습니다: `--only exif` 로 지우면 **점수 0 → 48 · 막음 1(`gps-xmp`) 유지**.

### 실측② — 같은 값을 Pillow 와 다르게 읽지 않는가 (교차검증)

`tools/crosscheck.py` 가 기기·시각·일련번호·방향·GPS 좌표를 **Pillow 의 독립 EXIF 구현**과 대조합니다.

| 표본 | 사진 | 대조한 값 | 일치 | 불일치 |
|---|---|---|---|---|
| exif-samples | 89 | 397 | **397 (100.0%)** | 0 |
| exiftool images | 41 | 204 | **204 (100.0%)** | 0 |
| 합계 | 130 | **601** | **601** | **0** |

Pillow 가 `nan` 으로 읽은 2장(분모 0 좌표)은 대조에서 **제외**하고 그 사실을 출력합니다.
(교차검증은 *읽기*만 봅니다. 지우기의 정확성은 ①의 전후 재기로 잽니다.)

### 실측③ — 예제 before → after

`examples/home-gps.jpg` (합성): **0/100 · 보류 (막음 6)** → 지운 뒤 **100/100 · 통과 (막음 0)**,
필드 **44 → 0**, 썸네일 **1,189B** 사라짐, 픽셀 **보이는 사진 기준 0.00/255**.
`examples/screenshot.png` 66 → **100**, `examples/chatshare.webp` 65 → **100** (VP8X 깃발까지 끔).

### 실측④ — 읽지 못하는 형식은 '보류'

공개 표본의 **HEIC 2장**은 읽지 못합니다(`unsupported-format`, 판정 보류). 아이폰 기본 형식이라
이 도구의 가장 큰 구멍이고, README·`overview`·모든 보고서에 그렇게 적습니다.

---

## 안전 장치

- **원본 불변**: 읽기만 하고, 지우기는 새 파일에만. 같은 경로·이미 있는 경로는 **거부**합니다.
- **외부 실행 없음**: exiftool 같은 바이너리를 부르지 않습니다. 파싱 중 네트워크도 쓰지 않습니다.
- **색 보존**: ICC 프로파일과 Adobe APP14 는 지우지 않습니다(정보가 아니라 색).
- **회전 보정은 선택**: 기본은 픽셀을 돌려 저장(재인코딩, 품질 95)이고, 끄면 "사진이 눕습니다"를 보고합니다.
- **모르면 보류**: 읽지 못한 EXIF/XMP, HEIC·TIFF, MakerNote 는 통과가 아니라 보류/주의입니다.
- **픽셀 검증**: 지운 뒤 디코드해 비교합니다. 손실 없이 지운 경우 **완전 동일**이어야 통과.

## 한계

- **HEIC·AVIF·TIFF** 는 읽지 못합니다(아이폰 기본 형식 — JPEG 로 내보낸 뒤 다시 검사하세요).
- **MakerNote** 안쪽은 해석하지 않습니다 — 제조사 전용이라 무엇이 들었는지 모른 채 지웁니다.
- **화면 캡처 이미지 속 글자(OCR)**, **얼굴**, 그리고 *사진 내용이 사적인지*는 판정하지 않습니다.
- **이미 올라간 사본·썸네일 캐시**는 되돌리지 못합니다. 이 도구는 *보내기 전*만 막습니다.
- 좌표가 **진짜 그 장소인지** 검증하지 않습니다(적힌 값을 그대로 읽습니다).
- JPEG 재인코딩(회전 보정)은 손실 압축입니다 — 픽셀 평균 차이를 숫자로 보고합니다.
- `time-mismatch` 는 파일 수정 시각을 쓰므로, 내려받은 사진에서는 늘 참고로 뜹니다.

---

## 설치 · 실행

```bash
cd day-17-photo-guard
pip install -e ".[dev]"

photo-guard check 사진.jpg                 # 0 통과/주의 · 2 보류
photo-guard check 사진.jpg --severity block
photo-guard where 사진.jpg                 # 좌표·고도·방향·GPS 시각
photo-guard device 사진.jpg
photo-guard thumb 사진.jpg
photo-guard plan 사진.jpg                  # dry run
photo-guard strip 사진.jpg --out 보낼것.jpg
photo-guard strip 사진.jpg --out x.jpg --only exif   # 흔한 'EXIF 만 지우기' 재현
photo-guard compare 사진.jpg 보낼것.jpg
photo-guard rules --domain 위치
```

MCP 클라이언트 설정:

```json
{"mcpServers": {"photo-guard": {
  "command": "python", "args": ["-m", "photo_guard.server"],
  "env": {"PHOTO_GUARD_DIR": "/path/to/photos"}}}}
```

`PHOTO_GUARD_DIR` 를 주면 상대 경로가 그 폴더 안으로 제한됩니다(밖으로 나가는 `../` 는 거부).

### 실측 재현

```bash
python tools/corpus_probe.py --dir <exif-samples>/jpg --limit 100    # 표본 재기
python tools/crosscheck.py <exif-samples>/jpg                        # Pillow 대조
python tools/make_examples.py                                        # examples/ 다시 만들기
```

## 폴더

```text
photo_guard/
  jpeg.py     JPEG 칸 읽기·다시 쓰기 (SOS 뒤 픽셀은 그대로, EOI 뒤 덩어리 분리)
  exif.py     TIFF/IFD 파서 (IFD0·Exif·GPS·Interop·IFD1 썸네일, 빅엔디언)
  xmp.py      RDF/XML + 깨진 XML 정규식 폴백 + 확장 XMP 이어 붙이기
  iptc.py     APP13 8BIM / IIM
  png.py      PNG 칸 (tEXt·iTXt·zTXt·eXIf·tIME)
  webp.py     RIFF 칸 + VP8X 깃발
  model.py    한 장의 사실 모으기
  rules.py    규칙 48종 (lesson · fine_when · fix)
  audit.py    점수·판정
  pixels.py   픽셀 비교·회전
  strip.py    계획 → 적용 → 다시 재기
  report.py   보고서 글
  server.py   MCP 12툴 / cli.py  명령줄
tests/        312 tests
tools/        photo_factory(합성 사진) · corpus_probe(공개 표본) · crosscheck(Pillow 대조) · make_examples
examples/     합성 사진 4장 (개인정보 없음)
```

## 라이선스

이 저장소 코드는 MIT. 원본 2개는 각각 BSD-2-Clause(stass/exif-mcp), ISC(vgribok/exiftool-mcp-server)이며
**코드를 복사하지 않고 설계만 참고**했습니다.
