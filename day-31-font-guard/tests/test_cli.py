"""CLI — 사람이 쓰는 입구가 실제로 답을 내는가, 종료 코드가 판정을 말하는가."""

from __future__ import annotations

import pytest

from conftest import LATIN_TEXT, make_font
from font_guard import cli
from helpers import build

GOOD = ("@font-face { font-family: 'T'; font-weight: 400; font-display: swap; "
        "src: url('fonts/a.woff2') format('woff2'); }\n"
        "body { font-family: 'T', system-ui, sans-serif; }\n")
BAD = ("@font-face { font-family: 'T'; font-weight: 500; src: url('fonts/a.ttf'); }\n"
       "body { font-family: 'T'; }\n")


@pytest.fixture()
def good_site(tmp_path):
    font = make_font(tmp_path / "a.woff2", text=LATIN_TEXT, flavor="woff2")
    build(tmp_path, GOOD, fonts={"fonts/a.woff2": font}, text="The quick 0123")
    return tmp_path / "fonts.css"


@pytest.fixture()
def bad_site(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The")
    build(tmp_path, BAD, fonts={"fonts/a.ttf": font}, text="The 漢")
    return tmp_path / "fonts.css"


def test_check_pass_exit_zero(good_site, capsys):
    code = cli.main(["check", str(good_site)])
    out = capsys.readouterr().out
    assert code == 0
    assert "점수 100/100" in out
    assert "판정 통과" in out


def test_check_hold_exit_two(bad_site, capsys):
    code = cli.main(["check", str(bad_site)])
    out = capsys.readouterr().out
    assert code == 2
    assert "보류" in out
    assert "영역 | 막음" in out


def test_check_json(good_site, capsys):
    cli.main(["check", str(good_site), "--json"])
    out = capsys.readouterr().out
    assert '"score": 100' in out


def test_font_command(tmp_path, capsys):
    face = make_font(tmp_path / "a.ttf", text=LATIN_TEXT)
    code = cli.main(["font", str(face), "--text", "The quick 漢"])
    out = capsys.readouterr().out
    assert code == 0
    assert "UPM" in out
    assert "덮음" in out


def test_rules_and_explain(capsys):
    assert cli.main(["rules", "--area", "license"]) == 0
    out = capsys.readouterr().out
    assert "lic-no-embedding" in out
    assert cli.main(["explain", "lic-no-embedding"]) == 0
    out = capsys.readouterr().out
    assert "왜:" in out and "고치기:" in out
    assert cli.main(["explain", "no-such-rule"]) == 1


def test_catalog(capsys):
    assert cli.main(["catalog"]) == 0
    out = capsys.readouterr().out
    assert "font-guard" in out
    assert "coverage" in out


def test_coverage_and_license_and_site(bad_site, capsys):
    assert cli.main(["coverage", str(bad_site), "--text", "The 漢"]) == 0
    assert "덮음" in capsys.readouterr().out
    assert cli.main(["license", str(bad_site)]) == 0
    assert "fsType" in capsys.readouterr().out
    assert cli.main(["site", str(bad_site), "--text", "The 漢"]) == 0
    assert "쓰는 글자" in capsys.readouterr().out


def test_fix_writes_new_file(bad_site, tmp_path, capsys):
    out_path = tmp_path / "fixed.css"
    code = cli.main(["fix", str(bad_site), "--out", str(out_path),
                     "--required", str(tmp_path / "chars.txt")])
    out = capsys.readouterr().out
    assert out_path.exists()
    assert "새 CSS" in out
    assert "쓰는 글자 파일" in out
    assert code in (0, 2)


def test_compare_fonts(tmp_path, capsys):
    left = make_font(tmp_path / "l.ttf", text="ABC")
    right = make_font(tmp_path / "r.ttf", text="ABCD")
    assert cli.main(["compare", str(left), str(right)]) == 0
    out = capsys.readouterr().out
    assert "왼쪽만" in out or "오른쪽만" in out


def test_compare_css(bad_site, tmp_path, capsys):
    fixed = tmp_path / "other.css"
    fixed.write_text(GOOD.replace("fonts/a.woff2", "fonts/a.ttf")
                     .replace("format('woff2')", "format('truetype')"), encoding="utf-8")
    code = cli.main(["compare-css", str(bad_site), str(fixed), "--text", "The"])
    assert code == 0
    assert "→" in capsys.readouterr().out


def test_no_command_prints_help(capsys):
    assert cli.main([]) == 1
    assert "font-guard" in capsys.readouterr().out


def test_missing_file_error(tmp_path, capsys):
    assert cli.main(["font", str(tmp_path / "nope.ttf")]) == 1
    assert "오류" in capsys.readouterr().err
