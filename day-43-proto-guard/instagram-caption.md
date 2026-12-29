# Day 43 인스타그램 캡션 — proto-guard

- 영상: `reels-day43.mp4` (1080×1920 · 20.5초 · H.264 High + AAC 48kHz 스테레오 · -15.1 LUFS 부근 · 피크 -1.5 dBTP 이하 · faststart)
- 커버: `reels-day43-poster.png`
- 해시태그·본문에 학교명 없음

## 복사용 본문

```text
컴파일 되면 맞다? 번호 하나에 깨진다 🔥

.proto 필드 번호 하나를 바꾸면 이렇게 됩니다:

string title = 2 → int32 edition_count = 2
→ 지운 번호 재사용 = 옛 로그·큐·저장 데이터가 조용히 깨짐

string isbn = 4 → int32 isbn = 4
→ 와이어 표현이 달라 breaking

google.protobuf.Timestamp create_time = 10 → int64 create_time = 10
→ breaking + *_time 은 Timestamp 여야 함

reserved 50 to 60 인데 retired_note = 55
→ reserved 번호 재사용 = breaking

ListBooks unary → server-stream
→ 메서드 스트리밍 모드 변경 = breaking

Day 43 · proto-guard — Protobuf/gRPC 스키마를 배포 전에 읽는 MCP
(네트워크 없음 · 실행 없음 · 런타임 의존성 mcp 뿐)

무엇을 보나 — 규칙 157종
· 파일·import 16종 (못 찾은 import, 순환, 안 쓰는 import 자동 삭제, 심볼 중복)
· 메시지 25종 (번호 19000~19999, reserved 충돌, oneof 안 repeated·map, proto3 required, default)
· enum 13종 (proto3 0값, *_UNSPECIFIED, ENUM_ 접두사, allow_alias)
· gRPC 17종 (HTTP 경로 변수 {book.name} 확인, GET 에 body, 요청/응답 이름 관례)
· API 설계(AIP) 33종 (리소스 name, page_size·page_token·update_mask, *_time, 단위, INPUT_ONLY 비밀)
· ProtoJSON·MCP 표면 7종 (JSON 이름 충돌, 64비트 정수=문자열, MCP 툴 이름 충돌)
· 기준선 호환성 46종 (breaking 20 · dangerous 8 · compatible 19 로 분류)

실측 (2026-12-29, 원문은 저장소에 넣지 않음)
· 공개 .proto 583개 → 파싱 실패 0 · 메시지 5,026 · 필드 18,660 · enum 645(값 3,218) · 서비스 129(메서드 1,096)
· 파싱 2.78ms/파일 · lint 0.31ms/파일
· 막음 257 · 주의 3,393 · 참고 3,031 · 확인 64 (파일 판정: 통과 88)
· MCP 툴 이름 충돌 217 — 여러 서비스·버전을 한 번들로 투영하면 get_iam_policy 가 겹침
· 실제 스냅샷 diff: opentelemetry-proto v1.4→v1.8 breaking 31 · protobuf v25→v29 breaking 38·dangerous 84·compatible 278

protoc(libprotoc 35.1) 와 대조
· 556개 컴파일 → 우리 파싱 실패 0 · 파일 수치 551/556 일치
· 남은 5파일은 전부 proto2 group (모르는 문법은 확인 hold — 통과로 안 바꿈)
· 필드 17,425개 중 17,421 일치 (99.977%) · 불일치 4개는 edition UNSTABLE 실험 기능
· google.protobuf 동적 메시지 와이어 왕복 17/17

before → after
· before 0/100 보류 (막음 64·주의 34·참고 31, 규칙 80종) → after 100/100 통과 (참고 16건)
· 자동 수정 7건: 빈 oneof 삭제 · allow_alias · 지운 필드/enum 값 번호·이름 reserved · 안 쓰는 import 삭제
  → 막음 64→59 · 주의 34→32 · 해결 5종(지적 7건) · 새로 생김 0 (새 폴더만, 원본 불변)

판정하지 않는 것
· protoc·buf·서버를 실행하지 않는다 — 데드라인·재시도·상태 코드·인증은 스키마 밖
· 기준선이 없으면 호환 비교는 '확인(hold)'

#Protobuf #gRPC #proto #MCP #API #백엔드 #개발자 #코드리뷰 #DevTools #오픈소스 #1일1스킬
```
