"""바깥 참조 — 외부 관계·로컬 경로·UNC·위험 필드."""

from __future__ import annotations

import pytest
from conftest import make_docx, paragraph, rule_ids

from docx_guard import links
from docx_guard.package import load

RL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"


def doc_with(*rels, body: str = "", parts: dict | None = None):
    return dict(rels=list(rels), body=body, parts=parts or {})


@pytest.mark.parametrize("target,family", [
    ("https://example.com/a", "web"),
    ("http://example.com", "web"),
    ("mailto:a@b.co", "mail"),
    ("file:///C:/Users/a/x.docx", "local"),
    ("C:\\Users\\a\\x.docx", "local"),
    ("/home/user/x", "local"),
    ("\\\\server\\share\\x", "unc"),
    ("media/a.jpg", "other"),
])
def test_classify(target, family):
    assert links.classify(target) == family


def test_no_external(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가")))
    scan = links.scan(pkg)
    assert scan.external == [] and scan.local_paths == []


def test_external_hyperlink_counted(tmp_path):
    body = '<w:p><w:hyperlink r:id="rId1"><w:r><w:t>링크</w:t></w:r></w:hyperlink></w:p>'
    pkg = load(make_docx(tmp_path, body,
                         rels=[("rId1", f"{RL}hyperlink", "https://example.com", "External")]))
    found, scan = links.report(pkg)
    assert scan.external == [("hyperlink", "https://example.com")]
    assert scan.hyperlinks == [("링크", "https://example.com")]
    assert "ext-hyperlink" in rule_ids(found)


def test_local_path_rel_is_block(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), rels=[
        ("rId1", f"{RL}hyperlink", "file:///C:/Users/kbg/Desktop/x.docx", "External")]))
    found, _ = links.report(pkg)
    assert "ext-local-path" in rule_ids(found)


def test_attached_template_block(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), rels=[
        ("rId1", f"{RL}attachedTemplate", "C:\\Users\\kbg\\Templates\\이력서.dotx", "External")]))
    found, _ = links.report(pkg)
    assert "ext-attached-template" in rule_ids(found)


def test_linked_image(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), rels=[
        ("rId1", f"{RL}image", "file://server/share/a.jpg", "External")]))
    found, _ = links.report(pkg)
    assert "ext-linked-image" in rule_ids(found)


def test_alt_chunk(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), rels=[
        ("rId1", f"{RL}aFChunk", "chunk.html", "External")]))
    found, _ = links.report(pkg)
    assert "ext-altchunk" in rule_ids(found)


def test_sub_document(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), rels=[
        ("rId1", f"{RL}subDocument", "sub.docx", "")],
        parts={"word/sub.docx": b"x"}))
    found, _ = links.report(pkg)
    assert "ext-subdocument" in rule_ids(found)


def test_unc_path_in_rel(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), rels=[
        ("rId1", f"{RL}hyperlink", "\\\\fileserver\\share\\x.docx", "External")]))
    found, _ = links.report(pkg)
    assert "ext-unc-path" in rule_ids(found)


def test_include_field(tmp_path):
    body = ('<w:p><w:fldSimple w:instr=" INCLUDETEXT &quot;C:\\\\a.docx&quot; ">'
            "<w:r><w:t>x</w:t></w:r></w:fldSimple></w:p>")
    pkg = load(make_docx(tmp_path, body))
    found, scan = links.report(pkg)
    assert "ext-include-field" in rule_ids(found)
    assert any("INCLUDETEXT" in text for text in scan.fields)


def test_dde_field(tmp_path):
    body = ('<w:p><w:r><w:instrText> DDEAUTO Excel Sheet1 </w:instrText></w:r></w:p>')
    pkg = load(make_docx(tmp_path, body))
    found, _ = links.report(pkg)
    assert "ext-dde-field" in rule_ids(found)


def test_many_external_relations(tmp_path):
    rels = [(f"rId{index}", f"{RL}hyperlink", f"https://e{index}.com", "External")
            for index in range(3)]
    pkg = load(make_docx(tmp_path, paragraph("가"), rels=rels))
    found, _ = links.report(pkg)
    assert "ext-relations" in rule_ids(found)


def test_two_external_relations_not_flagged(tmp_path):
    rels = [(f"rId{index}", f"{RL}hyperlink", f"https://e{index}.com", "External")
            for index in range(2)]
    pkg = load(make_docx(tmp_path, paragraph("가"), rels=rels))
    assert "ext-relations" not in rule_ids(links.report(pkg)[0])


def test_local_path_inside_text(tmp_path):
    body = paragraph("자세한 내용은 C:\\Users\\kbg\\Desktop\\메모.docx 참고")
    pkg = load(make_docx(tmp_path, body))
    scan = links.scan(pkg)
    assert any("C:\\Users\\kbg" in path for path in scan.local_paths)


def test_unix_home_path(tmp_path):
    body = paragraph("경로 /home/kbg/work/a.docx")
    pkg = load(make_docx(tmp_path, body))
    assert any("/home/kbg" in path for path in links.scan(pkg).local_paths)


def test_no_duplicate_paths(tmp_path):
    body = paragraph("C:\\Users\\kbg\\a.docx") + paragraph("C:\\Users\\kbg\\a.docx")
    pkg = load(make_docx(tmp_path, body))
    paths = [path for path in links.scan(pkg).local_paths if path.startswith("C:")]
    assert len(paths) == len(set(paths))


def test_clean_document_no_external(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가")))
    scan = links.scan(pkg)
    assert scan.external == [] and scan.fields == []


def test_fields_from_header(tmp_path):
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    header = (f'<?xml version="1.0"?><w:hdr xmlns:w="{W}"><w:p><w:r>'
              "<w:instrText>INCLUDEPICTURE file:///C:/a.png</w:instrText></w:r></w:p></w:hdr>")
    pkg = load(make_docx(tmp_path, paragraph("본문"), parts={"word/header1.xml": header}))
    assert any("INCLUDEPICTURE" in text for text in links.scan(pkg).fields)


def test_as_dict(tmp_path):
    data = links.scan(load(make_docx(tmp_path, paragraph("가")))).as_dict()
    for key in ("external", "kinds", "hyperlinks", "local_paths", "unc_paths", "fields"):
        assert key in data


def test_before_example_external(before_audit):
    data = before_audit.stats["external"]
    assert data["external"] >= 2
    assert any("Templates" in path for path in data["local_paths"])
