"""CLI — 서버 없이 같은 판정, 종료 코드까지."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from shell_guard.cli import main

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def bad_script(tmp_path):
    path = tmp_path / "bad.sh"
    path.write_text("#!/bin/bash\nrm -rf $DIR\nread x\n", encoding="utf-8")
    return path


@pytest.fixture()
def good_script(tmp_path):
    path = tmp_path / "good.sh"
    path.write_text(
        "#!/usr/bin/env bash\n# Needs bash 3.2 and POSIX tools only\nset -euo pipefail\n"
        "printf '%s\\n' ok\n", encoding="utf-8")
    return path


def test_check_exit_code_for_hold(bad_script, capsys):
    assert main(["check", str(bad_script)]) == 1
    out = capsys.readouterr().out
    assert "판정 보류" in out
    assert "한계:" in out


def test_check_exit_code_for_pass(good_script, capsys):
    assert main(["check", str(good_script)]) == 0
    assert "판정 통과" in capsys.readouterr().out


def test_check_json(bad_script, capsys):
    main(["check", str(bad_script), "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["verdict"] == "보류"
    assert data["findings"]


def test_area_subcommand_only_that_area(bad_script, capsys):
    main(["danger", str(bad_script)])
    out = capsys.readouterr().out
    assert "danger-rm-rf-var" in out
    assert "flow-read-no-r" not in out


def test_argv_with_values(bad_script, capsys):
    main(["argv", str(bad_script), "--set", "DIR=/tmp/a b"])
    out = capsys.readouterr().out
    assert "rm -rf /tmp/a b" in out          # 값이 공백을 담으면 인자가 둘이 된다
    assert "모르는 값" in out


def test_argv_rejects_bad_set(bad_script):
    with pytest.raises(SystemExit):
        main(["argv", str(bad_script), "--set", "noequals"])


def test_fix_writes_new_file(bad_script, tmp_path, capsys):
    out_path = tmp_path / "fixed.sh"
    main(["fix", str(bad_script), "--out", str(out_path)])
    assert out_path.exists()
    text = out_path.read_text(encoding="utf-8")
    assert "set -euo pipefail" in text
    assert '"$DIR"' in text
    assert "read -r x" in text


def test_fix_default_output_name(bad_script, capsys):
    main(["fix", str(bad_script)])
    sibling = bad_script.with_name("bad-fixed.sh")
    assert sibling.exists()


def test_compare_reports_delta(tmp_path, capsys):
    before = tmp_path / "b.sh"
    after = tmp_path / "a.sh"
    before.write_text("#!/bin/bash\nrm -rf $D\n", encoding="utf-8")
    after.write_text("#!/usr/bin/env bash\nset -euo pipefail\nrm -rf \"${D:?}\"\n",
                     encoding="utf-8")
    main(["compare", str(before), str(after)])
    out = capsys.readouterr().out
    assert "점수 차이" in out
    assert "해결된 규칙" in out


def test_rules_listing(capsys):
    main(["rules", "--area", "contract"])
    assert "contract-no-help" in capsys.readouterr().out


def test_explain(capsys):
    main(["explain", "danger-curl-pipe-shell"])
    assert "괜찮은 때" in capsys.readouterr().out


def test_no_command_prints_help(capsys):
    assert main([]) == 2
    assert "usage" in capsys.readouterr().out.lower()


def test_module_entrypoint_runs():
    result = subprocess.run([sys.executable, "-m", "shell_guard.cli", "rules",
                             "--area", "secret"],
                            cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0
    assert "secret-literal-token" in result.stdout
