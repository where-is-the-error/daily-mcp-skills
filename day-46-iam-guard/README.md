# iam-guard — AWS IAM 정책 JSON 을 붙이기 전에 읽는 MCP

**정책이 JSON 으로 읽힌다고 붙여도 되는 게 아니다.** AWS IAM 정책 문서(신원·리소스·신뢰·SCP)를
읽어 **AWS 가 거부할 것인지 · 이대로 붙이면 의도보다 넓게 열리는지 · 권한을 스스로 올릴 수 있는지 ·
신뢰 정책이 혼동된 대리인(confused deputy)에 열려 있는지**를 재고, 뜻이 그대로인 것만 새 파일에
고쳐 다시 잽니다. 오프라인 · 읽기 전용 · AWS 호출 없음.

```
$ iam-guard check examples/before/policy.json
policy.json · 섞임 · 관리형 정책 (상한 6,144자) · 문장 10 (Allow 9 · Deny 0) · 액션 17 · 리소스 11 · 크기 1,483자
점수 0/100 · 판정 보류 (막음 13 · 주의 30 · 참고 5 · 확인 0)

■ [act-action-unknown] 그 서비스에 없는 액션 이름이다 — 's3:GetObjct' · 혹시 s3:GetObject, s3:GetObjectAcl, s3:PutObject? (line 14 · 문장 #2 · Action)
■ [act-sensitive-service-wildcard] 권한·비밀 서비스 전체를 Resource "*" 에 조건 없이 허용한다 — iam:* + Resource "*" + 조건 없음 → 227개 액션 중 권한 관리 83개 (line 20 · 문장 #3 · Action)
■ [risk-admin-star] Allow Action "*" + Resource "*" — 관리자와 같다 (line 8 · 문장 #1 · Action)
■ [risk-notaction-allow-star] Allow NotAction + Resource "*" — 몇 개만 빼고 전부 허용한다 — 뺀 액션: iam:deleteaccount (line 37 · 문장 #6 · NotAction)
■ [prin-star-unconditional] Allow + Principal "*" 에 조건이 없다 — 누구나 쓸 수 있다 (line 62 · 문장 #9 · Principal)
■ [cond-operator-unknown] 모르는 조건 연산자다 — 'Nope' — 모르는 조건 연산자 'Nope' (line 56 · 문장 #8 · Nope)
...
▲ [cond-key-aws-unknown] 모르는 aws: 전역 조건 키다 (오타면 조건이 아무것도 막지 않는다) — aws: 조건 키 'aws:SecureTransprot' 를 모른다 (line 45 · 문장 #7 · aws:SecureTransprot)
▲ [risk-passrole-unscoped] iam:PassRole 을 Resource "*" 에 조건 없이 허용한다 — 아무 역할이나 넘길 수 있다 (line 23 · 문장 #4 · Action)
· [act-action-case] 액션 이름 대소문자가 정본과 다르다 — s3:getobject → s3:GetObject (line 14 · 문장 #2 · Action)
```

```
$ iam-guard check examples/after/policy.json
policy.json · 신원 정책 · 관리형 정책 (상한 6,144자) · 문장 5 (Allow 4 · Deny 1) · 액션 5 · 리소스 6 · 크기 947자
점수 100/100 · 판정 통과 (막음 0 · 주의 0 · 참고 0 · 확인 0)
```

```
$ iam-guard fix examples/before/policy.json --out /tmp/fixed/policy.json
새 파일에 썼습니다 — /tmp/fixed/policy.json · 자동 적용 9건
점수 0 → 0 · 판정 보류 → 보류
막음 13 → 13 · 주의 30 → 26 · 참고 5 → 0 · 확인 0 → 0
해결 7종(지적 9건) · 새로 생김 0종(지적 0건) · 남음 32종
```

```
$ iam-guard explain iam:*
iam:* → 227개 액션
접근 수준: 권한 관리 83 · 읽기 45 · 목록 45 · 쓰기 81 · 태그 20
권한 관리 83개: iam:AddClientIDToOpenIDConnectProvider, iam:AddRoleToInstanceProfile, iam:AddUserToGroup, iam:AttachGroupPolicy, iam:AttachRolePolicy 외 78개
```

신뢰 정책 예제도 있습니다 — `examples/before/trust-policy.json` (0/100 · 막음 3 · 주의 7 · 참고 2) →
`examples/after/trust-policy.json` (100/100).

## 원본 2개 (실제 공개 저장소, 2027-01-01 확인)

| 원본 | 라이선스 | 별 · 최근 푸시 (확인 2027-01-01) | 가져온 설계 |
|---|---|---|---|
| [awslabs/iam-policy-autopilot](https://github.com/awslabs/iam-policy-autopilot) — MCP 서버 + CLI (Rust) | **Apache-2.0** | ★513 · 2026-12-31 | **최소권한 초안을 「결정적으로」 만들고, 결과는 사람이 검토한다.** `--explain` 이 액션 패턴(`s3:*` 등)이 **어떤 액션을 포함하는지**와 각 액션의 **IAM 접근 수준(List·Read·Write·Permissions management·Tagging)** 을 보여 준다. "서비스 힌트로 범위를 좁혀라", "생성·수정한 정책은 배포 전에 사람이 검토하라"는 태도. 이 도구는 그 태도를 **생성 대신 감사**로 옮겼다: 액션 표(서비스 477 · 액션 24,104)에 접근 수준을 넣어 와일드카드를 펼치고(`explain_action`·`expand_action`), 펼친 액션 중 **권한 관리** 액션이 몇 개인지 센다. |
| [sickn33/agentic-awesome-skills — `skills/security/aws-iam-best-practices/SKILL.md`](https://github.com/sickn33/agentic-awesome-skills/blob/main/skills/security/aws-iam-best-practices/SKILL.md) — Agent Skill (MIT) | **MIT** | ★56,169 · 2027-01-01 | **정책 검토의 경계와 판정 규율.** "읽기 전용 평가가 기본", "`AccessDenied`·API 오류·구현 안 한 검사는 **UNKNOWN** 이지 PASS 가 아니다", "정책 이름 트리아지 ≠ 실제 권한", "와일드카드(`*`) 피하기 · 최소권한", "역할 신뢰 정책(re-role trust)의 외부 계정·조건 확인", "MFA 조건이 실제로 걸리게 썼는지(Effect·연산자·적용 범위) 본다". 이 도구의 규칙 — 모르는 것은 **확인(hold)** 으로 남기고 통과로 바꾸지 않음 · 신뢰 정책 규칙(7종) · MFA 조건 검사 · 와일드카드·관리자 등가 위험 — 은 이 지침을 기계 판정으로 옮긴 것이다. |

두 원본의 **코드를 복사하지 않았습니다.** 위 두 태도(액션 접근 수준을 설명하는 최소권한 도구 ·
판정하지 못하는 것은 UNKNOWN 으로 남기는 정책 검토 지침)만 가져와, 어느 쪽도 하지 않던
**규칙 128종 + 뜻 보존 자동 수정 + MCP 27툴**을 새로 만들었습니다.
런타임 의존성은 `mcp` 하나이며, 네트워크를 쓰지 않고 AWS 를 호출하지 않습니다.

액션 표 `iam_guard/data/actions.tsv.gz`(134KB gz · 서비스 477 · 액션 24,104줄)는 공개 사실 표다:
AWS Service Authorization Reference 를 [iann0036/iam-dataset](https://github.com/iann0036/iam-dataset)(MIT, 커밋 `bcce966`, 2026-12-31)이 모은 `aws/iam_definition.json` 에서 **액션 이름과 접근 수준만** 뽑았다.
`IAM_GUARD_ACTION_DB` 로 다른 표를 쓸 수 있고, 표가 없으면 액션 이름을 판정하지 않고 **확인(hold)** 으로 남긴다.

## 무엇을 재는가 — 규칙 128종 (막음 52 · 주의 61 · 참고 14 · 확인 1)

점수는 `100 − 25×막음 − 8×주의`. **막음이나 확인(hold)이 하나라도 있으면 `보류`(exit 2)**,
주의만 있으면 `주의`(exit 1), 아니면 `통과`(exit 0)입니다.
**막음**은 "AWS 가 거부하거나, 이대로 붙이면 의도보다 넓게 열린다(공개·관리자·권한 상승)";
**주의**는 최소권한·품질 위험; **참고**는 스타일·정본 표기; **확인**은 오프라인으로 판정하지 못하는 것입니다.

| 영역 | 수 | 보는 것 | 예 |
|---|---|---|---|
| doc (19) | 19 | JSON 문서 | 문법·위치 · 중복 키(뒤 값이 이김) · BOM · Version(2008 은 정책 변수 불가) · 크기 상한(context 별 6,144/2,048/10,240/2,048/20,480/10,240자) · Principal 섞임 · Deny 만 있음 |
| stmt (22) | 22 | 문장 구조 | Effect(Allow/Deny) · Action↔NotAction · Resource↔NotResource · Principal↔NotPrincipal · 신원 정책의 Principal · 리소스 정책의 Principal 누락 · Sid 문자·중복 · 모르는 키 · 신뢰 정책의 Resource |
| act (15) | 15 | 액션 | `service:Action` 문법 · 모르는 서비스/액션(가까운 이름 제안 `s3:GetObjct → s3:GetObject`) · `*` · `svc:*` · **민감 서비스 전체 + Resource `*` + 조건 없음** · 부분 와일드카드 · 아무것도 안 맞는 와일드카드 · 중복 · **S3 객체 액션에 버킷 ARN / ListBucket 에 객체 ARN** |
| res (19) | 19 | 리소스·ARN | `*` Allow · ARN 파티션·서비스·리전·계정 · 전역 서비스에 리전 · 리전 서비스에 빈 리전 · **S3 버킷 ARN 모양(액세스 포인트는 별도)** · 정책 변수 `${aws:username}` 문법·아는 변수·2008 Version 에서는 글자 그대로 · 중복 |
| prin (15) | 15 | 주체 | **Allow + `Principal "*"` 조건 없음(공개)** · 조건부 공개 · Service 주체가 `.amazonaws.com` 이 아님 · 계정 12자리 · ARN 모양·와일드카드 금지 · Federated·CanonicalUser · NotPrincipal + Allow · 계정 root 위임 |
| trust (7) | 7 | 신뢰 정책 | sts:AssumeRole 계열이 아닌 액션 · `*`/`sts:*` · **서비스 주체 + AssumeRole 에 `aws:SourceAccount`·`aws:SourceArn` 없음(혼동된 대리인)** · **Federated 주체 조건 없음** · `:aud` 없음 · `:sub` 없음 · 조건 없는 계정 root 위임 |
| cond (20) | 20 | 조건 | 연산자 27종(+`ForAllValues:`·`ForAnyValue:`·`IfExists`) · 대소문자 · 키 접두사 · **모르는 `aws:` 전역 키(오타면 조건이 아무것도 막지 않는다)** · 값 타입 · Bool·Null·Date·IP·Numeric · `StringLike "*"` · IP `0.0.0.0/0` · `aws:SourceAccount` 12자리 · `aws:SourceArn` 전체 와일드카드 · MFA=false Allow |
| risk (11) | 11 | 위험 조합 | **Action `*` + Resource `*`(관리자)** · **NotAction + Resource `*`** · NotResource · **PassRole 에 Resource `*`·조건 없음** · **IAM 자기 권한 상승 액션 15종**(Attach/Put/CreatePolicyVersion/CreateAccessKey…) · **PassRole + 컴퓨트 생성**(Lambda·EC2·Glue·SageMaker·CodeBuild) · sts:AssumeRole `*` · 비밀·데이터 읽기 `*` · **와일드카드가 권한 관리 액션을 포함 + Resource `*`** · 조건 없는 Deny 와 Allow 겹침 |

**자동 수정 9종** — 사실을 지어내지 않고 기계적으로 정해지는 것만 새 파일에 씁니다:
BOM 제거 / `allow`→`Allow` / 액션 앞뒤 공백 / 서비스 접두사 소문자(`S3:`→`s3:`) /
액션 이름 정본 대소문자(`s3:getobject`→`s3:GetObject`, 첫 글자만 다른 `glue:getPartition` 은 AWS 정책에도 흔해 건드리지 않음) /
같은 문장의 중복 액션·리소스 제거 / 조건 연산자 대소문자(`stringequals`→`StringEquals`).
고친 뒤 **뜻 지문**(문장별 효과·펼친 액션 집합·리소스 집합·주체·조건)을 전후로 비교해 **같을 때만** 씁니다.
JSON 이 깨졌으면 고치지 않고, 원본은 건드리지 않으며, `--out` 이 이미 있으면 거부합니다.

## 실측 — 공개 AWS 관리형 정책 1,735개, 10,213문장 (2027-01-01, 원문은 저장소에 넣지 않음)

코퍼스: [iann0036/iam-dataset](https://github.com/iann0036/iam-dataset/tree/main/aws/managedpolicies) (MIT, 커밋 `bcce966`, 2026-12-31) 의 `aws/managedpolicies/*.json` 1,735개 —
AWS 관리형 정책 원문을 래퍼(`{"document": …, "privesc": bool, …}`)에 담은 것. 각 `document` 를 `context=managed` 로 채점.

| 항목 | 값 |
|---|---|
| 파일 / 문장 / 파싱 실패 | 1,735 / 10,213 (Allow 10,122 · Deny 91) / **0** |
| 판정 | **통과 17 · 주의 1,559 · 보류 159** |
| 점수 | 최소 0 · 중앙 **68** · 평균 56.9 · 최대 100 |
| 지적 | 막음 **451** · 주의 **16,777** · 참고 191 · 확인 0 (합 17,419) |
| 속도 | **3.49ms/파일** (전체 6.05초, 액션 표 포함) |

- **통과 17개**는 `AWSDenyAll` · `AWSCompromisedKeyQuarantineV3` 같은 Deny 가드레일, `S3UnlockBucketPolicy` · `AmazonDMSRedshiftS3Role` 처럼 좁게 쓴 정책들.
- **보류 159개**의 막음: 관리형 정책 6,144자 상한 초과 104 (AWS 관리형 정책은 고객 관리형 상한을 넘는다 — AWS 자체 정책이라 실제로는 허용) ·
  폐기돼 현재 서비스 인증 참조에 없는 서비스의 액션 46 (`evidently`·`deepracer`·`iotevents`·`codestar`·`deeplens`…) ·
  민감 서비스 전체 + Resource `*` 14 · 표에 없는 액션 10 · 관리자 `*`+`*` 2 · ARN 계정·리소스 2.
- **상위 지적**: `res-arn-account-wildcard` 7,387 · `res-star-allow` 4,712 · `act-partial-wildcard` 3,143 ·
  `act-service-wildcard` 597 · `act-service-unknown` 254 · `risk-sensitive-read-star` 242 ·
  `risk-permission-management-wildcard` 165 · `risk-privesc-passrole-chain` 142 · `cond-stringlike-any` 125 ·
  `act-action-case` 105 · `cond-value-empty-string` 105 · `doc-size-over-limit` 104 · `act-action-unknown` 60 ·
  `act-sensitive-service-wildcard` 26 · `doc-size-near-limit` 25 · `act-s3-object-vs-bucket` 24.
- AWS 관리형 정책에도 실제로 있습니다: `cond-key-aws-unknown` 8 (조건 키 오타 — `aws:ViaAWSService` 등을 조건 없는 액션에),
  `act-s3-object-vs-bucket` 24 (객체 액션에 버킷 ARN), `act-duplicate` 21, `res-arn-s3-shaped` 11.
- 1,735개 전부 예외 없이 파싱·채점(충돌 0).

## 독립 구현 대조 (`tools/crosscheck.py`, 2027-01-01)

| 대조 | 결과 |
|---|---|
| **policyuniverse 1.5.1.20231109** — 같은 1,735개 문서를 `Policy(document)` 로 각각 읽어 문장별 Effect·액션·리소스·주체·조건 비교 | 문서 1,735/1,735 파싱 · 문장 **10,213/10,213 일치 = 100%** · 문서 통째 일치 **1,735/1,735 = 100%** · 액션 값 78,632개 비교 100% |
| └ policyuniverse 의 `.resources` 는 **NotResource 문장에서 `{"*"}` 를 돌려준다** (16문장) — 그래서 리소스는 같은 문서의 `Statement` 사전(`Resource`·`NotResource`)과 비교했다. 차이를 그대로 적는다. | |
| **와일드카드 펼침** — 코퍼스의 와일드카드 패턴 1,360종을 두 도구가 각각 펼쳐 집합 비교 | 완전 동일 **576/1,360 = 42.4%** · **우리가 그쪽을 모두 덮음 1,130/1,360 = 83.1%** · 우리만 있는 액션 9,318(2023→2027 새 액션) · 그쪽만 있는 액션 608(그 사이 사라진 액션, 예 `account:GetChallengeQuestions`) — 차이는 스냅샷 날짜 차다 |
| **액션 우주** — 우리 표(2027-01-01) vs policyuniverse `data.json` vs parliament `iam_definition.json` | 액션 24,103(소문자 기준 고유) / 15,319 / 18,397 · 서비스 477 / 366 / 421 |
| └ 코퍼스에 실제로 나온 명시 액션 13,144개를 셋이 아는가 | 우리 **12,976 (98.7%)** · policyuniverse 8,822 (67.1%) · parliament 10,472 (79.7%) · 셋 다 앎 8,739 · 우리만 앎 2,585 · **우리가 모르는데 다른 도구는 앎 100** (폐기 서비스 `cloudhsm`·`codestar`·`cloud9` 등 — 우리 표가 최신 AWS 참조라 빠져 있다) · 셋 다 모름 68 (AWS 관리형 정책 속 옛 액션 `budgets:CreateBudget` 등) |
| **parliament 1.6.4** — 문서 1,733/1,735 검사(2개는 이 린터가 처리 못 함) · 지적 13,946 | **`RESOURCE_STAR`: 그쪽 1,130문서 ⊆ 우리 1,569문서 (그쪽만 0 · 둘 다 1,130 · 우리만 439)** · `UNKNOWN_PREFIX`: 둘 다 9개 서비스 · 우리만 20(폐기) · **그쪽만 62**(2023년 이후 새 서비스 — 그쪽 표가 낡아 새 서비스를 모른다고 한다) |
| **iam-dataset 메타 플래그** (같은 파일에 든 독립 계산값) | `privesc`: 둘 다 109 · 데이터셋만 354 · **우리만 0 (거짓 양성 0)** · 둘 다 아님 1,272 — 우리는 Resource `*`·명시 조합만 보므로 재현율이 낮다(109/463 = 23.5%) · `unknown_actions`: 둘 다 51 · 우리만 1 · 둘 다 아님 1,683 · `malformed`: 데이터셋 0 · 우리 파싱 오류 0 · `credentials_exposure`: 둘 다 54 · 우리만 92 · 데이터셋만 122 (정의가 달라 참고용) |

## 한계

- **AWS 를 부르지 않는다.** `simulate-principal-policy` 같은 실제 평가가 아니므로 다른 정책·SCP·권한 경계·리소스 정책과 합친 **유효 권한은 계산하지 않는다**. 이 정책 하나만 읽는다.
- **액션 표는 2027-01-01 스냅샷**이다. 아주 새 액션은 `모르는 액션`(막음), 폐기된 서비스 액션은 `모르는 서비스`(막음)로 나온다 — 표를 갱신하거나 `IAM_GUARD_ACTION_DB` 로 바꿔야 한다.
- **자원 소유·계정을 모른다.** ARN 계정이 내 계정인지, 주체 계정이 신뢰하는 곳인지 오프라인으로 확인하지 못한다(그래서 ARN 계정 와일드카드는 주의, 외부 계정 신뢰는 참고로만 적는다).
- **조건 키 사전은 `aws:` 전역 키만** 안다. 서비스 고유 조건 키(`s3:prefix`, `kms:ViaService` …)는 접두사 문법만 보고 존재 여부는 판정하지 않는다. 정책 변수도 서비스 고유 변수(`${sagemaker:DomainId}`)는 참고로만 적는다.
- **관리형 정책 6,144자 상한은 고객 관리형 기준**이다. AWS 관리형 정책은 이 상한을 넘는다(실측 104개).
- **권한 상승 재현율** — `risk-privesc-*` 는 Resource `*` 와 명시 조합만 본다. 데이터셋 `privesc` 플래그 463개 중 109개만 잡는다(거짓 양성 0).
- **자동 수정은 표기만** 바꾼다. 빠진 Resource·모르는 액션·공개 주체 같은 것은 지어내지 않고 사람 몫으로 남긴다.

## 쓰는 법

```bash
pip install -e ".[dev]"            # mcp · pytest · policyuniverse · parliament
iam-guard check examples/before/policy.json          # 점수·판정·지적
iam-guard check examples/before/policy.json --json   # JSON
iam-guard gate examples/after/policy.json            # 통과/주의/보류 판정만 (exit 0/1/2)
iam-guard report examples/before/policy.json         # 문장·와일드카드·리소스·주체·조건
iam-guard fix examples/before/policy.json --out /tmp/fixed.json
iam-guard explain 's3:Get*'                         # 펼친 개수·접근 수준·권한 관리 액션
iam-guard actions examples/before/policy.json        # 액션 하나씩 설명
iam-guard trust examples/before/trust-policy.json --context trust
iam-guard size examples/after/policy.json --context role-inline
iam-guard diff examples/before/policy.json examples/after/policy.json
iam-guard rules --area risk
iam-guard overview
python -m iam_guard.server                           # MCP (stdio) — 툴 27개
python -m pytest                                     # 255 passed
python3 tools/corpus_probe.py --corpus <managedpolicies> --out work/corpus-report.json
python3 tools/crosscheck.py --corpus <managedpolicies> --out work/crosscheck.json
```

MCP 툴 27개: `reset` · `load_policy` · `load_text` · `stats` · `statements_report` · `actions_report` ·
`wildcards_report` · `resources_report` · `principals_report` · `conditions_report` · `trust_report` ·
`size_report` · `audit` · `release_gate` · `findings` · `area_report` · `audit_file` · `explain_action` ·
`check_actions` · `expand_action` · `plan_fixes` · `write_fixed` · `compare_audits` · `diff_policies` ·
`rule_catalog` · `explain_rule` · `overview`.
`IAM_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않는다.

## 파일 구조

```
iam_guard/  rule_defs.py(규칙 128) · jsonpos.py(위치·중복 키 JSON 파서) · actions.py(액션 표·펼침) ·
            arn.py · conditions.py · policy.py(문서 모델·종류 추정) · lint.py · fix.py · audit.py ·
            diff.py · report.py · server.py(MCP 27툴) · cli.py · data/actions.tsv.gz
examples/   before/policy.json → after/policy.json · before/trust-policy.json → after/trust-policy.json
tests/      255개 — 규칙 128종 배터리 · lexer/JSON · 액션·ARN·조건 · 린트 · 수정 · 채점 · diff ·
            CLI · in-memory·stdio MCP · 실측·대조 도구
tools/      corpus_probe.py · crosscheck.py
work/       corpus-report.json · crosscheck.json
reels/      build_reels.py · build_audio.py · verify.py · 프레임
```
