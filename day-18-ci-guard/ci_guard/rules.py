"""규칙 — 워크플로를 올리기 전에 '이 워크플로가 무엇을 할 수 있는지' 센다.

규칙마다 네 가지를 함께 적는다.
  · lesson    — 왜 문제인가 (화면에는 잘 돌아가는데 무엇이 열리는가)
  · fine_when — 문제가 아닌 때 (오탐을 줄이려고)
  · fix       — 무엇을 바꾸면 되는가 (자동으로 바꾸는 것은 fix.py 뿐)
  · severity  — block(막음) · warn(주의) · info(참고)

여기서는 파일을 고치지 않는다. 세기만 한다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from . import perms as permsmod
from . import refs as refsmod
from . import shell as shellmod
from .model import Job, Step, Workflow
from .parse import KNOWN_EVENTS
from .refs import ActionRef

SEVERITY_WEIGHT = {"block": 25, "warn": 8, "info": 2}
SEVERITY_ORDER = {"block": 0, "warn": 1, "info": 2}
DOMAINS = {
    "트리거": "무엇이 이 워크플로를 깨우나",
    "권한": "GITHUB_TOKEN 이 무엇을 할 수 있나",
    "공급": "액션을 어디서 얼마나 고정해 부르나",
    "주입": "남의 글자가 셸·환경변수로 들어가나",
    "셸": "셸을 쓰는 습관",
    "시크릿": "시크릿이 어디로 가나",
    "산출물": "산출물·캐시로 무엇이 새나",
    "러너": "어느 기계에서 도나",
    "형식": "읽히는가, 겹치지 않는가",
}

KNOWN_RUNNERS = ("ubuntu-", "windows-", "macos-", "self-hosted", "linux", "x86_64", "arm")
DEPLOY_WORDS = re.compile(r"deploy|release|publish|deploy|배포|릴리스|퍼블리시|upload-pages|gh-pages", re.I)

HARDCODED = [
    (re.compile(r"\bghp_[A-Za-z0-9]{20,}"), "GitHub 개인 액세스 토큰(ghp_)"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), "GitHub fine-grained 토큰"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "AWS 액세스 키"),
    (re.compile(r"\bsk-[A-Za-z0-9]{20,}"), "OpenAI 형식 키"),
    (re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"), "Slack 토큰"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"), "Google API 키"),
    (re.compile(r"\bglpat-[A-Za-z0-9_\-]{16,}"), "GitLab 토큰"),
    (re.compile(r"\bnpm_[A-Za-z0-9]{30,}"), "npm 토큰"),
]


@dataclass(frozen=True)
class Rule:
    id: str
    domain: str
    severity: str
    title: str
    lesson: str
    fine_when: str
    fix: str

    @property
    def weight(self) -> int:
        return SEVERITY_WEIGHT[self.severity]


@dataclass
class Finding:
    rule: Rule
    where: str
    detail: str
    sample: str = ""
    line: int = 0
    override: str = ""

    @property
    def severity(self) -> str:
        return self.override or self.rule.severity

    @property
    def domain(self) -> str:
        return self.rule.domain


def _r(rid, domain, severity, title, lesson, fine_when, fix) -> Rule:
    return Rule(rid, domain, severity, title, lesson, fine_when, fix)


CATALOG: tuple[Rule, ...] = (
    # ── 트리거 ────────────────────────────────────────────────────────
    _r("pr-target", "트리거", "block", "pull_request_target 으로 돕니다",
       "이 트리거는 PR 의 코드가 아니라 base 브랜치에서 돌지만, 시크릿과 쓰기 토큰을 그대로 들고 돕니다. "
       "PR 을 올린 사람이 코드를 고칠 수 있는 자리입니다.",
       "PR 머리를 체크아웃하지 않고, 시크릿도 쓰지 않고, 권한을 read 로 줄였을 때.",
       "정말 필요한 경우가 아니면 pull_request 로 바꾸고, 필요하면 권한을 read 로 줄입니다."),
    _r("pr-target-secrets", "트리거", "block", "PR 한 번에 시크릿이 보입니다",
       "pull_request_target + 시크릿 조합은 '누구나 PR 을 올려 시크릿을 읽는 코드를 돌린다'와 같습니다. "
       "포크 PR 에도 base 저장소의 시크릿이 전달됩니다.",
       "pull_request_target 인데 시크릿을 하나도 쓰지 않을 때.",
       "시크릿을 job 의 environment 로 옮기고 승인 절차를 걸거나, 트리거를 pull_request 로 바꿉니다."),
    _r("pr-target-head", "트리거", "block", "PR 머리를 그대로 받아 옵니다",
       "pull_request_target 에서 PR 의 head 를 체크아웃하면 남의 코드가 시크릿을 든 러너에서 실행됩니다. "
       "'pwn request' 라고 부르는 형태입니다.",
       "base 브랜치를 체크아웃하거나, PR 머리를 받아도 코드를 실행하지 않을 때.",
       "checkout 의 ref 에서 PR head 를 빼고, 꼭 필요하면 권한 read + 시크릿 없이 별도 잡에서 돌립니다."),
    _r("workflow-run-chain", "트리거", "warn", "workflow_run 으로 이어 달립니다",
       "workflow_run 은 앞 워크플로가 끝난 뒤 시크릿과 쓰기 토큰으로 돕니다. 앞 워크플로를 돌린 사람이 "
       "남긴 산출물을 그대로 믿으면 그 사람이 뒷단을 조종합니다.",
       "workflow_run 이벤트 값을 셸에 넣지 않고, 산출물도 내려받지 않을 때.",
       "앞 워크플로의 산출물은 '믿지 않는 입력'으로 다루고, 내려받은 뒤 검증 없이 실행하지 않습니다."),
    _r("issue-comment-shell", "트리거", "warn", "댓글로 셸을 부릅니다",
       "issue_comment 로 워크플로를 깨우면 누구나 댓글로 CI 를 돌립니다. 댓글 본문을 셸에 넣으면 "
       "그대로 명령이 됩니다.",
       "댓글 작성자를 검사하고, 본문은 env 로만 넘길 때.",
       "job 의 if 에 작성자·권한 검사를 넣고, 본문은 env 로 넘겨 인용해서 씁니다."),
    _r("deploy-no-concurrency", "트리거", "info", "배포에 동시성 잠금이 없습니다",
       "동시에 두 번 배포가 돌면 나중 것이 앞 것을 덮거나, 반쯤 올라간 상태가 남습니다.",
       "concurrency 를 잡거나 워크플로에 걸었을 때.",
       "concurrency: {group: deploy-${{ github.ref }}, cancel-in-progress: false} 를 답니다."),
    _r("unknown-trigger", "트리거", "warn", "모르는 트리거 이름",
       "오타가 난 트리거는 조용히 무시됩니다 — 워크플로가 한 번도 안 도는데 화면에는 초록으로 보입니다.",
       "트리거 이름이 GitHub 이 아는 것일 때.",
       "이름을 고칩니다(예: pull-request → pull_request)."),
    # ── 권한 ─────────────────────────────────────────────────────────
    _r("permissions-missing", "권한", "warn", "권한을 적지 않았습니다",
       "permissions 를 적지 않으면 저장소 설정의 기본값을 씁니다. 오래된 저장소는 write-all 입니다 — "
       "워크플로마다 필요한 만큼만 주는 것이 안전합니다.",
       "워크플로나 잡에 permissions 를 적었을 때.",
       "맨 위에 permissions: {contents: read} 를 적고, 필요한 잡에만 더 줍니다."),
    _r("permissions-write-all", "권한", "block", "write-all",
       "write-all 은 이 워크플로가 저장소의 거의 모든 것을 바꿀 수 있다는 뜻입니다. "
       "액션 하나가 뚫리면 저장소 전체가 뚫립니다.",
       "정말로 모든 권한이 필요할 때(거의 없습니다).",
       "쓰는 것이 있으면 그 권한만 적습니다 — 대개 contents: read 면 충분합니다."),
    _r("permissions-unknown-scope", "권한", "warn", "없는 권한 이름",
       "없는 이름(예: contnets)은 조용히 무시됩니다. 의도한 권한이 안 붙어 잡이 실패하거나, "
       "반대로 필요한 줄 알고 넣었는데 아무 효과가 없습니다.",
       "모든 이름이 GitHub 이 아는 스코프일 때.",
       "스코프 이름을 고칩니다."),
    _r("permissions-invalid-value", "권한", "block", "read/write/none 이 아닌 값",
       "권한 값은 read·write·none 셋뿐입니다. 다른 값을 쓰면 워크플로가 시작되지 않거나 무시됩니다.",
       "값이 read·write·none 일 때.",
       "값을 read 또는 write 로 고칩니다."),
    _r("permission-typo", "권한", "warn", "`permissions` 가 아닌 키",
       "permission 처럼 한 글자 틀린 키는 무시됩니다 — 권한을 적었다고 생각하지만 적용되지 않습니다.",
       "키 이름이 permissions 일 때.",
       "키 이름을 permissions 로 고칩니다."),
    _r("contents-write-on-pr", "권한", "warn", "PR 에서 쓰기 권한",
       "PR 이벤트에 contents: write 를 주면 남의 PR 이 저장소에 커밋·태그를 만들 수 있는 경로가 열립니다.",
       "push 처럼 신뢰된 이벤트에서만 쓰기 권한을 줄 때.",
       "PR 잡은 contents: read 로 두고, 쓰기는 별도 잡·이벤트로 나눕니다."),
    _r("id-token-unused", "권한", "info", "id-token: write 인데 OIDC 를 안 씁니다",
       "id-token 은 클라우드에 열쇠 없이 로그인할 때 씁니다. 쓰지 않는다면 필요 없는 권한입니다.",
       "configure-aws-credentials·google-github-actions/auth·sigstore 같은 액션을 쓸 때.",
       "id-token: write 를 지웁니다."),
    _r("actions-write-on-pr", "권한", "warn", "actions: write + PR",
       "actions: write 는 다른 워크플로를 지우거나 다시 돌릴 수 있습니다. "
       "PR 이벤트와 같이 있으면 캐시·아티팩트를 건드리는 경로가 열립니다.",
       "PR 이벤트가 아니거나, 정말 워크플로를 조작해야 할 때.",
       "actions: read 로 줄이고, 조작은 별도 워크플로로 뺍니다."),
    # ── 공급 ─────────────────────────────────────────────────────────
    _r("unpinned-tag", "공급", "warn", "태그로 고정 (@v4)",
       "태그는 옮겨질 수 있습니다. 액션 저장소가 뚫리면 같은 v4 태그가 다른 커밋을 가리키게 만들 수 있고, "
       "다음 실행부터 그 코드가 돕니다.",
       "40자리 커밋 SHA 로 고정했을 때.",
       "커밋 SHA 40자리로 고정하고, 갱신은 Dependabot 에 맡깁니다."),
    _r("unpinned-branch", "공급", "warn", "브랜치·짧은 SHA 로 고정",
       "@main 같은 브랜치는 주인 마음대로 바뀝니다. 짧은 SHA 도 저장소가 커지면 겹칠 수 있습니다.",
       "40자리 SHA 이거나, 이 저장소 안의 액션(./)일 때.",
       "40자리 커밋 SHA 로 고정합니다."),
    _r("unpinned-docker", "공급", "warn", "docker:// 에 다이제스트가 없습니다",
       "이미지 태그는 다시 올릴 수 있습니다. 다이제스트(@sha256:)만 내용을 고정합니다.",
       "docker://image@sha256:… 처럼 다이제스트를 붙였을 때.",
       "다이제스트를 붙입니다: docker://alpine@sha256:…"),
    _r("docker-latest", "공급", "warn", "이미지에 태그가 없거나 :latest",
       "태그 없는 이미지와 :latest 는 실행할 때마다 다른 이미지일 수 있습니다.",
       "버전 태그나 다이제스트를 붙였을 때.",
       "버전 태그 + 다이제스트로 고정합니다."),
    _r("unknown-owner", "공급", "info", "낯선 곳의 액션",
       "공식 조직(actions·github·docker 등) 밖의 액션은 관리 주체가 다릅니다. 나쁘다는 뜻은 아니지만, "
       "고정하지 않으면 그 조직의 사정이 곧 내 CI 의 사정이 됩니다.",
       "공식 조직의 액션이거나 SHA 로 고정했을 때.",
       "SHA 로 고정하고, 처음 보는 액션이면 코드를 한 번 읽어 봅니다."),
    _r("typosquat", "공급", "block", "유명 액션과 한 글자 차이",
       "actons/checkout 처럼 한 글자 다른 이름은 사람이 눈으로 넘기기 쉽습니다. "
       "그런 이름으로 배포되면 CI 가 그 코드를 내 권한으로 실행합니다.",
       "이름이 실제 액션과 정확히 같을 때.",
       "이름을 확인하고, 의도한 액션이 맞는지 주소를 직접 열어 봅니다."),
    _r("local-action-missing", "공급", "block", "이 저장소에 없는 액션을 부릅니다",
       "uses: ./경로 가 실제로 없으면 워크플로가 시작하자마자 실패합니다.",
       "그 경로에 action.yml 이 있을 때, 또는 저장소 루트를 몰라 확인할 수 없을 때.",
       "경로를 고치거나 action.yml 을 추가합니다."),
    _r("reusable-mutable", "공급", "warn", "재사용 워크플로를 브랜치로 부릅니다",
       "재사용 워크플로도 액션과 같습니다 — 브랜치로 부르면 그 브랜치가 바뀔 때 내 CI 가 바뀝니다.",
       "SHA 로 고정했을 때.",
       "SHA 로 고정합니다."),
    _r("action-version-drift", "공급", "info", "같은 액션, 다른 버전",
       "한 저장소 안에서 같은 액션을 다른 버전으로 부르면 동작이 갈립니다. "
       "디버깅할 때 '어느 버전이 도는지'를 매번 확인해야 합니다.",
       "모든 워크플로가 같은 ref 를 쓸 때.",
       "버전을 하나로 맞춥니다."),
    _r("deprecated-action", "공급", "info", "오래된 액션 메이저",
       "오래된 메이저는 러너의 Node 버전이 올라가며 경고가 나고, 결국 멈춥니다.",
       "최신 메이저를 쓸 때.",
       "최신 메이저로 올립니다(동작이 바뀌는 경우가 있으니 릴리스 노트를 봅니다)."),
    _r("uses-expression", "공급", "block", "uses 에 표현식",
       "uses 에는 ${{ }} 를 쓸 수 없습니다. 실행되지 않거나 잡이 실패합니다.",
       "uses 가 고정된 글자일 때.",
       "부를 액션·워크플로를 글자로 적습니다."),
    _r("uses-invalid", "공급", "block", "읽을 수 없는 uses",
       "`owner/repo@ref` 도, 이 저장소의 `./경로`·`$/경로` 도 아니면 그 단계는 실행되지 않습니다.",
       "형식이 맞을 때.",
       "`owner/repo@ref` 또는 `./경로` 로 고칩니다."),
    # ── 주입 ─────────────────────────────────────────────────────────
    _r("inject-title", "주입", "block", "제목이 셸로 들어갑니다",
       "PR·이슈 제목은 누구나 쓸 수 있고, `${{ }}` 는 셸이 보기 전에 글자로 바뀝니다. "
       "제목에 $(...) 를 넣으면 그대로 실행됩니다 — 따옴표로는 막지 못합니다.",
       "제목을 env 로 넘겨 \"$TITLE\" 처럼 변수로 쓸 때(따옴표 안 변수는 명령이 되지 않습니다).",
       "env: TITLE: ${{ github.event.pull_request.title }} 로 넘기고 \"$TITLE\" 로 씁니다."),
    _r("inject-body", "주입", "block", "본문·코멘트가 셸로 들어갑니다",
       "본문·코멘트·커밋 메시지는 남이 쓰는 글자입니다. 셸에 그대로 닿으면 명령이 됩니다.",
       "env 로 넘겨 변수로만 쓸 때.",
       "env 로 넘기고 인용해서 씁니다."),
    _r("inject-branch", "주입", "block", "브랜치 이름이 셸로 들어갑니다",
       "브랜치 이름은 PR 을 만든 사람이 정합니다. `git checkout ${{ github.head_ref }}` 는 "
       "이름 안의 $(...) 를 실행합니다.",
       "env 로 넘기고 인용해서 쓸 때.",
       "env 로 넘기고 \"$BRANCH\" 로 씁니다."),
    _r("inject-dispatch", "주입", "warn", "repository_dispatch 값이 셸로",
       "client_payload 는 토큰을 가진 누구나 원하는 값으로 보낼 수 있습니다.",
       "payload 를 셸에 넣지 않을 때.",
       "payload 는 env 로 넘기고, 꼭 필요하면 값의 모양을 먼저 검사합니다."),
    _r("inject-inputs", "주입", "warn", "입력값이 셸로",
       "workflow_dispatch 입력은 저장소 권한이 있는 사람만 넣을 수 있지만, workflow_call 이면 "
       "다른 저장소가 값을 정합니다. 그 값을 셸에 바로 넣으면 주입입니다.",
       "입력을 env 로 넘겨 변수로 쓸 때.",
       "env 로 넘기고 인용해서 씁니다."),
    _r("inject-matrix", "주입", "warn", "행렬 값이 셸로",
       "이벤트에서 만든 행렬(fromJson(…github.event…))은 값이 남이 정합니다. 그 값이 셸에 닿으면 주입입니다.",
       "행렬 값이 저장소에 적힌 고정 목록일 때.",
       "행렬 값도 env 로 넘기고 인용합니다."),
    _r("inject-output", "주입", "info", "앞 단계 출력이 셸로",
       "steps 출력은 앞 단계가 만든 글자입니다. 그 단계가 남의 값을 담았다면 출력도 오염됩니다.",
       "출력이 이 워크플로 안에서만 만들어진 값일 때.",
       "출처를 확인하고, 인용해서 씁니다."),
    _r("inject-unquoted", "주입", "info", "따옴표 없는 표현식",
       "따옴표가 없으면 값의 공백에서 단어가 쪼개지고, 빈 값이면 인자가 사라집니다. "
       "실행이 조용히 달라집니다.",
       "표현식을 \"…\" 로 감쌌을 때.",
       "표현식을 큰따옴표로 감쌉니다."),
    _r("inject-env-file", "주입", "block", "GITHUB_ENV·GITHUB_OUTPUT 으로 남의 글자",
       "$GITHUB_ENV 에 값을 쓰면 다음 단계의 환경변수가 됩니다. 남의 글자가 줄바꿈을 품고 있으면 "
       "그 줄이 새 환경변수로 해석됩니다.",
       "쓰는 값이 저장소 안의 고정 값일 때.",
       "값을 인용하고, 여러 줄이면 구분자를 쓰는 형식(delimiter)으로 씁니다."),
    _r("eval-untrusted", "주입", "warn", "eval 로 넘깁니다",
       "eval 은 글자를 다시 명령으로 해석합니다. 남의 값이 한 번이라도 닿으면 주입입니다.",
       "eval 에 저장소 안의 고정 글자만 넣을 때.",
       "eval 을 없애고, 필요한 처리는 인자로 넘깁니다."),
    _r("env-taint", "주입", "warn", "오염된 환경변수를 셸에서 씁니다",
       "env 값에 남의 값이 담겼는데 셸에서 $VAR 로 쓰면, 셸은 그 값을 명령으로 해석하지 않지만 "
       "값 안의 줄바꿈·공백으로 다음 명령을 만들 수 있습니다(특히 인용이 없을 때).",
       "변수 값을 큰따옴표로 감쌌을 때.",
       "큰따옴표로 감싸고, 값의 모양을 검사합니다."),
    # ── 셸 ───────────────────────────────────────────────────────────
    _r("curl-pipe-shell", "셸", "warn", "curl | bash",
       "내려받은 글자를 그대로 셸에 넘기면, 그 순간 무엇이 실행되는지는 서버가 정합니다.",
       "내려받은 파일의 체크섬·서명을 먼저 확인할 때.",
       "내려받아 파일로 저장하고 체크섬을 확인한 뒤 실행합니다."),
    _r("secret-echo", "셸", "block", "시크릿을 화면에",
       "echo 로 시크릿을 찍으면 로그에 남습니다. GitHub 은 등록된 시크릿을 가리지만, "
       "가공된 값(자르기·base64)은 가려지지 않습니다.",
       "시크릿을 파일에 쓰되 로그로 내보내지 않을 때.",
       "echo 를 지우고, 필요하면 길이만 찍습니다."),
    _r("trace-with-secrets", "셸", "warn", "set -x + 시크릿",
       "set -x 는 실행하는 명령을 전부 로그에 남깁니다. 그 줄에 시크릿이 있으면 같이 남습니다.",
       "시크릿을 쓰는 단계에서 set -x 를 쓰지 않을 때.",
       "set -x 를 시크릿 앞에서 끄고(set +x), 뒤에서 다시 켭니다."),
    _r("pipefail-missing", "셸", "info", "기본 셸에는 pipefail 이 없습니다",
       "기본 셸은 bash -e 지만 pipefail 은 아닙니다. `curl … | tar …` 에서 앞이 실패해도 "
       "뒤가 성공하면 단계는 성공합니다.",
       "shell: bash 를 적었거나(bash -eo pipefail), 스크립트에 set -o pipefail 이 있을 때.",
       "shell: bash 를 적거나, 스크립트 맨 위에 set -o pipefail 을 넣습니다."),
    _r("continue-on-error-deploy", "셸", "warn", "배포 실패를 넘깁니다",
       "continue-on-error: true 는 그 단계가 실패해도 워크플로를 성공으로 만듭니다. "
       "배포 단계에 붙으면 '초록인데 안 올라간' 상태가 됩니다.",
       "검사·알림처럼 실패해도 되는 단계일 때.",
       "배포 단계에서는 지웁니다."),
    # ── 시크릿 ───────────────────────────────────────────────────────
    _r("secrets-inherit", "시크릿", "warn", "secrets: inherit",
       "부르는 쪽의 시크릿을 전부 넘깁니다. 재사용 워크플로가 무엇을 쓰는지 셀 수 없게 됩니다.",
       "필요한 시크릿만 이름으로 넘길 때.",
       "secrets: {NAME: ${{ secrets.NAME }}} 처럼 필요한 것만 넘깁니다."),
    _r("secret-in-if", "시크릿", "warn", "if 에 secrets",
       "if 안에서는 secrets 를 직접 쓸 수 없습니다. 조용히 빈 값이 되어 조건이 늘 거짓이 됩니다.",
       "env 로 옮긴 값을 if 에서 쓸 때(env.X != '').",
       "잡의 env 로 옮기고 if: env.TOKEN != '' 로 씁니다."),
    _r("hardcoded-credential", "시크릿", "block", "파일에 박힌 열쇠",
       "토큰을 파일에 적으면 저장소를 보는 누구나(포크·미러·봇 포함) 그 토큰을 씁니다. "
       "지워도 커밋 기록에 남습니다.",
       "값이 ${{ secrets.… }} 일 때.",
       "시크릿으로 옮기고, 이미 커밋했다면 그 토큰을 폐기·재발급합니다."),
    _r("private-key-literal", "시크릿", "block", "개인 키 블록",
       "PRIVATE KEY 블록은 그 자체로 열쇠입니다. 지워도 기록에 남습니다.",
       "키를 시크릿으로 받아 파일로 만들 때.",
       "키를 폐기하고 시크릿으로 옮깁니다."),
    _r("secrets-in-pr", "시크릿", "warn", "PR 잡에 시크릿",
       "포크에서 온 PR 에는 시크릿이 전달되지 않습니다. 그래서 이 단계는 조용히 빈 값으로 돕니다. "
       "반대로 pull_request_target 으로 바꾸면 그때는 시크릿이 전달되어 위험해집니다.",
       "같은 저장소의 브랜치 PR 만 받을 때.",
       "PR 검사는 시크릿 없이 돌리고, 시크릿이 필요한 일은 머지 뒤 push 에서 합니다."),
    _r("overprovisioned-secrets", "시크릿", "warn", "모든 시크릿을 넘깁니다",
       "toJSON(secrets) 로 전부 넘기면 그 단계·스크립트가 무엇이든 읽을 수 있게 됩니다.",
       "필요한 시크릿만 이름으로 넘길 때.",
       "쓰는 시크릿만 골라 넘깁니다."),
    # ── 산출물·캐시 ───────────────────────────────────────────────────
    _r("artifact-git", "산출물", "warn", ".git 을 산출물로 올립니다",
       "체크아웃은 토큰을 .git/config 에 남깁니다. 그 폴더를 산출물로 올리면 토큰이 산출물에 들어갑니다.",
       "persist-credentials: false 로 체크아웃했거나, 경로가 .git 을 포함하지 않을 때.",
       "checkout 에 persist-credentials: false 를 넣고, 산출물 경로를 좁힙니다."),
    _r("checkout-persist", "산출물", "warn", "체크아웃이 토큰을 남깁니다",
       "checkout 은 기본으로 토큰을 .git/config 에 남깁니다. 이어서 남의 코드를 실행하면 그 토큰을 읽을 수 있습니다.",
       "persist-credentials: false 를 적었을 때.",
       "persist-credentials: false 를 넣습니다."),
    _r("cache-in-pr-target", "산출물", "warn", "캐시를 남의 PR 이 채울 수 있습니다",
       "pull_request_target·workflow_run 에서 캐시를 쓰면, 앞선 실행이 심어 둔 캐시를 다음 실행이 받습니다. "
       "빌드 캐시에 코드를 섞어 두는 공격이 여기서 나옵니다.",
       "신뢰된 이벤트(push)에서만 캐시를 쓸 때.",
       "PR 에서는 캐시를 읽기만 하고, 쓰기는 기본 브랜치에서만 합니다."),
    _r("artifact-name-expr", "산출물", "info", "산출물 이름이 이벤트 값으로 바뀝니다",
       "이름에 남의 값이 들어가면 이름이 매번 달라져 받는 쪽이 못 찾거나, 경로 문자(../)가 섞입니다.",
       "이름이 고정 글자일 때.",
       "이름을 고정하거나, 값의 모양을 검사합니다."),
    # ── 러너 ─────────────────────────────────────────────────────────
    _r("self-hosted", "러너", "warn", "self-hosted 러너",
       "공용 저장소에서 self-hosted 러너를 쓰면, PR 을 올린 사람의 코드가 내 기계에서 돕니다. "
       "러너는 다음 실행을 위해 살아 있습니다.",
       "비공개 저장소에서, 신뢰된 사람만 PR 을 올릴 때.",
       "공용 저장소에서는 GitHub 호스팅 러너를 쓰고, self-hosted 는 신뢰 경계 안에서만 씁니다."),
    _r("runs-on-unknown", "러너", "info", "모르는 러너 라벨",
       "없는 라벨을 쓰면 잡이 영원히 대기합니다(실패도 아니어서 알기 어렵습니다).",
       "ubuntu-·windows-·macos- 처럼 아는 라벨이거나 표현식일 때.",
       "라벨 이름을 확인합니다."),
    _r("timeout-missing", "러너", "info", "시간 제한이 없습니다",
       "기본 제한은 6시간입니다. 멈춘 잡 하나가 그만큼 분을 씁니다.",
       "timeout-minutes 를 적었을 때.",
       "timeout-minutes: 15 처럼 잡마다 적습니다."),
    # ── 형식 ─────────────────────────────────────────────────────────
    _r("unparsable", "형식", "block", "워크플로로 읽을 수 없습니다",
       "YAML 이 깨졌거나 최상위가 사전이 아니면 GitHub 은 워크플로를 아예 만들지 않습니다. "
       "화면에는 아무 표시도 안 납니다.",
       "정상적으로 읽혔을 때.",
       "오류에 적힌 줄을 고칩니다."),
    _r("duplicate-key", "형식", "block", "같은 키가 두 번",
       "YAML 은 뒤엣것이 이깁니다. permissions 를 두 번 적으면 앞의 것이 조용히 사라집니다 — "
       "읽는 사람은 앞의 것을 보고 판단합니다.",
       "키가 한 번만 나올 때.",
       "하나로 합칩니다."),
    _r("multi-document", "형식", "warn", "문서가 여러 개",
       "워크플로 파일은 문서 하나여야 합니다. --- 뒤의 내용은 GitHub 이 읽지 않습니다.",
       "문서가 하나일 때.",
       "--- 로 나눈 부분을 다른 파일로 옮깁니다."),
    _r("empty-workflow", "형식", "block", "잡이 없습니다",
       "jobs 가 없으면 워크플로가 만들어지지 않거나, 호출만 되고 아무 일도 안 합니다.",
       "잡이 하나 이상 있을 때.",
       "jobs 를 채웁니다."),
    _r("needs-unknown", "형식", "block", "없는 잡을 기다립니다",
       "needs 에 적은 잡이 없으면 그 잡은 영원히 시작되지 않습니다.",
       "needs 가 모두 실제 잡일 때.",
       "이름을 고칩니다."),
    _r("duplicate-step-id", "형식", "warn", "단계 id 가 겹칩니다",
       "같은 id 가 두 번이면 outputs 가 뒤엣것으로 덮여, 앞 단계 결과를 못 찾습니다.",
       "id 가 겹치지 않을 때.",
       "id 를 다르게 붙입니다."),
)

BY_ID: dict[str, Rule] = {rule.id: rule for rule in CATALOG}


@dataclass
class Options:
    """판정에 영향을 주는 바깥 사실 — 파일만 봐서는 알 수 없는 것."""

    public_repo: bool = False
    ignore: tuple[str, ...] = ()
    allow_unpinned: tuple[str, ...] = ()
    root: Path | None = None


def catalog_rows() -> list[dict[str, str]]:
    return [
        {"id": r.id, "domain": r.domain, "severity": r.severity, "title": r.title,
         "lesson": r.lesson, "fine_when": r.fine_when, "fix": r.fix}
        for r in CATALOG
    ]


# ── 도우미 ──────────────────────────────────────────────────────────
def _steps(workflow: Workflow) -> Iterator[tuple[Job, Step]]:
    for job in workflow.jobs.values():
        for step in job.steps:
            yield job, step


def _action_steps(workflow: Workflow) -> Iterator[tuple[Job, Step, ActionRef]]:
    for job, step in _steps(workflow):
        if step.uses:
            yield job, step, refsmod.parse_uses(step.uses)


def _all_permission_maps(workflow: Workflow) -> Iterator[tuple[str, Any, int]]:
    yield "워크플로", workflow.permissions, workflow.line_of("permissions")
    for job in workflow.jobs.values():
        if job.permissions is not None:
            yield f"잡 {job.id}", job.permissions, workflow.line_of(f"jobs.{job.id}.permissions", job.line)


def _looks_like_repo(root: Path) -> bool:
    """저장소 루트인가 — 아니면 './액션' 이 없는 것이 당연하다 (코퍼스 폴더 등)."""
    return (root / ".github").is_dir() or (root / ".git").exists()


def _matrix_untrusted(job: Job) -> str:
    """행렬 값이 남이 정하는 것인가 (fromJson(github.event…)·inputs…)."""
    def walk(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for item in value.values():
                yield from walk(item)
        elif isinstance(value, list):
            for item in value:
                yield from walk(item)

    for text in walk(job.strategy):
        for site in shellmod.scan(text):
            if site.category in {"title", "body", "branch", "dispatch", "input", "event", "unknown"}:
                return site.code or site.expr
    return ""


def _is_deploy(text: str) -> bool:
    return bool(DEPLOY_WORDS.search(text or ""))


def _permission(perms: Any, scope: str) -> str:
    if isinstance(perms, dict):
        return str(perms.get(scope, ""))
    return ""


def _writes(perms: Any, scope: str) -> bool:
    return _permission(perms, scope) == "write"


def _env_chain(workflow: Workflow, job: Job, step: Step | None = None) -> dict[str, Any]:
    chain: dict[str, Any] = {}
    chain.update(workflow.env or {})
    chain.update(job.env or {})
    if step is not None:
        chain.update(step.env or {})
    return chain


# ── 규칙 실행 ───────────────────────────────────────────────────────
def evaluate(workflow: Workflow, options: Options | None = None) -> list[Finding]:
    options = options or Options()
    root = options.root or workflow.root
    findings: list[Finding] = []

    def add(rid: str, where: str, detail: str, sample: str = "", line: int = 0,
            severity: str = "") -> None:
        if rid in options.ignore:
            return
        rule = BY_ID[rid]
        findings.append(Finding(rule=rule, where=where, detail=detail, sample=sample,
                                line=line or 1, override=severity))

    events = workflow.events

    # ── 형식 ────────────────────────────────────────────────────────
    if workflow.parse_error:
        add("unparsable", workflow.filename(), workflow.parse_error, "", 1)
        return findings
    if not workflow.jobs:
        add("empty-workflow", workflow.filename(), "jobs 가 비어 있습니다", "", 1)
    if workflow.documents > 1:
        add("multi-document", workflow.filename(), f"문서 {workflow.documents}개", "", 1)
    for parent, key, line in workflow.dup_keys:
        add("duplicate-key", parent or "(최상위)", f"'{key}' 가 두 번 나옵니다", "", line)
    for job in workflow.jobs.values():
        for need in job.needs:
            if need not in workflow.jobs:
                add("needs-unknown", f"잡 {job.id}", f"needs: {need} — 그런 잡이 없습니다",
                    "", workflow.line_of(f"jobs.{job.id}.needs", job.line))
        seen: dict[str, int] = {}
        for step in job.steps:
            if step.id:
                if step.id in seen:
                    add("duplicate-step-id", f"잡 {job.id}", f"id: {step.id} 가 겹칩니다",
                        "", step.line)
                seen[step.id] = step.index

    # ── 트리거 ──────────────────────────────────────────────────────
    for name in workflow.triggers:
        if name not in KNOWN_EVENTS:
            add("unknown-trigger", "on", f"'{name}'" + (" (오타?)" if name.replace("-", "_") in KNOWN_EVENTS else ""),
                "", workflow.line_of(f"on.{name}", workflow.line_of("on")))
    if "pull_request_target" in events:
        add("pr-target", "on", "pull_request_target", "", workflow.line_of("on.pull_request_target", workflow.line_of("on")))
        secrets = workflow.secret_refs()
        if secrets:
            names = sorted({name for _, name in secrets})[:4]
            add("pr-target-secrets", "on", f"시크릿 {len(secrets)}곳: " + ", ".join(names),
                "", workflow.line_of("on.pull_request_target", workflow.line_of("on")))
        for job, step, ref in _action_steps(workflow):
            if "checkout" not in ref.name.lower():
                continue
            ref_value = str(step.with_.get("ref", ""))
            if "pull_request" in ref_value or "head_ref" in ref_value:
                add("pr-target-head", f"잡 {job.id} · 단계 {step.index + 1}", f"ref: {ref_value}",
                    "", step.line)
    if "workflow_run" in events:
        artifact = sum(1 for _, step, ref in _action_steps(workflow)
                       if "download-artifact" in ref.name)
        secrets = len(workflow.secret_refs())
        add("workflow-run-chain", "on", f"시크릿 {secrets}곳 · 산출물 내려받기 {artifact}단계",
            "", workflow.line_of("on.workflow_run", workflow.line_of("on")))
    if "issue_comment" in events:
        runs = sum(1 for _, step in _steps(workflow) if step.run)
        if runs:
            add("issue-comment-shell", "on", f"run 단계 {runs}개", "",
                workflow.line_of("on.issue_comment", workflow.line_of("on")))
    if workflow.concurrency is None:
        deploy_jobs = [j for j in workflow.jobs.values()
                       if _is_deploy(j.name) or _is_deploy(j.id)
                       or any(_is_deploy(s.name) for s in j.steps)]
        if deploy_jobs:
            add("deploy-no-concurrency", f"잡 {deploy_jobs[0].id}",
                "배포로 보이는 잡이 있는데 concurrency 가 없습니다", "", deploy_jobs[0].line)

    # ── 권한 ────────────────────────────────────────────────────────
    for key in workflow.extras.get("top_keys", []):
        if key == "permissions":
            continue
        if refsmod.edit_distance(key, "permissions") <= 2:
            add("permission-typo", "최상위", f"'{key}' — permissions 가 아닙니다", "",
                workflow.key_lines.get(key, 1))
    has_any_permissions = workflow.permissions is not None or any(
        job.permissions is not None for job in workflow.jobs.values())
    if not has_any_permissions:
        add("permissions-missing", workflow.filename(),
            "워크플로에도 잡에도 permissions 가 없습니다", "", 1)
    for where, value, line in _all_permission_maps(workflow):
        if isinstance(value, str):
            text = value.strip()
            if text == "write-all":
                add("permissions-write-all", where, "write-all", "", line)
            elif text != "read-all" and "${{" not in text:
                add("permissions-invalid-value", where, text, "", line)
            continue
        if isinstance(value, dict):
            for scope in permsmod.unknown_scopes(value):
                add("permissions-unknown-scope", where, f"{scope} — 그런 스코프가 없습니다",
                    "", line)
            for scope, bad in permsmod.invalid_values(value):
                add("permissions-invalid-value", where, f"{scope}: {bad}", "", line)
    if workflow.has_pr_trigger:
        top = workflow.permissions
        if _writes(top, "contents") or any(_writes(j.permissions, "contents") for j in workflow.jobs.values()):
            add("contents-write-on-pr", workflow.filename(), "contents: write", "",
                workflow.line_of("permissions", 1))
        if _writes(top, "actions") or any(_writes(j.permissions, "actions") for j in workflow.jobs.values()):
            add("actions-write-on-pr", workflow.filename(), "actions: write", "",
                workflow.line_of("permissions", 1))
    id_token_write = False
    for _, value, _ in _all_permission_maps(workflow):
        if _writes(value, "id-token"):
            id_token_write = True
    if id_token_write and not any(refsmod.is_oidc_action(step.uses) for _, step in _steps(workflow)):
        add("id-token-unused", workflow.filename(), "id-token: write", "",
            workflow.line_of("permissions", 1))

    # ── 공급 ────────────────────────────────────────────────────────
    versions: dict[str, set[str]] = {}
    for job, step, ref in _action_steps(workflow):
        where = f"잡 {job.id} · 단계 {step.index + 1}"
        if ref.kind == "expression":
            add("uses-expression", where, step.uses, "", step.line)
            continue
        if ref.kind == "invalid":
            add("uses-invalid", where, ref.raw, ref.reason, step.line)
            continue
        if ref.kind == "local":
            if root is not None and _looks_like_repo(Path(root)):
                candidate = (Path(root) / ref.subpath.lstrip("./")).resolve()
                exists = any((candidate / name).exists() for name in ("action.yml", "action.yaml"))
                if not exists:
                    add("local-action-missing", where, ref.subpath, "", step.line)
            continue
        if ref.kind == "docker":
            if ref.pin == "tag":
                add("unpinned-docker", where, ref.raw, "", step.line)
            if ref.pin == "tagless" or (ref.ref or "").lower() == "latest":
                add("docker-latest", where, ref.raw, "", step.line)
            continue
        if ref.kind != "action":
            continue
        # 액션
        versions.setdefault(ref.name, set()).add(ref.ref)
        if ref.name in options.allow_unpinned:
            continue
        pin = ref.pin
        if pin == "tag":
            add("unpinned-tag", where, f"{ref.name}@{ref.ref}", "", step.line)
        elif pin == "branch":
            add("unpinned-branch", where, f"{ref.name}@{ref.ref}", "브랜치", line=step.line)
        elif pin == "short-sha":
            add("unpinned-branch", where, f"{ref.name}@{ref.ref}", "짧은 SHA (40자리 아님)",
                line=step.line)
        if pin in {"tag", "branch", "short-sha"}:
            suspicious = refsmod.typosquat_of(ref.name, ref.owner)
            if suspicious:
                add("typosquat", where, f"{ref.name} ↔ {suspicious}", "", step.line)
            if ref.owner not in refsmod.OFFICIAL_OWNERS:
                add("unknown-owner", where, ref.name, "", step.line)
        threshold = refsmod.DEPRECATED_BELOW.get(ref.name)
        major = ref.major
        if threshold is not None and major is not None and major < threshold:
            add("deprecated-action", where, f"{ref.name}@{ref.ref} (권장 v{threshold}+)",
                "", step.line)
        if ref.name == "actions/checkout" and workflow.has_untrusted_trigger:
            persist = str(step.with_.get("persist-credentials", "")).strip().lower()
            if persist != "false":
                add("checkout-persist", where, "persist-credentials 를 적지 않았습니다",
                    "", step.line)
        if ref.name == "actions/upload-artifact":
            name_value = str(step.with_.get("name", ""))
            for site in shellmod.scan(name_value):
                if site.strong or site.category == "input":
                    add("artifact-name-expr", where, site.code, "", step.line)
                    break

    for job in workflow.jobs.values():
        if job.uses:
            ref = refsmod.parse_uses(job.uses)
            if ref.kind == "expression":
                add("uses-expression", f"잡 {job.id}", job.uses, "", job.uses_line)
            elif ref.kind == "invalid":
                add("uses-invalid", f"잡 {job.id}", job.uses, ref.reason, job.uses_line)
            elif ref.pin in {"tag", "branch", "short-sha"}:
                add("reusable-mutable", f"잡 {job.id}", job.uses, "", job.uses_line)
    for name, distinct in versions.items():
        if len(distinct) > 1:
            add("action-version-drift", name, ", ".join(sorted(distinct)),
                "", workflow.line_of("jobs", 1))

    # ── 산출물: .git 이 올라가는가 ────────────────────────────────────
    checkouts = {job.id: step for job, step, ref in _action_steps(workflow)
                 if "checkout" in ref.name.lower()}
    for job, step, ref in _action_steps(workflow):
        if "upload-artifact" not in ref.name:
            continue
        path_value = str(step.with_.get("path", ""))
        dangerous = bool(re.search(r"(^|[\s,])(\.|\./|\*\*|\$?\{\{\s*github\.workspace\s*\}\})([\s,]|$)", path_value))
        checkout = checkouts.get(job.id)
        if not checkout:
            continue
        persist = str(checkout.with_.get("persist-credentials", "")).strip().lower()
        if dangerous and persist != "false":
            add("artifact-git", f"잡 {job.id} · 단계 {step.index + 1}", f"path: {path_value}",
                "", step.line)

    # ── 캐시 ────────────────────────────────────────────────────────
    if events & {"pull_request_target", "workflow_run"}:
        for job, step, ref in _action_steps(workflow):
            if "actions/cache" == ref.name or str(step.with_.get("cache", "")).lower() in {"true", "'true'"}:
                add("cache-in-pr-target", f"잡 {job.id} · 단계 {step.index + 1}", ref.name,
                    "", step.line)

    # ── 주입 ────────────────────────────────────────────────────────
    for job, step in _steps(workflow):
        if not step.run:
            continue
        where = f"잡 {job.id} · 단계 {step.index + 1}"
        chain = _env_chain(workflow, job, step)
        tainted = shellmod.tainted_env(chain)
        for site in shellmod.scan(step.run):
            line = step.run_line + site.line_offset if "\n" in step.run else step.run_line
            if site.category in {"title", "body", "branch", "dispatch"} and site.quote != "single":
                if site.sink == "env-file":
                    add("inject-env-file", where, site.code, site.line_text, line)
                else:
                    rid = {"title": "inject-title", "body": "inject-body",
                           "branch": "inject-branch", "dispatch": "inject-dispatch"}[site.category]
                    add(rid, where, site.code, site.line_text, line,
                        severity="warn" if site.category == "dispatch" else "")
                if site.sink == "eval":
                    add("eval-untrusted", where, site.code, site.line_text, line)
            elif site.category == "input" and site.quote != "single":
                add("inject-inputs", where, site.code, site.line_text, line)
            elif site.category == "matrix" and site.quote != "single":
                source = _matrix_untrusted(job)
                if source:
                    add("inject-matrix", where, site.code, f"행렬 출처 {source}", line)
            elif site.category == "output" and site.quote != "single":
                add("inject-output", where, site.code, site.line_text, line)
            if site.quote in {"none"} and site.category in {"input", "matrix", "output", "env"}:
                add("inject-unquoted", where, site.code, site.line_text, line)
        for name, reason in tainted.items():
            used = shellmod.references(step.run, name)
            if used and shellmod.reference_quote(step.run, name) == "none":
                add("env-taint", where, f"{used} ← {name}", reason, line=step.run_line)

    # ── 셸 ──────────────────────────────────────────────────────────
    for job, step in _steps(workflow):
        if not step.run:
            continue
        where = f"잡 {job.id} · 단계 {step.index + 1}"
        text = step.run
        pipe = shellmod.curl_pipe_shell(text)
        if pipe:
            add("curl-pipe-shell", where, pipe, "", step.run_line)
        echo = shellmod.secret_echo(text)
        if echo:
            add("secret-echo", where, echo, "", step.run_line)
        if shellmod.has_set_x(text) and (
                re.search(r"\$\{\{\s*secrets\.", text) or shellmod.secret_env(_env_chain(workflow, job, step))):
            add("trace-with-secrets", where, "set -x", "", step.run_line)
        if shellmod.pipes(text) and not step.shell and not shellmod.has_pipefail(text):
            add("pipefail-missing", where, shellmod.pipes(text)[0][:60], "", step.run_line)
        if step.continue_on_error and _is_deploy(step.name or step.run[:60]):
            add("continue-on-error-deploy", where, step.name, "", step.line)

    # ── 시크릿 ──────────────────────────────────────────────────────
    for job in workflow.jobs.values():
        if isinstance(job.secrets, str) and job.secrets.strip() == "inherit":
            add("secrets-inherit", f"잡 {job.id}", "secrets: inherit", "", job.line)
        if "secrets." in (job.if_ or ""):
            add("secret-in-if", f"잡 {job.id}", job.if_, "", job.line)
        for step in job.steps:
            if "secrets." in (step.if_ or ""):
                add("secret-in-if", f"잡 {job.id} · 단계 {step.index + 1}", step.if_, "", step.line)
    for path, text in workflow.all_strings():
        if re.search(r"toJSON\s*\(\s*secrets\s*\)", text, re.IGNORECASE) or "secrets[" in text:
            add("overprovisioned-secrets", path, text[:60],
                "", workflow.lines.get(path, 1))
    if "pull_request" in events:
        secrets = workflow.secret_refs()
        if secrets:
            add("secrets-in-pr", "on", f"시크릿 {len(secrets)}곳", "",
                workflow.line_of("on.pull_request", workflow.line_of("on")))
    for index, raw in enumerate(workflow.text.splitlines(), 1):
        for pattern, label in HARDCODED:
            match = pattern.search(raw)
            if match:
                add("hardcoded-credential", f"줄 {index}", label, _mask(match.group(0)), index)
                break
        if "BEGIN" in raw and "PRIVATE KEY" in raw:
            add("private-key-literal", f"줄 {index}", raw.strip()[:60], "", index)

    # ── 러너 ────────────────────────────────────────────────────────
    for job in workflow.jobs.values():
        labels = job.runs_on
        if "self-hosted" in labels:
            add("self-hosted", f"잡 {job.id}", ", ".join(labels),
                "", job.line, severity="block" if options.public_repo else "")
        for label in labels:
            if "${{" in label or label.startswith("group:") or label in {"self-hosted"}:
                continue
            if not any(label.startswith(prefix) for prefix in KNOWN_RUNNERS):
                add("runs-on-unknown", f"잡 {job.id}", label, "", job.line)
        if job.steps and job.timeout_minutes is None:
            add("timeout-missing", f"잡 {job.id}", "timeout-minutes 없음", "", job.line)

    # 중복 제거 (같은 규칙·같은 자리·같은 내용)
    unique: list[Finding] = []
    seen: set[tuple[str, str, str]] = set()
    for finding in findings:
        key = (finding.rule.id, finding.where, finding.detail)
        if key in seen:
            continue
        seen.add(key)
        unique.append(finding)
    unique.sort(key=lambda f: (SEVERITY_ORDER[f.severity], f.line, f.rule.id))
    return unique


def _mask(value: str) -> str:
    if len(value) <= 10:
        return value[:2] + "…"
    return value[:6] + "…" + value[-2:]
