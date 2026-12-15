"""메모 — 작성자·해결 상태·고아·개인정보."""

from __future__ import annotations

import pytest
from conftest import make_docx, paragraph, rule_ids

from docx_guard import comments
from docx_guard.package import load

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
W15 = "http://schemas.microsoft.com/office/word/2012/wordml"


def comments_part(rows: list[tuple[str, str, str, str, str, str]]) -> str:
    body = "".join(
        f'<w:comment w:id="{cid}" w:author="{author}" w:initials="{initials}" '
        f'w:date="{date}"><w:p w14:paraId="{para}"><w:r><w:t>{text}</w:t></w:r></w:p></w:comment>'
        for cid, author, initials, date, text, para in rows
    )
    return f'<?xml version="1.0"?><w:comments xmlns:w="{W}" xmlns:w14="{W14}">{body}</w:comments>'


def extended_part(rows: list[tuple[str, str]]) -> str:
    body = "".join(f'<w15:commentEx w15:paraId="{para}" w15:done="{done}"/>' for para, done in rows)
    return f'<?xml version="1.0"?><w15:commentsEx xmlns:w15="{W15}">{body}</w15:commentsEx>'


def anchored(comment_id: str = "0") -> str:
    return (f'<w:p><w:commentRangeStart w:id="{comment_id}"/><w:r><w:t>본문</w:t></w:r>'
            f'<w:commentRangeEnd w:id="{comment_id}"/>'
            f'<w:r><w:commentReference w:id="{comment_id}"/></w:r></w:p>')


def test_no_comments(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("메모 없음")))
    scan = comments.scan(pkg)
    assert scan.comments == [] and not scan.has_extended


def test_comment_parsed(tmp_path):
    pkg = load(make_docx(tmp_path, anchored(), parts={
        "word/comments.xml": comments_part([
            ("0", "김병권", "KBG", "2026-12-14T10:00:00Z", "이 문장 빼기", "1A2B3C4D")])}))
    scan = comments.scan(pkg)
    assert len(scan.comments) == 1
    item = scan.comments[0]
    assert item.author == "김병권" and item.initials == "KBG" and "빼기" in item.text


def test_comment_multi_paragraph_text(tmp_path):
    part = (f'<?xml version="1.0"?><w:comments xmlns:w="{W}"><w:comment w:id="0" w:author="a">'
            "<w:p><w:r><w:t>첫째</w:t></w:r></w:p><w:p><w:r><w:t>둘째</w:t></w:r></w:p>"
            "</w:comment></w:comments>")
    pkg = load(make_docx(tmp_path, anchored(), parts={"word/comments.xml": part}))
    assert "첫째 둘째" == comments.scan(pkg).comments[0].text


def test_orphan_detected(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("본문만"), parts={
        "word/comments.xml": comments_part([
            ("0", "a", "A", "2026-12-14T10:00:00Z", "고아 메모", "1A2B3C4D")])}))
    scan = comments.scan(pkg)
    assert len(scan.orphans) == 1


def test_anchored_not_orphan(tmp_path):
    pkg = load(make_docx(tmp_path, anchored(), parts={
        "word/comments.xml": comments_part([
            ("0", "a", "A", "2026-12-14T10:00:00Z", "붙은 메모", "1A2B3C4D")])}))
    assert comments.scan(pkg).orphans == []


def test_reference_only_counts_as_anchored(tmp_path):
    body = ('<w:p><w:r><w:commentReference w:id="7"/></w:r></w:p>')
    pkg = load(make_docx(tmp_path, body, parts={
        "word/comments.xml": comments_part([
            ("7", "a", "A", "", "x", "AAA")])}))
    assert comments.scan(pkg).orphans == []


def test_unresolved_detected(tmp_path):
    pkg = load(make_docx(tmp_path, anchored(), parts={
        "word/comments.xml": comments_part([
            ("0", "a", "A", "2026-12-14T10:00:00Z", "열린 메모", "1A2B3C4D")]),
        "word/commentsExtended.xml": extended_part([("1A2B3C4D", "0")])}))
    scan = comments.scan(pkg)
    assert len(scan.unresolved) == 1 and scan.has_extended


def test_resolved_not_unresolved(tmp_path):
    pkg = load(make_docx(tmp_path, anchored(), parts={
        "word/comments.xml": comments_part([
            ("0", "a", "A", "2026-12-14T10:00:00Z", "닫힌 메모", "1A2B3C4D")]),
        "word/commentsExtended.xml": extended_part([("1A2B3C4D", "1")])}))
    assert comments.scan(pkg).unresolved == []


def test_without_extended_state_is_none(tmp_path):
    pkg = load(make_docx(tmp_path, anchored(), parts={
        "word/comments.xml": comments_part([
            ("0", "a", "A", "2026-12-14T10:00:00Z", "상태 모름", "1A2B3C4D")])}))
    assert comments.scan(pkg).comments[0].done is None


def test_pii_inside_comment(tmp_path):
    pkg = load(make_docx(tmp_path, anchored(), parts={
        "word/comments.xml": comments_part([
            ("0", "a", "A", "2026-12-14T10:00:00Z", "연락은 010-3156-8044", "1A2B3C4D")])}))
    found, _ = comments.report(pkg)
    assert "cmt-sensitive" in rule_ids(found)


def test_clean_comment_report(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가")))
    found, scan = comments.report(pkg)
    assert found == [] and scan.comments == []


def test_report_lists_authors(tmp_path):
    pkg = load(make_docx(tmp_path, anchored(), parts={
        "word/comments.xml": comments_part([
            ("0", "김병권", "KBG", "", "a", "1"),
            ("1", "박서준", "PSJ", "", "b", "2")])}))
    found, _ = comments.report(pkg)
    author = [f for f in found if f.rule == "cmt-author"][0]
    assert "김병권" in author.evidence and "박서준" in author.evidence


def test_initial_rule(tmp_path):
    pkg = load(make_docx(tmp_path, anchored(), parts={
        "word/comments.xml": comments_part([("0", "a", "KBG", "", "x", "1")])}))
    assert "cmt-initials" in rule_ids(comments.report(pkg)[0])


def test_long_comment(tmp_path):
    text = "아" * 520
    pkg = load(make_docx(tmp_path, anchored(), parts={
        "word/comments.xml": comments_part([("0", "a", "A", "", text, "1")])}))
    assert "cmt-long" in rule_ids(comments.report(pkg)[0])


def test_missing_date(tmp_path):
    pkg = load(make_docx(tmp_path, anchored(), parts={
        "word/comments.xml": comments_part([("0", "a", "A", "", "x", "1")])}))
    assert "cmt-date-missing" in rule_ids(comments.report(pkg)[0])


def test_no_extended_rule(tmp_path):
    pkg = load(make_docx(tmp_path, anchored(), parts={
        "word/comments.xml": comments_part([("0", "a", "A", "", "x", "1")])}))
    assert "cmt-no-extended" in rule_ids(comments.report(pkg)[0])


def test_orphan_rule(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("본문"), parts={
        "word/comments.xml": comments_part([("0", "a", "A", "", "고아", "1")])}))
    assert "cmt-orphan" in rule_ids(comments.report(pkg)[0])


def test_broken_comments_part(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("가"), parts={"word/comments.xml": "<w:comments"}))
    scan = comments.scan(pkg)
    assert scan.comments == []


def test_header_reference_counts(tmp_path):
    header = (f'<?xml version="1.0"?><w:hdr xmlns:w="{W}">'
              '<w:p><w:r><w:commentReference w:id="0"/></w:r></w:p></w:hdr>')
    pkg = load(make_docx(tmp_path, paragraph("본문"), parts={
        "word/header1.xml": header,
        "word/comments.xml": comments_part([("0", "a", "A", "", "머리글 메모", "1")])}))
    assert comments.scan(pkg).orphans == []


def test_comment_dates_parsed(tmp_path):
    pkg = load(make_docx(tmp_path, anchored(), parts={
        "word/comments.xml": comments_part([("0", "a", "A", "2026-12-14T10:00:00Z", "x", "1")])}))
    assert len(comments.dates(comments.scan(pkg))) == 1


def test_comment_dates_bad_value_skipped(tmp_path):
    pkg = load(make_docx(tmp_path, anchored(), parts={
        "word/comments.xml": comments_part([("0", "a", "A", "어제", "x", "1")])}))
    assert comments.dates(comments.scan(pkg)) == []


def test_example_before_has_comments(before_package):
    scan = comments.scan(before_package)
    assert len(scan.comments) == 2
    assert {item.author for item in scan.comments} == {"김병권", "박서준"}
