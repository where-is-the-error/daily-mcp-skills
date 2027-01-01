# 예제 — before → after

정책 두 쌍입니다. `before` 는 일부러 망가뜨린 정책이고, `after` 는 같은 일을 처음부터 바르게 쓴 정책입니다.

| 파일 | 종류 | 문장 | 크기 | 점수 · 판정 | 막음 | 주의 | 참고 | 지적 |
|---|---|---|---|---|---|---|---|---|
| `before/policy.json` | 섞임(신원+Principal) | 10 | 1,483자 | **0/100 · 보류** | 13 | 30 | 5 | 48건 |
| `after/policy.json` | 신원 | 5 | 947자 | **100/100 · 통과** | 0 | 0 | 0 | 0 |
| `before/trust-policy.json` (`--context trust`) | 신뢰 | 8 | 1,179자 | **0/100 · 보류** | 3 | 7 | 2 | 12건 |
| `after/trust-policy.json` (`--context trust`) | 신뢰 | 3 | 830자 | **100/100 · 통과** | 0 | 0 | 0 | 0 |

```bash
cd day-46-iam-guard
python -m iam_guard.cli check examples/before/policy.json --areas     # exit 2
python -m iam_guard.cli check examples/after/policy.json               # exit 0
python -m iam_guard.cli check examples/before/trust-policy.json --context trust
python -m iam_guard.cli check examples/after/trust-policy.json  --context trust
python -m iam_guard.cli fix examples/before/policy.json --out /tmp/iam-fixed.json
#   → 새 파일 · 자동 적용 9건 · 해결 7종(지적 9건) · 새로 생김 0종
#   → 막음 13 → 13 · 주의 30 → 26 · 참고 5 → 0
python -m iam_guard.cli diff examples/before/policy.json examples/after/policy.json
```

## before/policy.json 에 심어 둔 것

- **문서**: Version `2008-10-17`(정책 변수 불가) · Id `app-policy v1!`(허용 밖 문자)
- **관리자**: `Action "*"` + `Resource "*"` (risk-admin-star) · `iam:*` + `Resource "*"`(민감 서비스 전체 · 권한 관리 83개)
- **NotAction**: `NotAction ["iam:DeleteAccount"]` + `Resource "*"` — 하나만 빼고 전부(그 액션은 표에도 없다)
- **PassRole**: `iam:PassRole` + `lambda:CreateFunction` + `lambda:InvokeFunction` 을 `Resource "*"` 에
- **오타·표기**: `s3:GetObjct`(모르는 액션, 혹시 `s3:GetObject`?) · `s4:ListBuckets`(모르는 서비스) ·
  `s3:getobject`(대소문자) · ` s3:GetObject `·앞뒤 공백 · 중복 액션·리소스 · `Effect "allow"`(소문자) ·
  같은 Sid 두 번 · 모르는 키 `Ssid` · `Effect "Permit"`
- **리소스**: `Resource` 없는 문장 · `arn:aws:secretsmanager::12345:secret:app`(리전 없음·계정 5자리) ·
  정책 변수 `${aws:user nam}`(모르는 변수) · S3 객체 액션에 버킷 ARN · ListBucket 에 객체 ARN
- **주체**: 신원 정책에 `Principal "*"` → 문서가 섞임(doc-mixed-principal) + 조건 없는 공개
- **조건**: 연산자 `Nope`(모름) · `stringequals`(대소문자) · `aws:SecureTransprot`(오타) ·
  `Bool … "yes"` · `MultiFactorAuthPresent=false` Allow · `IpAddress 0.0.0.0/0` · `StringLike aws:SourceArn "*"`

## before/trust-policy.json 에 심어 둔 것

- `Principal "*"` + `sts:AssumeRole` 조건 없음 (prin-star-unconditional)
- Service `lambda.amazonaws.com` + AssumeRole 에 `aws:SourceAccount`·`aws:SourceArn` 없음 (혼동된 대리인) · `Resource "*"` 를 신뢰 정책에 씀
- Federated OIDC + 조건 없음 (trust-federated-no-condition) · Federated 인데 `:aud` 조건 없음
- 계정 `:root` 위임에 조건 없음 · `12345`(5자리 계정) · Federated `not-a-domain` · 신뢰 정책에 `s3:GetObject`

## after 가 100/100 인 이유

- `after/policy.json`: S3 객체 `app/*` 읽기 + `s3:prefix app/*` 조건의 ListBucket · 비밀은 특정 시크릿 ARN ·
  KMS Decrypt 는 특정 키 + `kms:ViaService` 조건 · `aws:SecureTransport=false` Deny(조건 있는 Deny 라
  Allow 와 겹쳐도 지적하지 않는다) — 와일드카드·`*` 리소스·조건 없는 공개 없음
- `after/trust-policy.json`: 특정 역할 ARN 만 AssumeRole · GitHub OIDC 는 `:aud` 와 `:sub` 를 둘 다 고정 ·
  Lambda 서비스는 `aws:SourceAccount` + `aws:SourceArn` 으로 출처를 고정
