"""CLI — 터미널에서 부르는 길."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from docker_guard.cli import _detect, main

from conftest import make_image

BAD = """FROM node:latest
ENV DB_PASSWORD=hunter2-not-real
COPY . .
RUN chmod 777 /app
CMD npm start
"""

GOOD = """FROM node:22.11-bookworm-slim
WORKDIR /app
COPY app.js ./
RUN npm ci --omit=dev
USER 10001
HEALTHCHECK CMD curl -f http://localhost/ || exit 1
CMD ["node", "app.js"]
"""


@pytest.fixture
def bad(tmp_path: Path) -> Path:
    path = tmp_path / "Dockerfile"
    path.write_text(BAD, encoding="utf-8")
    return path


@pytest.fixture
def good(tmp_path: Path) -> Path:
    path = tmp_path / "Dockerfile.good"
    path.write_text(GOOD, encoding="utf-8")
    return path


def test_check_hold(bad: Path, capsys):
    code = main(["check", str(bad)])
    out = capsys.readouterr().out
    assert code == 2
    assert "판정 보류" in out
    assert "이 도구가 하지 않는 것" in out


def test_check_pass(good: Path, capsys):
    code = main(["check", str(good)])
    assert code == 0
    assert "판정 통과" in capsys.readouterr().out


def test_check_json(bad: Path, capsys):
    main(["check", str(bad), "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["verdict"] == "보류"
    assert isinstance(data["findings"], list)
    assert data["facts"]["stages"] == 1


def test_check_severity_filter(bad: Path, capsys):
    main(["check", str(bad), "--severity", "block"])
    out = capsys.readouterr().out
    assert "env-secret-literal" in out
    assert "apt-no-recommends" not in out


def test_dockerfile_structure(bad: Path, capsys):
    assert main(["dockerfile", str(bad)]) == 0
    out = capsys.readouterr().out
    assert "스테이지 0" in out
    assert "FROM" in out


def test_context_command(bad: Path, capsys):
    code = main(["context", str(bad.parent), "--with-suggestions"])
    out = capsys.readouterr().out
    assert code in {0, 2}
    assert "빌드 컨텍스트" in out
    assert "후보 .dockerignore" in out


def test_context_json(bad: Path, capsys):
    main(["context", str(bad.parent), "--json"])
    out = capsys.readouterr().out.strip().splitlines()
    data = json.loads("\n".join(out[out.index(next(line for line in out if line.startswith("{"))):]))
    assert data["kind"] == "context"


def test_fix_command(bad: Path, tmp_path: Path, capsys):
    out = tmp_path / "fixed"
    assert main(["fix", str(bad), "--out", str(out)]) == 0
    assert out.exists()
    assert "잃은 것" in capsys.readouterr().out


def test_fix_same_path_refused(bad: Path, capsys):
    assert main(["fix", str(bad), "--out", str(bad)]) == 1
    assert "오류" in capsys.readouterr().err


def test_ignore_command(bad: Path, tmp_path: Path, capsys):
    out = tmp_path / ".dockerignore.suggested"
    assert main(["ignore", str(bad.parent), "--out", str(out)]) == 0
    assert out.exists()
    assert "패턴" in capsys.readouterr().out


def test_rules_command(capsys):
    assert main(["rules", "--area", "비밀"]) == 0
    out = capsys.readouterr().out
    assert "arg-secret-default" in out
    assert "user-root" not in out


def test_image_command(tmp_path: Path, capsys):
    path = make_image(tmp_path / "img.tar", [[("app/.env", b"PASSWORD=hunter2\n")]],
                      user="10001")
    assert main(["image", str(path)]) == 0
    out = capsys.readouterr().out
    assert "레이어 1개" in out
    assert "User 10001" in out


def test_check_image(tmp_path: Path, capsys):
    path = make_image(tmp_path / "img.tar", [[("app/.env", b"PASSWORD=hunter2\n")]])
    assert main(["check", str(path)]) == 2
    assert "판정 보류" in capsys.readouterr().out


def test_check_directory(bad: Path, capsys):
    assert main(["check", str(bad.parent)]) == 2
    assert "Dockerfile" in capsys.readouterr().out


def test_detect_kinds(bad: Path, tmp_path: Path):
    assert _detect(bad) == "dockerfile"
    assert _detect(bad.parent) == "context"
    image = make_image(tmp_path / "img.tar", [[("a", b"1")]])
    assert _detect(image) == "image"


def test_detect_unknown(tmp_path: Path):
    path = tmp_path / "notes.txt"
    path.write_text("hello", encoding="utf-8")
    from docker_guard.model import GuardError
    with pytest.raises(GuardError):
        _detect(path)


def test_compare_command(bad: Path, good: Path, tmp_path: Path, capsys):
    first, second = tmp_path / "a.json", tmp_path / "b.json"
    for path, target in ((bad, first), (good, second)):
        main(["check", str(path), "--json"])
        target.write_text(capsys.readouterr().out)
    assert main(["compare", str(first), str(second)]) == 0
    assert "→" in capsys.readouterr().out
