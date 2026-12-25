# 인스타 캡션 — Day 39 playbook-guard

## 캡션 (그대로 복사)

Ansible 플레이북은 그냥 설정 파일이 아닙니다. YAML 1.1로 읽히기 때문에 따옴표 없는 `mode: 644`는 10진수 644 — 0o1204(sticky 비트 + 누구나 읽기)가 되고, `state: no`는 문자열이 아니라 false가 됩니다. `0755`는 493, `1:30`은 90, `1.10`은 1.1이고요.

그리고 태스크는 적어 둔 줄대로 도는 게 아니라 play → block → role → task로 상속된 유효값대로 돕니다 — become, when, tags, no_log, check_mode.

그래서 Ansible 프로젝트 한 묶음(플레이북·역할·ansible.cfg·인벤토리·requirements.yml·변수 파일)을 실행하지 않고 읽어, 정적 include/import/roles를 묶음 안에서 풀고, 고민감 경로(sshd·sudo·PAM·SELinux·방화벽·마운트·sysctl·systemd·cron·커널)를 표시한 뒤 규칙 133종으로 점수·판정(통과/주의/보류)을 내는 도구를 만들었습니다. 이름은 playbook-guard.

무엇을 보나
· YAML 1.1 — 따옴표 없는 8진/10진 mode, state: no → false, 60진 1:30, 1.10 → 1.1, NO → false, 중복 키, 안 닫힌 Jinja
· 상속 — become·become_user·when·tags·no_log·check_mode·delegate_to·environment를 play→block→role→task로 계산
· 모듈 — FQCN, 셸 연산자가 든 command(막음), 셸 기능 없는 shell, 파이프+pipefail, state: latest, 세계 쓰기 mode, sudoers·sshd_config 무검증 validate, validate_certs: false, 평문 user password, mode 없는 파일
· 비밀 — 변수·인자·인벤토리 평문, debug가 비밀을 찍는 것, no_log 누락, 개인키 본문 (값은 읽되 출력 안 함)
· 역할·의존 — argument_specs·meta/platforms·기본값, requirements.yml 고정, 없는 include 파일
· 인벤토리 — INI/YAML, 여러 인벤토리 합집합, all·a:b·!제외·group[0] 패턴

실측 (2026-12-25 · 원문은 저장소에 안 넣음)
· 공개 6개 저장소 35묶음 — 플레이북 186 · 플레이 300 · 태스크 1,233 · 역할 109 · 오류 0 · 9ms/묶음
· 보류 33 · 주의 2 · 통과 0 · 막음 134 · 주의 1,960 · 참고 1,143 · 확인 272
· YAML 1.1 함정 — 따옴표 없는 8진 mode 32 · state: no 9 · 안 닫힌 Jinja 1(kubespray의 실제 버그)
· 독립 대조 — ansible-core --syntax-check 188개: 판정 가능한 105개 중 100.0% 일치 · 불일치 0, ansible-lint 15프로젝트 1,032이슈: 겹치는 규칙 파일 커버리지 69.3%

고치는 건 새 파일에만
before 0/100 보류 → after 100/100 통과 · 해결 41종. 자동 수정만 두 파일에 적용하면 25건 → 규칙 10종 해결(막음 21→16), 비밀 값 vault·hosts·become 범위 같은 나머지는 사람 몫. 원본 덮어쓰기 거부 · 쓰고 다시 읽어 채점. ansible-playbook·ansible-lint를 실행하지 않고, 저장소가 가진 도구로 할 검증 순서(syntax-check → lint → --check --diff → 카나리 → 멱등성 재실행)만 계획으로 남깁니다.

판정하지 않는 것도 적어 둡니다. 실행 결과, 묶음 밖 역할·동적 include, 설치된 컬렉션 버전의 모듈 옵션, 호스트 상태는 판정하지 않습니다. 모르는 것은 통과로 바꾸지 않습니다.
플레이북 한 줄, 따옴표부터. README에 CLI·MCP 붙이는 법·실측 표 다 있습니다.

#Ansible #YAML #DevOps #IaC #인프라자동화 #보안 #MCP #ClaudeMCP #모델컨텍스트프로토콜 #개발자 #프로그래밍 #코딩 #데브툴 #서버관리 #SRE

## 업로드 체크리스트

- [ ] `reels-day39.mp4` (1080×1920 · 20.5초 · H.264 High + AAC 48kHz 스테레오 · 1.5MB · faststart)
- [ ] 커버: `reels-day39-poster.png`
- [ ] 캡션 위 블록 그대로 붙여넣기 (학교명·학교 해시태그 없음)
- [ ] 첫 프레임이 마지막 프레임과 같아 루프가 이어짐 (loop_gap 0.15)
- [ ] 음량 -15.2 LUFS · 트루피크 -4.2 dBTP · 앞뒤 무음 0
- [ ] Safe Zone: 상단 20%·하단 35%·우측 버튼 영역 밝은 픽셀 0 (최종 mp4 프레임 13장 확인)
