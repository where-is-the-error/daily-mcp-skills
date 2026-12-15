"""OOXML 읽기 — 문단·런·속성, 그리고 mc:Fallback 을 두 번 세지 않기."""

from __future__ import annotations

import pytest
from conftest import make_docx

from docx_guard import ooxml
from docx_guard.package import load


def test_paragraph_text(tmp_path):
    pkg = load(make_docx(tmp_path, "<w:p><w:r><w:t>안녕</w:t></w:r></w:p>"))
    assert ooxml.visible_text(pkg) == "안녕"


def test_multiple_runs_joined(tmp_path):
    body = "<w:p><w:r><w:t>가</w:t></w:r><w:r><w:t>나</w:t></w:r></w:p>"
    pkg = load(make_docx(tmp_path, body))
    assert ooxml.visible_text(pkg) == "가나"


def test_tab_and_break(tmp_path):
    body = "<w:p><w:r><w:t>a</w:t><w:tab/><w:t>b</w:t><w:br/><w:t>c</w:t></w:r></w:p>"
    pkg = load(make_docx(tmp_path, body))
    text = ooxml.visible_text(pkg)
    assert "a\tb\nc" == text


def test_deleted_text_not_visible(tmp_path):
    body = ("<w:p><w:r><w:t>남는 글자</w:t></w:r>"
            '<w:del w:id="1" w:author="a"><w:r><w:delText>지운 글자</w:delText></w:r></w:del></w:p>')
    pkg = load(make_docx(tmp_path, body))
    text = ooxml.visible_text(pkg)
    assert "남는 글자" in text and "지운 글자" not in text


def test_fallback_not_counted(tmp_path):
    body = (
        '<w:p><w:r><w:t>본문</w:t></w:r>'
        '<mc:AlternateContent><mc:Choice Requires="wps"><w:r><w:t>선택</w:t></w:r></mc:Choice>'
        "<mc:Fallback><w:r><w:t>대체</w:t></w:r></mc:Fallback></mc:AlternateContent></w:p>"
    )
    pkg = load(make_docx(tmp_path, body))
    text = ooxml.visible_text(pkg)
    assert "선택" in text and "대체" not in text


def test_empty_paragraph_skipped(tmp_path):
    body = "<w:p><w:r><w:t> </w:t></w:r></w:p><w:p><w:r><w:t>글</w:t></w:r></w:p>"
    pkg = load(make_docx(tmp_path, body))
    assert ooxml.visible_text(pkg) == "글"


def test_text_lines_parts(tmp_path):
    body = "<w:p><w:r><w:t>본문</w:t></w:r></w:p>"
    header = ('<?xml version="1.0"?><w:hdr xmlns:w="%s"><w:p><w:r><w:t>머리글</w:t></w:r></w:p>'
              "</w:hdr>" % ooxml.NS["w"])
    pkg = load(make_docx(tmp_path, body, parts={"word/header1.xml": header}))
    lines = ooxml.text_lines(pkg)
    assert ("word/document.xml", "본문") in lines
    assert ("word/header1.xml", "머리글") in lines


def test_paragraph_style(tmp_path):
    body = '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>제목</w:t></w:r></w:p>'
    pkg = load(make_docx(tmp_path, body))
    p = list(ooxml.paragraphs(pkg.xml("word/document.xml")))[0]
    assert ooxml.paragraph_style(p) == "Heading1"


@pytest.mark.parametrize("props,expected", [
    ("<w:vanish/>", "vanish"),
    ('<w:color w:val="FFFFFF"/>', "white"),
    ('<w:sz w:val="2"/>', "tiny"),
    ("", "none"),
])
def test_run_props(tmp_path, props, expected):
    body = f"<w:p><w:r><w:rPr>{props}</w:rPr><w:t>x</w:t></w:r></w:p>"
    pkg = load(make_docx(tmp_path, body))
    run = list(ooxml.runs(list(ooxml.paragraphs(pkg.xml("word/document.xml")))[0]))[0]
    item = ooxml.RunProps(run)
    if expected == "vanish":
        assert item.vanish
    elif expected == "white":
        assert item.white
    elif expected == "tiny":
        assert item.size_half_points == 2
    else:
        assert not (item.vanish or item.white or item.size_half_points)


def test_runprops_without_rpr(tmp_path):
    body = "<w:p><w:r><w:t>x</w:t></w:r></w:p>"
    pkg = load(make_docx(tmp_path, body))
    run = list(ooxml.runs(list(ooxml.paragraphs(pkg.xml("word/document.xml")))[0]))[0]
    props = ooxml.RunProps(run)
    assert props.color == "" and props.size_half_points == 0 and not props.vanish


def test_bad_size_value(tmp_path):
    body = '<w:p><w:r><w:rPr><w:sz w:val="abc"/></w:rPr><w:t>x</w:t></w:r></w:p>'
    pkg = load(make_docx(tmp_path, body))
    run = list(ooxml.runs(list(ooxml.paragraphs(pkg.xml("word/document.xml")))[0]))[0]
    assert ooxml.RunProps(run).size_half_points == 0


def test_field_instructions(tmp_path):
    body = ('<w:p><w:r><w:instrText>DDEAUTO Excel Sheet1</w:instrText></w:r>'
            '<w:r><w:fldSimple w:instr=" INCLUDETEXT &quot;a.docx&quot; "><w:r><w:t>x</w:t></w:r>'
            "</w:fldSimple></w:r></w:p>")
    pkg = load(make_docx(tmp_path, body))
    instructions = ooxml.field_instructions(pkg.xml("word/document.xml"))
    assert any("DDEAUTO" in text for text in instructions)
    assert any("INCLUDETEXT" in text for text in instructions)


def test_hyperlink_targets(tmp_path):
    body = '<w:p><w:hyperlink r:id="rId9"><w:r><w:t>링크</w:t></w:r></w:hyperlink></w:p>'
    pkg = load(make_docx(tmp_path, body, rels=[
        ("rId9", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
         "https://example.com", "External")]))
    assert ooxml.hyperlink_targets(pkg) == [("링크", "https://example.com")]


def test_hyperlink_without_rel(tmp_path):
    body = '<w:p><w:hyperlink r:id="rIdX"><w:r><w:t>링크</w:t></w:r></w:hyperlink></w:p>'
    pkg = load(make_docx(tmp_path, body))
    assert ooxml.hyperlink_targets(pkg) == [("링크", "")]


def test_tables_rows_cells(tmp_path):
    body = ("<w:tbl><w:tr><w:tc><w:p><w:r><w:t>a</w:t></w:r></w:p></w:tc>"
            "</w:tr></w:tbl>")
    pkg = load(make_docx(tmp_path, body))
    root = pkg.xml("word/document.xml")
    table = list(ooxml.tables(root))[0]
    row = list(ooxml.rows(table))[0]
    assert len(list(ooxml.cells(row))) == 1


def test_paragraph_hidden_all_runs(tmp_path):
    body = "<w:p><w:r><w:rPr><w:vanish/></w:rPr><w:t>숨김</w:t></w:r></w:p>"
    pkg = load(make_docx(tmp_path, body))
    assert ooxml.text_lines(pkg, include_hidden=False) == []


def test_paragraph_partially_hidden_kept(tmp_path):
    body = ("<w:p><w:r><w:rPr><w:vanish/></w:rPr><w:t>숨김</w:t></w:r>"
            "<w:r><w:t>보임</w:t></w:r></w:p>")
    pkg = load(make_docx(tmp_path, body))
    assert ooxml.text_lines(pkg, include_hidden=False) != []


def test_text_box_text_counted_once(tmp_path):
    """Choice(wps) 와 Fallback(VML) 에 같은 텍스트 상자가 두 번 들어 있다."""
    box = "<w:txbxContent><w:p><w:r><w:t>상자 안 글자</w:t></w:r></w:p></w:txbxContent>"
    body = (
        "<w:p><w:r><mc:AlternateContent>"
        f'<mc:Choice Requires="wps"><w:drawing><wp:anchor><wp:docPr id="1" name="상자"/>'
        f"<a:graphic><a:graphicData><wps:wsp><wps:txbx>{box}</wps:txbx></wps:wsp>"
        "</a:graphicData></a:graphic></wp:anchor></w:drawing></mc:Choice>"
        f'<mc:Fallback><w:pict><v:shape><v:textbox>{box}</v:textbox></v:shape></w:pict>'
        "</mc:Fallback></mc:AlternateContent></w:r></w:p>"
    )
    pkg = load(make_docx(tmp_path, body))
    text = ooxml.visible_text(pkg)
    assert text.count("상자 안 글자") == 1


def test_walk_skips_textbox_for_runs(tmp_path):
    box = "<w:txbxContent><w:p><w:r><w:t>안</w:t></w:r></w:p></w:txbxContent>"
    body = f"<w:p><w:r><w:pict><v:shape><v:textbox>{box}</v:textbox></v:shape></w:pict></w:r></w:p>"
    pkg = load(make_docx(tmp_path, body))
    outer = list(ooxml.paragraphs(pkg.xml("word/document.xml")))[0]
    assert ooxml.paragraph_text(outer) == ""
    assert "안" in ooxml.visible_text(pkg)
