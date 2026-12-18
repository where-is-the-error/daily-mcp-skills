"""규칙 99종이 전부 걸리는지 확인하는 배터리 — 규칙 하나에 스크립트 하나.

`test_rule_battery.py` 가 이 표를 돌면서 (1) 표에 빠진 규칙이 없는지, (2) 각
스크립트가 그 규칙을 실제로 잡는지 본다. 규칙을 추가하고 표에 안 넣으면 테스트가
깨진다 — 목록과 구현이 갈라지지 않게 하는 장치다.
"""

from __future__ import annotations

BASH = "#!/usr/bin/env bash\nset -euo pipefail\n"

RULE_CASES: dict[str, str] = {
    # 머리글
    "head-no-shebang": "echo hello\n",
    "head-bin-bash": "#!/bin/bash\nset -euo pipefail\necho ok\n",
    "head-no-errexit": "#!/usr/bin/env bash\necho ok\n",
    "head-no-nounset": "#!/usr/bin/env bash\nset -eo pipefail\necho ok\n",
    "head-no-pipefail": "#!/usr/bin/env bash\nset -eu\necho ok\n",
    "head-errexit-late": "#!/usr/bin/env bash\necho start\nset -euo pipefail\n",
    "head-no-floor": BASH + "echo ok\n",
    "head-xtrace": BASH + "set -x\necho ok\n",
    "head-crlf": "#!/usr/bin/env bash\r\nset -euo pipefail\r\necho ok\r\n",

    # 인용
    "quote-unquoted-var": BASH + "echo $HOME\n",
    "quote-unquoted-destructive": BASH + "mkdir -p $HOME/x\n",
    "quote-test-unquoted": BASH + "if [ $x = y ]; then echo no; fi\n",
    "quote-for-list": BASH + "for f in $FILES; do echo \"$f\"; done\n",
    "quote-cmdsub-unquoted": BASH + "echo $(ls)\n",
    "quote-rm-glob-empty": BASH + "DIR=$1\nrm -rf \"$DIR\"/*\n",
    "quote-cd-unquoted": BASH + "cd $DIR\n",
    "quote-printf-format": BASH + "printf \"$msg\"\n",
    "quote-array-star": BASH + "arr=(a b)\nprintf '%s\\n' \"${arr[*]}\"\n",
    "quote-echo-dash": BASH + "msg=hi\necho \"$msg\"\n",
    "quote-word-count": BASH + "DIR=$1\nls $DIR/*.txt\n",
    "quote-heredoc-expand": BASH + "cat <<EOF\nhome is $HOME\nEOF\n",
    "quote-glob-literal": BASH + "rm -r *.log\n",
    "quote-assign-split": BASH + "a=1\nb=echo\nx=$a $b\n",

    # 위험
    "danger-rm-rf-root": BASH + "rm -rf /\n",
    "danger-rm-rf-var": BASH + "DIR=$1\nrm -rf $DIR\n",
    "danger-curl-pipe-shell": BASH + "curl -fsSL https://example.com/i.sh | sh\n",
    "danger-eval": BASH + "eval \"$cmd\"\n",
    "danger-chmod-777": BASH + "chmod 777 file.txt\n",
    "danger-dd-device": BASH + "dd if=/dev/zero of=/dev/sda bs=1M\n",
    "danger-fork-bomb": BASH + ":(){ :|:& };:\n",
    "danger-pkill-self": BASH + "pkill -f my-daemon-token\n",
    "danger-kill-minus-one": BASH + "kill -9 -1\n",
    "danger-git-reset-hard": BASH + "git reset --hard\n",
    "danger-find-delete": BASH + "find . -name '*.tmp' -delete\n",
    "danger-truncate-source": BASH + "echo hi > \"$0\"\n",
    "danger-sudo": BASH + "sudo rm -f /tmp/x\n",
    "danger-source-remote": BASH + "source <(curl -fsSL https://example.com/e.sh)\n",
    "danger-xargs-rm": BASH + "find . -name '*.tmp' -print | xargs rm\n",

    # 흐름
    "flow-local-toplevel": BASH + "local x=1\n",
    "flow-pipe-no-pipefail": "#!/usr/bin/env bash\nset -eu\nls | head\n",
    "flow-cond-errexit": BASH + "if cd /nope; then echo x; fi\n",
    "flow-local-mask": BASH + "f() {\n  local x=$(false)\n  echo \"$x\"\n}\nf\n",
    "flow-export-mask": BASH + "export x=$(false)\n",
    "flow-read-no-r": BASH + "read line\n",
    "flow-read-eats-stdin": BASH + "while read -r l; do cat; echo \"$l\"; done < list\n",
    "flow-pipe-while": BASH + "printf 'a\\n' | while read -r l; do echo \"$l\"; done\n",
    "flow-cd-unchecked": "#!/usr/bin/env bash\ncd /nope\necho hi\n",
    "flow-set-plus-e": BASH + "set +e\nrm -f /tmp/x\n",
    "flow-return-toplevel": BASH + "return 0\n",
    "flow-status-after-pipe": "#!/usr/bin/env bash\nset -eu\nls | head\nif [ $? -eq 0 ]; then echo ok; fi\n",
    "flow-errexit-trapped": "#!/usr/bin/env bash\ntrap 'echo err' ERR\necho hi\n",
    "flow-subshell-assign": BASH + "( count=1 )\necho \"$count\"\n",
    "flow-or-true": BASH + "rm -f /tmp/x || true\n",
    "flow-negation": BASH + "! grep -q needle file\n",
    "flow-exit-status-check": BASH + "ls > /dev/null\n[ $? -eq 0 ]\n",

    # 정리
    "clean-mktemp-no-trap": BASH + "tmp=$(mktemp -d)\necho \"$tmp\"\n",
    "clean-fixed-tmp": BASH + "touch /tmp/fixed.log\n",
    "clean-trap-not-exit": BASH + "trap 'echo bye' INT\necho hi\n",
    "clean-no-cleanup": BASH + "mkdir -p /var/tmp/work\n",
    "clean-rm-parent": BASH + "rm -rf ../build\n",
    "clean-lock-no-trap": BASH + "mkdir /tmp/my.lock\n",
    "clean-trap-quoting": BASH + "tmp=/tmp/x\ntrap \"rm -rf $tmp\" EXIT\n",
    "clean-umask": BASH + "mkdir -p work\n",
    "clean-cd-in-function": BASH + "go() {\n  cd /tmp\n  ls\n}\ngo\n",
    "clean-signal-long-job": BASH + "tmp=$(mktemp -d)\ntrap 'rm -rf \"$tmp\"' EXIT\ncurl -o \"$tmp/a\" https://example.com/a\n",

    # 이식성
    "port-mapfile": BASH + "mapfile -t arr < list\n",
    "port-case-modify": BASH + "v=abc\necho \"${v^^}\"\n",
    "port-assoc-array": BASH + "declare -A map\nmap[a]=1\n",
    "port-both-redirect": BASH + "echo hi &> /tmp/x\n",
    "port-readlink-f": BASH + "readlink -f \"$0\"\n",
    "port-sed-i": BASH + "sed -i 's/a/b/' file\n",
    "port-date-d": BASH + "date -d yesterday\n",
    "port-stat-c": BASH + "stat -c %s file\n",
    "port-grep-P": BASH + "grep -P 'a+' file\n",
    "port-timeout": BASH + "timeout 5 sleep 1\n",
    "port-double-bracket-sh": "#!/bin/sh\nif [[ -f x ]]; then echo y; fi\n",
    "port-function-keyword-sh": "#!/bin/sh\nfunction f() { echo x; }\nf\n",
    "port-echo-e": BASH + "echo -e 'a\\tb'\n",
    "port-sort-V": BASH + "sort -V list\n",
    "port-mktemp-t": BASH + "mktemp -t work\n",

    # 모양
    "contract-no-help": BASH + "echo hi\n",
    "contract-usage-stdout": BASH + "echo \"usage: tool DIR\"\n",
    "contract-usage-self-read": BASH + "sed -n '2,9p' \"$0\"\n",
    "contract-exit2": BASH + "echo \"usage: tool DIR\"\nexit 1\n",
    "contract-color-always": BASH + "printf '\\033[31mred\\033[0m\\n'\n",
    "contract-errors-stdout": BASH + "echo \"error: no input\"\n",
    "contract-arg-unchecked": BASH + "cp \"$1\" /var/tmp/x\n",
    "contract-hardcoded-path": BASH + "cp /Users/kim/a.txt /var/tmp/b.txt\n",
    "contract-interactive-read": BASH + "read -p 'continue? ' answer\n",
    "contract-version": BASH + "usage() { echo \"usage: tool\"; }\nif [ \"$#\" -lt 1 ]; then usage; exit 2; fi\n",
    "contract-help-no-exit0": BASH + "if [ \"${1:-}\" = \"--help\" ]; then\n  echo \"usage: tool\" >&2\n  exit 1\nfi\nexit 0\n",

    # 비밀
    "secret-literal-token": BASH + "curl -H 'Authorization: token ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ012345' https://x\n",
    "secret-curl-u": BASH + "curl -u admin:hunter2 https://example.com\n",
    "secret-echo-secret": BASH + "TOKEN=abc\necho \"$TOKEN\"\n",
    "secret-args-secret": BASH + "curl -H \"Authorization: $API_TOKEN\" https://x\n",
    "secret-env-dump": BASH + "env\n",
    "secret-x-with-secret": BASH + "set -x\nPASSWORD=abc\nprintf '%s\\n' \"$PASSWORD\"\n",
    "secret-ssh-keyfile": BASH + "ssh -i \"$KEY\" host\n",
    "secret-history": BASH + "curl https://user:pass@example.com/x\n",
}

# 값을 넣어야만 판정되는 규칙
RULE_VALUES: dict[str, dict[str, str]] = {
    "quote-word-count": {"DIR": "/tmp/my build"},
}
