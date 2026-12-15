"""고치기 — 기록·메모·속성을 지운 새 파일과, 그 파일을 다시 잰 결과."""

from __future__ import annotations

import zipfile

import pytest
from conftest import BEFORE, make_docx, paragraph, read_part, rule_ids

from docx_guard import bundle, clean as clean_mod
from docx_guard.package import load


@pytest.fixture(scope="module")
def cleaned(tmp_path_factory):
    out = tmp_path_factory.mktemp("clean") / "cleaned.docx"
    return clean_mod.clean(BEFORE, out, title="지원서 — 백엔드 개발")


def test_source_untouched(cleaned):
    assert BEFORE.read_bytes()  # 원본이 남아 있다
    assert cleaned.source == BEFORE


def test_output_written(cleaned):
    assert cleaned.output.exists() and cleaned.output.stat().st_size > 1000


def test_blocks_gone(cleaned):
    assert cleaned.before.counts()["block"] >= 10
    assert cleaned.after.counts()["block"] == 0


def test_score_improved(cleaned):
    assert cleaned.after.score > cleaned.before.score


def test_revisions_removed(cleaned):
    data = cleaned.after.stats["revisions"]
    assert data["total"] == 0 and data["deleted_text"] == []


def test_comments_removed(cleaned):
    assert cleaned.after.stats["comments"]["count"] == 0
    assert "word/comments.xml" not in _names(cleaned.output)


def test_hidden_vanish_removed(cleaned):
    assert cleaned.after.stats["hidden"]["vanish"] == 0


def test_metadata_cleared(cleaned):
    meta = cleaned.after.stats["metadata"]
    assert meta["core"].get("creator", "") == ""
    assert "Company" not in meta["app"]
    assert meta["custom"] == {}
    assert meta["thumbnail"] is False


def test_external_refs_gone(cleaned):
    external = cleaned.after.stats["external"]
    assert external["external"] == 0
    assert not any("Templates" in path for path in external["local_paths"])
    assert external["fields"] == []


def test_ole_gone(cleaned):
    assert cleaned.after.stats["structure"]["ole"] == []
    assert "word/embeddings/oleObject1.bin" not in _names(cleaned.output)


def test_orphan_media_gone(cleaned):
    assert cleaned.after.stats["media"]["orphans"] == []


def test_actions_recorded(cleaned):
    text = " | ".join(cleaned.actions)
    assert "변경 기록 확정" in text and "comments.xml" in text and "core.xml" in text


def test_removed_rules(cleaned):
    removed = set(cleaned.removed_rules)
    for rule in ("rev-present", "cmt-present", "hid-vanish", "meta-company", "ext-dde-field"):
        assert rule in removed


def test_stayed_rules_are_human_decisions(cleaned):
    stayed = set(cleaned.stayed_rules)
    assert "a11y-img-alt" in stayed or "a11y-heading" in stayed
    assert "hid-white-text" in stayed


def test_verify_has_no_blocks(cleaned):
    assert clean_mod.verify(cleaned) == []


def test_strip_white_option(tmp_path):
    out = tmp_path / "white.docx"
    result = clean_mod.clean(BEFORE, out, strip_white=True)
    assert result.after.stats["hidden"]["white"] == 0


def test_text_survives(tmp_path):
    out = tmp_path / "text.docx"
    clean_mod.clean(BEFORE, out)
    from docx_guard import ooxml
    text = ooxml.visible_text(load(out))
    assert "성실하고 꼼꼼한 개발자입니다" in text
    assert "게으르지만" not in text


def test_inserted_text_kept(tmp_path):
    out = tmp_path / "ins.docx"
    clean_mod.clean(BEFORE, out)
    from docx_guard import ooxml
    assert "성실하고" in ooxml.visible_text(load(out))


def test_deleted_text_gone(tmp_path):
    out = tmp_path / "del.docx"
    clean_mod.clean(BEFORE, out)
    raw = read_part(out, "word/document.xml")
    assert "게으르지만" not in raw


def test_no_instr_text_left(tmp_path):
    out = tmp_path / "fields.docx"
    clean_mod.clean(BEFORE, out)
    raw = read_part(out, "word/document.xml")
    assert "INCLUDETEXT" not in raw and "DDEAUTO" not in raw


def test_settings_cleaned(tmp_path):
    out = tmp_path / "settings.docx"
    clean_mod.clean(BEFORE, out)
    raw = read_part(out, "word/settings.xml")
    assert "trackChanges" not in raw and "docVars" not in raw and "attachedTemplate" not in raw


def test_namespaces_survive(tmp_path):
    """`mc:Ignorable` 이 가리키는 접두사가 사라지면 Word 가 파일을 못 연다."""
    out = tmp_path / "ns.docx"
    clean_mod.clean(BEFORE, out)
    raw = read_part(out, "word/document.xml")
    assert 'xmlns:w="' in raw
    if "mc:Ignorable" in raw:
        for prefix in ("w14", "w15"):
            if prefix in raw.split("mc:Ignorable")[1].split('"')[1]:
                assert f"xmlns:{prefix}=" in raw


def test_docx_readable_by_python_docx(tmp_path):
    docx = pytest.importorskip("docx")
    out = tmp_path / "oracle.docx"
    clean_mod.clean(BEFORE, out)
    document = docx.Document(str(out))
    assert len(document.paragraphs) >= 5
    assert document.core_properties.author in ("", None)


def test_clean_clean_document_is_stable(tmp_path):
    """이미 깨끗한 문서를 다시 고쳐도 망가지지 않는다."""
    from conftest import AFTER
    out = tmp_path / "again.docx"
    result = clean_mod.clean(AFTER, out)
    assert result.after.counts()["block"] == 0
    assert result.after.verdict in ("통과", "주의")


def test_clean_package_still_word(tmp_path):
    out = tmp_path / "word.docx"
    clean_mod.clean(BEFORE, out)
    assert load(out).is_wordpackage


def _names(path):
    with zipfile.ZipFile(path) as archive:
        return set(archive.namelist())


def test_orphan_embedding_removed(tmp_path):
    """관계가 끊긴 OLE 저장소도 제출본에는 남기지 않는다."""
    from docx_guard import clean as clean_mod
    path = make_docx(tmp_path, paragraph("가지"), name="ole.docx",
                     parts={"word/embeddings/oleObject9.bin": b"\xd0\xcf" + b"\x00" * 16})
    assert "sec-ole" in rule_ids(bundle.audit_file(path).findings)
    out = tmp_path / "ole-out.docx"
    result = clean_mod.clean(path, out)
    assert "sec-ole" not in rule_ids(result.after.findings)
