"""이미지 규칙 — 설정·레이어·지운 파일·비밀."""

from __future__ import annotations

import pytest

from docker_guard.audit import audit_image
from docker_guard.image import read_image

from conftest import make_image


def result(path):
    return audit_image(read_image(path))


def ids(audit) -> set[str]:
    return {finding.rule.id for finding in audit.findings}


def test_root_user_image(tmp_path):
    audit = result(make_image(tmp_path / "i.tar", [[("a.txt", b"1")]]))
    assert "image-user-root" in ids(audit)


def test_non_root_user_image(tmp_path):
    audit = result(make_image(tmp_path / "i.tar", [[("a.txt", b"1")]], user="10001"))
    assert "image-user-root" not in ids(audit)


def test_env_secret_in_image(tmp_path):
    audit = result(make_image(tmp_path / "i.tar", [[("a.txt", b"1")]],
                              env={"DATABASE_PASSWORD": "hunter2-not-real"}))
    assert "image-env-secret" in ids(audit)


def test_env_placeholder_is_fine(tmp_path):
    audit = result(make_image(tmp_path / "i.tar", [[("a.txt", b"1")]],
                              env={"DATABASE_PASSWORD": "${DB_PASSWORD}"}))
    assert "image-env-secret" not in ids(audit)


def test_history_secret(tmp_path):
    audit = result(make_image(tmp_path / "i.tar", [[("a.txt", b"1")]],
                              history=["ARG API_KEY=abcd1234"]))
    assert "image-history-secret" in ids(audit)


def test_deleted_secret_is_found(tmp_path):
    path = make_image(tmp_path / "i.tar", [
        [("app/.env", b"PASSWORD=hunter2-not-real\n")],
        [("app/.wh..env", b"")],
    ])
    audit = result(path)
    assert "image-deleted-file" in ids(audit)
    item = next(f for f in audit.findings if f.rule.id == "image-deleted-file")
    assert "app/.env" in item.where


def test_deleted_ordinary_file_not_flagged(tmp_path):
    path = make_image(tmp_path / "i.tar", [
        [("app/notes.txt", b"hello")],
        [("app/.wh.notes.txt", b"")],
    ])
    assert "image-deleted-file" not in ids(result(path))


def test_secret_file_in_final_filesystem(tmp_path):
    path = make_image(tmp_path / "i.tar", [[("app/id_rsa", b"-----BEGIN\n")]])
    audit = result(path)
    assert "image-secret-file" in ids(audit)


def test_secret_value_inside_file(tmp_path):
    path = make_image(tmp_path / "i.tar", [[("app/config.json", b'{"api_key":"abcd1234efgh"}\n')]])
    audit = result(path)
    assert "image-secret-file" in ids(audit)


def test_large_image_synthetic(tmp_path):
    path = make_image(tmp_path / "i.tar", [[(f"f{i}.bin", b"x" * 1024) for i in range(4)]])
    img = read_image(path)
    img.total_size = 600 * 1024 * 1024
    assert "image-large" in {f.rule.id for f in audit_image(img).findings}


def test_many_layers_synthetic(tmp_path):
    layers = [[(f"f{i}.txt", b"x")] for i in range(31)]
    img = read_image(make_image(tmp_path / "i.tar", layers))
    assert "image-many-layers" in {f.rule.id for f in audit_image(img).findings}


def test_digest_mismatch_rule(tmp_path):
    path = make_image(tmp_path / "i.tar", [[("a.txt", b"1")]], break_digest=True)
    assert "image-digest-mismatch" in ids(result(path))


def test_clean_image_has_no_blocks(tmp_path):
    path = make_image(tmp_path / "i.tar", [[("app/server.js", b"console.log(1)\n")]],
                      user="10001", env={"NODE_ENV": "production"})
    audit = result(path)
    assert audit.counts()["block"] == 0


def test_image_score_and_verdict(tmp_path):
    path = make_image(tmp_path / "i.tar", [[("app/.env", b"PASSWORD=hunter2\n")]])
    audit = result(path)
    assert audit.verdict() == "보류"
    assert audit.score() < 100


def test_image_header_facts(tmp_path):
    path = make_image(tmp_path / "i.tar", [[("a.txt", b"1")], [("b.txt", b"2")]], user="5")
    audit = result(path)
    assert audit.facts["layers"] == 2
    assert audit.facts["user"] == "5"
