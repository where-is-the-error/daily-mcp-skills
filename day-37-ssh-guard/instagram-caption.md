# 인스타 캡션 — Day 37 ssh-guard

## 캡션 (그대로 복사)

비밀번호만 끄면 안전? 키 확인 없이 끄면 잠깁니다.

SSH 설정은 "적어 둔 줄"이 아니라 "sshd가 읽는 규칙"이 전부입니다.
같은 지시어는 먼저 나온 값이 이기고, Include는 그 자리에 파일을 끼워 넣고, Match 뒤의 줄은 조건이 맞는 접속에만 적용되다 Match all로 끝납니다.
그래서 PasswordAuthentication no만 넣고 authorized_keys가 있는지 확인하지 않으면, 아무도 로그인할 수 없는 서버가 됩니다.

그래서 SSH 설정 한 벌을 sshd·ssh처럼 읽는 도구를 만들었습니다. 이름은 ssh-guard.
규칙 142종 · 툴 25개. sshd_config·ssh_config 파서, OpenSSH 공개키 와이어 형식(ed25519·RSA·ECDSA·FIDO·인증서), openssh-key-v1 개인키 메타데이터, authorized_keys 옵션, known_hosts를 직접 구현했습니다(런타임 의존성은 mcp 뿐).
개인키 내용은 읽어도 출력하지 않습니다 — 형식·암호 유무·cipher·bcrypt 라운드·지문만 봅니다.

무엇을 보나
· sshd — 첫 값이 이김·Include·Match를 적용한 sshd -T식 유효 설정. PermitRootLogin·PasswordAuthentication·StrictModes·GatewayPorts·AllowUsers·X11/포워딩·Banner·LogLevel…
· 알고리즘 — SHA-1 KEX, CBC·3DES, MD5 MAC, DSA HostKey, ssh-rsa 서명, curve25519/AEAD/-etm 없음
· ssh 클라이언트 — StrictHostKeyChecking no, UserKnownHostsFile /dev/null, 암호 없는 IdentityFile, 키 권한 0644, ForwardAgent, Host * 먼저
· authorized_keys — 옵션 없는 키, from="*", permitopen="any", DSA, RSA<2048, 중복, 만료
· known_hosts — DSA·RSA<2048, 와일드카드 호스트, 같은 호스트에 다른 키 둘(중간자 확인)
· 키 — DSA, RSA<2048, 인증서 만료/무기한/와일드카드 주체, 개인키 암호 없음/약한 cipher/라운드/권한
· 잠금 — 비밀번호를 껐는데 키가 확인되지 않으면 통과가 아니라 '보류'. AllowUsers가 그 사용자를 막으면 막음

실측 (2026-12-23 · GitHub 코드 검색, 원문은 저장소에 안 넣음)
공개 sshd_config 34개(622줄, 파싱 문제 7건, 0.12ms/파일) → 통과 0 · 주의 12 · 보류 22 · 점수 중앙 28 · 최고 84
Banner 없음 31 · ClientAlive 0 30 · LoginGraceTime>60 30 · PermitRootLogin yes 7 · DSA HostKey 7 · PasswordAuthentication yes 17
ssh_config 24개 → 통과 4 · 주의 13 · 보류 7 · StrictHostKeyChecking no 7 · UserKnownHostsFile /dev/null 3 · IdentityFile 없음 11
authorized_keys 35개 144키 → 옵션이 붙은 키 2개(1.4%) · restrict 있는 키 0 · DSA 3파일 · RSA<2048 4파일
독립 대조 — GitHub 57명 공개키 102개 파싱 102/102 · cryptography 101/101 · paramiko 101/101 일치(둘 다 sk- 1개 제외), 개인키 5/5

고치는 건 새 파일에만
before 0/100 보류 → after 100/100 통과 · 해결 60개.
하드닝 블록을 원본 앞에 붙인 새 sshd 설정을 쓰고 다시 읽어 채점합니다. HostKey는 쌓이는 지시어라 DSA 줄만 지웁니다.
AllowUsers·ListenAddress·HostKey 교체처럼 서버 사정을 아는 값은 사람 몫으로 남깁니다. 원본 덮어쓰기 거부.

판정하지 않는 것도 적어 둡니다. 실제 서버 상태(sshd -T·ssh.socket·방화벽·fail2ban), 비밀번호 강도, 키 소유자(uid), 접속 성공 여부는 보증하지 않습니다. 모르는 것은 통과로 바꾸지 않습니다.
비밀번호를 끄기 전에, 키부터 보세요. README에 CLI·MCP 붙이는 법·실측 표 다 있습니다.

#SSH #sshd #보안 #서버보안 #리눅스 #DevOps #MCP #ClaudeMCP #모델컨텍스트프로토콜 #개발자 #프로그래밍 #코딩 #데브툴 #OpenSSH #서버관리

## 업로드 체크리스트

- [ ] `reels-day37.mp4` (1080×1920 · 20.5초 · H.264 High + AAC 48kHz 스테레오 · 1.48MB · faststart)
- [ ] 커버: `reels-day37-poster.png`
- [ ] 캡션 위 블록 그대로 붙여넣기 (학교명·학교 해시태그 없음)
- [ ] 첫 프레임이 마지막 프레임과 같아 루프가 이어짐 (loop_gap 0.16)
- [ ] 음량 -15.2 LUFS · 트루피크 -4.3 dBTP · 앞뒤 무음 0
- [ ] Safe Zone: 상단 20%·하단 35%·우측 버튼 영역 밝은 픽셀 0 (최종 mp4 프레임 13장 확인)
