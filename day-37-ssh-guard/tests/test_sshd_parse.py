"""sshd_config 파서 — Include·Match·첫 값이 이김·기본값."""

from __future__ import annotations

import pytest

from ssh_guard import sshd


def eff(text, ctx=None):
    return sshd.effective_sshd(sshd.parse_sshd_text(text), ctx)


def test_key_value_and_equals_forms():
    doc = sshd.parse_sshd_text("Port 2222\nMaxAuthTries=3\n  PasswordAuthentication   no  \n")
    assert [(e.keyword, e.value) for e in doc.entries] == [
        ("port", "2222"), ("maxauthtries", "3"), ("passwordauthentication", "no")]
    assert doc.issues == []


def test_keyword_case_insensitive_and_lines_kept():
    doc = sshd.parse_sshd_text("permitrootlogin NO\n")
    assert doc.entries[0].keyword == "permitrootlogin"
    assert doc.entries[0].line == 1


def test_quoted_value_and_equals():
    doc = sshd.parse_sshd_text('Banner "/etc/issue my.net"\nAuthorizedKeysFile=".ssh/keys"\n')
    assert doc.entries[0].value == "/etc/issue my.net"
    assert doc.entries[1].value == ".ssh/keys"


def test_unterminated_quote_is_issue():
    doc = sshd.parse_sshd_text('Banner "/etc/issue\n')
    assert [i.code for i in doc.issues] == ["parse-unterminated-quote"]


def test_malformed_line_without_value():
    doc = sshd.parse_sshd_text("PermitTunnel\nPort 22\n")
    assert [i.code for i in doc.issues] == ["parse-malformed-line"]
    assert len(doc.entries) == 1


def test_unknown_keyword_warns_and_is_ignored():
    doc = sshd.parse_sshd_text("PermitRootLogin yes\nPermitrootlogin2 no\n")
    assert [i.code for i in doc.issues] == ["parse-unknown-keyword"]
    assert [e.keyword for e in doc.entries] == ["permitrootlogin"]


def test_comments_and_inline_hash():
    doc = sshd.parse_sshd_text("# comment\n\nPort 22 # not-a-comment\n")
    assert doc.entries[0].value == "22 # not-a-comment"  # OpenSSH 와 같이 값의 일부


def test_empty_document_flag():
    doc = sshd.parse_sshd_text("# only comments\n\n")
    assert doc.empty is True
    assert doc.text.startswith("# only")


def test_invalid_port_issue():
    doc = sshd.parse_sshd_text("Port 70000\nPort abc\nPort 2222\n")
    assert [i.code for i in doc.issues] == ["parse-invalid-port", "parse-invalid-port"]
    assert doc.entries[2].value == "2222"


def test_deprecated_alias_maps_and_records():
    doc = sshd.parse_sshd_text("ChallengeResponseAuthentication no\n")
    assert [e.keyword for e in doc.deprecated] == ["challengeresponseauthentication"]
    assert doc.entries[0].keyword == "kbdinteractiveauthentication"
    assert eff("ChallengeResponseAuthentication no\n").text("kbdinteractiveauthentication") == "no"


def test_removed_directives_recorded_not_effective():
    doc = sshd.parse_sshd_text("RSAAuthentication yes\nUseLogin no\n")
    assert len(doc.deprecated) == 2
    assert doc.entries == []


def test_protocol_1_recorded():
    doc = sshd.parse_sshd_text("Protocol 2,1\n")
    assert len(doc.protocol1) == 1
    doc2 = sshd.parse_sshd_text("Protocol 2\n")
    assert doc2.protocol1 == []


def test_first_value_wins_and_duplicates():
    e = eff("MaxAuthTries 3\nMaxAuthTries 9\n")
    assert e.text("maxauthtries") == "3"
    assert e["maxauthtries"].line == 1
    assert len(e.duplicates) == 1
    kept, dup = e.duplicates[0]
    assert (kept.line, dup.line) == (1, 2)


def test_accumulate_keywords():
    e = eff("Port 22\nPort 2222\nListenAddress 10.0.0.1\nListenAddress 10.0.0.2\n"
            "AllowUsers alice\nAllowUsers bob admin\n")
    assert e.list("port") == ["22", "2222"]
    assert e.list("listenaddress") == ["10.0.0.1", "10.0.0.2"]
    assert e.list("allowusers") == ["alice", "bob admin"]
    assert e.duplicates == []


def test_defaults_filled_with_source():
    e = eff("Port 2222\n")
    assert e["permitrootlogin"].text == "prohibit-password"
    assert e["permitrootlogin"].default is True
    assert e["permitrootlogin"].source == "기본값"
    assert e["port"].default is False
    assert e["port"].source.endswith(":1")
    assert e.boolean("passwordauthentication") is True
    assert e.boolean("strictmodes") is True
    assert e.list("authorizedkeysfile") == [".ssh/authorized_keys", ".ssh/authorized_keys2"]


def test_include_from_filesystem_and_relative_to_folder(tmp_path):
    conf_dir = tmp_path / "sshd_config.d"
    conf_dir.mkdir()
    (conf_dir / "10-hardening.conf").write_text("PermitRootLogin no\nPasswordAuthentication no\n")
    main = tmp_path / "sshd_config"
    main.write_text("Include sshd_config.d/*.conf\nPermitRootLogin yes\n")
    doc = sshd.parse_sshd_file(main)
    assert len(doc.include_files) == 1
    e = sshd.effective_sshd(doc)
    assert e.text("permitrootlogin") == "no"  # Include 가 먼저 → 첫 값이 이긴다
    assert e.text("passwordauthentication") == "no"
    assert e.duplicates and e.duplicates[0][1].line == 2


def test_include_missing_issue():
    doc = sshd.parse_sshd_text("Include /nonexistent/ssh/ssh_conf.d/*.conf\n")
    assert [i.code for i in doc.issues] == ["parse-include-missing"]


def test_include_inside_match_inherits_block(tmp_path):
    inc = tmp_path / "match.conf"
    inc.write_text("X11Forwarding yes\n")
    main = tmp_path / "sshd_config"
    main.write_text(f"Match User alice\n  Include {inc.name}\nMatch all\nX11Forwarding no\n")
    doc = sshd.parse_sshd_file(main)
    alice = sshd.effective_sshd(doc, {"user": "alice"})
    bob = sshd.effective_sshd(doc, {"user": "bob"})
    assert alice.text("x11forwarding") == "yes"
    assert bob.text("x11forwarding") == "no"  # Match all 뒤 무조건부


def test_match_user_applies_only_to_user():
    text = "Match User alice\n  PermitRootLogin no\nMatch all\nPermitRootLogin yes\n"
    assert eff(text, {"user": "alice"}).text("permitrootlogin") == "no"
    assert eff(text, {"user": "bob"}).text("permitrootlogin") == "yes"


def test_match_unknown_without_context_not_applied():
    text = "Match User alice\n  PermitRootLogin no\n"
    e = eff(text, None)
    assert e.text("permitrootlogin") == "prohibit-password"  # 기본값 유지
    assert len(e.unevaluated) == 1
    assert e.unevaluated[0].label() == "User alice"


def test_match_address_cidr_and_negation():
    text = "Match Address 10.0.0.0/8,!10.9.0.0/16\n  Banner /etc/issue\n"
    assert eff(text, {"addr": "10.1.2.3"}).text("banner") == "/etc/issue"
    assert eff(text, {"addr": "10.9.1.1"}).text("banner") == "none"
    assert eff(text, {"addr": "192.0.2.1"}).text("banner") == "none"


def test_match_left_to_right_short_circuit():
    # 앞 조건이 아니면 뒤 조건은 평가하지 않는다 → unknown 이 아니라 not-applied
    text = "Match User alice Address 10.0.0.0/8\n  Banner /etc/issue\n"
    e = eff(text, {"user": "bob"})
    assert e.unevaluated == []
    assert e.text("banner") == "none"


def test_match_all_terminates_block():
    text = "Match User alice\n  MaxAuthTries 2\nMatch all\nMaxAuthTries 5\n"
    assert eff(text, {"user": "bob"}).text("maxauthtries") == "5"
    assert eff(text, {"user": "alice"}).text("maxauthtries") == "2"


def test_match_equals_form_and_unknown_criteria():
    doc = sshd.parse_sshd_text("Match User=alice LocalPort 2222\n  Banner /etc/issue\n")
    assert doc.issues == []
    assert eff("Match User=alice LocalPort 2222\n  Banner /etc/issue\n", {"user": "alice", "lport": 2222}).text("banner") == "/etc/issue"
    bad = sshd.parse_sshd_text("Match Color blue\n  Banner x\n")
    assert [i.code for i in bad.issues] == ["parse-unknown-match-criteria"]


def test_match_group_and_sessiontype_unknown_without_context():
    text = "Match Group admins\n  Banner x\n"
    e = eff(text, {"user": "alice"})
    assert e.unevaluated and e.text("banner") == "none"
    e2 = eff(text, {"user": "alice", "groups": ["admins"]})
    assert e2.text("banner") == "x"
    e3 = eff("Match SessionType exec\n  Banner x\n", {"user": "alice"})
    assert e3.unevaluated


def test_parse_time_units():
    assert sshd.parse_time("30") == 30
    assert sshd.parse_time("2m") == 120
    assert sshd.parse_time("1h30m") == 5400
    assert sshd.parse_time("1w") == 604800
    assert sshd.parse_time("none") == 0
    assert sshd.parse_time("0") == 0


def test_parse_time_invalid_raises():
    with pytest.raises(ValueError):
        sshd.parse_time("soon")


def test_pattern_list_match_negation():
    assert sshd.pattern_list_match("alice", "alice,bob")
    assert not sshd.pattern_list_match("carol", "alice,bob")
    assert not sshd.pattern_list_match("alice", "*,!alice")
    assert sshd.pattern_list_match("bob", "*,!alice")
    assert sshd.pattern_list_match("anyone", "!alice")  # 부정만 있으면 나머지 전부


def test_effective_spans_includes_and_line_numbers(tmp_path):
    inc = tmp_path / "extra.conf"
    inc.write_text("\nBanner /etc/issue.net\n")
    main = tmp_path / "sshd_config"
    main.write_text("Port 22\nInclude extra.conf\n")
    e = sshd.effective_sshd(sshd.parse_sshd_file(main))
    assert e["banner"].file.endswith("extra.conf")
    assert e["banner"].line == 2
    assert e["port"].file.endswith("sshd_config")


def test_match_block_does_not_leak_into_top_level_after_match_all():
    text = "Match User alice\n  PasswordAuthentication yes\nMatch all\nPubkeyAuthentication no\n"
    e = eff(text, {"user": "bob"})
    assert e.boolean("passwordauthentication") is True  # 기본값
    assert e.boolean("pubkeyauthentication") is False


def test_file_line_sources_on_unknown_after_deprecated():
    doc = sshd.parse_sshd_text("Port 22\nPermitTunnel yes\n")
    e = sshd.effective_sshd(doc)
    assert e["permittunnel"].source == "<sshd_config>:2"
