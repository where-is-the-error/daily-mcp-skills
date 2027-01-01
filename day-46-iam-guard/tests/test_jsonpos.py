"""jsonpos — 위치를 기억하는 JSON 파서."""

from __future__ import annotations

import json

import pytest

from iam_guard.jsonpos import JsonPosError, loads_pos


def test_parses_simple_object_with_positions():
    text = '{\n  "Version": "2012-10-17",\n  "Statement": [\n    {"Effect": "Allow"}\n  ]\n}'
    node = loads_pos(text)
    assert node.kind == "object" and node.line == 1
    _, key_line, version = node.get("Version")
    assert key_line == 2 and version.value == "2012-10-17" and version.line == 2
    _, st_line, st_node = node.get("Statement")
    assert st_line == 3 and st_node.kind == "array"
    item = st_node.items[0]
    assert item.line == 4
    assert item.get("Effect")[2].value == "Allow"
    assert node.to_plain() == json.loads(text)


def test_duplicate_keys_are_recorded_and_last_wins():
    node = loads_pos('{"a": 1, "b": 2, "a": 3}')
    assert node.duplicates == [("a", 1)]
    assert node.to_plain() == {"a": 3, "b": 2}
    assert node.get("a")[2].value == 3


def test_nested_duplicate_key():
    node = loads_pos('{"Statement": [{"Effect": "Allow", "Effect": "Deny"}]}')
    inner = node.get("Statement")[2].items[0]
    assert inner.duplicates == [("Effect", 1)]


def test_arrays_numbers_bools_null():
    node = loads_pos('[1, -2, 3.5, 1e3, true, false, null, "s"]')
    assert node.to_plain() == [1, -2, 3.5, 1000.0, True, False, None, "s"]
    kinds = [item.kind for item in node.items]
    assert kinds == ["number", "number", "number", "number", "bool", "bool", "null", "string"]


def test_string_escapes():
    node = loads_pos(r'{"k": "a\"b\\c\/d\n\t\u0041\u00e9"}')
    assert node.get("k")[2].value == 'a"b\\c/d\n\tAé'


def test_bad_string_escape_and_control_char():
    with pytest.raises(JsonPosError) as exc:
        loads_pos('{"k": "\\x"}')
    assert "이스케이프" in str(exc.value)
    with pytest.raises(JsonPosError):
        loads_pos('{"k": "line\nbreak"}')


def test_errors_have_line_and_column():
    with pytest.raises(JsonPosError) as exc:
        loads_pos('{\n  "a": 1,\n  "b":\n}')
    err = exc.value
    assert err.line == 4 and err.col == 1
    assert err.kind == "syntax"


def test_empty_and_trailing():
    with pytest.raises(JsonPosError) as exc:
        loads_pos("   \n ")
    assert exc.value.kind == "empty"
    with pytest.raises(JsonPosError) as exc:
        loads_pos('{"a": 1} {"b": 2}')
    assert exc.value.kind == "trailing"
    assert exc.value.line == 1


def test_missing_colon_and_comma():
    with pytest.raises(JsonPosError):
        loads_pos('{"a" 1}')
    with pytest.raises(JsonPosError):
        loads_pos('[1 2]')
    with pytest.raises(JsonPosError):
        loads_pos('{"a": 1,}')
    with pytest.raises(JsonPosError):
        loads_pos('{"a": tru}')


def test_unclosed_structures_and_key_must_be_string():
    with pytest.raises(JsonPosError):
        loads_pos('{"a": [1, 2')
    with pytest.raises(JsonPosError):
        loads_pos("{a: 1}")
    with pytest.raises(JsonPosError):
        loads_pos('"abc')
    with pytest.raises(JsonPosError):
        loads_pos('{"k": "\\u12G4"}')


def test_number_not_followed_by_garbage():
    node = loads_pos("12")
    assert node.value == 12
    with pytest.raises(JsonPosError):
        loads_pos("-")
    with pytest.raises(JsonPosError):
        loads_pos("[01]")


def test_deep_nesting_and_unicode_position():
    text = '{"한": {"글": [1, {"a": "값"}]}}'
    node = loads_pos(text)
    assert node.to_plain() == json.loads(text)
    inner = node.get("한")[2].get("글")[2].items[1]
    assert inner.get("a")[2].value == "값"
