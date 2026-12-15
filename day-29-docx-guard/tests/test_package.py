"""패키지 — ZIP·Content Types·관계를 읽는 층."""

from __future__ import annotations

import zipfile

import pytest
from conftest import (CT_NS, DECL, REL, app_xml, core_xml, make_docx, paragraph,
                      part_names, read_part)

from docx_guard import package as P


def test_load_minimal(tmp_path):
    path = make_docx(tmp_path, paragraph("안녕"))
    pkg = P.load(path)
    assert pkg.main_part == "word/document.xml"
    assert pkg.has("word/document.xml")
    assert pkg.content_types.present
    assert not pkg.encrypted
    assert pkg.is_wordpackage


def test_missing_file(tmp_path):
    with pytest.raises(P.PackageError):
        P.load(tmp_path / "nope.docx")


def test_empty_file(tmp_path):
    path = tmp_path / "empty.docx"
    path.write_bytes(b"")
    with pytest.raises(P.PackageError):
        P.load(path)


def test_not_a_zip(tmp_path):
    path = tmp_path / "x.docx"
    path.write_bytes(b"not a zip at all")
    with pytest.raises(P.PackageError):
        P.load(path)


def test_directory_is_rejected(tmp_path):
    with pytest.raises(P.PackageError):
        P.load(tmp_path)


def test_content_type_override(tmp_path):
    path = make_docx(tmp_path, paragraph("가"))
    pkg = P.load(path)
    assert pkg.content_types.type_of("word/document.xml") == P.CT_MAIN


def test_content_type_default(tmp_path):
    path = make_docx(tmp_path, paragraph("가"))
    pkg = P.load(path)
    assert pkg.content_types.type_of("word/media/a.jpg") == "image/jpeg"


def test_content_type_unknown(tmp_path):
    path = make_docx(tmp_path, paragraph("가"), parts={"word/weird.zzz": b"x"})
    pkg = P.load(path)
    assert pkg.content_types.type_of("word/weird.zzz") is None


def test_content_types_missing(tmp_path):
    path = tmp_path / "noct.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", DECL + "<w:document/>")
    pkg = P.load(path)
    assert pkg.content_types.present is False
    assert pkg.is_wordpackage is False


def test_content_types_broken(tmp_path):
    path = tmp_path / "brokenct.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types><broken")
        archive.writestr("word/document.xml", DECL + "<x/>")
    pkg = P.load(path)
    assert pkg.content_types.present and pkg.content_types.parsed is False


def test_rels_parsed(tmp_path):
    path = make_docx(tmp_path, paragraph("가"), rels=[
        ("rId9", f"{REL}hyperlink", "https://example.com", "External"),
    ])
    pkg = P.load(path)
    rel = pkg.rels_of("word/document.xml")[0]
    assert rel.kind == "hyperlink" and rel.external and rel.resolved is None


def test_internal_target_resolved(tmp_path):
    path = make_docx(tmp_path, paragraph("가"), parts={"word/media/a.jpg": b"\xff\xd8\xff\xd9"},
                     rels=[("rId5", f"{REL}image", "media/a.jpg", "")])
    pkg = P.load(path)
    rel = pkg.rels_of("word/document.xml")[0]
    assert rel.resolved == "word/media/a.jpg"


def test_root_rels_parsed(tmp_path):
    path = make_docx(tmp_path, paragraph("가"), parts={"docProps/core.xml": core_xml(title="t")})
    pkg = P.load(path)
    kinds = {rel.kind for rel in pkg.rels_of("")}
    assert "officeDocument" in kinds


@pytest.mark.parametrize("target,expected", [
    ("https://a.example/x", "External"),
    ("mailto:me@example.com", "External"),
    ("file:///C:/x.docx", "External"),
    ("media/a.jpg", "Internal"),
    ("../outside.xml", "Internal"),
])
def test_target_mode_inferred(tmp_path, target, expected):
    path = make_docx(tmp_path, paragraph("가"), rels=[("rId1x", f"{REL}hyperlink", target, "")])
    pkg = P.load(path)
    assert pkg.rels_of("word/document.xml")[0].mode == expected


def test_relationship_kind_short_name():
    rel = P.Rel("rId1", f"{REL}image", "media/a.jpg", "Internal", "word/document.xml",
                "word/media/a.jpg")
    assert rel.kind == "image"


def test_package_kind_name():
    rel = P.Rel("rId1", P.PKG_REL + "core-properties", "docProps/core.xml", "Internal", "",
                "docProps/core.xml")
    assert rel.kind == "pkg-core-properties"


def test_external_rels_list(tmp_path):
    path = make_docx(tmp_path, paragraph("가"), rels=[
        ("rId1", f"{REL}hyperlink", "https://example.com", "External"),
        ("rId2", f"{REL}image", "media/a.jpg", ""),
    ])
    pkg = P.load(path)
    assert len(pkg.external_rels()) == 1


def test_duplicate_entries_detected(tmp_path):
    path = tmp_path / "dup.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", f'{DECL}<Types xmlns="{CT_NS}"/>')
        archive.writestr("word/document.xml", DECL + "<x/>")
        archive.writestr("word/document.xml", DECL + "<y/>")
    pkg = P.load(path)
    assert pkg.duplicates == ["word/document.xml"]


def test_zip_comment_read(tmp_path):
    path = tmp_path / "c.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.comment = b"made by tool"
        archive.writestr("[Content_Types].xml", f'{DECL}<Types xmlns="{CT_NS}"/>')
        archive.writestr("word/document.xml", DECL + "<x/>")
    pkg = P.load(path)
    assert pkg.zip_comment == b"made by tool"


def test_zip_comment_missing(tmp_path):
    path = make_docx(tmp_path, paragraph("가"))
    assert P.load(path).zip_comment == b""


def test_encrypted_flag(tmp_path):
    """암호 표시는 ZIP 헤더의 flag 비트다 — 실제 파일에서 그 비트를 세운다."""
    path = make_docx(tmp_path, paragraph("가"))
    raw = bytearray(path.read_bytes())
    local = raw.index(b"PK\x03\x04")
    raw[local + 6] |= 0x1
    central = raw.index(b"PK\x01\x02")
    raw[central + 8] |= 0x1
    path.write_bytes(bytes(raw))
    pkg = P.load(path)
    assert pkg.encrypted is True
    assert any(entry.encrypted for entry in pkg.entries)


def test_entry_encrypted_property():
    entry = P.Entry("a", 1, 1, 0, 0, (2026, 1, 1, 0, 0, 0), True, 0x1)
    assert entry.encrypted and entry.stored


def test_broken_xml_raises(tmp_path):
    path = make_docx(tmp_path, "", parts={"word/broken.xml": "<a><b></a>"})
    pkg = P.load(path)
    with pytest.raises(P.PackageError):
        pkg.xml("word/broken.xml")
    assert "word/broken.xml" in pkg.broken_xml


def test_text_of_part(tmp_path):
    path = make_docx(tmp_path, paragraph("한글"))
    pkg = P.load(path)
    assert "한글" in pkg.text_of("word/document.xml")


def test_missing_part_raises(tmp_path):
    pkg = P.load(make_docx(tmp_path, paragraph("가")))
    with pytest.raises(P.PackageError):
        pkg.xml("word/nope.xml")


def test_parts_and_names(tmp_path):
    path = make_docx(tmp_path, paragraph("가"), parts={"word/media/a.jpg": b"\xff\xd8"})
    pkg = P.load(path)
    assert "word/media/a.jpg" in pkg.parts
    assert pkg.size_of("word/media/a.jpg") == 2


def test_macro_content_type(tmp_path):
    path = make_docx(tmp_path, paragraph("가"), ct_overrides={
        "word/document.xml": P.CT_MACRO})
    pkg = P.load(path)
    assert pkg.is_wordpackage


def test_write_package_roundtrip(tmp_path):
    path = make_docx(tmp_path, paragraph("가"))
    pkg = P.load(path)
    out = P.write_package(pkg, tmp_path / "out.docx", {})
    again = P.load(out)
    assert set(again.names()) == set(pkg.names())


def test_write_package_drops(tmp_path):
    path = make_docx(tmp_path, paragraph("가"), parts={"word/media/a.jpg": b"\xff\xd8"})
    pkg = P.load(path)
    out = P.write_package(pkg, tmp_path / "out2.docx", {}, drop={"word/media/a.jpg"})
    assert "word/media/a.jpg" not in part_names(out)


def test_write_package_replaces(tmp_path):
    path = make_docx(tmp_path, paragraph("가"))
    pkg = P.load(path)
    out = P.write_package(pkg, tmp_path / "out3.docx",
                          {"word/document.xml": DECL.encode() + b"<new/>"})
    assert "<new/>" in read_part(out, "word/document.xml")


def test_serialize_keeps_korean(tmp_path):
    element = P.ET.fromstring("<w:p xmlns:w='%s'><w:r><w:t>한글</w:t></w:r></w:p>" % P.NS["w"])
    assert "한글".encode() in P.serialize(element)


def test_core_and_app_parts_parse(tmp_path):
    path = make_docx(tmp_path, paragraph("가"),
                     parts={"docProps/core.xml": core_xml(creator="홍"),
                            "docProps/app.xml": app_xml(Company="회사")})
    pkg = P.load(path)
    assert "홍" in pkg.text_of("docProps/core.xml")
