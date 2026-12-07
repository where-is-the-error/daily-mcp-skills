"""CLI — 종료 코드와 파일 부작용."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import build
from env_guard.cli import main

ROOT = Path(__file__).resolve().parent.parent
BEFORE = str(ROOT / "examples" / "before")
AFTER = str(ROOT / "examples" / "after")
STORE = str(ROOT / "examples" / "store.json")


def test_check_before_holds(capsys):
    code = main(["check", BEFORE, "--store", STORE, "--env", "production"])
    out = capsys.readouterr().out
    assert code == 2
    assert "판정 보류" in out


def test_check_after_passes(capsys):
    code = main(["check", AFTER, "--store", STORE, "--env", "production"])
    assert code == 0
    assert "판정 통과" in capsys.readouterr().out


def test_check_fail_on_none(capsys):
    assert main(["check", BEFORE, "--fail-on", "none"]) == 0


def test_check_fail_on_block_only(capsys):
    assert main(["check", BEFORE, "--fail-on", "block"]) == 2


def test_check_json(capsys):
    main(["check", AFTER, "--json", "--store", STORE, "--env", "production"])
    data = json.loads(capsys.readouterr().out)
    assert data["score"] == 100


def test_check_matrix(capsys):
    main(["check", AFTER, "--matrix"])
    assert "DATABASE_URL" in capsys.readouterr().out


def test_matrix_command(capsys):
    assert main(["matrix", AFTER]) == 0
    assert "코드" in capsys.readouterr().out


def test_key_command(capsys):
    main(["key", AFTER, "DATABASE_URL"])
    assert "코드" in capsys.readouterr().out


def test_layers_command(capsys):
    main(["layers", AFTER])
    assert "example" in capsys.readouterr().out


def test_store_command(capsys):
    main(["store", AFTER, "--store", STORE])
    assert "infisical" in capsys.readouterr().out


def test_findings_block_only(capsys):
    main(["findings", BEFORE, "--severity", "block"])
    out = capsys.readouterr().out
    assert "block" in out
    assert "warn " not in out


def test_findings_json(capsys):
    main(["findings", AFTER, "--json"])
    assert json.loads(capsys.readouterr().out) == []


def test_required_command(capsys):
    main(["required", AFTER])
    assert "DATABASE_URL" in capsys.readouterr().out


def test_unused_command(capsys):
    main(["unused", AFTER])
    assert "SMTP_PASSWORD" in capsys.readouterr().out


def test_compare_command(capsys):
    main(["compare", BEFORE, AFTER, "--store", STORE, "--env", "production"])
    assert "고치기 전 → 후" in capsys.readouterr().out


def test_export_writes_new_file(tmp_path, capsys):
    root = build(tmp_path, {"app.py": "import os\nos.getenv('API_KEY')\nos.getenv('PORT')\n"})
    out = tmp_path / "new.env.example"
    assert main(["export", str(root), "--out", str(out)]) == 0
    text = out.read_text()
    assert "API_KEY=" in text and "PORT=" in text


def test_export_refuses_overwrite(tmp_path, capsys):
    root = build(tmp_path, {"app.py": "import os\nos.getenv('A')\n"})
    out = tmp_path / "exists.env.example"
    out.write_text("keep me")
    assert main(["export", str(root), "--out", str(out)]) == 3
    assert out.read_text() == "keep me"


def test_export_force(tmp_path):
    root = build(tmp_path, {"app.py": "import os\nos.getenv('A')\n"})
    out = tmp_path / "exists.env.example"
    out.write_text("old")
    assert main(["export", str(root), "--out", str(out), "--force"]) == 0
    assert "A=" in out.read_text()


def test_rules_command(capsys):
    assert main(["rules"]) == 0
    assert "규칙 53종" in capsys.readouterr().out


def test_rules_area(capsys):
    main(["rules", "--area", "저장소"])
    assert "store-key-not-declared" in capsys.readouterr().out


def test_rules_json(capsys):
    main(["rules", "--json"])
    assert len(json.loads(capsys.readouterr().out)) == 53


def test_explain_command(capsys):
    main(["explain", "public-prefix-secret"])
    assert "브라우저" in capsys.readouterr().out


def test_missing_path(capsys):
    assert main(["check", "/nope/missing"]) == 4


def test_file_input(tmp_path, capsys):
    path = tmp_path / ".env.example"
    path.write_text("A=1\n")
    assert main(["check", str(path)]) in (0, 1, 2)
    assert "env-guard" in capsys.readouterr().out
