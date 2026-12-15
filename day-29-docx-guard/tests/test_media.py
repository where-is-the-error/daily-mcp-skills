"""사진·첨부 — 고아·촬영 정보·크기·이름."""

from __future__ import annotations

import pytest
from conftest import make_docx, paragraph, rule_ids

from docx_guard import media
from docx_guard.package import load

RL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 40 + b"\xff\xd9"
EXIF_JPEG = b"\xff\xd8\xff\xe1\x00\x10Exif\x00\x00MM\x00*\x00\x00\x00\x08\x00\x00\xff\xd9"


def with_image(name: str = "word/media/photo1.jpg", payload: bytes = JPEG,
               referenced: bool = True):
    parts = {name: payload}
    rels = [("rId1", f"{RL}image", "media/" + name.rsplit("/", 1)[-1], "")] if referenced else []
    return parts, rels


def test_no_media(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가")))
    assert media.scan(pkg).files == {}


def test_referenced_image(tmp_path):
    parts, rels = with_image()
    pkg = load(make_docx(tmp_path, paragraph("가"), parts=parts, rels=rels))
    scan = media.scan(pkg)
    assert list(scan.files) == ["word/media/photo1.jpg"]
    assert scan.orphans == []


def test_orphan_image(tmp_path):
    parts, rels = with_image(referenced=False)
    pkg = load(make_docx(tmp_path, paragraph("가"), parts=parts, rels=rels))
    scan = media.scan(pkg)
    assert scan.orphans == ["word/media/photo1.jpg"]
    found, _ = media.report(pkg)
    assert "media-orphan" in rule_ids(found)


def test_orphan_bytes_counted(tmp_path):
    parts, rels = with_image(referenced=False)
    pkg = load(make_docx(tmp_path, paragraph("가"), parts=parts, rels=rels))
    assert media.scan(pkg).orphan_bytes == len(JPEG)


def test_exif_detected(tmp_path):
    parts, rels = with_image(payload=EXIF_JPEG)
    pkg = load(make_docx(tmp_path, paragraph("가"), parts=parts, rels=rels))
    scan = media.scan(pkg)
    assert "Exif" in scan.exif["word/media/photo1.jpg"]
    assert "media-exif" in rule_ids(media.report(pkg)[0])


def test_plain_jpeg_no_exif(tmp_path):
    parts, rels = with_image()
    pkg = load(make_docx(tmp_path, paragraph("가"), parts=parts, rels=rels))
    assert media.scan(pkg).exif == {}


def test_png_exif_chunk(tmp_path):
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8 + b"eXIf" + b"\x00" * 8
    parts, rels = with_image(name="word/media/a.png", payload=png)
    pkg = load(make_docx(tmp_path, paragraph("가"), parts=parts, rels=rels))
    assert "eXIf" in media.scan(pkg).exif["word/media/a.png"]


def test_huge_image(tmp_path):
    parts, rels = with_image(payload=b"\xff\xd8" + b"\x00" * (6 * 1024 * 1024) + b"\xff\xd9")
    pkg = load(make_docx(tmp_path, paragraph("가"), parts=parts, rels=rels))
    assert "media-huge" in rule_ids(media.report(pkg)[0])


def test_emf_wmf(tmp_path):
    parts, rels = with_image(name="word/media/a.emf", payload=b"\x01\x00\x00\x00")
    pkg = load(make_docx(tmp_path, paragraph("가"), parts=parts, rels=rels))
    assert "media-emf" in rule_ids(media.report(pkg)[0])


@pytest.mark.parametrize("filename,flagged", [
    ("김병권_증명사진.jpg", True),
    ("photo1.jpg", False),
    ("image.png", False),
])
def test_personal_name(tmp_path, filename, flagged):
    parts, rels = with_image(name=f"word/media/{filename}")
    pkg = load(make_docx(tmp_path, paragraph("가"), parts=parts, rels=rels))
    found, _ = media.report(pkg)
    assert ("media-name-personal" in rule_ids(found)) is flagged


def test_phone_in_media_name(tmp_path):
    parts, rels = with_image(name="word/media/010-3156-8044.jpg")
    pkg = load(make_docx(tmp_path, paragraph("가"), parts=parts, rels=rels))
    assert "media-name-personal" in rule_ids(media.report(pkg)[0])


def test_clean_media(tmp_path):
    parts, rels = with_image()
    pkg = load(make_docx(tmp_path, paragraph("가"), parts=parts, rels=rels))
    found, _ = media.report(pkg)
    assert found == []


def test_as_dict(tmp_path):
    data = media.scan(load(make_docx(tmp_path, paragraph("가")))).as_dict()
    for key in ("files", "bytes", "referenced", "orphans", "orphan_bytes", "exif", "huge",
                "vectors", "personal"):
        assert key in data


def test_before_example_has_orphan(before_audit):
    data = before_audit.stats["media"]
    assert len(data["orphans"]) == 1
    assert "김병권" in data["orphans"][0]
