"""비밀 저장소의 키 목록 — 값이 오면 거부한다."""

from __future__ import annotations

from env_guard.store import parse_store, store_environments, strip_values


def test_json_string_keys():
    layer = parse_store('{"source":"infisical","environment":"prod","keys":["A","B"]}')
    assert layer.keys() == {"A", "B"}
    assert layer.meta["sources"][0]["environment"] == "prod"


def test_json_object_keys_with_paths():
    layer = parse_store(json_text := '{"keys":[{"key":"A","folder":"/x"},{"key":"B"}]}')
    assert layer.keys() == {"A", "B"}
    assert layer.get("A").source == "/x"
    assert not layer.meta.get("has_values")
    assert json_text


def test_json_dict_form():
    layer = parse_store('{"keys":{"A":"v1","B":"v2"}}')
    assert layer.keys() == {"A", "B"}
    assert layer.meta["has_values"] is True


def test_json_value_field_sets_flag():
    layer = parse_store('{"keys":[{"key":"A","value":"secret"}]}')
    assert layer.meta["has_values"] is True
    assert layer.get("A").has("has-value")


def test_empty_value_is_not_a_leak():
    layer = parse_store('{"keys":[{"key":"A","value":""}]}')
    assert not layer.meta.get("has_values")


def test_text_key_list():
    layer = parse_store("# source=infisical environment=production folder=/shop\nDATABASE_URL\nSTRIPE_KEY\n")
    assert layer.keys() == {"DATABASE_URL", "STRIPE_KEY"}
    assert layer.meta["sources"][0]["environment"] == "production"
    assert layer.meta["sources"][0]["folder"] == "/shop"


def test_text_with_values_sets_flag():
    layer = parse_store("A=secret\nB=\n")
    assert layer.meta["has_values"] is True
    assert not layer.get("B").has("has-value")


def test_invalid_json():
    layer = parse_store("{nope")
    assert layer.meta["parse_error"] is True


def test_empty_text():
    assert parse_store("").entries == []


def test_strip_values():
    layer = parse_store("A=secret\n")
    strip_values(layer)
    assert layer.get("A").value is None


def test_store_environments():
    layer = parse_store('{"environment":"production","keys":[{"key":"A","environment":"staging"}]}')
    assert store_environments(layer) == {"production", "staging"}


def test_list_of_documents():
    layer = parse_store('[{"environment":"production","keys":["A"]},{"environment":"staging","keys":["B"]}]')
    assert layer.keys() == {"A", "B"}
    assert len(layer.meta["sources"]) == 2


def test_vault_style_path():
    layer = parse_store('{"source":"vault","path":"secret/data/shop","keys":["DB_URL"]}')
    assert layer.meta["sources"][0]["folder"] == "secret/data/shop"
