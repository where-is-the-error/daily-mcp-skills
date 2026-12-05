"""고치기 — 뜻이 안 바뀌는 것만, 새 파일에, 잃은 것 없이."""

from __future__ import annotations

from pathlib import Path

import pytest

from docker_guard import fix as fixmod
from docker_guard.audit import audit_dockerfile
from docker_guard.dockerfile import parse_file, parse_text
from docker_guard.model import GuardError

BEFORE = """FROM node:22.11-bookworm-slim
WORKDIR /app
COPY . .
RUN apt-get install -y curl
RUN pip install flask
RUN apk add git
USER 10001
CMD ["node", "server.js"]
"""


def test_plan_finds_flags():
    changes = fixmod.plan(parse_text(BEFORE))
    text = " ".join(f"{c.before} -> {c.after}" for c in changes)
    assert "--no-install-recommends" in text
    assert "--no-cache-dir" in text
    assert "--no-cache" in text
    assert "rm -rf /var/lib/apt/lists/*" in text


def test_plan_empty_for_clean():
    text = ('FROM alpine:3.20\nRUN apk add --no-cache curl\nUSER 1000\n'
            'CMD ["sh"]\n')
    assert fixmod.plan(parse_text(text)) == []


def test_heredoc_run_is_not_rewritten():
    text = 'FROM alpine\nRUN <<EOF\napt-get install -y curl\nEOF\n'
    assert fixmod.plan(parse_text(text)) == []


def test_apply_writes_new_file(tmp_path: Path):
    source = tmp_path / "Dockerfile"
    source.write_text(BEFORE, encoding="utf-8")
    out = tmp_path / "Dockerfile.fixed"
    result = fixmod.apply_file(source, out)
    assert out.exists()
    assert source.read_text(encoding="utf-8") == BEFORE
    assert "--no-install-recommends" in out.read_text(encoding="utf-8")
    assert result.changes


def test_apply_improves_score(tmp_path: Path):
    source = tmp_path / "Dockerfile"
    source.write_text(BEFORE, encoding="utf-8")
    result = fixmod.apply_file(source, tmp_path / "fixed")
    assert result.after.score() >= result.before.score()
    assert "apt-no-clean" not in {f.rule.id for f in result.after.findings}


def test_apply_keeps_instructions(tmp_path: Path):
    source = tmp_path / "Dockerfile"
    source.write_text(BEFORE, encoding="utf-8")
    result = fixmod.apply_file(source, tmp_path / "fixed")
    before = parse_file(source)
    after = parse_file(tmp_path / "fixed")
    assert [s.base for s in before.stages] == [s.base for s in after.stages]
    assert len(before.instructions) == len(after.instructions)
    assert [i.keyword for i in before.instructions] == [i.keyword for i in after.instructions]


def test_apply_refuses_same_path(tmp_path: Path):
    source = tmp_path / "Dockerfile"
    source.write_text(BEFORE, encoding="utf-8")
    with pytest.raises(GuardError):
        fixmod.apply_file(source, source)


def test_apply_only_filter(tmp_path: Path):
    source = tmp_path / "Dockerfile"
    source.write_text(BEFORE, encoding="utf-8")
    result = fixmod.apply_file(source, tmp_path / "fixed", only=["pip-no-cache"])
    text = (tmp_path / "fixed").read_text(encoding="utf-8")
    assert "--no-cache-dir" in text
    assert "--no-install-recommends" not in text
    assert all("pip" in c.rule_id for c in result.changes)


def test_apply_only_unknown_raises(tmp_path: Path):
    source = tmp_path / "Dockerfile"
    source.write_text(BEFORE, encoding="utf-8")
    with pytest.raises(GuardError):
        fixmod.apply_file(source, tmp_path / "fixed", only=["user-root"])


def test_manual_suggestions_include_user(tmp_path: Path):
    df = parse_text(BEFORE)
    suggestions = fixmod.manual_suggestions(df)
    assert any("user-root" in item for item in suggestions) is False   # USER 10001 이 있다
    df2 = parse_text("FROM alpine\n")
    assert any("user-root" in item for item in fixmod.manual_suggestions(df2))


def test_secret_suggestion_is_manual():
    df = parse_text("FROM alpine\nARG API_KEY=abcd1234\n")
    suggestions = fixmod.manual_suggestions(df)
    assert any("arg-secret-default" in item for item in suggestions)


def test_write_dockerignore(context, tmp_path: Path):
    ctx = context()
    out = tmp_path / ".dockerignore.suggested"
    stats = fixmod.write_dockerignore(ctx, out)
    text = out.read_text(encoding="utf-8")
    assert "**/.env*" in text
    assert stats["bytes_after"] < stats["bytes_before"]
    assert stats["secrets_left"] == 0


def test_write_dockerignore_refuses_original(context):
    ctx = context(".env\n")
    with pytest.raises(GuardError):
        fixmod.write_dockerignore(ctx, ctx.ignore_file)


def test_rewrite_preserves_other_lines():
    changes = fixmod.plan(parse_text("FROM alpine\nLABEL a=b\nRUN apt-get install -y curl\n"))
    text = fixmod._rewrite("FROM alpine\nLABEL a=b\nRUN apt-get install -y curl\n", changes)
    assert "LABEL a=b" in text
    assert text.count("\n") == 3
    assert text.count("RUN RUN") == 0


def test_fix_result_render(tmp_path: Path):
    source = tmp_path / "Dockerfile"
    source.write_text(BEFORE, encoding="utf-8")
    result = fixmod.apply_file(source, tmp_path / "fixed")
    text = result.render()
    assert "바꾼 것" in text
    assert "잃은 것: 0" in text
