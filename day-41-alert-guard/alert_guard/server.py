"""MCP 배선 — 스물네 개 툴. Prometheus 규칙·Alertmanager 설정을 붙이기 전에 읽고 잰다.

    python -m alert_guard.server

    {"mcpServers": {"alert-guard": {
      "command": "python", "args": ["-m", "alert_guard.server"],
      "env": {"ALERT_GUARD_DIR": "/path/to/alert-bundle"}}}}

`ALERT_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않는다.
네트워크를 쓰지 않고, 아무것도 실행하지 않으며, 원본은 건드리지 않는다 — 새 파일만 쓴다.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path

from . import alertmanager as AM
from . import audit as audit_mod
from . import fix as fix_mod
from . import model as M
from . import report
from . import ruleset as RS
from .rule_defs import AREA_ORDER, BLOCK, HOLD, LABEL_KO, NOTE, RULES, WARN

try:
    from mcp.server.mcpserver import MCPServer
except Exception as exc:  # pragma: no cover
    raise SystemExit("mcp 패키지가 필요합니다: pip install 'mcp>=2.3,<3'") from exc

TOOL_COUNT = 24

mcp = MCPServer(
    name="alert-guard",
    title="alert-guard",
    version="0.1.0",
    instructions=(
        "Prometheus 규칙 YAML 과 Alertmanager 설정을 붙이기 전에 읽고 잽니다. 네트워크·실행 없음. "
        "load_bundle(폴더) 또는 load_rules·load_alertmanager·load_alerts·load_silences 로 묶음을 모으고, "
        "set_policy 로 scrape/evaluation 간격·기준 시각·요구 라벨·금지 수신자를 줍니다. "
        "expr_report 는 PromQL 식을 평가 없이 읽고(메트릭·함수·창·출력 라벨), rule_report 는 규칙 하나를 봅니다. "
        "audit 은 점수·판정(통과/주의/보류)과 걸린 규칙 207종을, findings 로 영역·심각도별 목록을 봅니다. "
        "route_tree·route_simulate·simulate·inhibit_report·silence_report 는 Alertmanager 의 라우팅·억제·침묵을 "
        "route.go·inhibit.go 규칙 그대로 계산합니다. harden_plan 은 자동/사람 몫을 나누고, write_fixed 는 "
        "뜻이 보존되는 수정본만 새 파일에 쓰고 다시 읽어 채점하며 compare_audits 로 전/후를 비교합니다. "
        "scrape_interval 을 주지 않으면 15초로 가정하고, 확인하지 못한 녹화 규칙은 '확인(hold)' 으로 남겨 통과로 바꾸지 않습니다."
    ),
)

_BUNDLE = M.Bundle()
_STATE: dict = {"last": None, "baseline": None}


def safe(fn):
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, FileNotFoundError, FileExistsError, KeyError, OSError) as exc:
            return f"오류: {exc}"
    return inner


def _root() -> Path | None:
    root = os.environ.get("ALERT_GUARD_DIR")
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
            raise ValueError(f"{path} 는 ALERT_GUARD_DIR 밖입니다")
    return resolved


def _write_target(path: str) -> Path:
    resolved = _inside(path)
    if resolved.exists() and resolved.is_dir():
        raise ValueError(f"{path} 는 폴더입니다")
    if resolved.suffix.lower() not in fix_mod.ALLOWED_SUFFIXES:
        raise ValueError("출력은 .yml 또는 .yaml 로 주세요")
    return resolved


def _need_something() -> None:
    if not _BUNDLE.has_anything():
        raise ValueError("먼저 무언가 불러오세요 (load_bundle · load_rules · load_alertmanager · load_alerts)")


def _opened(label: str) -> str:
    result = audit_mod.audit_bundle(_BUNDLE)
    _STATE["baseline"] = _STATE.get("last")
    _STATE["last"] = result
    lines = [f"열었습니다 — {label}", report.header(_BUNDLE), result.summary_line(), ""]
    lines.extend(report.finding_lines(result, limit=4))
    return "\n".join(lines)


def _parse_labels(text: str) -> dict[str, str]:
    labels: dict[str, str] = {}
    for chunk in text.replace("\n", ",").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "=" not in chunk:
            raise ValueError(f"라벨은 key=value 형식입니다: {chunk}")
        key, value = chunk.split("=", 1)
        labels[key.strip()] = value.strip()
    return labels


# --------------------------------------------------------------------------- 불러오기

@mcp.tool()
@safe
def reset() -> str:
    """불러온 규칙·Alertmanager 설정·알림·침묵·기준을 전부 지운다."""
    global _BUNDLE
    _BUNDLE = M.Bundle()
    _STATE["last"] = None
    _STATE["baseline"] = None
    return "초기화했습니다 — 규칙 0 · Alertmanager 없음 · 알림 0"


@mcp.tool()
@safe
def load_bundle(path: str) -> str:
    """폴더 하나를 묶음으로 읽는다 — 규칙 YAML · alertmanager*.yml · alerts.yaml · silences.yaml · policy.yaml."""
    resolved = _inside(path)
    if not resolved.is_dir():
        raise ValueError(f"{path} 는 폴더가 아닙니다")
    global _BUNDLE
    _BUNDLE = M.Bundle()
    M.load_bundle_dir(_BUNDLE, resolved)
    return _opened(f"묶음 {resolved}")


@mcp.tool()
@safe
def load_rules(text: str, name: str = "rules.yml") -> str:
    """Prometheus 규칙 YAML 텍스트를 읽는다 (그룹·알림·녹화 규칙)."""
    M.add_rules_text(_BUNDLE, name, text)
    return _opened(f"규칙 {name}")


@mcp.tool()
@safe
def load_alertmanager(text: str, name: str = "alertmanager.yml") -> str:
    """Alertmanager 설정 YAML 텍스트를 읽는다 (route·receivers·inhibit_rules·time_intervals)."""
    M.add_alertmanager_text(_BUNDLE, text, name)
    return _opened(f"Alertmanager {name}")


@mcp.tool()
@safe
def load_alerts(text: str) -> str:
    """알림 목록 YAML/JSON 을 읽는다 — `alerts:` 목록, 각 항목 `{labels: {...}, state: firing}`."""
    error = M.add_alerts_text(_BUNDLE, text)
    if error and error not in ("not_list",):
        return f"오류: 알림 목록을 읽지 못했다 — {error}"
    return _opened(f"알림 {len(_BUNDLE.alerts)}개")


@mcp.tool()
@safe
def load_silences(text: str) -> str:
    """침묵 목록 YAML/JSON 을 읽는다 — `matchers` 목록과 RFC3339 `startsAt`·`endsAt`·`createdBy`."""
    error = M.add_silences_text(_BUNDLE, text)
    if error and error not in ("not_list",):
        return f"오류: 침묵 목록을 읽지 못했다 — {error}"
    return _opened(f"침묵 {len(_BUNDLE.silences)}개")


@mcp.tool()
@safe
def set_policy(
    scrape_interval: str = "", evaluation_interval: str = "", now: str = "",
    required_labels: str = "", required_annotations: str = "", forbidden_receivers: str = "",
    max_for: str = "", severity_min_for: str = "", clear: bool = False,
) -> str:
    """기준을 정한다 — scrape_interval(예: 15s) · evaluation_interval · now(RFC3339 또는 epoch) ·
    required_labels(쉼표) · required_annotations(쉼표) · forbidden_receivers(쉼표) · max_for ·
    severity_min_for(`critical=2m,warning=5m`). 비운 인자는 그대로 둔다. clear=True 면 새로 쓴다."""
    sev_map = None
    if severity_min_for:
        sev_map = {}
        for chunk in severity_min_for.split(","):
            chunk = chunk.strip()
            if not chunk:
                continue
            if "=" not in chunk:
                raise ValueError(f"severity_min_for 는 severity=기간 형식입니다: {chunk}")
            key, value = chunk.split("=", 1)
            sev_map[key.strip()] = value.strip()
    now_value: float | None = None
    now_text: str | None = None
    if now:
        try:
            now_value = float(now)
        except ValueError:
            now_text = now
    pol = M.set_policy(
        _BUNDLE,
        scrape_interval=scrape_interval or None,
        evaluation_interval=evaluation_interval or None,
        now=now_value, now_text=now_text,
        required_labels=[x for x in required_labels.split(",")] if required_labels else None,
        required_annotations=[x for x in required_annotations.split(",")] if required_annotations else None,
        forbidden_receivers=[x for x in forbidden_receivers.split(",")] if forbidden_receivers else None,
        max_for=max_for or None, severity_min_for=sev_map, clear=clear,
    )
    return "기준:\n" + report.json_dumps(pol.to_dict())


# --------------------------------------------------------------------------- 보고

@mcp.tool()
@safe
def list_rules(kind: str = "") -> str:
    """불러온 규칙 목록 — alert·record·invalid 중 kind 로 걸러 볼 수 있다."""
    _need_something()
    if kind and kind not in ("alert", "record", "invalid"):
        raise ValueError("kind 는 alert · record · invalid 중 하나입니다")
    lines: list[str] = []
    for f in _BUNDLE.rule_files:
        for g in f.groups:
            for r in g.rules:
                if r.kind == "invalid" and not isinstance(r.raw, dict):
                    continue
                if kind and r.kind != kind:
                    continue
                extra = ""
                if r.kind == "alert" and r.for_s is not None:
                    extra += f" · for {r.for_text}"
                if r.severity:
                    extra += f" · severity {r.severity}"
                lines.append(f"[{f.name} · {g.name or '?'}] {r.kind} {r.name or '?'}{extra}" + (f" (줄 {r.line})" if r.line else ""))
    if not lines:
        return "규칙이 없습니다"
    return "\n".join(lines) + f"\n— {len(lines)}개"


@mcp.tool()
@safe
def expr_report(expr: str, scrape_interval: str = "") -> str:
    """PromQL 식 하나를 평가 없이 읽고 요약 — 종류·메트릭·함수·집계·범위 창·출력 라벨. 실패하면 이유(ParseError kind)."""
    scrape = None
    if scrape_interval:
        from .duration import parse_duration
        scrape = parse_duration(scrape_interval)
    return report.expr_report_text(expr, scrape)


@mcp.tool()
@safe
def rule_report(name: str) -> str:
    """이름(alert·record)으로 규칙 하나를 찾아 식 요약과 그 규칙에 걸린 규칙을 보여준다."""
    _need_something()
    matches = []
    for f in _BUNDLE.rule_files:
        for g in f.groups:
            for r in g.rules:
                if r.name == name:
                    matches.append((f, g, r))
    if not matches:
        raise ValueError(f"그런 이름의 규칙이 없습니다: {name}")
    lines: list[str] = []
    for f, g, r in matches:
        lines.append(f"{r.kind} {r.name} — {f.name} · 그룹 {g.name or '?'}" + (f" (줄 {r.line})" if r.line else ""))
        if r.expr is not None:
            lines.append(report.expr_report_text(r.expr_text or ""))
        elif r.expr_error is not None:
            lines.append(f"식 파싱 실패 — [{r.expr_error.kind}] {r.expr_error.message}")
        lines.append(f"for={r.for_text or '(없음)'}" + (f" · keep_firing_for={r.keep_text}" if r.keep_given else ""))
        if isinstance(r.labels, dict) and r.labels:
            lines.append("labels: " + ", ".join(f"{k}={v}" for k, v in r.labels.items()))
        if isinstance(r.annotations, dict) and r.annotations:
            lines.append("annotations: " + ", ".join(f"{k}" for k in r.annotations))
        result = audit_mod.audit_bundle(_BUNDLE)
        own = [x for x in result.findings if x.where and x.where.startswith(r.where)]
        lines.append(f"이 규칙에 걸린 것 {len(own)}건")
        for x in own[:12]:
            lines.append(f"  [{x.rule}] {x.detail}")
    return "\n".join(lines)


@mcp.tool()
@safe
def audit(limit: int = 20, grouped: bool = False) -> str:
    """점수·판정(통과/주의/보류)과 걸린 규칙 — limit 건까지, grouped=True 면 심각도별로 묶어서."""
    _need_something()
    result = audit_mod.audit_bundle(_BUNDLE)
    _STATE["baseline"] = _STATE.get("last")
    _STATE["last"] = result
    return report.audit_text(_BUNDLE, result, limit=limit, grouped=grouped)


@mcp.tool()
@safe
def findings(area: str = "", severity: str = "") -> str:
    """걸린 규칙 목록 — area(bundle·group·rule·expr·template·record·am_route·am_sim·policy) ·
    severity(block·warn·note·hold) 로 거른다."""
    _need_something()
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
def route_tree() -> str:
    """Alertmanager 라우트 트리·수신자·억제 규칙·시간 간격 — 실효 group_by·대기·반복 값을 상속해서 보여준다."""
    if _BUNDLE.alertmanager is None:
        raise ValueError("불러온 Alertmanager 설정이 없습니다 — load_alertmanager 로 넣으세요")
    return report.alertmanager_report_text(_BUNDLE.alertmanager)


@mcp.tool()
@safe
def route_simulate(labels: str = "", alertname: str = "") -> str:
    """라벨 하나(`severity=critical,team=api,alertname=HighErrorRate`)를 넣고 어느 수신자·묶음으로 가고
    침묵·억제되는지 계산한다 (Alertmanager route.go·inhibit.go 규칙 그대로)."""
    if _BUNDLE.alertmanager is None or _BUNDLE.alertmanager.route is None:
        raise ValueError("Alertmanager 라우트가 없습니다 — load_alertmanager 로 넣으세요")
    parsed = _parse_labels(labels)
    if alertname:
        parsed["alertname"] = alertname
    if not parsed:
        raise ValueError("labels 를 주세요 (예: alertname=HighErrorRate,severity=critical)")
    return report.route_simulate_text(_BUNDLE, parsed)


@mcp.tool()
@safe
def simulate() -> str:
    """불러온 알림 전부를 시뮬레이션 — 수신자·묶음 라벨·침묵·억제."""
    return report.simulation_text(_BUNDLE)


@mcp.tool()
@safe
def inhibit_report() -> str:
    """억제 규칙 목록과, 지금 알림 기준으로 억제되는 알림."""
    return report.inhibit_text(_BUNDLE)


@mcp.tool()
@safe
def silence_report() -> str:
    """침묵 목록의 상태(활성·예정·만료)와 만든 사람."""
    return report.silence_text(_BUNDLE)


@mcp.tool()
@safe
def harden_plan() -> str:
    """걸린 규칙을 자동 수정 가능과 사람 몫으로 나눈다."""
    _need_something()
    result = audit_mod.audit_bundle(_BUNDLE)
    return report.harden_plan_text(fix_mod.harden_plan(result))


@mcp.tool()
@safe
def write_fixed(target: str = "", out: str = "") -> str:
    """자동 수정본을 새 파일에 쓰고 다시 읽어 채점한다 (원본 불변·덮어쓰기 거부).
    target: 비우면 규칙 파일 하나 · `alertmanager` · 파일 이름. out: 새 .yml 경로."""
    _need_something()
    if not out:
        raise ValueError("out 으로 새 파일 경로(.yml)를 주세요")
    dest = _write_target(out)
    before = audit_mod.audit_bundle(_BUNDLE)
    lowered = target.lower()
    if lowered == "alertmanager" or (not lowered and _BUNDLE.alertmanager is not None and not _BUNDLE.rule_files):
        outcome = fix_mod.apply_alertmanager_fix(_BUNDLE, str(dest), before)
    else:
        if not _BUNDLE.rule_files:
            raise ValueError("불러온 규칙 파일이 없습니다")
        entry = None
        if not lowered:
            if len(_BUNDLE.rule_files) != 1:
                raise ValueError("규칙 파일이 여럿입니다 — target 에 파일 이름을 주세요: "
                                 + ", ".join(f.name for f in _BUNDLE.rule_files))
            entry = _BUNDLE.rule_files[0]
        else:
            for f in _BUNDLE.rule_files:
                if f.name == target or f.name.startswith(target) or target in f.name:
                    entry = f
                    break
            if entry is None:
                raise ValueError(f"그런 규칙 파일이 없습니다: {target}")
        outcome = fix_mod.apply_rules_fix(_BUNDLE, entry, str(dest), before)
    _STATE["baseline"] = before
    _STATE["last"] = outcome.after
    lines = [f"새 파일: {outcome.path}",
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
    _need_something()
    if _STATE.get("last") is None:
        _STATE["last"] = audit_mod.audit_bundle(_BUNDLE)
    if _STATE.get("baseline") is None:
        return "이전 기준선이 없습니다 — 첫 audit 입니다. " + _STATE["last"].summary_line()
    return report.compare_text(_STATE["baseline"], _STATE["last"])


@mcp.tool()
@safe
def verification_plan() -> str:
    """실제 promtool·amtool·Prometheus·Alertmanager 로 확인할 순서 (이 도구는 실행하지 않음)."""
    _need_something()
    return report.verification_text(fix_mod.verification_plan(_BUNDLE))


@mcp.tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 목록과 개수. area: bundle·group·rule·expr·template·record·am_route·am_sim·policy."""
    if area and area not in AREA_ORDER:
        raise ValueError(f"그런 영역이 없습니다: {area} — {', '.join(AREA_ORDER)}")
    return report.catalog_text(area or None)


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나의 제목·심각도·할 일·근거."""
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
        text += "\n\n" + report.header(_BUNDLE) + "\n" + result.summary_line()
    return text


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
