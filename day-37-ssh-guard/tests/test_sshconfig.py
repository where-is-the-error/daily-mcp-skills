"""클라이언트 ssh_config — Host·Match·첫 값이 이김·IdentityFile 누적·토큰."""

from __future__ import annotations

from ssh_guard import sshconfig


def eff(text, alias="web1", ctx=None):
    doc = sshconfig.parse_client_text(text)
    return sshconfig.effective_client(doc, alias, ctx or {})


def test_host_block_matches_only_for_its_alias():
    text = "Host web1\n  User alice\nHost db1\n  User bob\n"
    assert eff(text, "web1").text("user") == "alice"
    assert eff(text, "db1").text("user") == "bob"
    assert eff(text, "other").values["user"].default is True


def test_host_wildcard_and_negation():
    text = "Host *.example.com !bastion.example.com\n  User app\nHost *\n  User fallback\n"
    assert eff(text, "web1.example.com").text("user") == "app"
    assert eff(text, "bastion.example.com").text("user") == "fallback"
    assert eff(text, "other.net").text("user") == "fallback"


def test_host_matching_is_case_sensitive():
    text = "Host Web1\n  User alice\n"
    assert eff(text, "web1").values["user"].default is True
    assert eff(text, "Web1").text("user") == "alice"


def test_first_value_wins_and_duplicates():
    text = "Host web1\n  User alice\nHost web1\n  User bob\n"
    e = eff(text)
    assert e.text("user") == "alice"
    assert len(e.duplicates) == 1


def test_identityfile_accumulates():
    text = "Host web1\n  IdentityFile ~/.ssh/a\n  IdentityFile ~/.ssh/b\n"
    e = eff(text)
    assert e.list("identityfile") == ["~/.ssh/a", "~/.ssh/b"]
    assert e.duplicates == []


def test_global_options_before_first_host_apply_to_all():
    text = "ServerAliveInterval 30\nHost web1\n  User alice\n"
    assert eff(text, "web1").text("serveraliveinterval") == "30"
    assert eff(text, "other").text("serveraliveinterval") == "30"


def test_alias_found_flag_and_star_first():
    assert eff("Host web1\n  User alice\n").alias_found is True
    assert eff("Host *\n  User alice\n").alias_found is False
    assert eff("Host *\n  ServerAliveInterval 10\nHost web1\n  User alice\n").star_first is True
    assert eff("Host web1\n  User alice\nHost *\n  ServerAliveInterval 10\n").star_first is False


def test_match_host_user_and_unknown():
    text = "Match host web1 user admin\n  Port 2222\n"
    assert eff(text, "web1", {"user": "admin"}).text("port") == "2222"
    assert eff(text, "web1", {"user": "bob"}).text("port") == "22"
    e = eff(text, "web1", {})
    assert e.unevaluated and e.text("port") == "22"


def test_match_exec_is_unevaluated():
    text = "Match exec \"test -f /tmp/x\"\n  ForwardAgent yes\n"
    e = eff(text, "web1")
    assert len(e.unevaluated) == 1
    assert e.text("forwardagent") == "no"


def test_match_all_terminates():
    text = "Match host web1\n  Port 2200\nMatch all\n  Port 2300\n"
    assert eff(text, "web1").text("port") == "2200"
    assert eff(text, "other").text("port") == "2300"


def test_include_inside_host_inherits_block(tmp_path):
    inc = tmp_path / "inc.conf"
    inc.write_text("User frominclude\n")
    main = tmp_path / "config"
    main.write_text("Host web1\n  Include inc.conf\nHost db1\n  User dbu\n")
    doc = sshconfig.parse_client_file(main)
    assert sshconfig.effective_client(doc, "web1").text("user") == "frominclude"
    assert sshconfig.effective_client(doc, "db1").text("user") == "dbu"
    assert len(doc.include_files) == 1


def test_include_missing_issue():
    doc = sshconfig.parse_client_text("Include /nonexistent/*.conf\n")
    assert [i.code for i in doc.issues] == ["parse-include-missing"]


def test_unknown_keyword_and_malformed():
    doc = sshconfig.parse_client_text("Host web1\n  BogusOption yes\n  Port\n")
    assert {i.code for i in doc.issues} == {"parse-unknown-client-keyword", "parse-malformed-line"}


def test_invalid_port_issue():
    doc = sshconfig.parse_client_text("Host web1\n  Port 99999\n")
    assert [i.code for i in doc.issues] == ["parse-invalid-port"]


def test_token_expansion():
    text = ("Host web1\n  HostName %h.internal.example\n  User %u\n  Port 2222\n"
            "  IdentityFile ~/.ssh/%h_%p\n")
    e = eff(text, "web1", {"local_user": "kim", "home": "/home/kim"})
    expanded = {k: [sshconfig.expand_tokens(v, "web1", e.values, {"local_user": "kim", "home": "/home/kim"})
                    for v in e.list(k)] for k in ("hostname", "user", "identityfile")}
    assert expanded["hostname"] == ["web1.internal.example"]
    assert expanded["user"] == ["kim"]
    assert expanded["identityfile"] == ["/home/kim/.ssh/web1_2222"]


def test_default_values():
    e = eff("Host web1\n  User alice\n")
    assert e.text("stricthostkeychecking") == "ask"
    assert e.text("forwardagent") == "no"
    assert e.text("port") == "22"
    assert e.text("hostname") == "web1"
    assert e.text("userknownhostsfile") == "~/.ssh/known_hosts ~/.ssh/known_hosts2"
    assert e.values["identitiesonly"].default is True


def test_equals_syntax_and_case():
    text = "host web1\n  STRICTHOSTKEYCHECKING=no\n"
    e = eff(text)
    assert e.text("stricthostkeychecking") == "no"


def test_empty_document():
    doc = sshconfig.parse_client_text("# nothing\n")
    assert doc.empty is True


def test_quoted_values():
    doc = sshconfig.parse_client_text('Host web1\n  ProxyCommand "ssh jump -W %h:%p"\n')
    assert doc.entries[0].value == "ssh jump -W %h:%p"


def test_wildcard_star_first_when_only_star():
    e = eff("Host *\n  ServerAliveInterval 15\n", "anything")
    assert e.star_first is True
    assert e.alias_found is False
    assert e.text("serveraliveinterval") == "15"


def test_effective_sources():
    e = eff("Host web1\n  User alice\n")
    assert e.values["user"].source == "<ssh_config>:2"
    assert e.values["port"].source == "기본값"
