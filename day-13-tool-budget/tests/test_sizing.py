"""툴 정의와 비용 — 이름·스키마·설명·토큰."""

from __future__ import annotations

import json

import pytest

from conftest import body, make, operation, param, response
from tool_budget import plan, sizing, spec


def shield_of(paths, **kwargs):
    return spec.load(make(paths, **kwargs))


class TestNaming:
    def test_sanitize_spaces(self):
        assert sizing.sanitize_name("list all pets") == "list_all_pets"

    def test_sanitize_dots(self):
        assert sizing.sanitize_name("repos.get") == "repos_get"

    def test_sanitize_empty(self):
        assert sizing.sanitize_name("***") == "tool"

    def test_sanitize_leading_digit(self):
        assert sizing.sanitize_name("3d-render").startswith("t_")

    def test_sanitize_truncates(self):
        assert len(sizing.sanitize_name("a" * 100)) == 64

    def test_sanitize_keeps_allowed(self):
        assert sizing.sanitize_name("get-repo_v2") == "get-repo_v2"


class TestInputSchema:
    def test_query_params_typed(self):
        shield = shield_of({"/a": {"get": operation("getA", params=[param("limit", "query", type="integer")])}})
        schema = sizing.input_schema(shield.operations[0])
        assert schema["properties"]["limit"]["type"] == "integer"

    def test_required_sorted(self):
        shield = shield_of({"/a": {"get": operation("getA", params=[
            param("b", "query", required=True), param("a", "query", required=True)])}})
        assert sizing.input_schema(shield.operations[0])["required"] == ["a", "b"]

    def test_optional_not_required(self):
        shield = shield_of({"/a": {"get": operation("getA", params=[param("q", "query")])}})
        assert "required" not in sizing.input_schema(shield.operations[0])

    def test_body_nested(self):
        shield = shield_of({"/a": {"post": operation("createA", body=body({"name": {"type": "string"}}, ["name"]))}})
        schema = sizing.input_schema(shield.operations[0])
        assert schema["properties"]["body"]["type"] == "object"
        assert schema["properties"]["body"]["properties"]["name"]["type"] == "string"
        assert "body" in schema["required"]

    def test_body_optional(self):
        body_ = {"content": {"application/json": {"schema": {"type": "object",
                                                              "properties": {"x": {"type": "string"}}}}}}
        shield = shield_of({"/a": {"post": operation("createA", body=body_)}})
        assert "body" not in sizing.input_schema(shield.operations[0]).get("required", [])

    def test_enum_preserved(self):
        shield = shield_of({"/a": {"get": operation("getA", params=[
            param("state", "query", enum=["open", "closed"])])}})
        assert sizing.input_schema(shield.operations[0])["properties"]["state"]["enum"] == ["open", "closed"]

    def test_default_preserved(self):
        shield = shield_of({"/a": {"get": operation("getA", params=[param("n", "query", type="integer", default=10)])}})
        assert sizing.input_schema(shield.operations[0])["properties"]["n"]["default"] == 10

    def test_description_truncated(self):
        shield = shield_of({"/a": {"get": operation("getA", params=[
            param("q", "query", desc="x" * 900)])}})
        assert len(sizing.input_schema(shield.operations[0])["properties"]["q"]["description"]) == 400

    def test_empty_schema(self):
        shield = shield_of({"/a": {"get": operation("getA")}})
        assert sizing.input_schema(shield.operations[0]) == {"type": "object", "properties": {}}

    def test_body_properties_skipped_at_top(self):
        shield = shield_of({"/a": {"post": operation("createA", body=body({"n": {"type": "string"}}, ["n"]))}})
        assert "n" not in sizing.input_schema(shield.operations[0])["properties"]


class TestDescription:
    def test_summary_only(self):
        shield = shield_of({"/a": {"get": operation("getA", summary="Get A")}})
        assert sizing.description_for(shield.operations[0]) == "Get A"

    def test_summary_and_description(self):
        shield = shield_of({"/a": {"get": operation("getA", summary="Get A", description="자세히")}})
        assert sizing.description_for(shield.operations[0]) == "Get A\n\n자세히"

    def test_same_summary_and_description(self):
        shield = shield_of({"/a": {"get": operation("getA", summary="Get A", description="Get A")}})
        assert sizing.description_for(shield.operations[0]) == "Get A"

    def test_fallback_to_path(self):
        text = json.dumps({"openapi": "3.0.3", "info": {"title": "T", "version": "1"},
                           "paths": {"/a": {"get": {"responses": {"200": {"description": "ok"}}}}}})
        op = spec.load(text).operations[0]
        assert sizing.description_for(op) == "GET /a"

    def test_deprecated_marked(self):
        shield = shield_of({"/a": {"get": operation("getA", summary="Get A", deprecated=True)}})
        assert sizing.description_for(shield.operations[0]).startswith("[deprecated]")


class TestCost:
    def test_tool_json(self):
        shield = shield_of({"/a": {"get": operation("getA")}})
        tool = sizing.tool_for(shield.operations[0])
        payload = json.loads(tool.json_text())
        assert set(payload) == {"name", "description", "inputSchema"}

    def test_chars_matches(self):
        shield = shield_of({"/a": {"get": operation("getA")}})
        tool = sizing.tool_for(shield.operations[0])
        assert tool.chars() == len(tool.json_text())

    def test_cost_counts(self):
        shield = shield_of({"/a": {"get": operation("getA")}, "/b": {"get": operation("getB")}})
        cost = sizing.cost_of(sizing.tool_for(op) for op in shield.operations)
        assert cost.tools == 2
        assert cost.operations_covered == 2
        assert cost.tokens > 0
        assert len(cost.per_tool) == 2

    def test_tokens_exact_when_tiktoken(self):
        tool = sizing.tool_for(spec.load(make({"/a": {"get": operation("getA")}})).operations[0])
        _, exact = sizing.count_tokens(tool.json_text())
        assert exact is (sizing.exact_available())

    def test_fallback_ratio_documented(self):
        assert 3.0 <= sizing.FALLBACK_CHARS_PER_TOKEN <= 6.0

    def test_token_note_mentions_method(self):
        note = sizing.token_note(True)
        assert "tiktoken" in note
        assert "추정" in sizing.token_note(False)

    def test_share_of_window(self):
        shield = shield_of({"/a": {"get": operation("getA")}})
        cost = sizing.cost_of([sizing.tool_for(shield.operations[0])])
        assert 0 < cost.share_of_window < 0.01

    def test_costs_are_monotone(self):
        small = shield_of({"/a": {"get": operation("getA")}})
        large = shield_of({f"/{i}": {"get": operation(f"get{i}")} for i in range(10)})
        assert sizing.cost_of([sizing.tool_for(op) for op in large.operations]).tokens > \
            sizing.cost_of([sizing.tool_for(op) for op in small.operations]).tokens


class TestWords:
    def test_words_split_camel(self):
        assert sizing.words("listAllPets") == {"list", "all", "pets"}

    def test_words_split_punct(self):
        assert "repo" in sizing.words("get/repo.v2")

    def test_similarity_identical(self):
        assert sizing.similarity("get repo", "get repo") == 1.0

    def test_similarity_disjoint(self):
        assert sizing.similarity("get repo", "delete user") == 0.0

    def test_similarity_empty(self):
        assert sizing.similarity("", "x") == 0.0

    def test_group_actions_by_tag(self):
        shield = shield_of({"/a": {"get": operation("getA", tags=("x",))},
                            "/b": {"get": operation("getB", tags=("x",))}})
        assert len(sizing.group_actions(shield.operations)) == 1

    def test_group_actions_by_path_without_tag(self):
        shield = shield_of({"/pets": {"get": operation("getPets", tags=())}})
        assert list(sizing.group_actions(shield.operations)) == ["pets"]
