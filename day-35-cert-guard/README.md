# cert-guard — TLS 인증서 체인을 붙이기 전에, 브라우저가 정말 받아들이는지 재는 MCP

> **Day 35** · [GitHub30/ssl-mcp-server](https://github.com/GitHub30/ssl-mcp-server) × [sickn33/agentic-awesome-skills `ssl-tls-management`](https://github.com/sickn33/agentic-awesome-skills/tree/main/skills/ssl-tls-management)

만료일이 남았다고 브라우저가 받아 주는 것은 아닙니다. 번들 첫 블록이 리프가 아니거나, 루트나 개인키가
같이 들어 있거나, SAN 이 호스트를 덮지 않거나, 유효기간이 398일을 넘으면 클라이언트는 체인을 거부합니다.
cert-guard 는 인증서 번들(.pem) 하나를 열어 PEM·구조·유효기간·체인·신뢰 경로·호스트 이름·키·확장·정책을
재고 **점수·판정(통과/주의/보류)** 을 냅니다. ASN.1 DER·X.509·확장 파서와 RSA(PKCS#1·PSS)·ECDSA 서명
검증을 직접 구현했고(런타임 의존성 `mcp` 뿐), 고칠 수 있는 것은 **보낼 체인만 새 파일에** 다시 씁니다.

```
bundle-bad.pem · 4,316B · 인증서 4개 (중간 1 · 리프 1 · 루트 1 · 중복 1) · 호스트 shop.example.test · 2026-12-21T00:00:00Z
점수 34/100 · 판정 보류 (막음 2 · 주의 2 · 참고 1)

■ [private-key-in-bundle] 개인키가 번들에 들어 있다
■ [chain-leaf-not-first] 첫 인증서가 리프(서버)가 아니다
▲ [pem-duplicate-cert] 같은 인증서가 두 번 들어 있다
▲ [pem-trailing-garbage] 블록 뒤에 인증서가 아닌 글자가 남았다
· [chain-root-in-bundle] 루트(자체 서명) 인증서를 번들에 포함했다
  → cert-guard fix examples/before/bundle-bad.pem --out examples/after/bundle-good.pem \
        --hostname shop.example.test --trust examples/pki/test-root.pem --at 2026-12-21T00:00:00Z
점수 34 → 100 · 판정 보류 → 통과 · 해결 5개 · 체인 지문 보존: O · 남은 규칙 0개
```

## 원본 2개 (실제 공개 저장소)

| 원본 | 라이선스 | ★ | 최근 푸시 | 가져온 설계 |
|---|---|---|---|---|
| [GitHub30/ssl-mcp-server](https://github.com/GitHub30/ssl-mcp-server) | MIT | 3 | 2025-11-27 | **원격 체인을 받아 그대로 해석한다** — TLS 핸드셰이크에서 체인을 받아 리프·발급자·유효기간·SAN·서명 알고리즘으로 풀고, PEM 문자열을 따로 떼어 해석하는 자리를 나눈다. 이 도구는 그 자리를 '서버에서 받기'에서 **'붙이기 전 번들·저장소와 맞대 보기'** 로 옮기고, 파싱에 그치지 않고 RFC 5280·CA/B Forum 규칙으로 판정한다. 읽기 전용·네트워크 없음 |
| [sickn33/agentic-awesome-skills `ssl-tls-management`](https://github.com/sickn33/agentic-awesome-skills/tree/main/skills/ssl-tls-management) | MIT (리포) | 52,146 | 2026-12-19 | **갱신·교체 전에 신뢰 사슬을 먼저 확인한다** — "읽기 전용 먼저, 활성 조치는 그다음" 태도, 30일 전 갱신 창·체인 검증(`openssl verify`)·SAN/와일드카드·EKU serverAuth·실효성 있는 TLS 설정을 목록으로 둔다. 이 도구는 그 목록을 **판정 규칙 120종**으로 옮겼다 (상류: [BagelHole/DevOps-Security-Agent-Skills](https://github.com/BagelHole/DevOps-Security-Agent-Skills), MIT, ★1,269) |

두 원본의 **코드는 한 줄도 복사하지 않았습니다**(License 표기만 남김). 아이디어만 조합해 ASN.1 DER 리더,
X.509 파서, 확장 해석기, RSA/ECDSA 서명 검증, 체인 빌더, 호스트 이름 맞춤을 직접 구현했습니다.
런타임 의존성은 `mcp` 뿐이고, 대조에 쓴 `cryptography`·`certifi`·`openssl` 은 `crosscheck` 선택 의존성/외부 도구입니다.

## 무엇을 재는가 — 규칙 120종 (막음 44 · 주의 44 · 참고 32)

| 영역 | 규칙 수 | 예 |
|---|---:|---|
| PEM·번들 `pem` | 18 | `private-key-in-bundle`(개인키 동봉) · `pem-invalid-base64` · `pem-trailing-garbage` · `pem-duplicate-cert` · `pem-too-many-certs` · `pem-size-over-16k` |
| 구조 `parse` | 11 | `cert-version-v1` · `cert-serial-negative` · `cert-serial-over-20` · `cert-sig-alg-mismatch` · `cert-ext-duplicate` · `cert-structure-broken` |
| 유효기간 `time` | 11 | `time-expired` · `time-expiry-within-7d` / `-30d` · `time-lifetime-over-398` · `time-lifetime-over-825` · `time-notafter-midnight-z` |
| 체인 `chain` | 17 | `chain-leaf-not-first` · `chain-root-in-bundle` · `chain-missing-intermediate` · `chain-signature-invalid` · `chain-aki-ski-mismatch` · `chain-ca-false-on-intermediate` · `chain-pathlen-exceeded` · `chain-loop` |
| 신뢰 경로 `trust` | 8 | `trust-unchecked` · `trust-untrusted-root` · `trust-leaf-is-root` · `trust-anchor-not-self-signed` · `trust-name-constraints-permitted` / `-excluded` |
| 호스트 이름 `host` | 14 | `host-san-missing` · `host-mismatch` · `host-cn-fallback` · `host-wildcard-match` · `host-wildcard-partial` · `host-wildcard-broad` · `host-san-count-over-100` |
| 키·서명 `key` | 15 | `key-rsa-too-small`(2048 미만) · `key-rsa-small-exponent` · `key-ec-weak-curve` · `key-ec-off-curve` · `key-sig-sha1` · `key-sig-md5` · `key-sig-uncheckable-alg` |
| 확장 `ext` | 20 | `ext-leaf-is-ca` · `ext-eku-no-serverauth` · `ext-eku-any` · `ext-leaf-no-digsig` · `ext-unknown-critical` · `ext-aia-http` · `ext-ct-sct-missing` |
| 정책 `policy` | 6 | `policy-dv-cert` · `policy-ev-policy` · `policy-san-critical` · `policy-must-staple` · `policy-no-policies` |

점수 100 에서 **막음 −25 · 주의 −8 · 참고 0**, 막음이 하나라도 있으면 **보류**, 주의만 있으면 **주의**, 아니면 **통과**.
모르는 확장(critical)·읽지 못한 인증서·해석 못 한 값은 통과로 바꾸지 않습니다.

## 체인 만들기 — 이름·AKI/SKI·서명을 직접 확인한다

- **리프 찾기**: `CA:false` 이고 자체 서명이 아닌 인증서. 없으면 `chain-no-leaf`, CA:false 가 여럿이면 `chain-multiple-leaves`.
- **서명 검증**: 발급자 공개키로 자식의 `tbsCertificate` 서명을 확인합니다.
  RSA PKCS#1 v1.5(SHA-1/224/256/384/512, MD5) · RSA-PSS(MGF1·salt) · ECDSA(P-256/384/521, secp256k1).
  Ed25519·Ed448·DSA 는 **검증하지 않는다고 표시**(`chain-signature-uncheckable`)합니다.
- **신뢰 저장소**: certifi·system·파일의 루트와 (지문 또는 이름+공개키가 같은) 루트에서 경로를 멈춥니다.
  교차 서명된 루트(예: GTS Root R1 ← GlobalSign)가 번들에 와도 저장소의 같은 루트에서 멈춥니다.
- **제약**: 중간 CA 의 `BasicConstraints CA:true`, `pathLenConstraint`, `KeyUsage keyCertSign`, EKU 제한,
  NameConstraints(permitted/excluded)를 호스트 이름과 맞춰 봅니다.
- **호스트 이름**: RFC 6125 — 와일드카드는 맨 앞 라벨 하나만(`*.example.com`), `f*.`, `*.*.` `*.com` 은 거부,
  SAN 이 있으면 CN 은 무시, 유니코드는 punycode 로 정규화.

## 고치기 — 기계적으로 고칠 수 있는 것만, 새 파일에만

`fix` 는 **보낼 체인**(리프 → 중간 CA 순서, 루트·중복·여분·개인키 블록·블록 밖 글자 제거)을 새 파일에 씁니다.
원본 덮어쓰기·이미 있는 파일 거부, 자체 서명 리프·리프 없는 번들은 거부. 쓴 파일을 곧바로 다시 재서
전/후 점수·해결·남은 규칙을 보고하고, **체인 지문 보존**(인증서 값은 그대로)을 적습니다.

## MCP 툴 20개

`open_bundle` · `open_bundle_text` · `set_context` · `bundle_report` · `audit_bundle` · `pem_report` ·
`chain_report` · `trust_report` · `hostname_report` · `expiry_report` · `key_report` · `extensions_report` ·
`cert_detail` · `fix_plan` · `write_fixed_bundle` · `compare_bundles` · `scan_folder` · `rule_catalog` ·
`explain_rule` · `overview`

```json
{"mcpServers": {"cert-guard": {
  "command": "python", "args": ["-m", "cert_guard.server"],
  "env": {"CERT_GUARD_DIR": "/path/to/certs"}}}}
```

`CERT_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않습니다.

## 설치 · 실행

```bash
cd day-35-cert-guard
pip install -e ".[crosscheck,dev]"        # crosscheck: cryptography · certifi (대조·예제 생성용)

cert-guard check examples/before/bundle-bad.pem --hostname shop.example.test \
    --trust examples/pki/test-root.pem --at 2026-12-21T00:00:00Z          # 34/100 · 보류
cert-guard fix examples/before/bundle-bad.pem --out /tmp/good.pem \
    --hostname shop.example.test --trust examples/pki/test-root.pem --at 2026-12-21T00:00:00Z
cert-guard check examples/after/bundle-good.pem --hostname shop.example.test \
    --trust examples/pki/test-root.pem --at 2026-12-21T00:00:00Z          # 100/100 · 통과
cert-guard host examples/cases/wildcard.pem --hostname a.example.test --at 2026-12-21T00:00:00Z
cert-guard chain examples/before/bundle-bad.pem --trust certifi
cert-guard expiry examples/cases/expired.pem --at 2026-12-21T00:00:00Z
cert-guard compare examples/before/bundle-bad.pem examples/after/bundle-good.pem --hostname shop.example.test
cert-guard scan ./certs --trust certifi --json
cert-guard rules --group host
cert-guard explain chain-leaf-not-first
```

JSON 출력: `cert-guard check FILE --json` 등. 파이썬 API: `cert_guard.audit_file(path, hostname=, at_time=,
roots=, roots_label=)`, `cert_guard.load_trust_store("certifi")`, `cert_guard.fix.write_fixed_bundle(audit, out, ...)`.

## 구조

```
cert_guard/
  der.py          ASN.1 DER 리더 — TLV·OID·정수·비트열·문자열·UTCTime/GeneralizedTime
  pem.py          PEM 울타리 — CERTIFICATE/privacy 블록·base64·CRLF/BOM·블록 밖 글자·DER 입력
  extensions.py   SAN·BasicConstraints·KeyUsage·EKU·AKI/SKI·AIA·CRLDP·NameConstraints·정책·TLSFeature·SCT
  x509.py         X.509 인증서 파서 — 이름·유효기간·SPKI(RSA/EC/Ed25519/DSA)·지문
  crypto.py       RSA PKCS#1/PSS · ECDSA P-256/384/521/secp256k1 서명 검증, 곡선 점, 호스트 이름 맞춤
  chain.py        체인 빌드 — 역할·순서·링크·서명·제약·순환, 신뢰 저장소 로더
  rules.py        규칙 120종(그룹 9 · 심각도 · 괜찮은 조건 · 할 일)
  audit.py        측정 → 규칙 → 점수·판정·증거
  fix.py          보낼 체인 재작성·지문 보존·전/후 비교
  report.py       글·JSON 보고서(모든 보고서 끝에 한계)
  cli.py          check·fix·host·chain·expiry·compare·scan·rules·explain
  server.py       MCP 툴 20개
examples/         before(34/100) · after(100/100) · cases(expired·wrong-host·self-signed·incomplete-chain·wildcard·rsa2048) · pki/test-root
tools/            make_examples.py · corpus_probe.py · crosscheck.py (공개 코퍼스 — 저장소에 안 넣음)
reels/            build_reels.py · build_audio.py · verify.py (릴스·커버·Safe Zone 검증)
```

## 테스트

```
pytest  →  271 passed (5.3초):
  rule_battery 122 · server 16 · audit 14 · chain 14 · crypto 14 · pem 14 · extensions 13 · x509 13 ·
  der 12 · examples 11 · cli 9 · report 9 · fix 6 · rules 4
  (server 는 in-memory + stdio 서브프로세스 MCP 둘 다)
```

- **규칙 배터리**: 120종 각각에 대해 그 규칙이 실제로 걸리는 입력 하나(120 파라미터 테스트) + 깨끗한 번들은 걸리는 것 0.
- **examples**: `before` 34/100 보류 → `fix` → `after` 와 **바이트까지 같은** 파일이 만들어지고 100/100 통과.
- 테스트의 인증서는 `cryptography` 로 만들되, 라이브러리가 거부하는 모양(버전·serial·중복 확장·이상한 SAN·서명 불일치)은 DER 를 직접 조립합니다.

## 실측 (2026-12-21, `work/` 는 저장소에 넣지 않음)

### 1) 실제 인터넷 TLS 체인 — `tools/corpus_probe.py`

국내외 사이트 60곳 + 일부러 어긋난 badssl 8곳(연결되는 것) = **69곳 시도 · 68곳 연결**(dcinside.com 은 TLS alert)
**201개 인증서 · 388,914B** · 호스트당 중앙 **73ms** · certifi 루트 118개 기준.

| | 결과 |
|---|---|
| **실사이트 60곳** | **통과 54 · 주의 6 · 보류 0 · 신뢰 60/60** · 점수 중앙 100 |
| 주의 6곳 | `time-expiry-within-30d` 5 (coupang·nate·chosun·instagram·facebook — 실제 만료 임박) · `host-san-count-over-100` 1 (microsoft.com) |
| **badssl 8곳** | 일부러 틀린 **6곳 보류** (expired 42 · wrong.host 75 · self-signed 9 · sha1-intermediate 0 · 1000-sans 0 · rsa1024 0) · 정상 2곳(sha256·ecc256) 통과 |
| 잡은 것 | `time-expired` 4 · `host-mismatch` 2 · `chain-self-signed-leaf` 1 · `key-sig-sha1-ca` 1 · `host-san-count-over-100` 2 · `pem-size-over-16k` 1(1000-sans 40KB) · `trust-untrusted-root` 1 |
| 분포 | 체인 길이 3: 46 · 4: 9 · 2: 11 · 1: 2 · 리프 키 EC 27 · RSA 41 · 서명 ECDSA-SHA384 13 · SHA256-RSA 45 · ECDSA-SHA256 9 · SHA384-RSA 1 · 남은 날 중앙 68.0일 |
| 자주 걸린 참고 | `ext-aia-http` 66(실제 인증서 대부분 CRL/OCSP 주소가 http) · `key-rsa-2048` 46 · `policy-dv-cert` 41 · `time-leaf-lifetime-le90` 22 · `chain-root-in-bundle` 15(루트까지 보내는 사이트) |

### 2) 독립 구현 대조 — `tools/crosscheck.py`

| 기준 | 결과 |
|---|---|
| `cryptography` 50 — certifi 루트 **118개** 필드(주체·발급자·serial·버전·유효기간·서명 OID·키·SAN·SKI·AKI·EKU·KU·BC) | **1,888/1,888 일치 · 불일치 0** |
| 루트 자체 서명 검증 (우리 vs `cryptography`) | **118/118 모두 일치**(양쪽 다 true, 미지원 0) |
| 실시간 체인 **65곳 · 194 인증서** 필드 대조 | **3,298/3,298 일치 · 불일치 0** |
| 체인 링크 서명 검증 (우리 vs `cryptography`) | **141/141 일치 · 불일치 0** |
| 신뢰·호스트 종합 판정 (우리 vs `cryptography.x509.verification` 웹PKI 검증기) | **65/65 일치** |
| `openssl verify -CAfile certifi -verify_hostname` | **65/65 일치** |
| 일부러 틀린 호스트 이름(`wrong-<host>`) 거부 | **65/65 일치** |

### 3) 예제 전/후 — `examples/`

| | before `bundle-bad.pem` | after `bundle-good.pem` |
|---|---|---|
| 점수·판정 | **34/100 · 보류** (막음 2 · 주의 2 · 참고 1) | **100/100 · 통과** (0 · 0 · 0) |
| 번들 | 중간 CA 먼저 · 리프 #2 · 루트 동봉 · 중간 CA 중복 · PRIVATE KEY 블록 · 뒤 글자 94B | 리프 → 중간 CA 2개, 2,221B |
| 해결 | — | `private-key-in-bundle` · `chain-leaf-not-first` · `pem-duplicate-cert` · `pem-trailing-garbage` · `chain-root-in-bundle` (5개) |
| 보존 | — | 체인 지문 O · 인증서 값 그대로 · 다시 읽어 100/100 |

- `examples/cases/expired.pem` → 75/100 보류 (`time-expired`), `wrong-host.pem` → 75 보류 (`host-mismatch`),
  `self-signed.pem` → 50 보류 (`chain-self-signed-leaf`·`trust-untrusted-root`),
  `incomplete-chain.pem` → 75 보류 (`chain-missing-intermediate`),
  `wildcard.pem`(호스트 `a.example.test`) → 100 통과 + `host-wildcard-match`(참고),
  `rsa2048.pem` → 100 통과 + `key-rsa-2048`(참고).

## 릴스

`reels-day35.mp4` (1080×1920 · 20.5초 · H.264 High + AAC 48kHz 스테레오 · 1.44MB · **-15.2 LUFS · -4.7 dBTP** ·
faststart · 앞뒤 무음 0 · Safe Zone 13프레임 밝은 픽셀 0 · loop_gap 0.09) · 커버 `reels-day35-poster.png` ·
캡션 `instagram-caption.md` (학교명 해시태그 없음).
훅 `"만료일만 보면 된다"? / 브라우저는 사슬을 본다` + 판정 0→100, 마지막 프레임이 첫 프레임과 이어지는 루프.

## 한계

- 인증서 파일 안의 값만 봅니다. 브라우저·클라이언트가 실제로 받아들이는지는 기기·버전·루트 저장소·정책에 따라 달라집니다.
- 폐기(OCSP/CRL) 상태는 확인하지 않고 주소 유무만 봅니다. 서버의 TLS 설정·키 교환·HSTS 도 보지 않습니다.
- 신뢰는 지정한 루트 저장소만으로 판정합니다. 와일드카드의 공개 접미사(PSL) 규칙은 '두 라벨 이상' 만 확인하는 근사입니다.
- **Ed25519·Ed448·DSA 서명은 검증하지 않습니다**(`chain-signature-uncheckable`·`key-ed25519` 로 표시). 외부 타임스탬프·SCT 서명 검증도 하지 않습니다.
- NameConstraints 는 DNS 이름만 비교합니다. 교차 서명·정책 매핑(PolicyMappings)은 경로 선택에 반영하지 않습니다.
- **읽지 못한 것은 통과가 아닙니다.**

## 라이선스

MIT. 원본 2개(ssl-mcp-server MIT · ssl-tls-management MIT)의 설계 아이디어만 사용했고 코드는 복사하지 않았습니다.
교차 확인에 쓴 cryptography(Apache-2.0/BSD-3-Clause)·certifi(MPL-2.0)·openssl(Apache-2.0)과 코퍼스는 저장소에 포함하지 않습니다.
