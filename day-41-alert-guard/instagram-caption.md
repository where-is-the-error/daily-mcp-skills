# 인스타 캡션 — Day 41 alert-guard

## 캡션 (그대로 복사)

규칙 파일이 promtool을 통과했다고 알림이 제대로 오는 건 아닙니다. `rate(x[30s])`는 scrape 간격 15초에서 표본이 두 개 안 모여 표본 경계마다 0이 되고, 알림 `labels`에 `value: "{{ $value }}"`를 넣으면 값이 바뀔 때마다 새 알림이 생겨서 `for`가 영영 끝나지 않습니다. `histogram_quantile`에서 `sum by (job)`이 `le`를 지우면 전부 NaN이고, Alertmanager 루트 라우트에 매처를 하나라도 두면 설정이 거부됩니다. 자식 라우트가 맞으면 부모 `receiver`는 쓰이지 않고, `continue: true`는 형제 라우트로 넘어가며, source·target 양쪽에 모두 맞는 알림은 서로를 억제하지 않습니다.

그래서 Prometheus 규칙·Alertmanager 설정을 붙이기 전에 읽는 도구를 만들었습니다. 이름은 alert-guard. 규칙 YAML · Alertmanager 설정 · 알림 목록 · 침묵 목록 · 기준(policy)을 네트워크와 실행 없이 읽고, PromQL을 직접 파싱하고, Alertmanager `route.go`·`inhibit.go` 규칙 그대로 라우팅·억제·침묵을 계산하고, 규칙 207종으로 점수·판정(통과/주의/보류)을 냅니다. 확인하지 못한 녹화 규칙은 통과가 아니라 '확인(hold)'으로 남깁니다.

무엇을 보나
· 규칙 YAML — 그룹 이름 중복·interval·limit·음수 query_offset·모르는 필드(막음)·중복 YAML 키·탭 들여쓰기, 규칙의 for/keep_firing_for·severity·summary/description/runbook_url/dashboard, promtool duplicate-rules와 같은 기준의 중복 규칙
· PromQL — 파싱 실패 11종(괄호·문자열·함수·인자 종류·정규식·기간), RE2가 싫어하는 lookahead·역참조, 빈 값을 맞히는 선택자 `{job=~".*"}`, 게이지에 `rate()`, 창 < scrape / < 2× / < 4×, `histogram_quantile`에 `le` 없음, 그룹 없는 집계, `topk`·`offset`·`label_replace`
· 템플릿 — `labels` 안 `$value`(막음), 식이 안 만드는 `$labels.X`, `$label.` 오타, Prometheus에 없는 함수(`humanizeSeconds`)·`query` 함수
· 녹화 규칙 — 같은 그룹 뒤쪽 규칙 참조(1주기 늦은 값), 이 묶음에 정의가 없는 녹화 규칙(hold), 순환, 안 쓰는 규칙
· Alertmanager — 루트 매처/시간 간격 금지, 수신자 정의·중복·연동 없음·필드 형 오류(telegram chat_id 문자열), webhook http·URL 안 비밀(값은 가림), 매처 문법/정규식, 예전 match, group_by·기간 순서, 억제 source/target/equal, 시간 간격
· 시뮬레이션 — 알림이 어느 수신자·묶음으로 가는지, 어느 라우트에도 안 맞는지, 침묵·억제되는지 (침묵된 source도 억제한다는 것을 실제 Alertmanager로 확인)

실측 (2026-12-27 · 원문은 저장소에 안 넣음)
· 공개 규칙 70개 — 그룹 110 · 규칙 830(알림 472·녹화 358) · 식 830(파싱 실패 11 — 전부 promtool도 거부)
· 판정 — 통과 11 · 주의 24 · 보류 35 · 막음 137 · 주의 509 · 참고 1,442 · 0.67ms/파일
· 상위 적중 — dashboard 없음 465 · runbook 없음 449 · 안 쓰는 녹화 208 · 이름 규칙 190 · humanize 없음 89 · 모르는 그룹 필드 75 · 비교 없는 알림식 49 · for 없음 42 · 중복 규칙 21
· 공개 Alertmanager 36개 — 라우트 76 · 수신자 62 · 억제 29 · 통과 7 · 주의 14 · 보류 15 · 예전 match 32 · 빈 수신자 25 · alertname 없는 group_by 21 · 매처 문법 18
· 독립 대조 — promtool 3.17.0 통과/실패 70/70 · 중복 lint 38/38 · amtool 0.35.1 check-config 36/36 · routes test 70/70 조합 · 실제 Alertmanager 0.35.1 알림 4/4 일치(수신자·억제·침묵)
· 예제 before 0/100 보류(막음 61) → after 100/100 통과 · 해결 125종 · 새로 생김 0

고치는 건 새 파일에만. `$value` 라벨을 주석으로 옮기고, 녹화 규칙의 `for`를 빼고, 예전 `match`를 `matchers`로 바꾸는 것처럼 뜻이 보존되는 것만 자동으로 고칩니다(규칙 4곳 → 막음 61→56, Alertmanager 2곳). 임계치·for·수신자·키 교체는 사람 몫으로 남깁니다. 원본 덮어쓰기 거부, 쓰고 다시 읽어 채점.

판정하지 않는 것도 적어 둡니다. 아무것도 실행하지 않고, 쿼리를 평가하지 않으며, scrape 간격을 안 주면 15초로 가정합니다. 다른 파일의 녹화 규칙·템플릿 렌더링 결과·실제 발송은 보지 않습니다. 모르는 것은 통과로 바꾸지 않습니다.
읽히는 것과 우는 것은 다릅니다. README에 CLI·MCP 붙이는 법·실측 표 다 있습니다.

#Prometheus #PromQL #Alertmanager #알림 #모니터링 #SRE #DevOps #MCP #ClaudeMCP #모델컨텍스트프로토콜 #개발자 #프로그래밍 #코딩 #데브툴

## 업로드 체크리스트

- [ ] `reels-day41.mp4` (1080×1920 · 20.5초 · H.264 High + AAC 48kHz 스테레오 · 1.58MB · faststart)
- [ ] 커버: `reels-day41-poster.png`
- [ ] 캡션 위 블록 그대로 붙여넣기 (학교명·학교 해시태그 없음)
- [ ] 첫 프레임이 마지막 프레임과 같아 루프가 이어짐 (loop_gap 0.14)
- [ ] 음량 -15.2 LUFS · 트루피크 -3.5 dBTP · 앞뒤 무음 0
- [ ] Safe Zone: 상단 20%·하단 35%·우측 버튼 영역 밝은 픽셀 0 (최종 mp4 프레임 13장 확인)
