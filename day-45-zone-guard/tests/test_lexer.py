from zone_guard.lexer import lex


def texts(line):
    return [t.text for t in line.tokens]


def test_simple_record_tokens():
    r = lex("www IN A 203.0.113.5\n")
    assert len(r.lines) == 1
    assert texts(r.lines[0]) == ["www", "IN", "A", "203.0.113.5"]
    assert r.lines[0].start_line == 1 and r.lines[0].end_line == 1
    assert not r.lines[0].indented


def test_comment_outside_quotes_is_stripped():
    r = lex("www IN A 203.0.113.5 ; 주석\n")
    assert texts(r.lines[0]) == ["www", "IN", "A", "203.0.113.5"]


def test_semicolon_inside_quotes_is_data():
    r = lex('t IN TXT "a; b" ; real comment\n')
    line = r.lines[0]
    assert texts(line) == ["t", "IN", "TXT", "a; b"]
    assert line.tokens[3].quoted is True


def test_quoted_string_with_spaces_is_one_token():
    r = lex('t IN TXT "hello world" "second"\n')
    assert texts(r.lines[0]) == ["t", "IN", "TXT", "hello world", "second"]


def test_parens_join_lines():
    src = "@ IN SOA ns1 admin (\n 1 ; serial\n 2 3 4 5 )\n"
    r = lex(src)
    assert len(r.lines) == 1
    assert texts(r.lines[0]) == ["@", "IN", "SOA", "ns1", "admin", "1", "2", "3", "4", "5"]
    assert r.lines[0].start_line == 1 and r.lines[0].end_line == 3


def test_parens_make_next_line_not_indented_owner():
    r = lex("@ IN TXT ( \"a\"\n \"b\" )\nnext IN A 1.2.3.4\n")
    assert len(r.lines) == 2
    assert r.lines[0].indented is False
    assert r.lines[1].indented is False


def test_indented_line_flagged():
    r = lex("www IN A 1.2.3.4\n   IN A 1.2.3.5\n")
    assert r.lines[1].indented is True


def test_escapes_kept_in_token():
    r = lex("t IN TXT a\\032b \\000 \\;x\n")
    assert texts(r.lines[0])[3:] == ["a\\032b", "\\000", "\\;x"]


def test_escaped_quote_inside_string():
    r = lex('t IN TXT "a\\"b"\n')
    assert texts(r.lines[0]) == ["t", "IN", "TXT", 'a\\"b']
    assert r.lines[0].tokens[3].quoted


def test_unterminated_quote_issue():
    r = lex('t IN TXT "oops\n')
    assert [i.rule for i in r.issues] == ["syntax-unterminated-quote"]
    assert r.issues[0].line == 1


def test_nested_paren_issue():
    r = lex('t IN TXT ( ( "a" ) )\n')
    assert "syntax-paren-nested" in [i.rule for i in r.issues]


def test_stray_close_paren_issue():
    r = lex('t IN TXT "a" )\n')
    assert "syntax-stray-close-paren" in [i.rule for i in r.issues]


def test_unbalanced_paren_at_eof():
    r = lex('t IN TXT ( "a"\n')
    assert "syntax-paren-unbalanced" in [i.rule for i in r.issues]


def test_blank_and_comment_lines_skipped():
    r = lex("\n; comment\n\nwww IN A 1.2.3.4\n\n")
    assert len(r.lines) == 1 and r.lines[0].start_line == 4


def test_crlf_and_tabs():
    r = lex("www\tIN\tA\t1.2.3.4\r\n")
    assert texts(r.lines[0]) == ["www", "IN", "A", "1.2.3.4"]


def test_token_columns_recorded():
    r = lex("  IN A 1.2.3.4\n")
    cols = [t.col for t in r.lines[0].tokens]
    assert cols == [3, 6, 8]
