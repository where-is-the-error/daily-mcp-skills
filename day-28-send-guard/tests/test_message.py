"""메일 한 통 — 헤더, MIME, 링크, 첨부, 대량 발송."""

from __future__ import annotations

from email.message import EmailMessage

import pytest

from conftest import make_message, rules_in
from send_guard import message as M


def body(text: str = "안녕하세요. 주문하신 상품이 오늘 출고되었습니다. 감사합니다.") -> str:
    return text


def test_clean_message_has_no_findings():
    report = M.audit(make_message(body("안녕하세요. 주문하신 상품이 오늘 출고되었습니다. "
                                       "배송 조회는 https://shop.example/track 에서 하실 수 있습니다. "
                                       "문의는 이 메일로 답장해 주세요.")))
    assert report.findings == []


def test_from_missing_and_multiple():
    missing = M.audit(make_message("본문", {"From": None}))
    assert "msg-from-missing" in rules_in(missing)
    multiple = M.audit(make_message("본문", {"From": "a@shop.example, b@shop.example"}))
    assert "msg-from-multiple" in rules_in(multiple)


def test_date_checks():
    missing = M.audit(make_message("본문", {"Date": None}))
    assert "msg-date-missing" in rules_in(missing)
    future = M.audit(make_message("본문", {"Date": "Mon, 14 Dec 2099 10:00:00 +0900"}))
    assert "msg-date-future" in rules_in(future)


def test_message_id_checks():
    missing = M.audit(make_message("본문", {"Message-ID": None}))
    assert "msg-message-id-missing" in rules_in(missing)
    other = M.audit(make_message("본문", {"Message-ID": "<1@other.example>"}))
    assert "msg-message-id-mismatch" in rules_in(other)


def test_subject_checks():
    missing = M.audit(make_message("본문", {"Subject": ""}))
    assert "msg-subject-missing" in rules_in(missing)
    long = M.audit(make_message("본문", {"Subject": "가" * 90}))
    assert "msg-subject-long" in rules_in(long)
    shout = M.audit(make_message("본문", {"Subject": "지금 바로 확인하세요!!!"}))
    assert "msg-subject-shout" in rules_in(shout)


def test_html_only():
    report = M.audit(make_message(
        "<html><body><p>안녕하세요.</p></body></html>",
        {"Content-Type": "text/html; charset=utf-8"}))
    assert "msg-no-plain-text" in rules_in(report)


def test_image_only():
    html = ("<html><body><img src='https://shop.example/a.png' width='600'>"
            "<p>감사합니다</p></body></html>")
    report = M.audit(make_message(html, {"Content-Type": "text/html; charset=utf-8"}))
    assert "msg-image-only" in rules_in(report)


def test_link_mismatch():
    html = "<p><a href='https://evil.example/login'>shop.example</a></p>"
    report = M.audit(make_message(html, {"Content-Type": "text/html; charset=utf-8"}))
    assert "msg-link-mismatch" in rules_in(report)


def test_tracking_redirect_not_flagged():
    html = ("<p><a href='https://click.mailer.example/ls/click?u=https%3A%2F%2Fshop.example%2Fx'>"
            "shop.example</a></p>")
    report = M.audit(make_message(html, {"Content-Type": "text/html; charset=utf-8"}))
    assert "msg-link-mismatch" not in rules_in(report)


def test_punycode_and_http_and_pixel():
    html = ("<p><a href='http://xn--shop-3ye.example/x'>shop</a>"
            "<img src='https://shop.example/p.gif' width='1' height='1'></p>")
    report = M.audit(make_message(html, {"Content-Type": "text/html; charset=utf-8"}))
    found = rules_in(report)
    assert "msg-punycode-link" in found
    assert "msg-insecure-link" in found
    assert "msg-tracking-pixel" in found


def test_bulk_requires_unsubscribe():
    report = M.audit(make_message("본문", {"List-Id": "<news.shop.example>"}))
    assert "msg-list-unsubscribe-missing" in rules_in(report)
    one_click = M.audit(make_message("본문", {
        "List-Id": "<news.shop.example>",
        "List-Unsubscribe": "<https://shop.example/unsub>, <mailto:u@shop.example>",
        "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
    }))
    assert "msg-list-unsubscribe-missing" not in rules_in(one_click)
    assert "msg-list-unsubscribe-no-oneclick" not in rules_in(one_click)
    mailto_only = M.audit(make_message("본문", {
        "List-Id": "<news.shop.example>",
        "List-Unsubscribe": "<mailto:u@shop.example>",
    }))
    assert "msg-list-unsubscribe-no-oneclick" in rules_in(mailto_only)


def test_bulk_flag_override():
    report = M.audit(make_message("본문"), bulk=True)
    assert "msg-list-unsubscribe-missing" in rules_in(report)


def _attachment_message(filename: str) -> M.ParsedMessage:
    msg = EmailMessage()
    msg["From"] = "Shop <hello@shop.example>"
    msg["To"] = "Kim <kim@example.com>"
    msg["Subject"] = "첨부"
    msg["Date"] = "Mon, 14 Dec 2026 10:00:00 +0900"
    msg["Message-ID"] = "<2@shop.example>"
    msg["Return-Path"] = "<bounce@shop.example>"
    msg.set_content("첨부를 확인해 주세요.")
    msg.add_attachment(b"MZ", maintype="application", subtype="octet-stream",
                       filename=filename)
    return M.loads(msg.as_bytes())


@pytest.mark.parametrize("filename,rule", [
    ("invoice.exe", "msg-attachment-executable"),
    ("invoice.pdf.exe", "msg-attachment-executable"),
    ("invoice.pdf.scr", "msg-attachment-executable"),
])
def test_executable_attachment(filename, rule):
    assert rule in rules_in(M.audit(_attachment_message(filename)))


def test_double_extension_and_rtl():
    assert "msg-attachment-double-ext" in rules_in(M.audit(_attachment_message("a.pdf.js")))
    assert "msg-attachment-rtl" in rules_in(M.audit(_attachment_message("invoice\u202efdp.exe")))


def test_charset_missing():
    report = M.audit(make_message("본문", {"Content-Type": "text/plain"}))
    assert "msg-charset-missing" in rules_in(report)


def test_return_path_missing():
    report = M.audit(make_message("본문", {"Return-Path": None}))
    assert "msg-return-path-missing" in rules_in(report)


def test_reply_to_mismatch():
    report = M.audit(make_message("본문", {"Reply-To": "help@other.example"}))
    assert "msg-reply-to-mismatch" in rules_in(report)


def test_facts_and_summary():
    report = M.audit(make_message("본문"))
    assert report.facts["from_domain"] == "shop.example"
    assert report.facts["bulk"] is False
    assert "바이트" in M.summary(report)


def test_load_file(before_bundle):
    parsed = M.load(before_bundle.messages[0])
    assert parsed.size > 0 and parsed.text() is not None
