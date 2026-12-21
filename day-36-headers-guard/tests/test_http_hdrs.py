"""헤더 형식 — 원시 텍스트·JSON·중복·이어짐·리다이렉트 블록."""

from __future__ import annotations

import json

import pytest

from headers_guard.http_hdrs import (Header, HeaderSet, canonical_name, parse_headers_json,
                                     parse_headers_text)


def test_raw_basic_and_case_insensitive():
    hs = parse_headers_text("HTTP/1.1 200 OK\nContent-Type: text/html\nX-Test: one\nx-test: two\n")
    assert hs.status_line == "HTTP/1.1 200 OK"
    assert hs.source_format == "raw"
    assert hs.get_all("X-TEST") == ["one", "two"]
    assert hs.first("content-type") == "text/html"
    assert hs.joined("x-test") == "one, two"
    assert hs.count("X-Test") == 2
    assert hs.has("CONTENT-TYPE") and not hs.has("nope")
    assert hs.names() == ["content-type", "x-test"]


def test_raw_crlf_and_bom_and_blank_lines():
    text = "\ufeffHTTP/1.1 204 No Content\r\nX-A: 1\r\n\r\n"
    hs = parse_headers_text(text)
    assert hs.notes["bom"] is True
    assert hs.first("x-a") == "1"
    assert hs.blocks == 1
    assert hs.source_format == "raw"


def test_raw_body_after_blank_line_is_skipped():
    text = "HTTP/1.1 200 OK\nX-A: 1\n\n<html><body>: not a header</body></html>\n"
    hs = parse_headers_text(text)
    assert hs.get_all("x-a") == ["1"]
    assert hs.notes["body_skipped"] is True
    assert hs.notes["malformed"] == 0
    assert hs.has("content-type") is False


def test_raw_obs_fold_joins_continuation():
    text = "HTTP/1.1 200 OK\nContent-Security-Policy: default-src 'none';\n  script-src 'self'\n"
    hs = parse_headers_text(text)
    assert hs.notes["obs_fold"] == 1
    assert hs.first("content-security-policy") == "default-src 'none'; script-src 'self'"


def test_raw_malformed_lines_counted_and_skipped():
    text = "HTTP/1.1 200 OK\nGood: yes\nnot a header line\nBad Name: x\n: empty\n"
    hs = parse_headers_text(text)
    assert hs.notes["malformed"] == 3
    assert hs.get_all("good") == ["yes"]
    assert hs.count("bad name") == 0


def test_raw_multiple_blocks_last_wins():
    text = ("HTTP/1.1 301 Moved Permanently\nLocation: https://b.test/\nX-Powered-By: Express\n\n"
            "HTTP/2 200\nContent-Type: text/html\nSet-Cookie: a=1\n\n")
    hs = parse_headers_text(text)
    assert hs.blocks == 2
    assert hs.status_line == "HTTP/2 200"
    assert hs.has("location") is False
    assert hs.first("content-type") == "text/html"
    assert hs.notes["blocks"] == 2


def test_plain_header_lines_without_status():
    hs = parse_headers_text("Content-Type: text/plain\nServer: test\n")
    assert hs.status_line is None
    assert hs.blocks == 1
    assert hs.first("content-type") == "text/plain"


def test_empty_and_whitespace_input():
    for text in ("", "   \n\n", None):
        hs = parse_headers_text(text or "")
        assert hs.headers == []
        assert hs.source_format == "empty"
        assert hs.blocks == 0


def test_json_dict_and_header_wrapper_and_list():
    hs = parse_headers_json({"Content-Type": "text/html", "Set-Cookie": ["a=1", "b=2"],
                             "X-Num": 3, "X-Skip": None})
    assert hs.source_format == "json"
    assert hs.get_all("set-cookie") == ["a=1", "b=2"]
    assert hs.first("x-num") == "3"
    assert hs.has("x-skip") is False

    wrapped = parse_headers_text('{"headers": {"X-A": "1"}}')
    assert wrapped.first("x-a") == "1"

    pairs = parse_headers_text('[["X-A", "1"], ["Set-Cookie", ["a=1", "b=2"]]]')
    assert pairs.get_all("x-a") == ["1"]
    assert pairs.count("set-cookie") == 2

    named = parse_headers_json([{"name": "X-B", "value": "2"}])
    assert named.first("x-b") == "2"


def test_json_invalid_raises():
    with pytest.raises(ValueError):
        parse_headers_json("not-a-dict")
    with pytest.raises(ValueError):
        parse_headers_json(["bad"])


def test_json_like_text_that_is_broken_falls_back_to_raw():
    hs = parse_headers_text("{ broken json\nX-A: 1\n")
    assert hs.notes["malformed"] >= 1


def test_canonical_name():
    assert canonical_name("content-security-policy") == "Content-Security-Policy"
    assert canonical_name("server") == "Server"
    assert canonical_name("x-my-custom-header") == "X-My-Custom-Header"


def test_headerset_mutations_and_roundtrip():
    hs = parse_headers_text("HTTP/1.1 200 OK\nServer: x\nX-A: 1\nSet-Cookie: a=1\nSet-Cookie: b=2\n")
    assert hs.remove("server", "missing") == 1
    assert not hs.has("server")
    hs.set_single("X-A", "9")
    assert hs.get_all("x-a") == ["9"]
    hs.set_all("set-cookie", ["c=3"])
    assert hs.get_all("set-cookie") == ["c=3"]
    hs.set_single("x-new", "v")
    text = hs.to_text()
    assert text.startswith("HTTP/1.1 200 OK\n")
    assert "Set-Cookie: c=3" in text and "X-New: v" in text
    again = parse_headers_text(text)
    assert again.get_all("x-new") == ["v"] and again.status_line == "HTTP/1.1 200 OK"


def test_json_roundtrip_through_text():
    hs = parse_headers_text(json.dumps({"Content-Type": "text/html"}))
    assert hs.first("content-type") == "text/html"
    assert Header("X-Test", "v").line() == "X-Test: v"
    assert HeaderSet().names() == []
