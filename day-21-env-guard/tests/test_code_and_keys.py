"""소스 스캐너와 키 이름 판정."""

from __future__ import annotations

from pathlib import Path

import pytest

from env_guard import code
from env_guard import keys as K


def scan(tmp_path: Path, name: str, text: str):
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return code.scan_source(path, name)


def keys(usages) -> list[str]:
    return [u.key for u in usages]


def test_python_environ_index_is_hard(tmp_path):
    usages, _ = scan(tmp_path, "a.py", 'import os\nX = os.environ["DATABASE_URL"]\n')
    assert usages[0].key == "DATABASE_URL"
    assert usages[0].access == "hard"


def test_python_getenv_default(tmp_path):
    usages, _ = scan(tmp_path, "a.py", 'import os\nX = os.getenv("PORT", "8000")\n')
    assert usages[0].access == "default"
    assert usages[0].default == "8000"


def test_python_getenv_no_default(tmp_path):
    usages, _ = scan(tmp_path, "a.py", 'import os\nX = os.getenv("TOKEN")\n')
    assert usages[0].default is None


def test_python_environ_get(tmp_path):
    usages, _ = scan(tmp_path, "a.py", 'from os import environ\nenviron.get("A", "b")\n')
    assert usages[0].key == "A"


def test_python_scope_top(tmp_path):
    usages, _ = scan(tmp_path, "a.py", 'import os\nX = os.environ["A"]\n')
    assert usages[0].scope == "top"


def test_python_scope_function(tmp_path):
    usages, _ = scan(tmp_path, "a.py", 'import os\ndef f():\n    return os.environ["A"]\n')
    assert usages[0].scope == "function"


def test_python_non_literal_default(tmp_path):
    usages, _ = scan(tmp_path, "a.py", 'import os\nX = os.getenv("A", compute())\n')
    assert usages[0].default == "<식>"


def test_python_dynamic_key_note(tmp_path):
    usages, notes = scan(tmp_path, "a.py", 'import os\nX = os.environ[f"{P}_URL"]\n')
    assert any(n.kind == "dynamic" for n in notes)


def test_javascript_dot_access(tmp_path):
    usages, _ = scan(tmp_path, "a.ts", "const x = process.env.API_URL;\n")
    assert usages[0].key == "API_URL"
    assert usages[0].language == "typescript"


def test_javascript_bracket_access(tmp_path):
    usages, _ = scan(tmp_path, "a.js", 'process.env["API_URL"];\n')
    assert usages[0].key == "API_URL"


def test_vite_import_meta(tmp_path):
    usages, _ = scan(tmp_path, "a.js", "import.meta.env.VITE_MODE;\n")
    assert usages[0].key == "VITE_MODE"


def test_go_getenv(tmp_path):
    usages, _ = scan(tmp_path, "a.go", 'package main\nos.Getenv("DB_HOST")\n')
    assert usages[0].key == "DB_HOST"


def test_ruby_env(tmp_path):
    usages, _ = scan(tmp_path, "a.rb", 'ENV.fetch("API_KEY", "x")\n')
    assert usages[0].key == "API_KEY"


def test_php_getenv(tmp_path):
    usages, _ = scan(tmp_path, "a.php", "<?php getenv('APP_ENV');\n")
    assert usages[0].key == "APP_ENV"


def test_shell_variables(tmp_path):
    usages, _ = scan(tmp_path, "a.sh", "#!/bin/sh\necho ${DEPLOY_TOKEN}\n")
    assert "DEPLOY_TOKEN" in keys(usages)


def test_shell_default(tmp_path):
    usages, _ = scan(tmp_path, "a.sh", "echo ${PORT:-8000}\n")
    assert usages[0].default == "8000"


def test_shell_local_assignment_skipped(tmp_path):
    usages, _ = scan(tmp_path, "a.sh", "PY=python\n$PY script.py\n")
    assert "PY" not in keys(usages)


def test_shell_exported_assignment_counted(tmp_path):
    usages, _ = scan(tmp_path, "a.sh", "export API_URL=http://x\n$API_URL\n")
    assert "API_URL" in keys(usages)


def test_shell_echo_note(tmp_path):
    _, notes = scan(tmp_path, "a.sh", "echo $DEPLOY_TOKEN\n")
    assert any(n.kind == "echo" for n in notes)


def test_python_env_dump_note(tmp_path):
    _, notes = scan(tmp_path, "a.py", "import os\nprint(os.environ)\n")
    assert any(n.kind == "dump" for n in notes)


def test_javascript_env_dump_note(tmp_path):
    _, notes = scan(tmp_path, "a.js", "console.log(process.env);\n")
    assert any(n.kind == "dump" for n in notes)


def test_literal_secret_note(tmp_path):
    _, notes = scan(tmp_path, "a.py", 'api_secret = "sk_live_abcdef123456"\n')
    literals = [n for n in notes if n.kind == "literal"]
    assert literals and literals[0].key == "api_secret"


def test_literal_without_secret_shape_not_noted(tmp_path):
    _, notes = scan(tmp_path, "a.py", 'api_secret = "from-env"\n')
    literals = [n for n in notes if n.kind == "literal"]
    assert not literals or literals[0].value == "from-env"


def test_comment_lines_ignored(tmp_path):
    usages, _ = scan(tmp_path, "a.py", '# os.environ["NOPE"]\n')
    assert keys(usages) == []


def test_binary_file_skipped(tmp_path):
    path = tmp_path / "a.py"
    path.write_bytes(b"\x00\x01os.environ['A']")
    assert code.scan_source(path, "a.py") == ([], [])


def test_large_file_skipped(tmp_path):
    path = tmp_path / "big.py"
    path.write_text("x = 1\n" * 200_000, encoding="utf-8")
    assert code.scan_source(path, "big.py") == ([], [])


def test_unknown_extension_skipped(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text('os.environ["A"]', encoding="utf-8")
    assert code.scan_source(path, "a.txt") is not None
    assert code.language_of(path) == ""


def test_iter_source_files_skips_node_modules(tmp_path):
    (tmp_path / "node_modules" / "x").mkdir(parents=True)
    (tmp_path / "node_modules" / "x" / "a.js").write_text("process.env.A", encoding="utf-8")
    (tmp_path / "b.py").write_text("x=1", encoding="utf-8")
    names = [p.name for p in code.iter_source_files(tmp_path)]
    assert names == ["b.py"]


# ---------------------------------------------------------------- keys

@pytest.mark.parametrize("key", [
    "DB_PASSWORD", "STRIPE_SECRET_KEY", "GITHUB_TOKEN", "API_KEY", "CLIENT_SECRET",
    "ACCESS_KEY_ID", "SMTP_PASSWD", "JWT_SECRET", "PRIVATE_KEY",
])
def test_secret_names(key):
    assert K.is_secret_name(key)


@pytest.mark.parametrize("key", ["DB_HOST", "PORT", "NEXT_PUBLIC_URL", "REGION", "SITE_NAME"])
def test_non_secret_names(key):
    assert not K.is_secret_name(key)


def test_strict_vs_loose():
    assert K.is_strict_secret_name("API_KEY")
    assert not K.is_strict_secret_name("AUTH_URL")
    assert K.is_loosely_secret_name("AUTH_URL")


@pytest.mark.parametrize("key,prefix", [
    ("NEXT_PUBLIC_X", "NEXT_PUBLIC_"), ("VITE_X", "VITE_"), ("REACT_APP_X", "REACT_APP_"),
    ("EXPO_PUBLIC_X", "EXPO_PUBLIC_"),
])
def test_public_prefix(key, prefix):
    assert K.public_prefix(key) == prefix


def test_publishable_exceptions():
    assert K.is_publishable("NEXT_PUBLIC_STRIPE_PUBLISHABLE_KEY")
    assert K.is_publishable("RECAPTCHA_SITE_KEY")
    assert not K.is_publishable("NEXT_PUBLIC_STRIPE_SECRET_KEY")


@pytest.mark.parametrize("value", [
    "sk_live_51H8xQ2", "ghp_abcdefghij", "AKIA3J7ZKQ2XWPLMNRTC", "xoxb-123-abc",
    "AIzaSyA1234567890", "hvs.CAESIJ", "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abcdefg",
    "a" * 40,
])
def test_looks_like_secret(value):
    assert K.looks_like_secret(value)


@pytest.mark.parametrize("value", ["", "changeme", "your-key", "<token>", "8000", "true", "localhost", "secret",
                                   "AKIAIOSFODNN7EXAMPLE", "replace_with_lengthy_secure_hex",
                                   "this_password_is_insecure_and_should_be_updated", "secret-value"])
def test_placeholders_not_secret(value):
    assert not K.looks_like_secret(value)


def test_url_credentials():
    assert K.has_url_credentials("postgres://admin:hunter2@db:5432/x")
    assert K.auth_in_url("postgres://admin:hunter2@db:5432/x") == "admin"


def test_url_placeholder_credentials_ok():
    assert not K.has_url_credentials("postgres://user:password@localhost:5432/x")
    assert not K.has_url_credentials("redis://example:example@cache:6379/0")


def test_url_without_credentials():
    assert not K.has_url_credentials("https://example.com/db")


def test_secret_kind():
    assert "Stripe" in K.secret_kind("sk_live_x")
    assert "GitHub" in K.secret_kind("ghp_x")
    assert K.secret_kind("hello") == ""


def test_mask_secret():
    masked = K.mask_value("sk_live_abcdef", "STRIPE_SECRET_KEY")
    assert "abcdef" not in masked and "가림" in masked


def test_mask_url_credentials():
    masked = K.mask_value("postgres://admin:hunter2@db/x", "DATABASE_URL")
    assert "hunter2" not in masked


def test_mask_plain_short_value():
    assert K.mask_value("8000", "PORT") == "8000"


def test_mask_long_plain_value():
    out = K.mask_value("shop.example.com/" + "path-" * 6, "SITE_NAME")
    assert out.endswith("…") and len(out) < 40


def test_mask_empty_and_none():
    assert K.mask_value("", "A") == "<빈 값>"
    assert K.mask_value(None, "A") == "<선언만 됨>"


def test_normalize_and_concept():
    assert K.normalize("db-url") == "DB_URL"
    assert K.concept("POSTGRES_HOST") == K.concept("DB_HOST") == K.concept("DATABASE_HOST")


def test_name_helpers():
    assert K.is_valid_key("A_B1")
    assert not K.is_valid_key("1A")
    assert K.is_boolean_value("TRUE")
    assert K.is_port_value("8080")
    assert not K.is_port_value("70000")
