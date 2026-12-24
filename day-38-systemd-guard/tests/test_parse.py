"""파서 단위 테스트 — 불리언·시간·용량·유닛 이름·specifier·Exec·유닛 파일·유효 설정."""

from __future__ import annotations

import math

import pytest

from systemd_guard import unitfile as U


# ------------------------------------------------------------------ 불리언
@pytest.mark.parametrize("value", ["1", "y", "Y", "yes", "YES", "true", "TRUE", "on", "ON", "t"])
def test_boolean_true(value):
    assert U.parse_boolean(value) is True


@pytest.mark.parametrize("value", ["0", "n", "N", "no", "NO", "false", "FALSE", "off", "OFF", "f"])
def test_boolean_false(value):
    assert U.parse_boolean(value) is False


@pytest.mark.parametrize("value", ["garbage", "", "full", "disconnected", "2"])
def test_boolean_invalid(value):
    assert U.parse_boolean(value) is None


# ------------------------------------------------------------------ 시간 (systemd C 벡터)
SEC_OK = [
    ("5s", 5.0), ("5s500ms", 5.5), (" 5s 500ms  ", 5.5), (" 5.5s  ", 5.5),
    (" 5.5s 0.5ms ", 5.5005), (" .22s ", 0.22), (" .50y ", 0.5 * 31557600),
    ("2.5", 2.5), (".7", 0.7), ("23us", 23e-6), ("23μs", 23e-6), ("23µs", 23e-6),
    ("+3.1s", 3.1), ("3.1s.2", 3.3), ("3.1 .2", 3.3), ("3.1 sec .2 sec", 3.3),
    ("3.1 sec 1.2 sec", 4.3), ("1min 30s", 90.0), ("2h", 7200.0), ("1d", 86400.0),
    ("1w", 7 * 86400.0), ("1M", 2629800.0), ("1y", 31557600.0), ("100ms", 0.1),
]


@pytest.mark.parametrize("value,expected", SEC_OK)
def test_sec_ok(value, expected):
    got = U.parse_sec(value)
    assert got is not None and abs(got - expected) <= max(1e-6, 1e-12 * expected)


@pytest.mark.parametrize("value", [" xyz ", "", " . ", " 5. ", ".s ", "-5s ", "-0.3s ",
                                   "-0.0s ", "-0.-0s ", "0.-0s ", "3.-0s ", " infinity .7",
                                   ".3 infinity", "3.+1s", "3. 1s", "3.s", "12.34.56",
                                   "12..34", "..1234", "1234..", "999999999999E"])
def test_sec_invalid(value):
    assert U.parse_sec(value) is None


def test_sec_infinity():
    assert math.isinf(U.parse_sec("infinity"))
    assert math.isinf(U.parse_sec(" infinity "))


# ------------------------------------------------------------------ 용량 (systemd C 벡터)
SIZE_IEC = [
    ("111", 111), ("111.4", 111), (" 112 B", 112), (" 112.6 B", 112),
    ("3.5 K", 3 * 1024 + 512), ("3. K", 3 * 1024), ("3.0 K", 3 * 1024),
    (" 4 M 11.5K", 4 * 1024 * 1024 + 11 * 1024 + 512),
    ("3.5G3B", 3 * 1024 ** 3 + 512 * 1024 ** 2 + 3),
    ("3.5G 4B", 3 * 1024 ** 3 + 512 * 1024 ** 2 + 4),
    ("4T3G3B", (4 * 1024 + 3) * 1024 ** 3 + 3),
    (" 4 T 3 G 3 B", (4 * 1024 + 3) * 1024 ** 3 + 3),
    ("12P", 12 * 1024 ** 5), ("3E 2P", (3 * 1024 + 2) * 1024 ** 5),
]


@pytest.mark.parametrize("value,expected", SIZE_IEC)
def test_size_iec(value, expected):
    assert U.parse_size(value, 1024) == expected


@pytest.mark.parametrize("value,expected", [
    ("3.5 K", 3500), ("3E 2P", (3 * 1000 + 2) * 1000 ** 5), (" 4 M 11.5K", 4_000_000 + 11_500),
])
def test_size_si(value, expected):
    assert U.parse_size(value, 1000) == expected


@pytest.mark.parametrize("value", ["", "3. 0 K", "3B3.5G", "3B3G4T", "12P12P", "12X",
                                   "12.5X", "12.5e3", "1024E", "-1", "-1024E", "-10B 20K"])
def test_size_invalid(value):
    assert U.parse_size(value, 1024) is None


def test_valid_size_value_allows_percent_and_infinity():
    assert U.valid_size_value("infinity")
    assert U.valid_size_value("90%")
    assert U.valid_size_value("512M")
    assert not U.valid_size_value("lots")


# ------------------------------------------------------------------ 유닛 이름
@pytest.mark.parametrize("name", ["webapp.service", "foo@bar.service", "foo@.service",
                                  "systemd-networkd-wait-online.service", "app.v2.service",
                                  "a_b-c:d.service", "x@1.socket"])
def test_unit_name_valid(name):
    assert U.valid_unit_name(name)


@pytest.mark.parametrize("name", ["", "app", "app.exe", "app .service", "a/b.service",
                                  ".hidden.service", "app@1@2.service", "x" * 260 + ".service"])
def test_unit_name_invalid(name):
    assert not U.valid_unit_name(name)


def test_unit_name_template_parse():
    un = U.parse_unit_name("worker@eu-west.service")
    assert un.prefix == "worker" and un.instance == "eu-west" and un.suffix == ".service"
    assert un.is_template and not un.is_template_body and un.base == "worker@eu-west"
    body = U.parse_unit_name("worker@.service")
    assert body.is_template_body and body.instance == ""
    plain = U.parse_unit_name("webapp.service")
    assert plain.instance is None and not plain.is_template and plain.base == "webapp"


def test_unescape_unit():
    assert U.unescape_unit("a-b") == "a/b"
    assert U.unescape_unit(r"a\x20b") == "a b"
    assert U.unescape_unit("eu-west") == "eu/west"


# ------------------------------------------------------------------ specifier
def test_specifier_expansion_template():
    ctx = U.SpecContext(unit_name="worker@eu.service")
    res = U.expand_specifiers("%n · %p · %i · %I · %t · %S · %%", ctx)
    assert res.unknown == [] and not res.dangling
    assert res.text == "worker@eu.service · worker · eu · eu · /run · /var/lib · %"


def test_specifier_unknown_and_dangling():
    ctx = U.SpecContext(unit_name="app.service")
    res = U.expand_specifiers("%z %n %", ctx)
    assert res.unknown == ["z"]
    assert res.dangling
    assert res.text == "%z app.service %"


def test_specifier_prefix_and_final_component():
    ctx = U.SpecContext(unit_name="my-long-worker@a.service")
    vals = ctx.values()
    assert vals["j"] == "worker"
    assert vals["f"] == "/a"
    assert vals["y"].endswith("my-long-worker@a.service")
    assert vals["Y"] == "/etc/systemd/system"


def test_specifier_working_directory_home():
    ctx = U.SpecContext(unit_name="app.service")
    ctx.user = "webapp"
    ctx.home = "/home/webapp"
    assert ctx.values()["h"] == "/home/webapp"


# ------------------------------------------------------------------ Exec 줄
def test_exec_line_prefixes_and_argv():
    line = U.parse_exec_line("-@/usr/bin/echo 'hello world' \"a b\" c\\ d")
    assert line.prefixes == "-@"
    assert line.argv == ["/usr/bin/echo", "hello world", "a b", "c d"]
    assert line.executable == "/usr/bin/echo"
    assert line.unbalanced_quote is False


def test_exec_line_shell_metachars_outside_quotes_only():
    line = U.parse_exec_line("/bin/echo a; b && c | d")
    assert ";" in line.metachars and "&&" in line.metachars and "|" in line.metachars
    quoted = U.parse_exec_line("/bin/echo 'a; b && c'")
    assert quoted.metachars == []
    assert quoted.argv == ["/bin/echo", "a; b && c"]


def test_exec_line_unbalanced_quote_and_trailing_escape():
    assert U.parse_exec_line("/bin/echo 'oops").unbalanced_quote
    assert U.parse_exec_line('/bin/echo "oops').unbalanced_quote
    assert U.parse_exec_line("/bin/echo oops\\").trailing_escape


def test_exec_line_double_quote_escapes():
    line = U.parse_exec_line(r'"/bin/echo" "a\nb" "\x41"')
    assert line.argv == ["/bin/echo", "a\nb", "A"]


def test_exec_line_empty_after_prefix():
    line = U.parse_exec_line("-@")
    assert line.prefixes == "-@"
    assert line.argv == []


# ------------------------------------------------------------------ 유닛 파일 파싱
def test_parse_basic_sections_and_directives():
    parsed = U.parse_unit_text("[Unit]\nDescription=Hi\n\n[Service]\nExecStart=/bin/true\n", source="a.service")
    assert [d.key for d in parsed.directives] == ["Description", "ExecStart"]
    assert parsed.sections == ["Unit", "Service"]
    assert parsed.issues == []


def test_parse_line_continuation_replaces_backslash_with_space():
    text = "[Unit]\nDescription=Hello \\\nWorld\n\n[Service]\nExecStart=/bin/echo a \\\n# comment in between\n  b\n"
    parsed = U.parse_unit_text(text, source="a.service")
    desc = parsed.directives[0]
    assert desc.value == "Hello  World" or desc.value == "Hello World"
    start = parsed.directives[1]
    assert "a" in start.value and "b" in start.value
    assert parsed.issues == []


def test_parse_continuation_at_eof():
    parsed = U.parse_unit_text("[Unit]\nDescription=abc \\\n", source="a.service")
    assert any(i.rule == "parse-continuation-eof" for i in parsed.issues)


def test_parse_comments_and_semicolon():
    parsed = U.parse_unit_text("# c1\n; c2\n[Unit]\n# inside\nDescription=ok\n", source="a.service")
    assert len(parsed.directives) == 1 and parsed.directives[0].value == "ok"


def test_parse_no_section():
    parsed = U.parse_unit_text("Description=Hi\n[Unit]\n", source="a.service")
    assert any(i.rule == "parse-no-section" for i in parsed.issues)


def test_parse_bad_section():
    parsed = U.parse_unit_text("[Unit\nDescription=Hi\n", source="a.service")
    assert any(i.rule == "parse-bad-section" for i in parsed.issues)


def test_parse_unknown_section_and_x_section():
    parsed = U.parse_unit_text("[Bogus]\nFoo=1\n[X-Fleet]\nMachineID=abc\n[Unit]\nDescription=x\n",
                              source="a.service")
    assert [i.rule for i in parsed.issues] == ["parse-unknown-section"]
    assert all(d.section != "X-Fleet" or not d.known for d in parsed.directives)


def test_parse_no_equals_and_empty_key():
    parsed = U.parse_unit_text("[Service]\njust-a-line\n=value\nExecStart=/bin/true\n", source="a.service")
    rules = [i.rule for i in parsed.issues]
    assert "parse-no-equals" in rules and "parse-empty-key" in rules


def test_parse_unknown_key_and_case_variant():
    parsed = U.parse_unit_text("[Service]\nUnknownThing=1\nexecstart=/bin/true\n", source="a.service")
    rules = [i.rule for i in parsed.issues]
    assert "parse-unknown-key" in rules
    assert "parse-key-case" in rules


def test_parse_bad_typed_values():
    parsed = U.parse_unit_text(
        "[Service]\nNoNewPrivileges=maybe\nTimeoutStartSec=abc\nMemoryMax=lots\nExecStart=/bin/true\n",
        source="a.service")
    rules = {i.rule for i in parsed.issues}
    assert {"parse-bad-boolean", "parse-bad-timespan", "parse-bad-size"} <= rules


def test_parse_size_percent_and_infinity_ok():
    parsed = U.parse_unit_text(
        "[Service]\nMemoryMax=90%\nMemoryHigh=infinity\nLimitCORE=infinity\nExecStart=/bin/true\n",
        source="a.service")
    assert not any(i.rule == "parse-bad-size" for i in parsed.issues)


def test_parse_duplicate_section_note():
    parsed = U.parse_unit_text("[Service]\nType=simple\n[Service]\nExecStart=/bin/true\n", source="a.service")
    assert [i.rule for i in parsed.issues].count("parse-duplicate-section") == 1


def test_parse_crlf_bom_and_long_line():
    text = "\ufeff[Service]\r\nExecStart=/bin/true\r\nExecStart=" + "x" * 4200 + "\r\n"
    parsed = U.parse_unit_text(text, source="a.service")
    rules = {i.rule for i in parsed.issues}
    assert {"parse-crlf", "parse-bom", "parse-line-too-long"} <= rules


def test_parse_empty_file():
    parsed = U.parse_unit_text("", source="a.service")
    assert [i.rule for i in parsed.issues] == ["parse-empty"]
    parsed2 = U.parse_unit_text("# only comments\n\n", source="a.service")
    assert [i.rule for i in parsed2.issues] == ["parse-empty"]


def test_parse_directive_count_excludes_section_headers():
    parsed = U.parse_unit_text("[Unit]\nDescription=a\n[Service]\nExecStart=/bin/true\n", source="s.service")
    assert parsed.directive_count == 2 and len(parsed.directives) == 2
    assert parsed.line_count >= 4


# ------------------------------------------------------------------ 유효 설정
def test_effective_last_value_wins():
    main = U.parse_unit_text("[Service]\nType=simple\nType=notify\n", source="a.service")
    eff = U.resolve_effective(main, [])
    assert eff.get("Type") == "notify"
    assert eff.ref("Type") == "a.service:3"


def test_effective_list_accumulates():
    main = U.parse_unit_text("[Service]\nExecStartPre=/bin/a\nExecStartPre=/bin/b\nEnvironment=A=1\nEnvironment=B=2\n",
                             source="a.service")
    eff = U.resolve_effective(main, [])
    assert eff.values("ExecStartPre") == ["/bin/a", "/bin/b"]
    assert eff.words("Environment") == ["A=1", "B=2"]


def test_effective_reset_keys_empty_value_clears():
    main = U.parse_unit_text("[Service]\nEnvironment=A=1\nEnvironment=B=2\n", source="a.service")
    drop = U.parse_unit_text("[Service]\nEnvironment=\nEnvironment=C=3\n", source="a.service.d/10.conf", kind="dropin")
    eff = U.resolve_effective(main, [("10.conf", drop)])
    assert eff.words("Environment") == ["C=3"]


def test_effective_execstart_reset():
    main = U.parse_unit_text("[Service]\nExecStart=/bin/old --x\n", source="a.service")
    drop = U.parse_unit_text("[Service]\nExecStart=\nExecStart=/bin/new --y\n", source="a.service.d/10.conf", kind="dropin")
    eff = U.resolve_effective(main, [("10.conf", drop)])
    assert eff.values("ExecStart") == ["/bin/new --y"]


def test_effective_capability_reset_then_set():
    main = U.parse_unit_text("[Service]\nCapabilityBoundingSet=CAP_SYS_ADMIN\n", source="a.service")
    drop = U.parse_unit_text("[Service]\nCapabilityBoundingSet=\nCapabilityBoundingSet=CAP_NET_BIND_SERVICE\n",
                             source="a.service.d/10.conf", kind="dropin")
    eff = U.resolve_effective(main, [("10.conf", drop)])
    assert eff.words("CapabilityBoundingSet") == ["CAP_NET_BIND_SERVICE"]


def test_effective_dropin_order_lexicographic():
    main = U.parse_unit_text("[Service]\nRestart=no\n", source="a.service")
    d1 = U.parse_unit_text("[Service]\nRestart=on-failure\n", source="a.service.d/10-first.conf", kind="dropin")
    d2 = U.parse_unit_text("[Service]\nRestart=always\n", source="a.service.d/20-late.conf", kind="dropin")
    eff = U.resolve_effective(main, [("20-late.conf", d2), ("10-first.conf", d1)])
    assert eff.get("Restart") == "always"


def test_effective_ignores_install_in_dropin():
    main = U.parse_unit_text("[Install]\nWantedBy=multi-user.target\n", source="a.service")
    drop = U.parse_unit_text("[Install]\nWantedBy=graphical.target\n", source="a.service.d/10.conf", kind="dropin")
    eff = U.resolve_effective(main, [("10.conf", drop)])
    assert eff.words("WantedBy") == ["multi-user.target"]


def test_bundle_dropin_applies_only_conf_and_right_folder():
    b = U.parse_unit_text("[Service]\nType=simple\n", source="a.service")
    from systemd_guard import bundle as B
    bundle = B.Bundle(unit_name="a.service", name_explicit=True)
    bundle.main = b
    B.load_dropin_text(bundle, "[Service]\nType=notify\n", filename="99-ok.conf", folder="a.service.d")
    B.load_dropin_text(bundle, "[Service]\nType=forking\n", filename="notes.txt", folder="a.service.d")
    B.load_dropin_text(bundle, "[Service]\nType=dbus\n", filename="50-other.conf", folder="other.service.d")
    eff = bundle.effective()
    assert eff.get("Type") == "notify"
