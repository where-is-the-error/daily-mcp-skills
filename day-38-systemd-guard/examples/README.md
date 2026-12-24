# 예제 — `webhook-relay.service`

흔한 "대충 쓴" 서비스 유닛 하나와, `systemd-guard fix` 가 만든 하드닝 drop-in 한 장입니다.
원본 유닛은 손대지 않습니다.

| 파일 | 무엇 |
|---|---|
| `before/webhook-relay.service` | `User=` 없음(root) · `Environment=API_KEY=…` 평문 · `RestartSec=0.2` · `KillMode=none` · `CapabilityBoundingSet=CAP_SYS_ADMIN` · `TimeoutStopSec=0` · `UMask=0000` · `StandardOutput=null` |
| `after/webhook-relay.service.d/99-systemd-guard.conf` | `fix --user webhook --group webhook --memory-max 512M` 가 `<유닛>.d/` 에 쓴 drop-in |

```bash
# before — 0/100 · 보류 (막음 5 · 주의 22 · 참고 10)
systemd-guard check examples/before/webhook-relay.service

# drop-in 을 얹으면 — 100/100 · 통과 (막음 0 · 주의 0 · 참고 2)
systemd-guard check examples/before/webhook-relay.service \
    --dropin examples/after/webhook-relay.service.d/99-systemd-guard.conf

# 같은 drop-in 을 새 파일로 다시 만들기 (원본 불변 · 있는 파일 덮어쓰기 거부)
systemd-guard fix examples/before/webhook-relay.service \
    --out /tmp/out/webhook-relay.service.d/99-systemd-guard.conf \
    --user webhook --group webhook --memory-max 512M

# drop-in 대신 새 유닛 파일 하나로
systemd-guard fix examples/before/webhook-relay.service \
    --out /tmp/out/webhook-relay.service --user webhook --group webhook --memory-max 512M --full
```

`after` drop-in 이 하는 일:

- `User=webhook` · `Group=webhook` — root 실행을 멈춘다 (사람이 정하는 값은 인자로 받는다)
- `Environment=` — 비밀 항목을 지우고 `Environment=PORT=8080` 만 남긴다 · 비밀은 `EnvironmentFile=-/etc/webhook-relay/env` 로
- `Restart=on-failure` · `RestartSec=5s` · `TimeoutStopSec=30s` · `KillMode=control-group` · `UMask=0027`
- `StandardOutput=journal` · `SyslogIdentifier=webhook-relay`
- `CapabilityBoundingSet=` (누적 목록을 빈 줄로 비운다) — `CAP_SYS_ADMIN` 제거
- 샌드박스 23종 (`NoNewPrivileges=yes` · `ProtectSystem=strict` · `ProtectHome=yes` · `PrivateTmp=yes` …)
- `MemoryMax=512M` · `LimitNOFILE=4096`

남는 참고 2건(`dep-network-target-only` · `struct-documentation-missing`)은 점수를 깎지 않으며,
`After=network-online.target` · `Documentation=` 처럼 사람이 정할 값이라 자동으로 고치지 않았습니다.
