# Day 46 인스타그램 캡션 — iam-guard

- 영상: `reels-day46.mp4` (1080×1920 · 20.5초 · H.264 High + AAC 48kHz 스테레오 · -15.2 LUFS · 피크 -1.0 dBTP 이하 · faststart)
- 커버: `reels-day46-poster.png`
- 해시태그·본문에 학교명 없음

## 복사용 본문

```text
정책이 JSON 으로 읽힌다고, 붙여도 되는 게 아니다 🔥

AWS IAM 정책은 문장 목록이 아니라 "이대로 붙이면 누가 무엇을 할 수 있는가"입니다.

Action "*"  +  Resource "*"
→ 관리자와 같다 (risk-admin-star · 막음)

iam:*  +  Resource "*"  (조건 없음)
→ 227개 액션 · 그중 권한 관리 83개 (act-sensitive-service-wildcard · 막음)

NotAction ["iam:DeleteUser"]  +  Resource "*"
→ 하나만 빼고 전부 허용 (risk-notaction-allow-star · 막음)

s3:GetObjct
→ 그 서비스에 없는 액션 · 혹시 s3:GetObject? (act-action-unknown · 막음)

Bool { aws:SecureTransprot: "true" }   ← 키 오타
→ 조건이 아무것도 막지 않는다 (cond-key-aws-unknown · 주의)

Day 46 · iam-guard — AWS IAM 정책 JSON 을 붙이기 전에 읽는 MCP
(읽기 전용 · 오프라인 · AWS 호출 없음 · 런타임 의존성 mcp 뿐)

무엇을 보나 — 규칙 128종 (8영역 · 막음 52 · 주의 61 · 참고 14 · 확인 1)
· doc 19 — JSON 문법·위치·중복 키(뒤 값이 이김) · Version(2008 은 정책 변수 불가) · 크기 상한(관리형 6,144자 등) · Principal 섞임
· stmt 22 — Effect·Action↔NotAction·Resource↔NotResource·Principal↔NotPrincipal · 신원 정책의 Principal · Sid 중복
· act 15 — service:Action 문법 · 모르는 서비스/액션(가까운 이름 제안) · * · svc:* · 민감 서비스 전체+* · 부분 와일드카드 · S3 객체↔버킷 ARN
· res 19 — Resource "*" Allow · ARN 파티션·서비스·리전·계정 · 전역 서비스에 리전 · S3 액세스 포인트 · 정책 변수 ${aws:username}
· prin 15 — Allow+Principal "*" 조건 없음(공개) · Service 주체 도메인 · 계정 12자리 · ARN 와일드카드 금지 · Federated · CanonicalUser · NotPrincipal
· trust 7 — AssumeRole 계열이 아닌 액션 · 서비스 주체 혼동된 대리인(SourceAccount·SourceArn 없음) · Federated 조건 없음 · :aud · :sub
· cond 20 — 연산자 27종+ForAllValues/ForAnyValue/IfExists · 모르는 aws: 키 · Bool·Null·Date·IP·Numeric · 0.0.0.0/0 · SourceAccount·SourceArn · MFA=false Allow
· risk 11 — 관리자 *+* · NotAction+Resource * · PassRole Resource "*" 조건 없음 · IAM 자기 권한 상승 15종 · PassRole+Lambda/EC2/Glue · 와일드카드가 권한 관리 액션 포함

점수 = 100 − 막음×25 − 주의×8 · 막음·확인 있으면 보류(exit 2)

실측 (2027-01-01, 원문은 저장소에 넣지 않음)
· 공개 AWS 관리형 정책 1,735개 — 문장 10,213 · 파싱 실패 0 · 3.49ms/파일
· 판정: 통과 17 · 주의 1,559 · 보류 159 · 점수 중앙 68 (최소 0 · 최대 100)
· 지적: 막음 451 · 주의 16,777 · 참고 191
· 상위: ARN 계정 와일드카드 7,387 · Resource "*" Allow 4,712 · 부분 와일드카드 3,143 · 서비스 전체 허용 597
· AWS 정책에도 있다 — 조건 키 오타 8 · 객체 액션에 버킷 ARN 24 · 중복 액션 21

독립 도구 대조
· policyuniverse 1.5.1 — 문서 1,735/1,735 · 문장 10,213/10,213 = 100% 일치 · 문서 통째 100%
  (그쪽 .resources 는 NotResource 문장 16개에서 {"*"} 를 돌려준다 — 그 차이도 그대로 적었다)
· 와일드카드 1,360패턴 펼침 — 우리가 그쪽을 모두 덮음 1,130/1,360 (83.1%) · 완전 동일 576 (42.4%)
  차이는 스냅샷 날짜(우리 2027-01 · policyuniverse 2023-11) — 우리만 있는 액션 9,318 · 그쪽만 608
· 액션 우주 — 우리 24,104줄/477서비스(2027-01) · policyuniverse 15,319/366 · parliament 18,397/421
  코퍼스 명시 액션 13,144개를 아는 비율: 우리 98.7% · parliament 79.7% · policyuniverse 67.1%
· parliament 1.6.4 — RESOURCE_STAR: 그쪽 1,130문서 ⊆ 우리 1,569문서 (그쪽만 0)
· iam-dataset privesc 플래그: 둘 다 109 · 우리만 0 (거짓 양성 0) · 데이터셋만 354 (우리는 Resource *·명시 조합만 본다)

before → after
· before 0/100 보류 (막음 13 · 주의 30 · 참고 5, 지적 48건) → after 100/100 통과 (지적 0)
· 자동 수정 9건: allow→Allow · 앞뒤 공백 · s3:getobject→s3:GetObject · 중복 액션·리소스 · stringequals→StringEquals · BOM
  → 막음 13→13 · 주의 30→26 · 참고 5→0 · 해결 7종(지적 9건) · 새로 생김 0
· 뜻 지문(효과·펼친 액션 집합·리소스·주체·조건)을 전후로 비교해 같을 때만 새 파일에 쓴다
· 사람 몫: 모르는 액션·공개 주체·관리자 *+* · 없는 것을 지어내지 않는다

판정하지 않는 것
· AWS 호출·시뮬레이션 없음 — 다른 정책·SCP·경계와 합친 유효 권한은 계산하지 않는다
· 액션 표는 2027-01-01 스냅샷 — 아주 새 액션은 모르는 액션, 폐기 서비스는 모르는 서비스로 막음
· 서비스 고유 조건 키·정책 변수는 문법만 보고 존재는 판정하지 않는다
· 액션 표를 못 읽으면 액션 이름을 판정하지 않고 확인(hold)으로 남긴다 — 통과로 바꾸지 않는다

IAM 정책은 남에게 여는 문입니다.
모르는 것은 통과로 바꾸지 않습니다.

#1일1스킬 #AWS #IAM #최소권한 #보안 #클라우드 #정책 #MCP #ModelContextProtocol #개발자 #데브옵스 #인프라 #오픈소스 #프로그래밍 #1일1스킬Day46
```

## 업로드 체크리스트

- [ ] `reels-day46.mp4` 업로드 (20.5초 · 1080×1920 · 커버는 `reels-day46-poster.png`)
- [ ] 캡션 붙여넣기 — 학교명·학교 해시태그 없음 확인
- [ ] 공개 범위 확인
