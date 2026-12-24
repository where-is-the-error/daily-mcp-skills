# 인스타 캡션 — Day 38 systemd-guard

## 캡션 (그대로 복사)

유닛 파일은 그냥 설정이 아닙니다. User= 한 줄 없으면 서비스는 root로 뜹니다.

systemd는 "적어 둔 줄"이 아니라 유효 설정을 읽습니다.
같은 단일 값은 마지막이 이기고, ExecStart·Environment 같은 목록은 쌓이다가 빈 줄(Environment=)로 비워지고, <유닛>.d/*.conf drop-in이 파일 이름 순으로 덮습니다.
ExecStart는 셸을 거치지 않습니다 — `;` `&&`는 인자로 전달됩니다.
그리고 StartLimitBurst를 [Service]에 적으면 무시됩니다. [Unit]에 써야 합니다.

그래서 systemd 유닛 파일 한 벌(원본 + drop-in + 권한)을 systemd처럼 읽고 하드닝을 재는 도구를 만들었습니다. 이름은 systemd-guard.
규칙 129종 · 툴 25개. 유닛 파일 파서(줄 이어쓰기·주석·섹션·마지막 값·목록 누적·빈 값 비우기·drop-in 순서), 불리언·시간·용량 파서, specifier 38종, Exec 줄 해석(셸 없음), capability·샌드박스·자원·로깅·의존·설치·파일 권한을 직접 구현했습니다(런타임 의존성은 mcp 뿐).

무엇을 보나
· 구조 — [Unit]/[Service]/[Install]·Type·ExecStart 개수·Description
· 실행 — 절대 경로·셸 연산자·따옴표·접두사·WorkingDirectory·EnvironmentFile
· 서비스 — User 없음(root)·Group·Restart=always·RestartSec<1초·WatchdogSec·타임아웃·KillMode=none·UMask·Environment 평문 비밀
· 샌드박스 — NoNewPrivileges·ProtectSystem=strict·PrivateTmp·SystemCallFilter·RestrictAddressFamilies·DevicePolicy… 23종
· 권한 — CapabilityBoundingSet 위험 capability·`~` 부정·AmbientCapabilities
· 자원 — MemoryMax·MemoryHigh·TasksMax·LimitNOFILE·LimitCORE·StartLimitIntervalSec·CPUWeight
· 로깅·의존·설치 — StandardOutput=null·LogLevelMax·Requires에 After 없음·After와 Before 동시·WantedBy

실측 (2026-12-24 · 원문은 저장소에 안 넣음)
· systemd/systemd 공식 units 63개(762지시어) → 보류 60 · 주의 3 · 최고 44점 · 0.09ms/파일 · User= 있음 3/63
· GitHub 코드 검색 표본 60개(644지시어) → 보류 60 · User= 있음 24/60 · 하드닝 5종 평균 0.23개
· 걸린 함정 — StartLimit*를 [Service]에 적은 파일 5개 · PermissionsStartOnly 4개 · 공식 unit에도 FailureAction 오배치 1건
· 독립 대조 — systemd C 테스트 벡터 114/114 일치(boolean 21·size 54·시간 39) · configparser 63/63 파일·(섹션,지시어) 673쌍 일치

고치는 건 새 파일에만
before 0/100 보류 → after 100/100 통과 · 해결 35개. 원본은 그대로 두고 <유닛>.d/99-systemd-guard.conf 한 장을 씁니다. User·Group·MemoryMax는 사람이 정하고 인자로 받습니다. 비밀 값은 drop-in에도 들어가지 않습니다 — EnvironmentFile로 옮기고 값은 출력하지 않습니다. CapabilityBoundingSet은 누적 목록이라 빈 줄로 먼저 비웁니다. 원본 덮어쓰기 거부 · 쓰고 다시 읽어 채점.

판정하지 않는 것도 적어 둡니다. 실제 systemd(systemd-analyze verify·security), 계정·파일 존재·런타임 상태, 의존 유닛의 존재는 보증하지 않습니다. 모르는 지시어는 통과로 바꾸지 않습니다.
유닛 파일에 User=부터 넣으세요. README에 CLI·MCP 붙이는 법·실측 표 다 있습니다.

#systemd #리눅스 #보안 #서버보안 #하드닝 #DevOps #MCP #ClaudeMCP #모델컨텍스트프로토콜 #개발자 #프로그래밍 #코딩 #데브툴 #서버관리 #SRE

## 업로드 체크리스트

- [ ] `reels-day38.mp4` (1080×1920 · 20.5초 · H.264 High + AAC 48kHz 스테레오 · 1.52MB · faststart)
- [ ] 커버: `reels-day38-poster.png`
- [ ] 캡션 위 블록 그대로 붙여넣기 (학교명·학교 해시태그 없음)
- [ ] 첫 프레임이 마지막 프레임과 같아 루프가 이어짐 (loop_gap 0.16)
- [ ] 음량 -15.2 LUFS · 트루피크 -4.4 dBTP · 앞뒤 무음 0
- [ ] Safe Zone: 상단 20%·하단 35%·우측 버튼 영역 밝은 픽셀 0 (최종 mp4 프레임 13장 확인)
