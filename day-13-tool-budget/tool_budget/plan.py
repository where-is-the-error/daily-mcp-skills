"""툴 표면 계획 — 같은 스펙을 몇 개의 툴로 내보낼 것인가.

네 가지 전략을 실제로 만들어 보고, 각각의 정의를 JSON 으로 직렬화해 비용을 잰다.
비용은 추정하지 않는다 — 만든 정의를 세는 것이다.

   all       조작 1개 = 툴 1개 (타입 보존 최대, 비용 최대)
   grouped   태그 1개 = 툴 1개 (action enum + 자유 params)
   meta      툴 2개 (검색 + 호출) — action enum 이 모든 조작 이름을 담는다
   hybrid    자주 쓸 읽기 K개는 개별 툴, 나머지는 meta
"""

from __future__ import annotations

import json
from typing import Iterable

from . import sizing
from .types import Cost, Operation, Plan, Shield, ToolDef

STRATEGIES = ("all", "grouped", "meta", "hybrid")


def _plan(strategy: str, tools: list[ToolDef], shield: Shield, budget_tools: int,
          budget_tokens: int, notes: Iterable[str] = (), dropped: Iterable[str] = ()) -> Plan:
    covered = {key for tool in tools for key in tool.operations}
    missing = [op.key for op in shield.operations if op.key not in covered]
    return Plan(
        strategy=strategy,
        budget_tools=budget_tools,
        budget_tokens=budget_tokens,
        tools=tuple(tools),
        cost=sizing.cost_of(tools),
        dropped=tuple(sorted(set(dropped) | set(missing))),
        notes=tuple(notes),
    )


def plan_all(shield: Shield, budget_tools: int = sizing.DEFAULT_BUDGET_TOOLS,
             budget_tokens: int = sizing.DEFAULT_BUDGET_TOKENS) -> Plan:
    tools = [sizing.tool_for(op) for op in shield.operations]
    return _plan("all", tools, shield, budget_tools, budget_tokens,
                 notes=("조작 1개 = 툴 1개. 입력 스키마의 타입·필수·enum 이 그대로 남는다.",))


def plan_grouped(shield: Shield, budget_tools: int = sizing.DEFAULT_BUDGET_TOOLS,
                 budget_tokens: int = sizing.DEFAULT_BUDGET_TOKENS) -> Plan:
    groups = sizing.group_actions(shield.operations)
    tools: list[ToolDef] = []
    for name, ops in sorted(groups.items()):
        actions = [op.operation_id for op in ops]
        lines = []
        for op in ops:
            params = [p.name for p in op.params if p.location != "body"]
            body = [p.name for p in (op.body.properties if op.body else ())]
            required = [p.name for p in op.params if p.required]
            if op.body and op.body.required:
                required.append("body")
            summary = op.summary or op.path
            detail = f"- {op.operation_id}: {op.method.upper()} {op.path} — {summary}"
            if params:
                detail += f" (query/path: {', '.join(params[:10])})"
            if body:
                detail += f" (body: {', '.join(body[:10])})"
            if required:
                detail += f" [required: {', '.join(required[:8])}]"
            lines.append(detail)
        description = (
            f"{name} 리소스 툴. action 으로 조작을 고르고 params 에 인자를 넣는다.\n"
            + "\n".join(lines[:60])
        )
        if len(lines) > 60:
            description += f"\n… 외 {len(lines) - 60}개"
        schema = {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": actions},
                "params": {
                    "type": "object",
                    "description": "조작별 인자. 위 설명의 괄호 안 이름을 키로 쓴다.",
                    "additionalProperties": True,
                },
            },
            "required": ["action"],
        }
        tools.append(ToolDef(name=sizing.sanitize_name(f"{name}"), description=description,
                             input_schema=schema, operations=tuple(op.key for op in ops)))
    return _plan("grouped", tools, shield, budget_tools, budget_tokens,
                 notes=("태그 1개 = 툴 1개. 인자는 자유 객체라 타입·필수 검증은 사라진다.",))


def _meta_tools(shield: Shield, subset: list[Operation] | None = None) -> list[ToolDef]:
    ops = list(subset if subset is not None else shield.operations)
    actions = [op.operation_id for op in ops]
    directory = "\n".join(
        f"- {op.operation_id}: {op.method.upper()} {op.path} — {op.summary or op.path}"[:180] for op in ops[:200]
    )
    text = (
        "API 조작을 하나 고른다. action 에 조작 이름, params 에 인자를 넣는다.\n"
        f"조작 {len(ops)}개. 검색이 필요하면 api_search 로 먼저 찾는다.\n" + directory
    )
    if len(ops) > 200:
        text += f"\n… 외 {len(ops) - 200}개 (api_search 로 찾는다)"
    call_tool = ToolDef(
        name="api_call",
        description=text,
        input_schema={
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": actions},
                "params": {"type": "object", "additionalProperties": True},
            },
            "required": ["action"],
        },
        operations=tuple(op.key for op in ops),
    )
    search_tool = ToolDef(
        name="api_search",
        description="조작을 말로 검색한다 (예: '이슈 목록', 'delete repo'). 이름·경로·요약에서 찾는다.",
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "찾을 말"},
                "limit": {"type": "integer", "default": 10, "maximum": 50},
            },
            "required": ["query"],
        },
        operations=(),
    )
    return [search_tool, call_tool]


def plan_meta(shield: Shield, budget_tools: int = sizing.DEFAULT_BUDGET_TOOLS,
              budget_tokens: int = sizing.DEFAULT_BUDGET_TOKENS) -> Plan:
    tools = _meta_tools(shield)
    return _plan("meta", tools, shield, budget_tools, budget_tokens,
                 notes=("툴 2개. action enum 이 모든 조작 이름을 담으므로 이름 길이가 그대로 비용이 된다.",
                        "호출 한 번에 한 조작 — 인자 타입 검증은 서버 몫이 된다."))


def pick_hybrid_operations(shield: Shield, k: int = 12) -> list[Operation]:
    """개별 툴로 남길 조작 — 읽기 전용이고 인자가 적고 이름이 고유한 순.

    호출 빈도는 스펙에 없다. 그래서 빈도를 아는 척하지 않고, '부작용이 없고 인자가 적은 읽기'를
    남기는 규칙을 쓴다 (규칙은 plan_hybrid 의 notes 에 그대로 적힌다).
    """

    def score(op: Operation) -> tuple:
        return (
            0 if op.is_read() else 1,
            0 if not op.is_destructive() else 1,
            len(op.params) + (len(op.body.properties) if op.body else 0),
            len(op.path),
            op.operation_id,
        )

    return sorted(shield.operations, key=score)[:k]


def plan_hybrid(shield: Shield, k: int = 12, budget_tools: int = sizing.DEFAULT_BUDGET_TOOLS,
                budget_tokens: int = sizing.DEFAULT_BUDGET_TOKENS) -> Plan:
    chosen = pick_hybrid_operations(shield, k)
    chosen_keys = {op.key for op in chosen}
    rest = [op for op in shield.operations if op.key not in chosen_keys]
    tools = [sizing.tool_for(op) for op in chosen] + _meta_tools(shield, rest)
    notes = (
        f"개별 툴 {len(chosen)}개 = 읽기 전용 · 인자 적은 순 (호출 빈도는 스펙에 없어 추정하지 않는다).",
        f"나머지 {len(rest)}개 조작은 api_call 하나로.",
    )
    return _plan("hybrid", tools, shield, budget_tools, budget_tokens, notes=notes)


def build(strategy: str, shield: Shield, k: int = 12,
          budget_tools: int = sizing.DEFAULT_BUDGET_TOOLS,
          budget_tokens: int = sizing.DEFAULT_BUDGET_TOKENS) -> Plan:
    strategy = strategy.strip().lower()
    if strategy == "all":
        return plan_all(shield, budget_tools, budget_tokens)
    if strategy == "grouped":
        return plan_grouped(shield, budget_tools, budget_tokens)
    if strategy == "meta":
        return plan_meta(shield, budget_tools, budget_tokens)
    if strategy == "hybrid":
        return plan_hybrid(shield, k, budget_tools, budget_tokens)
    raise ValueError(f"모르는 전략입니다: {strategy} (all · grouped · meta · hybrid)")


def fits(plan: Plan) -> bool:
    return (not plan.over_tools) and (not plan.over_tokens) and not plan.dropped


def choices(shield: Shield, k: int = 12, budget_tools: int = sizing.DEFAULT_BUDGET_TOOLS,
            budget_tokens: int = sizing.DEFAULT_BUDGET_TOKENS) -> list[Plan]:
    return [
        build("all", shield, k, budget_tools, budget_tokens),
        build("grouped", shield, k, budget_tools, budget_tokens),
        build("hybrid", shield, k, budget_tools, budget_tokens),
        build("meta", shield, k, budget_tools, budget_tokens),
    ]


def auto(shield: Shield, k: int = 12, budget_tools: int = sizing.DEFAULT_BUDGET_TOOLS,
         budget_tokens: int = sizing.DEFAULT_BUDGET_TOKENS) -> Plan:
    """예산을 지키면서 타입을 가장 많이 남기는 전략. 예산 안에 없으면 가장 싼 전략."""
    candidates = choices(shield, k, budget_tools, budget_tokens)
    order = {"all": 0, "grouped": 1, "hybrid": 2, "meta": 3}
    fitting = [p for p in candidates if fits(p)]
    if fitting:
        return sorted(fitting, key=lambda p: (order[p.strategy], p.cost.tokens))[0]
    cheapest = sorted(candidates, key=lambda p: (p.cost.tokens, order[p.strategy]))[0]
    note = (f"예산(툴 {budget_tools}개 · {budget_tokens:,}토큰) 안에 드는 전략이 없습니다 — "
            f"가장 싼 {cheapest.strategy} 를 골랐고, 예산을 넘습니다.")
    from dataclasses import replace

    return replace(cheapest, notes=cheapest.notes + (note,))


def typed_operations(plan: Plan) -> int:
    """조작마다 자기 입력 스키마를 가진 툴에 덮인 조작 수 (1 툴 : 1 조작).

    묶음·메타 툴은 params 가 자유 객체(additionalProperties)라 여기서 세지 않는다 —
    그만큼 '조작별 타입 검증'을 잃는 것이 이 도구가 말하는 비용이다.
    """
    return sum(len(tool.operations) for tool in plan.tools if len(tool.operations) == 1)


def manifest(plan: Plan, pretty: bool = True) -> str:
    """계획의 툴 정의를 MCP 클라이언트가 받는 모양 그대로 JSON 으로."""
    payload = [tool.as_dict() for tool in plan.tools]
    return json.dumps(payload, ensure_ascii=False, indent=2 if pretty else None, sort_keys=True)


def summary(plan: Plan) -> dict:
    lost = [op.key for op in plan.dropped]
    return {
        "strategy": plan.strategy,
        "tools": plan.cost.tools,
        "operations": plan.cost.operations_covered,
        "chars": plan.cost.chars,
        "tokens": plan.cost.tokens,
        "tokens_exact": plan.cost.tokens_exact,
        "share_of_window": round(plan.cost.share_of_window, 4),
        "over_tools": plan.over_tools,
        "over_tokens": plan.over_tokens,
        "dropped": lost,
    }


def compare(before: Plan, after: Plan) -> dict:
    lost = sorted(set(before.tools and [k for t in before.tools for k in t.operations]) - set(
        k for t in after.tools for k in t.operations))
    return {
        "before": summary(before),
        "after": summary(after),
        "d_tools": after.cost.tools - before.cost.tools,
        "d_tokens": after.cost.tokens - before.cost.tokens,
        "ratio_tokens": (before.cost.tokens / after.cost.tokens) if after.cost.tokens else 0.0,
        "lost_operations": lost,
        "before_typed": typed_operations(before),
        "after_typed": typed_operations(after),
    }
