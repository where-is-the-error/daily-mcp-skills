"""규칙 목록 — playbook-guard 가 재는 것 전부.

각 규칙은 `id · 영역 · 심각도 · 제목 · 할 일 · 근거` 를 갖는다.
심각도는 넷: **막음(block, −25)** · **주의(warn, −8)** · **참고(note, 0)** · **확인(hold, 0)**.
막음이나 확인이 하나라도 있으면 판정은 '보류', 주의만 있으면 '주의', 아니면 '통과'.
'확인(hold)' 은 이 도구가 판단할 수 없어 사람·실행 검증이 필요한 것입니다 — 통과로 바꾸지 않습니다.
"""

from __future__ import annotations

from dataclasses import dataclass

BLOCK, WARN, NOTE, HOLD = "block", "warn", "note", "hold"
PENALTY = {BLOCK: 25, WARN: 8, NOTE: 0, HOLD: 0}
LABEL_KO = {BLOCK: "막음", WARN: "주의", NOTE: "참고", HOLD: "확인"}

DOC = "Ansible 플레이북 가이드 (docs.ansible.com)"
YAML11 = "YAML 1.1 명세 · PyYAML (Ansible 이 읽는 파서)"
LINT = "ansible-lint 규칙 이름 참고"
YAW = "YawLabs/ansible-mcp — YAML 1.1 aware · 읽기 전용 checkout 진실"
SKILL = "konstruktoid/hardened-images ansible-verification-loop 스킬"

AREA_ORDER = ["parse", "yaml11", "play", "become", "task", "module", "idempotency",
              "secret", "handler", "dependency", "config", "sensitive"]
AREA_KO = {
    "parse": "문법·구조", "yaml11": "YAML 1.1", "play": "플레이", "become": "권한(become)",
    "task": "태스크", "module": "모듈", "idempotency": "멱등성", "secret": "비밀",
    "handler": "핸들러", "dependency": "역할·의존", "config": "설정·인벤토리",
    "sensitive": "민감 경로",
}


@dataclass(frozen=True)
class Rule:
    id: str
    area: str
    severity: str
    title: str
    hint: str
    basis: str

    def as_dict(self) -> dict:
        return {
            "id": self.id, "area": self.area, "severity": self.severity,
            "penalty": PENALTY[self.severity], "title": self.title,
            "hint": self.hint, "basis": self.basis,
        }


def _r(rule_id: str, area: str, severity: str, title: str, hint: str, basis: str) -> Rule:
    return Rule(rule_id, area, severity, title, hint, basis)


_ALL: list[Rule] = [
    # --------------------------------------------------------------- parse (14)
    _r("parse-yaml-invalid", "parse", BLOCK, "YAML 을 읽지 못했다",
       "오류 줄의 들여쓰기·따옴표·`{{ }}` 를 고치세요 — Ansible 은 이 파일을 아예 읽지 못합니다", YAML11),
    _r("parse-multi-document", "parse", BLOCK, "문서가 여러 개(`---`)다",
       "Ansible 은 YAML 문서 하나만 읽습니다 — 파일을 나누세요", YAML11),
    _r("parse-not-list", "parse", BLOCK, "최상위가 목록이 아니다",
       "플레이북·태스크 파일은 `- name: …` 목록이어야 합니다", DOC),
    _r("parse-item-not-map", "parse", BLOCK, "목록 항목이 매핑이 아니다",
       "각 항목은 `name:` 같은 키를 가진 매핑이어야 합니다", DOC),
    _r("parse-duplicate-key", "parse", WARN, "같은 매핑에 같은 키가 두 번 있다",
       "YAML 은 마지막 값을 씁니다 — 앞의 값은 조용히 사라집니다. 하나만 남기세요", YAML11),
    _r("parse-merge-key", "parse", WARN, "YAML 병합 키(`<<`)를 썼다",
       "병합된 값은 펼쳐 보지 않습니다 — 펼친 결과로 판정하지 못하니 직접 쓰세요", YAW),
    _r("parse-bom", "parse", NOTE, "파일 앞에 UTF-8 BOM 이 있다",
       "BOM 없이 저장하세요 (도구마다 다르게 읽습니다)", YAML11),
    _r("parse-crlf", "parse", NOTE, "줄바꿈이 CRLF 다",
       "LF 로 저장하세요", YAML11),
    _r("parse-empty", "parse", NOTE, "YAML 내용이 비어 있다",
       "정말 빈 파일인지 확인하세요 — 아무것도 하지 않습니다", DOC),
    _r("parse-tab", "parse", WARN, "들여쓰기에 탭이 있다",
       "YAML 은 탭 들여쓰기를 금지합니다 — 공백 2칸으로", YAML11),
    _r("parse-unknown-play-key", "parse", WARN, "플레이에 없는 키 — 오타일 수 있다",
       "Ansible 은 모르는 플레이 키를 오류로 냅니다 — 철자를 확인하세요", DOC),
    _r("parse-missing-hosts", "parse", BLOCK, "플레이에 `hosts:` 가 없다",
       "`hosts: webservers` 처럼 대상 그룹·호스트를 쓰세요 (import_playbook 만 예외)", DOC),
    _r("parse-play-empty", "parse", WARN, "플레이에 태스크도 역할도 없다",
       "`tasks:`·`roles:`·`pre_tasks:`·`post_tasks:` 중 하나가 있어야 합니다", DOC),
    _r("parse-jinja-unclosed", "parse", WARN, "`{{` 와 `}}` 개수가 다르다",
       "Jinja 식을 닫으세요 — Ansible 은 문자열 그대로 보낼 수 있습니다", DOC),

    # -------------------------------------------------------------- yaml11 (8)
    _r("yaml11-mode-bare-int", "yaml11", BLOCK, "mode 가 10진 정수로 읽힌다 — 644·755·777",
       "YAML 1.1 은 `644` 를 644(10진)=0o1204 로 읽습니다 — `'0644'` 처럼 따옴표로 문자열을 쓰세요",
       YAW),
    _r("yaml11-mode-octal-int", "yaml11", WARN, "따옴표 없는 8진 mode(0755 → 493)",
       "Ansible 은 정수를 받지만 8진 의미는 YAML 1.1 파서가 만든 것입니다 — `'0755'` 로 따옴표를 쓰세요",
       YAW),
    _r("yaml11-sexagesimal", "yaml11", WARN, "`1:30` 이 90 으로 읽힌다 (YAML 1.1 60진)",
       "시간·비율을 `1:30` 으로 쓰면 정수 90 이 됩니다 — 따옴표로 문자열을 쓰세요", YAML11),
    _r("yaml11-bool-as-string", "yaml11", WARN, "문자열 자리의 yes/no/on/off 가 불리언으로 읽힌다",
       "`name: no` 는 false 가 됩니다(노르웨이 문제) — 따옴표로 문자열을 쓰세요", YAML11),
    _r("yaml11-bool-as-state", "yaml11", BLOCK, "`state` 값이 불리언으로 읽힌다",
       "`state: no` 는 `false` 가 되어 모듈이 거부합니다 — `present`·`absent` 같은 문자열을 쓰세요", YAML11),
    _r("yaml11-version-float", "yaml11", WARN, "버전이 실수로 읽힌다 (1.10 → 1.1)",
       "끝자리 0 이 사라집니다 — `'1.10'` 처럼 따옴표로 문자열을 쓰세요", YAML11),
    _r("yaml11-norway", "yaml11", WARN, "`NO` 를 false 로 읽는다 (노르웨이 문제)",
       "대문자 `NO` 도 YAML 1.1 에서는 불리언입니다 — 따옴표로 문자열을 쓰세요", YAML11),
    _r("yaml11-empty-value", "yaml11", WARN, "꼭 있어야 할 인자 값이 비어 null 이다",
       "`dest:` 처럼 값 없이 두면 null 이 됩니다 — 채우세요", YAML11),

    # ---------------------------------------------------------------- play (10)
    _r("play-hosts-all", "play", WARN, "`hosts: all` — 범위가 너무 넓다",
       "그룹 이름이나 `--limit` 으로 좁히세요. 운영 전체에 한 번에 적용됩니다", SKILL),
    _r("play-name-missing", "play", NOTE, "플레이에 name 이 없다",
       "`--list-tasks`·로그에서 구분되도록 name 을 넣으세요", LINT),
    _r("play-serial-missing", "play", NOTE, "여러 호스트인데 `serial` 이 없다",
       "한 번에 전 호스트에 적용됩니다 — 서비스가 끊기면 `serial: 1` 이나 10% 로 나누세요", SKILL),
    _r("play-strategy-free", "play", WARN, "`strategy: free` — 호스트마다 제각각 진행한다",
       "핸들러·`run_once` 가 기대와 다르게 돌 수 있습니다 — 의도가 아니면 빼세요", DOC),
    _r("play-remote-user-root", "play", BLOCK, "`remote_user: root` 로 원격 접속한다",
       "SSH root 로그인은 막혀 있어야 합니다 — 일반 계정 + `become` 을 쓰세요", SKILL),
    _r("play-connection-local-become", "play", WARN, "`connection: local` + `become: true`",
       "컨트롤러에서 root 로 돕니다 — 꼭 필요할 때만, `become_user` 를 좁히세요", SKILL),
    _r("play-hosts-unknown-group", "play", HOLD, "인벤토리에 없는 그룹·호스트",
       "인벤토리 밖(동적 인벤토리·외부 파일)일 수 있어 확인하지 못했습니다", DOC),
    _r("play-gather-facts-false", "play", NOTE, "`gather_facts: false`",
       "사실을 쓰는 조건이 있으면 비어 있습니다 — 필요할 때만 끄세요", DOC),
    _r("play-max-fail-percentage-zero", "play", NOTE, "`max_fail_percentage: 0` — 하나만 실패해도 중단",
       "의도한 것인지 확인하세요", DOC),
    _r("play-vars-prompt", "play", WARN, "`vars_prompt` — 실행이 입력을 기다린다",
       "비대화형 실행(CI·cron)에서 멈춥니다 — vault·환경 변수로 바꾸세요", SKILL),

    # -------------------------------------------------------------- become (7)
    _r("become-play-level", "become", WARN, "플레이 전체에 `become: true`",
       "읽기 태스크까지 root 로 돕니다 — 태스크·블록 단위로 좁히세요", LINT),
    _r("become-user-missing", "become", NOTE, "`become: true` 인데 `become_user` 가 없다",
       "기본값 root 로 올라갑니다 — 필요하면 `become_user: postgres` 처럼 좁히세요", DOC),
    _r("become-method-su", "become", WARN, "`become_method: su`",
       "`sudo` 보다 감사·제한이 약합니다 — sudo 로 바꾸고 sudoers 로 명령을 좁히세요", SKILL),
    _r("become-password-plain", "become", BLOCK, "become 비밀번호가 평문이다",
       "`ansible_become_pass` 등을 평문으로 두지 마세요 — vault·ask_pass·NOPASSWD sudoers", YAW),
    _r("become-delegate-local", "become", WARN, "`delegate_to: localhost` + `become`",
       "컨트롤러를 root 로 건드립니다 — 정말 필요한지 확인하세요", SKILL),
    _r("become-pointless", "become", WARN, "root 가 필요 없는 모듈에 `become` 이 걸려 있다",
       "`debug`·`uri`·`stat` 같은 모듈은 권한이 필요 없습니다 — 최소 권한", DOC),
    _r("become-user-root", "become", NOTE, "`become_user: root` 를 직접 적었다",
       "기본값입니다 — 전용 사용자로 좁힐 수 있는지 확인하세요", SKILL),

    # ---------------------------------------------------------------- task (17)
    _r("task-name-missing", "task", WARN, "태스크에 name 이 없다",
       "실행 로그·`--list-tasks` 에서 무엇을 하는지 보이지 않습니다 — name 을 넣으세요", LINT),
    _r("task-ignore-errors", "task", WARN, "`ignore_errors: true`",
       "실패를 삼키고 다음으로 갑니다 — `failed_when` 으로 조건을 쓰세요", LINT),
    _r("task-failed-when-false", "task", BLOCK, "`failed_when: false` — 실패를 전부 무시한다",
       "실패를 성공으로 만듭니다 — 실패 조건만 `failed_when` 으로 쓰세요", LINT),
    _r("task-changed-when-false", "task", NOTE, "`changed_when: false` — 항상 unchanged",
       "읽기 전용 명령이면 맞습니다 — 의도한 것인지 확인하세요", LINT),
    _r("task-check-mode-false", "task", WARN, "`check_mode: false` — `--check` 여도 실제로 실행",
       "드라이런이 실제 변경을 만듭니다 — 꼭 필요한 태스크만", DOC),
    _r("task-when-braces", "task", WARN, "`when` 에 `{{ }}` 를 썼다",
       "`when: x is defined` 처럼 Jinja 없이 씁니다 — `{{ }}` 안은 항상 참 문자열이 될 수 있습니다", LINT),
    _r("task-with-items", "task", NOTE, "`with_items`/`with_dict` — 옛 반복 문법",
       "`loop:` 로 바꾸세요", DOC),
    _r("task-until-no-retries", "task", NOTE, "`until` 인데 `retries` 가 없다",
       "기본 3회만 시도합니다 — 필요한 횟수를 적으세요", DOC),
    _r("task-retries-without-until", "task", WARN, "`retries`/`delay` 인데 `until` 이 없다",
       "재시도는 `until` 이 있어야 동작합니다", DOC),
    _r("task-local-action", "task", WARN, "`local_action` — 옛 문법",
       "`delegate_to: localhost` 로 바꾸세요", DOC),
    _r("task-action-key", "task", NOTE, "`action:` 키로 모듈을 불렀다",
       "`ansible.builtin.command:` 처럼 모듈 이름을 키로 쓰세요", DOC),
    _r("task-multiple-modules", "task", BLOCK, "태스크에 모듈이 둘 이상 있다",
       "모듈 키는 하나만 쓸 수 있습니다 — 하나가 조용히 무시됩니다", DOC),
    _r("task-no-module", "task", BLOCK, "태스크에 실행할 모듈이 없다",
       "`block`·`meta`·모듈 이름 중 하나가 있어야 합니다", DOC),
    _r("task-meta-unknown", "task", WARN, "`meta:` 값이 Ansible 이 모르는 값이다",
       "flush_handlers·refresh_inventory·clear_facts·end_play 등만 됩니다", DOC),
    _r("task-ignore-unreachable", "task", WARN, "`ignore_unreachable: true`",
       "연결이 끊긴 호스트를 지나칩니다 — 확인하세요", DOC),
    _r("task-register-unused", "task", NOTE, "등록한 변수(`register`)를 같은 파일에서 안 쓴다",
       "오타로 다른 이름을 참조하고 있을 수 있습니다", LINT),
    _r("task-async-poll-zero", "task", NOTE, "`async` + `poll: 0` — 기다리지 않는다",
       "의도한 파이어앤포겟인지 확인하세요 — 결과 확인 태스크가 필요합니다", DOC),

    # -------------------------------------------------------------- module (26)
    _r("module-include-removed", "module", BLOCK, "`include` 는 제거된 모듈이다",
       "Ansible 2.16 에서 `include` 가 사라졌습니다 — `ansible.builtin.include_tasks` 또는 `import_tasks` 로", DOC),
    _r("module-unqualified", "module", WARN, "모듈 이름을 짧게 썼다 (FQCN 아님)",
       "`ansible.builtin.copy` 처럼 컬렉션까지 쓰세요 — 다른 컬렉션에 같은 이름이 생기면 바뀝니다", LINT),
    _r("module-unknown", "module", HOLD, "카탈로그에 없는 모듈 — 옵션을 판단하지 않는다",
       "이 모듈의 인자·기본값은 확인하지 못했습니다 (설치된 컬렉션 버전에 따라 다릅니다)", YAW),
    _r("module-command-metachar", "module", BLOCK, "`command` 에 셸 연산자가 있다",
       "`command` 는 셸을 거치지 않습니다 — `|`·`&&`·`;`·`>`·`$(` 는 인자로 전달됩니다. 셸이 필요하면 `shell`", DOC),
    _r("module-shell-where-command", "module", WARN, "`shell` 인데 셸 연산자가 없다",
       "`command` 로 바꾸세요 — 셸을 안 거쳐서 더 안전합니다", LINT),
    _r("module-shell-pipe-no-pipefail", "module", WARN, "파이프가 있는데 `pipefail` 이 없다",
       "앞 명령이 실패해도 파이프 끝이 성공하면 통과합니다 — `set -o pipefail` 을 넣으세요", LINT),
    _r("module-command-tilde", "module", WARN, "`command` 인자의 `~` 는 펼쳐지지 않는다",
       "`command` 는 셸을 안 거쳐 `~` 가 글자 그대로 갑니다 — 절대 경로나 `{{ ansible_env.HOME }}`", DOC),
    _r("module-raw", "module", WARN, "`raw` — 모듈 시스템을 건너뛴다",
       "changed_when·creates·멱등성이 없습니다 — 꼭 필요할 때(부트스트랩)만", DOC),
    _r("module-script", "module", NOTE, "`script` — 스크립트를 복사해 실행한다",
       "멱등성은 스크립트 몫입니다 — `creates:`·`changed_when` 을 확인하세요", DOC),
    _r("module-state-latest", "module", WARN, "`state: latest` — 매번 업그레이드한다",
       "실행할 때마다 버전이 바뀝니다 — 버전을 고정하거나 `present` 로", SKILL),
    _r("module-apt-upgrade", "module", WARN, "`apt: upgrade=…` — 전체 업그레이드",
       "예고 없이 많은 패키지가 바뀝니다 — 별도 태스크·창(window)으로", SKILL),
    _r("module-file-world-writable", "module", BLOCK, "파일 권한이 세계 쓰기 가능이다",
       "`'0777'`·`'0666'`·`a+rwx`·`o+w` 는 누구나 바꿉니다 — `'0644'`·`'0755'` 처럼 최소 권한", SKILL),
    _r("module-file-recurse-mode", "module", WARN, "`recurse: yes` 와 권한·소유자 변경",
       "디렉터리 아래 전부의 권한이 바뀝니다 — 범위를 확인하세요", DOC),
    _r("module-template-no-validate", "module", BLOCK, "민감 설정을 template 으로 쓰는데 validate 가 없다",
       "`validate:` 로 문법을 검사한 뒤에만 바꾸세요 — 깨진 설정이 서비스·SSH 를 죽입니다", SKILL),
    _r("module-copy-no-validate", "module", BLOCK, "민감 설정을 copy 로 쓰는데 validate 가 없다",
       "`validate:` 로 문법을 검사한 뒤에만 바꾸세요", SKILL),
    _r("module-lineinfile-no-regexp", "module", WARN, "`lineinfile` 에 `regexp` 가 없다",
       "줄이 없으면 매번 추가됩니다 — `regexp` 로 찾을 줄을 정하세요", DOC),
    _r("module-lineinfile-sudoers-validate", "module", BLOCK, "sudoers 를 lineinfile 로 고치는데 validate 가 없다",
       "`validate: /usr/sbin/visudo -cf %s` 를 꼭 넣으세요 — 한 줄 잘못이면 sudo 가 막힙니다", SKILL),
    _r("module-get-url-http", "module", WARN, "`get_url` 주소가 http 다",
       "받는 파일이 평문으로 지나갑니다 — https 와 `checksum` 을 쓰세요", SKILL),
    _r("module-tls-verify-off", "module", BLOCK, "`validate_certs: false` — TLS 검증을 끈다",
       "중간자가 내용을 바꿔도 모릅니다 — 신뢰 저장소를 고치세요", SKILL),
    _r("module-get-url-no-checksum", "module", WARN, "실행·설치 파일을 받는데 checksum 이 없다",
       "받은 파일이 맞는지 확인하지 않습니다 — `checksum: sha256:…` 를 넣으세요", SKILL),
    _r("module-unarchive-remote-src", "module", NOTE, "`unarchive` 에 `remote_src: yes`",
       "원격에 이미 있는 파일을 풉니다 — 출처·`creates` 를 확인하세요", DOC),
    _r("module-user-password-plain", "module", BLOCK, "`user` 모듈 `password` 에 평문이 있다",
       "평문을 쓰지 마세요 — vault 변수 + `password_hash('sha512', salt)`", SKILL),
    _r("module-cron-no-name", "module", BLOCK, "`cron` 태스크에 `name` 이 없다",
       "`name` 은 crontab 주석의 열쇠입니다 — 없으면 중복·삭제가 안 됩니다", DOC),
    _r("module-debug-empty", "module", WARN, "`debug` 에 `msg`·`var` 가 없다",
       "아무것도 출력하지 않습니다", DOC),
    _r("module-command-chdir-relative", "module", WARN, "`command`/`shell` 의 `chdir` 이 상대 경로다",
       "원격의 기본 디렉터리 기준으로 풀립니다 — 절대 경로를 쓰세요", DOC),
    _r("module-file-mode-missing", "module", WARN, "파일을 만드는데 `mode` 가 없다",
       "원격 umask 에 따라 권한이 달라집니다 — `mode: '0644'` 처럼 명시하세요", LINT),

    # ---------------------------------------------------------- idempotency (7)
    _r("idem-command-no-creates", "idempotency", WARN, "`command`/`shell`/`raw`/`script` 에 creates·removes·changed_when 이 없다",
       "매번 changed 로 셉니다 — `creates:`·`removes:` 또는 `changed_when:` 을 넣으세요", LINT),
    _r("idem-changed-when-true", "idempotency", WARN, "`changed_when: true` — 항상 changed",
       "두 번째 실행도 changed 입니다 — 실제 변경 조건을 쓰세요", LINT),
    _r("idem-copy-content", "idempotency", NOTE, "`copy` 에 `content:` 를 썼다",
       "인라인 내용은 diff·리뷰가 어렵고 길면 깨지기 쉽습니다 — `src:` 파일로", DOC),
    _r("idem-unarchive-no-creates", "idempotency", WARN, "`unarchive` 에 `creates` 가 없다",
       "압축을 풀 위치에 이미 있는지 확인하지 못하면 매번 다시 풉니다 — `creates:` 를 넣으세요", DOC),
    _r("idem-git-head", "idempotency", NOTE, "`git` 에 `version` 이 없다 — HEAD 를 따라간다",
       "다음 실행에 다른 커밋이 될 수 있습니다 — 버전·태그·커밋을 고정하세요", SKILL),
    _r("idem-pip-unpinned", "idempotency", NOTE, "`pip` 패키지에 버전이 없다",
       "요구사항 파일(`requirements:`)이나 `name: pkg==1.2.3` 으로 고정하세요", SKILL),
    _r("idem-file-touch", "idempotency", NOTE, "`file: state=touch` — 실행할 때마다 시각이 바뀐다",
       "매번 changed 입니다 — `creates:`·`modification_time: preserve` 를 확인하세요", DOC),

    # -------------------------------------------------------------- secret (10)
    _r("secret-var-plaintext", "secret", BLOCK, "변수 파일에 비밀 값이 평문이다",
       "이름이 password·token·api_key 인 값이 그대로 있습니다 — ansible-vault(`!vault`)로 암호화하세요", SKILL),
    _r("secret-inline-plaintext", "secret", BLOCK, "태스크 인자·플레이 vars 에 비밀 값이 평문이다",
       "비밀을 인라인으로 두지 마세요 — vault 변수로 옮기세요", SKILL),
    _r("secret-inventory-plaintext", "secret", BLOCK, "인벤토리에 비밀번호가 평문이다",
       "`ansible_password`·`ansible_ssh_pass`·`ansible_become_pass` — 키 인증·vault 로 바꾸세요", SKILL),
    _r("secret-debug-secret", "secret", BLOCK, "`debug` 가 비밀 값을 출력한다",
       "비밀 이름의 변수나 비밀 인자가 있던 태스크의 register 를 찍습니다 — 지우거나 `no_log`", SKILL),
    _r("secret-set-fact-secret", "secret", WARN, "`set_fact` 에 비밀 값을 넣는다",
       "사실(fact)은 로그·`-v` 에 나오기 쉽습니다 — `no_log: true` 를 함께", SKILL),
    _r("secret-no-log-missing", "secret", WARN, "비밀 인자가 있는데 `no_log` 가 없다",
       "실패 메시지에 인자가 그대로 찍힙니다 — `no_log: true` (값은 출력하지 않습니다)", SKILL),
    _r("secret-environment-secret", "secret", WARN, "`environment:` 에 비밀 이름이 있다",
       "환경 변수도 로그·프로세스에 보입니다 — `no_log` 를 확인하고 vault 변수로", SKILL),
    _r("secret-uri-auth-header", "secret", WARN, "`uri` 헤더에 Authorization 을 넣는데 `no_log` 가 없다",
       "토큰이 오류 메시지에 찍힙니다 — `no_log: true`", SKILL),
    _r("secret-private-key-inline", "secret", BLOCK, "개인키가 본문에 들어 있다",
       "`-----BEGIN … PRIVATE KEY-----` — 파일로 옮기고 권한 0600·vault 로", SKILL),
    _r("secret-lookup-pipe", "secret", WARN, "`lookup('pipe', …)` — 컨트롤러에서 셸을 실행한다",
       "명령 문자열이 로그·플레이북에 보입니다 — `lookup('env')`·파일·vault 를 쓰세요", SKILL),

    # -------------------------------------------------------------- handler (5)
    _r("handler-notify-missing", "handler", WARN, "`notify` 가 가리키는 핸들러가 없다",
       "이름 철자·역할 핸들러(`handlers/main.yml`)를 확인하세요 — 아무 일도 일어나지 않습니다", DOC),
    _r("handler-unused", "handler", NOTE, "핸들러가 있는데 아무도 notify 하지 않는다",
       "notify 이름이 빠졌거나 옛 핸들러입니다", LINT),
    _r("handler-name-missing", "handler", BLOCK, "핸들러에 `name` 이 없다",
       "이름이 없으면 notify 로 부를 수 없습니다", DOC),
    _r("handler-notify-dynamic", "handler", HOLD, "`notify` 가 변수(`{{ }}`)다",
       "실행할 때 정해지는 이름은 여기서 확인하지 못했습니다", DOC),
    _r("handler-duplicate-name", "handler", WARN, "같은 이름의 핸들러가 두 번 있다",
       "마지막 것이거나 둘 다 돕니다 — 이름을 하나로", DOC),

    # ----------------------------------------------------------- dependency (10)
    _r("dep-role-not-in-bundle", "dependency", HOLD, "역할이 이 묶음에 없다 — 안을 보지 못했다",
       "외부 컬렉션·`ansible-galaxy install` 로 받는 역할일 수 있습니다 — 설치 후 다시 재세요", YAW),
    _r("dep-role-no-meta", "dependency", WARN, "역할에 `meta/main.yml` 이 없다",
       "지원 플랫폼·저자·라이선스·최소 버전이 없습니다 — 역할의 계약입니다", SKILL),
    _r("dep-role-meta-no-platforms", "dependency", NOTE, "`meta/main.yml` 에 `platforms` 가 없다",
       "어느 OS 를 지원하는 역할인지 알 수 없습니다 — OS 조건문을 쓸 거면 특히", SKILL),
    _r("dep-role-meta-no-min-version", "dependency", NOTE, "`meta/main.yml` 에 `min_ansible_version` 이 없다",
       "지원하는 ansible-core 최소 버전을 적으세요", SKILL),
    _r("dep-role-defaults-missing", "dependency", NOTE, "역할에 `defaults/main.yml` 이 없다",
       "역할 변수를 밖에서 바꿀 기본값이 없습니다", SKILL),
    _r("dep-role-argument-specs-missing", "dependency", NOTE, "역할에 `meta/argument_specs.yml` 이 없다",
       "기본값·문서·스펙이 한곳에 있어야 바뀔 때 같이 갱신됩니다", SKILL),
    _r("dep-req-unpinned", "dependency", WARN, "`requirements.yml` 에 `version` 이 없다",
       "설치할 때마다 다른 버전이 옵니다 — 버전·커밋·태그를 고정하세요", SKILL),
    _r("dep-req-missing", "dependency", NOTE, "`requirements.yml` 이 없다",
       "외부 컬렉션·역할을 쓴다면 설치할 것을 적어 두세요", DOC),
    _r("dep-ref-missing-file", "dependency", BLOCK, "include/import/vars_files 가 가리키는 파일이 없다",
       "`import_tasks`·`include_tasks`·`import_playbook`·`vars_files` 경로를 확인하세요 — 실행이 실패합니다", DOC),
    _r("dep-ref-dynamic", "dependency", HOLD, "include 경로가 변수(`{{ }}`)다",
       "실행할 때 정해지는 파일은 여기서 확인하지 못했습니다", DOC),

    # -------------------------------------------------------------- config (8)
    _r("cfg-host-key-checking-off", "config", BLOCK, "`ansible.cfg` 에서 `host_key_checking = False`",
       "중간자 호스트를 구분하지 못합니다 — `known_hosts` 에 지문을 넣으세요", SKILL),
    _r("cfg-ssh-args-insecure", "config", BLOCK, "`StrictHostKeyChecking=no`/`UserKnownHostsFile=/dev/null`",
       "호스트 키 검증을 우회합니다 — 지문을 `known_hosts` 에 고정하세요", SKILL),
    _r("cfg-inventory-missing", "config", HOLD, "`ansible.cfg` 의 `inventory` 경로가 이 묶음에 없다",
       "실제 인벤토리를 읽지 못해 그룹·호스트 수를 확인하지 못했습니다", DOC),
    _r("cfg-vault-password-file-missing", "config", HOLD, "`vault_password_file` 이 이 묶음에 없다",
       "볼트를 풀 수 있는지·비밀 값이 암호화됐는지는 여기서 확인하지 못했습니다", YAW),
    _r("inv-root-user", "config", BLOCK, "인벤토리 호스트가 root 로 접속한다",
       "`ansible_user=root` — 일반 계정 + `become` 으로 바꾸세요", SKILL),
    _r("inv-plaintext-password", "config", BLOCK, "인벤토리에 비밀번호가 평문이다",
       "`ansible_password`·`ansible_ssh_pass`·`ansible_become_pass` — 키 인증·vault 로", SKILL),
    _r("cfg-remote-user-root", "config", BLOCK, "`ansible.cfg` 의 `remote_user` 가 root 다",
       "일반 계정 + `become` 으로 바꾸세요", SKILL),
    _r("cfg-missing", "config", NOTE, "`ansible.cfg` 가 이 묶음에 없다",
       "기본 설정으로 실행됩니다 — `host_key_checking`·`inventory`·`roles_path` 를 명시하는 것이 좋습니다", DOC),

    # ----------------------------------------------------------- sensitive (11)
    _r("sens-sshd", "sensitive", NOTE, "SSH 설정·키를 건드린다 (고민감)",
       "원격 접속이 끊기면 다시 못 들어갈 수 있습니다 — `--check --diff`·다른 세션 유지·롤백 준비", SKILL),
    _r("sens-sudo", "sensitive", NOTE, "sudo 권한을 건드린다 (고민감)",
       "sudoers 는 `visudo -cf` 로 검증하고 백업·복구 경로를 남기세요", SKILL),
    _r("sens-auth", "sensitive", NOTE, "인증·계정 파일을 건드린다 (고민감)",
       "PAM·shadow·passwd 를 바꾸면 로그인이 막힐 수 있습니다 — 콘솔 접근을 확보하세요", SKILL),
    _r("sens-audit", "sensitive", NOTE, "감사 설정을 건드린다 (고민감)",
       "감사 규칙이 깨지면 기록이 끊깁니다 — 규칙 문법을 미리 검사하세요", SKILL),
    _r("sens-mac", "sensitive", NOTE, "SELinux·AppArmor 를 건드린다 (고민감)",
       "정책 변경은 서비스 거부로 이어집니다 — enforcing/permissive 와 로그를 먼저 보세요", SKILL),
    _r("sens-firewall", "sensitive", NOTE, "방화벽을 건드린다 (고민감)",
       "규칙 순서·기본 정책이 자기 SSH 를 끊을 수 있습니다 — 원격 세션을 유지하세요", SKILL),
    _r("sens-mount", "sensitive", NOTE, "마운트·디스크를 건드린다 (고민감)",
       "fstab 실수는 부팅 불가로 이어집니다 — `mount -a` 검증·백업", SKILL),
    _r("sens-sysctl", "sensitive", NOTE, "커널 파라미터·모듈을 건드린다 (고민감)",
       "네트워크·메모리 동작이 바뀝니다 — 이전 값을 기록하세요", SKILL),
    _r("sens-systemd", "sensitive", NOTE, "서비스·유닛을 건드린다 (고민감)",
       "재시작으로 서비스가 끊깁니다 — `daemon-reload`·`--check`·롤백", SKILL),
    _r("sens-cron", "sensitive", NOTE, "예약 작업을 건드린다 (고민감)",
       "기존 crontab 을 덮어쓰지 않았는지, `name` 이 있는지 확인하세요", SKILL),
    _r("sens-kernel", "sensitive", NOTE, "커널·부트를 건드린다 (고민감)",
       "부팅이 안 될 수 있습니다 — grub·initramfs 백업과 콘솔 접근", SKILL),
]

RULES: dict[str, Rule] = {rule.id: rule for rule in _ALL}
assert len(RULES) == len(_ALL), "규칙 id 중복"


def severity_counts(rules: dict[str, Rule] | None = None) -> dict[str, int]:
    rules = rules or RULES
    return {sev: sum(1 for r in rules.values() if r.severity == sev) for sev in (BLOCK, WARN, NOTE, HOLD)}


def catalog_lines(area: str | None = None) -> list[str]:
    lines: list[str] = []
    for area_name in ([area] if area else AREA_ORDER):
        items = [r for r in _ALL if r.area == area_name]
        lines.append(f"── {AREA_KO[area_name]} {area_name} ({len(items)})")
        for r in items:
            lines.append(f"  [{r.severity:5s}] {r.id} — {r.title}")
    c = severity_counts()
    lines.append(f"합계 {len(RULES)}종 · 막음 {c[BLOCK]} · 주의 {c[WARN]} · 참고 {c[NOTE]} · 확인 {c[HOLD]}")
    return lines
