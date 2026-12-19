# qr-guard — 인쇄·게시하기 전에 이 QR 코드가 실제로 찍히는지 재는 MCP

> **Day 33** · [pranav-bhatkar/qrzap](https://github.com/pranav-bhatkar/qrzap) × [domdomegg/barcode-scanner-mcp](https://github.com/domdomegg/barcode-scanner-mcp)

QR 코드는 만들기는 쉽지만 **찍히는지**는 아무도 안 재 봅니다. qr-guard 는 이미지(또는 내용 문자열)
하나를 열어 격자·여백·정정·명암·내용·노출을 재고, 카메라가 찍는 것처럼 줄이고 흐리고 압축하고
기울여서 **실제 디코더 셋**(자체 격자 디코더·OpenCV·zxing-cpp)이 아직 읽는지 시험합니다.
읽지 못한 것은 통과가 아니라 **보류**로 남깁니다.

```
poster-bad.png · 50×50 · 415B · 25×25 모듈 (버전 2) · L/3 · 모듈 2.00px
점수 0/100 · 판정 보류 (막음 3 · 주의 4 · 참고 1)

■ [cropped-symbol]    기호가 이미지 가장자리에 잘려 붙어 있다
■ [module-under-3px]  모듈이 3픽셀 미만이다
■ [quiet-zone-missing] 조용한 칸(여백)이 없다
▲ [ecc-l] … ▲ [inverted-code] … ▲ [colored-modules] … ▲ [colored-background] …
  → qr-guard fix poster-bad.png --out poster-good.png
점수 0 → 100 · 판정 보류 → 통과 · 정정 L → Q · 모듈 2.0px → 8.0px · 내용 보존: O · 해결 7개
```

## 원본 2개 (실제 공개 저장소)

| 원본 | 라이선스 | ★ | 최근 푸시 | 가져온 설계 |
|---|---|---|---|---|
| [pranav-bhatkar/qrzap](https://github.com/pranav-bhatkar/qrzap) | MIT | 4 | 2026-04-07 | **구조화된 내용** — URL·WiFi·전화·이메일·SMS·vCard·글자를 `ssid`·`password`·`fn` 같은 칸으로 받아 스캐너가 기대하는 규격 문자열(`WIFI:T:WPA;S:…;P:…;;`, vCard CRLF, `mailto:` 쿼리 인코딩)로 만든다. MCP 툴 1개(`generate_qr`, 7종) |
| [domdomegg/barcode-scanner-mcp](https://github.com/domdomegg/barcode-scanner-mcp) | MIT | 1 | 2026-12-17 | **찍어서 읽기** — 이미지를 넘겨 `decode_image` 로 실제 내용을 읽어 확인하고 `generate_qr` 로 다시 만들며(툴 3개: `decode_image`·`generate_qr`·`generate_barcode`), "찍어 보기 전의 QR 은 모른다"는 태도 |

두 원본의 **코드는 한 줄도 복사하지 않았습니다**(License 표기만 남김). 아이디어만 조합해
ISO/IEC 18004 표를 직접 구현했습니다: QR **인코더**(버전 1–40 · 자동 마스크 · 페널티 N1–N4),
**디코더**(격자 샘플링 · 형식/버전 정보 BCH · Reed–Solomon 정정 · 세그먼트 파싱),
**Reed–Solomon**(GF(256) 인코딩·신드롬·Berlekamp–Massey·Chien·오류 크기 풀이).
런타임 의존성은 `mcp`·`pillow`·`numpy` 뿐이고, OpenCV·zxing-cpp 는 있으면 함께 디코더로 씁니다.

## 무엇을 재는가 — 규칙 64종 (막음 14 · 주의 42 · 참고 8)

| 영역 | 규칙 수 | 예 |
|---|---:|---|
| 격자·모양 `geometry` | 11 | `no-symbol`(못 찾으면 보류) · `finder-damaged` · `timing-broken` · `version-too-dense` · `soft-modules` · `cropped-symbol` · `dark-module-off` · `data-balance-off` |
| 조용한 칸 `quiet` | 4 | `quiet-zone-missing`(0 모듈) · `quiet-zone-short`(<4 모듈) · `quiet-zone-uneven` · `transparent-background` |
| 형식·정정 `format` | 8 | `format-unreadable`(BCH 3비트 초과) · `format-copies-differ` · `ecc-l` · `ecc-m` · `format-brute-recovered` · `version-info-bad` · `payload-near-capacity` |
| 명암·색 `contrast` | 5 | `low-contrast`(<3:1) · `contrast-thin`(3~4.5:1) · `inverted-code` · `colored-modules` · `colored-background` |
| 크기·인쇄 `print` | 2 | `module-under-3px` · `module-under-5px` |
| 내용·주소 `payload` | 16 | `url-http` · `url-shortener` · `url-userinfo` · `url-punycode` · `url-mixed-script`(동형이의어) · `url-ip-literal` · `url-nonstandard-port` · `url-long` · `url-tracking-params` · `payload-control-chars` … |
| 노출 `exposure` | 9 | `exposure-wifi-password` · `exposure-wifi-wep` · `exposure-otp-secret`(otpauth → 막음) · `exposure-personal-contact` · `exposure-phone-number` · `exposure-geo-position` … |
| 판독·손상 `decode` | 4 | `no-decoder-reads` · `own-decode-failed` · `rs-corrected` · `decoders-disagree` |
| 카메라 시험 `probe` | 5 | `probe-fail-clean`(모듈 4px 이하에서 못 읽음) · `probe-fail-blur` · `probe-fail-jpeg` · `probe-fail-tilt`(12°) · `probe-fail-washed`(대비 45%) |

점수 100 에서 **막음 −25 · 주의 −8 · 참고 0**, 막음이 하나라도 있으면 **보류**, 주의만 있으면 **주의**, 아니면 **통과**.
비밀번호·2차 인증 비밀 값은 보고서에 **절대 싣지 않고** 존재·길이만 적습니다.

## 고치기와 인쇄 계획

- `fix_plan` 은 자동으로 고칠 수 있는 것(여백·배경·정정 수준·배율·색)과 사람이 판단할 것
  (URL 의 http→https, 단축 주소, WiFi 비밀번호 게시 여부, otpauth)을 나눕니다.
- `write_fixed_image` 는 **읽은 내용을 그대로** 검정-흰색 · 여백 4모듈 · 정수 배율(≥8px) ·
  정정 Q/H(원본보다 낮추지 않음)로 **새 PNG** 에 다시 인코딩하고, 쓴 파일을 곧바로 다시 재어
  전/후를 보고합니다. 원본 덮어쓰기 거부 · 내용 보존 실패 시 예외 · 내용이 다르면 내용 변경은 하지 않습니다.
- `print_plan` 은 모듈 크기에서 300DPI 인쇄 시 모듈 mm, 최소 인쇄 한 변(모듈 ≥0.5mm 손에 든 폰 /
  ≥1.0mm 벽면 게시), 추정 스캔 거리(≲ 코드 한 변 ×10)를 계산합니다(경험칙 추정임을 함께 표기).

## MCP 툴 20개

`open_image` · `open_payload` · `image_report` · `audit_image` · `geometry_report` ·
`format_report` · `contrast_report` · `payload_report` · `decode_report` · `exposure_report` ·
`probe_report` · `print_plan` · `fix_plan` · `write_fixed_image` · `build_payload_tool` ·
`make_qr` · `compare_images` · `rule_catalog` · `explain_rule` · `overview`

```json
{"mcpServers": {"qr-guard": {
  "command": "python", "args": ["-m", "qr_guard.server"],
  "env": {"QR_GUARD_DIR": "/path/to/images"}}}}
```

`QR_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않습니다.

## 설치 · 실행

```bash
cd day-33-qr-guard
pip install -e ".[probe,dev]"          # probe: opencv-python-headless · zxing-cpp (선택, 있으면 더 많이 봅니다)

qr-guard check examples/before/poster-bad.png        # 0/100 · 보류 (막음 3)
qr-guard fix   examples/before/poster-bad.png --out /tmp/poster.png   # → 100/100 · 통과
qr-guard check examples/after/poster-good.png --width-mm 60
qr-guard build --type wifi --params '{"ssid":"guest","password":"12345678"}' --out /tmp/wifi.png --verbose
qr-guard probe examples/after/poster-good.png --width-mm 60
qr-guard scan ./posters --no-probe
qr-guard rules --group payload
qr-guard explain exposure-otp-secret
qr-guard payload "http://bit.ly/x?utm_source=qr"
```

JSON 출력: `qr-guard check IMG --json`. 파이썬 API: `qr_guard.audit_image(path)`, `qr_guard.read_image(path)`,
`qr_guard.encode(text, ecc="Q")`, `qr_guard.write_fixed_image(audit, out)`.

## 구조

```
qr_guard/
  spec_tables.py  ISO/IEC 18004 표(버전별 블록·정렬 패턴·형식/버전 워드) — 숫자만, Segno 1.6.6 로 교차 확인
  spec.py         버전 크기·용량·형식 워드 BCH·마스크 조건
  rs.py           GF(256) Reed–Solomon 인코딩·신드롬·Berlekamp–Massey·Chien·오류 크기
  encoder.py      세그먼트(숫자/영숫자/바이트)·버전 선택·코드워드·배치·마스크·페널티
  render.py       모듈 행렬 → PNG(정수 배율·색·투명)·SVG
  decoder.py      격자 → 코드워드 → RS 정정 → 세그먼트(ECI·kanji 포함)·형식/버전 정보
  reader.py       사각형(bbox·OpenCV·zxing) → 버전 후보별 함수 패턴 일치 → 격자 샘플링·여백·명암·번짐
  payload.py      구조화 빌더(url·text·wifi·vcard·email·tel·sms·geo)와 내용 분석(URL 위험·노출)
  probe.py        카메라 열화 시험(축소·흐림·JPEG40·기울기 12°·대비 45%) × 디코더 셋
  rules.py        규칙 64종(조건·괜찮은 때·할 일)
  audit.py        측정 → 규칙 적용 → 점수·판정·근거
  fix.py          인쇄 계획·고치기 목록·새 PNG 재인코딩·전/후 비교
  report.py       글·JSON 보고서(모든 보고서 끝에 한계)
  cli.py          check·fix·build·probe·decode·print·scan·rules·explain·payload
  server.py       MCP 툴 20개
examples/         before(0/100) · after(100/100) · payloads(위험 URL·WiFi·otpauth·깨끗한 URL)
tools/            corpus_probe.py · segno_crosscheck.py · roundtrip_probe.py
reels/            build_reels.py · build_audio.py · verify.py (릴스·커버·Safe Zone 검증)
```

## 테스트

```
pytest  →  677 passed (16초): spec 266 · rule_battery 196 · rs 29 · payload 28 · encoder 26 ·
           reader 22 · fix 20 · server 16 · decoder 15 · report 15 · probe 11 · audit 10 · cli 10 ·
           examples 7 · rules 6 (server 는 in-memory + stdio 서브프로세스 MCP 둘 다)
```

- **규칙 배터리**: 64종 각각에 대해 깨끗한 감사에서는 안 걸리고, 측정값 하나만 바꾸면 걸리는지 확인.
- **예제**: `examples/before/poster-bad.png` (0/100 보류) → `fix` → `examples/after/poster-good.png` 와 **픽셀까지 같은** 파일이 다시 만들어지고 100/100 통과.
- **실제 ffmpeg·이미지 I/O** 로 테스트가 돕니다(네트워크·외부 QR 라이브러리 없이).

## 실측 (2026-12-19, `work/` 는 저장소에 넣지 않음)

### 1) 공개 QR 사진 코퍼스 — zxing blackbox 180장 (Apache-2.0) · `tools/corpus_probe.py`

야외에서 찍은 사진 180장(기대 텍스트 179장). `python3 tools/corpus_probe.py --fetch` 로 받습니다.

| | 결과 |
|---|---|
| 격자 사각형 판독 | **138/180 (76.7%)** — bbox 30 · OpenCV 사각형 73 · zxing 사각형 35 |
| 기대 텍스트 일치 | 자체 디코더 **99/179 (55.3%)** · OpenCV 103/179 (57.5%) · zxing-cpp **165/179 (92.2%)** |
| 둘 다 읽은 사진에서 자체 vs zxing | **99/99 (100%)** 일치 |
| 자체 vs OpenCV | 58/67 (86.6%) 일치 — 다른 9장은 OpenCV 가 Shift-JIS 문자를 라틴-1 로 깨뜨린 것(`ÃÞ»Þ²ÝQR`), 자체·zxing·기대값은 일치 |
| 자체 디코더가 RS 정정 사용 | 51장 · 반전 사진 40장 · 중앙 78.9ms/장(18.1초) |
| 버전 분포 | 1–40 (v3 37 · v4 30 · v1 18 · v2 17 · v6 16 … v40 4) |
| 찾은 사진의 명암비 | 최소 1.0 · 중앙 **3.58** · 최대 21.0 — 절반 가까이가 4.5:1 미만 |
| 찾은 사진의 모듈 px | 최소 1.0 · 중앙 **4.34** · 최대 14.37 |

정직한 한계 하나: `qrcode-2/13.png`(버전 6 Q, 15 코드워드 정정)에서 자체 디코더가 한도를 꽉 채워
정정하다 `photograph` 를 `photography` 로 **다른 유효 코드워드로 잘못 고쳤습니다**(zxing·OpenCV 는 이 사진을 못 읽음).
그래서 qr-guard 는 "자체 판독 성공"만으로 통과시키지 않고 디코더가 서로 같은 내용을 읽는지(`decoders-disagree`)를 함께 봅니다.

### 2) 독립 인코더 대조 — Segno 1.6.6 (BSD-3-Clause, 참고용) · `tools/segno_crosscheck.py`

| | 결과 |
|---|---|
| 강제 마스크 행렬 비교 (버전 1–40 · L/M/Q/H, 40/40 버전 커버) | **226쌍: 셀 하나까지 일치 66 · Segno 패딩 특성 160 · 그 밖 불일치 0** |
| 패딩 특성 쌍 | Segno 는 비트 스트림+터미네이터가 바이트 경계에 맞으면 0x00 바이트를 하나 더 넣습니다(표준은 거기서 패딩 코드워드로 넘어감). 그 160쌍의 Segno 행렬을 이 패키지 디코더로 읽어 **160/160 내용 일치** |
| 자동 마스크 선택 (특성 없는 66쌍) | 마스크·행렬 모두 일치 **60 (90.9%)** · 마스크 선택만 다른 6쌍 — 둘 다 유효한 QR이고 **내용은 6/6 일치** |

표(`spec_tables.py`)의 BCH 형식 워드·버전 워드·블록 구조는 테스트에서 ISO/IEC 18004 표 값과 하나하나 대조합니다.

### 3) 자체 왕복 · 손상 여유 — `tools/roundtrip_probe.py`

| | 결과 |
|---|---|
| 무작위 131개(URL·글자·한글·숫자·WiFi·vCard, L/M/Q/H, 모듈 3–10px, 여백 0–6) | 격자 판독 **131/131** · 자체 원문 일치 **131/131** · zxing **131/131** · OpenCV 읽은 105개 **틀림 0** · 읽은 디코더끼리 같은 내용 131/131 |
| 정정 한도 t 코드워드 손상 (24회) | 복구 **24/24** · `corrected == t` **24/24** |
| 한도+1 코드워드 손상 (16회) | 다른 글로 잘못 고친 횟수 **0** (모두 Uncorrectable 로 거부) |

### 4) 예제 전/후 — `examples/`

| | before `poster-bad.png` | after `poster-good.png` |
|---|---|---|
| 점수·판정 | **0/100 · 보류** (막음 3 · 주의 4 · 참고 1) | **100/100 · 통과** (참고 1) |
| 격자 | 25×25 (v2) · 모듈 2.00px · 50×50px | 29×29 (v3) · 모듈 8.00px · 296×296px |
| 여백 | 0 모듈 (잘림) | 4 모듈 (사방) |
| 정정 | L | Q |
| 색 | 주황 모듈 RGB(255,140,0) · 남색 배경 RGB(18,24,48) · 반전 · 명암비 7.51:1 | 검정/흰색 · 명암비 21.0:1 |
| 카메라 시험 | 모듈 2px 라 열화 시험 생략 | clean 1–8px · 흐림 · JPEG40 · 12° 기울기 · 대비 45% **모두 성공** |
| 내용 | `https://example.com/pierrot/show` | **같은 내용** (7개 규칙 해결 · 남은 것 `payload-near-capacity` 참고 1) |

- 인쇄 계획(after, 폭 60mm): 모듈 1.62mm · 추정 스캔 거리 60cm · 손에 든 폰/벽면 게시 모두 가능.
- 내용 예제(`examples/payloads/`): `risky-url.txt` → http·shortener·tracking **주의** · `wifi.txt` → `exposure-wifi-password` **주의**(비밀번호는 출력에 없음) · `otpauth.txt` → `exposure-otp-secret` **보류 75** · `clean-url.txt` → 통과.

## 릴스

`reels-day33.mp4` (1080×1920 · 20.5초 · H.264 High + AAC 48kHz 스테레오 · -15 LUFS 안팎 · faststart · 앞뒤 무음 0) ·
커버 `reels-day33-poster.png` · 캡션 `instagram-caption.md` (학교명 해시태그 없음).
훅 "QR은 만드는 게 아니다 / 찍히는지 재는 거다" + 0→100 막대, 마지막 프레임이 첫 프레임과 이어지는 루프.

## 한계

- 정지된 한 장의 이미지만 봅니다. 카메라 시험은 결정적 열화(축소·흐림·JPEG40·기울기 12°·대비 45%)로
  흉내 낸 것이라 실제 인쇄·조명·카메라·손떨림을 보증하지 않습니다.
- 인쇄 크기·스캔 거리는 경험칙 추정값입니다(인쇄소 DPI·용지·잉크에 따라 달라짐).
- 로고·스티커로 일부러 가린 코드를 복구하지 않습니다(정정 한도 안이면 RS 가 고치지만 그 이상은 보류).
- 사진 한 장 속 **여러 개의 QR** 중 첫 번째만 볼 수 있습니다. 마이크로 QR·rMQR·한자는 일부만 읽습니다.
- URL 의 실제 목적지(리다이렉트·서버 내용)·도메인 평판·법적 문제는 판정하지 않습니다.
- 과도하게 손상된 코드는 RS 가 다른 유효 코드워드로 잘못 고칠 수 있습니다 — 디코더가 서로 같은 내용을 읽는지로 확인합니다.
- **읽지 못한 것은 통과가 아닙니다.**

## 라이선스

MIT. 원본 2개(qrzap MIT · barcode-scanner-mcp MIT)의 설계 아이디어만 사용했고 코드는 복사하지 않았습니다.
교차 확인에 쓴 Segno(BSD-3-Clause)·zxing(테스트 사진, Apache-2.0)은 저장소에 포함하지 않습니다.
