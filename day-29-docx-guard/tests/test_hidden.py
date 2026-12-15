"""숨은 텍스트 — vanish·흰 글자·1pt·숨긴 행."""

from __future__ import annotations

import pytest
from conftest import make_docx, paragraph, rule_ids, run

from docx_guard import hidden
from docx_guard.package import load

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def test_no_hidden(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("보이는 글자")))
    scan = hidden.scan(pkg)
    assert scan.total == 0 and scan.hidden_rows == 0


def test_vanish_counted(tmp_path):
    body = "<w:p>" + run("숨김", "<w:vanish/>") + "</w:p>"
    scan = hidden.scan(load(make_docx(tmp_path, body)))
    assert scan.vanish == 1 and scan.samples["vanish"] == ["숨김"]


def test_vanish_with_value_zero(tmp_path):
    """`w:vanish w:val="0"` 은 숨김이 아니다 — 우리는 표시가 있으면 숨김으로 본다(보수적)."""
    body = '<w:p><w:r><w:rPr><w:vanish w:val="0"/></w:rPr><w:t>x</w:t></w:r></w:p>'
    scan = hidden.scan(load(make_docx(tmp_path, body)))
    assert scan.vanish == 1


def test_spec_vanish(tmp_path):
    body = "<w:p>" + run("목차", "<w:specVanish/>") + "</w:p>"
    assert hidden.scan(load(make_docx(tmp_path, body))).spec_vanish == 1


def test_web_hidden(tmp_path):
    body = "<w:p>" + run("웹숨김", "<w:webHidden/>") + "</w:p>"
    assert hidden.scan(load(make_docx(tmp_path, body))).web_hidden == 1


@pytest.mark.parametrize("color,counted", [("FFFFFF", 1), ("000000", 0), ("FF0000", 0)])
def test_white_text(tmp_path, color, counted):
    body = f'<w:p><w:r><w:rPr><w:color w:val="{color}"/></w:rPr><w:t>글</w:t></w:r></w:p>'
    assert hidden.scan(load(make_docx(tmp_path, body))).white == counted


@pytest.mark.parametrize("size,counted", [("2", 1), ("4", 0), ("24", 0)])
def test_tiny_font(tmp_path, size, counted):
    body = f'<w:p><w:r><w:rPr><w:sz w:val="{size}"/></w:rPr><w:t>글</w:t></w:r></w:p>'
    assert hidden.scan(load(make_docx(tmp_path, body))).tiny == counted


def test_hidden_row(tmp_path):
    body = ("<w:tbl><w:tr><w:trPr><w:hidden/></w:trPr><w:tc><w:p><w:r><w:t>숨은 행</w:t>"
            "</w:r></w:p></w:tc></w:tr></w:tbl>")
    assert hidden.scan(load(make_docx(tmp_path, body))).hidden_rows == 1


def test_visible_row_not_counted(tmp_path):
    body = ("<w:tbl><w:tr><w:trPr><w:cantSplit/></w:trPr><w:tc><w:p><w:r><w:t>a</w:t></w:r>"
            "</w:p></w:tc></w:tr></w:tbl>")
    assert hidden.scan(load(make_docx(tmp_path, body))).hidden_rows == 0


def test_header_hidden_counted_separately(tmp_path):
    header = (f'<?xml version="1.0"?><w:hdr xmlns:w="{W}"><w:p>'
              '<w:r><w:rPr><w:vanish/></w:rPr><w:t>머리글 숨김</w:t></w:r></w:p></w:hdr>')
    pkg = load(make_docx(tmp_path, paragraph("본문"), parts={"word/header1.xml": header}))
    scan = hidden.scan(pkg)
    assert scan.vanish == 1 and scan.in_header == 1


def test_empty_hidden_run_ignored(tmp_path):
    body = '<w:p><w:r><w:rPr><w:vanish/></w:rPr><w:t> </w:t></w:r></w:p>'
    assert hidden.scan(load(make_docx(tmp_path, body))).vanish == 0


def test_samples_limited_to_three(tmp_path):
    body = "<w:p>" + "".join(run(f"숨김{index}", "<w:vanish/>") for index in range(6)) + "</w:p>"
    scan = hidden.scan(load(make_docx(tmp_path, body)))
    assert scan.vanish == 6 and len(scan.samples["vanish"]) == 3


def test_report_rules(tmp_path):
    body = ("<w:p>" + run("숨김", "<w:vanish/>") + "</w:p>"
            + "<w:p>" + run("흰글자", '<w:color w:val="FFFFFF"/>') + "</w:p>"
            + "<w:p>" + run("작은글자", '<w:sz w:val="2"/>') + "</w:p>")
    pkg = load(make_docx(tmp_path, body))
    found, _ = hidden.report(pkg)
    assert {"hid-vanish", "hid-white-text", "hid-tiny-font"} <= rule_ids(found)


def test_report_clean(tmp_path):
    found, _ = hidden.report(load(make_docx(tmp_path, paragraph("보임"))))
    assert found == []


def test_as_dict(tmp_path):
    data = hidden.scan(load(make_docx(tmp_path, paragraph("가")))).as_dict()
    for key in ("vanish", "spec_vanish", "web_hidden", "white", "tiny", "hidden_rows",
                "in_header", "total", "samples"):
        assert key in data
