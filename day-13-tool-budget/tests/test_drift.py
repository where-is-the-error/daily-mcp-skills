"""응답 대조 — 스펙 스키마와 실제 값의 어긋남."""

from __future__ import annotations

import json

import pytest

from conftest import operation, response
from tool_budget import drift, spec


SCHEMA = {
    "type": "object",
    "required": ["id", "name"],
    "additionalProperties": False,
    "properties": {
        "id": {"type": "integer"},
        "name": {"type": "string"},
        "state": {"type": "string", "enum": ["open", "closed"]},
        "note": {"type": "string", "nullable": True},
        "tags": {"type": "array", "items": {"type": "string"}},
    },
}


def run(schema: dict, payload) -> drift.DriftResult:
    return drift.validate(schema, payload)


def rules_of(result) -> list[str]:
    return [f.rule for f in result.findings]


class TestBasic:
    def test_valid_is_clean(self):
        result = run(SCHEMA, {"id": 1, "name": "a", "state": "open", "tags": ["x"]})
        assert result.clean is True
        assert result.nodes > 0

    def test_missing_required(self):
        result = run(SCHEMA, {"id": 1})
        assert "response-missing-required" in rules_of(result)

    def test_type_mismatch(self):
        result = run(SCHEMA, {"id": "1", "name": "a"})
        assert "response-type-mismatch" in rules_of(result)

    def test_enum_violation(self):
        result = run(SCHEMA, {"id": 1, "name": "a", "state": "maybe"})
        assert "response-enum-violation" in rules_of(result)

    def test_undeclared_field(self):
        result = run(SCHEMA, {"id": 1, "name": "a", "extra": True})
        assert "response-undeclared-field" in rules_of(result)

    def test_null_not_nullable(self):
        result = run(SCHEMA, {"id": 1, "name": None})
        assert "response-null-not-nullable" in rules_of(result)

    def test_nullable_allows_null(self):
        result = run(SCHEMA, {"id": 1, "name": "a", "note": None})
        assert result.clean is True

    def test_null_in_enum_is_null_not_enum(self):
        result = run(SCHEMA, {"id": 1, "name": "a", "state": None})
        assert "response-null-not-nullable" in rules_of(result)
        assert "response-enum-violation" not in rules_of(result)

    def test_array_items_checked(self):
        result = run(SCHEMA, {"id": 1, "name": "a", "tags": ["x", 3]})
        assert "response-type-mismatch" in rules_of(result)

    def test_array_of_objects(self):
        schema = {"type": "array", "items": {"type": "object", "required": ["id"],
                                             "properties": {"id": {"type": "integer"}}}}
        result = run(schema, [{"id": 1}, {"x": 2}])
        assert "response-missing-required" in rules_of(result)

    def test_path_in_evidence(self):
        result = run(SCHEMA, {"id": 1, "name": "a", "extra": 1})
        assert any("/extra" in f.evidence for f in result.findings)

    def test_evidence_truncated(self):
        result = run({"type": "object", "properties": {"x": {"type": "string", "maxLength": 2}}},
                     {"x": "가" * 50})
        assert all(len(f.evidence) < 400 for f in result.findings)

    def test_many_errors_capped(self):
        schema = {"type": "object", "required": [f"k{i}" for i in range(80)],
                  "properties": {f"k{i}": {"type": "string"} for i in range(80)}}
        result = run(schema, {})
        assert len(result.findings) <= 40

    def test_duplicates_removed(self):
        schema = {"type": "object", "required": ["a"], "properties": {"a": {"type": "integer"}}}
        result = run(schema, {})
        assert len({(f.rule, f.evidence) for f in result.findings}) == len(result.findings)


class TestConversion:
    def test_nullable_to_type_union(self):
        fixed = drift.to_jsonschema({"type": "string", "nullable": True})
        assert fixed["type"] == ["string", "null"]
        assert "nullable" not in fixed

    def test_nullable_any_type(self):
        fixed = drift.to_jsonschema({"nullable": True})
        assert "null" in fixed["type"]

    def test_example_removed(self):
        assert "example" not in drift.to_jsonschema({"type": "string", "example": "x"})

    def test_exclusive_minimum_boolean(self):
        fixed = drift.to_jsonschema({"type": "integer", "minimum": 0, "exclusiveMinimum": True})
        assert fixed["exclusiveMinimum"] == 0
        assert "minimum" not in fixed

    def test_exclusive_minimum_false_dropped(self):
        fixed = drift.to_jsonschema({"type": "integer", "minimum": 0, "exclusiveMinimum": False})
        assert "exclusiveMinimum" not in fixed
        assert fixed["minimum"] == 0

    def test_nested_properties_converted(self):
        fixed = drift.to_jsonschema({"type": "object", "properties": {"a": {"type": "string", "nullable": True}}})
        assert fixed["properties"]["a"]["type"] == ["string", "null"]

    def test_items_converted(self):
        fixed = drift.to_jsonschema({"type": "array", "items": {"type": "string", "nullable": True}})
        assert fixed["items"]["type"] == ["string", "null"]

    def test_oneof_kept(self):
        fixed = drift.to_jsonschema({"oneOf": [{"type": "string"}, {"type": "integer"}]})
        assert len(fixed["oneOf"]) == 2

    def test_non_dict_returned(self):
        assert drift.to_jsonschema("x") == "x"


class TestAgainst:
    def _spec(self) -> str:
        return json.dumps({
            "openapi": "3.0.3", "info": {"title": "T", "version": "1"},
            "components": {"schemas": {"Item": {
                "type": "object", "required": ["id"],
                "properties": {"id": {"type": "integer"}, "state": {
                    "type": "string", "enum": ["open", "closed"]}}}}},
            "paths": {"/items/{id}": {"get": {"operationId": "getItem", "responses": {
                "200": {"description": "ok", "content": {"application/json": {
                    "schema": {"$ref": "#/components/schemas/Item"}}}},
                "404": {"description": "missing"}}}}},
        })

    def test_resolves_schema_from_spec(self):
        shield = spec.load(self._spec())
        result = drift.against(shield, "get_item", '{"id": "x"}')
        assert rules_of(result) == ["response-type-mismatch"]

    def test_status_selection(self):
        shield = spec.load(self._spec())
        result = drift.against(shield, "GET /items/{id}", '{"id": 1}', status="200")
        assert result.status == "200"
        assert result.clean

    def test_operation_set(self):
        shield = spec.load(self._spec())
        result = drift.against(shield, "getItem", "{}")
        assert result.operation == "GET /items/{id}"

    def test_no_schema_raises(self):
        shield = spec.load(self._spec())
        with pytest.raises(ValueError):
            drift.against(shield, "getItem", "{}", status="404")

    def test_bad_json_raises(self):
        shield = spec.load(self._spec())
        with pytest.raises(ValueError):
            drift.against(shield, "getItem", "{bad")

    def test_unknown_operation_raises(self):
        shield = spec.load(self._spec())
        with pytest.raises(KeyError):
            drift.against(shield, "nope", "{}")

    def test_matched_fields_never_negative(self):
        result = drift.DriftResult(findings=())
        assert drift.matched_fields(result) >= 0


class TestReport:
    def test_drift_lines_clean(self):
        from tool_budget import report

        result = drift.validate(SCHEMA, {"id": 1, "name": "a"})
        result.operation = "GET /x"
        result.status = "200"
        text = report.drift_lines(result)
        assert "어긋난 자리가 없습니다" in text
        assert "판정하지 않습니다" in text

    def test_drift_lines_with_findings(self):
        from tool_budget import report

        result = drift.validate(SCHEMA, {"id": "x"})
        text = report.drift_lines(result)
        assert "어긋난 자리" in text
        assert "필수 필드" in text or "타입" in text
