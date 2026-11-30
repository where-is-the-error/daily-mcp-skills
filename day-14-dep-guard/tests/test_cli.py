"""CLI — 종료 코드와 각 하위 명령의 출력. 실제 스냅샷으로 돈다 (네트워크 없음)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dep_guard import cli

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
DATA = ROOT / "data" / "packages"


def run(*args: str) -> int:
    return cli.main(["--data", str(DATA), *args])


class TestAudit:
    def test_bad_manifest_blocks(self, capsys):
        code = run("audit", str(EXAMPLES / "portfolio-app" / "package.json"))
        output = capsys.readouterr().out
        assert code == 2
        assert "판정 막음" in output
        assert "설치 전에 고칠 것" in output

    def test_clean_manifest_holds_or_passes(self, capsys):
        code = run("audit", str(EXAMPLES / "py-service" / "requirements.txt"))
        assert code in {0, 1}
        assert "종합" not in capsys.readouterr().out

    def test_missing_snapshot_blocks(self, capsys, tmp_path):
        path = tmp_path / "package.json"
        path.write_text(json.dumps({"dependencies": {"definitely-not-a-real-package-xyz": "^1.0.0"}}))
        code = run("audit", str(path))
        assert code == 2
        assert "스냅샷이 없습니다" in capsys.readouterr().out

    def test_json_output(self, capsys):
        run("audit", str(EXAMPLES / "portfolio-app" / "package.json"), "--json")
        payload = json.loads(capsys.readouterr().out)
        assert payload["verdict"] == "막음"
        assert payload["counts"]["block"] >= 1
        assert payload["deps"][0]["name"]

    def test_severity_block_only(self, capsys):
        run("audit", str(EXAMPLES / "portfolio-app" / "package.json"), "--severity", "block")
        output = capsys.readouterr().out
        assert "[참고]" not in output
        assert "설치 전에 고칠 것" in output

    def test_unknown_file(self, capsys, tmp_path):
        path = tmp_path / "Pipfile"
        path.write_text("")
        assert run("audit", str(path)) == 3

    def test_policy_block_flag(self, capsys):
        code = run("audit", str(EXAMPLES / "neutral-app" / "package.json"), "--block", "MIT")
        assert code == 2


class TestCheck:
    def test_known_package(self, capsys):
        code = run("check", "npm", "axios", "--spec", "0.21.4")
        output = capsys.readouterr().out
        assert "axios" in output
        assert code in {1, 2}

    def test_clean_package(self, capsys):
        code = run("check", "pypi", "fastapi", "--spec", "==0.115.6")
        assert code in {0, 1}

    def test_name_with_version(self, capsys):
        code = run("check", "npm", "express@4.22.3")
        assert code in {0, 1, 2}
        assert "express" in capsys.readouterr().out

    def test_missing_snapshot(self, capsys):
        code = run("check", "npm", "does-not-exist-zzz")
        assert code == 2
        assert "스냅샷 없음" in capsys.readouterr().out


class TestLookup:
    def test_lookup(self, capsys):
        assert run("lookup", "npm", "request") == 0
        output = capsys.readouterr().out
        assert "request" in output
        assert "출처" in output

    def test_lookup_missing(self, capsys):
        assert run("lookup", "npm", "nope-zzz") == 3


class TestLicense:
    def test_license_rows(self, capsys):
        assert run("license", "pypi", "ansible") == 0
        output = capsys.readouterr().out
        assert "GPL-3.0-or-later" in output

    def test_allow_override(self, capsys):
        run("license", "pypi", "ansible", "--allow", "GPL-3.0-or-later")
        output = capsys.readouterr().out
        assert "허용" in output


class TestUpgrade:
    def test_upgrade_found(self, capsys):
        code = run("upgrade", "npm", "axios", "0.21.4")
        assert code == 0
        assert "같은 major" in capsys.readouterr().out

    def test_upgrade_missing_package(self, capsys):
        assert run("upgrade", "npm", "nope-zzz", "1.0.0") == 3

    def test_upgrade_bad_version(self, capsys):
        assert run("upgrade", "npm", "axios", "abc") == 3


class TestTyposquat:
    def test_near_name(self, capsys):
        assert run("typosquat", "lodahs") == 0
        assert "lodash" in capsys.readouterr().out

    def test_far_name(self, capsys):
        assert run("typosquat", "zzzqxv") == 0
        assert "가까운 인기 이름이 없습니다" in capsys.readouterr().out


class TestDiff:
    def test_diff(self, capsys):
        assert run("diff", "npm", "axios", "0.21.4", "1.21.1") == 0
        output = capsys.readouterr().out
        assert "설치 훅" in output

    def test_diff_missing_version(self, capsys):
        assert run("diff", "npm", "axios", "0.21.4", "9.9.9") == 3


class TestOther:
    def test_rules(self, capsys):
        assert run("rules") == 0
        output = capsys.readouterr().out
        assert "규칙 46종" in output
        assert "문제 아닌 때" in output

    def test_overview(self, capsys):
        assert run("overview") == 0
        output = capsys.readouterr().out
        assert "한계" in output
        assert "npm" in output

    def test_no_command(self):
        with pytest.raises(SystemExit):
            cli.main([])
