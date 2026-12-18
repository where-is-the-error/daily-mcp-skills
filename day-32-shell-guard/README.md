# shell-guard

**셸 스크립트는 읽어도 안전하지 않습니다.** 한 줄이 명령 하나가 아니고, 인용 하나가
인자의 개수를 바꾸고, `set -e` 는 세 자리에서 조용히 꺼집니다. shell-guard 는 스크립트를
**실행하지 않고** 읽어서, 이 줄이 실제로 무엇을 실행하는지(argv) · 무엇을 지울 수 있는지 ·
어디서 실패가 사라지는지 · 어느 기계에서 깨지는지 · 남에게 줄 수 있는 모양인지 재고,
고칠 수 있는 것만 **새 파일**에 고쳐 다시 잽니다.

```
$ shell-guard check examples/before/deploy.sh
deploy.sh · 22줄 · 명령 18개 · #!/bin/bash
점수 0/100 · 판정 보류 (막음 11 · 주의 7 · 참고 6)

머리글 — 이 스크립트가 어떤 셸에서 도나
■ [head-no-errexit] 1행 `set -e` 가 없다
    줄   #!/bin/bash

인용 — 단어 하나가 몇 개의 인자가 되나
■ [quote-unquoted-destructive] 5행 지우고 옮기는 자리의 변수가 인용되지 않았다
    증거 rm 의 인자 $BUILD
    줄   rm -rf $BUILD

위험 — 실제로 무엇을 지우고 여는가
■ [danger-curl-pipe-shell] 16행 내려받은 것을 바로 셸로 실행한다
    줄   curl -fsSL https://example.com/install.sh | sh

흐름 — 실패가 어디로 사라지나
■ [flow-local-mask] 14행 `local x=$(cmd)` 가 실패를 삼킨다
    줄   local rev=$(cat VERSION)
■ [flow-local-toplevel] 14행 함수 밖에서 `local` 을 쓴다

이식성 — 어느 기계에서 깨지나
■ [port-sed-i] 17행 `sed -i` 는 BSD 에서 인자를 하나 더 받는다
    줄   sed -i 's/old/new/' index.html
```

```
$ shell-guard check examples/after/deploy.sh
deploy.sh · 31줄 · 명령 19개 · #!/usr/bin/env bash
점수 100/100 · 판정 통과 (막음 0 · 주의 0 · 참고 1)
```

같은 일을 하는 스크립트입니다. 바뀐 것은 셔뱅·`set -euo pipefail`·`umask`·`mktemp`+`trap`·
인용·`"${VAR:?}"`·`cd -- "$X" || exit`·`sed -i` 를 없앤 것뿐입니다. **0점 보류 → 100점 통과.**

## 무엇을 읽나

| 층 | 세는 것 | 예 |
|---|---|---|
| 머리글 | 셔뱅·`set`·bash 바닥·CRLF·`set -x` | `#!/bin/bash` 는 그 기계에만 있다 |
| 인용 | 이 단어가 몇 개의 인자가 되나 | `rm -rf $DIR` 은 DIR 이 `a b` 면 두 개를 지운다 |
| 위험 | 실제로 지우고 여는 것 | `rm -rf "$D"/*` — D 가 비면 `/*` |
| 흐름 | 실패가 어디로 사라지나 | `local x=$(cmd)` 는 `set -e` 를 무력화한다 |
| 정리 | 실패했을 때 남는 것 | `mktemp` + `trap` 없음, `/tmp` 고정 이름 |
| 이식성 | 어느 기계에서 깨지나 | `sed -i` 는 BSD 에서 인자를 더 받는다 |
| 모양 | 남이 쓸 수 있는가 | `--help` 가 자기 파일을 읽으면 파이프에서 빈다 |
| 비밀 | 값이 어디로 새나 | `set -x` + `$TOKEN`, `curl -u user:pass` |

**규칙 99종** (머리글 9 · 인용 14 · 위험 15 · 흐름 17 · 정리 10 · 이식성 15 · 모양 11 · 비밀 8).
모든 규칙은 **왜 위험한가 / 언제는 괜찮은가 / 어떻게 고치나** 셋을 같이 적습니다.
'괜찮은 때'가 없으면 거짓 양성이 되기 때문입니다 — `if grep -q x; then` 은 `set -e` 가
꺼진 자리지만 그게 의도입니다.

## 원본 2개 (설계만 참고, 코드 복사 0)

| 원본 | 라이선스 | stars | 마지막 푸시 | 가져온 것 |
|---|---|---|---|---|
| [tumf/mcp-shell-server](https://github.com/tumf/mcp-shell-server) | MIT | 200 | 2026-12-06 | 명령을 **셸 문자열이 아니라 argv 배열**로 본다 · 허용 목록은 best-effort 이고 안전 보장이 아니다 · 거부·타임아웃·상한을 감사 기록으로 남긴다 |
| [rokokol/bash-best-practices-skill](https://github.com/rokokol/bash-best-practices-skill) | MIT | 0 | 2026-12-15 | 스크립트의 **모양 하나**(셔뱅·`set -euo pipefail`·`usage`·`mktemp`+`trap`) · 이식성 바닥을 머리글에 선언 · 종료 코드 0/1/2 · stdout/stderr 구분 · **프록시가 아니라 메커니즘을 잰다** |

두 원본의 태도를 합친 것이 이 도구의 두 축입니다.

- **argv 로 본다** — `list_commands`/`argv_preview` 는 셸 문자열을 다시 보여 주지 않고
  "이 줄이 실행하면 어떤 인자 배열이 되는지"를 보여 줍니다. 값이 없으면 `<값>` 이라고
  적고 **개수를 단정하지 않습니다**. mcp-shell-server 가 "허용 목록은 안전 보장이 아니다"
  라고 적는 태도 그대로, 이 도구도 "읽었다 ≠ 안전하다"를 모든 출력 끝에 적습니다.
- **모양을 잰다** — `--help`·종료 코드 2·stderr·`mktemp`+`trap`·이식성 바닥은
  bash-best-practices 의 '스크립트 하나의 모양'에서 왔고, 그중 **기계가 확인할 수 있는
  것만** 규칙으로 만들었습니다.

원본 코드는 한 줄도 복사하지 않았습니다. shellcheck(GPL-3.0)는 **도구로만** 부르고
저장소에 넣지 않습니다.

## 빠른 시작

```bash
cd day-32-shell-guard
pip install -e ".[dev]"

shell-guard check examples/before/deploy.sh          # 점수·판정 (exit 1)
shell-guard check examples/after/deploy.sh           # 100/100 (exit 0)
shell-guard danger examples/before/deploy.sh         # 영역만
shell-guard argv examples/before/deploy.sh --set 'DIR=/tmp/my build'
shell-guard fix examples/before/deploy.sh --out /tmp/deploy-fixed.sh
shell-guard compare examples/before/deploy.sh examples/after/deploy.sh
shell-guard rules --area port
shell-guard explain quote-rm-glob-empty
```

MCP 로 붙일 때:

```json
{"mcpServers": {"shell-guard": {
  "command": "python", "args": ["-m", "shell_guard.server"],
  "env": {"SHELL_GUARD_DIR": "/path/to/scripts"}}}}
```

`SHELL_GUARD_DIR` 를 주면 그 폴더 밖 경로를 거부하고, 원본 덮어쓰기를 거부합니다.

### 툴 19개

`open_script` · `open_snippet` · `script_report` · `list_commands` · `argv_preview` ·
`audit_script` · `danger_report` · `quote_report` · `flow_report` · `cleanup_report` ·
`port_report` · `contract_report` · `secret_report` · `fix_plan` · `write_fixed_script` ·
`compare_scripts` · `rule_catalog` · `explain_rule` · `overview`

## "무엇이 실제로 실행되는지" — argv

```
$ shell-guard argv examples/before/deploy.sh --set 'DIR=/tmp/my build'
줄  argv (셸이 아니라 인자 배열로)               모르는 값
  5  rm -rf <값>   [쪼개질 수 있음: $BUILD]   $BUILD
  7  cp -r /tmp/my 'build/out/*' <값>   [쪼개질 수 있음: $DIR/out/* $BUILD]   $BUILD
 16  curl -fsSL https://example.com/install.sh
 16  sh
```

7행이 핵심입니다. `cp -r $DIR/out/* $BUILD` 는 `DIR=/tmp/my build` 일 때 **인자가 다섯 개**가
되고, 두 번째 인자는 `build/out/*` 입니다 — 의도한 경로가 아닙니다. 이 계산은
**진짜 bash 와 396건 대조해 387/387 일치**합니다(9건은 "모른다"로 남김).

## 실측 (2026-12-18)

**① 공개 스크립트 100개** — nvm·pyenv·docker·kubernetes·git·rbenv 6개 저장소에서
`.sh` 100개(18,282줄 · 명령 6,151개)를 내려받아 재기만 하고 저장소에는 넣지 않았습니다
(`tools/corpus_probe.py`).

```
판정: 보류 67 · 주의 32 · 통과 1
점수: 중앙 36 · 평균 38.5 · 최소 0 · 최대 100
걸린 것: 막음 137 · 주의 745 · 참고 705
속도: 파일당 중앙 4.1ms · p95 36.2ms
많이 걸린 규칙: head-no-floor 99 · contract-no-help 82 · head-no-nounset 71 ·
              head-no-errexit 57 · clean-umask 57 · quote-echo-dash 41 · quote-unquoted-var 35
```

**② shellcheck 0.12.0 과 같은 줄 대조** (`tools/shellcheck_crosscheck.py`) — 뜻이 같은
짝만 골라 세었습니다.

| 짝 | 둘 다 | 나만 | shellcheck 만 |
|---|---|---|---|
| `read` 에 `-r` 없음 ↔ SC2162 | **19** | 0 | 0 |
| `printf` 형식이 변수 ↔ SC2059 | **1** | 0 | 0 |
| `local x=$(…)` ↔ SC2155 | **10** | 1 | 5 |
| `trap "…$var…"` ↔ SC2064 | **1** | 0 | 0 |

동등 쌍 일치 **83.8% (31/37)**. 인용은 이 도구가 더 좁게 보므로 한 숫자로 합치지 않고
**정밀도 44.7% · 재현율 80.2%** 로 따로 적습니다 — shellcheck 는 `for x in $list` 를
일부러 지적하지 않고(의도된 분할로 보기 때문), 이 도구는 `quote-for-list` 로 따로 셉니다.

**③ bash 파싱 대조** — 공개 100개 전부 `bash -n` 통과, 이 도구도 100개 전부 읽음(오류 0).

**④ 예제** — `examples/before` 0/100(막음 11) → `examples/after` 100/100.
자동 고치기만 돌리면 **0 → 34**(막음 11→2), 사라진 줄 0.

**⑤ 규칙 배터리** — 규칙 99종 각각에 그 규칙만 걸리는 스크립트를 붙여 **99/99 발동**
(`tests/rule_battery.py`). 규칙을 추가하고 표에 안 넣으면 테스트가 깨집니다.

## 테스트

```
$ python -m pytest
436 passed
```

`lexer 40 · parser 31 · expand 51(bash 대조 26 포함) · audit 28 · rules 11 ·
battery 201(99×2 + 무결성) · report 16 · fix 22 · cli 13 · server 16 · examples 7`

in-memory MCP 와 **stdio 서브프로세스** MCP 양쪽에서 같은 답이 오는지 확인합니다.
`work/` 없이 깨끗한 사본에서도 436 passed.

## 고치는 것 / 고치지 않는 것

자동으로 고치는 것은 **여섯 가지**입니다 — 셔뱅, `set -euo pipefail`, 인용 없는 확장,
`read` 의 `-r`, `local x=$(…)` 분리(함수 밖이면 `local` 제거), `mktemp` 뒤의 `trap`.

```
$ shell-guard fix examples/before/deploy.sh --out /tmp/deploy-fixed.sh
before 점수 0/100 · 판정 보류 (막음 11 · 주의 7 · 참고 6)
after  점수 34/100 · 판정 보류 (막음 2 · 주의 2 · 참고 5)
자동으로 고친 것 10곳 · 규칙 5종
사람이 판단할 것 7종: head-no-floor, quote-echo-dash, danger-curl-pipe-shell,
                    clean-no-cleanup, clean-umask, port-sed-i, contract-no-help
사라진 줄 0
```

`curl … | sh`·`rm -rf` 의 대상 검증·`sed -i` 의 이식성은 **고치지 않습니다**. 뜻이 달라지기
때문입니다. 원본은 절대 덮어쓰지 않고, 고친 파일을 **다시 읽어** 점수를 매깁니다.

## 판정하지 않는 것

- **실행해 보지 않습니다** — 부작용이 없습니다. 명령이 실제로 성공하는지는 모릅니다.
- **변수 값·명령 치환 결과**를 모르면 인자 개수를 `모른다`로 남깁니다. 값을 지어내지 않습니다.
- 글롭이 실제 파일과 맞는지, 네트워크·권한·환경변수는 보지 않습니다.
- `source` 하는 다른 파일의 안쪽은 보지 않습니다.
- 패턴 트림(`${X#*/}`)·배열 인덱스·`eval` 안의 코드는 풀지 않습니다.

## 라이선스

MIT. 원본 2개(MIT)의 **설계·태도만** 참고했고 코드는 복사하지 않았습니다.
shellcheck 는 대조용 도구로만 실행하며 저장소에 포함하지 않습니다.
