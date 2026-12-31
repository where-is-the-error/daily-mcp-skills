import pytest

from zone_guard import names


def rules(fqdn):
    return {r for r, _ in names.validate_name(fqdn)}


def test_split_labels_simple():
    assert names.split_labels("www.example.com") == ["www", "example", "com"]


def test_split_ignores_escaped_dot():
    assert names.split_labels("a\\.b.example") == ["a\\.b", "example"]


def test_decode_label_decimal_escape():
    assert names.decode_label("a\\032b") == b"a b"
    assert names.decode_label("\\195\\169") == b"\xc3\xa9"


def test_decode_label_rejects_too_big_escape():
    with pytest.raises(names.NameError_):
        names.decode_label("\\999")


def test_decode_text_utf8():
    assert names.decode_text("caf\\195\\169") == "café"


def test_is_absolute():
    assert names.is_absolute("example.com.")
    assert names.is_absolute(".")
    assert not names.is_absolute("example.com")
    assert not names.is_absolute("a\\.b")   # 점이 이스케이프됨
    assert names.is_absolute("a\\.b.")      # 끝 점은 진짜 점


def test_to_absolute_relative_and_at():
    assert names.to_absolute("www", "example.com.") == "www.example.com."
    assert names.to_absolute("@", "example.com.") == "example.com."
    assert names.to_absolute("WWW.Example.COM.", "example.com.") == "www.example.com."
    assert names.to_absolute("www", ".") == "www."
    assert names.to_absolute(".", "example.com.") == "."


def test_to_absolute_needs_origin():
    with pytest.raises(names.NameError_):
        names.to_absolute("www", None)
    with pytest.raises(names.NameError_):
        names.to_absolute("@", None)


def test_to_absolute_empty_name_raises():
    with pytest.raises(names.NameError_):
        names.to_absolute("", "example.com.")


def test_validate_clean_name():
    assert names.validate_name("www.example.com.") == []
    assert names.validate_name(".") == []
    assert names.validate_name("_dmarc.example.com.") == []       # 밑줄은 문법상 허용
    assert names.validate_name("*.example.com.") == []            # 왼쪽 와일드카드


def test_label_too_long():
    assert "name-label-too-long" in rules("a" * 64 + ".example.com.")


def test_name_too_long_wire():
    long_name = ".".join(["a" * 60] * 5) + "."
    assert "name-too-long" in rules(long_name)


def test_illegal_char_and_underscore_policy():
    assert "name-label-illegal-char" in rules("bad$name.example.com.")
    assert "name-label-illegal-char" in rules("a b.example.com.")
    assert names.has_underscore("_sip._tcp.example.com.")


def test_hyphen_edge():
    assert "name-label-hyphen-edge" in rules("-bad.example.com.")
    assert "name-label-hyphen-edge" in rules("bad-.example.com.")
    assert names.validate_name("a-b.example.com.") == []


def test_empty_label():
    assert "name-empty-label" in rules("a..b.example.com.")


def test_wildcard_not_leftmost():
    assert "name-wildcard-not-leftmost" in rules("x.*.example.com.")
    assert "name-label-illegal-char" in rules("a*b.example.com.")


def test_label_count_parent_and_under():
    assert names.label_count("www.example.com.") == 3
    assert names.label_count(".") == 0
    assert names.parent_of("a.b.example.com.") == "b.example.com."
    assert names.parent_of("com.") == "."
    assert names.parent_of(".") is None
    assert names.is_under("www.example.com.", "example.com.")
    assert names.is_under("example.com.", "example.com.")
    assert not names.is_strictly_under("example.com.", "example.com.")
    assert names.is_strictly_under("www.example.com.", "example.com.")
    assert names.is_under("anything.", ".")
    assert not names.is_under("example.com.evil.net.", "example.com.")


def test_ancestors_between():
    assert names.ancestors_between("a.b.example.com.", "example.com.") == [
        "a.b.example.com.", "b.example.com."]


def test_looks_like_ipv4():
    assert names.looks_like_ipv4("203.0.113.1")
    assert not names.looks_like_ipv4("203.0.113")
    assert names.looks_like_ip("2001:db8::1")
