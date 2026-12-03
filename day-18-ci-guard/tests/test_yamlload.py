"""YAML 읽기 — on: 이 불리언이 되지 않는지, 줄 번호가 맞는지, 겹친 키를 세는지."""

from __future__ import annotations

import pytest

from ci_guard import yamlload


def test_on_stays_a_string():
    loaded = yamlload.load_text("on: push\n")
    assert loaded.data == {"on": "push"}


def test_true_false_are_still_booleans():
    loaded = yamlload.load_text("a: true\nb: false\n")
    assert loaded.data == {"a": True, "b": False}


def test_yes_no_stay_strings():
    loaded = yamlload.load_text("a: yes\nb: no\nc: off\n")
    assert loaded.data == {"a": "yes", "b": "no", "c": "off"}


def test_on_with_mapping():
    text = "on:\n  pull_request:\n    types: [opened]\n"
    loaded = yamlload.load_text(text)
    assert loaded.data["on"]["pull_request"]["types"] == ["opened"]


def test_key_and_value_lines():
    text = "name: x\njobs:\n  a:\n    runs-on: ubuntu-latest\n"
    loaded = yamlload.load_text(text)
    assert loaded.key_lines["jobs.a"] == 3
    assert loaded.lines["jobs.a"] == 4
    assert loaded.key_lines["name"] == 1


def test_block_scalar_content_starts_next_line():
    text = "run: |\n  echo hi\n"
    loaded = yamlload.load_text(text)
    assert loaded.lines["run"] == 2


def test_sequence_item_lines():
    text = "steps:\n  - run: a\n  - run: b\n"
    loaded = yamlload.load_text(text)
    assert loaded.lines["steps[0]"] == 2
    assert loaded.lines["steps[1]"] == 3


def test_duplicate_key_recorded():
    loaded = yamlload.load_text("permissions:\n  contents: read\npermissions:\n  contents: write\n")
    assert loaded.dup_keys == [("", "permissions", 3)]
    assert loaded.data["permissions"] == {"contents": "write"}


def test_duplicate_key_in_job():
    text = "jobs:\n  a:\n    name: one\n    name: two\n"
    loaded = yamlload.load_text(text)
    assert ("jobs.a", "name", 4) in loaded.dup_keys


def test_merge_key_expanded():
    text = "base: &b\n  x: 1\nuse:\n  <<: *b\n  y: 2\n"
    loaded = yamlload.load_text(text)
    assert loaded.data["use"] == {"x": 1, "y": 2}
    assert loaded.merges == 1


def test_alias_reuse_counted():
    text = "one: &v\n  a: 1\ntwo: *v\n"
    loaded = yamlload.load_text(text)
    assert loaded.data["two"] == {"a": 1}
    assert loaded.aliases >= 1


def test_cycle_is_noted_not_crashed():
    loaded = yamlload.load_text("a: &x\n  - *x\n")
    assert any("순환" in note for note in loaded.notes)


def test_multi_document_counted():
    loaded = yamlload.load_text("a: 1\n---\nb: 2\n")
    assert loaded.documents == 2
    assert loaded.data == {"a": 1}


def test_empty_text():
    loaded = yamlload.load_text("")
    assert loaded.data is None
    assert loaded.documents == 0


def test_only_comments():
    loaded = yamlload.load_text("# nothing here\n")
    assert loaded.data is None


def test_bad_yaml_raises_with_line():
    with pytest.raises(yamlload.YamlError) as info:
        yamlload.load_text("on: [push\n")
    assert "줄" in str(info.value)


def test_integer_and_null():
    loaded = yamlload.load_text("a: 15\nb: null\nc: 3.5\n")
    assert loaded.data == {"a": 15, "b": None, "c": 3.5}


def test_inline_map():
    loaded = yamlload.load_text("permissions: {contents: read}\n")
    assert loaded.data["permissions"] == {"contents": "read"}


def test_quoted_key_is_still_on():
    loaded = yamlload.load_text('"on": push\n')
    assert loaded.data == {"on": "push"}


def test_load_file(tmp_path):
    path = tmp_path / "a.yml"
    path.write_text("on: push\n", encoding="utf-8")
    loaded, text = yamlload.load_file(path)
    assert loaded.data == {"on": "push"}
    assert text == "on: push\n"


def test_path_key_format():
    assert yamlload.path_key(("jobs", "build", "steps", 0, "run")) == "jobs.build.steps[0].run"
    assert yamlload.path_key(()) == ""


def test_windows_newlines():
    loaded = yamlload.load_text("on: push\r\njobs: {}\r\n")
    assert loaded.data["on"] == "push"


def test_tab_indentation_error_is_reported():
    with pytest.raises(yamlload.YamlError):
        yamlload.load_text("jobs:\n\ta: 1\n")
