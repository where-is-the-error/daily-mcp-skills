"""MCP 배선 — 스물두 개 툴. GraphQL 스키마·쿼리 문서를 붙이기 전에 읽고 잰다.

    python -m graphql_guard.server

    {"mcpServers": {"graphql-guard": {
      "command": "python", "args": ["-m", "graphql_guard.server"],
      "env": {"GRAPHQL_GUARD_DIR": "/path/to/graphql-bundle"}}}}

`GRAPHQL_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않는다.
네트워크를 쓰지 않고, 아무것도 실행하지 않으며, 원본은 건드리지 않는다 — 새 파일만 쓴다.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path

from . import audit as audit_mod
from . import fix as fix_mod
from . import report
from .bundle import Bundle, OperationFile, load_bundle_dir
from . import diff as diff_mod
from .errors import GraphQLError
from .finding import BLOCK, HOLD, NOTE, WARN
from .metrics import analyze_operation
from .parser import parse_document
from .policy import load_policy
from .rule_defs import AREA_ORDER, RULES
from .schema import build_schema
from .validate import validate_document

try:
    from mcp.server.mcpserver import MCPServer
except Exception as exc:  # pragma: no cover
    raise SystemExit("mcp 패키지가 필요합니다: pip install 'mcp>=2.3,<3'") from exc

TOOL_COUNT = 22

mcp = MCPServer(
    name="graphql-guard",
    title="graphql-guard",
    version="0.1.0",
    instructions=(
        "GraphQL 스키마(SDL)와 오퍼레이션 문서를 배포 전에 읽고 잽니다. 네트워크·실행 없음. "
        "load_bundle(폴더) 또는 load_schema·load_operation·load_baseline·set_policy 로 묶음을 모읍니다. "
        "list_types·inspect_type·find_field 로 스키마를 살펴보고, validate_operation 으로 문서 하나를 검증하며, "
        "operation_metrics 는 깊이·정적 비용·별칭·루트 필드·목록 크기·목록 중첩·introspection 을 계산합니다. "
        "audit 은 점수·판정(통과/주의/보류)과 걸린 규칙 134종을, findings 로 영역·심각도별 목록을 봅니다. "
        "compare_schemas 는 기준선 대비 breaking/dangerous/compatible 변화를, unused_types 는 닿지 않는 타입을 봅니다. "
        "harden_plan 은 자동/사람 몫을 나누고, write_fixed 는 뜻이 보존되는 수정본만 새 폴더에 쓰고 다시 읽어 채점하며 "
        "compare_audits 로 전/후를 비교합니다. 기준선이 없으면 호환성 비교는 '확인(hold)' 으로 남겨 통과로 바꾸지 않습니다."
    ),
)

_BUNDLE = Bundle()
_STATE: dict = {"last": None, "baseline": None}


def safe(fn):
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, FileNotFoundError, FileExistsError, KeyError, OSError, GraphQLError) as exc:
            return f"오류: {exc}"
    return inner


def _root() -> Path | None:
    root = os.environ.get("GRAPHQL_GUARD_DIR")
    return Path(root).expanduser().resolve() if root else None


def _inside(path: str | Path) -> Path:
    root = _root()
    candidate = Path(path).expanduser()
    if root and not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if root:
        try:
            resolved.relative_to(root)
        except ValueError:
            raise ValueError(f"{path} 는 GRAPHQL_GUARD_DIR 밖입니다")
    return resolved


def _need_schema() -> None:
    if _BUNDLE.schema_text is None:
        raise ValueError("먼저 스키마를 불러오세요 (load_bundle · load_schema)")


def _need_anything() -> None:
    if not _BUNDLE.has_anything():
        raise ValueError("먼저 무언가 불러오세요 (load_bundle · load_schema · load_operation)")


def _opened(label: str) -> str:
    result = audit_mod.audit_bundle(_BUNDLE)
    _STATE["baseline"] = _STATE.get("last")
    _STATE["last"] = result
    lines = [f"열었습니다 — {label}", report.header(_BUNDLE, result), result.summary_line(), ""]
    lines.extend(report.finding_lines(result, limit=4))
    return "\n".join(lines)


# --------------------------------------------------------------------------- 불러오기


@mcp.tool()
@safe
def reset() -> str:
    """불러온 스키마·오퍼레이션·기준선·정책을 전부 지운다."""
    global _BUNDLE
    _BUNDLE = Bundle()
    _STATE["last"] = None
    _STATE["baseline"] = None
    return "초기화했습니다 — 스키마 없음 · 오퍼레이션 0 · 기준선 없음"


@mcp.tool()
@safe
def load_bundle(path: str) -> str:
    """폴더 하나를 묶음으로 읽는다 — schema.graphql · operations/**/*.graphql · baseline.graphql · policy.json."""
    resolved = _inside(path)
    if not resolved.is_dir():
        raise ValueError(f"{path} 는 폴더가 아닙니다")
    global _BUNDLE
    _BUNDLE = Bundle()
    load_bundle_dir(_BUNDLE, resolved)
    return _opened(f"묶음 {resolved}")


@mcp.tool()
@safe
def load_schema(text: str, name: str = "schema.graphql") -> str:
    """SDL 스키마 텍스트를 읽는다 (type · interface · union · enum · input · scalar · directive · extend)."""
    _BUNDLE.schema_text = text
    _BUNDLE.schema_file = name
    return _opened(f"스키마 {name}")


@mcp.tool()
@safe
def load_operation(text: str, name: str = "operation.graphql") -> str:
    """오퍼레이션 문서 텍스트를 묶음에 더한다 (query · mutation · subscription · fragment)."""
    _BUNDLE.add_operation(name, text)
    return _opened(f"오퍼레이션 {name}")


@mcp.tool()
@safe
def load_baseline(text: str, name: str = "baseline.graphql") -> str:
    """기준선 스키마 SDL 텍스트를 읽는다 — 새 스키마와 비교해 breaking/dangerous/compatible 변화를 계산한다."""
    _BUNDLE.baseline_text = text
    _BUNDLE.baseline_file = name
    return _opened(f"기준선 {name}")


@mcp.tool()
@safe
def set_policy(json_text: str = "", clear: bool = False) -> str:
    """policy.json 내용을 정한다 (max_depth · max_complexity · max_aliases · max_root_fields ·
    max_list_limit · default_list_size · allow_introspection · allow_anonymous_operations · require_slicing).
    clear=True 면 기본값으로 되돌린다."""
    if clear:
        _BUNDLE.policy_text = None
        _BUNDLE.has_policy_file = False
    elif json_text.strip():
        _BUNDLE.policy_text = json_text
        _BUNDLE.has_policy_file = True
    else:
        raise ValueError("json_text 를 주거나 clear=True 를 주세요")
    policy, findings = load_policy(_BUNDLE.policy_text if _BUNDLE.has_policy_file else None,
                                   _BUNDLE.policy_file)
    lines = ["정책: " + policy.summary()]
    lines.extend(report.finding_line(f) for f in findings)
    return "\n".join(lines)


# --------------------------------------------------------------------------- 스키마 살펴보기


@mcp.tool()
@safe
def list_types(kind: str = "") -> str:
    """불러온 스키마의 타입 목록. kind: OBJECT · INTERFACE · UNION · ENUM · INPUT_OBJECT · SCALAR 로 거른다."""
    _need_schema()
    result = audit_mod.audit_bundle(_BUNDLE)
    if result.schema is None:
        raise ValueError("스키마를 읽지 못했습니다 — audit 으로 원인을 보세요")
    if kind and kind not in ("OBJECT", "INTERFACE", "UNION", "ENUM", "INPUT_OBJECT", "SCALAR"):
        raise ValueError("kind 는 OBJECT · INTERFACE · UNION · ENUM · INPUT_OBJECT · SCALAR 중 하나입니다")
    return report.types_text(result, kind=kind)


@mcp.tool()
@safe
def inspect_type(name: str) -> str:
    """타입 하나의 필드·인자·인터페이스·enum 값·설명을 보여준다."""
    _need_schema()
    result = audit_mod.audit_bundle(_BUNDLE)
    if result.schema is None:
        raise ValueError("스키마를 읽지 못했습니다")
    return report.inspect_type_text(result.schema, name)


@mcp.tool()
@safe
def find_field(query: str, limit: int = 30) -> str:
    """타입·필드를 이름 일부로 찾는다. `Type.field` 꼴이면 그 안에서 찾는다."""
    _need_schema()
    result = audit_mod.audit_bundle(_BUNDLE)
    if result.schema is None:
        raise ValueError("스키마를 읽지 못했습니다")
    return report.find_field_text(result.schema, query, limit=limit)


# --------------------------------------------------------------------------- 문서 검증·지표


@mcp.tool()
@safe
def validate_operation(text: str, name: str = "operation.graphql") -> str:
    """문서 하나를 불러온 스키마에 대고 검증하고 지표(깊이·비용·별칭·목록)를 계산한다 (묶음은 바꾸지 않음)."""
    _need_schema()
    result = audit_mod.audit_bundle(_BUNDLE)
    if result.schema is None:
        raise ValueError("스키마를 읽지 못했습니다")
    doc = parse_document(text, name)
    findings = validate_document(doc, result.schema, name, policy=result.policy)
    metrics = None
    if doc.operations():
        pool = {f.name: f for f in doc.fragments()}
        metrics = analyze_operation(doc.operations()[0], pool, result.schema, result.policy, name)
        findings.extend(metrics.findings)
    lines = [report.validate_operation_text(findings, metrics)]
    lines.append("한계: " + " · ".join(report.LIMITATIONS[1:4]))
    return "\n".join(lines)


@mcp.tool()
@safe
def operation_metrics() -> str:
    """불러온 오퍼레이션마다 깊이·정적 비용·별칭·루트 필드·최대 목록값·목록 중첩·introspection 을 표로 보여준다."""
    _need_schema()
    result = audit_mod.audit_bundle(_BUNDLE)
    return report.metrics_text(result)


# --------------------------------------------------------------------------- 감사·발견


@mcp.tool()
@safe
def audit(limit: int = 20, grouped: bool = False) -> str:
    """점수·판정(통과/주의/보류)과 걸린 규칙 — limit 건까지, grouped=True 면 심각도별로 묶어서."""
    _need_anything()
    result = audit_mod.audit_bundle(_BUNDLE)
    _STATE["baseline"] = _STATE.get("last")
    _STATE["last"] = result
    return report.audit_text(_BUNDLE, result, limit=limit, grouped=grouped)


@mcp.tool()
@safe
def findings(area: str = "", severity: str = "") -> str:
    """걸린 규칙 목록 — area(schema·design·op·cost·diff·policy) · severity(block·warn·note·hold) 로 거른다."""
    _need_anything()
    if area and area not in AREA_ORDER:
        raise ValueError(f"그런 영역이 없습니다: {area} — {', '.join(AREA_ORDER)}")
    if severity and severity not in (BLOCK, WARN, NOTE, HOLD):
        raise ValueError("severity 는 block · warn · note · hold 중 하나입니다")
    result = audit_mod.audit_bundle(_BUNDLE)
    lines = report.finding_lines(result, limit=None, area=area or None, severity=severity or None)
    if not lines:
        return "걸린 규칙이 없습니다"
    return "\n".join(lines) + f"\n— {len(lines)}건"


@mcp.tool()
@safe
def compare_schemas(baseline_text: str = "", limit: int = 30) -> str:
    """불러온 스키마를 기준선과 비교해 breaking/dangerous/compatible 변화를 보여준다.
    baseline_text 를 비우면 load_baseline 으로 읽어 둔 기준선을 쓴다."""
    _need_schema()
    schema_result = audit_mod.audit_bundle(_BUNDLE)
    if schema_result.schema is None:
        raise ValueError("새 스키마를 읽지 못했습니다")
    if baseline_text.strip():
        base_doc = parse_document(baseline_text, "baseline.graphql")
        base_model = build_schema([("baseline.graphql", base_doc)])
    elif _BUNDLE.baseline_text is not None:
        base_doc = parse_document(_BUNDLE.baseline_text, _BUNDLE.baseline_file)
        base_model = build_schema([(_BUNDLE.baseline_file, base_doc)])
    else:
        raise ValueError("기준선이 없습니다 — load_baseline 또는 baseline_text 를 주세요")
    changes = diff_mod.compare_schemas(base_model, schema_result.schema)
    lines = [report.diff_changes_text(changes, limit=limit)]
    lines.append("한계: " + report.LIMITATIONS[4])
    return "\n".join(lines)


@mcp.tool()
@safe
def unused_types() -> str:
    """Query·Mutation·Subscription 에서 필드·인자·인터페이스·유니온을 따라가도 닿지 않는 타입 목록."""
    _need_schema()
    from .design import unused_types as _unused
    result = audit_mod.audit_bundle(_BUNDLE)
    if result.schema is None:
        raise ValueError("스키마를 읽지 못했습니다")
    return report.unused_types_text(_unused(result.schema))


@mcp.tool()
@safe
def harden_plan() -> str:
    """걸린 규칙을 자동 수정 가능과 사람 몫으로 나눈다."""
    _need_anything()
    result = audit_mod.audit_bundle(_BUNDLE)
    return report.plan_text(fix_mod.harden_plan(result))


@mcp.tool()
@safe
def write_fixed(out_dir: str) -> str:
    """자동 수정본을 새 폴더에 쓰고 다시 읽어 채점한다 (원본 불변·덮어쓰기 거부).
    비우는 것: 안 쓰는 변수·fragment 삭제, 익명 작업 이름, 목록 한도 초과 리터럴 깎기, @deprecated 기본 reason."""
    _need_anything()
    dest = _inside(out_dir)
    before = audit_mod.audit_bundle(_BUNDLE)
    outcome = fix_mod.fix_bundle(_BUNDLE, dest)
    _STATE["baseline"] = before
    _STATE["last"] = outcome.after
    lines = [f"새 폴더: {outcome.path}",
             f"자동 수정 {len(outcome.changes)}개" + (":" if outcome.changes else "")]
    lines.extend(f"  - {c}" for c in outcome.changes)
    if outcome.skipped:
        lines.append("건너뜀(사람 몫): " + "; ".join(outcome.skipped[:6]))
    if outcome.before and outcome.after:
        lines.append(report.compare_text(outcome.before, outcome.after))
        if outcome.after.findings:
            lines.extend(report.finding_lines(outcome.after, limit=12))
    lines.append("한계: " + " · ".join(report.LIMITATIONS[:3]))
    return "\n".join(lines)


@mcp.tool()
@safe
def compare_audits() -> str:
    """이전 기준선과 마지막 audit 을 비교 — 해결·새로 생김·남음."""
    _need_anything()
    if _STATE.get("last") is None:
        _STATE["last"] = audit_mod.audit_bundle(_BUNDLE)
    if _STATE.get("baseline") is None:
        return "이전 기준선이 없습니다 — 첫 audit 입니다. " + _STATE["last"].summary_line()
    return report.compare_text(_STATE["baseline"], _STATE["last"])


@mcp.tool()
@safe
def verification_plan() -> str:
    """실제 graphql-core·서버·트레이싱·클라이언트 팀으로 확인할 순서 (이 도구는 실행하지 않음)."""
    _need_anything()
    return report.verification_text(fix_mod.verification_plan(_BUNDLE))


@mcp.tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 목록과 개수. area: schema·design·op·cost·diff·policy."""
    if area and area not in AREA_ORDER:
        raise ValueError(f"그런 영역이 없습니다: {area} — {', '.join(AREA_ORDER)}")
    return report.catalog_text(area or None)


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나의 제목·심각도·할 일."""
    if rule not in RULES:
        raise ValueError(f"그런 규칙이 없습니다: {rule}")
    return report.explain_text(rule)


@mcp.tool()
@safe
def overview() -> str:
    """이 서버가 무엇을 하고 무엇을 하지 않는지 (불러온 묶음이 있으면 요약도)."""
    text = report.overview_text(TOOL_COUNT)
    if _BUNDLE.has_anything():
        result = audit_mod.audit_bundle(_BUNDLE)
        text += "\n\n" + report.header(_BUNDLE, result) + "\n" + result.summary_line()
    return text


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
