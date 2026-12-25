"""CLI 와 보고서 — check · fix · catalog · explain · overview."""

from __future__ import annotations

import json

import pytest

from playbook_guard import cli, rules as R
from testkit import EXAMPLES, clean_files, make_project


def test_cli_check_before_exit_code_and_text(capsys):
    code = cli.main(["check", str(EXAMPLES / "before")])
    out = capsys.readouterr().out
    assert code == 2
    assert "0/100" in out and "판정 보류" in out and "한계:" in out
    assert "[play-remote-user-root]" in out


def test_cli_check_after_exit_code_and_text(capsys):
    code = cli.main(["check", str(EXAMPLES / "after")])
    out = capsys.readouterr().out
    assert code == 0
    assert "100/100" in out and "판정 통과" in out


def test_cli_check_single_file_loads_parent(tmp_path, capsys):
    project = tmp_path / "proj"
    project.mkdir()
    (project / "site.yml").write_text(
        "- name: p\n  hosts: web\n  strategy: free\n  tasks:\n    - name: t\n      ansible.builtin.debug:\n        msg: hi\n")
    code = cli.main(["check", str(project / "site.yml")])
    out = capsys.readouterr().out
    assert code == 1 and "92/100" in out and "play-strategy-free" in out


def test_cli_check_json_has_summary(capsys):
    code = cli.main(["check", str(EXAMPLES / "before"), "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 2
    assert payload["score"] == 0 and payload["verdict"] == "hold"
    assert payload["counts"] == {"block": 21, "warn": 34, "note": 31, "hold": 0}
    assert "묶음:" in payload["summary"]
    assert any(f["rule"] == "secret-var-plaintext" for f in payload["findings"])


def test_cli_check_extra_reports(capsys):
    code = cli.main(["check", str(EXAMPLES / "before"), "--grouped", "--limit", "40", "--plan",
                     "--verification", "--sensitive", "--yaml", "--config", "--tasks"])
    out = capsys.readouterr().out
    assert code == 2
    for needle in ("── 막음", "고치기 계획", "검증 계획", "민감 경로", "YAML 1.1", "host_key_checking",
                   "ansible.cfg", "[role:webapp]", "[play]", "플레이"):
        assert needle in out, needle


def test_cli_fix_writes_new_file_and_refuses_existing(tmp_path, capsys):
    out_path = tmp_path / "site-fixed.yml"
    code = cli.main(["fix", str(EXAMPLES / "before" / "site.yml"), "--out", str(out_path)])
    text = capsys.readouterr().out
    assert code == 2  # 남은 막음이 있다
    assert "새 파일:" in text and "자동 수정" in text
    assert out_path.exists() and "ansible.builtin.uri" in out_path.read_text()
    # 이미 있으면 거부 (exit 1)
    code2 = cli.main(["fix", str(EXAMPLES / "before" / "site.yml"), "--out", str(out_path)])
    err = capsys.readouterr()
    assert code2 == 1 and "오류" in err.err


def test_cli_fix_clean_example_is_noop_exit_zero(tmp_path, capsys):
    out_path = tmp_path / "clean.yml"
    code = cli.main(["fix", str(EXAMPLES / "after" / "site.yml"), "--out", str(out_path)])
    out = capsys.readouterr().out
    assert code == 0 and "자동 수정 0개" in out


def test_cli_fix_requires_file_not_dir(capsys):
    with pytest.raises(SystemExit):
        cli.main(["fix", str(EXAMPLES / "before"), "--out", "/tmp/x.yml"])


def test_cli_catalog_area_and_json(capsys):
    code = cli.main(["catalog", "--area", "yaml11"])
    out = capsys.readouterr().out
    assert code == 0 and "yaml11-mode-octal-int" in out and "parse-yaml-invalid" not in out
    code = cli.main(["catalog", "--json"])
    items = json.loads(capsys.readouterr().out)
    assert len(items) == 133 and all("penalty" in i for i in items)
    with pytest.raises(SystemExit):
        cli.main(["catalog", "--area", "nope"])


def test_cli_explain_and_overview(capsys):
    code = cli.main(["explain", "module-tls-verify-off"])
    out = capsys.readouterr().out
    assert code == 0 and "막음" in out and "validate_certs" in out
    with pytest.raises(SystemExit):
        cli.main(["explain", "nope"])
    code = cli.main(["overview"])
    out = capsys.readouterr().out
    assert code == 0 and "툴 28개" in out and "규칙 133종" in out


def test_cli_check_missing_path():
    with pytest.raises(SystemExit):
        cli.main(["check", "/no/such/path"])


def test_load_path_returns_source_rel_for_file():
    project, source = cli.load_path(str(EXAMPLES / "before" / "site.yml"))
    assert source == "site.yml" and project.has_anything()
    project2, source2 = cli.load_path(str(EXAMPLES / "before"))
    assert source2 is None


def test_cli_tool_count_matches_server():
    from playbook_guard import server
    assert cli.TOOL_COUNT == server.TOOL_COUNT == 28
    assert cli.TOOL_COUNT == len(R.RULES) - 105  # 우연 아님: 133 - 105 = 28


def test_catalog_counts_and_every_area_nonempty():
    assert set(R.AREA_ORDER) == set(R.AREA_KO)
    for area in R.AREA_ORDER:
        assert any(r.area == area for r in R.RULES.values())
    assert "합계 133종" in "\n".join(R.catalog_lines())
