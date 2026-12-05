"""규칙 — Dockerfile · 빌드 컨텍스트 · 이미지 tar 에서 '무엇이 문제인가'.

규칙 하나에 왜 문제인지·어떻게 고치는지·기계적으로 고쳐도 되는지를 붙여 둔다.
검사 항목은 공개 자료(Docker 문서·OCI 이미지 규격·hadolint 규칙 목록·droast 규칙 목록)의
'관점'을 참고해 새로 썼다. 코드는 한 줄도 가져오지 않았다.
"""

from __future__ import annotations

import posixpath
import re

from . import dockerfile as dfmod
from . import ignore as ignoremod
from . import secrets as secretsmod
from .model import Context, Dockerfile, Finding, Image, Instruction, Rule, Stage

AS_OF = "2026-12-05"

# 이미지 이름 → (지원이 끝난 버전들, 설명)
EOL = {
    "node": ({"8", "9", "10", "11", "12", "13", "14", "15", "16", "18", "20"},
             "Node 18 은 2025-04, 20 은 2026-04 에 지원이 끝났습니다"),
    "python": ({"2", "2.7", "3.5", "3.6", "3.7", "3.8", "3.9"}, "Python 3.9 는 2025-10 에 지원이 끝났습니다"),
    "debian": ({"7", "8", "9", "10", "11", "buster", "stretch", "jessie", "bullseye"},
               "Debian 11(bullseye)은 2026-08 에 지원이 끝납니다"),
    "ubuntu": ({"12.04", "14.04", "16.04", "18.04", "20.04"}, "Ubuntu 20.04 는 2025-05 에 지원이 끝났습니다"),
    "alpine": ({"3.8", "3.9", "3.10", "3.11", "3.12", "3.13", "3.14", "3.15", "3.16", "3.17", "3.18"},
               "Alpine 3.18 은 2025-05 에 지원이 끝났습니다"),
    "php": ({"5", "5.6", "7", "7.0", "7.1", "7.2", "7.3", "7.4", "8.0"}, "PHP 8.0 은 2023-11 에 지원이 끝났습니다"),
    "mysql": ({"5.5", "5.6", "5.7"}, "MySQL 5.7 은 2023-10 에 지원이 끝났습니다"),
    "postgres": ({"9", "9.6", "10", "11", "12", "13"}, "PostgreSQL 13 은 2025-11 에 지원이 끝났습니다"),
    "golang": ({"1.16", "1.17", "1.18", "1.19", "1.20", "1.21", "1.22"}, "Go 1.22 는 2026-02 에 지원이 끝납니다"),
    "ruby": ({"2", "2.7", "3.0"}, "Ruby 3.0 은 2024-03 에 지원이 끝났습니다"),
    "centos": ({"6", "7", "8"}, "CentOS 는 8 이 2021-12, 7 이 2024-06 에 지원이 끝났습니다"),
}
OFFICIAL_NAMESPACES = {"library", "docker.io/library"}
# `uv pip install` · `xx-apt-get` 처럼 다른 도구 안의 글자는 세지 않는다
PIP_INSTALL = r"(?:^|&&|\|\||;)\s*(?:sudo\s+)?(?:python3?\s+-m\s+)?pip3?\s+install"


def _r(id: str, title: str, severity: str, area: str, why: str, fix: str,
       auto: bool = False, source: str = "") -> Rule:
    return Rule(id=id, title=title, severity=severity, area=area, why=why, fix=fix,
                auto=auto, source=source)


CATALOG: list[Rule] = [
    # ── 기반 이미지 ────────────────────────────────────────────────────
    _r("base-no-tag", "태그 없이 부른 베이스 이미지", "warn", "기반",
       "태그를 안 적으면 `latest` 가 됩니다. latest 는 언제든 다른 이미지로 바뀌고, "
       "어제 되던 빌드가 오늘 깨질 수 있습니다.",
       "FROM nginx:1.27 과 같이 버전 태그를 적고, 가능하면 @sha256:<digest> 까지 붙입니다."),
    _r("base-latest", "`:latest` 태그", "warn", "기반",
       "latest 는 고정된 이름이 아니라 '지금 가장 최근'입니다. 재현 가능한 빌드가 안 됩니다.",
       "실제로 쓰는 버전 태그로 바꾸고, 배포 태그는 다이제스트로 고정합니다."),
    _r("base-no-digest", "다이제스트로 고정하지 않은 베이스", "info", "기반",
       "태그는 레지스트리에서 다른 이미지로 옮겨질 수 있습니다. 40자리 다이제스트만 안 옮겨집니다.",
       "`docker buildx imagetools inspect nginx:1.27` 로 다이제스트를 확인해 "
       "`FROM nginx:1.27@sha256:…` 로 적습니다 (태그는 사람이 읽으라고 남깁니다).",
       source="docker/hub-mcp — 태그와 다이제스트를 나눠 다루는 설계"),
    _r("base-eol", "지원이 끝난 베이스 버전", "warn", "기반",
       f"지원이 끝난 버전은 보안 패치가 나오지 않습니다 (표 기준일 {AS_OF}).",
       "지원 중인 버전으로 올립니다. 올리기 어렵다면 최소한 패치가 나오는 태그로 고정합니다."),
    # ── 사용자 ────────────────────────────────────────────────────────
    _r("user-root", "마지막 스테이지에 USER 가 없습니다", "warn", "사용자",
       "USER 를 적지 않으면 베이스 이미지의 기본 사용자를 씁니다. 대부분은 root 이고, "
       "컨테이너가 뚫리면 그 권한으로 이어집니다. 다만 베이스 이미지가 이미 non-root 를 "
       "쓰는 경우도 있어, 이 파일만 보고는 root 라고 단정하지 않습니다.",
       "이미지 안에 사용자를 만들고 `USER app`(또는 숫자 uid)로 명시합니다. "
       "이미 있는 사용자를 골라야 하므로 기계적으로 바꾸지 않습니다.",
       source="ckreiling/mcp-server-docker — 위험한 옵션은 도구가 거부한다"),
    _r("user-root-explicit", "USER root 로 실행", "block", "사용자",
       "Dockerfile 이 직접 root(uid 0)를 지정합니다. 앞 스테이지에서 내렸더라도 여기서 다시 올라갑니다.",
       "USER root 를 지우고 non-root 사용자로 바꿉니다. 빌드 중에만 필요한 권한은 그 단계에서만 씁니다."),
    _r("user-sudo", "이미지 안의 sudo", "warn", "사용자",
       "sudo 는 setuid 실행 파일이고, 빌드·실행 어느 쪽에서든 권한 상승 경로가 됩니다.",
       "sudo 를 설치하지 않습니다. 빌드에만 필요한 권한은 RUN 시점에만 씁니다."),
    _r("perm-world-writable", "누구나 쓸 수 있는 권한(chmod 777)", "block", "사용자",
       "777 은 이미지 안의 어떤 프로세스든 그 파일을 바꿀 수 있게 합니다. "
       "스크립트·설정 파일이면 실행 코드가 바뀌는 것과 같습니다.",
       "필요한 최소 권한(755·644, 소유자 지정)으로 바꿉니다."),
    # ── 비밀 ──────────────────────────────────────────────────────────
    _r("arg-secret-default", "ARG 에 박힌 비밀값", "block", "비밀",
       "ARG 의 값은 `docker history` 와 이미지 설정에 남습니다. 지워도 레이어에 남습니다.",
       "값을 Dockerfile 에서 빼고 BuildKit 시크릿으로 넘깁니다: "
       "`RUN --mount=type=secret,id=npmrc …`. 값이 필요 없으면 ARG 자체를 지웁니다.",
       source="ckreiling/mcp-server-docker — 민감한 값은 도구·모델에 넘기지 않는다"),
    _r("arg-secret-declared", "비밀을 받는 ARG", "warn", "비밀",
       "`--build-arg` 로 넘긴 값은 이미지 히스토리에 남고, 빌드 캐시에도 영향을 줍니다.",
       "BuildKit 시크릿 마운트로 바꿉니다. 꼭 ARG 여야 하면 값을 파일이 아니라 "
       "실행 시 환경변수로 넘깁니다."),
    _r("env-secret-literal", "ENV 에 박힌 비밀값", "block", "비밀",
       "ENV 는 이미지 설정(config.Env)에 그대로 들어갑니다. 이미지를 받은 사람은 "
       "`docker inspect` 한 번으로 읽습니다.",
       "ENV 에서 지우고 실행할 때 넘깁니다(`docker run -e` · 오케스트레이터 시크릿)."),
    _r("env-secret-from-arg", "ARG 를 ENV 로 옮긴 비밀", "warn", "비밀",
       "ARG 는 히스토리에, ENV 는 이미지 설정에 남습니다. 옮기면 두 곳에 남습니다.",
       "이미지에 넣지 말고 실행 시 주입합니다."),
    _r("secret-in-instruction", "명령 안에 박힌 비밀값", "block", "비밀",
       "RUN·LABEL 등에 적힌 값은 레이어와 히스토리에 남습니다. 나중에 지워도 "
       "앞 레이어에서 꺼낼 수 있습니다.",
       "값을 지우고 시크릿 마운트·빌드 인자 파일로 바꿉니다. 이미 올린 이미지라면 "
       "키를 교체(rotate)합니다."),
    _r("copy-secret-file", "비밀 파일을 이미지로 복사", "block", "비밀",
       ".env·개인키·자격 증명 파일을 COPY 하면 이미지 안에 그대로 들어갑니다.",
       "COPY 대상에서 빼고 .dockerignore 에 넣습니다. 빌드에 필요하면 "
       "`RUN --mount=type=secret` 으로 잠깐 붙입니다."),
    _r("url-credentials", "URL 안의 자격 증명", "block", "비밀",
       "`https://user:password@…` 는 히스토리·레이어·로그 어디에나 남습니다.",
       "자격 증명을 URL 에서 빼고 헤더·시크릿 마운트로 넘깁니다."),
    _r("curl-auth-header", "명령에 적힌 Authorization 헤더", "warn", "비밀",
       "토큰이 적힌 헤더는 레이어 명령에 남습니다.",
       "토큰을 파일에서 읽어 헤더로 넘깁니다: `-H \"Authorization: Bearer $(cat /run/secrets/token)\"`."),
    _r("secret-no-mount", "시크릿 마운트를 쓰지 않는 비밀 처리", "info", "비밀",
       "비밀을 다루면서 `--mount=type=secret` 이 없으면 값이 이미지에 남을 가능성이 큽니다.",
       "`RUN --mount=type=secret,id=name,target=/run/secrets/name` 으로 바꿉니다."),
    # ── 컨텍스트 ──────────────────────────────────────────────────────
    _r("ignore-missing", ".dockerignore 가 없습니다", "warn", "컨텍스트",
       "`docker build .` 은 .dockerignore 가 없으면 폴더 전체를 데몬으로 보냅니다. "
       "`.git`·`.env`·`node_modules` 까지 갑니다.",
       "`.dockerignore` 를 만들고 최소한 `.git`, `.env*`, 캐시를 넣습니다."),
    _r("context-secret-file", "컨텍스트로 나가는 비밀 파일", "block", "컨텍스트",
       "`.dockerignore` 가 막지 않으면 그 파일은 빌드 데몬으로 전송됩니다. "
       "`COPY . .` 가 있으면 이미지에도 들어갑니다.",
       "`.dockerignore` 에 넣습니다. `COPY .` 를 쓰는 동안은 특히 중요합니다."),
    _r("context-secret-value", "컨텍스트 파일 안의 비밀값", "block", "컨텍스트",
       "보내지는 파일 안에 비밀처럼 보이는 값이 있습니다. COPY 되면 레이어에 남습니다.",
       "값을 지우고 시크릿으로 넘깁니다. 이미 커밋된 값이면 키를 교체합니다."),
    _r("copy-dot-secret", "`COPY . .` 가 비밀 파일까지 옮깁니다", "block", "컨텍스트",
       "컨텍스트에 비밀 파일이 보내지고, `COPY . .` 는 그것을 이미지에 넣습니다.",
       "`.dockerignore` 로 막거나 COPY 대상을 필요한 폴더로 좁힙니다."),
    _r("context-vcs", "컨텍스트에 .git", "warn", "컨텍스트",
       ".git 은 전체 히스토리를 담습니다. 한 번 지운 파일·커밋 메시지·리모트 URL 이 "
       "그 안에 있습니다.",
       "`.dockerignore` 에 `.git` 을 넣습니다."),
    _r("context-noise", "컨텍스트에 빌드 부산물", "warn", "컨텍스트",
       "node_modules·__pycache__·dist 같은 폴더는 이미지 안에서 다시 만들어야 하는 것이고, "
       "컨텍스트만 무겁게 합니다.",
       "`.dockerignore` 에 넣습니다."),
    _r("context-large", "100MB 를 넘는 컨텍스트", "warn", "컨텍스트",
       "큰 컨텍스트는 매 빌드마다 전송되고, 캐시 적중도 떨어뜨립니다.",
       "필요한 것만 COPY 하고 나머지는 `.dockerignore` 로 뺍니다."),
    _r("context-many-files", "파일이 너무 많은 컨텍스트", "info", "컨텍스트",
       "파일 수가 많으면 전송·해시 계산이 느려지고, 의도하지 않은 파일이 섞입니다.",
       "`.dockerignore` 로 폴더 단위로 뺍니다."),
    _r("add-remote", "ADD 로 원격 URL 가져오기", "block", "컨텍스트",
       "ADD 의 원격 URL 은 검증 없이 받고, 압축 파일이면 자동으로 풉니다. "
       "받은 것이 무엇인지 확인할 지점이 없습니다.",
       "`RUN curl -fsSL -o file URL && echo \"<sha256>  file\" | sha256sum -c -` 처럼 "
       "체크섬을 확인합니다."),
    _r("add-archive", "ADD 로 압축 파일 풀기", "warn", "컨텍스트",
       "ADD 는 로컬 tar 를 자동으로 풉니다(URL 은 안 풉니다). 의도와 다르게 풀리거나, "
       "풀린 파일 권한이 그대로 들어옵니다.",
       "`COPY` 로 넣고 필요할 때 `RUN tar -xf` 로 풉니다."),
    _r("copy-dot", "`COPY . .`", "info", "컨텍스트",
       "폴더 전체를 복사하면 .dockerignore 하나에 이미지 내용이 좌우됩니다. "
       "캐시도 자주 깨집니다.",
       "필요한 폴더만 복사하거나, .dockerignore 를 촘촘히 유지합니다."),
    # ── 설치 ──────────────────────────────────────────────────────────
    _r("apt-no-recommends", "apt 에 --no-install-recommends 없음", "warn", "설치",
       "권장 패키지까지 설치하면 이미지가 커지고, 공격 표면이 늘어납니다.",
       "`apt-get install -y --no-install-recommends …` 로 바꿉니다.", auto=True),
    _r("apt-no-clean", "apt 목록을 지우지 않음", "warn", "설치",
       "/var/lib/apt/lists 는 설치 후에도 남아 이미지에 수십 MB 를 더합니다.",
       "같은 RUN 안에서 `&& rm -rf /var/lib/apt/lists/*` 를 붙입니다.", auto=True),
    _r("apt-update-separate", "apt update 와 install 이 다른 RUN", "warn", "설치",
       "레이어가 캐시되면 update 는 옛 상태로 남고 install 은 새 목록을 기대합니다. "
       "또한 update 만 있는 RUN 은 목록을 이미지에 남깁니다.",
       "`RUN apt-get update && apt-get install -y … && rm -rf /var/lib/apt/lists/*` "
       "한 줄로 합칩니다."),
    _r("apt-upgrade", "이미지 안에서 apt upgrade", "block", "설치",
       "베이스 이미지가 검증한 패키지 조합을 빌드 시점에 바꿉니다. 재현이 안 되고, "
       "예상치 못한 패키지가 올라옵니다.",
       "upgrade 를 빼고, 필요한 패키지만 버전을 지정해 설치합니다."),
    _r("apt-unpinned", "버전을 지정하지 않은 apt 패키지", "info", "설치",
       "버전을 안 적으면 그날의 최신이 들어가 빌드마다 결과가 달라집니다.",
       "`apt-get install -y --no-install-recommends curl=8.5.0-2ubuntu10.6` 처럼 "
       "버전을 적거나, 베이스 이미지 태그를 고정합니다."),
    _r("apk-no-cache", "apk 에 --no-cache 없음", "info", "설치",
       "apk 의 인덱스가 이미지에 남습니다.",
       "`apk add --no-cache …` 로 바꿉니다.", auto=True),
    _r("apk-unpinned", "버전을 지정하지 않은 apk 패키지", "info", "설치",
       "버전을 안 적으면 그날의 최신이 들어가 빌드마다 결과가 달라집니다.",
       "`apk add --no-cache curl=8.9.1-r0` 처럼 버전을 적거나, 베이스 이미지 태그를 고정합니다."),
    _r("pip-no-cache", "pip 에 --no-cache-dir 없음", "info", "설치",
       "받은 휠과 캐시가 이미지에 남아 크기를 키웁니다.",
       "`pip install --no-cache-dir …` 로 바꿉니다.", auto=True),
    _r("pip-unpinned", "버전을 지정하지 않은 pip 패키지", "info", "설치",
       "`pip install flask` 는 매번 다른 버전을 받을 수 있습니다.",
       "`requirements.txt` 에 버전을 고정하고 `-r requirements.txt` 로 설치합니다. "
       "가능하면 `--require-hashes` 까지 씁니다."),
    _r("npm-install", "npm install (ci 아님)", "info", "설치",
       "`npm install` 은 lock 파일과 어긋나면 lock 을 고칩니다. 이미지 빌드에서는 "
       "lock 그대로 설치해야 합니다.",
       "`npm ci` 로 바꿉니다."),
    _r("curl-pipe-shell", "내려받은 스크립트를 바로 실행", "block", "설치",
       "`curl … | sh` 는 받은 것이 무엇인지 확인하지 않고 실행합니다. 중간에 바뀌면 "
       "그대로 실행됩니다.",
       "파일로 받고 체크섬을 확인한 뒤 실행합니다."),
    _r("curl-no-fail", "curl 에 -f 없음", "info", "설치",
       "HTTP 오류 페이지가 정상 파일처럼 저장됩니다(404 → index.html).",
       "`curl -fsSL` 처럼 `-f` 를 붙입니다."),
    _r("download-no-checksum", "체크섬 없이 내려받은 파일", "warn", "설치",
       "내려받은 파일이 무엇인지 확인할 지점이 없습니다.",
       "`echo \"<sha256>  file\" | sha256sum -c -` 또는 `gpg --verify` 를 같은 RUN 에 넣습니다."),
    # ── 레이어 ────────────────────────────────────────────────────────
    _r("rm-separate-run", "다른 레이어에서 지운 파일", "warn", "레이어",
       "앞 레이어에서 만든 파일을 다음 레이어에서 지워도, 앞 레이어에는 그대로 남습니다. "
       "이미지를 풀면 꺼낼 수 있습니다.",
       "만든 RUN 안에서 같이 지웁니다(`… && rm -rf /tmp/build`). "
       "이미 올린 이미지라면 그 레이어에 무엇이 있었는지 확인합니다."),
    _r("cache-order", "의존성 설치보다 먼저 복사하는 소스", "warn", "레이어",
       "`COPY . .` 를 의존성 설치 앞에 두면 코드 한 줄만 바뀌어도 설치 레이어 캐시가 깨집니다.",
       "매니페스트만 먼저 복사해 설치하고, 그다음 소스를 복사합니다."),
    _r("many-run", "연속된 RUN", "info", "레이어",
       "RUN 하나가 레이어 하나입니다. 붙어 있는 RUN 은 대개 한 묶음으로 합칠 수 있고, "
       "합치면 레이어가 줄어 이미지가 작아집니다.",
       "붙어 있는 RUN 을 `&&` 로 합칩니다 (지우는 명령은 만든 명령과 같은 RUN 에)."),
    # ── 실행 ──────────────────────────────────────────────────────────
    _r("no-cmd", "CMD/ENTRYPOINT 가 없습니다", "warn", "실행",
       "무엇을 실행할지 이미지가 정하지 않으면, 베이스 이미지의 CMD 가 상속되거나 "
       "아무것도 안 돕니다.",
       "`ENTRYPOINT`(프로그램)와 `CMD`(기본 인자)를 JSON 형식으로 적습니다."),
    _r("shell-form-cmd", "CMD/ENTRYPOINT 가 shell 형식", "warn", "실행",
       "shell 형식은 `/bin/sh -c` 를 거치므로 SIGTERM 이 앱에 바로 가지 않고, "
       "종료가 늦어집니다.",
       "`CMD [\"python\", \"app.py\"]` 처럼 JSON 배열로 적습니다."),
    _r("no-healthcheck", "HEALTHCHECK 없음", "info", "실행",
       "컨테이너가 살아 있는지 프로세스 존재로만 판단하게 됩니다.",
       "`HEALTHCHECK --interval=30s CMD curl -f http://localhost:8080/health || exit 1` "
       "처럼 앱이 응답하는지 확인합니다."),
    _r("no-workdir", "WORKDIR 없음", "info", "실행",
       "작업 폴더가 `/` 이면 앱이 루트에 파일을 만들려다 권한 문제가 납니다.",
       "`WORKDIR /app` 을 정하고 그 안에서 복사·실행합니다."),
    _r("pipefail-missing", "파이프 앞 명령의 실패를 못 봄", "warn", "실행",
       "`set -o pipefail` 이 없으면 `a | b` 에서 a 가 실패해도 b 의 종료 코드만 봅니다.",
       "`SHELL [\"/bin/bash\", \"-o\", \"pipefail\", \"-c\"]` 를 두거나 RUN 첫머리에 "
       "`set -o pipefail &&` 를 넣습니다."),
    _r("multi-stage-copy-all", "빌더 스테이지 전체를 복사", "warn", "실행",
       "`COPY --from=builder / /app` 은 빌드 도구·캐시·중간 산출물까지 최종 이미지로 옮깁니다.",
       "필요한 산출물만 복사합니다: `COPY --from=builder /app/dist /app`."),
    # ── 이미지 ────────────────────────────────────────────────────────
    _r("image-user-root", "이미지 설정의 사용자가 root", "block", "이미지",
       "이미지 config 의 User 가 비어 있거나 0 이면 실행 중 root 입니다.",
       "Dockerfile 에 USER 를 두고 다시 빌드합니다."),
    _r("image-env-secret", "이미지 설정에 박힌 비밀", "block", "이미지",
       "config.Env 는 `docker inspect` 로 그대로 보입니다.",
       "이미지를 다시 만들고 값을 실행 시 주입합니다. 노출된 값은 교체합니다."),
    _r("image-history-secret", "이미지 히스토리에 남은 비밀", "block", "이미지",
       "history 의 created_by 는 지시어 원문을 담습니다. ARG·RUN 에 적힌 값이 남습니다.",
       "값을 지우고 다시 빌드합니다. 노출된 값은 교체합니다."),
    _r("image-deleted-file", "지웠지만 이미지에 남은 파일", "block", "이미지",
       "다음 레이어에서 지운 파일도 앞 레이어 블롭에는 그대로 있습니다. "
       "`docker save` 로 풀면 꺼낼 수 있습니다.",
       "만든 RUN 안에서 같이 지워 다시 빌드합니다. 이 이미지에서는 그 파일이 "
       "노출됐다고 보고 키를 교체합니다."),
    _r("image-secret-file", "이미지 안에 남은 비밀 파일", "block", "이미지",
       "최종 파일 시스템에 .env·개인키 같은 파일이 있습니다.",
       "이미지에서 빼고 시크릿으로 주입합니다."),
    _r("image-large", "500MB 를 넘는 이미지", "info", "이미지",
       "큰 이미지는 받는 시간·저장 비용·취약점 스캔 시간을 늘립니다.",
       "멀티스테이지로 빌드 도구를 빼고, 베이스 이미지를 줄입니다(alpine·slim·distroless)."),
    _r("image-many-layers", "레이어가 너무 많음", "info", "이미지",
       "레이어 수가 많으면 내려받기·해시 계산이 느려지고 이미지가 커집니다.",
       "RUN 을 묶고, 지우는 명령을 만든 명령과 같은 레이어에 둡니다."),
    _r("image-digest-mismatch", "레이어 다이제스트가 맞지 않음", "block", "이미지",
       "tar 안의 레이어 내용과 manifest 의 다이제스트가 다릅니다. 파일이 바뀌었거나 "
       "손상됐습니다.",
       "이미지를 다시 받습니다. 이 tar 로 배포하지 않습니다."),
]

BY_ID = {rule.id: rule for rule in CATALOG}
AREAS = ["기반", "사용자", "비밀", "컨텍스트", "설치", "레이어", "실행", "이미지"]


def finding(rule_id: str, where: str, line: int = 0, detail: str = "",
            sample: str = "", stage: int = -1) -> Finding:
    return Finding(rule=BY_ID[rule_id], where=where, line=line, detail=detail,
                   sample=sample, stage=stage)


# ── Dockerfile ───────────────────────────────────────────────────────
def _stage_label(stage: Stage) -> str:
    return f"스테이지 {stage.index} ({stage.base})" if not stage.alias else f"스테이지 {stage.alias}"


def _shell_text(inst: Instruction) -> str:
    text = inst.args
    if inst.heredoc:
        text += "\n" + inst.heredoc
    return text


def _run_commands(df: Dockerfile) -> list[Instruction]:
    return [i for i in df.instructions if i.keyword == "RUN"]


def _pkg_tokens(command: str, start: str) -> list[str]:
    """`apt-get install …` 뒤의 패키지 토큰만 — 옵션과 구분자를 뺀다."""
    pattern = re.compile(r"(?:" + start + r")([^&|;\n]*)")
    out: list[str] = []
    for match in pattern.finditer(command):
        for token in match.group(1).split():
            if token.startswith("-") or token in {"&&", "\\", ";"}:
                continue
            out.append(token)
    return out


def _base_name(image: str) -> tuple[str, str]:
    """nginx:1.27@sha256:… → (nginx, 1.27)."""
    name = image.split("@", 1)[0]
    for prefix in ("docker.io/", "index.docker.io/"):
        if name.startswith(prefix):
            name = name[len(prefix):]
    if "/" not in name:
        name = "library/" + name
    registry, _, rest = name.rpartition("/")
    if registry in {"docker.io", "index.docker.io", "registry-1.docker.io"}:
        name = rest
    repo, _, tag = name.partition(":")
    return repo, tag


def _base_tag(image: str) -> str:
    return _base_name(image)[1]


def _is_digest(image: str) -> bool:
    return "@sha256:" in image


def dockerfile_findings(df: Dockerfile, ctx: Context | None = None) -> list[Finding]:
    out: list[Finding] = []
    froms = [i for i in df.instructions if i.keyword == "FROM"]

    # 기반
    for inst in froms:
        stage = df.stage_of(inst)
        image = stage.base if stage else ""
        if not image or "$" in image or image == "scratch" or (stage and stage.alias_base >= 0):
            continue          # 앞 스테이지·확장식·scratch 는 레지스트리 이미지가 아니다
        tag = _base_tag(image)
        repo = _base_name(image)[0]
        if not tag and not _is_digest(image):
            out.append(finding("base-no-tag", f"FROM {image}", inst.line,
                               f"{image} — 태그가 없어 latest 로 해석됩니다"))
        elif tag == "latest":
            out.append(finding("base-latest", f"FROM {image}", inst.line,
                               "latest 는 지금 최신을 가리킵니다"))
        elif not _is_digest(image):
            out.append(finding("base-no-digest", f"FROM {image}", inst.line,
                               f"태그 {tag} 만으로 고정 — 다이제스트가 없습니다"))
        short = repo.split("/")[-1]
        table = EOL.get(short)
        if table and tag and not table[0].__contains__("*"):
            versions, note = table
            if tag in versions or (short == "python" and tag.split(".")[0] + "." +
                                   ".".join(tag.split(".")[:2]) in versions):
                out.append(finding("base-eol", f"FROM {image}", inst.line,
                                   f"{short}:{tag} — {note}"))

    # 사용자
    final = df.final
    if final is not None:
        user = dfmod.effective_user(df, final)
        explicit = any(i.keyword == "USER" for i in final.instructions)
        if user.strip() in {"root", "0", "0:0", "root:root"} and explicit:
            out.append(finding("user-root-explicit", _stage_label(final), final.user_line,
                               f"USER {user} — root 로 실행됩니다", stage=final.index))
        elif not explicit:
            out.append(finding("user-root", _stage_label(final), final.from_line,
                               "마지막 스테이지에 USER 가 없습니다 — 베이스 이미지 기본값을 씁니다",
                               stage=final.index))

    for inst in df.instructions:
        shell = _shell_text(inst)
        if re.search(r"\b(sudo)\b", shell) or re.search(r"apt-get install[^\n]*\bsudo\b", shell):
            out.append(finding("user-sudo", inst.keyword, inst.line, "sudo 사용·설치", _clip(shell),
                               stage=inst.stage))
        if re.search(r"chmod\s+(?:-R\s+)?[0-7]?777\b", shell) or re.search(r"chmod\s+(?:-R\s+)?a\+rwx", shell):
            out.append(finding("perm-world-writable", inst.keyword, inst.line,
                               "chmod 777 — 누구나 쓸 수 있습니다", _clip(shell), stage=inst.stage))

    # 비밀 — ARG/ENV/명령
    for inst in df.instructions:
        stage = df.stage_of(inst)
        if inst.keyword == "ARG":
            for name, value in dfmod.parse_env_pairs(inst.args).items():
                if not secretsmod.looks_secret_name(name):
                    continue
                if value and not secretsmod.is_placeholder(value):
                    hit = secretsmod.scan_value(name, value, f"ARG {name}", inst.line)
                    out.append(finding("arg-secret-default", f"ARG {name}", inst.line,
                                       f"{name} 기본값이 Dockerfile 에 있습니다 "
                                       f"({hit.redacted if hit else ''})".strip(),
                                       "ARG " + name + "=<값>", stage=inst.stage))
                else:
                    out.append(finding("arg-secret-declared", f"ARG {name}", inst.line,
                                       f"{name} 은 --build-arg 로 받는 비밀입니다 — 히스토리에 남습니다",
                                       stage=inst.stage))
        elif inst.keyword == "ENV":
            values = dfmod.parse_env_pairs(inst.args)
            expanded = stage.env if stage else {}
            for name, value in values.items():
                if not secretsmod.looks_secret_name(name):
                    continue
                new = expanded.get(name, value)
                if "$" in value:
                    out.append(finding("env-secret-from-arg", f"ENV {name}", inst.line,
                                       f"{name} 이 변수에서 옵니다 — 이미지 설정에 값이 남습니다",
                                       stage=inst.stage))
                elif not secretsmod.is_placeholder(new):
                    out.append(finding("env-secret-literal", f"ENV {name}", inst.line,
                                       f"{name} 값이 이미지 설정에 그대로 들어갑니다",
                                       f"ENV {name}=…", stage=inst.stage))
        elif inst.keyword in {"RUN", "LABEL", "ADD", "COPY"}:
            shell = _shell_text(inst)
            for hit in secretsmod.scan_text(shell, where=inst.keyword):
                if hit.kind == "url":
                    continue
                out.append(finding("secret-in-instruction", inst.keyword, inst.line,
                                   f"{hit.name} — 레이어·히스토리에 남습니다 ({hit.redacted})",
                                   _clip(shell), stage=inst.stage))
            if secretsmod.URL_CRED_RE.search(shell):
                out.append(finding("url-credentials", inst.keyword, inst.line,
                                   "URL 안에 사용자:비밀번호가 들어 있습니다", _clip(shell),
                                   stage=inst.stage))
            if re.search(r"-H\s+[\"']?Authorization:", shell, re.I):
                out.append(finding("curl-auth-header", inst.keyword, inst.line,
                                   "Authorization 헤더가 명령에 적혀 있습니다",
                                   _clip(shell), stage=inst.stage))

    for inst in df.of("COPY", "ADD"):
        sources = dfmod.copy_sources(inst) if inst.json or " " in inst.args else [inst.args]
        for src in sources:
            for regex, label in ignoremod.SECRET_NAMES:
                if regex.search(src.strip().strip("\"'")):
                    out.append(finding("copy-secret-file", inst.keyword, inst.line,
                                       f"{src} — {label}", inst.text, stage=inst.stage))
                    break

    # 비밀을 다루는데 시크릿 마운트가 없다
    has_secret_arg = any(
        inst.keyword == "ARG" and any(secretsmod.looks_secret_name(name)
                                      for name in dfmod.parse_env_pairs(inst.args))
        for inst in df.instructions
    )
    has_mount = any("type=secret" in _shell_text(i)
                    or any("type=secret" in str(value) for value in i.flags.values())
                    for i in df.instructions)
    if has_secret_arg and not has_mount:
        out.append(finding("secret-no-mount", "Dockerfile", 0,
                           "비밀을 받는 ARG 가 있는데 --mount=type=secret 이 없습니다"))

    # 컨텍스트 관련
    if ctx is not None:
        out.extend(_context_coupled_findings(df, ctx))
    else:
        if any(i.keyword in {"COPY", "ADD"} and dfmod.copies_everything(i) for i in df.instructions):
            out.append(finding("copy-dot", "COPY .", 0,
                               "컨텍스트 전체를 복사합니다 — .dockerignore 가 없는지 확인하세요"))

    # ADD
    for inst in df.of("ADD"):
        for src in dfmod.copy_sources(inst):
            if re.match(r"https?://", src):
                out.append(finding("add-remote", "ADD", inst.line,
                                   f"{src} — 원격 URL 을 검증 없이 받습니다", inst.text,
                                   stage=inst.stage))
            elif re.search(r"\.(tar|tar\.gz|tgz|tar\.bz2|tar\.xz|zip)$", src):
                out.append(finding("add-archive", "ADD", inst.line,
                                   f"{src} — 압축이 자동으로 풀립니다", inst.text, stage=inst.stage))

    out.extend(_install_findings(df))
    out.extend(_layer_findings(df))
    out.extend(_runtime_findings(df))
    return out


def _clip(text: str, limit: int = 96) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _context_coupled_findings(df: Dockerfile, ctx: Context) -> list[Finding]:
    out: list[Finding] = []
    sent_secrets = ignoremod.secret_entries(ctx)
    copies = [i for i in df.of("COPY", "ADD")]
    broad = [i for i in copies if dfmod.copies_everything(i)]
    for item, label in sent_secrets:
        out.append(finding("context-secret-file", item.path, 0,
                           f"빌드 데몬으로 보내집니다 — {label} ({item.size}바이트)"))
    if broad and sent_secrets:
        inst = broad[0]
        names = ", ".join(item.path for item, _ in sent_secrets[:4])
        more = "" if len(sent_secrets) <= 4 else f" 외 {len(sent_secrets) - 4}개"
        out.append(finding("copy-dot-secret", "COPY .", inst.line,
                           f"{inst.text} 가 비밀 파일 {len(sent_secrets)}개를 이미지로 옮깁니다: {names}{more}",
                           stage=inst.stage))
    if any(item.path.startswith(".git/") for item in ctx.sent):
        out.append(finding("context-vcs", ".git", 0,
                           f".git 이 보내집니다 ({sum(e.size for e in ctx.sent if e.path.startswith('.git/'))}바이트)"))
    noise = ignoremod.noise_entries(ctx)
    if noise:
        folders = sorted({part for item in noise for part in item.path.split("/")
                          if part in ignoremod.NOISE_DIRS})
        out.append(finding("context-noise", ", ".join(folders[:4]), 0,
                           f"부산물 {len(noise)}개가 보내집니다 "
                           f"({sum(i.size for i in noise)}바이트)"))
    if not ctx.ignore_file:
        out.append(finding("ignore-missing", ".dockerignore", 0,
                           f"없습니다 — 파일 {sum(1 for e in ctx.sent if not e.is_dir)}개 "
                           f"({ctx.sent_bytes}바이트)가 그대로 전송됩니다"))
    return out


def _curl_flags(flat: str) -> list[str] | None:
    match = re.search(r"(?:^|&&|\|\||;)\s*(?:sudo\s+)?curl\s+([^&|;]*)", flat)
    if not match:
        return None
    return [token for token in match.group(1).split() if token.startswith("-")]


def _has_fail_flag(flags: list[str]) -> bool:
    for flag in flags:
        if flag == "--fail" or flag.startswith("--fail"):
            return True
        if not flag.startswith("--") and "f" in flag[1:]:
            return True
    return False


def _install_findings(df: Dockerfile) -> list[Finding]:
    out: list[Finding] = []
    runs = _run_commands(df)
    for inst in runs:
        shell = _shell_text(inst)
        flat = " ".join(shell.split())
        if re.search(r"(?<![\w-])apt-get\s+install|(?<![\w-])apt\s+install", flat):
            if "--no-install-recommends" not in flat:
                out.append(finding("apt-no-recommends", "RUN", inst.line,
                                   "apt-get install 에 --no-install-recommends 가 없습니다",
                                   _clip(flat), stage=inst.stage))
            if not re.search(r"rm\s+-rf?\s+/var/lib/apt/lists", flat):
                out.append(finding("apt-no-clean", "RUN", inst.line,
                                   "/var/lib/apt/lists 를 같은 RUN 에서 지우지 않습니다",
                                   _clip(flat), stage=inst.stage))
            packages = _pkg_tokens(flat, r"(?<![\w-])apt-get\s+install|(?<![\w-])apt\s+install")
            if packages and not any("=" in pkg for pkg in packages):
                out.append(finding("apt-unpinned", "RUN", inst.line,
                                   f"{', '.join(packages[:4])} — 버전이 없습니다", stage=inst.stage))
        if re.search(r"(?<![\w-])apt-get\s+update", flat) and not re.search(r"(?<![\w-])apt-get\s+install", flat):
            out.append(finding("apt-update-separate", "RUN", inst.line,
                               "apt-get update 만 하는 RUN — 목록이 이미지에 남고 캐시가 상합니다",
                               _clip(flat), stage=inst.stage))
        if re.search(r"(?<![\w-])apt-get\s+(?:dist-)?upgrade|(?<![\w-])apt\s+(?:dist-)?upgrade", flat):
            out.append(finding("apt-upgrade", "RUN", inst.line,
                               "이미지 안에서 upgrade 합니다", _clip(flat), stage=inst.stage))
        if re.search(r"apk\s+add", flat) and "--no-cache" not in flat:
            out.append(finding("apk-no-cache", "RUN", inst.line,
                               "apk add 에 --no-cache 가 없습니다", _clip(flat), stage=inst.stage))
        if re.search(r"apk\s+add", flat):
            unpinned = [p for p in _pkg_tokens(flat, r"apk\s+add")
                        if "=" not in p and not p.startswith("-")]
            if unpinned:
                out.append(finding("apk-unpinned", "RUN", inst.line,
                                   f"{', '.join(unpinned[:4])} — 버전이 없습니다", stage=inst.stage))
        if re.search(PIP_INSTALL, flat) and "--no-cache-dir" not in flat:
            out.append(finding("pip-no-cache", "RUN", inst.line,
                               "pip install 에 --no-cache-dir 가 없습니다", _clip(flat), stage=inst.stage))
        if re.search(PIP_INSTALL, flat):
            unpinned = [p for p in _pkg_tokens(flat, PIP_INSTALL)
                        if "==" not in p and not p.startswith("-") and p not in {"install"}]
            if unpinned and not re.search(r"-[re]\s+\S+|requirements", flat):
                out.append(finding("pip-unpinned", "RUN", inst.line,
                                   f"{', '.join(unpinned[:4])} — 버전이 없습니다", stage=inst.stage))
        if re.search(r"npm\s+install\b", flat) and not re.search(r"npm\s+ci\b", flat):
            out.append(finding("npm-install", "RUN", inst.line,
                               "npm install — lock 대신 다시 계산합니다", _clip(flat), stage=inst.stage))
        if re.search(r"(?:curl|wget)[^|;]*\|\s*(?:sudo\s+)?(?:ba|z|k)?sh\b", flat):
            out.append(finding("curl-pipe-shell", "RUN", inst.line,
                               "내려받은 스크립트를 바로 실행합니다", _clip(flat), stage=inst.stage))
        flags = _curl_flags(flat)
        if flags is not None and not _has_fail_flag(flags):
            out.append(finding("curl-no-fail", "RUN", inst.line,
                               "curl 에 -f 가 없습니다", _clip(flat), stage=inst.stage))
        downloads = re.search(r"(?:curl|wget)\b[^&|;]*(?:-o\s+\S+|-O\s+\S+|--output\s+\S+)", flat)
        verified = re.search(r"sha256sum\s+-c|sha512sum\s+-c|gpg\s+--verify|cosign\s+verify", flat)
        if downloads and not verified and "|" not in flat:
            out.append(finding("download-no-checksum", "RUN", inst.line,
                               "내려받은 파일의 체크섬을 확인하지 않습니다", _clip(flat), stage=inst.stage))
    return out


def _layer_findings(df: Dockerfile) -> list[Finding]:
    out: list[Finding] = []
    runs = _run_commands(df)
    for inst in runs:
        flat = " ".join(_shell_text(inst).split())
        removal = re.match(r"^(?:sudo\s+)?rm\s+-rf?\s+(\S+)", flat)
        if removal:
            target = removal.group(1).strip("\"'")
            if not re.search(r"(apt-get|apk|pip|npm|yarn|make|tar|curl|wget|cp|mv|mkdir)", flat):
                out.append(finding("rm-separate-run", "RUN", inst.line,
                                   f"{target} 를 이 레이어에서만 지웁니다 — 앞 레이어에는 남습니다",
                                   _clip(flat), stage=inst.stage))
    # 의존성 설치보다 앞선 COPY .
    first_broad = next((i for i in df.of("COPY", "ADD") if dfmod.copies_everything(i)), None)
    install = next((i for i in runs if re.search(
        r"pip3?\s+install|npm\s+(?:ci|install)|yarn\s+install|go\s+mod\s+download|composer\s+install|bundle\s+install",
        _shell_text(i))), None)
    if first_broad is not None and install is not None and first_broad.index < install.index:
        out.append(finding("cache-order", first_broad.keyword, first_broad.line,
                           f"`{first_broad.text}` 가 의존성 설치(줄 {install.line})보다 앞입니다 — "
                           "코드만 바뀌어도 설치 레이어 캐시가 깨집니다",
                           stage=first_broad.stage))
    streak: list[Instruction] = []
    for inst in df.instructions:
        if inst.stage != (df.final.index if df.final else -1):
            continue
        if inst.keyword == "RUN":
            streak.append(inst)
            continue
        if len(streak) >= 3:
            out.append(finding("many-run", "RUN", streak[0].line,
                               f"붙어 있는 RUN {len(streak)}개 (줄 {streak[0].line}~{streak[-1].end_line})",
                               stage=streak[0].stage))
        streak = []
    if len(streak) >= 3:
        out.append(finding("many-run", "RUN", streak[0].line,
                           f"붙어 있는 RUN {len(streak)}개 (줄 {streak[0].line}~{streak[-1].end_line})",
                           stage=streak[0].stage))
    return out


def _runtime_findings(df: Dockerfile) -> list[Finding]:
    out: list[Finding] = []
    final = df.final
    if final is None:
        return out
    has_cmd = any(i.keyword in {"CMD", "ENTRYPOINT"} for i in df.instructions
                  if i.stage == final.index)
    if not has_cmd:
        out.append(finding("no-cmd", _stage_label(final), 0,
                           "CMD·ENTRYPOINT 가 없습니다", stage=final.index))
    for inst in df.of("CMD", "ENTRYPOINT"):
        if inst.stage != final.index:
            continue
        if inst.json is None and inst.args.strip():
            out.append(finding("shell-form-cmd", inst.keyword, inst.line,
                               "shell 형식 — SIGTERM 이 앱에 바로 가지 않습니다",
                               inst.text, stage=inst.stage))
    if not any(i.keyword == "HEALTHCHECK" for i in df.instructions if i.stage == final.index):
        out.append(finding("no-healthcheck", _stage_label(final), 0,
                           "HEALTHCHECK 가 없습니다", stage=final.index))
    if not final.workdir:
        out.append(finding("no-workdir", _stage_label(final), 0,
                           "WORKDIR 이 없습니다 — 기본값 /", stage=final.index))
    shell_has_pipefail = any(
        i.keyword == "SHELL" and "pipefail" in _shell_text(i) for i in df.instructions)
    for inst in _run_commands(df):
        flat = " ".join(_shell_text(inst).split())
        if re.search(r"(?<!\|)\|(?!\|)", flat) and "pipefail" not in flat and not shell_has_pipefail:
            out.append(finding("pipefail-missing", "RUN", inst.line,
                               "파이프가 있는데 set -o pipefail 이 없습니다", _clip(flat),
                               stage=inst.stage))
    aliases = {stage.alias.lower() for stage in df.stages if stage.alias}
    for inst in df.of("COPY", "ADD"):
        if inst.flags.get("from") and inst.flags["from"].lower() in aliases and any(
                src.strip().strip("\"'") in {"/", "."} for src in dfmod.copy_sources(inst)):
            out.append(finding("multi-stage-copy-all", inst.keyword, inst.line,
                               f"--from={inst.flags['from']} 의 전체를 복사합니다", inst.text,
                               stage=inst.stage))
    return out


# ── 컨텍스트 단독 ────────────────────────────────────────────────────
def context_findings(ctx: Context, df: Dockerfile | None = None) -> list[Finding]:
    out: list[Finding] = []
    if df is not None:
        return list(dockerfile_findings(df, ctx))
    if not ctx.ignore_file:
        out.append(finding("ignore-missing", ".dockerignore", 0,
                           f"없습니다 — 파일 {sum(1 for e in ctx.sent if not e.is_dir)}개 "
                           f"({ctx.sent_bytes}바이트)가 그대로 전송됩니다"))
    for item, label in ignoremod.secret_entries(ctx):
        out.append(finding("context-secret-file", item.path, 0,
                           f"빌드 데몬으로 보내집니다 — {label} ({item.size}바이트)"))
    for hit in ignoremod.secret_values(ctx):
        out.append(finding("context-secret-value", hit.where, hit.line,
                           f"{hit.name} ({hit.redacted})"))
    if any(e.path.startswith(".git/") for e in ctx.sent):
        out.append(finding("context-vcs", ".git", 0,
                           f".git 이 보내집니다 ({sum(e.size for e in ctx.sent if e.path.startswith('.git/'))}바이트)"))
    noise = ignoremod.noise_entries(ctx)
    if noise:
        folders = sorted({p for item in noise for p in item.path.split("/") if p in ignoremod.NOISE_DIRS})
        out.append(finding("context-noise", ", ".join(folders[:4]), 0,
                           f"부산물 {len(noise)}개가 보내집니다 ({sum(i.size for i in noise)}바이트)"))
    if ctx.sent_bytes > 100 * 1024 * 1024:
        out.append(finding("context-large", "컨텍스트", 0,
                           f"{ctx.sent_bytes / 1048576:.1f}MB"))
    files = sum(1 for e in ctx.sent if not e.is_dir)
    if files > 5000:
        out.append(finding("context-many-files", "컨텍스트", 0, f"파일 {files:,}개"))
    return out


# ── 이미지 ───────────────────────────────────────────────────────────
CONTENT_SCAN_NAMES = re.compile(
    r"(?i)(^|/)(\.env[^/]*|config\.[a-z0-9]+|settings\.[a-z0-9]+|credentials[^/]*|secrets?\.[a-z0-9]+"
    r"|[^/]+\.(ini|conf|properties|toml|env))$"
)


def _content_scan_path(path: str) -> bool:
    """이미지 안에서 내용까지 볼 만한 자리 — 설정 파일만. 소스·문서는 보지 않는다."""
    return bool(CONTENT_SCAN_NAMES.search(path))


def _image_secret_label(path: str, item) -> str:
    if ignoremod.PUBLIC_CERT_NAME.search(path):
        return ""
    for regex, label in ignoremod.SECRET_NAMES:
        if not regex.search(path):
            continue
        if path.rsplit("/", 1)[-1] in ignoremod.CONTENT_CHECK:
            text = (item.content or b"").decode("utf-8", "replace")
            if not ignoremod.CONTENT_MARK.search(text):
                return ""
        if path.endswith((".pem", ".key")):
            text = (item.content or b"").decode("utf-8", "replace")[:4096]
            if not text or ("BEGIN CERTIFICATE" in text and "PRIVATE KEY" not in text):
                return ""
        return label
    return ""


def image_findings(img: Image) -> list[Finding]:
    out: list[Finding] = []
    if dfmod.is_root_user(img.user):
        out.append(finding("image-user-root", "config.User", 0,
                           f"User {img.user or '(비어 있음)'} — root 로 실행됩니다"))
    for name, value in img.env.items():
        if secretsmod.looks_secret_name(name) and not secretsmod.is_placeholder(value):
            out.append(finding("image-env-secret", f"Env {name}", 0,
                               f"이미지 설정에 값이 있습니다 ({len(value)}자)"))
    for layer in img.layers:
        for hit in secretsmod.scan_text(layer.created_by, where=f"레이어 {layer.index}"):
            out.append(finding("image-history-secret", f"history[{layer.index}]", 0,
                               f"{hit.name} ({hit.redacted})"))
    final = img.final_files()
    deleted: list[tuple[str, int, list[int]]] = []
    for path, copies in img.all_blobs().items():
        if path in final:
            continue
        if _image_secret_label(path, copies[-1]):
            deleted.append((path, copies[-1].size, [c.layer for c in copies]))
    for path, size, layers in deleted[:20]:
        out.append(finding("image-deleted-file", path, 0,
                           f"레이어 {', '.join(str(n) for n in layers)} 에 남아 있습니다 ({size}바이트) — "
                           "지웠지만 꺼낼 수 있습니다"))
    for path, item in final.items():
        if item.is_dir:
            continue
        label = _image_secret_label(path, item)
        if label:
            detail = f"{label} ({item.size}바이트) — 최종 파일 시스템에 있습니다"
            if item.content:
                hits = secretsmod.scan_text(item.content.decode("utf-8", "replace"))
                if hits:
                    detail += f" · 내용에 비밀 모양 {len(hits)}개({hits[0].redacted})"
            out.append(finding("image-secret-file", path, 0, detail))
        elif _content_scan_path(path) and item.content:
            hits = secretsmod.scan_text(item.content.decode("utf-8", "replace"))
            if hits:
                out.append(finding("image-secret-file", path, 0,
                                   f"설정 파일 내용에 비밀 모양 {len(hits)}개 ({hits[0].redacted})"))
    if img.total_size > 500 * 1024 * 1024:
        out.append(finding("image-large", "이미지", 0, f"{img.total_size / 1048576:.0f}MB"))
    if len(img.layers) > 30:
        out.append(finding("image-many-layers", "이미지", 0, f"레이어 {len(img.layers)}개"))
    if img.digest_ok is False:
        out.append(finding("image-digest-mismatch", "레이어", 0,
                           f"확인 {img.digest_checked}개 중 {img.digest_matched}개만 맞습니다"))
    return out


def parse_all(*, dockerfile: Dockerfile | None = None, context: Context | None = None,
              image: Image | None = None) -> list[Finding]:
    findings: list[Finding] = []
    if dockerfile is not None:
        findings.extend(dockerfile_findings(dockerfile, context))
    elif context is not None:
        findings.extend(context_findings(context))
    if image is not None:
        findings.extend(image_findings(image))
    return findings


def line_of_stage(df: Dockerfile, stage: int) -> int:
    if 0 <= stage < len(df.stages):
        return df.stages[stage].from_line
    return 0


def workdir_join(base: str, rest: str) -> str:
    return posixpath.normpath(posixpath.join(base or "/", rest))
