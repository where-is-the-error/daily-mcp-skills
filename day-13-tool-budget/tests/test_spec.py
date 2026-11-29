"""스펙 읽기 — 형식·$ref·파라미터·응답·보안."""

from __future__ import annotations

import json

import pytest

from conftest import body, make, operation, param, response
from tool_budget import spec


class TestFormats:
    def test_openapi_30(self):
        shield = spec.load(make({"/items": {"get": operation("list_items")}}))
        assert shield.flavor == "openapi 3.0.3"
        assert shield.title == "Test API"
        assert shield.version == "1.0.0"

    def test_openapi_31_type_array(self):
        text = json.dumps({
            "openapi": "3.1.0", "info": {"title": "T", "version": "1"},
            "paths": {"/x": {"get": {"operationId": "getX", "responses": {"200": {
                "description": "ok", "content": {"application/json": {"schema": {
                    "type": "object", "properties": {"id": {"type": ["string", "null"]}}}}}}}}}},
        })
        shield = spec.load(text)
        assert shield.flavor == "openapi 3.1.0"
        assert shield.operations[0].success_schema()["properties"]["id"]["type"] == ["string", "null"]

    def test_swagger_20(self):
        text = json.dumps({
            "swagger": "2.0", "info": {"title": "S", "version": "1"}, "host": "api.test", "basePath": "/v1",
            "paths": {"/pets": {"get": {"operationId": "listPets", "responses": {
                "200": {"description": "ok", "schema": {"type": "array", "items": {"type": "object"}}}}}}},
        })
        shield = spec.load(text)
        assert shield.flavor == "swagger 2.0"
        assert shield.servers == ("https://api.test/v1",)
        assert shield.operations[0].success_schema()["type"] == "array"

    def test_swagger_body_parameter(self):
        text = json.dumps({
            "swagger": "2.0", "info": {"title": "S", "version": "1"},
            "paths": {"/pets": {"post": {"operationId": "createPet", "parameters": [
                {"name": "payload", "in": "body", "required": True,
                 "schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}}],
                "responses": {"201": {"description": "made"}}}}},
        })
        shield = spec.load(text)
        body_ = shield.operations[0].body
        assert body_ is not None
        assert body_.required is True
        assert [p.name for p in body_.properties] == ["name"]
        assert body_.properties[0].required is True

    def test_yaml(self):
        text = """
openapi: 3.0.3
info: {title: Y, version: '1'}
paths:
  /items:
    get:
      operationId: listItems
      responses:
        '200': {description: ok}
"""
        shield = spec.load(text)
        assert shield.title == "Y"
        assert shield.operations[0].operation_id == "list_items"

    def test_unknown_flavor_with_paths(self):
        shield = spec.load(json.dumps({"paths": {"/x": {"get": {"operationId": "x", "responses": {}}}}}))
        assert shield.flavor.startswith("unknown")

    def test_bad_json_raises(self):
        with pytest.raises(spec.SpecError):
            spec.load("{not json")

    def test_non_object_raises(self):
        with pytest.raises(spec.SpecError):
            spec.load("[1,2,3]")

    def test_empty_raises(self):
        with pytest.raises(spec.SpecError):
            spec.load("   ")

    def test_no_paths_raises(self):
        with pytest.raises(spec.SpecError):
            spec.load(json.dumps({"openapi": "3.0.3", "info": {"title": "x"}}))

    def test_no_operations_raises(self):
        with pytest.raises(spec.SpecError):
            spec.load(json.dumps({"openapi": "3.0.3", "paths": {"/x": {"parameters": []}}}))

    def test_bad_yaml_raises(self):
        with pytest.raises(spec.SpecError):
            spec.load("openapi: [\n  bad")


class TestRefs:
    def test_schema_ref(self):
        text = json.dumps({
            "openapi": "3.0.3", "info": {"title": "R", "version": "1"},
            "components": {"schemas": {"Item": {"type": "object", "properties": {"id": {"type": "string"}}}}},
            "paths": {"/items": {"get": {"operationId": "listItems", "responses": {"200": {
                "description": "ok", "content": {"application/json": {"schema": {
                    "type": "array", "items": {"$ref": "#/components/schemas/Item"}}}}}}}}},
        })
        shield = spec.load(text)
        assert shield.operations[0].success_schema()["items"]["properties"]["id"]["type"] == "string"

    def test_param_ref(self):
        text = json.dumps({
            "openapi": "3.0.3", "info": {"title": "R", "version": "1"},
            "components": {"parameters": {"ItemId": {"name": "itemId", "in": "path", "required": True,
                                                      "schema": {"type": "string"}}}},
            "paths": {"/items/{itemId}": {"get": {"operationId": "getItem",
                                                  "parameters": [{"$ref": "#/components/parameters/ItemId"}],
                                                  "responses": {"200": {"description": "ok"}}}}},
        })
        shield = spec.load(text)
        assert [p.name for p in shield.operations[0].params] == ["itemId"]

    def test_path_level_parameters_merge(self):
        text = json.dumps({
            "openapi": "3.0.3", "info": {"title": "R", "version": "1"},
            "paths": {"/items/{id}": {
                "parameters": [param("id", "path", required=True)],
                "get": {"operationId": "getItem", "parameters": [param("fields", "query")],
                        "responses": {"200": {"description": "ok"}}}}},
        })
        shield = spec.load(text)
        names = {p.name for p in shield.operations[0].params}
        assert names == {"id", "fields"}

    def test_allof_merge(self):
        text = json.dumps({
            "openapi": "3.0.3", "info": {"title": "R", "version": "1"},
            "components": {"schemas": {
                "Base": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
                "Item": {"allOf": [{"$ref": "#/components/schemas/Base"},
                                   {"type": "object", "properties": {"name": {"type": "string"}},
                                    "required": ["name"]}]}}},
            "paths": {"/i": {"get": {"operationId": "getI", "responses": {"200": {
                "description": "ok", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Item"}}}}}}}},
        })
        schema = spec.load(text).operations[0].success_schema()
        assert set(schema["properties"]) == {"id", "name"}
        assert set(schema["required"]) == {"id", "name"}

    def test_cycle_is_cut_and_reported(self):
        text = json.dumps({
            "openapi": "3.0.3", "info": {"title": "R", "version": "1"},
            "components": {"schemas": {"Node": {"type": "object", "properties": {
                "child": {"$ref": "#/components/schemas/Node"}}}}},
            "paths": {"/n": {"get": {"operationId": "getN", "responses": {"200": {
                "description": "ok", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Node"}}}}}}}},
        })
        shield = spec.load(text)
        assert any("순환" in w for w in shield.warnings)

    def test_external_ref_is_reported(self):
        text = json.dumps({
            "openapi": "3.0.3", "info": {"title": "R", "version": "1"},
            "paths": {"/x": {"get": {"operationId": "getX", "responses": {"200": {
                "description": "ok", "content": {"application/json": {"schema": {"$ref": "other.yaml#/X"}}}}}}}},
        })
        shield = spec.load(text)
        assert any("외부 $ref" in w for w in shield.warnings)

    def test_missing_ref_reported(self):
        text = json.dumps({
            "openapi": "3.0.3", "info": {"title": "R", "version": "1"},
            "paths": {"/x": {"get": {"operationId": "getX", "responses": {"200": {
                "description": "ok", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Nope"}}}}}}}},
        })
        assert any("찾지 못했습니다" in w for w in spec.load(text).warnings)

    def test_ref_siblings_merge(self):
        text = json.dumps({
            "openapi": "3.0.3", "info": {"title": "R", "version": "1"},
            "components": {"schemas": {"A": {"type": "object", "properties": {"a": {"type": "string"}},
                                             "description": "원본"}}},
            "paths": {"/x": {"get": {"operationId": "getX", "responses": {"200": {
                "description": "ok", "content": {"application/json": {"schema": {
                    "$ref": "#/components/schemas/A", "description": "바뀜"}}}}}}}},
        })
        assert spec.load(text).operations[0].success_schema()["description"] == "바뀜"


class TestOperations:
    def test_operation_id_derived_from_path(self):
        text = make({"/pets/{petId}/toys": {"get": {"summary": "toys", "responses": {"200": response()}}}})
        shield = spec.load(text)
        assert shield.operations[0].operation_id == "get_pets_pet_id_toys"

    def test_operation_id_from_operation_id(self):
        shield = spec.load(make({"/pets": {"get": operation("ListAllPets")}}))
        assert shield.operations[0].operation_id == "list_all_pets"

    def test_path_params(self):
        shield = spec.load(make({"/repos/{owner}/{repo}/issues": {"get": operation("listIssues")}}))
        assert shield.operations[0].path_params == ("owner", "repo")

    def test_path_params_empty(self):
        shield = spec.load(make({"/repos": {"get": operation("listRepos")}}))
        assert shield.operations[0].path_params == ()

    def test_key_and_method_upper(self):
        shield = spec.load(make({"/a": {"delete": operation("deleteA")}}))
        op = shield.operations[0]
        assert op.key == "DELETE /a"
        assert op.method == "delete"

    def test_is_destructive(self):
        shield = spec.load(make({"/a/{id}": {"delete": operation("deleteA")}}))
        assert shield.operations[0].is_destructive() is True

    def test_is_read(self):
        shield = spec.load(make({"/a": {"get": operation("listA")}}))
        assert shield.operations[0].is_read() is True

    def test_search_is_read(self):
        text = make({"/search": {"post": operation("searchThings")}})
        assert spec.load(text).operations[0].is_read() is True

    def test_response_selection_by_status(self):
        text = make({"/a": {"get": operation("getA", responses={
            "200": response("200", {"type": "object"}),
            "404": response("404", {"type": "string"})})}})
        op = spec.load(text).operations[0]
        assert op.response("404").status == "404"
        assert op.response().status == "200"

    def test_response_falls_back_to_first(self):
        text = make({"/a": {"get": operation("getA", responses={"204": response("204")})}})
        assert spec.load(text).operations[0].response("999").status == "204"

    def test_success_schema_none_when_empty(self):
        text = make({"/a": {"get": operation("getA", responses={"204": response("204")})}})
        assert spec.load(text).operations[0].success_schema() is None

    def test_errors(self):
        text = make({"/a": {"get": operation("getA", responses={
            "200": response(), "400": response("400"), "503": response("503")})}})
        assert [e.status for e in spec.load(text).operations[0].errors()] == ["400", "503"]

    def test_tags_and_grouping(self):
        text = make({"/a": {"get": operation("getA", tags=("alpha",))},
                     "/b": {"get": operation("getB", tags=("beta",))}})
        assert set(spec.load(text).operations_by_tag()) == {"alpha", "beta"}

    def test_no_tags_default_group(self):
        text = make({"/a": {"get": operation("getA", tags=())}})
        assert "default" in spec.load(text).operations_by_tag()

    def test_security_inherited(self):
        shield = spec.load(make({"/a": {"get": operation("getA")}}))
        assert shield.operations[0].security == ("bearer",)
        assert shield.security_schemes == ("bearer",)

    def test_security_override(self):
        text = json.dumps({
            "openapi": "3.0.3", "info": {"title": "T", "version": "1"},
            "components": {"securitySchemes": {"a": {"type": "http"}, "b": {"type": "http"}}},
            "security": [{"a": []}],
            "paths": {"/x": {"get": {"operationId": "getX", "security": [{"b": []}],
                                     "responses": {"200": {"description": "ok"}}}}},
        })
        assert spec.load(text).operations[0].security == ("b",)

    def test_get_by_operation_id(self):
        shield = spec.load(make({"/a": {"get": operation("getA")}}))
        assert shield.get("get_a").operation_id == "get_a"

    def test_get_by_key_case_insensitive(self):
        shield = spec.load(make({"/a": {"get": operation("getA")}}))
        assert shield.get("get /A").operation_id == "get_a"

    def test_get_by_original_operation_id_with_slash(self):
        text = json.dumps({
            "openapi": "3.0.3", "info": {"title": "T", "version": "1"},
            "paths": {"/repos/{owner}": {"get": {"operationId": "repos/get",
                                                 "responses": {"200": {"description": "ok"}}}}},
        })
        assert spec.load(text).get("repos/get").path == "/repos/{owner}"

    def test_get_missing_raises(self):
        shield = spec.load(make({"/a": {"get": operation("getA")}}))
        with pytest.raises(KeyError):
            shield.get("nope")

    def test_deprecated_flag(self):
        shield = spec.load(make({"/a": {"get": operation("getA", deprecated=True)}}))
        assert shield.operations[0].deprecated is True

    def test_body_depth(self):
        schema = {"type": "object", "properties": {"a": {"type": "object", "properties": {
            "b": {"type": "object", "properties": {"c": {"type": "object",
                                                          "properties": {"d": {"type": "string"}}}}}}}}}
        text = make({"/a": {"post": operation("createA", body=body(schema=schema))}})
        assert spec.load(text).operations[0].body.depth >= 3

    def test_multiple_content_types_pick_json(self):
        text = make({"/a": {"post": operation("createA", body={
            "content": {"text/plain": {"schema": {"type": "string"}},
                        "application/json": {"schema": {"type": "object"}}},
            "required": True})}})
        assert spec.load(text).operations[0].body.content_type == "application/json"

    def test_load_path(self, tmp_path):
        path = tmp_path / "spec.json"
        path.write_text(make({"/a": {"get": operation("getA")}}), encoding="utf-8")
        shield = spec.load_path(path)
        assert shield.source == "spec.json"
        assert len(shield.operations) == 1


class TestNaming:
    def test_snake_camel(self):
        assert spec.snake("listAllPets") == "list_all_pets"

    def test_snake_punctuation(self):
        assert spec.snake("repos/get-issues") == "repos_get_issues"

    def test_snake_korean_kept(self):
        assert spec.snake("목록") == "목록"

    def test_snake_collapses(self):
        assert spec.snake("a___b") == "a_b"

    def test_derive_name_fallback(self):
        assert spec.derive_name("get", "/pets/{id}", "") == "get_pets_id"
