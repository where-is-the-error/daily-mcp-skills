"""규칙 카탈로그와 검사.

규칙 하나에 **왜 문제인지 · 어떻게 고치는지 · 근거 링크**를 붙인다.
검사는 프로젝트를 고치지 않는다 — 판정과 '고칠 순서'만 낸다.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from . import keys as K
from .model import (
    COMPOSE, CONFIGMAP, DOCKERFILE, EXAMPLE, LOCAL, SECRET, STORE, WORKFLOW, WORKLOAD, Finding, Layer, Project,
)

# 런타임·셸이 늘 넣어 주는 이름 — 문서에 없어도 앱이 죽지 않는다
RUNTIME_KEYS = {
    "HOME", "PATH", "PWD", "OLDPWD", "USER", "SHELL", "LANG", "LC_ALL", "LANGUAGE", "TZ", "TERM",
    "TMPDIR", "TEMP", "TMP", "HOSTNAME", "IFS", "SHLVL", "PYTHONPATH", "PYTHONUNBUFFERED",
    "VIRTUAL_ENV", "NODE_ENV", "CI", "GITHUB_ACTIONS", "GITHUB_SHA", "GITHUB_REF",
    "GITHUB_WORKSPACE", "GITHUB_REPOSITORY", "GITHUB_EVENT_NAME", "GITHUB_TOKEN", "RUNNER_OS",
    "AWS_REGION_DEFAULT", "NO_COLOR", "FORCE_COLOR", "DEBUG", "PUBLIC_URL",
}
STORE_AUTH_KEYS = {
    "INFISICAL_TOKEN", "INFISICAL_UNIVERSAL_AUTH_CLIENT_SECRET", "VAULT_TOKEN",
    "DOPPLER_TOKEN", "OP_SERVICE_ACCOUNT_TOKEN", "BW_SESSION", "SOPS_AGE_KEY",
}
PUBLIC_NOTE = "브라우저로 나가는 이름"


@dataclass
class Rule:
    id: str
    area: str
    severity: str
    title: str
    why: str
    fix: str
    ref: str = ""
    tags: tuple[str, ...] = field(default_factory=tuple)


def _r(id, area, severity, title, why, fix, ref="", tags=()) -> Rule:
    return Rule(id, area, severity, title, why, fix, ref, tags)


RULES: dict[str, Rule] = {r.id: r for r in [
    # ------------------------------------------------------------ 문법
    _r("dotenv-export-prefix", "문법", "warn", "`export FOO=1` 은 dotenv 문법이 아니다",
       "python-dotenv 는 `export` 를 떼지만, Docker `--env-file` 과 일부 파서는 `export FOO` 를 키 이름으로 읽어 변수가 도착하지 않습니다.",
       "`export` 를 빼고 `FOO=1` 로 쓴다.", "https://docs.docker.com/compose/env-file/"),
    _r("dotenv-space-around-equals", "문법", "block", "`FOO = 1` — 등호 앞뒤 공백",
       "Docker `--env-file` 과 셸은 이 줄을 읽지 못하거나 키에 공백이 붙은 것으로 봅니다. python-dotenv 만 너그럽습니다.",
       "`FOO=1` 처럼 공백 없이 쓴다.", "https://docs.docker.com/compose/env-file/"),
    _r("dotenv-inline-comment", "문법", "warn", "값 뒤 `# 주석` 은 파서마다 값에 들어간다",
       "python-dotenv 는 ` #` 앞을 값으로 자르지만, Docker `--env-file` 은 주석을 떼지 않아 값 끝에 `# 주석` 이 붙습니다.",
       "주석은 값과 다른 줄에 쓴다.", "https://docs.docker.com/compose/env-file/"),
    _r("dotenv-single-quote-literal", "문법", "info", "홑따옴표 값은 `${}` 를 펼치지 않는다",
       "홑따옴표는 문자 그대로, 겹따옴표만 변수를 펼칩니다. 같은 파일 안에서도 규칙이 다릅니다.",
       "변수를 펼치려면 겹따옴표를, 글자 그대로 두려면 홑따옴표를 쓴다.", "https://github.com/theskumar/python-dotenv"),
    _r("dotenv-multiline", "문법", "warn", "줄 끝 `\\` 로 이어 쓴 값",
       "dotenv 표준에 줄 이어쓰기는 없습니다. 구현체에 따라 둘째 줄이 별개 키가 되거나 값에 `\\n` 이 그대로 들어갑니다.",
       "한 줄로 쓰거나, 여러 줄은 파일 경로·JSON 으로 옮긴다."),
    _r("dotenv-duplicate-key", "문법", "block", "같은 키가 두 번 선언됐다",
       "대부분의 파서는 마지막 값을 쓰고 앞의 값을 조용히 버립니다. 어느 쪽이 이겼는지 아무도 모릅니다.",
       "한 번만 남긴다.", "https://github.com/theskumar/python-dotenv"),
    _r("dotenv-empty-value", "문법", "warn", "키는 있는데 값이 비어 있다",
       "`KEY=` 는 '없음'이 아니라 '빈 문자열'입니다. `os.environ[\"KEY\"]` 가 KeyError 를 내지 않아 앱이 빈 값으로 뜹니다.",
       "값을 채우거나, 선택 키라면 주석으로 기본값을 적는다."),
    _r("dotenv-lowercase-key", "문법", "warn", "소문자가 섞인 키 이름",
       "POSIX 환경변수는 대소문자를 구분하고 Windows 는 구분하지 않습니다. `db_url` 과 `DB_URL` 이 같은 키가 되는 곳과 아닌 곳이 갈립니다.",
       "대문자·숫자·밑줄만 쓴다."),
    _r("dotenv-invalid-key", "문법", "block", "키 이름에 쓸 수 없는 글자",
       "`MY-KEY` 는 셸 `export` 에서 실패하고 `process.env.MY-KEY` 로 읽을 수도 없습니다.",
       "`MY_KEY` 처럼 밑줄로 바꾼다."),
    _r("dotenv-crlf", "문법", "warn", "CRLF 줄바꿈",
       "`\\r` 을 떼지 않는 파서에서는 마지막 값 끝에 캐리지리턴이 붙어 인증이 실패합니다.",
       "파일을 LF 로 저장한다."),
    _r("dotenv-bom", "문법", "warn", "파일 앞 BOM",
       "BOM 이 있으면 첫 키가 `\\ufeffDATABASE_URL` 이 되어 코드가 찾지 못합니다.",
       "BOM 없이 UTF-8 로 저장한다."),
    _r("dotenv-undefined-expansion", "문법", "warn", "`${VAR}` 가 가리키는 키가 없다",
       "정의되지 않은 변수는 빈 문자열로 펼쳐집니다. `postgres://${DB_USER}:${DB_PASS}@...` 가 `postgres://:@...` 가 됩니다.",
       "같은 파일의 앞줄에 정의하거나 값을 직접 쓴다.", "https://docs.docker.com/compose/environment-variables/"),
    _r("dotenv-bare-key", "문법", "warn", "값 없이 키만 있는 줄",
       "Docker `--env-file` 은 호스트 환경에서 값을 복사하고, python-dotenv 는 빈 값으로 봅니다. 같은 줄이 다르게 동작합니다.",
       "`KEY=값` 으로 명시한다.", "https://docs.docker.com/compose/env-file/"),

    # ------------------------------------------------------------ 계약
    _r("key-used-not-declared", "계약", "block", "코드가 읽는데 어느 층에도 없다",
       "새로 받은 저장소에서 이 키를 채울 방법이 없습니다. `os.environ[\"X\"]` 면 즉시 죽고, 기본값이 있으면 조용히 다른 값으로 돕니다.",
       "`.env.example` 에 키와 설명을 넣는다."),
    _r("key-declared-not-used", "계약", "info", "선언만 되고 아무도 안 읽는다",
       "죽은 키는 회전(rotate) 대상으로 착각하게 만들고, 진짜 키를 가립니다.",
       "지우거나, 외부 이미지가 쓰는 키라면 주석으로 그 사실을 적는다."),
    _r("key-required-but-empty", "계약", "block", "필수인데 견본 값이 비어 있다",
       "코드가 기본값 없이 읽는 키입니다. 견본을 그대로 복사하면 빈 문자열로 실행됩니다.",
       "`.env.example` 에 안전한 예시 값을 넣고 주석으로 형식을 적는다."),
    _r("key-default-mismatch", "계약", "warn", "`.env` 와 `.env.example` 의 값이 다르다",
       "로컬에서 되던 설정이 견본을 따라 만든 새 환경에서 안 됩니다. 어느 쪽이 맞는지 파일만 봐서는 모릅니다.",
       "한쪽을 고치거나, 환경마다 달라야 하는 값이면 주석으로 밝힌다."),
    _r("key-only-in-local-env", "계약", "warn", "`.env` 에만 있고 견본에는 없다",
       "이 키를 넣은 사람만 알고 있습니다. 새 팀원·새 서버는 이 키 없이 시작합니다.",
       "`.env.example` 에 키를 추가한다."),
    _r("no-example-file", "계약", "warn", "견본 파일이 없다",
       "코드는 키를 읽지만 무엇을 채워야 하는지 적힌 파일이 없습니다.",
       "`.env.example` 을 만들고 키마다 한 줄 설명을 붙인다."),
    _r("example-value-real-secret", "계약", "block", "견본에 진짜 비밀처럼 보이는 값",
       "견본은 커밋됩니다. 여기 들어간 키는 이미 저장소를 본 모두가 압니다.",
       "`sk_live_...` 대신 `sk_test_example` 같은 자리표시자로 바꾸고, 실제 키는 회전한다."),
    _r("example-url-credentials", "계약", "block", "견본 URL 안에 아이디·비밀번호",
       "`postgres://user:pass@host/db` 는 견본에 있어도 그대로 복사됩니다.",
       "`postgres://user:password@localhost/db` 처럼 가짜 값을 쓴다."),
    _r("key-case-drift", "계약", "warn", "대소문자만 다른 두 이름",
       "`DATABASE_URL` 과 `DATABASE_url` 이 함께 있으면, 한쪽만 읽히고 다른 쪽은 조용히 무시됩니다.",
       "하나로 합친다."),
    _r("key-alias-cluster", "계약", "info", "같은 뜻으로 보이는 이름이 3개 이상",
       "`DB_HOST`·`DATABASE_HOST`·`POSTGRES_HOST` 가 같이 있으면 어느 것을 채워야 하는지 알 수 없습니다.",
       "하나를 정하고 나머지는 별칭이라고 주석에 적거나 지운다."),
    _r("example-thin-docs", "계약", "info", "견본에 설명이 거의 없다",
       "키만 줄줄이 있으면 형식(URL·포트·불리언)을 알 수 없어 배포 때 추측하게 됩니다.",
       "키마다 `# 설명` 또는 빈 값을 채운 예시를 붙인다."),

    # ------------------------------------------------------------ 비밀
    _r("public-prefix-secret", "비밀", "block", "브라우저로 나가는 접두사에 비밀 이름",
       "`NEXT_PUBLIC_`·`VITE_`·`EXPO_PUBLIC_` 값은 빌드 때 클라이언트 번들에 그대로 들어갑니다. 화면을 연 사람이 읽습니다.",
       "비밀은 접두사 없는 서버 전용 키로 옮기고, 노출된 키는 회전한다.",
       "https://nextjs.org/docs/app/guides/environment-variables"),
    _r("code-fallback-secret", "비밀", "block", "코드 기본값에 비밀",
       "`os.getenv(\"SECRET\", \"dev-secret\")` 은 환경변수가 없을 때도 '동작하는 자격증명'을 씁니다. 그 값이 운영에까지 갑니다.",
       "기본값 없이 실패하게 하고, 개발용 값은 `.env.local` 에만 둔다."),
    _r("compose-hardcoded-secret", "비밀", "block", "compose 파일에 비밀 값",
       "compose 파일은 커밋되고, 값은 `docker inspect`·`docker compose config` 로 그대로 보입니다.",
       "`${VAR}` 로 빼고 `.env`(무시 대상)나 저장소에서 주입한다.",
       "https://docs.docker.com/compose/environment-variables/"),
    _r("secret-in-configmap", "비밀", "block", "ConfigMap 에 비밀",
       "ConfigMap 은 암호화되지 않고 읽기 권한도 Secret 보다 넓습니다. `kubectl describe` 에 값이 그대로 나옵니다.",
       "Secret 으로 옮기고, 가능하면 외부 저장소에서 주입한다.",
       "https://kubernetes.io/docs/concepts/configuration/configmap/"),
    _r("k8s-stringdata-plaintext", "비밀", "warn", "Secret 의 `stringData` 에 평문",
       "저장소에 평문으로 들어갑니다. `data` 의 base64 도 암호화가 아니라 인코딩일 뿐입니다.",
       "저장소에는 키 이름만 두고 값은 External Secrets·Sealed Secrets·저장소 주입으로 넣는다.",
       "https://kubernetes.io/docs/concepts/configuration/secret/"),
    _r("code-literal-secret", "비밀", "block", "코드에 박힌 비밀 상수",
       "커밋 한 번이면 저장소를 본 모두가 갖게 되고, git 이력에서는 지워도 남습니다.",
       "환경변수로 옮기고, 커밋된 키는 회전한다."),
    _r("env-dump", "비밀", "block", "환경변수를 통째로 출력",
       "`print(os.environ)`·`console.log(process.env)` 는 이 앱의 모든 비밀을 로그에 남깁니다. 로그는 보통 오래 보관됩니다.",
       "필요한 키만 골라 출력하고, 값은 마스킹한다."),
    _r("dockerfile-env-secret", "비밀", "block", "Dockerfile `ENV` 에 비밀",
       "ENV 값은 이미지 설정과 히스토리에 남아 이미지를 받은 사람이 읽습니다.",
       "`ENV` 에는 기본값만 두고, 비밀은 실행할 때 주입한다.",
       "https://docs.docker.com/build/building/secrets/"),
    _r("dockerfile-arg-secret", "비밀", "warn", "빌드 인자(`ARG`)로 비밀",
       "ARG 값은 빌드 캐시와 `docker history` 에 남습니다. 멀티스테이지로 지워도 히스토리에는 남습니다.",
       "BuildKit secret(`RUN --mount=type=secret`)을 쓴다.",
       "https://docs.docker.com/build/building/secrets/"),
    _r("ci-echo-secret", "비밀", "block", "CI 로그에 비밀을 echo",
       "GitHub 은 등록된 secret 을 마스킹하지만, 가공한 값·URL 인코딩·일부만 잘라 찍은 값은 마스킹을 빠져나갑니다.",
       "`echo` 를 지우고, 디버깅은 `set -x` 없이 한다.",
       "https://docs.github.com/en/actions/security-guides/security-hardening-for-github-actions"),
    _r("url-credentials", "비밀", "block", "URL 안에 아이디·비밀번호",
       "연결 문자열은 로그·오류 메시지·모니터링에 그대로 찍히는 일이 많습니다.",
       "호스트·사용자·비밀번호를 각각의 키로 나누고, 로그에서 URL 을 마스킹한다."),
    _r("store-token-in-env", "비밀", "block", "비밀 저장소의 토큰이 앱 환경에 있다",
       "앱이 저장소 전체를 읽을 수 있게 되고, 이 토큰 하나가 새면 앱 비밀이 아니라 저장소 전부가 샙니다.",
       "앱에는 필요한 비밀 값만 주입하고, 저장소 토큰은 배포 파이프라인에만 둔다.",
       "https://infisical.com/docs/integrations/overview"),

    # ------------------------------------------------------------ 배포
    _r("env-not-gitignored", "배포", "block", "`.env` 가 gitignore 대상이 아니다",
       "`git add .` 한 번에 실제 비밀이 커밋됩니다.",
       "`.gitignore` 에 `.env` 와 `.env.*` 를 넣고 `!.env.example` 로 견본만 남긴다."),
    _r("env-tracked-in-git", "배포", "block", "`.env` 가 이미 git 에 추적된다",
       "gitignore 는 이미 추적된 파일을 막지 못합니다. 이력에 값이 남아 있습니다.",
       "`git rm --cached .env` 로 추적을 풀고, 이력의 비밀은 회전한다."),
    _r("compose-interpolation-undeclared", "배포", "block", "compose 의 `${VAR}` 를 아무도 선언하지 않는다",
       "`docker compose up` 은 빈 문자열을 넣고, `${VAR:?}` 면 그 자리에서 실패합니다. 로컬에서만 되던 이유가 됩니다.",
       "`.env`(또는 `--env-file`)에 키를 넣고, 필수는 `${VAR:?설명}` 으로 표시한다.",
       "https://docs.docker.com/compose/environment-variables/"),
    _r("compose-env-file-missing", "배포", "warn", "`env_file` 이 가리키는 파일이 없다",
       "`docker compose up` 이 파일을 찾지 못해 시작하지 않습니다.",
       "파일을 만들거나 `.env.example` 에서 복사하는 단계를 README 에 적는다.",
       "https://docs.docker.com/compose/environment-variables/"),
    _r("k8s-envfrom-target-missing", "배포", "block", "`envFrom` 이 가리키는 오브젝트가 없다",
       "Pod 가 `CreateContainerConfigError` 로 뜨지 않습니다. 배포는 성공한 것처럼 보이고 Pod 만 실패합니다.",
       "같은 네임스페이스에 ConfigMap/Secret 을 만들거나, 이름을 고친다.",
       "https://kubernetes.io/docs/tasks/inject-data-application/"),
    _r("k8s-secretref-key-missing", "배포", "block", "`secretKeyRef` 의 키가 Secret 에 없다",
       "Pod 가 시작하지 못합니다. 키 이름 하나가 틀린 경우가 대부분입니다.",
       "Secret 의 키 이름과 `secretKeyRef.key` 를 맞춘다.",
       "https://kubernetes.io/docs/concepts/configuration/secret/"),
    _r("k8s-configmapref-key-missing", "배포", "block", "`configMapKeyRef` 의 키가 ConfigMap 에 없다",
       "Pod 가 시작하지 못합니다.",
       "ConfigMap 의 키 이름과 맞춘다.",
       "https://kubernetes.io/docs/concepts/configuration/configmap/"),
    _r("k8s-secretref-missing", "배포", "warn", "`secretKeyRef` 가 가리키는 Secret 이 저장소에 없다",
       "저장소 밖에서 만드는 Secret 일 수 있습니다. 그렇다면 이 매니페스트만으로는 배포할 수 없습니다.",
       "외부에서 만든다면 README·주석에 이름과 만드는 방법을 적는다.",
       "https://kubernetes.io/docs/concepts/configuration/secret/"),
    _r("required-at-import", "배포", "block", "모듈을 읽는 순간 필수 키를 요구한다",
       "빌드·테스트·마이그레이션처럼 앱을 띄우지 않는 단계에서도 즉시 실패합니다. 설정 모듈 맨 위에서 흔합니다.",
       "설정을 함수 안에서 읽거나, 검증을 시작 시점 한 곳으로 모은다."),
    _r("dockerfile-env-not-documented", "배포", "warn", "Dockerfile 의 `ENV` 기본값이 견본에 없다",
       "이미지에 박힌 기본값과 문서가 갈라집니다. 운영에서 바꿀 수 있는 키인지 알 수 없습니다.",
       "`.env.example` 에 키를 넣고 기본값을 주석으로 적는다."),
    _r("prod-env-missing-key", "배포", "block", "이 환경의 파일에 필수 키가 빠졌다",
       "`--env production` 으로 지목한 파일에, 코드가 기본값 없이 읽는 키가 없습니다.",
       "해당 환경 파일이나 저장소 주입 목록에 키를 넣는다."),
    _r("secret-in-workload-env", "배포", "block", "매니페스트 `env.value` 에 비밀",
       "매니페스트는 커밋되고, 값은 `kubectl get pod -o yaml` 에 그대로 보입니다.",
       "`valueFrom.secretKeyRef` 로 바꾼다.",
       "https://kubernetes.io/docs/concepts/configuration/secret/"),

    # ------------------------------------------------------------ 저장소
    _r("store-inventory-has-values", "저장소", "block", "저장소 목록에 값이 섞여 있다",
       "키 이름만 받아야 하는 자리에 값이 들어 있습니다. 이 도구는 값을 읽지 않고, 읽었다면 보고서·로그에 남을 수 있습니다.",
       "`secretValue`·`value` 를 지우고 키 이름만 내보낸다 (`infisical secrets --plain` 대신 이름만).",
       "https://infisical.com/docs/cli/overview"),
    _r("store-key-not-declared", "저장소", "warn", "저장소에만 있는 키",
       "운영에는 주입되지만 코드·견본 어디에도 없습니다. 쓰지 않는 키이거나, 이름이 바뀐 채 남은 키입니다.",
       "코드에서 쓰는 이름과 맞추고, 안 쓰는 키는 저장소에서 정리한다."),
    _r("declared-key-missing-in-store", "저장소", "warn", "견본의 비밀 키가 저장소에 없다",
       "운영에서 이 키를 어디서 넣는지 목록에 없습니다. 배포할 때 빈 값이 됩니다.",
       "저장소의 해당 환경·폴더에 키를 만들거나, 견본에서 지운다.", "https://infisical.com/docs/cli/overview"),
    _r("store-environment-missing", "저장소", "warn", "지목한 환경이 저장소 목록에 없다",
       "`--env production` 으로 봤지만 목록에 그 환경이 없습니다. 다른 환경의 키를 운영에 쓰게 될 수 있습니다.",
       "저장소에서 환경을 만들거나 `--env` 를 실제 이름으로 바꾼다."),
    _r("store-path-mismatch", "저장소", "info", "같은 키가 여러 경로에 있다",
       "폴더·환경마다 같은 이름의 키가 있으면 어느 값이 이기는지 배포 도구마다 다릅니다.",
       "한 경로만 정본으로 두고 나머지는 지운다."),
]}

AREAS = ("문법", "계약", "비밀", "배포", "저장소")


# ---------------------------------------------------------------- helpers

def _layers(proj: Project, kind: str) -> list[Layer]:
    return [l for l in proj.layers if l.kind == kind]


def _find(layer: Layer | None, key: str):
    return layer.get(key) if layer else None


def _required(proj: Project) -> set[str]:
    return {u.key for u in proj.usages if u.access == "hard" and not u.dynamic}


def _has_default(proj: Project, key: str) -> bool:
    return any(u.key == key and u.default is not None for u in proj.usages)


def _finding(rule: str, message: str, layer: Layer | None = None, entry=None, path: str = "", line: int = 0,
             key: str = "", detail: str = "") -> Finding:
    r = RULES[rule]
    return Finding(rule=rule, severity=r.severity, message=message,
                   path=path or (layer.path if layer else ""),
                   line=line or (entry.line if entry is not None else 0),
                   key=key or (entry.key if entry is not None else ""),
                   layer=layer.name if layer else "", detail=detail)


def _declared_by_kind(proj: Project) -> dict[str, set[str]]:
    out: dict[str, set[str]] = defaultdict(set)
    for l in proj.layers:
        out[l.kind] |= l.keys()
    return out


def _all_declared(proj: Project) -> set[str]:
    out = set()
    for l in proj.layers:
        out |= l.keys()
    out |= {r.env for r in proj.refs if r.env}
    return out


# ---------------------------------------------------------------- checks

def check_syntax(proj: Project) -> list[Finding]:
    out: list[Finding] = []
    for layer in proj.layers:
        if layer.kind not in (EXAMPLE, LOCAL):
            continue
        if layer.meta.get("crlf"):
            out.append(_finding("dotenv-crlf", "줄바꿈이 CRLF 입니다 — 값 끝에 `\\r` 이 붙을 수 있습니다.", layer, line=1))
        if layer.meta.get("bom"):
            out.append(_finding("dotenv-bom", "파일 앞에 BOM 이 있어 첫 키 이름이 바뀝니다.", layer, line=1))
        defined: set[str] = set()
        for e in layer.entries:
            if e.has("export"):
                out.append(_finding("dotenv-export-prefix", f"`export {e.key}=…` — Docker `--env-file` 은 이 줄을 키 `export {e.key}` 로 봅니다.", layer, e))
            if e.has("space-around"):
                out.append(_finding("dotenv-space-around-equals", f"`{e.key} =` — 등호 앞뒤 공백.", layer, e))
            if e.has("inline-comment"):
                out.append(_finding("dotenv-inline-comment", f"`{e.key}` 값 뒤에 `#` 주석이 붙어 있습니다.", layer, e))
            if e.has("single-quoted") and "${" in (e.value or ""):
                out.append(_finding("dotenv-single-quote-literal", f"`{e.key}` 는 홑따옴표라 `${{…}}` 가 펼쳐지지 않습니다.", layer, e))
            if e.has("multiline") or e.has("escaped-newline"):
                out.append(_finding("dotenv-multiline", f"`{e.key}` 값이 여러 줄입니다.", layer, e))
            if e.has("duplicate"):
                out.append(_finding("dotenv-duplicate-key", f"`{e.key}` 가 두 번 선언됐습니다 — 마지막 값만 남습니다.", layer, e))
            if e.has("empty"):
                out.append(_finding("dotenv-empty-value", f"`{e.key}` 가 빈 값입니다.", layer, e))
            if e.has("lowercase"):
                out.append(_finding("dotenv-lowercase-key", f"`{e.key}` 에 소문자가 있습니다.", layer, e))
            if e.has("invalid-key"):
                out.append(_finding("dotenv-invalid-key", f"`{e.key}` 는 환경변수 이름으로 쓸 수 없습니다.", layer, e))
            if e.has("no-equals"):
                out.append(_finding("dotenv-bare-key", f"`{e.key}` 는 값 없이 키만 있습니다.", layer, e))
            for (line, key, ref) in layer.meta.get("expansions", []):
                if key == e.key and ref not in defined and ref != key:
                    out.append(_finding("dotenv-undefined-expansion", f"`{key}` 의 `${{{ref}}}` 가 이 줄 앞에서 정의되지 않았습니다.", layer, e, detail=ref))
            if e.key and not e.has("no-equals"):
                defined.add(e.key)
    return out


def check_contract(proj: Project) -> list[Finding]:
    out: list[Finding] = []
    declared = _all_declared(proj)
    used = proj.used_keys()
    examples = proj.docs()
    example_keys = proj.doc_keys()

    for key in sorted(used - declared):
        if key in RUNTIME_KEYS:
            continue
        usage = next((u for u in proj.usages if u.key == key), None)
        out.append(Finding(rule="key-used-not-declared", severity=RULES["key-used-not-declared"].severity,
                           message=f"`{key}` 를 코드·compose 가 읽는데 `.env.example`·매니페스트 어디에도 없습니다.",
                           path=usage.path if usage else "", line=usage.line if usage else 0,
                           key=key))

    compose_keys = _declared_any(proj, (WORKLOAD, SECRET, CONFIGMAP, COMPOSE, DOCKERFILE))
    compose_keys |= {r.env for r in proj.refs if r.env}
    for key in sorted(example_keys - used - compose_keys):
        if key in RUNTIME_KEYS:
            continue
        home = next(((l, e) for l in examples for e in l.entries if e.key == key), None)
        out.append(_finding("key-declared-not-used", f"`{key}` 는 견본에만 있고 코드가 읽지 않습니다.",
                            home[0] if home else None, home[1] if home else None, key=key))

    for key in sorted(_required(proj)):
        if _has_default(proj, key):
            continue
        for layer in examples:
            e = layer.get(key)
            if e is not None and (e.value is None or e.value.strip() == ""):
                out.append(_finding("key-required-but-empty", f"`{key}` 는 기본값 없이 읽히는데 견본 값이 비어 있습니다.", layer, e))

    for layer in examples:
        for e in layer.entries:
            if e.value and not K.is_placeholder(e.value):
                local_vals = {le.value for ll in proj.layers if ll.kind == LOCAL
                              for le in ll.entries if le.key == e.key and le.value}
                for lv in local_vals:
                    if lv and lv != e.value and not K.is_secret_name(e.key):
                        out.append(_finding("key-default-mismatch",
                                            f"`{e.key}`: 견본 `{K.mask_value(e.value, e.key)}` vs .env `{K.mask_value(lv, e.key)}`.",
                                            layer, e, detail="value-diff"))
                        break

    for layer in proj.layers:
        if layer.kind != LOCAL:
            continue
        for e in layer.entries:
            if e.key not in example_keys and e.key not in RUNTIME_KEYS and not e.has("no-equals"):
                if examples:
                    out.append(_finding("key-only-in-local-env", f"`{e.key}` 가 `{layer.name}` 에는 있고 견본에는 없습니다.", layer, e))

    if used and not examples:
        out.append(Finding(rule="no-example-file", severity=RULES["no-example-file"].severity,
                           message=f"코드가 {len(used - RUNTIME_KEYS)}개 키를 읽지만 `.env.example` 이 없습니다.", path=""))

    for layer in examples:
        for e in layer.entries:
            if e.value and K.has_url_credentials(e.value):
                out.append(_finding("example-url-credentials", f"`{e.key}` 견본 URL 에 아이디·비밀번호가 있습니다 (사용자 `{K.auth_in_url(e.value)}`).", layer, e))
            elif e.value and K.looks_like_secret(e.value):
                kind = K.secret_kind(e.value) or "비밀처럼 보이는 값"
                out.append(_finding("example-value-real-secret", f"`{e.key}` 견본 값이 {kind} 입니다 ({K.mask_value(e.value, e.key)}).", layer, e))

    # 대소문자만 다른 이름
    by_norm: dict[str, set[str]] = defaultdict(set)
    first_seen: dict[str, tuple] = {}
    for l in proj.layers:
        if l.kind not in (EXAMPLE, LOCAL, COMPOSE, WORKLOAD, DOCKERFILE, WORKFLOW):
            continue
        for e in l.entries:
            by_norm[K.normalize(e.key)].add(e.key)
            first_seen.setdefault(e.key, (l, e))
    for norm, names in sorted(by_norm.items()):
        if len(names) > 1:
            sample = sorted(names)
            home = first_seen.get(sample[1])
            out.append(_finding("key-case-drift", f"`{sample[0]}` 와 `{sample[1]}` 가 대소문자만 다릅니다.",
                                home[0] if home else None, home[1] if home else None, key=sample[1]))

    concepts: dict[str, set[str]] = defaultdict(set)
    for key in _all_declared(proj):
        concepts[K.concept(key)].add(key)
    for concept, names in sorted(concepts.items()):
        if len(names) >= 3:
            out.append(Finding(rule="key-alias-cluster", severity=RULES["key-alias-cluster"].severity,
                               message="·".join(f"`{n}`" for n in sorted(names)) + " 가 같은 뜻으로 보입니다.",
                               key=sorted(names)[0]))

    for layer in examples:
        if not layer.entries:
            continue
        empty = sum(1 for e in layer.entries if e.has("empty"))
        if len(layer.entries) >= 5 and empty / len(layer.entries) > 0.4 and not _has_comments(layer.path, proj.root):
            out.append(_finding("example-thin-docs", f"{len(layer.entries)}개 중 {empty}개가 빈 값이고 설명 주석이 없습니다.", layer, line=1))
    return out


def _declared_any(proj: Project, kinds) -> set[str]:
    out = set()
    for l in proj.layers:
        if l.kind in kinds:
            out |= l.keys()
    return out


def _has_comments(path: str, root: str) -> bool:
    from pathlib import Path
    try:
        p = Path(root) / path if root and not Path(path).is_absolute() else Path(path)
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return any(line.strip().startswith("#") for line in text.splitlines())


def check_secrets(proj: Project) -> list[Finding]:
    out: list[Finding] = []
    for layer in proj.layers:
        for e in layer.entries:
            prefix = K.public_prefix(e.key)
            if prefix and K.is_loosely_secret_name(e.key) and not K.is_publishable(e.key):
                out.append(_finding("public-prefix-secret", f"`{e.key}` 는 `{prefix}` 접두사라 클라이언트 번들에 들어갑니다.", layer, e))
            if layer.kind in (EXAMPLE, LOCAL) and e.key.upper() in STORE_AUTH_KEYS:
                out.append(_finding("store-token-in-env", f"`{e.key}` — 저장소 토큰이 앱 환경 파일에 있습니다.", layer, e))
            if layer.kind not in (EXAMPLE, LOCAL) and e.value and K.has_url_credentials(e.value):
                out.append(_finding("url-credentials", f"`{e.key}` 값 URL 에 아이디·비밀번호가 있습니다 (사용자 `{K.auth_in_url(e.value)}`).", layer, e))
            if layer.kind == "compose" and e.has("secret-value"):
                out.append(_finding("compose-hardcoded-secret", f"`{e.key}` 값이 compose 파일에 그대로 있습니다 ({K.mask_value(e.value, e.key)}).", layer, e))
            if layer.kind == CONFIGMAP and (e.has("secret-value") or (
                    K.is_strict_secret_name(e.key) and not K.is_placeholder(e.value))):
                out.append(_finding("secret-in-configmap", f"`{e.key}` 는 비밀인데 ConfigMap 에 있습니다.", layer, e))
            if layer.kind == SECRET and e.has("stringdata"):
                out.append(_finding("k8s-stringdata-plaintext", f"`{e.key}` 가 Secret 의 `stringData`(평문)에 있습니다.", layer, e))
            if layer.kind == WORKLOAD and e.has("secret-value"):
                out.append(_finding("secret-in-workload-env", f"`{e.key}` 값이 매니페스트에 그대로 있습니다 ({K.mask_value(e.value, e.key)}).", layer, e))
            if layer.kind == DOCKERFILE and e.has("secret-value"):
                rule = "dockerfile-arg-secret" if e.has("build-arg") else "dockerfile-env-secret"
                how = "ARG" if e.has("build-arg") else "ENV"
                out.append(_finding(rule, f"`{how} {e.key}` 에 비밀 값이 있습니다 ({K.mask_value(e.value, e.key)}).", layer, e))

    for u in proj.usages:
        if u.default and K.looks_like_secret(u.default):
            out.append(Finding(rule="code-fallback-secret", severity=RULES["code-fallback-secret"].severity,
                               message=f"`{u.key}` 의 기본값이 비밀처럼 보입니다 ({K.mask_value(u.default, u.key)}).",
                               path=u.path, line=u.line, key=u.key))
    for note in proj.code_notes:
        if note.kind == "dump":
            out.append(Finding(rule="env-dump", severity=RULES["env-dump"].severity,
                               message="환경변수를 통째로 출력합니다.", path=note.path, line=note.line))
        elif note.kind == "literal" and K.looks_like_secret(note.value):
            out.append(Finding(rule="code-literal-secret", severity=RULES["code-literal-secret"].severity,
                               message=f"`{note.key}` 에 비밀처럼 보이는 문자열이 박혀 있습니다 ({K.mask_value(note.value, note.key)}).",
                               path=note.path, line=note.line, key=note.key))
        elif note.kind == "echo":
            out.append(Finding(rule="ci-echo-secret", severity=RULES["ci-echo-secret"].severity,
                               message="스크립트가 비밀 값을 출력합니다.", path=note.path, line=note.line, key=note.key))
    return out


def check_deploy(proj: Project) -> list[Finding]:
    out: list[Finding] = []
    root_layer = proj.git.get("gitignore")
    local_layers = [l for l in proj.layers if l.kind == LOCAL]

    for layer in local_layers:
        from .settings import gitignore_covers
        if root_layer is not None and not gitignore_covers(root_layer, layer.path):
            out.append(_finding("env-not-gitignored", f"`{layer.path}` 가 `.gitignore` 로 덮이지 않습니다.", layer, line=0))
        elif root_layer is None:
            out.append(_finding("env-not-gitignored", f"`{layer.path}` 가 있는데 `.gitignore` 가 없습니다.", layer, line=0))
        tracked = proj.git.get("tracked") or []
        if layer.path in tracked:
            out.append(_finding("env-tracked-in-git", f"`{layer.path}` 가 git 에 추적되고 있습니다.", layer, line=0))

    declared = _all_declared(proj)
    for u in proj.usages:
        if u.language == "compose":
            if u.key not in declared:
                label = "필수(`${VAR:?}`)" if u.access == "hard" else "빈 값"
                out.append(Finding(rule="compose-interpolation-undeclared", severity=RULES["compose-interpolation-undeclared"].severity,
                                   message=f"compose 의 `${{{u.key}}}` 를 선언한 층이 없습니다 — `up` 하면 {label}이 들어갑니다.",
                                   path=u.path, line=u.line, key=u.key))

    from pathlib import Path as _P
    base = _P(proj.root)
    for layer in proj.layers:
        if layer.kind != "compose":
            continue
        for item in layer.meta.get("env_files", []):
            f = _P(str(item["file"]))
            candidate = f if f.is_absolute() else base / f
            if not candidate.exists():
                out.append(_finding("compose-env-file-missing", f"`env_file: {item['file']}` 파일이 없습니다.", layer, line=0,
                                    detail=str(item["service"])))

    cfg = {l.meta.get("object"): l for l in proj.layers if l.kind == CONFIGMAP}
    sec = {l.meta.get("object"): l for l in proj.layers if l.kind == SECRET}
    for ref in proj.refs:
        target = (sec if ref.kind == "secret" else cfg).get(ref.name)
        if ref.key:
            if target is None:
                if ref.kind == "secret":
                    out.append(Finding(rule="k8s-secretref-missing", severity=RULES["k8s-secretref-missing"].severity,
                                       message=f"`{ref.env}` 가 가리키는 Secret `{ref.name}` 이 저장소에 없습니다.",
                                       path=ref.path, line=ref.line, key=ref.env))
                else:
                    out.append(Finding(rule="k8s-envfrom-target-missing", severity=RULES["k8s-envfrom-target-missing"].severity,
                                       message=f"`{ref.env}` 가 가리키는 ConfigMap `{ref.name}` 이 저장소에 없습니다.",
                                       path=ref.path, line=ref.line, key=ref.env))
            elif ref.key not in target.keys():
                rule = "k8s-secretref-key-missing" if ref.kind == "secret" else "k8s-configmapref-key-missing"
                kind = "Secret" if ref.kind == "secret" else "ConfigMap"
                out.append(Finding(rule=rule, severity=RULES[rule].severity,
                                   message=f"`{ref.env}` 가 가리키는 {kind} `{ref.name}` 에 `{ref.key}` 키가 없습니다.",
                                   path=ref.path, line=ref.line, key=ref.env))
        else:
            if target is None:
                rule = "k8s-envfrom-target-missing"
                kind = "Secret" if ref.kind == "secret" else "ConfigMap"
                out.append(Finding(rule=rule, severity=RULES[rule].severity,
                                   message=f"`envFrom` 이 가리키는 {kind} `{ref.name}` 이 저장소에 없습니다.",
                                   path=ref.path, line=ref.line))

    for u in proj.usages:
        if u.access == "hard" and u.scope == "top" and u.language in ("python", "javascript", "typescript", "go", "ruby", "php", "shell"):
            out.append(Finding(rule="required-at-import", severity=RULES["required-at-import"].severity,
                               message=f"`{u.key}` 를 모듈 최상위에서 바로 읽습니다 ({u.language}).",
                               path=u.path, line=u.line, key=u.key))

    example_keys = proj.doc_keys()
    for layer in proj.layers:
        if layer.kind != DOCKERFILE:
            continue
        for e in layer.entries:
            if e.has("build-arg"):
                continue
            if e.key in example_keys or e.key in RUNTIME_KEYS:
                continue
            read_by_code = any(u.key == e.key for u in proj.usages)
            if read_by_code:
                out.append(_finding("dockerfile-env-not-documented", f"`ENV {e.key}` 의 기본값이 견본에 없습니다.", layer, e))

    target = proj.git.get("target_env")
    if target:
        names = {f".env.{target}", f".env.{target}.local"}
        target_layer = next((l for l in proj.layers if l.kind == LOCAL and l.path.split("/")[-1] in names), None)
        if target_layer is not None:
            have = target_layer.keys()
            for key in sorted(_required(proj) - have):
                if key in RUNTIME_KEYS or _has_default(proj, key):
                    continue
                out.append(_finding("prod-env-missing-key", f"`{target_layer.path}` 에 필수 키 `{key}` 가 없습니다.", target_layer, line=0, key=key))
    return out


def check_store(proj: Project) -> list[Finding]:
    out: list[Finding] = []
    stores = _layers(proj, STORE)
    if not stores:
        return out
    for layer in stores:
        if layer.meta.get("has_values"):
            out.append(_finding("store-inventory-has-values", "저장소 목록에 값이 들어 있습니다 — 이 도구는 값을 읽지 않습니다.", layer, line=0))
        store_keys = layer.keys()
        declared = proj.declared_keys((EXAMPLE, LOCAL, "compose", CONFIGMAP, SECRET, WORKLOAD, DOCKERFILE))
        used = proj.used_keys()
        for key in sorted(store_keys - declared - used):
            out.append(_finding("store-key-not-declared", f"`{key}` 는 저장소 목록에만 있습니다.", layer, key=key))
        for key in sorted(k for k in proj.doc_keys() if K.is_secret_name(k) and k not in store_keys):
            out.append(_finding("declared-key-missing-in-store", f"견본의 비밀 키 `{key}` 가 저장소 목록에 없습니다.", layer, key=key))
        target = proj.git.get("target_env")
        envs = {e.service for e in layer.entries if e.service}
        for src in layer.meta.get("sources") or []:
            if src.get("environment"):
                envs.add(str(src["environment"]))
        if target and envs and target not in envs:
            out.append(_finding("store-environment-missing", f"`--env {target}` 이지만 저장소 목록의 환경은 {', '.join(sorted(envs))} 입니다.", layer, line=0))
        paths: dict[str, set[str]] = defaultdict(set)
        for e in layer.entries:
            if e.service or e.source:
                paths[e.key].add("|".join([e.service, e.source]).strip("|"))
        for key, where in sorted(paths.items()):
            if len(where) > 1:
                out.append(_finding("store-path-mismatch", f"`{key}` 가 {len(where)}개 경로에 있습니다: {', '.join(sorted(where))}.", layer, key=key))
    return out


CHECKS = (check_syntax, check_contract, check_secrets, check_deploy, check_store)


def all_findings(proj: Project) -> list[Finding]:
    out: list[Finding] = []
    for check in CHECKS:
        out.extend(check(proj))
    # 같은 규칙·자리 중복 제거
    seen = set()
    unique: list[Finding] = []
    for f in sorted(out, key=lambda x: x.sort_key()):
        sig = (f.rule, f.path, f.line, f.key)
        if sig in seen:
            continue
        seen.add(sig)
        unique.append(f)
    return unique
