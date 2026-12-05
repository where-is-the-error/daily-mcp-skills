"""보고서 — 숫자와 문구가 실제 값과 맞는가."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from docker_guard import report as rp
from docker_guard import rules as rulesmod
from docker_guard.audit import audit_context, audit_dockerfile, audit_image, compare
from docker_guard.dockerfile import parse_text
from docker_guard.image import read_image

from conftest import make_image

BAD = """FROM node:latest
ENV DB_PASSWORD=hunter2-not-real
COPY . .
RUN apt-get install -y curl
RUN chmod 777 /app
CMD npm start
"""


def test_header_has_facts():
    audit = audit_dockerfile(parse_text(BAD))
    text = rp.header(audit)
    assert "Dockerfile" in text
    assert "스테이지 1" in text
    assert "node:latest" in text
    assert "root" in text


def test_render_audit_lists_findings():
    text = rp.render_audit(audit_dockerfile(parse_text(BAD)))
    assert "점수" in text and "판정 보류" in text
    assert "user-root" in text
    assert "env-secret-literal" in text
    assert "고치기:" in text


def test_render_audit_severity_block_only():
    text = rp.render_audit(audit_dockerfile(parse_text(BAD)), severity="block")
    assert "env-secret-literal" in text
    assert "apt-no-recommends" not in text


def test_render_audit_clean():
    text = rp.render_audit(audit_dockerfile(parse_text(
        'FROM alpine@sha256:' + 'a' * 64 + '\nUSER 1\nWORKDIR /a\nHEALTHCHECK CMD true\nCMD ["x"]\n')))
    assert "걸린 규칙이 없습니다" in text


def test_render_findings_empty():
    audit = audit_dockerfile(parse_text('FROM alpine@sha256:' + 'a' * 64 + '\nUSER 1\nWORKDIR /a\nHEALTHCHECK CMD true\nCMD ["x"]\n'))
    assert "걸린 규칙이 없습니다" in rp.render_findings(audit)


def test_render_context_secrets(context):
    text = rp.render_context(context())
    assert "비밀 이름 파일" in text
    assert ".env" in text
    assert "가장 큰 파일" in text


def test_render_context_noise(context):
    text = rp.render_context(context())
    assert "빌드 부산물" in text
    assert "node_modules" in text


def test_render_layers_deleted(tmp_path: Path):
    path = make_image(tmp_path / "i.tar", [
        [("app/.env", b"PASSWORD=hunter2\n")],
        [("app/.wh..env", b"")],
    ])
    text = rp.render_layers(read_image(path))
    assert "지웠지만 레이어에 남은 파일" in text
    assert "app/.env" in text


def test_render_layers_digest(tmp_path: Path):
    path = make_image(tmp_path / "i.tar", [[("a.txt", b"1")]])
    text = rp.render_layers(read_image(path))
    assert "다이제스트 대조 1/1" in text
    assert "일치" in text


def test_render_image_config_hides_secret(tmp_path: Path):
    path = make_image(tmp_path / "i.tar", [[("a.txt", b"1")]],
                      env={"DATABASE_PASSWORD": "hunter2-not-real", "NODE_ENV": "production"})
    text = rp.render_image_config(read_image(path))
    assert "hunter2-not-real" not in text
    assert "값 숨김" in text
    assert "production" in text


def test_render_secrets_never_shows_value():
    audit = audit_dockerfile(parse_text("FROM alpine\nENV API_KEY=abcd1234efgh\n"))
    text = rp.render_secrets(audit)
    assert "abcd1234efgh" not in text
    assert "비밀 후보" in text


def test_render_secrets_none():
    audit = audit_dockerfile(parse_text("FROM alpine:3.20\nUSER 1\n"))
    assert "비밀처럼 보이는 것이 없습니다" in rp.render_secrets(audit)


def test_render_catalog_all_areas():
    text = rp.render_catalog()
    for area in rulesmod.AREAS:
        assert f"■ {area}" in text
    assert text.count("—") > 50


def test_render_catalog_one_area():
    text = rp.render_catalog("기반")
    assert "base-latest" in text
    assert "user-root" not in text


def test_render_rule():
    text = rp.render_rule(rulesmod.BY_ID["image-deleted-file"])
    assert "image-deleted-file" in text
    assert "왜:" in text and "고치기:" in text


def test_as_json_valid():
    data = json.loads(rp.as_json(audit_dockerfile(parse_text(BAD))))
    assert data["score"] <= 100
    assert data["counts"]["block"] >= 1
    assert all({"rule", "severity", "where"} <= set(item) for item in data["findings"])


def test_compare_render():
    before = audit_dockerfile(parse_text("FROM alpine\nRUN apt-get install -y curl\n"))
    after = audit_dockerfile(parse_text(
        "FROM alpine\nRUN apt-get install -y --no-install-recommends curl "
        "&& rm -rf /var/lib/apt/lists/*\n"))
    text = rp.render_compare(compare(before, after))
    assert "전" in text and "후" in text
    assert "잃은 것" in text


def test_bytes_format():
    assert rp._bytes(512) == "512B"
    assert rp._bytes(2048).endswith("KB")
    assert rp._bytes(5 * 1024 * 1024).endswith("MB")


def test_limits_mention_no_build():
    assert "빌드하지 않습니다" in rp.LIMITS
    assert "비밀값이 진짜 유효한지" in rp.LIMITS


def test_context_header(tmp_path: Path, context):
    audit = audit_context(context())
    text = rp.header(audit)
    assert "빌드 컨텍스트" in text
    assert "KB" in text
