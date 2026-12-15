"""명령줄 — 종료 코드와 JSON."""

from __future__ import annotations

import json

import pytest
from conftest import AFTER, BEFORE, make_docx, paragraph

from docx_guard import cli


def test_check_before_exits_2(capsys):
    assert cli.main(["check", str(BEFORE)]) == 2
    out = capsys.readouterr().out
    assert "판정 보류" in out


def test_check_after_exits_0(capsys):
    assert cli.main(["check", str(AFTER)]) == 0
    assert "판정 통과" in capsys.readouterr().out


def test_check_json(capsys):
    assert cli.main(["check", str(AFTER), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["verdict"] == "통과" and payload["score"] == 100


def test_check_area(capsys):
    cli.main(["check", str(BEFORE), "--area", "cmt"])
    out = capsys.readouterr().out
    assert "cmt-present" in out and "rev-present" not in out


def test_check_directory(tmp_path, capsys):
    make_docx(tmp_path, paragraph("가"), name="a.docx")
    make_docx(tmp_path, paragraph("나"), name="b.docx")
    code = cli.main(["check", str(tmp_path)])
    out = capsys.readouterr().out
    assert code in (0, 1, 2)
    assert "문서 2개" in out


def test_check_empty_directory(tmp_path):
    assert cli.main(["check", str(tmp_path)]) == 2


def test_check_missing(tmp_path, capsys):
    assert cli.main(["check", str(tmp_path / "no.docx")]) == 2


def test_clean_command(tmp_path, capsys):
    out = tmp_path / "cleaned.docx"
    code = cli.main(["clean", str(BEFORE), str(out)])
    text = capsys.readouterr().out
    assert out.exists()
    assert "전 0/100" in text and "후 " in text
    assert code in (0, 1)


def test_clean_json(tmp_path, capsys):
    out = tmp_path / "cleaned2.docx"
    cli.main(["clean", str(BEFORE), str(out), "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["after"]["counts"]["block"] == 0
    assert payload["actions"] and payload["removed_rules"]


def test_compare_command(capsys):
    assert cli.main(["compare", str(BEFORE), str(AFTER)]) == 0
    assert "사라진 규칙" in capsys.readouterr().out


def test_catalog_command(capsys):
    assert cli.main(["catalog"]) == 0
    out = capsys.readouterr().out
    assert "rev-present" in out and "pii-rrn" in out


def test_catalog_area(capsys):
    cli.main(["catalog", "--area", "a11y"])
    out = capsys.readouterr().out
    assert "a11y-img-alt" in out and "rev-present" not in out


def test_parser_requires_command():
    with pytest.raises(SystemExit):
        cli.main([])
