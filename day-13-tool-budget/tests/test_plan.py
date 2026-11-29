"""전략 — all · grouped · hybrid · meta · auto."""

from __future__ import annotations

import json

import pytest

from conftest import body, make, operation, param, response
from tool_budget import plan, sizing, spec


def big_spec(ops: int = 60, tags: int = 6, verbose: int = 0) -> str:
    paths = {}
    for i in range(ops):
        tag = f"t{i % tags}"
        paths[f"/r{i}"] = {"get": operation(f"listR{i}", tags=(tag,),
                                            description=("자세한 설명 " * verbose).strip(),
                                            params=[param("limit", "query", type="integer")])}
    return make(paths)


class TestAll:
    def test_one_tool_per_operation(self):
        shield = spec.load(big_spec(12))
        chosen = plan.plan_all(shield)
        assert chosen.cost.tools == 12
        assert chosen.covered == 12
        assert not chosen.dropped

    def test_over_budget_flags(self):
        shield = spec.load(big_spec(50))
        chosen = plan.plan_all(shield, budget_tools=40)
        assert chosen.over_tools is True

    def test_under_budget(self):
        shield = spec.load(big_spec(10))
        chosen = plan.plan_all(shield, budget_tools=40)
        assert chosen.over_tools is False

    def test_typed_operations_all(self):
        shield = spec.load(big_spec(10))
        assert plan.typed_operations(plan.plan_all(shield)) == 10


class TestGrouped:
    def test_one_tool_per_tag(self):
        shield = spec.load(big_spec(60, tags=6))
        chosen = plan.plan_grouped(shield)
        assert chosen.cost.tools == 6

    def test_covers_everything(self):
        shield = spec.load(big_spec(60, tags=6))
        assert plan.plan_grouped(shield).covered == 60

    def test_cheaper_than_all_when_descriptions_are_long(self):
        shield = spec.load(big_spec(60, tags=6, verbose=20))
        assert plan.plan_grouped(shield).cost.tokens < plan.plan_all(shield).cost.tokens

    def test_action_enum_lists_operations(self):
        shield = spec.load(big_spec(12, tags=2))
        tool = plan.plan_grouped(shield).tools[0]
        assert len(tool.input_schema["properties"]["action"]["enum"]) == 6

    def test_params_freeform(self):
        shield = spec.load(big_spec(12, tags=2))
        tool = plan.plan_grouped(shield).tools[0]
        assert tool.input_schema["properties"]["params"]["additionalProperties"] is True

    def test_no_typed_operations(self):
        shield = spec.load(big_spec(12, tags=2))
        assert plan.typed_operations(plan.plan_grouped(shield)) == 0

    def test_group_description_lists_actions(self):
        shield = spec.load(big_spec(12, tags=2))
        assert "list_r0" in plan.plan_grouped(shield).tools[0].description


class TestMeta:
    def test_two_tools(self):
        shield = spec.load(big_spec(80))
        assert plan.plan_meta(shield).cost.tools == 2

    def test_action_enum_covers_all(self):
        shield = spec.load(big_spec(40))
        call = [t for t in plan.plan_meta(shield).tools if t.name == "api_call"][0]
        assert len(call.input_schema["properties"]["action"]["enum"]) == 40

    def test_covers_everything(self):
        shield = spec.load(big_spec(40))
        assert plan.plan_meta(shield).covered == 40

    def test_long_directory_truncated(self):
        shield = spec.load(big_spec(260))
        call = [t for t in plan.plan_meta(shield).tools if t.name == "api_call"][0]
        assert "외 60개" in call.description

    def test_no_typed_operations(self):
        shield = spec.load(big_spec(20))
        assert plan.typed_operations(plan.plan_meta(shield)) == 0


class TestHybrid:
    def test_tools_k_plus_two(self):
        shield = spec.load(big_spec(40))
        assert plan.plan_hybrid(shield, k=8).cost.tools == 10

    def test_covers_everything(self):
        shield = spec.load(big_spec(40))
        assert plan.plan_hybrid(shield, k=8).covered == 40

    def test_reads_chosen_first(self):
        shield = spec.load(big_spec(10))
        chosen = plan.pick_hybrid_operations(shield, 3)
        assert all(op.is_read() for op in chosen)

    def test_deterministic(self):
        shield = spec.load(big_spec(30))
        first = [t.name for t in plan.plan_hybrid(shield, 5).tools]
        second = [t.name for t in plan.plan_hybrid(shield, 5).tools]
        assert first == second

    def test_k_larger_than_operations(self):
        shield = spec.load(big_spec(4))
        chosen = plan.plan_hybrid(shield, k=20)
        assert chosen.covered == 4

    def test_no_overlap_between_tools(self):
        shield = spec.load(big_spec(30))
        assert plan.plan_hybrid(shield, k=5).overlaps() == ()


class TestBuildAndAuto:
    def test_build_rejects_unknown(self):
        shield = spec.load(big_spec(3))
        with pytest.raises(ValueError):
            plan.build("nope", shield)

    def test_build_is_case_insensitive(self):
        shield = spec.load(big_spec(3))
        assert plan.build("ALL", shield).strategy == "all"

    def test_auto_picks_all_when_small(self):
        shield = spec.load(big_spec(5))
        assert plan.auto(shield).strategy == "all"

    def test_auto_respects_budget(self):
        shield = spec.load(big_spec(120, tags=12))
        chosen = plan.auto(shield, budget_tools=40, budget_tokens=20_000)
        assert chosen.over_tools is False
        assert chosen.over_tokens is False
        assert chosen.covered == 120

    def test_auto_notes_when_nothing_fits(self):
        shield = spec.load(big_spec(300, tags=30))
        chosen = plan.auto(shield, budget_tools=1, budget_tokens=10)
        assert any("예산" in note for note in chosen.notes)

    def test_fits_helper(self):
        shield = spec.load(big_spec(5))
        assert plan.fits(plan.plan_all(shield, budget_tools=40)) is True
        assert plan.fits(plan.plan_all(shield, budget_tools=1)) is False

    def test_choices_returns_four(self):
        shield = spec.load(big_spec(12, tags=3))
        assert [p.strategy for p in plan.choices(shield)] == ["all", "grouped", "hybrid", "meta"]

    def test_manifest_is_json_list(self):
        shield = spec.load(big_spec(5))
        payload = json.loads(plan.manifest(plan.plan_all(shield)))
        assert isinstance(payload, list)
        assert set(payload[0]) == {"name", "description", "inputSchema"}

    def test_manifest_compact(self):
        shield = spec.load(big_spec(3))
        compact = plan.manifest(plan.plan_all(shield), pretty=False)
        assert "\n" not in compact

    def test_summary_numbers(self):
        shield = spec.load(big_spec(6))
        summary = plan.summary(plan.plan_all(shield))
        assert summary["tools"] == 6
        assert summary["tokens"] > 0

    def test_compare_shows_savings(self):
        shield = spec.load(big_spec(60, tags=6, verbose=20))
        diff = plan.compare(plan.plan_all(shield), plan.plan_grouped(shield))
        assert diff["d_tokens"] < 0
        assert diff["lost_operations"] == []
        assert diff["ratio_tokens"] > 1

    def test_compare_detects_lost(self):
        left = plan.plan_all(spec.load(big_spec(6, tags=2)))
        right = plan.Plan(strategy="partial", budget_tools=40, budget_tokens=20_000)
        diff = plan.compare(left, right)
        assert len(diff["lost_operations"]) == 6

    def test_typed_operations_hybrid(self):
        shield = spec.load(big_spec(30))
        assert plan.typed_operations(plan.plan_hybrid(shield, 5)) == 5
