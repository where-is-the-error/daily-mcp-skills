"""접근성 — 대체 텍스트·제목·표 머리글·링크 글자·언어."""

from __future__ import annotations

import pytest
from conftest import make_docx, paragraph, rule_ids

from docx_guard import access
from docx_guard.package import load

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
RL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"


def drawing(alt: str | None = None) -> str:
    descr = f' descr="{alt}"' if alt else ""
    return ("<w:p><w:r><w:drawing><wp:inline><wp:extent cx=\"100\" cy=\"100\"/>"
            f'<wp:docPr id="1" name="사진 1"{descr}/></wp:inline></w:drawing></w:r></w:p>')


def table(header: bool) -> str:
    trpr = "<w:trPr><w:tblHeader/></w:trPr>" if header else ""
    return ("<w:tbl>" + f"<w:tr>{trpr}<w:tc><w:p><w:r><w:t>항목</w:t></w:r></w:p></w:tc></w:tr>"
            "</w:tbl>")


def link(text: str) -> str:
    return f'<w:p><w:hyperlink r:id="rId1"><w:r><w:t>{text}</w:t></w:r></w:hyperlink></w:p>'


def styles(lang: str = "") -> str:
    inner = f'<w:lang w:val="{lang}"/>' if lang else ""
    return (f'<?xml version="1.0"?><w:styles xmlns:w="{W}"><w:docDefaults><w:rPrDefault>'
            f"<w:rPr>{inner}</w:rPr></w:rPrDefault></w:docDefaults></w:styles>")


def test_image_without_alt(tmp_path):
    pkg = load(make_docx(tmp_path, drawing()))
    scan = access.scan(pkg)
    assert scan.images == 1 and scan.images_without_alt == 1
    assert "a11y-img-alt" in rule_ids(access.report(pkg)[0])


def test_image_with_alt(tmp_path):
    pkg = load(make_docx(tmp_path, drawing("지원자 사진")))
    assert access.scan(pkg).images_without_alt == 0


def test_heading_missing(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("본문만")))
    assert "a11y-heading" in rule_ids(access.report(pkg)[0])


def test_heading_present(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("지원서", style="Heading1")))
    assert access.scan(pkg).headings == 1
    assert "a11y-heading" not in rule_ids(access.report(pkg)[0])


def test_korean_heading_style(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("제목", style="제목 1")))
    assert access.scan(pkg).headings == 1


def test_table_header_missing(tmp_path):
    pkg = load(make_docx(tmp_path, table(False)))
    scan = access.scan(pkg)
    assert scan.tables == 1 and scan.tables_without_header == 1
    assert "a11y-table-header" in rule_ids(access.report(pkg)[0])


def test_table_header_present(tmp_path):
    pkg = load(make_docx(tmp_path, table(True)))
    assert access.scan(pkg).tables_without_header == 0


@pytest.mark.parametrize("text,flagged", [("여기", True), ("클릭", True), ("here", True),
                                          ("포트폴리오 보기", False)])
def test_vague_link_text(tmp_path, text, flagged):
    pkg = load(make_docx(tmp_path, link(text), rels=[
        ("rId1", f"{RL}hyperlink", "https://example.com", "External")]))
    assert ("a11y-link-text" in rule_ids(access.report(pkg)[0])) is flagged


def test_empty_link(tmp_path):
    body = '<w:p><w:hyperlink r:id="rId1"></w:hyperlink></w:p>'
    pkg = load(make_docx(tmp_path, body, rels=[
        ("rId1", f"{RL}hyperlink", "https://example.com", "External")]))
    assert "a11y-empty-link" in rule_ids(access.report(pkg)[0])


def test_language_from_styles(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={"word/styles.xml": styles("ko-KR")}))
    assert access.scan(pkg).lang == "ko-KR"
    assert "a11y-lang" not in rule_ids(access.report(pkg)[0])


def test_language_missing(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가")))
    assert "a11y-lang" in rule_ids(access.report(pkg)[0])


def test_language_from_settings(tmp_path):
    settings = (f'<?xml version="1.0"?><w:settings xmlns:w="{W}">'
                '<w:themeFontLang w:val="ko-KR"/></w:settings>')
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={"word/settings.xml": settings}))
    assert access.scan(pkg).lang == "ko-KR"


def test_paragraph_count(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("하나") + paragraph("둘")))
    assert access.scan(pkg).paragraphs == 2


def test_clean_document_access(tmp_path):
    body = paragraph("지원서", style="Heading1") + drawing("사진") + table(True)
    pkg = load(make_docx(tmp_path, body, parts={"word/styles.xml": styles("ko-KR")}))
    assert access.report(pkg)[0] == []


def test_as_dict(tmp_path):
    data = access.scan(load(make_docx(tmp_path, paragraph("가")))).as_dict()
    for key in ("images", "images_without_alt", "headings", "paragraphs", "tables",
                "tables_without_header", "vague_links", "empty_links", "lang"):
        assert key in data
