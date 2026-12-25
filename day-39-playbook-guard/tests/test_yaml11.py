"""YAML 1.1 노드 트리 — Ansible 이 읽는 값 그대로 읽는가."""

from __future__ import annotations

import pytest

from playbook_guard import yaml11 as Y


@pytest.mark.parametrize("raw,expected", [
    ("0755", 493), ("0644", 420), ("00", 0), ("0", 0), ("644", 644), ("10", 10),
    ("0x10", 16), ("0b101", 5), ("1_000", 1000), ("-12", -12),
    ("1:30", 90), ("1:30:30", 5430), ("2:00", 120),
])
def test_parse_int_yaml11(raw, expected):
    assert Y.parse_int(raw) == expected


@pytest.mark.parametrize("raw", ["abc", "1.5", "", "0o10", "1:99"])
def test_parse_int_rejects(raw):
    assert Y.parse_int(raw) is None


@pytest.mark.parametrize("raw,expected", [
    ("1.10", 1.1), ("3.08", 3.08), ("-2.5", -2.5), (".inf", float("inf")),
    ("-.inf", float("-inf")), ("1:30.5", 90.5),
])
def test_parse_float_yaml11(raw, expected):
    out = Y.parse_float(raw)
    assert out == expected or (out != out and expected != expected)


def test_parse_float_nan():
    out = Y.parse_float(".nan")
    assert out != out


def test_parse_float_rejects():
    assert Y.parse_float("abc") is None


def _doc(text: str) -> Y.Document:
    return Y.compose(text)


def test_scalar_tags_and_styles():
    doc = _doc("a: 0755\nb: '0755'\nc: yes\nd: \"no\"\ne: 1:30\nf: 1.10\ng: null\nh: |\n  text\n")
    root = doc.root
    assert root.key_node("a").value == 493 and root.key_node("a").is_int
    assert root.key_node("b").value == "0755" and root.key_node("b").is_str
    assert root.key_node("c").value is True and root.key_node("c").is_bool
    assert root.key_node("d").value == "no" and root.key_node("d").is_str
    assert root.key_node("e").value == 90
    assert root.key_node("f").value == 1.1 and root.key_node("f").is_float
    assert root.key_node("g").is_null
    assert root.key_node("h").style == "|"


def test_bool_of_handles_strings_too():
    doc = _doc("a: yes\nb: 'true'\nc: nope\n")
    assert Y.bool_of(doc.root.key_node("a")) is True
    assert Y.bool_of(doc.root.key_node("b")) is True
    assert Y.bool_of(doc.root.key_node("c")) is None


def test_line_numbers_are_one_based():
    doc = _doc("---\n- name: one\n- name: two\n")
    assert doc.root.line == 2
    assert doc.root.items[1].line == 3
    assert doc.root.items[1].key_node("name").line == 3


def test_duplicate_key_is_reported_and_last_wins():
    doc = _doc("a: 1\nb: 2\na: 3\n")
    assert any(i.rule == "parse-duplicate-key" and i.line == 3 for i in doc.issues)
    assert doc.root.key_node("a").value == 3


def test_merge_key_reported_and_flagged():
    doc = _doc("- &x\n  a: 1\n- <<: *x\n  b: 2\n")
    assert doc.has_merge
    assert any(i.rule == "parse-merge-key" for i in doc.issues)


def test_bom_crlf_tab():
    assert any(i.rule == "parse-bom" for i in _doc("\ufeffa: 1\n").issues)
    assert any(i.rule == "parse-crlf" for i in _doc("a: 1\r\nb: 2\r\n").issues)
    assert any(i.rule == "parse-tab" for i in _doc("a:\n\t- 1\n").issues)


def test_empty_document():
    doc = _doc("   \n\n")
    assert doc.root is None
    assert any(i.rule == "parse-empty" for i in doc.issues)


def test_invalid_yaml_has_line():
    doc = _doc("a: [1, 2\n")
    issue = next(i for i in doc.issues if i.rule == "parse-yaml-invalid")
    assert issue.line is not None and "YAML" in issue.detail
    assert doc.root is None and not doc.ok()


def test_multi_document():
    doc = _doc("---\na: 1\n---\nb: 2\n")
    assert any(i.rule == "parse-multi-document" for i in doc.issues)
    assert not doc.ok()


def test_unclosed_jinja_single_line_only():
    doc = _doc('msg: "{{ oops"\nok: "{{ good }}"\n')
    rules = [i.rule for i in doc.issues]
    assert "parse-jinja-unclosed" in rules
    assert sum(1 for r in rules if r == "parse-jinja-unclosed") == 1
    block = _doc("msg: >-\n  {\"a\": {{ x }} }}\n")
    assert not any(i.rule == "parse-jinja-unclosed" for i in block.issues)


def test_scalars_walks_document_order():
    doc = _doc("a: 1\nb:\n  - x\n  - y\nc: z\n")
    values = [s.value for s in doc.root.scalars()]
    assert values == ["a", 1, "b", "x", "y", "c", "z"]


def test_to_py_and_helpers():
    doc = _doc("a: 1\nb: [x, y]\nc:\n  d: true\n")
    assert doc.root.to_py() == {"a": 1, "b": ["x", "y"], "c": {"d": True}}
    assert doc.root.keys() == ["a", "b", "c"]
    assert doc.root.has("b")
    assert Y.text_of(doc.root.key_node("a")) == "1"
    assert Y.sequence_items(doc.root.key_node("b"))[1].value == "y"
    assert Y.plain_map(doc.root.key_node("c"))["d"].value is True


def test_alias_shared_node_not_exploded():
    doc = _doc("x: &a [1, 2]\ny: *a\n")
    assert doc.root.key_node("x") is doc.root.key_node("y")
    assert doc.ok()
