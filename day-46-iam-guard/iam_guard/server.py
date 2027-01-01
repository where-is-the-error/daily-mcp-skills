"""MCP 배선 — 스물일곱 툴. AWS IAM 정책 JSON 을 붙이기 전에 읽고 잰다.

    python -m iam_guard.server

    {"mcpServers": {"iam-guard": {
      "command": "python", "args": ["-m", "iam_guard.server"],
      "env": {"IAM_GUARD_DIR": "/path/to/policies"}}}}

`IAM_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않는다.
`IAM_GUARD_ACTION_DB` 로 액션 표 파일을 바꿀 수 있다(없으면 확인(hold)으로 남긴다).
네트워크를 쓰지 않고, 아무것도 실행하지 않으며, 원본은 건드리지 않는다 — 새 파일만 쓴다.
"""

from __future__ import annotations

import functools
import json
import os
import re
from pathlib import Path

from . import __version__
from .actions import LEVEL_KO, LEVEL_ORDER, get_db, parse_pattern
from .audit import audit_file as audit_file_mod, audit_policy, compare_audits as compare_audits_mod
from .diff import diff_documents, diff_lines
from .fix import plan_fixes as plan_fixes_mod, write_fixed as write_fixed_mod
from .lint import lint_policy
from .policy import CONTEXT_CHOICES, KIND_CHOICES, load_file, load_text as load_text_mod
from .report import (
    action_lines,
    area_lines,
    catalog_lines,
    compare_lines,
    condition_lines,
    explain_lines,
    finding_lines,
    grouped_lines,
    header,
    overview_lines,
    principal_lines,
    resource_lines,
    size_lines,
    statement_lines,
    trust_lines,
    wildcard_lines,
)
from .rule_defs import AREA_ORDER, RULE_COUNT, RULES, SEVERITY_ORDER

try:
    from mcp.server.mcpserver import MCPServer
except Exception as exc:  # pragma: no cover
    raise SystemExit("mcp 패키지가 필요합니다: pip install 'mcp>=2.3,<3'") from exc

TOOL_COUNT = 27

mcp = MCPServer(
    name="iam-guard",
    title="iam-guard",
    version=__version__,
    instructions=(
        "AWS IAM 정책 JSON 을 붙이기 전에 읽고 잽니다. 읽기 전용 · 오프라인 · 실행 없음. "
        "load_policy(파일) 또는 load_text(텍스트)로 정책을 읽습니다(kind auto 면 문장을 보고 신원·리소스·신뢰·SCP 를 정합니다). "
        "stats·statements_report·actions_report·wildcards_report·resources_report·principals_report·"
        "conditions_report·trust_report 로 살펴보고, "
        f"audit 는 점수·판정과 걸린 규칙 {RULE_COUNT}종을, release_gate 는 통과/주의/보류 판정만, findings 는 영역·심각도별 목록을 봅니다. "
        "audit_file 은 경로의 파일 하나만 검사합니다. explain_action·expand_action·check_actions 는 액션 이름과 와일드카드를 풀어 "
        "접근 수준(권한 관리·쓰기·읽기…)과 가까운 액션을 보여 줍니다. "
        "plan_fixes·write_fixed 는 뜻이 보존되는 수정만 새 파일에 쓰고 다시 채점하며, compare_audits·diff_policies 로 전/후를 비교합니다. "
        "모르는 것은 통과로 바꾸지 않고 확인(hold)으로 남깁니다."
    ),
)

_POLICY = None
_STATE: dict = {"last": None, "prev": None}


def safe(fn):
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, FileNotFoundError, FileExistsError, KeyError, OSError) as exc:
            return f"오류: {exc}"
    return inner


def _root() -> Path | None:
    root = os.environ.get("IAM_GUARD_DIR")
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
            raise ValueError(f"{path} 는 IAM_GUARD_DIR 밖입니다")
    return resolved


def _need():
    if _POLICY is None:
        raise ValueError("먼저 정책을 불러오세요 (load_policy · load_text)")
    return _POLICY


def _opened(label: str, doc) -> str:
    result = audit_policy(doc)
    _STATE["prev"] = None
    _STATE["last"] = result
    lines = [f"열었습니다 — {label}", header(doc, result), result.summary_line(), ""]
    lines.extend(finding_lines(result, limit=4))
    return "\n".join(lines)


# --------------------------------------------------------------------------- 불러오기


@mcp.tool()
@safe
def reset() -> str:
    """불러온 정책을 지운다."""
    global _POLICY
    _POLICY = None
    _STATE.update({"last": None, "prev": None})
    return "초기화했습니다 — 정책 없음"


@mcp.tool()
@safe
def load_policy(path: str, kind: str = "auto", context: str = "managed") -> str:
    """정책 JSON 파일 하나를 읽는다. kind(auto·identity·resource·trust·scp) · context(크기 상한 기준)."""
    global _POLICY
    resolved = _inside(path)
    _POLICY = load_file(resolved, kind=kind, context=context)
    return _opened(str(resolved), _POLICY)


@mcp.tool()
@safe
def load_text(text: str, name: str = "inline.json", kind: str = "auto", context: str = "managed") -> str:
    """정책 JSON 텍스트를 읽는다."""
    global _POLICY
    _POLICY = load_text_mod(text, name=name, kind=kind, context=context)
    return _opened(name, _POLICY)


# --------------------------------------------------------------------------- 보기


@mcp.tool()
@safe
def stats() -> str:
    """정책 규모 — 문장·액션·리소스·주체·조건·크기·펼친 액션 수·접근 수준 분포."""
    doc = _need()
    result = audit_policy(doc)
    payload = dict(result.stats)
    payload.update({"file": doc.name, "kind": result.kind, "kind_label": result.kind_label,
                    "context": result.context, "context_label": result.context_label,
                    "score": result.score, "verdict": result.verdict, "counts": result.counts})
    return json.dumps(payload, ensure_ascii=False, indent=2)


@mcp.tool()
@safe
def statements_report(limit: int = 20) -> str:
    """문장 목록 — 번호·줄·Effect·액션/리소스 개수·주체·조건·Sid."""
    return "\n".join(statement_lines(_need(), limit=limit))


@mcp.tool()
@safe
def actions_report(limit: int = 30) -> str:
    """액션 목록 — 액션마다 아는 액션인지·접근 수준·와일드카드 펼침 개수."""
    return "\n".join(action_lines(_need(), get_db(), limit=limit))


@mcp.tool()
@safe
def wildcards_report(limit: int = 20) -> str:
    """와일드카드 액션 — 무엇을 몇 개까지 펼치는지, 권한 관리 액션이 몇 개인지."""
    return "\n".join(wildcard_lines(_need(), get_db(), limit=limit))


@mcp.tool()
@safe
def resources_report(limit: int = 20) -> str:
    """리소스 목록 — ARN 이면 파티션·서비스·리전·계정을 같이 보여 준다."""
    return "\n".join(resource_lines(_need(), limit=limit))


@mcp.tool()
@safe
def principals_report(limit: int = 30) -> str:
    """주체 목록 — Principal 종류(AWS·Service·Federated·CanonicalUser)와 값."""
    return "\n".join(principal_lines(_need(), limit=limit))


@mcp.tool()
@safe
def conditions_report(limit: int = 30) -> str:
    """조건 목록 — 연산자·키·값과 연산자/키 종류 요약."""
    return "\n".join(condition_lines(_need(), limit=limit))


@mcp.tool()
@safe
def trust_report() -> str:
    """신뢰 정책 보고 — 문장별 주체·액션·조건."""
    return "\n".join(trust_lines(_need()))


@mcp.tool()
@safe
def size_report(context: str = "") -> str:
    """정책 크기 — 공백을 뺀 글자 수와 상한까지 남은 자리 (context 를 주면 그 상한으로)."""
    doc = _need()
    if context:
        if context not in CONTEXT_CHOICES:
            raise ValueError(f"모르는 context {context!r} — {' · '.join(CONTEXT_CHOICES)}")
        from .policy import CONTEXT_LIMITS, CONTEXT_LABEL

        size = doc.size_chars
        limit = CONTEXT_LIMITS[context]
        pct = size / limit * 100
        return (f"{doc.name} — {CONTEXT_LABEL[context]} 상한 {limit:,}자 (공백 제외)\n"
                f"현재 {size:,}자 ({pct:.1f}%) · " + (f"남은 자리 {limit - size:,}자" if size <= limit
                                                     else f"초과 {size - limit:,}자"))
    return "\n".join(size_lines(doc))


# --------------------------------------------------------------------------- 감사


@mcp.tool()
@safe
def audit(limit: int = 20, grouped: bool = False) -> str:
    """채점 — 점수·판정과 걸린 규칙 목록 (grouped=True 면 규칙별로 묶어서)."""
    doc = _need()
    result = audit_policy(doc)
    _STATE["last"] = result
    lines = [header(doc, result), result.summary_line(), ""]
    if grouped:
        lines.extend(grouped_lines(result, limit=limit))
    else:
        lines.extend(finding_lines(result, limit=limit))
    return "\n".join(lines)


@mcp.tool()
@safe
def release_gate() -> str:
    """판정만 — 통과(PASS) / 주의(WARN) / 보류(FAIL)."""
    doc = _need()
    result = audit_policy(doc)
    _STATE["last"] = result
    c = result.counts
    if result.verdict == "pass":
        head = f"GATE: 통과 (PASS) · 점수 {result.score}/100 · {doc.name}"
    elif result.verdict == "warn":
        head = (f"GATE: 주의 (WARN) · 점수 {result.score}/100 · 막음 {c['block']} · 주의 {c['warn']} · {doc.name}")
    else:
        head = (f"GATE: 보류 (FAIL) · 점수 {result.score}/100 · 막음 {c['block']} · 확인 {c['hold']} · {doc.name}")
    return head + "\n" + result.summary_line()


@mcp.tool()
@safe
def findings(area: str = "", severity: str = "", limit: int = 20, offset: int = 0) -> str:
    """지적 목록 — 영역(doc·stmt·act·res·prin·trust·cond·risk)과 심각도(block·warn·note·hold)로 거른다."""
    doc = _need()
    if area and area not in AREA_ORDER:
        raise ValueError(f"모르는 영역 {area!r} — {' · '.join(AREA_ORDER)}")
    if severity and severity not in SEVERITY_ORDER:
        raise ValueError(f"모르는 심각도 {severity!r} — {' · '.join(SEVERITY_ORDER)}")
    result = audit_policy(doc)
    subset = [f for f in result.findings
              if (not area or f.area == area) and (not severity or f.severity == severity)]
    from .audit import summarize

    sub = summarize(subset, None)
    lines = [result.summary_line(), f"조건에 맞는 지적 {len(subset)}건"]
    lines.extend(finding_lines(sub, limit=limit, offset=offset))
    return "\n".join(lines)


@mcp.tool()
@safe
def area_report() -> str:
    """영역별 집계 — 어느 영역에서 무엇이 걸렸는지."""
    doc = _need()
    result = audit_policy(doc)
    return "\n".join([result.summary_line(), ""] + area_lines(result))


@mcp.tool()
@safe
def audit_file(path: str, kind: str = "auto", context: str = "managed") -> str:
    """경로의 정책 파일 하나만 검사한다 (불러온 상태는 그대로)."""
    resolved = _inside(path)
    doc, result = audit_file_mod(resolved, kind=kind, context=context)
    lines = [header(doc, result), result.summary_line(), ""]
    lines.extend(finding_lines(result, limit=20))
    return "\n".join(lines)


# --------------------------------------------------------------------------- 액션 조회


def _explain_one(value: str) -> list[str]:
    db = get_db()
    if db.error:
        raise ValueError(db.error)
    pat = parse_pattern(value)
    if not pat.valid:
        return [f"'{value}' — {pat.error}"]
    if pat.is_all:
        perm = [e for e in db.list if "P" in e.levels]
        return [f"\"*\" = 전체 액션 {len(db.list):,}개 · 서비스 {len(db.services)}개 · 권한 관리 {len(perm):,}개",
                "권한 관리 예: " + ", ".join(e.name for e in perm[:5])]
    if not db.has_service(pat.service):
        sug = db.service_suggest(pat.service)
        return [f"서비스 '{pat.service}' 를 모른다" + (f" · 혹시 {', '.join(sug)}?" if sug else "")]
    if pat.wildcard_kind == "":
        entry = db.lookup(f"{pat.service}:{pat.action}")
        if entry is None:
            sug = db.suggest(pat.service, pat.action)
            return [f"'{pat.service}:{pat.action}' — 그 서비스에 없는 액션이다"
                    + (f" · 혹시 {', '.join(sug)}?" if sug else " · 비슷한 액션 없음")]
        levels = " · ".join(f"{LEVEL_KO[c]}({c})" for c in LEVEL_ORDER if c in entry.levels) or "모름"
        lines = [f"{entry.name} — 접근 수준 {levels}"]
        if entry.name != f"{pat.service}:{pat.action}":
            lines.append(f"정본 표기: {entry.name} (액션 이름은 대소문자를 가리지 않는다)")
        if "P" in entry.levels:
            lines.append("권한 관리(Permissions management) 액션 — 권한을 바꿀 수 있다")
        return lines
    entries = db.expand(pat.service, pat.action)
    if not entries:
        return [f"'{value}' 와 맞는 액션이 없다"]
    counts = {c: sum(1 for e in entries if c in e.levels) for c in LEVEL_ORDER}
    lines = [f"{value} → {len(entries)}개 액션",
             "접근 수준: " + " · ".join(f"{LEVEL_KO[c]} {counts[c]}" for c in LEVEL_ORDER if counts[c])]
    perm = [e.name for e in entries if "P" in e.levels]
    if perm:
        lines.append(f"권한 관리 {len(perm)}개: {', '.join(perm[:5])}" + (f" 외 {len(perm) - 5}개" if len(perm) > 5 else ""))
    lines.append("예: " + ", ".join(e.name for e in entries[:8]) + (" …" if len(entries) > 8 else ""))
    return lines


@mcp.tool()
@safe
def explain_action(value: str) -> str:
    """액션 이름 또는 패턴 하나를 설명한다 — 아는 액션인지, 접근 수준, 가까운 이름, 펼친 개수."""
    return "\n".join(_explain_one(value))


@mcp.tool()
@safe
def check_actions(values: str) -> str:
    """액션 여러 개를 한 번에 확인한다 (쉼표·공백·줄바꿈으로 구분)."""
    tokens = [t for t in re.split(r"[\s,;]+", values.strip()) if t]
    if not tokens:
        raise ValueError("확인할 액션이 없습니다")
    lines = [f"액션 {len(tokens)}개"]
    for token in tokens:
        lines.append(f"· {token}")
        for line in _explain_one(token):
            lines.append(f"    {line}")
    return "\n".join(lines)


@mcp.tool()
@safe
def expand_action(pattern: str) -> str:
    """액션 패턴(예: s3:Get*, iam:*, *)이 실제로 몇 개 액션과 맞는지 펼친다."""
    return "\n".join(_explain_one(pattern))


# --------------------------------------------------------------------------- 고치기·비교


@mcp.tool()
@safe
def plan_fixes() -> str:
    """자동으로 고칠 수 있는 것만 목록으로 보여 준다 (뜻이 보존되는 것만)."""
    doc = _need()
    plan = plan_fixes_mod(doc)
    if not plan.changes:
        return "고칠 것이 없습니다"
    lines = [f"자동 수정 {len(plan.changes)}건 — 뜻 지문 보존 {plan.before_fingerprint_len}문장"]
    for c in plan.changes[:30]:
        lines.append(f"  [{c.rule}] {c.detail}")
    if len(plan.changes) > 30:
        lines.append(f"  … 외 {len(plan.changes) - 30}건")
    return "\n".join(lines)


@mcp.tool()
@safe
def write_fixed(out_path: str) -> str:
    """뜻이 보존되는 수정만 새 파일에 쓰고 다시 읽어 채점한다 (원본 불변 · 이미 있으면 거부)."""
    global _POLICY
    doc = _need()
    out = _inside(out_path)
    res = write_fixed_mod(doc, out)
    _STATE["prev"] = res.before
    _STATE["last"] = res.after
    _POLICY = res.fixed_doc
    lines = [f"새 파일에 썼습니다 — {res.path} · 자동 적용 {len(res.changes)}건"]
    for c in res.changes[:20]:
        lines.append(f"  [{c.rule}] {c.detail}")
    lines.extend(compare_lines(res.comparison))
    return "\n".join(lines)


@mcp.tool()
@safe
def compare_audits() -> str:
    """write_fixed 전후의 점수·판정·해결 규칙을 비교한다."""
    before, after = _STATE.get("prev"), _STATE.get("last")
    if before is None or after is None:
        raise ValueError("고치기 전후가 없습니다 — write_fixed 뒤에 볼 수 있습니다")
    return "\n".join(compare_lines(compare_audits_mod(before, after)))


@mcp.tool()
@safe
def diff_policies(base: str, current: str) -> str:
    """두 정책 파일의 차이 — 더해진 문장·빠진 문장·크기·Version."""
    a = load_file(_inside(base))
    b = load_file(_inside(current))
    return "\n".join(diff_lines(diff_documents(a, b)))


# --------------------------------------------------------------------------- 규칙


@mcp.tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 목록 (area 로 거른다: doc·stmt·act·res·prin·trust·cond·risk)."""
    if area and area not in AREA_ORDER:
        raise ValueError(f"모르는 영역 {area!r} — {' · '.join(AREA_ORDER)}")
    return "\n".join(catalog_lines(area or None))


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나의 영역·심각도·자동수정 여부."""
    if rule not in RULES:
        raise ValueError(f"모르는 규칙 {rule!r}")
    return "\n".join(explain_lines(rule))


@mcp.tool()
@safe
def overview() -> str:
    """무엇을 보고 무엇을 안 보는지 요약."""
    return "\n".join(overview_lines())


def main() -> None:  # pragma: no cover - MCP 진입점
    mcp.run()


if __name__ == "__main__":  # pragma: no cover
    main()
