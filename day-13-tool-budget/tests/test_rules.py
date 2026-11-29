"""규칙 45종 — 걸리는 경우와, 문제가 아닌 경우.

모든 테스트는 규칙 하나의 id 로 걸러 본다. 같은 스펙에서 다른 규칙이 함께 걸려도 상관없다.
"""

from __future__ import annotations

import json

import pytest

from conftest import body, find, make, operation, param, response
from tool_budget import rules


def op(opid="getA", **kwargs):
    return operation(opid, **kwargs)


class TestSurfaceRules:
    def test_tool_count_over_budget(self):
        paths = {f"/a{i}": {"get": op(f"getA{i}")} for i in range(10)}
        assert find("tool-count-over-budget", make(paths), budget_tools=5)

    def test_tool_count_over_budget_ok(self):
        paths = {f"/a{i}": {"get": op(f"getA{i}")} for i in range(3)}
        assert not find("tool-count-over-budget", make(paths), budget_tools=5)

    def test_tool_count_extreme(self):
        paths = {f"/a{i}": {"get": op(f"getA{i}")} for i in range(160)}
        assert find("tool-count-extreme", make(paths))

    def test_tool_count_extreme_ok(self):
        paths = {f"/a{i}": {"get": op(f"getA{i}")} for i in range(30)}
        assert not find("tool-count-extreme", make(paths))

    def test_context_cost_over_budget(self):
        assert find("context-cost-over-budget", make({"/a": {"get": op()}}), budget_tokens=1)

    def test_context_cost_over_budget_ok(self):
        assert not find("context-cost-over-budget", make({"/a": {"get": op()}}), budget_tokens=100_000)

    def test_context_cost_dominates(self):
        paths = {f"/a{i}": {"get": op(f"getA{i}", description="가" * 3000)} for i in range(50)}
        assert find("context-cost-dominates", make(paths))

    def test_context_cost_dominates_ok(self):
        assert not find("context-cost-dominates", make({"/a": {"get": op()}}))

    def test_every_endpoint_exposed(self):
        paths = {f"/a{i}": {"get": op(f"getA{i}")} for i in range(30)}
        assert find("every-endpoint-exposed", make(paths))

    def test_every_endpoint_exposed_ok_small(self):
        paths = {f"/a{i}": {"get": op(f"getA{i}")} for i in range(5)}
        assert not find("every-endpoint-exposed", make(paths))

    def test_description_empty(self):
        text = json.dumps({"openapi": "3.0.3", "info": {"title": "T", "version": "1"},
                           "paths": {"/a": {"get": {"operationId": "getA",
                                                    "responses": {"200": {"description": "ok"}}}}}})
        assert find("description-empty", text)

    def test_description_empty_ok(self):
        assert not find("description-empty", make({"/a": {"get": op(summary="Get A")}}))

    def test_description_too_long(self):
        assert find("description-too-long", make({"/a": {"get": op(description="나" * 1300)}}))

    def test_description_too_long_ok(self):
        assert not find("description-too-long", make({"/a": {"get": op(description="짧은 설명")}}))

    def test_description_only_summary(self):
        paths = {f"/a{i}": {"get": op(f"getA{i}")} for i in range(6)}
        assert find("description-only-summary", make(paths))

    def test_description_only_summary_ok(self):
        paths = {f"/a{i}": {"get": op(f"getA{i}", description="자세한 설명 " + str(i))} for i in range(6)}
        assert not find("description-only-summary", make(paths))

    def test_param_count_explosion(self):
        params = [param(f"p{i}", "query") for i in range(13)]
        assert find("param-count-explosion", make({"/a": {"get": op(params=params)}}))

    def test_param_count_explosion_ok(self):
        params = [param(f"p{i}", "query") for i in range(5)]
        assert not find("param-count-explosion", make({"/a": {"get": op(params=params)}}))

    def test_schema_depth_over(self):
        schema = {"type": "object", "properties": {"a": {"type": "object", "properties": {
            "b": {"type": "object", "properties": {"c": {"type": "object",
                                                          "properties": {"d": {"type": "string"}}}}}}}}}
        assert find("schema-depth-over", make({"/a": {"post": op(body=body(schema=schema))}}))

    def test_schema_depth_ok(self):
        assert not find("schema-depth-over", make({"/a": {"post": op(body=body({"n": {"type": "string"}}, ["n"]))}}))

    def test_freeform_object_param(self):
        schema = {"type": "object", "properties": {"meta": {"type": "object"}}}
        assert find("freeform-object-param", make({"/a": {"post": op(body=body(schema=schema))}}))

    def test_freeform_object_ok(self):
        schema = {"type": "object", "properties": {"meta": {"type": "object",
                                                             "properties": {"x": {"type": "string"}}}}}
        assert not find("freeform-object-param", make({"/a": {"post": op(body=body(schema=schema))}}))

    def test_unbounded_array_param(self):
        assert find("unbounded-array-param", make({"/a": {"get": op(params=[param("ids", "query", type="array")])}}))

    def test_unbounded_array_param_ok(self):
        params = [param("ids", "query", type="array", maxItems=50)]
        assert not find("unbounded-array-param", make({"/a": {"get": op(params=params)}}))

    def test_required_everything(self):
        params = [param(f"p{i}", "query", required=True) for i in range(4)]
        assert find("required-everything", make({"/a": {"get": op(params=params)}}))

    def test_required_everything_ok(self):
        params = [param(f"p{i}", "query", required=(i == 0)) for i in range(4)]
        assert not find("required-everything", make({"/a": {"get": op(params=params)}}))

    def test_boolean_flags(self):
        params = [param("a", "query", type="boolean"), param("b", "query", type="boolean")]
        assert find("boolean-flag-param", make({"/a": {"get": op(params=params)}}))

    def test_boolean_flags_ok(self):
        assert not find("boolean-flag-param", make({"/a": {"get": op(params=[param("a", "query", type="boolean")])}}))

    def test_enum_undocumented(self):
        params = [param("state", "query", enum=[f"v{i}" for i in range(6)])]
        assert find("enum-undocumented", make({"/a": {"get": op(params=params)}}))

    def test_enum_documented_ok(self):
        params = [param("state", "query", desc="상태 값", enum=[f"v{i}" for i in range(6)])]
        assert not find("enum-undocumented", make({"/a": {"get": op(params=params)}}))

    def test_default_hidden(self):
        params = [param("n", "query", type="integer", desc="개수", default=10)]
        assert find("default-hidden", make({"/a": {"get": op(params=params)}}))

    def test_default_shown_ok(self):
        params = [param("n", "query", type="integer", desc="개수 (기본 10)", default=10)]
        assert not find("default-hidden", make({"/a": {"get": op(params=params)}}))


class TestNameRules:
    def test_tool_name_collision(self):
        text = make({"/a": {"get": op("listItems")}, "/b": {"get": op("list-items")}})
        assert find("tool-name-collision", text)

    def test_tool_name_collision_ok(self):
        text = make({"/a": {"get": op("listItems")}, "/b": {"get": op("listUsers")}})
        assert not find("tool-name-collision", text)

    def test_tool_name_too_long(self):
        text = make({"/a": {"get": op("get" + "X" * 70)}})
        assert find("tool-name-too-long", text)

    def test_tool_name_too_long_ok(self):
        assert not find("tool-name-too-long", make({"/a": {"get": op("getA")}}))

    def test_tool_name_vague(self):
        text = json.dumps({"openapi": "3.0.3", "info": {"title": "T", "version": "1"},
                           "paths": {"/a": {"get": {"operationId": "get",
                                                    "responses": {"200": {"description": "ok"}}}}}})
        assert find("tool-name-vague", text)

    def test_tool_name_vague_ok(self):
        assert not find("tool-name-vague", make({"/a": {"get": op("getItem")}}))

    def test_tool_name_versioned(self):
        assert find("tool-name-versioned", make({"/a": {"get": op("listV2Items")}}))

    def test_tool_name_versioned_ok(self):
        assert not find("tool-name-versioned", make({"/a": {"get": op("listItems")}}))

    def test_path_param_undeclared(self):
        assert find("path-param-undeclared", make({"/a/{itemId}": {"get": op("getItem")}}))

    def test_path_param_declared_ok(self):
        text = make({"/a/{itemId}": {"get": op("getItem", params=[param("itemId", "path", required=True)])}})
        assert not find("path-param-undeclared", text)

    def test_path_verb(self):
        assert find("path-verb", make({"/getUsers": {"get": op("getUsers")}}))

    def test_path_verb_ok(self):
        assert not find("path-verb", make({"/users": {"get": op("listUsers")}}))

    def test_deep_path(self):
        assert find("deep-path", make({"/a/b/c/d/e/f": {"get": op("getF")}}))

    def test_deep_path_ok(self):
        assert not find("deep-path", make({"/a/b/c": {"get": op("getC")}}))


class TestDuplicateRules:
    def test_duplicate_operation(self):
        text = make({"/Items": {"get": op("getUpper")}, "/items": {"get": op("getLower")}})
        assert find("duplicate-operation", text)

    def test_duplicate_operation_ok(self):
        assert not find("duplicate-operation", make({"/items": {"get": op("getItems")}}))

    def test_near_duplicate_tools(self):
        text = make({"/a": {"get": op("updateItem", summary="Update an item")},
                     "/b": {"get": op("updateItem", summary="Update an item")}})
        found = find("near-duplicate-tools", text)
        assert found, "이름과 설명이 같은 두 툴은 걸려야 한다"

    def test_near_duplicate_ok(self):
        text = make({"/a": {"get": op("getItem", summary="Get one item")},
                     "/b": {"post": op("createInvoice", summary="Create an invoice")}})
        assert not find("near-duplicate-tools", text)

    def test_version_alias(self):
        assert find("version-alias", make({"/v1/items": {"get": op("listV1")},
                                           "/v2/items": {"get": op("listV2")}}))

    def test_version_alias_ok(self):
        assert not find("version-alias", make({"/v1/items": {"get": op("listItems")}}))

    def test_crud_overexposure(self):
        paths = {"/items": {"get": op("listItems"), "post": op("createItem")},
                 "/items/{id}": {"get": op("getItem", params=[param("id", "path", required=True)]),
                                 "put": op("replaceItem", params=[param("id", "path", required=True)]),
                                 "patch": op("updateItem", params=[param("id", "path", required=True)]),
                                 "delete": op("deleteItem", params=[param("id", "path", required=True)])}}
        assert find("crud-overexposure", make(paths))

    def test_crud_overexposure_ok(self):
        paths = {"/items": {"get": op("listItems")},
                 "/items/{id}": {"get": op("getItem", params=[param("id", "path", required=True)])}}
        assert not find("crud-overexposure", make(paths))

    def test_list_search_overlap(self):
        paths = {"/reports": {"get": op("listReports")},
                 "/reports/search": {"get": op("searchReports", params=[param("q", "query")])}}
        assert find("list-search-overlap", make(paths))

    def test_list_search_overlap_ok(self):
        assert not find("list-search-overlap", make({"/reports": {"get": op("listReports")}}))

    def test_deprecated_exposed(self):
        assert find("deprecated-exposed", make({"/a": {"get": op(deprecated=True)}}))

    def test_deprecated_ok(self):
        assert not find("deprecated-exposed", make({"/a": {"get": op()}}))

    def test_no_tags(self):
        paths = {f"/a{i}": {"get": op(f"getA{i}", tags=())} for i in range(6)}
        assert find("no-tags", make(paths))

    def test_no_tags_ok(self):
        assert not find("no-tags", make({"/a": {"get": op()}}))


class TestContractRules:
    def test_no_error_schema(self):
        text = make({"/a": {"get": op(responses={"200": response("200", {"type": "object"})})}}, errors=False)
        assert find("no-error-schema", text)

    def test_no_error_schema_ok(self):
        assert not find("no-error-schema", make({"/a": {"get": op()}}))

    def test_no_4xx_at_all(self):
        assert find("no-4xx-at-all", make({"/a": {"get": op()}}, errors=False))

    def test_no_4xx_ok(self):
        assert not find("no-4xx-at-all", make({"/a": {"get": op()}}))

    def test_auth_undeclared(self):
        text = make({"/a": {"post": op("createA", body=body({"n": {"type": "string"}}, ["n"]))}}, security=False)
        assert find("auth-undeclared", text)

    def test_auth_ok(self):
        text = make({"/a": {"post": op("createA", body=body({"n": {"type": "string"}}, ["n"]))}})
        assert not find("auth-undeclared", text)

    def test_destructive_without_warning(self):
        assert find("destructive-without-warning", make({"/a": {"delete": op("purgeA", summary="Purge")}}))

    def test_destructive_with_warning_ok(self):
        text = make({"/a": {"delete": op("deleteA", summary="Delete A",
                                         description="되돌릴 수 없다")}})
        assert not find("destructive-without-warning", text)

    def test_no_pagination(self):
        text = make({"/a": {"get": op(responses={"200": response("200", {"type": "array", "items": {}})})}})
        assert find("no-pagination", text)

    def test_pagination_ok(self):
        text = make({"/a": {"get": op(params=[param("limit", "query", type="integer")],
                                      responses={"200": response("200", {"type": "array", "items": {}})})}})
        assert not find("no-pagination", text)

    def test_unbounded_response(self):
        text = make({"/a": {"get": op(responses={"200": response("200", {"type": "array", "items": {}})})}})
        assert find("unbounded-response", text)

    def test_unbounded_response_ok(self):
        text = make({"/a": {"get": op(responses={"200": response(
            "200", {"type": "array", "maxItems": 100, "items": {}})})}})
        assert not find("unbounded-response", text)

    def test_body_required_missing(self):
        schema = {"type": "object", "properties": {"n": {"type": "string"}}}
        assert find("body-required-missing", make({"/a": {"post": op(body=body(schema=schema))}}))

    def test_body_required_ok_patch(self):
        schema = {"type": "object", "properties": {"n": {"type": "string"}}}
        assert not find("body-required-missing", make({"/a": {"patch": op(body=body(schema=schema))}}))

    def test_rate_limit_undeclared(self):
        assert find("rate-limit-undeclared", make({"/a": {"get": op()}}))

    def test_rate_limit_ok(self):
        text = make({"/a": {"get": op(responses={"200": response(), "429": response("429")})}})
        assert not find("rate-limit-undeclared", text)

    def test_idempotency_missing(self):
        assert find("idempotency-missing", make({"/a": {"post": op(body=body({"n": {"type": "string"}}, ["n"]))}}))

    def test_idempotency_ok(self):
        text = make({"/a": {"post": op(params=[param("Idempotency-Key", "header", required=True)],
                                       body=body({"n": {"type": "string"}}, ["n"]))}})
        assert not find("idempotency-missing", text)

    def test_error_shape_inconsistent(self):
        shapes = [{"code": {"type": "integer"}, "message": {"type": "string"}},
                  {"error": {"type": "string"}},
                  {"detail": {"type": "string"}}]
        paths = {f"/a{i}": {"get": op(f"getA{i}", responses={
            "200": response(), "400": response("400", {"type": "object", "properties": shape})})}
            for i, shape in enumerate(shapes)}
        assert find("error-shape-inconsistent", make(paths, errors=False))

    def test_error_shape_consistent_ok(self):
        paths = {f"/a{i}": {"get": op(f"getA{i}")} for i in range(4)}
        assert not find("error-shape-inconsistent", make(paths))

    def test_binary_in_json(self):
        text = make({"/a": {"get": op(responses={"200": response("200", {"type": "string", "format": "binary"})})}})
        assert find("binary-in-json", text)

    def test_binary_ok(self):
        assert not find("binary-in-json", make({"/a": {"get": op()}}))

    def test_param_description_missing(self):
        params = [param(f"p{i}", "query") for i in range(4)]
        assert find("param-description-missing", make({"/a": {"get": op(params=params)}}))

    def test_param_description_ok(self):
        params = [param(f"p{i}", "query", desc="설명") for i in range(4)]
        assert not find("param-description-missing", make({"/a": {"get": op(params=params)}}))

    def test_single_value_enum(self):
        assert find("single-value-enum", make({"/a": {"get": op(params=[param("s", "query", enum=["only"])])}}))

    def test_single_value_enum_ok(self):
        assert not find("single-value-enum", make({"/a": {"get": op(params=[param("s", "query", enum=["a", "b"])])}}))

    def test_untyped_param(self):
        text = make({"/a": {"get": op(params=[{"name": "cursor", "in": "query", "description": "커서"}])}})
        assert find("untyped-param", text)

    def test_untyped_param_ok(self):
        assert not find("untyped-param", make({"/a": {"get": op(params=[param("cursor", "query")])}}))

    def test_error_code_in_200(self):
        schema = {"type": "object", "properties": {"success": {"type": "boolean"}}}
        text = make({"/a": {"get": op(responses={"200": response("200", schema)})}}, errors=False)
        assert find("error-code-in-200", text)

    def test_error_code_in_200_ok(self):
        assert not find("error-code-in-200", make({"/a": {"get": op()}}))


class TestCatalog:
    def test_45_rules(self):
        assert rules.counts()["total"] == 45

    def test_every_rule_has_docs(self):
        for rule in rules.RULES:
            assert rule.doc.strip(), rule.id
            assert rule.fine_when.strip(), rule.id
            assert rule.severity in {"block", "warn", "info"}, rule.id

    def test_unique_ids(self):
        ids = [rule.id for rule in rules.RULES]
        assert len(ids) == len(set(ids))

    def test_chapters(self):
        assert set(rules.by_chapter()) == {"표면", "이름", "중복", "계약"}

    def test_counts_by_severity(self):
        counts = rules.counts()
        assert counts["block"] + counts["warn"] + counts["info"] == 45

    def test_get_unknown_raises(self):
        with pytest.raises(KeyError):
            rules.get("nope")

    def test_clean_spec_has_no_findings(self, clean_text):
        from conftest import findings

        assert findings(clean_text) == []

    def test_bloated_spec_has_many(self, bloated_text):
        from conftest import findings

        assert len(findings(bloated_text)) > 20
