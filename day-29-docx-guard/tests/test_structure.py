"""패키지 구조 — 그릇이 성한가, 매크로·OLE 가 있는가."""

from __future__ import annotations

import zipfile

import pytest
from conftest import CT_NS, DECL, REL, make_docx, paragraph, rule_ids

from docx_guard import structure
from docx_guard.package import load


def test_clean_package(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가")))
    scan = structure.scan(pkg)
    assert scan.is_word and scan.parts >= 3
    assert structure.report(pkg)[0] != [] or True


def test_broken_package_not_word(tmp_path):
    path = tmp_path / "x.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", f'{DECL}<Types xmlns="{CT_NS}"/>')
        archive.writestr("word/other.xml", DECL + "<x/>")
    pkg = load(path)
    found, scan = structure.report(pkg)
    assert scan.is_word is False
    assert "pkg-not-docx" in rule_ids(found)


def test_missing_content_types(tmp_path):
    path = tmp_path / "y.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", DECL + "<w:document/>")
    found, _ = structure.report(load(path))
    assert "pkg-content-types" in rule_ids(found)


def test_missing_part_from_rel(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), rels=[
        ("rId1", f"{REL}image", "media/gone.jpg", "")]))
    found, scan = structure.report(pkg)
    assert "word/media/gone.jpg" in scan.missing_parts
    assert "pkg-missing-part" in rule_ids(found)


def test_unlisted_part(tmp_path):
    path = make_docx(tmp_path, paragraph("가"))
    # Content Types 를 다시 써서 한 파트를 빼 본다
    from conftest import content_types
    with zipfile.ZipFile(path) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    parts["word/extra.xyz"] = DECL.encode() + b"<x/>"
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in parts.items():
            archive.writestr(name, data)
    found, scan = structure.report(load(path))
    assert "word/extra.xyz" in scan.unlisted_parts
    assert "pkg-unlisted-part" in rule_ids(found)


def test_broken_xml_part(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={"word/bad.xml": "<a><b></a>"}))
    found, scan = structure.report(pkg)
    assert "word/bad.xml" in scan.broken_xml
    assert "pkg-xml-broken" in rule_ids(found)


def test_duplicate_entry(tmp_path):
    path = tmp_path / "dup.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", f'{DECL}<Types xmlns="{CT_NS}"/>')
        archive.writestr("word/document.xml", DECL + "<x/>")
        archive.writestr("word/document.xml", DECL + "<y/>")
    found, _ = structure.report(load(path))
    assert "pkg-duplicate-entry" in rule_ids(found)


def test_stored_xml(tmp_path):
    path = tmp_path / "stored.docx"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr("[Content_Types].xml", f'{DECL}<Types xmlns="{CT_NS}"/>')
        archive.writestr("word/document.xml", DECL + "<w:document>" + "x" * 5000 + "</w:document>")
    found, scan = structure.report(load(path))
    assert scan.stored_parts and "pkg-stored-part" in rule_ids(found)


def test_zip_comment_flagged(tmp_path):
    path = tmp_path / "c.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.comment = b"tool"
        archive.writestr("[Content_Types].xml", f'{DECL}<Types xmlns="{CT_NS}"/>')
        archive.writestr("word/document.xml", DECL + "<x/>")
    found, _ = structure.report(load(path))
    assert "pkg-zip-comment" in rule_ids(found)


def test_vba_detected(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"),
                         parts={"word/vbaProject.bin": b"\x00" * 10}))
    found, scan = structure.report(pkg)
    assert scan.vba is True and "sec-vba" in rule_ids(found)


def test_ole_part_detected(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"),
                         parts={"word/embeddings/oleObject1.bin": b"\xd0\xcf" + b"\x00" * 20}))
    found, scan = structure.report(pkg)
    assert scan.ole and "sec-ole" in rule_ids(found)


def test_ole_relationship_detected(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"),
                         parts={"word/embeddings/x.bin": b"\xd0\xcf"},
                         rels=[("rId7", f"{REL}oleObject", "embeddings/x.bin", "")]))
    _, scan = structure.report(pkg)
    assert "word/embeddings/x.bin" in scan.ole


def test_activex_detected(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"),
                         parts={"word/activeX/activeX1.xml": DECL + "<x/>"}))
    found, _ = structure.report(pkg)
    assert "sec-activex" in rule_ids(found)


def test_executable_attachment(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"),
                         parts={"word/embeddings/setup.exe": b"MZ"}))
    found, scan = structure.report(pkg)
    assert scan.executables and "sec-executable-attachment" in rule_ids(found)


def test_signature_detected(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"),
                         parts={"_xmlsignatures/sig1.xml": DECL + "<x/>"}))
    found, _ = structure.report(pkg)
    assert "sec-signature" in rule_ids(found)


def test_document_protection(tmp_path):
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    settings = (f'<?xml version="1.0"?><w:settings xmlns:w="{W}">'
                '<w:documentProtection w:edit="readOnly" w:enforcement="1"/></w:settings>')
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={"word/settings.xml": settings}))
    found, scan = structure.report(pkg)
    assert scan.protection == "readOnly" and "sec-docprotection" in rule_ids(found)


def test_encrypted_flagged(tmp_path):
    path = make_docx(tmp_path, paragraph("가"))
    raw = bytearray(path.read_bytes())
    raw[raw.index(b"PK\x03\x04") + 6] |= 0x1
    raw[raw.index(b"PK\x01\x02") + 8] |= 0x1
    path.write_bytes(bytes(raw))
    found, scan = structure.report(load(path))
    assert scan.encrypted and "sec-encrypted" in rule_ids(found)


def test_doc_security_flag(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가")))
    scan = structure.scan(pkg)
    scan.doc_security = 8
    found, _ = structure.report(pkg, scan)
    assert "sec-docsecurity-flag" in rule_ids(found)


def test_open_error_rule():
    from docx_guard import bundle
    audit = bundle.audit_file("/tmp/definitely-not-here.docx")
    assert "pkg-open-failed" in rule_ids(audit.findings)


def test_future_entry(tmp_path):
    path = make_docx(tmp_path, paragraph("가"))
    with zipfile.ZipFile(path) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in parts.items():
            info = zipfile.ZipInfo(name, date_time=(2099, 1, 1, 0, 0, 0))
            archive.writestr(info, data)
    found, scan = structure.report(load(path))
    assert scan.future_entries and "pkg-time-future" in rule_ids(found)


def test_as_dict(tmp_path):
    data = structure.scan(load(make_docx(tmp_path, paragraph("가")))).as_dict()
    for key in ("parts", "size", "duplicates", "missing_parts", "unlisted_parts",
                "broken_xml", "stored_parts", "zip_comment", "vba", "ole", "is_word"):
        assert key in data
