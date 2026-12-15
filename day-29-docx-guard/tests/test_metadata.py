"""문서 속성 — core·app·custom·rsid·docVars·미리보기."""

from __future__ import annotations

import pytest
from conftest import app_xml, core_xml, make_docx, paragraph, rule_ids

from docx_guard import metadata
from docx_guard.package import load

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
CUSTOM = "docProps/custom.xml"


def custom_xml(props: dict[str, str]) -> str:
    rows = "".join(
        f'<property fmtid="{{D5CDD505}}" pid="{index}" name="{name}"><vt:lpwstr>{value}'
        "</vt:lpwstr></property>"
        for index, (name, value) in enumerate(props.items(), start=2)
    )
    return ('<?xml version="1.0"?><Properties xmlns="http://schemas.openxmlformats.org/'
            'officeDocument/2006/custom-properties" xmlns:vt="http://schemas.openxmlformats.org/'
            f'officeDocument/2006/docPropsVTypes">{rows}</Properties>')


def settings(inner: str) -> str:
    return f'<?xml version="1.0"?><w:settings xmlns:w="{W}">{inner}</w:settings>'


def test_empty_metadata(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가")))
    meta = metadata.scan(pkg)
    assert meta.core == {} and meta.app == {} and meta.thumbnail is False


def test_core_fields_read(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={
        "docProps/core.xml": core_xml(title="지원서", creator="김병권", revision="7")}))
    meta = metadata.scan(pkg)
    assert meta.core["creator"] == "김병권" and meta.core["revision"] == "7"


def test_creator_rule(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={
        "docProps/core.xml": core_xml(creator="김병권")}))
    found, _ = metadata.report(pkg)
    assert "meta-creator" in rule_ids(found)


def test_lastby_rule(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={
        "docProps/core.xml": core_xml(lastModifiedBy="박서준")}))
    found, _ = metadata.report(pkg)
    assert "meta-lastby" in rule_ids(found)
    assert "박서준" in [f for f in found if f.rule == "meta-lastby"][0].evidence


def test_lastby_falls_back_to_creator(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={
        "docProps/core.xml": core_xml(creator="김병권")}))
    found, _ = metadata.report(pkg)
    assert "meta-lastby" in rule_ids(found)


@pytest.mark.parametrize("title,flagged", [("Document1", True), ("", True), ("무제", True),
                                           ("지원서 — 백엔드", False)])
def test_title_default(tmp_path, title, flagged):
    fields = {"title": title} if title else {}
    pkg = load(make_docx(tmp_path, paragraph("가"),
                         parts={"docProps/core.xml": core_xml(**fields)}))
    found, _ = metadata.report(pkg)
    assert ("meta-title-default" in rule_ids(found)) is flagged


@pytest.mark.parametrize("revision,flagged", [("1", False), ("2", True), ("12", True), ("", False)])
def test_revision_threshold(tmp_path, revision, flagged):
    fields = {"revision": revision} if revision else {}
    pkg = load(make_docx(tmp_path, paragraph("가"),
                         parts={"docProps/core.xml": core_xml(**fields)}))
    found, _ = metadata.report(pkg)
    assert ("meta-revision" in rule_ids(found)) is flagged


def test_company_and_manager(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={
        "docProps/app.xml": app_xml(Company="한빛소프트", Manager="박서준")}))
    found, _ = metadata.report(pkg)
    assert "meta-company" in rule_ids(found) and "meta-manager" in rule_ids(found)


def test_template_path(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={
        "docProps/app.xml": app_xml(Template="C:\\Users\\kbg\\Templates\\이력서.dotx")}))
    found, _ = metadata.report(pkg)
    assert "meta-app-template" in rule_ids(found)


def test_total_time(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={
        "docProps/app.xml": app_xml(TotalTime="145")}))
    found, _ = metadata.report(pkg)
    assert "meta-total-time" in rule_ids(found)


def test_total_time_zero(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={
        "docProps/app.xml": app_xml(TotalTime="0")}))
    found, _ = metadata.report(pkg)
    assert "meta-total-time" not in rule_ids(found)


def test_custom_properties(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={
        CUSTOM: custom_xml({"고객코드": "A-1029", "내부담당": "박서준"})}))
    meta = metadata.scan(pkg)
    assert meta.custom == {"고객코드": "A-1029", "내부담당": "박서준"}
    found, _ = metadata.report(pkg)
    assert "meta-custom" in rule_ids(found)


def test_rsid_counted(tmp_path):
    body = '<w:p w:rsidR="00A1" w:rsidRDefault="00B2"><w:r><w:t>x</w:t></w:r></w:p>'
    pkg = load(make_docx(tmp_path, body))
    assert set(metadata.rsids(pkg)) == {"00A1", "00B2"}


def test_rsid_rule_threshold(tmp_path):
    attrs = " ".join(f'w:rsidR{index}="00{index:04d}"' for index in range(7))
    body = f"<w:p {attrs}><w:r><w:t>x</w:t></w:r></w:p>"
    pkg = load(make_docx(tmp_path, body))
    found, _ = metadata.report(pkg)
    assert "meta-rsid" in rule_ids(found)


def test_rsid_few_not_flagged(tmp_path):
    body = '<w:p w:rsidR="00A1"><w:r><w:t>x</w:t></w:r></w:p>'
    pkg = load(make_docx(tmp_path, body))
    assert "meta-rsid" not in rule_ids(metadata.report(pkg)[0])


def test_doc_vars(tmp_path):
    inner = '<w:docVars><w:docVar w:name="고객사" w:val="한빛소프트"/></w:docVars>'
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={"word/settings.xml": settings(inner)}))
    assert metadata.doc_vars(pkg) == {"고객사": "한빛소프트"}
    assert "meta-docvars" in rule_ids(metadata.report(pkg)[0])


def test_thumbnail(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"),
                         parts={"docProps/thumbnail.jpeg": b"\xff\xd8\xff\xd9"}))
    assert metadata.scan(pkg).thumbnail is True
    assert "meta-thumbnail" in rule_ids(metadata.report(pkg)[0])


def test_keywords(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={
        "docProps/core.xml": core_xml(keywords="내부검토")}))
    assert "meta-keywords" in rule_ids(metadata.report(pkg)[0])


def test_modified_future(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={
        "docProps/core.xml": core_xml(modified="2099-01-01T00:00:00Z")}))
    assert "meta-modified-future" in rule_ids(metadata.report(pkg)[0])


def test_modified_past_ok(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={
        "docProps/core.xml": core_xml(modified="2020-01-01T00:00:00Z")}))
    assert "meta-modified-future" not in rule_ids(metadata.report(pkg)[0])


def test_broken_core_ignored(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={"docProps/core.xml": "<cp:core"}))
    assert metadata.scan(pkg).core == {}


def test_clean_metadata_has_no_findings(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={
        "docProps/core.xml": core_xml(title="지원서", revision="1"),
        "docProps/app.xml": app_xml(DocSecurity="0", Company="")}))
    found, _ = metadata.report(pkg)
    assert found == []


def test_before_example_metadata(before_audit):
    stats = before_audit.stats["metadata"]
    assert stats["core"]["creator"] == "김병권"
    assert stats["app"]["Company"] == "한빛소프트"
    assert stats["custom"]["고객코드"] == "A-1029"
