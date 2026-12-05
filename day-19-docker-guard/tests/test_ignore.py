""".dockerignore 의 뜻과, 컨텍스트로 무엇이 나가는가."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from docker_guard import ignore as ig
from docker_guard.ignore import Matcher, parse_patterns, scan_context


def matches(patterns: str, path: str) -> bool:
    return Matcher(parse_patterns(patterns)).match(path)[0]


@pytest.mark.parametrize("pattern,path,expected", [
    # Docker 문서의 표 그대로
    ("*/temp*", "somedir/temporary.txt", True),
    ("*/temp*", "somedir/temp", True),
    ("*/temp*", "somedir/sub/temp", False),
    ("*/*/temp*", "somedir/sub/temp", True),
    ("temp?", "tempa", True),
    ("temp?", "tempb", True),
    ("temp?", "temp", False),
    ("temp?", "tempa/x", True),
    # 별은 / 를 넘지 않는다
    ("*.md", "README.md", True),
    ("*.md", "docs/README.md", False),
    # ** 는 넘는다
    ("**/*.md", "docs/README.md", True),
    ("**/*.md", "README.md", True),
    ("docs/**", "docs/a/b/c.txt", True),
    ("docs/**", "src/a.txt", False),
    # 부모 디렉터리 이름이 맞으면 아래 전체
    ("node_modules", "node_modules/x/y.js", True),
    ("node_modules/", "node_modules/x.js", True),
    (".git", ".git/objects/ab/cdef", True),
    # 경로 패턴
    ("/build", "build/a.o", True),
    ("src/*.pyc", "src/a.pyc", True),
    ("src/*.pyc", "src/sub/a.pyc", False),
    # 문자 클래스
    ("file[0-9].txt", "file7.txt", True),
    ("file[!0-9].txt", "filex.txt", True),
    ("file[!0-9].txt", "file7.txt", False),
])
def test_pattern_table(pattern, path, expected):
    assert matches(pattern, path) is expected


def test_negation_last_match_wins():
    assert matches("*.log\n!keep.log", "keep.log") is False
    assert matches("!keep.log\n*.log", "keep.log") is True


def test_comment_and_blank_lines_ignored():
    parsed = parse_patterns("# comment\n\n  \nfoo\n")
    assert parsed == [("foo", True)]


def test_negation_parsed():
    assert parse_patterns("!foo") == [("foo", False)]
    assert parse_patterns("  ! foo/ ") == [("foo", False)]


def test_trailing_slash_normalised():
    assert parse_patterns("dir/") == [("dir", True)]


def test_leading_dot_slash_normalised():
    assert parse_patterns("./dir") == [("dir", True)]


def test_only_exclamation_is_ignored():
    assert parse_patterns("!\n") == []


def test_question_mark_does_not_cross_slash():
    assert matches("a?c", "a/c") is False


def test_double_star_slash_matches_zero_dirs():
    assert matches("**/Dockerfile", "Dockerfile") is True


def test_matcher_reports_pattern_name():
    excluded, name = Matcher(parse_patterns("node_modules")).match("node_modules/a.js")
    assert excluded and name == "node_modules"


# ── 컨텍스트 걷기 ─────────────────────────────────────────────────────
def test_context_counts_files_and_bytes(context):
    ctx = context()
    assert any(entry.path == "src/app.py" for entry in ctx.entries)
    assert ctx.sent_bytes > 0


def test_dockerignore_excludes(context):
    ctx = context(".env\nnode_modules\n")
    paths = {entry.path for entry in ctx.sent}
    assert ".env" not in paths
    assert not any(path.startswith("node_modules/") for path in paths)


def test_dockerfile_and_ignore_are_always_sent(context):
    ctx = context("Dockerfile\n.dockerignore\n")
    item = next(entry for entry in ctx.entries if entry.path == "Dockerfile")
    assert item.excluded is False
    assert item.sent_by_default is True


def test_excluded_dir_children_not_walked(context):
    ctx = context("node_modules\n")
    assert not any(entry.path.startswith("node_modules/") for entry in ctx.entries)


def test_secret_entries(context):
    ctx = context()
    names = {entry.path for entry, _ in ig.secret_entries(ctx)}
    assert ".env" in names
    assert "id_rsa" in names
    assert "requirements.txt" not in names


def test_secret_entries_after_ignore(context):
    ctx = context(".env\nid_rsa\n")
    assert ig.secret_entries(ctx) == []


def test_secret_values_are_found_in_sent_files(context):
    ctx = context()
    hits = ig.secret_values(ctx)
    assert any(hit.where == ".env" for hit in hits)


def test_env_example_is_not_a_secret_file(context):
    ctx = context(files={".env.example": "DATABASE_URL=\n"})
    names = {entry.path for entry, _ in ig.secret_entries(ctx)}
    assert ".env.example" not in names


def test_noise_entries(context):
    ctx = context()
    assert any(entry.path.startswith("node_modules/") for entry in ig.noise_entries(ctx))


def test_suggest_patterns_cover_secrets_and_noise(context):
    ctx = context()
    patterns = ig.suggest_patterns(ctx)
    assert "**/.env*" in patterns
    assert any("node_modules" in pattern for pattern in patterns)
    assert ".git/" in patterns


def test_measure_with_reduces(context):
    ctx = context()
    patterns = ig.suggest_patterns(ctx)
    stats = ig.measure_with(ctx, patterns)
    assert stats["bytes_after"] < stats["bytes_before"]
    assert stats["secrets_left"] == 0


def test_measure_without_patterns_keeps_secrets(context):
    ctx = context()
    stats = ig.measure_with(ctx, [])
    assert stats["secrets_left"] >= 2


def test_context_missing_dir(tmp_path):
    with pytest.raises(Exception):
        scan_context(tmp_path / "nope")


def test_context_accepts_file_path(context):
    ctx = context()
    again = scan_context(ctx.root / "src" / "app.py")
    assert again.root == ctx.root / "src"


def test_symlink_is_not_followed(context, tmp_path):
    ctx = context()
    link = ctx.root / "link-to-src"
    os.symlink(ctx.root / "src", link)
    again = scan_context(ctx.root)
    entry = next(e for e in again.entries if e.path == "link-to-src")
    assert entry.is_link
    assert entry.size > 0


def test_large_file_size_counted(context):
    ctx = context(sizes={"big.bin": 4096})
    item = next(e for e in ctx.entries if e.path == "big.bin")
    assert item.size == 4096


def test_ignore_pattern_with_exception(context):
    ctx = context("*.txt\n!requirements.txt\n")
    assert "requirements.txt" in {entry.path for entry in ctx.sent}


def test_npmrc_without_token_is_not_secret(context):
    ctx = context(files={".npmrc": "ignore-scripts=true\n"})
    names = {entry.path for entry, _ in ig.secret_entries(ctx)}
    assert ".npmrc" not in names


def test_npmrc_with_token_is_secret(context):
    ctx = context(files={".npmrc": "//registry.npmjs.org/:_authToken=abcd1234\n"})
    names = {entry.path for entry, _ in ig.secret_entries(ctx)}
    assert ".npmrc" in names
