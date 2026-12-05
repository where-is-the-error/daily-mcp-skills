"""규칙 — 하나씩 '걸리는 예'와 '안 걸리는 예'를 붙여 둔다.

테스트에 쓰는 값은 전부 가짜다 (AKIA 뒤 A, ghp_ 뒤 x).
"""

from __future__ import annotations

import pytest

from docker_guard.model import Context, ContextEntry

from conftest import audit, ids, not_found, severities

AWS = "AKIA" + "A" * 16
GH = "ghp_" + "x" * 36


def caught(rule: str, text: str) -> None:
    result = audit(text)
    assert rule in ids(result), f"{rule} 가 안 걸렸습니다: {sorted(ids(result))}"


def clean(rule: str, text: str) -> None:
    result = audit(text)
    assert rule not in ids(result), f"{rule} 가 걸렸습니다: {result.findings}"


BASE = "FROM alpine:3.20\n"


# ── 기반 ─────────────────────────────────────────────────────────────
def test_base_no_tag():
    caught("base-no-tag", "FROM nginx\n")
    clean("base-no-tag", "FROM nginx:1.27\n")


def test_base_latest():
    caught("base-latest", "FROM nginx:latest\n")
    clean("base-latest", "FROM nginx:1.27\n")


def test_base_no_digest():
    caught("base-no-digest", "FROM nginx:1.27\n")
    clean("base-no-digest", "FROM nginx:1.27@sha256:" + "a" * 64 + "\n")


def test_base_digest_without_tag():
    clean("base-no-tag", "FROM nginx@sha256:" + "a" * 64 + "\n")


@pytest.mark.parametrize("image", ["node:16", "python:3.8", "ubuntu:20.04", "debian:10",
                                    "alpine:3.16", "php:7.4", "mysql:5.7", "postgres:13",
                                    "ruby:2.7", "centos:7"])
def test_base_eol(image):
    caught("base-eol", f"FROM {image}\n")


@pytest.mark.parametrize("image", ["node:22", "python:3.12", "ubuntu:24.04", "alpine:3.20",
                                    "php:8.3", "postgres:16", "debian:12"])
def test_base_supported(image):
    clean("base-eol", f"FROM {image}\n")


# ── 사용자 ───────────────────────────────────────────────────────────
def test_user_root_by_default():
    caught("user-root", BASE)
    assert severities(audit(BASE), "user-root") == ["warn"]
    clean("user-root-explicit", BASE)


@pytest.mark.parametrize("user", ["app", "10001", "node", "10001:10001"])
def test_user_not_root(user):
    clean("user-root", BASE + f"USER {user}\n")


def test_user_root_last():
    caught("user-root-explicit", BASE + "USER app\nUSER root\n")


def test_user_zero():
    caught("user-root-explicit", BASE + "USER 0\n")
    assert severities(audit(BASE + "USER 0\n"), "user-root-explicit") == ["block"]


def test_final_stage_only():
    text = "FROM alpine AS build\nUSER root\nFROM alpine\nUSER app\n"
    clean("user-root", text)
    clean("user-root-explicit", text)


def test_user_sudo():
    caught("user-sudo", BASE + "RUN apt-get install -y sudo\n")
    clean("user-sudo", BASE + "RUN apt-get install -y curl\n")


def test_world_writable():
    caught("perm-world-writable", BASE + "RUN chmod 777 /app\n")
    caught("perm-world-writable", BASE + "RUN chmod -R 777 /app\n")
    caught("perm-world-writable", BASE + "RUN chmod a+rwx /app\n")
    clean("perm-world-writable", BASE + "RUN chmod 755 /app\n")


# ── 비밀 ─────────────────────────────────────────────────────────────
def test_arg_secret_default():
    caught("arg-secret-default", BASE + "ARG API_KEY=abcd1234\n")
    clean("arg-secret-default", BASE + "ARG API_KEY\n")


def test_arg_secret_declared():
    caught("arg-secret-declared", BASE + "ARG API_KEY\n")


def test_arg_ordinary_is_not_secret():
    clean("arg-secret-default", BASE + "ARG VERSION=1.2.3\n")
    clean("arg-secret-declared", BASE + "ARG VERSION=1.2.3\n")


def test_env_secret_literal():
    caught("env-secret-literal", BASE + "ENV DATABASE_PASSWORD=hunter2-not-real\n")
    clean("env-secret-literal", BASE + "ENV DATABASE_PASSWORD=${DB_PASSWORD}\n")


def test_env_secret_from_arg():
    caught("env-secret-from-arg", BASE + "ENV DATABASE_PASSWORD=$DB_PASSWORD\n")


def test_secret_in_run():
    caught("secret-in-instruction", BASE + f"RUN echo {GH} > /tmp/x\n")
    clean("secret-in-instruction", BASE + "RUN echo hello > /tmp/x\n")


def test_secret_in_label():
    caught("secret-in-instruction", BASE + f"LABEL token={AWS}\n")


def test_copy_secret_file():
    caught("copy-secret-file", BASE + "COPY .env /app/.env\n")
    caught("copy-secret-file", BASE + "COPY id_rsa /root/.ssh/id_rsa\n")
    caught("copy-secret-file", BASE + "ADD server.key /etc/ssl/\n")
    clean("copy-secret-file", BASE + "COPY app.py /app/\n")


def test_url_credentials():
    caught("url-credentials", BASE + "RUN git clone https://user:s3cret@git.example.com/r.git\n")
    clean("url-credentials", BASE + "RUN git clone https://git.example.com/r.git\n")


def test_auth_header():
    caught("curl-auth-header", BASE + 'RUN curl -H "Authorization: Bearer abc" https://x\n')
    clean("curl-auth-header", BASE + "RUN curl -fsSL https://x\n")


def test_secret_no_mount():
    caught("secret-no-mount", BASE + "ARG API_KEY=abcd1234\n")
    clean("secret-no-mount", BASE + "ARG API_KEY\nRUN --mount=type=secret,id=key cat /run/secrets/key\n")


# ── 컨텍스트 결합 ────────────────────────────────────────────────────
def test_ignore_missing(context):
    ctx = context()
    result = audit("FROM alpine\nCOPY . .\n", context=ctx)
    assert "ignore-missing" in ids(result)


def test_ignore_present(context):
    ctx = context(".env\nnode_modules\n.git\nid_rsa\n")
    result = audit("FROM alpine\nCOPY . .\n", context=ctx)
    not_found(result, "ignore-missing")


def test_context_secret_file(context):
    ctx = context()
    result = audit("FROM alpine\nCOPY . .\n", context=ctx)
    assert "context-secret-file" in ids(result)


def test_context_secret_values(context):
    from docker_guard import ignore as ig
    assert ig.secret_values(context())


def test_context_secret_value_rule(context):
    from docker_guard.rules import context_findings
    findings = context_findings(context())
    assert "context-secret-value" in {f.rule.id for f in findings}
    hit = next(f for f in findings if f.rule.id == "context-secret-value")
    assert "hunter2" not in hit.detail


def test_copy_dot_secret(context):
    ctx = context()
    result = audit("FROM alpine\nCOPY . .\n", context=ctx)
    item = next(f for f in result.findings if f.rule.id == "copy-dot-secret")
    assert ".env" in item.detail
    assert "id_rsa" in item.detail


def test_copy_dot_secret_absent_when_narrow_copy(context):
    ctx = context()
    result = audit("FROM alpine\nCOPY src ./src\n", context=ctx)
    not_found(result, "copy-dot-secret")


def test_context_vcs(context):
    result = audit("FROM alpine\nCOPY . .\n", context=context())
    assert "context-vcs" in ids(result)


def test_context_noise(context):
    result = audit("FROM alpine\nCOPY . .\n", context=context())
    assert "context-noise" in ids(result)


def test_context_large_synthetic():
    ctx = Context(path="ctx", root=__import__("pathlib").Path("."))
    ctx.entries = [ContextEntry(path="huge.bin", size=120 * 1024 * 1024)]
    from docker_guard.rules import context_findings
    assert any(f.rule.id == "context-large" for f in context_findings(ctx))


def test_context_many_files_synthetic():
    ctx = Context(path="ctx", root=__import__("pathlib").Path("."))
    ctx.entries = [ContextEntry(path=f"f{i}.txt", size=1) for i in range(6001)]
    from docker_guard.rules import context_findings
    assert any(f.rule.id == "context-many-files" for f in context_findings(ctx))


def test_context_clean_small():
    ctx = Context(path="ctx", root=__import__("pathlib").Path("."))
    ctx.entries = [ContextEntry(path="a.txt", size=10)]
    ctx.ignore_file = ".dockerignore"
    from docker_guard.rules import context_findings
    assert context_findings(ctx) == []


# ── ADD / COPY ───────────────────────────────────────────────────────
def test_add_remote():
    caught("add-remote", BASE + "ADD https://example.com/a.tar.gz /app/\n")
    clean("add-remote", BASE + "COPY a.tar.gz /app/\n")


def test_add_archive():
    caught("add-archive", BASE + "ADD app.tar.gz /app/\n")
    caught("add-archive", BASE + "ADD site.zip /app/\n")
    clean("add-archive", BASE + "COPY app.tar.gz /app/\n")


def test_copy_dot_info():
    caught("copy-dot", BASE + "COPY . .\n")
    clean("copy-dot", BASE + "COPY src ./src\n")


# ── 설치 ─────────────────────────────────────────────────────────────
def test_apt_no_recommends():
    caught("apt-no-recommends", BASE + "RUN apt-get install -y curl\n")
    clean("apt-no-recommends", BASE + "RUN apt-get install -y --no-install-recommends curl\n")


def test_apt_no_clean():
    caught("apt-no-clean", BASE + "RUN apt-get install -y --no-install-recommends curl\n")
    clean("apt-no-clean",
          BASE + "RUN apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*\n")


def test_apt_update_separate():
    caught("apt-update-separate", BASE + "RUN apt-get update\n")
    clean("apt-update-separate",
          BASE + "RUN apt-get update && apt-get install -y --no-install-recommends curl "
                 "&& rm -rf /var/lib/apt/lists/*\n")


def test_apt_upgrade():
    caught("apt-upgrade", BASE + "RUN apt-get upgrade -y\n")
    caught("apt-upgrade", BASE + "RUN apt-get dist-upgrade -y\n")
    clean("apt-upgrade", BASE + "RUN apt-get install -y curl\n")


def test_apt_unpinned():
    caught("apt-unpinned", BASE + "RUN apt-get install -y curl\n")
    clean("apt-unpinned", BASE + "RUN apt-get install -y curl=8.5.0-2\n")


def test_apk_unpinned():
    caught("apk-unpinned", BASE + "RUN apk add --no-cache curl\n")
    clean("apk-unpinned", BASE + "RUN apk add --no-cache curl=8.9.1-r0\n")


def test_apk_no_cache():
    caught("apk-no-cache", BASE + "RUN apk add curl\n")
    clean("apk-no-cache", BASE + "RUN apk add --no-cache curl\n")


def test_pip_no_cache():
    caught("pip-no-cache", BASE + "RUN pip install flask\n")
    clean("pip-no-cache", BASE + "RUN pip install --no-cache-dir flask\n")


def test_pip_unpinned():
    caught("pip-unpinned", BASE + "RUN pip install flask requests\n")
    clean("pip-unpinned", BASE + "RUN pip install -r requirements.txt\n")
    clean("pip-unpinned", BASE + "RUN pip install flask==3.0.0\n")


def test_npm_install():
    caught("npm-install", BASE + "RUN npm install\n")
    clean("npm-install", BASE + "RUN npm ci\n")


def test_curl_pipe_shell():
    caught("curl-pipe-shell", BASE + "RUN curl -fsSL https://x/install.sh | sh\n")
    caught("curl-pipe-shell", BASE + "RUN wget -qO- https://x | bash\n")
    clean("curl-pipe-shell", BASE + "RUN curl -fsSL -o /tmp/i.sh https://x/install.sh\n")


def test_curl_no_fail():
    caught("curl-no-fail", BASE + "RUN curl -sSL https://x -o /tmp/a\n")
    clean("curl-no-fail", BASE + "RUN curl -fsSL https://x -o /tmp/a\n")
    clean("curl-no-fail", BASE + "RUN apt-get install -y curl\n")


def test_download_no_checksum():
    caught("download-no-checksum", BASE + "RUN curl -fsSL -o /tmp/a https://x/a\n")
    clean("download-no-checksum",
          BASE + 'RUN curl -fsSL -o /tmp/a https://x/a && echo "abc  /tmp/a" | sha256sum -c -\n')


# ── 레이어 ───────────────────────────────────────────────────────────
def test_rm_separate_run():
    caught("rm-separate-run", BASE + "RUN rm -rf /tmp/build\n")
    clean("rm-separate-run", BASE + "RUN mkdir -p /tmp/build && touch /tmp/build/a && rm -rf /tmp/build\n")


def test_cache_order():
    caught("cache-order", BASE + "COPY . .\nRUN pip install -r requirements.txt\n")
    clean("cache-order",
          BASE + "COPY requirements.txt .\nRUN pip install -r requirements.txt\nCOPY . .\n")


def test_many_run():
    caught("many-run", BASE + "".join(f"RUN echo {i}\n" for i in range(3)))
    clean("many-run", BASE + "RUN echo 1\nRUN echo 2\nENV A=1\nRUN echo 3\n")


# ── 실행 ─────────────────────────────────────────────────────────────
def test_no_cmd():
    caught("no-cmd", BASE + "USER app\n")
    clean("no-cmd", BASE + 'USER app\nCMD ["true"]\n')


def test_shell_form_cmd():
    caught("shell-form-cmd", BASE + "CMD npm start\n")
    clean("shell-form-cmd", BASE + 'CMD ["npm", "start"]\n')


def test_no_healthcheck():
    caught("no-healthcheck", BASE + 'CMD ["true"]\n')
    clean("no-healthcheck", BASE + 'CMD ["true"]\nHEALTHCHECK CMD curl -f http://localhost/ || exit 1\n')


def test_no_workdir():
    caught("no-workdir", BASE)
    clean("no-workdir", BASE + "WORKDIR /app\n")


def test_pipefail_missing():
    caught("pipefail-missing", BASE + "RUN curl -fsSL https://x | tar -xz\n")
    clean("pipefail-missing", BASE + "RUN set -o pipefail && curl -fsSL https://x | tar -xz\n")
    clean("pipefail-missing", BASE + 'SHELL ["/bin/bash", "-o", "pipefail", "-c"]\nRUN a | b\n')


def test_or_operator_is_not_pipe():
    clean("pipefail-missing", BASE + "RUN test -f a || echo missing\n")


def test_multi_stage_copy_all():
    text = ("FROM alpine AS build\nRUN true\nFROM alpine\n"
            "COPY --from=build / /app\n")
    caught("multi-stage-copy-all", text)
    clean("multi-stage-copy-all",
          "FROM alpine AS build\nRUN true\nFROM alpine\nCOPY --from=build /app/dist /app\n")


# ── 판정·점수 ────────────────────────────────────────────────────────
def test_verdict_hold_on_block():
    assert audit(BASE + "USER root\n").verdict() == "보류"


def test_verdict_pass_on_clean():
    text = (BASE + "WORKDIR /app\nCOPY app.py ./\nUSER 10001\nHEALTHCHECK CMD true\n"
            'CMD ["python", "app.py"]\n')
    result = audit(text)
    assert result.verdict() == "통과", result.findings


def test_score_monotonic():
    bad = audit(BASE + "RUN chmod 777 /app\n")
    worse = audit(BASE + "RUN chmod 777 /app\nENV DB_PASSWORD=hunter2-not-real\n")
    assert worse.score() <= bad.score()


def test_repeated_rule_capped():
    text = BASE + "".join(f"RUN chmod 777 /tmp/{i}\n" for i in range(6))
    assert audit(text).score() >= 0


def test_rules_checked_count():
    assert audit(BASE).rules_checked >= 50
