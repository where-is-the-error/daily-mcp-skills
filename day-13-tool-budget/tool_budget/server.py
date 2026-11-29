"""MCP 배선 — 열한 툴.

    TOOL_BUDGET_ROOT=/path/to/specs python -m tool_budget.server

    {"mcpServers": {"tool-budget": {
      "command": "python", "args": ["-m", "tool_budget.server"],
      "env": {"TOOL_BUDGET_ROOT": "/path/to/specs"}}}}

읽기 전용이다. 스펙 파일을 고치지 않고, API 로 요청을 보내지 않고, 툴 정의를 어디에도 등록하지 않는다.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import check as check_module
from . import drift as drift_module
from . import lookup, plan as plan_module, report, rules, sizing, spec
from .store import STORE
from .types import Shield

LIMITS = report.LIMITS

OVERVIEW = """tool-budget — 스펙의 모든 엔드포인트를 MCP 툴로 만들기 전에, 표면에 값을 매긴다.

1. read_spec 로 OpenAPI 스펙(3.0 · 3.1 · Swagger 2.0)을 읽습니다 → ref.
2. surface_report 로 '전부 툴로 만들면' 툴 몇 개·몇 토큰인지 재고, 예산(기본 툴 40개 · 15,000토큰)과 맞댑니다.
3. spec_check 로 규칙 45종을 걸어 점수·판정·막는 항목을 받습니다.
4. plan_surface 로 all · grouped · hybrid · meta 중 예산을 지키면서 타입을 가장 많이 남기는 계획을 고르고,
   tool_manifest 로 그 계획의 툴 정의 JSON 을 꺼냅니다.
5. check_response 로 실제 응답 한 건을 스펙 스키마에 맞대어 드리프트를 짚습니다.

재는 것: 툴 정의를 직렬화한 글자·토큰, 이름 충돌, 거의 같은 툴, 입력 폭발·깊이, 계약(에러·인증·페이지) 위반.
읽지 않는 것: API 의 실제 동작(넘겨준 응답 한 건 제외), 호출 빈도, 모델의 툴 선택 정확도.

태도
· 비용은 만든 정의를 세어 말한다. 토큰은 tiktoken 실측, 없으면 추정이라고 밝힌다.
· '문제 아닌 때'(fine_when)를 규칙마다 적고, 예외에 해당하면 경고하지 않는다.
· 스펙을 고치지 않는다 — 고칠 것은 사람이 스펙에서 고친다.
· 툴 정의를 어디에도 등록하지 않는다. 이 서버는 재기만 한다.

""" + LIMITS

mcp = MCPServer(
    name="tool-budget",
    title="tool-budget",
    version="0.1.0",
    instructions=(
        "OpenAPI 스펙을 MCP 툴 표면으로 만들기 전에 비용과 위험을 잽니다. "
        "read_spec 로 읽고, surface_report 로 툴 개수·토큰을 재고, spec_check 로 규칙 45종을 겁니다. "
        "plan_surface 는 예산 안의 노출 계획을, tool_manifest 는 그 툴 정의 JSON 을 만듭니다. "
        "스펙을 고치지 않고, API 로 요청을 보내지 않고, 툴을 등록하지 않습니다."
    ),
)


def _root() -> Path | None:
    root = os.environ.get("TOOL_BUDGET_ROOT")
    return Path(root) if root else None


def _path(value: str) -> str:
    path = Path(value).expanduser()
    if path.is_absolute():
        return str(path)
    root = _root()
    return str(root / path) if root else str(path)


def _fail(exc: Exception) -> str:
    return f"⚠️ {exc}"


def _read(spec_text: str = "", path: str = "") -> tuple[Shield, str]:
    if spec_text.strip():
        shield = spec.load(spec_text, source="(inline)")
    elif path.strip():
        full = _path(path)
        shield = spec.load(Path(full).read_text(encoding="utf-8"), source=Path(full).name)
    else:
        raise spec.SpecError("spec(JSON/YAML 문자열) 또는 path 가 필요합니다.")
    return shield, STORE.add_spec(shield)


def _resolve(spec_ref: str = "", spec_text: str = "", path: str = "") -> tuple[Shield, str]:
    if spec_ref:
        return STORE.spec(spec_ref), spec_ref
    return _read(spec_text, path)


@mcp.tool()
def read_spec(spec: str = "", path: str = "") -> str:
    """OpenAPI 스펙을 읽어 사실(제목·형식·조작·태그·보안)을 돌려준다.

    spec: JSON 또는 YAML 문자열. path: 스펙 파일 경로 (TOOL_BUDGET_ROOT 기준 상대경로 가능).
    이 툴은 판정하지 않는다 — 읽은 것만 보여주고 ref 를 준다.
    """
    try:
        shield, ref = _read(spec, path)
        lines = report.spec_lines(shield)
        lines.append("")
        lines.append(LIMITS)
        lines.append(f"스펙 ref: {ref}")
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def search_endpoints(spec_ref: str, query: str, limit: int = 10) -> str:
    """조작을 말로 찾는다 (이름·경로·요약·태그).

    spec_ref: read_spec 이 돌려준 ref. query: 예 — '이슈 목록', 'delete repo', '결제'.
    """
    try:
        shield = STORE.spec(spec_ref)
        found = lookup.search(shield, query, limit)
        if not found:
            return f"'{query}' 로 찾은 조작이 없습니다 — 조작 {len(shield.operations):,}개를 뒤졌습니다.\n\n" + LIMITS
        lines = [f"'{query}' — {len(found)}개", ""]
        lines.extend("  " + lookup.operation_line(op) for op in found)
        lines.append("")
        lines.append(LIMITS)
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def surface_report(spec_ref: str = "", spec: str = "", path: str = "",
                   budget_tools: int = sizing.DEFAULT_BUDGET_TOOLS,
                   budget_tokens: int = sizing.DEFAULT_BUDGET_TOKENS) -> str:
    """'모든 조작을 툴로 만들면' 몇 개·몇 토큰인지 재고 예산과 맞댄다.

    spec_ref 또는 spec/path. budget_tools·budget_tokens 를 바꿔 볼 수 있다.
    """
    try:
        if not spec_ref and not spec and not path:
            return "⚠️ spec_ref 또는 spec/path 가 필요합니다."
        shield, _ = _resolve(spec_ref, spec, path)
        surface = check_module.surface(shield, budget_tools, budget_tokens)
        return "\n".join(report.surface_lines(shield, surface))
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def find_problems(spec_ref: str, severity: str = "all") -> str:
    """규칙 45종을 걸어 걸린 것만 보여준다 (점수 없이).

    spec_ref: read_spec 이 돌려준 ref. severity: all | block | warn | info.
    """
    try:
        shield = STORE.spec(spec_ref)
        result = check_module.run(shield)
        findings = result.findings
        if severity in {"block", "warn", "info"}:
            findings = tuple(f for f in findings if f.severity == severity)
        lines = [
            f"문제 — {shield.title or shield.source or '스펙'} (규칙 {rules.counts()['total']}종)",
            "",
            f"  막음 {len(result.blocking())} · 주의 {len(result.warnings())} · 참고 {len(result.infos())}",
            "",
        ]
        lines.extend(report.finding_lines(sorted(findings, key=lambda f: (f.severity, f.rule))))
        lines.append("")
        lines.append(LIMITS)
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def spec_check(spec_ref: str = "", spec: str = "", path: str = "",
               budget_tools: int = sizing.DEFAULT_BUDGET_TOOLS,
               budget_tokens: int = sizing.DEFAULT_BUDGET_TOKENS) -> str:
    """한 번에 검사 — 점수·판정·결론·걸린 규칙. 스펙을 고치지 않는다.

    spec_ref 또는 spec/path 중 하나.
    """
    try:
        if not spec_ref and not spec and not path:
            return "⚠️ spec_ref 또는 spec/path 가 필요합니다."
        shield, _ = _resolve(spec_ref, spec, path)
        result = check_module.run(shield, budget_tools, budget_tokens)
        ref = STORE.add_check(result)
        return report.check_report(shield, result) + f"\n\n검사 ref: {ref}"
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def plan_surface(spec_ref: str = "", spec: str = "", path: str = "", strategy: str = "auto",
                 k: int = 12, budget_tools: int = sizing.DEFAULT_BUDGET_TOOLS,
                 budget_tokens: int = sizing.DEFAULT_BUDGET_TOKENS) -> str:
    """예산 안에서 툴 표면 계획을 만든다 — all · grouped · hybrid · meta · auto.

    strategy=auto 면 예산을 지키면서 타입을 가장 많이 남기는 전략을 고른다. 계획은 등록되지 않는다.
    """
    try:
        if not spec_ref and not spec and not path:
            return "⚠️ spec_ref 또는 spec/path 가 필요합니다."
        shield, _ = _resolve(spec_ref, spec, path)
        chosen = check_module.alternative(shield, strategy, k, budget_tools, budget_tokens)
        ref = STORE.add_plan(chosen)
        return report.plan_lines(shield, chosen) + f"\n\n계획 ref: {ref}"
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def tool_manifest(plan_ref: str, pretty: bool = True) -> str:
    """계획의 툴 정의를 MCP 클라이언트가 받는 모양(name·description·inputSchema) JSON 으로 돌려준다.

    plan_ref: plan_surface 가 돌려준 ref. 파일에 쓰지 않고 등록하지 않는다.
    """
    try:
        chosen = STORE.plan(plan_ref)
        return plan_module.manifest(chosen, pretty=pretty)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def check_response(spec_ref: str, operation: str, response: str, status: str = "") -> str:
    """실제 응답 한 건을 스펙 스키마에 맞대어 어긋난 자리를 짚는다.

    spec_ref: read_spec 이 돌려준 ref. operation: operationId 또는 'GET /path'.
    response: 응답 JSON 문자열. status: 상태 코드 (없으면 첫 2xx).
    """
    try:
        shield = STORE.spec(spec_ref)
        result = drift_module.against(shield, operation, response, status)
        return report.drift_lines(result)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def compare_plans(spec_ref: str, before: str = "all", after: str = "auto", k: int = 12,
                  budget_tools: int = sizing.DEFAULT_BUDGET_TOOLS,
                  budget_tokens: int = sizing.DEFAULT_BUDGET_TOKENS) -> str:
    """두 전략을 비교한다 — 툴·토큰 변화, 타입이 남은 조작, 잃은 조작.

    before·after: all · grouped · hybrid · meta · auto.
    """
    try:
        shield = STORE.spec(spec_ref)
        left = check_module.alternative(shield, before, k, budget_tools, budget_tokens)
        right = check_module.alternative(shield, after, k, budget_tools, budget_tokens)
        return report.compare_lines(plan_module.compare(left, right))
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def rule_catalog(rule: str = "") -> str:
    """규칙 목록과 각 규칙이 무엇을 보고 언제 문제가 아닌지. rule 을 주면 하나만.

    rule: 규칙 id (예: tool-name-collision, no-pagination).
    """
    try:
        return report.rule_lines(rule)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def overview() -> str:
    """이 서버가 무엇을 하고 무엇을 판정하지 않는지."""
    return OVERVIEW


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="tool-budget MCP 서버 (stdio)")
    parser.add_argument("--root", default=None, help="스펙 기준 디렉터리 (TOOL_BUDGET_ROOT)")
    args = parser.parse_args(argv)
    if args.root:
        os.environ["TOOL_BUDGET_ROOT"] = args.root
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
