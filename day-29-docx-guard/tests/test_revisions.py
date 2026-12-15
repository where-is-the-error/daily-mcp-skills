"""변경 내용 추적 — 기록·작성자·지운 글자·설정 스위치."""

from __future__ import annotations

import pytest
from conftest import core_xml, make_docx, paragraph, rule_ids, run

from docx_guard import revisions
from docx_guard.package import load

SETTINGS = "word/settings.xml"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def settings(inner: str) -> str:
    return f'<?xml version="1.0"?><w:settings xmlns:w="{W}">{inner}</w:settings>'


def ins(text: str, *, author: str = "김병권", date: str = "2026-12-14T10:00:00Z",
        rid: str = "1") -> str:
    return (f'<w:ins w:id="{rid}" w:author="{author}" w:date="{date}">'
            f"<w:r><w:t>{text}</w:t></w:r></w:ins>")


def dele(text: str, *, author: str = "김병권", date: str = "2026-12-14T10:01:00Z",
         rid: str = "2") -> str:
    return (f'<w:del w:id="{rid}" w:author="{author}" w:date="{date}">'
            f"<w:r><w:delText>{text}</w:delText></w:r></w:del>")


def test_no_revisions(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("깨끗한 문서")))
    scan = revisions.scan(pkg)
    assert scan.total == 0 and scan.authors == {}


def test_insert_counted(tmp_path):
    pkg = load(make_docx(tmp_path, f"<w:p>{ins('넣음')}</w:p>"))
    scan = revisions.scan(pkg)
    assert scan.inserted == 1 and scan.inserted_text == ["넣음"]


def test_delete_collects_text(tmp_path):
    pkg = load(make_docx(tmp_path, f"<w:p>{dele('지운 문장')}</w:p>"))
    scan = revisions.scan(pkg)
    assert scan.deleted == 1 and scan.deleted_text == ["지운 문장"]


def test_authors_counted(tmp_path):
    body = f"<w:p>{ins('a', author='김병권')}{dele('b', author='박서준')}</w:p>"
    pkg = load(make_docx(tmp_path, body))
    assert revisions.scan(pkg).authors == {"김병권": 1, "박서준": 1}


def test_author_blank_ignored(tmp_path):
    pkg = load(make_docx(tmp_path, f"<w:p>{ins('a', author='')}</w:p>"))
    assert revisions.scan(pkg).authors == {}


def test_format_change_counted(tmp_path):
    body = ('<w:p><w:r><w:rPr><w:rPrChange w:id="9" w:author="a" w:date="2026-12-14T10:00:00Z">'
            "<w:rPr><w:b/></w:rPr></w:rPrChange></w:rPr><w:t>x</w:t></w:r></w:p>")
    pkg = load(make_docx(tmp_path, body))
    assert revisions.scan(pkg).format_changes == 1


def test_move_counted(tmp_path):
    body = ('<w:p><w:moveFrom w:id="3" w:author="a" w:date="2026-12-14T10:00:00Z">'
            "<w:r><w:t>a</w:t></w:r></w:moveFrom>"
            '<w:moveTo w:id="4" w:author="a" w:date="2026-12-14T10:00:00Z">'
            "<w:r><w:t>b</w:t></w:r></w:moveTo></w:p>")
    pkg = load(make_docx(tmp_path, body))
    scan = revisions.scan(pkg)
    assert scan.moves == 2 and scan.total == 2


def test_revision_in_table_counted(tmp_path):
    body = ("<w:tbl><w:tr><w:tc><w:p>" + ins("표 안") + "</w:p></w:tc></w:tr></w:tbl>")
    pkg = load(make_docx(tmp_path, body))
    assert revisions.scan(pkg).in_table >= 1


def test_per_part_recorded(tmp_path):
    header = ('<?xml version="1.0"?><w:hdr xmlns:w="%s"><w:p>%s</w:p></w:hdr>'
              % (W, ins("머리글 수정")))
    pkg = load(make_docx(tmp_path, f"<w:p>{ins('본문 수정', rid='5')}</w:p>",
                         parts={"word/header1.xml": header}))
    scan = revisions.scan(pkg)
    assert set(scan.per_part) == {"word/document.xml", "word/header1.xml"}


def test_dates_collected(tmp_path):
    body = f"<w:p>{ins('a', date='2026-12-14T10:00:00Z')}{dele('b', date='2026-12-14T11:00:00Z')}</w:p>"
    pkg = load(make_docx(tmp_path, body))
    assert len(revisions.scan(pkg).dates) == 2


def test_bad_date_ignored(tmp_path):
    pkg = load(make_docx(tmp_path, f"<w:p>{ins('a', date='어제')}</w:p>"))
    assert revisions.scan(pkg).dates == []


def test_report_blocks_on_revision(tmp_path):
    pkg = load(make_docx(tmp_path, f"<w:p>{dele('지운 것')}</w:p>"))
    found, scan = revisions.report(pkg)
    assert "rev-present" in rule_ids(found) and "rev-deleted-text" in rule_ids(found)


def test_report_clean_document(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("깨끗함")))
    found, _ = revisions.report(pkg)
    assert rule_ids(found) == set()


def test_report_author_evidence(tmp_path):
    pkg = load(make_docx(tmp_path, f"<w:p>{ins('a', author='박서준')}</w:p>"))
    found, _ = revisions.report(pkg)
    author = [f for f in found if f.rule == "rev-author"][0]
    assert "박서준" in author.evidence


def test_report_high_count_threshold(tmp_path):
    body = "<w:p>" + "".join(ins(f"t{index}", rid=str(index)) for index in range(101)) + "</w:p>"
    pkg = load(make_docx(tmp_path, body))
    found, _ = revisions.report(pkg)
    assert "rev-count-high" in rule_ids(found)


@pytest.mark.parametrize("value,on", [("true", True), ("0", False), ("false", False), ("", True)])
def test_track_changes_switch(tmp_path, value, on):
    inner = f'<w:trackChanges w:val="{value}"/>' if value else "<w:trackChanges/>"
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={SETTINGS: settings(inner)}))
    assert revisions.settings_state(pkg)["track_changes"] is on


def test_markup_hidden_switch(tmp_path):
    inner = '<w:revisionView w:markup="false"/>'
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={SETTINGS: settings(inner)}))
    assert revisions.settings_state(pkg)["markup_hidden"] is True


def test_markup_visible_switch(tmp_path):
    inner = '<w:revisionView w:markup="true"/>'
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={SETTINGS: settings(inner)}))
    assert revisions.settings_state(pkg)["markup_hidden"] is False


def test_settings_absent(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가")))
    state = revisions.settings_state(pkg)
    assert state == {"track_changes": False, "markup_hidden": False, "present": False}


def test_settings_broken(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={SETTINGS: "<w:settings"}))
    state = revisions.settings_state(pkg)
    assert state["present"] is True and state["track_changes"] is False


def test_markup_off_is_block(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"),
                         parts={SETTINGS: settings('<w:revisionView w:markup="false"/>')}))
    found, _ = revisions.report(pkg)
    assert "rev-view-markup-off" in rule_ids(found)


def test_comment_markup(tmp_path):
    comments = (f'<?xml version="1.0"?><w:comments xmlns:w="{W}">'
                '<w:comment w:id="0" w:author="a"><w:p>' + ins("메모 안 기록") +
                "</w:p></w:comment></w:comments>")
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={"word/comments.xml": comments}))
    assert revisions.scan(pkg).comment_markup == 1


def test_future_date_reported(tmp_path):
    pkg = load(make_docx(tmp_path, f"<w:p>{ins('a', date='2099-01-01T00:00:00Z')}</w:p>"))
    found, _ = revisions.report(pkg)
    assert "rev-date-future" in rule_ids(found)


def test_as_dict_shape(tmp_path):
    pkg = load(make_docx(tmp_path, f"<w:p>{ins('a')}{dele('b')}</w:p>"))
    data = revisions.scan(pkg).as_dict()
    for key in ("inserted", "deleted", "format_changes", "moves", "total", "authors",
                "deleted_text", "inserted_text", "first", "last"):
        assert key in data


def test_sample_truncates_long_text(tmp_path):
    long_text = "아주 긴 지운 문장 " * 10
    pkg = load(make_docx(tmp_path, f"<w:p>{dele(long_text)}</w:p>"))
    found, _ = revisions.report(pkg)
    evidence = [f for f in found if f.rule == "rev-deleted-text"][0].evidence
    assert len(evidence) <= 50


def test_core_author_is_not_revision_author(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"),
                         parts={"docProps/core.xml": core_xml(creator="김병권")}))
    assert revisions.scan(pkg).authors == {}
