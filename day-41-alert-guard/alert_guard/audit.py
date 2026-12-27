"""규칙 엔진 — 묶음 하나를 재서 점수·판정·걸린 규칙을 낸다.

아무것도 실행하지 않는다: Prometheus·Alertmanager 설정을 읽고, 식이 규칙 파일에 쓰여도 되는지,
라우팅이 알림을 어디로 보내는지, 억제·침묵이 걸리는지를 정적으로 계산한다.
확인하지 못한 것(다른 파일의 녹화 규칙 등)은 '확인(hold)' 으로 남겨 통과로 바꾸지 않는다.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlsplit

from . import alertmanager as AM
from . import promql as P
from . import ruleset as RS
from . import templates as T
from .model import Bundle, Policy
from .rule_defs import AREA_ORDER, BLOCK, HOLD, LABEL_KO, NOTE, PENALTY, RULES, WARN

SEVERITY_ORDER = {BLOCK: 0, HOLD: 1, WARN: 2, NOTE: 3}
DAY = 86400.0
MAX_SILENCE_S = 7 * DAY


@dataclass
class Finding:
    rule: str
    detail: str
    where: str | None
    severity: str
    title: str
    hint: str

    def as_dict(self) -> dict:
        return {"rule": self.rule, "severity": self.severity, "title": self.title, "detail": self.detail,
                "where": self.where, "hint": self.hint}


@dataclass
class AuditResult:
    findings: list[Finding] = field(default_factory=list)
    score: int = 100
    verdict: str = "pass"
    counts: dict = field(default_factory=dict)
    area_counts: dict = field(default_factory=dict)

    @property
    def rules_hit(self) -> set[str]:
        return {f.rule for f in self.findings}

    def by_severity(self) -> list[Finding]:
        return sorted(self.findings, key=lambda f: (SEVERITY_ORDER.get(f.severity, 9), f.rule, f.where or ""))

    def by_area(self, area: str) -> list[Finding]:
        return [f for f in self.by_severity() if RULES[f.rule].area == area]

    def verdict_ko(self) -> str:
        return {"pass": "통과", "warn": "주의", "hold": "보류"}[self.verdict]

    def summary_line(self) -> str:
        c = self.counts
        return (f"점수 {self.score}/100 · 판정 {self.verdict_ko()} "
                f"(막음 {c.get(BLOCK, 0)} · 주의 {c.get(WARN, 0)} · 참고 {c.get(NOTE, 0)} · 확인 {c.get(HOLD, 0)})")

    def as_dict(self) -> dict:
        return {"score": self.score, "verdict": self.verdict, "verdict_ko": self.verdict_ko(),
                "counts": dict(self.counts), "area_counts": dict(self.area_counts),
                "findings": [f.as_dict() for f in self.findings]}


class _Collector:
    def __init__(self) -> None:
        self.findings: list[Finding] = []
        self._seen: set[tuple[str, str | None, str]] = set()

    def add(self, rule_id: str, detail: str = "", where: str | None = None) -> None:
        if rule_id not in RULES:
            raise KeyError(f"카탈로그에 없는 규칙: {rule_id}")
        key = (rule_id, where, detail)
        if key in self._seen:
            return
        self._seen.add(key)
        rule = RULES[rule_id]
        self.findings.append(Finding(rule=rule.id, detail=detail, where=where, severity=rule.severity,
                                     title=rule.title, hint=rule.hint))


def _finish(c: _Collector) -> AuditResult:
    counts = {sev: 0 for sev in (BLOCK, WARN, NOTE, HOLD)}
    area_counts = {area: 0 for area in AREA_ORDER}
    for f in c.findings:
        counts[f.severity] += 1
        area_counts[RULES[f.rule].area] += 1
    score = max(0, 100 - sum(PENALTY[f.severity] for f in c.findings))
    if counts[BLOCK] or counts[HOLD]:
        verdict = "hold"
    elif counts[WARN]:
        verdict = "warn"
    else:
        verdict = "pass"
    return AuditResult(findings=list(c.findings), score=score, verdict=verdict, counts=counts,
                       area_counts=area_counts)


# --------------------------------------------------------------------------- PromQL 감사

SUFFIX_COUNTER = ("_total", "_count", "_sum", "_bucket", "_created")
KIND_TO_RULE = {
    "unexpected_token": "expr-unexpected-token",
    "unexpected_eof": "expr-unexpected-eof",
    "unclosed_paren": "expr-unclosed-paren",
    "unclosed_brace": "expr-unclosed-brace",
    "unclosed_bracket": "expr-unclosed-bracket",
    "unclosed_string": "expr-unclosed-string",
    "unknown_function": "expr-unknown-function",
    "arity": "expr-arity",
    "arg_type": "expr-arg-type",
    "invalid_regex": "expr-invalid-regex",
    "invalid_duration": "expr-invalid-duration",
    "empty_selector": "expr-empty-selector",
    "bad_label": "expr-bad-label-name",
    "bad_matcher": "expr-bad-matcher",
    "unexpected_char": "expr-parse-error",
    "scalar_comparison_no_bool": "expr-scalar-comparison-no-bool",
    "set_op_scalar": "expr-set-op-scalar",
}
PREDICATE_FUNCS = {"absent", "absent_over_time"}


def _unwrap_paren(node: P.Node | None) -> P.Node | None:
    while isinstance(node, P.Paren):
        node = node.expr
    return node


def _is_predicate(node: P.Node | None) -> bool:
    node = _unwrap_paren(node)
    if isinstance(node, P.Binary) and node.op in P.COMPARISON_OPS:
        return True
    if isinstance(node, P.Call) and node.func in PREDICATE_FUNCS:
        return True
    if isinstance(node, P.Binary) and node.op in P.SET_OPS:
        return _is_predicate(node.left) or _is_predicate(node.right)
    return False


def map_parse_error(exc: P.ParseError) -> str:
    if exc.kind == "empty_expr":
        return "rule-expr-empty"
    rule_id = KIND_TO_RULE.get(exc.kind, "expr-parse-error")
    if exc.kind == "unexpected_token" and "기간 토큰" in exc.message:
        return "expr-invalid-duration"
    return rule_id


def _audit_expr(c: _Collector, expr: P.Node, *, where: str, is_alert: bool, is_record: bool,
                scrape: float, eval_interval: float) -> None:
    # 매처
    for sel in P.vector_selectors(expr):
        by_label: dict[str, list[P.Matcher]] = {}
        for m in sel.matchers:
            if m.name == "__name__":
                continue
            by_label.setdefault(m.name, []).append(m)
            if not m.regex_ok and m.regex_problem:
                c.add("expr-regex-re2-unsupported", f"`{m.name}{m.op}\"{m.value}\"` — {m.regex_problem}", where)
        for name, items in by_label.items():
            if len(items) > 1:
                c.add("expr-duplicate-matcher", f"`{name}` 에 매처 {len(items)}개", where)
                eq_values = {m.value for m in items if m.op == "="}
                if len(eq_values) > 1:
                    c.add("expr-conflicting-matchers",
                          f"`{name}` = " + ", ".join(repr(v) for v in sorted(eq_values)), where)
    # 함수
    for call in P.calls(expr):
        spec = P.FUNCTIONS.get(call.func)
        if spec and spec.experimental:
            c.add("expr-experimental-function", f"`{call.func}()`", where)
        if call.func in ("label_replace", "label_join"):
            if is_alert:
                c.add("expr-label-replace-in-alert", f"`{call.func}()`", where)
        if call.func == "histogram_quantile" and len(call.args) == 2:
            q = call.args[0]
            if isinstance(q, P.NumberLit) and not (0 <= q.value <= 1):
                c.add("expr-histogram-quantile-range", f"분위수 {q.value} 는 0~1 밖이다", where)
            vector = call.args[1]
            info = P.label_info(vector)
            if "le" in info.excluded or (info.closed is not None and "le" not in info.closed):
                c.add("expr-histogram-quantile-no-le", "집계 뒤 `le` 라벨이 남지 않는다", where)
            metric_names = P.metrics(vector)
            if metric_names and not any(m.endswith("_bucket") or ":" in m for m in metric_names) \
                    and not any(cc.func in P.HISTOGRAM_FUNCS for cc in P.calls(vector)):
                c.add("expr-histogram-quantile-not-bucket",
                      "메트릭 " + ", ".join(sorted(metric_names)[:3]) + " 는 `_bucket` 으로 끝나지 않는다", where)
        if call.func == "absent" and call.args:
            arg = call.args[0]
            if isinstance(arg, P.VectorSelector):
                selective = [m for m in arg.matchers if m.op == "=" and m.value != "" and m.name != "__name__"]
                if not selective:
                    c.add("expr-absent-plain",
                          f"`absent({arg.metric or '{…}'})` 에 `라벨=\"값\"` 매처가 없다", where)
    # 범위 창
    for func, window, node in P.range_windows(expr):
        if func in P.COUNTER_RANGE_FUNCS or func in ("delta", "idelta", "deriv", "predict_linear",
                                                     "holt_winters", "double_exponential_smoothing"):
            if window < scrape:
                c.add("expr-window-below-scrape",
                      f"`{func}()` 창 {window:g}s < scrape {scrape:g}s", where)
            elif window < 2 * scrape:
                c.add("expr-window-below-2x-scrape",
                      f"`{func}()` 창 {window:g}s < 2×scrape {2 * scrape:g}s", where)
            elif window < 4 * scrape:
                c.add("expr-window-below-4x-scrape",
                      f"`{func}()` 창 {window:g}s < 4×scrape {4 * scrape:g}s", where)
        if func == "irate" and window > 300:
            c.add("expr-irate-window-large", f"`irate()` 창 {window:g}s > 5m", where)
        if func == "absent_over_time" and window < 2 * eval_interval:
            c.add("expr-absent-over-time-window",
                  f"`absent_over_time()` 창 {window:g}s < 2×평가 주기 {2 * eval_interval:g}s", where)
    # counter 함수에 게이지 메트릭
    for call in P.calls(expr):
        if call.func not in P.COUNTER_RANGE_FUNCS:
            continue
        rng = P.range_selector_of_call(call)
        inner = rng.expr if isinstance(rng, P.MatrixSelector) else None
        metric = inner.metric if isinstance(inner, P.VectorSelector) else None
        if metric and ":" not in metric and not metric.endswith(SUFFIX_COUNTER) \
                and not metric.startswith("histogram_") and not metric.startswith("prometheus_rule_"):
            c.add("expr-rate-on-gauge", f"`{call.func}({metric}[…])` — 이름이 카운터 접미사로 끝나지 않는다", where)
    # 집계
    for agg in P.aggregates(expr):
        if agg.grouping and len(agg.grouping) != len(set(agg.grouping)):
            dups = sorted({x for x in agg.grouping if agg.grouping.count(x) > 1})
            c.add("expr-aggregation-duplicate-label", f"`{agg.op.lower()}` — {', '.join(dups)}", where)
        if agg.op in ("topk", "bottomk") and is_alert:
            c.add("expr-topk-in-alert", f"`{agg.op}(…)`", where)
        # 집계 안쪽 비교가 bool 없이 거르기만 하는가
        inner_arg = agg.args[-1] if agg.args else None
        inner = _unwrap_paren(inner_arg)
        if isinstance(inner, P.Binary) and inner.op in P.COMPARISON_OPS and not inner.bool_mod:
            c.add("expr-comparison-in-agg-without-bool",
                  f"`{agg.op.lower()}(… {inner.op} …)` — `bool` 수정자가 없다", where)
    # 서브쿼리 step 없음
    for node in P.walk(expr):
        if isinstance(node, P.Subquery) and node.step_s is None:
            c.add("expr-subquery-no-step", f"`[{node.range_text}:]`", where)
            break
    if not is_alert:
        return
    # 알림 식 전용
    if not _is_predicate(expr):
        c.add("expr-no-comparison", "최상위에 비교 연산·`absent()` 가 없다", where)
    whole = _unwrap_paren(expr)
    if isinstance(whole, P.Aggregate) and whole.grouping is None:
        c.add("expr-aggregation-no-grouping", f"`{whole.op.lower()}(…)` 에 `by`/`without` 이 없다", where)
    elif isinstance(whole, P.Binary) and whole.op not in P.SET_OPS:
        sides = [_unwrap_paren(whole.left), _unwrap_paren(whole.right)]
        if all(isinstance(side, P.Aggregate) and side.grouping is None for side in sides):
            c.add("expr-aggregation-no-grouping", "양쪽 집계에 `by`/`without` 이 없다", where)
        else:
            for side in sides:
                if isinstance(side, P.Aggregate) and side.grouping is None:
                    c.add("expr-aggregation-no-grouping", f"`{side.op.lower()}(…)` 에 `by`/`without` 이 없다", where)
    # 시간 수정자
    for node in P.walk(expr):
        if isinstance(node, P.VectorSelector) and (node.offset_set or node.at is not None):
            c.add("expr-time-modifier-in-alert",
                  f"`{node.metric or '{…}'}` " + (f"offset {node.offset_s:g}s" if node.offset_set else f"{node.at}"), where)
            break
        if isinstance(node, (P.MatrixSelector, P.Subquery)) and (node.offset_s or node.at is not None):
            c.add("expr-time-modifier-in-alert",
                  "범위/서브쿼리 " + (f"offset {node.offset_s:g}s" if node.offset_s else f"{node.at}"), where)
            break


# --------------------------------------------------------------------------- 규칙 파일 감사

def _rule_signature(r: RS.RuleEntry) -> tuple:
    labels = r.labels if isinstance(r.labels, dict) else {}
    annotations = r.annotations if isinstance(r.annotations, dict) else {}
    return (r.kind, r.name, RS.normalize_expr(r.expr_text or ""),
            json.dumps({str(k): str(v) for k, v in labels.items()}, sort_keys=True, ensure_ascii=False),
            json.dumps({str(k): str(v) for k, v in annotations.items()}, sort_keys=True, ensure_ascii=False),
            r.for_s, r.keep_s)


def _policy_eval_interval(policy: Policy) -> float:
    return policy.evaluation_interval_s or 60.0


def _policy_scrape(policy: Policy) -> float:
    return policy.scrape_interval_s or 15.0


def _template_value_str(value: object) -> str | None:
    if isinstance(value, str):
        return value
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return None


def _audit_rule_entry(c: _Collector, entry: RS.RuleEntry, group: RS.GroupEntry, policy: Policy,
                      eval_interval: float, scrape: float) -> None:
    where = entry.where
    raw = entry.raw
    if not isinstance(raw, dict):
        return
    has_alert = raw.get("alert") is not None
    has_record = raw.get("record") is not None
    if has_alert and has_record:
        c.add("rule-both-alert-record", "`alert` 와 `record` 가 함께 있다", where)
        return
    if not has_alert and not has_record:
        c.add("rule-neither-alert-record", "`alert` 도 `record` 도 없다", where)
        return
    # 이름
    if entry.kind == "alert":
        if entry.name is None or not entry.name.strip():
            c.add("rule-alert-name-invalid", f"alert={raw.get('alert')!r}", where)
        else:
            if not re.match(r"^[A-Z][A-Za-z0-9]*$", entry.name):
                c.add("rule-alert-name-style", f"`{entry.name}`", where)
            if len(entry.name) > 60:
                c.add("rule-alert-name-too-long", f"{len(entry.name)}자", where)
    elif entry.kind == "record":
        if entry.name is None or not entry.name.strip():
            c.add("rule-record-name-invalid", f"record={raw.get('record')!r}", where)
        else:
            if not RS.METRIC_NAME_RE.match(entry.name):
                c.add("rule-record-name-invalid", f"`{entry.name}`", where)
            else:
                parts = entry.name.split(":")
                if len(parts) < 3 or any(not p for p in parts[:3]):
                    c.add("rule-record-name-convention", f"`{entry.name}` — 콜론으로 나눈 세 칸이 아니다", where)
    # expr
    expr_missing = "expr" not in raw or raw.get("expr") is None
    if expr_missing:
        c.add("rule-expr-missing", "", where)
    elif not isinstance(raw.get("expr"), str) and not isinstance(raw.get("expr"), (int, float)) \
            and not isinstance(raw.get("expr"), bool):
        c.add("rule-expr-not-string", f"expr={raw.get('expr')!r}", where)
    elif not str(raw.get("expr", "")).strip():
        c.add("rule-expr-empty", "", where)
    elif entry.expr_error is not None:
        rule_id = map_parse_error(entry.expr_error)
        if rule_id == "rule-expr-empty":
            c.add("rule-expr-empty", entry.expr_error.message, where)
        else:
            c.add(rule_id, entry.expr_error.message, where)
    elif entry.expr is not None:
        etype = P.expr_type(entry.expr)
        if etype == "scalar":
            if entry.kind == "record":
                c.add("record-expr-scalar", "식이 스칼라를 돌려준다", where)
            else:
                c.add("rule-expr-scalar", "식이 스칼라를 돌려준다", where)
        elif etype == "string":
            c.add("expr-parse-error", "식이 문자열 리터럴이다", where)
        _audit_expr(c, entry.expr, where=where, is_alert=entry.kind == "alert", is_record=entry.kind == "record",
                    scrape=scrape, eval_interval=eval_interval)
    # for / keep_firing_for
    if entry.for_error:
        c.add("rule-for-invalid", f"for={entry.for_text!r} — {entry.for_error}", where)
    if entry.keep_error:
        c.add("rule-keep-firing-invalid", f"keep_firing_for={entry.keep_text!r} — {entry.keep_error}", where)
    if entry.kind == "record":
        if entry.for_given:
            c.add("rule-for-on-record", f"for={entry.for_text!r}", where)
        if entry.keep_given:
            c.add("rule-keep-firing-on-record", f"keep_firing_for={entry.keep_text!r}", where)
    # labels — 그룹 labels 가 먼저 붙고 규칙 labels 가 덮는다 (Prometheus 규칙 그룹 동작)
    group_labels = group.labels if isinstance(group.labels, dict) else {}
    rule_labels: dict = {}
    if "labels" in raw:
        if not isinstance(entry.labels, dict):
            c.add("rule-labels-not-map", f"labels={entry.labels!r}", where)
        else:
            rule_labels = entry.labels
            for key, value in rule_labels.items():
                if not isinstance(key, str) or not RS.LABEL_NAME_RE.match(key):
                    c.add("rule-label-name-invalid", f"{key!r}", where)
                    continue
                if key in RS.RESERVED_LABELS:
                    c.add("rule-label-reserved", f"`{key}`", where)
                if _template_value_str(value) is None and value is not None:
                    c.add("rule-labels-not-map", f"`{key}` 값이 스칼라가 아니다: {value!r}", where)
    labels: dict = {**group_labels, **rule_labels}
    # annotations
    annotations: dict = {}
    if "annotations" in raw:
        if not isinstance(entry.annotations, dict):
            c.add("rule-annotations-not-map", f"annotations={entry.annotations!r}", where)
        else:
            annotations = entry.annotations
            for key, value in annotations.items():
                if not isinstance(key, str) or not RS.LABEL_NAME_RE.match(key):
                    c.add("rule-annotation-key-invalid", f"{key!r}", where)
                    continue
                text = _template_value_str(value)
                if text is None or text == "":
                    c.add("rule-annotation-empty", f"`{key}`", where)
                elif value is not None and isinstance(value, (dict, list)):
                    c.add("rule-annotations-not-map", f"`{key}` 값이 스칼라가 아니다", where)
    for key in entry.unknown_fields:
        c.add("rule-unknown-field", f"`{key}`", where)
    # 알림 전용
    if entry.kind == "alert":
        if not entry.for_given:
            c.add("rule-for-missing", "`for` 가 없다 — 조건이 한 번 맞으면 바로 firing", where)
        elif entry.for_s is not None and entry.for_error is None:
            if entry.for_s == 0:
                c.add("rule-for-zero", "for: 0s", where)
            elif 0 < entry.for_s < eval_interval:
                c.add("rule-for-shorter-than-interval",
                      f"for {entry.for_s:g}s < 평가 주기 {eval_interval:g}s", where)
            elif entry.for_s % eval_interval != 0:
                c.add("rule-for-not-multiple",
                      f"for {entry.for_s:g}s ÷ 주기 {eval_interval:g}s = {entry.for_s / eval_interval:g}회", where)
            if entry.for_s > DAY:
                c.add("rule-for-very-long", f"for {entry.for_s:g}s", where)
        if entry.keep_given and entry.keep_s is not None and entry.keep_error is None:
            if 0 < entry.keep_s < eval_interval:
                c.add("rule-keep-firing-shorter-than-interval",
                      f"keep_firing_for {entry.keep_s:g}s < 평가 주기 {eval_interval:g}s", where)
            if entry.for_given and entry.for_s is not None and entry.for_s + entry.keep_s > DAY:
                c.add("rule-for-plus-keep-long",
                      f"for {entry.for_s:g}s + keep_firing_for {entry.keep_s:g}s", where)
        # 라벨
        if True:
            sev_value = labels.get("severity") if isinstance(labels, dict) else None
            if sev_value is None:
                c.add("rule-severity-missing", "", where)
            else:
                sev_text = _template_value_str(sev_value)
                if sev_text == "":
                    c.add("rule-severity-empty", "severity=\"\"", where)
                elif sev_text is not None and sev_text.lower() not in RS.COMMON_SEVERITIES:
                    c.add("rule-severity-invalid", f"severity={sev_text!r}", where)
        # 주석
        if isinstance(entry.annotations, dict) or "annotations" not in raw:
            for key, rule_id in (("summary", "rule-summary-missing"), ("description", "rule-description-missing"),
                                 ("runbook_url", "rule-runbook-missing"), ("dashboard", "rule-dashboard-missing")):
                if key not in annotations:
                    c.add(rule_id, f"`{key}` 없음", where)
        # 기준
        for key in policy.required_labels:
            if key not in labels:
                c.add("policy-required-label-missing", f"`{key}`", where)
        for key in policy.required_annotations:
            if key not in annotations:
                c.add("policy-required-annotation-missing", f"`{key}`", where)
        sev_text = _template_value_str(labels.get("severity")) if isinstance(labels, dict) else None
        if sev_text and entry.for_s is not None and entry.for_error is None:
            minimum = policy.severity_min_for.get(sev_text)
            if minimum is not None and entry.for_s < minimum:
                c.add("policy-min-for", f"severity={sev_text} for {entry.for_s:g}s < 최소 {minimum:g}s", where)
        if policy.max_for_s is not None and entry.for_s is not None and entry.for_s > policy.max_for_s:
            c.add("policy-max-for", f"for {entry.for_s:g}s > 최대 {policy.max_for_s:g}s", where)
    # 템플릿 — labels 와 annotations
    static_labels = set()
    if isinstance(labels, dict):
        static_labels |= {str(k) for k in labels.keys() if isinstance(k, str)}
    if isinstance(group.labels, dict):
        static_labels |= {str(k) for k in group.labels.keys() if isinstance(k, str)}
    if entry.kind == "alert":
        static_labels.add("alertname")
    info = P.label_info(entry.expr, extra=static_labels) if entry.expr is not None else None
    for bag_name, bag, is_label in (("labels", labels, True), ("annotations", annotations, False)):
        if not isinstance(bag, dict):
            continue
        for key, value in bag.items():
            text = _template_value_str(value)
            if text is None:
                continue
            report = T.analyze_template(text, is_label=is_label, label_info=info, rule_labels=static_labels,
                                        where_name=f"{bag_name}.{key}")
            for issue in report.issues:
                c.add(issue.rule_id, issue.detail, where)


def _audit_rule_files(c: _Collector, bundle: Bundle) -> list[tuple[RS.RuleEntry, RS.GroupEntry, float]]:
    policy = bundle.policy
    scrape = _policy_scrape(policy)
    eval_default = _policy_eval_interval(policy)
    seen_names: dict[str, int] = {}
    for f in bundle.rule_files:
        seen_names[f.name] = seen_names.get(f.name, 0) + 1
    for name, count in seen_names.items():
        if count > 1:
            c.add("bundle-rulefile-duplicate-name", f"`{name}` × {count}", name)
    all_rules: list[tuple[RS.RuleEntry, RS.GroupEntry, float]] = []
    for f in bundle.rule_files:
        if f.non_utf8:
            c.add("bundle-non-utf8", f.non_utf8, f.name)
            continue
        y = f.yaml
        if y.has_tab is not None:
            c.add("bundle-yaml-tab", f"줄 {y.has_tab} 이 탭으로 시작한다", f.name)
        if y.error:
            if y.error in ("빈 파일", "빈 문서"):
                c.add("bundle-empty-file", y.error, f.name)
            elif y.has_tab is None:
                c.add("bundle-yaml-error", y.error, f.name)
        for key, line in y.duplicate_keys:
            c.add("bundle-yaml-duplicate-key", f"`{key}` (줄 {line})", f.name)
        if y.has_bom:
            c.add("bundle-bom", "UTF-8 BOM", f.name)
        if y.size > 1024 * 1024:
            c.add("bundle-rules-too-large", f"{y.size / 1024:.0f}KB", f.name)
        if not y.ok:
            continue
        if not isinstance(y.data, dict):
            c.add("bundle-not-mapping", f"최상위 {type(y.data).__name__}", f.name)
            continue
        for key in f.unknown_top:
            c.add("bundle-rules-unknown-top-key", f"`{key}`", f.name)
        if not f.has_groups:
            spec = y.data.get("spec")
            if isinstance(spec, dict) and "groups" in spec:
                c.add("bundle-rules-no-groups",
                      "Kubernetes PrometheusRule CRD 를 통째로 넣었다 — `spec.groups` 만 떼어 규칙 파일로 넣으세요", f.name)
            else:
                c.add("bundle-rules-no-groups", "", f.name)
            continue
        if f.groups_not_list:
            c.add("bundle-rules-groups-not-list", f"groups={type(y.data.get('groups')).__name__}", f.name)
            continue
        if not f.groups:
            c.add("group-rules-missing", "groups 가 비어 있다 — 규칙 0개", f.name)
            continue
        # 그룹
        group_names: dict[str, int] = {}
        for g in f.groups:
            if not isinstance(g.raw, dict):
                c.add("group-not-mapping", f"그룹 #{g.index}", g.where)
                continue
            if g.name_error == "missing":
                c.add("group-name-missing", f"그룹 #{g.index}", g.where)
            elif g.name_error == "invalid":
                c.add("group-name-invalid", f"name={g.raw.get('name')!r}", g.where)
            elif g.name:
                group_names[g.name] = group_names.get(g.name, 0) + 1
                if group_names[g.name] == 2:
                    c.add("group-name-duplicate", f"`{g.name}`", g.where)
            if g.interval_error:
                c.add("group-interval-invalid", f"interval={g.interval_text!r} — {g.interval_error}", g.where)
            elif g.interval_s is not None:
                if g.interval_s == 0:
                    c.add("group-interval-zero", "interval: 0s", g.where)
                elif g.interval_s < 15:
                    c.add("group-interval-too-small", f"interval {g.interval_s:g}s", g.where)
            if g.limit_error:
                c.add("group-limit-invalid", g.limit_error, g.where)
            if g.query_offset_error:
                c.add("group-interval-invalid", f"query_offset — {g.query_offset_error}", g.where)
            elif g.query_offset_s is not None and g.query_offset_s < 0:
                c.add("group-query-offset-negative", f"query_offset {g.query_offset_s:g}s", g.where)
            if g.labels is not None:
                if not isinstance(g.labels, dict):
                    c.add("group-labels-invalid", f"labels={g.labels!r}", g.where)
                else:
                    for key, value in g.labels.items():
                        if not isinstance(key, str) or not RS.LABEL_NAME_RE.match(key):
                            c.add("group-labels-invalid", f"라벨 이름 {key!r}", g.where)
                        elif _template_value_str(value) is None and value is not None:
                            c.add("group-labels-invalid", f"`{key}` 값이 스칼라가 아니다", g.where)
            if g.partial_given and g.partial_strategy not in ("warn", "error"):
                c.add("group-partial-response-invalid", f"partial_response_strategy={g.partial_strategy!r}", g.where)
            for key in g.unknown_fields:
                c.add("group-unknown-field", f"`{key}`", g.where)
            if g.partial_given and g.partial_strategy in ("warn", "error"):
                c.add("group-unknown-field", "`partial_response_strategy` — Prometheus rulefmt 에 없는 필드", g.where)
            if g.rules_error == "missing":
                c.add("group-rules-missing", "rules 가 없다", g.where)
                continue
            if g.rules_error == "not_list":
                c.add("group-rules-not-list", f"rules={g.raw.get('rules')!r}", g.where)
                continue
            if not g.rules:
                c.add("group-rules-missing", "rules 가 비어 있다", g.where)
                continue
            group_eval = g.interval_s if (g.interval_s and g.interval_error is None) else eval_default
            for r in g.rules:
                if not isinstance(r.raw, dict):
                    c.add("group-rule-not-mapping", f"규칙 #{r.index}", g.where)
                    continue
                all_rules.append((r, g, group_eval))
                _audit_rule_entry(c, r, g, policy, group_eval, scrape)
    return all_rules


def _audit_rule_graph(c: _Collector, all_rules: list[tuple[RS.RuleEntry, RS.GroupEntry, float]]) -> None:
    # promtool duplicate-rules lint 와 같은 기준: 이름(alert/record) + 그룹·규칙 라벨이 같은 규칙이 두 번
    seen_sig: dict[tuple, RS.RuleEntry] = {}
    for entry, group, _e in all_rules:
        if entry.kind not in ("alert", "record") or not entry.name:
            continue
        gl = group.labels if isinstance(group.labels, dict) else {}
        rl = entry.labels if isinstance(entry.labels, dict) else {}
        merged = {**{str(k): str(v) for k, v in gl.items()}, **{str(k): str(v) for k, v in rl.items()}}
        sig = (entry.kind, entry.name, json.dumps(merged, sort_keys=True, ensure_ascii=False))
        if sig in seen_sig:
            c.add("rule-duplicate-exact", f"{entry.kind} `{entry.name}` — {seen_sig[sig].where} 와 이름·라벨이 같다", entry.where)
        else:
            seen_sig[sig] = entry
    # 같은 알림 이름, 다른 식
    alerts_by_name: dict[str, list[RS.RuleEntry]] = {}
    for entry, _g, _e in all_rules:
        if entry.kind == "alert" and entry.name:
            alerts_by_name.setdefault(entry.name, []).append(entry)
    for name, items in alerts_by_name.items():
        sigs = {(_rule_signature(x)[2], _rule_signature(x)[3]) for x in items}
        if len(items) > 1 and len(sigs) > 1:
            c.add("rule-duplicate-alert-name", f"`{name}` × {len(items)} (서로 다른 식/라벨)", items[1].where)
    # 녹화 규칙
    records: dict[str, list[tuple[RS.RuleEntry, RS.GroupEntry, int]]] = {}
    for entry, group, _e in all_rules:
        if entry.kind == "record" and entry.name:
            records.setdefault(entry.name, []).append((entry, group, entry.index))
    expr_to_record: dict[str, list[str]] = {}
    for entry, _g, _e in all_rules:
        if entry.kind == "record" and entry.name and entry.expr_text:
            expr_to_record.setdefault(RS.normalize_expr(entry.expr_text), []).append(entry.name)
    for expr, names in expr_to_record.items():
        if len(set(names)) > 1:
            c.add("rule-duplicate-record-expr", "이름 " + ", ".join(sorted(set(names))), None)
    # 알림 표현식과 같은 녹화 규칙
    alert_exprs: dict[str, list[str]] = {}
    for entry, _g, _e in all_rules:
        if entry.kind == "alert" and entry.expr_text:
            alert_exprs.setdefault(RS.normalize_expr(entry.expr_text), []).append(entry.name or "?")
    for entry, _g, _e in all_rules:
        if entry.kind == "record" and entry.expr_text:
            norm = RS.normalize_expr(entry.expr_text)
            if norm in alert_exprs:
                c.add("record-same-expr-as-alert",
                      f"`{entry.name}` = 알림 {', '.join(alert_exprs[norm][:3])} 의 식", entry.where)
    # 참조 그래프
    record_pos: dict[str, tuple[str, int, int]] = {}
    for name, items in records.items():
        entry, group, index = items[0]
        record_pos[name] = (group.file, group.index, index)
    referenced: set[str] = set()
    edges: dict[str, set[str]] = {}
    for entry, group, _eval in all_rules:
        if entry.expr is None or entry.expr_error is not None:
            continue
        for metric in sorted(P.metrics(entry.expr)):
            if ":" not in metric:
                continue
            if metric == entry.name:
                continue
            if metric in record_pos:
                referenced.add(metric)
                if entry.name:
                    edges.setdefault(entry.name, set()).add(metric)
                pos = record_pos[metric]
                if entry.kind in ("alert", "record") and (group.file, group.index) == (pos[0], pos[1]) \
                        and entry.kind == "record" and entry.index < pos[2]:
                    c.add("record-refers-later-in-group",
                          f"`{metric}` 는 같은 그룹의 뒤(규칙 #{pos[2]})에 있다", entry.where)
                elif entry.kind == "alert" and (group.file, group.index) == (pos[0], pos[1]) and pos[2] > entry.index:
                    c.add("record-refers-later-in-group",
                          f"`{metric}` 는 같은 그룹의 뒤(규칙 #{pos[2]})에 있다", entry.where)
            else:
                c.add("record-missing-definition", f"`{metric}` — 녹화 규칙 이름인데 이 묶음에 정의가 없다",
                      entry.where)
        # 같은 그룹 알림이 뒤쪽 녹화 규칙을 참조하는 경우 (알림 index 비교)
    # 알림 규칙에서 뒤쪽 녹화 규칙 참조 (같은 그룹 — 알림 index 와 비교)
    for entry, group, _eval in all_rules:
        if entry.kind != "alert" or entry.expr is None:
            continue
        for metric in sorted(P.metrics(entry.expr)):
            if metric in record_pos:
                pos = record_pos[metric]
                if (group.file, group.index) == (pos[0], pos[1]) and pos[2] > entry.index:
                    pass  # 위에서 이미 잡음
    # 순환
    state: dict[str, int] = {}
    cycle_nodes: set[str] = set()

    def visit(node: str, stack: list[str]) -> None:
        state[node] = 1
        stack.append(node)
        for nxt in edges.get(node, ()):
            if state.get(nxt, 0) == 0:
                visit(nxt, stack)
            elif state.get(nxt) == 1 and nxt in stack:
                start = stack.index(nxt)
                cycle_nodes.update(stack[start:])
        stack.pop()
        state[node] = 2

    for name in records:
        if state.get(name, 0) == 0:
            visit(name, [])
    for name in sorted(cycle_nodes):
        entry = records[name][0][0]
        c.add("record-cycle", f"`{name}` → " + " → ".join(sorted(edges.get(name, ()))), entry.where)
    # 안 쓰는 녹화 규칙
    for name, items in records.items():
        if name not in referenced:
            c.add("record-unused", f"`{name}`", items[0][0].where)


# --------------------------------------------------------------------------- Alertmanager 감사

_SECRET_QUERY = re.compile(r"(token|key|secret|password|passwd|sig|signature|access_token|api_key|apikey)", re.I)


def _mask_url(url: str) -> str:
    try:
        parts = urlsplit(url)
        host = parts.hostname or "?"
        path = parts.path or ""
        head = path[:12] + ("…" if len(path) > 12 else "")
        return f"{parts.scheme}://***@{host}{head}" if parts.username else f"{parts.scheme}://{host}{head}"
    except Exception:
        return "***"


def _url_problems(url: str) -> list[tuple[str, str]]:
    """(rule_id, detail) — webhook·slack URL 공통 검사."""
    out: list[tuple[str, str]] = []
    try:
        parts = urlsplit(url)
    except Exception:
        return [("am-webhook-url-invalid", f"URL 로 읽지 못한다: {url[:40]!r}")]
    if parts.scheme not in ("http", "https") or not parts.netloc:
        out.append(("am-webhook-url-invalid", f"절대 URL 이 아니다: {_mask_url(url)}"))
        return out
    if parts.scheme == "http" and (parts.hostname or "") not in ("localhost", "127.0.0.1", "::1"):
        out.append(("am-webhook-url-insecure", _mask_url(url)))
    secret = bool(parts.password or parts.username)
    if not secret and parts.query:
        for pair in parts.query.replace(";", "&").split("&"):
            name = pair.split("=", 1)[0]
            if name and _SECRET_QUERY.search(name):
                secret = True
                break
    if not secret and len(parts.path) > 30 and re.search(r"[A-Za-z0-9_\-]{24,}", parts.path):
        secret = True   # Slack·Discord 웹훅 경로의 긴 토큰
    if secret:
        out.append(("am-url-secret", _mask_url(url)))
    return out


def _audit_am_config(c: _Collector, cfg: AM.AMConfig) -> None:
    y = cfg.yaml
    if y.error:
        if y.error in ("빈 파일", "빈 문서"):
            c.add("am-empty", y.error, cfg.name)
        elif y.has_tab is None:
            c.add("am-parse-error", y.error, cfg.name)
        return
    if not isinstance(y.data, dict):
        c.add("am-not-mapping", f"최상위 {type(y.data).__name__}", cfg.name)
        return
    if not y.data:
        c.add("am-empty", "매핑이 비어 있다", cfg.name)
        return
    for key, line in y.duplicate_keys:
        c.add("bundle-yaml-duplicate-key", f"`{key}` (줄 {line})", cfg.name)
    for key in cfg.unknown_top:
        c.add("am-unknown-top-key", f"`{key}`", cfg.name)
    if cfg.global_error:
        c.add("am-global-resolve-invalid", cfg.global_error, cfg.name)
    if cfg.resolve_timeout_error:
        c.add("am-global-resolve-invalid", cfg.resolve_timeout_error, cfg.name)
    if cfg.templates_error:
        c.add("am-templates-invalid", cfg.templates_error, cfg.name)
    # 수신자
    if cfg.receivers_error == "missing":
        c.add("am-receivers-missing", "", cfg.name)
    elif cfg.receivers_error == "not_list":
        c.add("am-receivers-not-list", "", cfg.name)
    names_seen: dict[str, int] = {}
    for rec in cfg.receivers:
        where = f"{cfg.name} · receivers[{rec.index}] {rec.name or '?'}" + (f" 줄 {rec.line}" if rec.line else "")
        if rec.name_error == "missing":
            c.add("am-receiver-name-missing", f"receivers[{rec.index}]", where)
        elif rec.name_error in ("invalid", "not_mapping"):
            c.add("am-receiver-name-missing", f"name={rec.raw.get('name')!r}" if rec.name_error == "invalid" else "수신자가 매핑이 아니다",
                  where)
        if rec.name:
            names_seen[rec.name] = names_seen.get(rec.name, 0) + 1
            if names_seen[rec.name] == 2:
                c.add("am-receiver-duplicate", f"`{rec.name}`", where)
        for key in rec.unknown_keys:
            c.add("am-receiver-unknown-field", f"`{key}`", where)
        for key, detail in rec.integration_errors:
            c.add("am-receiver-unknown-field", detail, where)
        if not rec.integrations and not rec.integration_errors:
            c.add("am-receiver-empty", "연동이 없다", where)
        if len(rec.integrations) > 1:
            c.add("am-receiver-multi-integration", f"{len(rec.integrations)}개: "
                  + ", ".join(sorted({k for k, _ in rec.integrations})), where)
        for kind, conf in rec.integrations:
            if not isinstance(conf, dict):
                continue
            type_problems = _receiver_field_type_problems(kind, conf)
            for detail in type_problems:
                c.add("am-receiver-field-type", f"{kind}: {detail}", where)
            if kind == "webhook_configs":
                url = conf.get("url")
                url_file = conf.get("url_file")
                if not url and not url_file:
                    c.add("am-webhook-url-missing", "webhook_configs", where)
                elif url:
                    if not isinstance(url, str):
                        c.add("am-webhook-url-invalid", f"url={url!r}", where)
                    else:
                        for rule_id, detail in _url_problems(url):
                            if rule_id == "am-webhook-url-insecure" or rule_id == "am-url-secret":
                                c.add("am-webhook-url-insecure" if rule_id == "am-webhook-url-insecure" else rule_id,
                                      detail, where)
                            else:
                                c.add(rule_id, detail, where)
            elif kind == "slack_configs":
                api_url = conf.get("api_url") or cfg.global_.get("slack_api_url")
                api_file = conf.get("api_url_file") or cfg.global_.get("slack_api_url_file")
                if not api_url and not api_file:
                    c.add("am-slack-api-url-missing", "slack_configs", where)
                elif isinstance(api_url, str):
                    for rule_id, detail in _url_problems(api_url):
                        c.add(rule_id, detail, where)
            elif kind == "email_configs":
                if not conf.get("to"):
                    c.add("am-email-to-missing", "email_configs", where)
                smarthost = conf.get("smarthost") or cfg.global_.get("smtp_smarthost")
                if not smarthost:
                    c.add("am-smtp-missing", "global.smtp_smarthost·smarthost 가 없다", where)
            for key in ("url", "api_url", "webhook_url"):
                value = conf.get(key)
                if isinstance(value, str) and kind not in ("webhook_configs", "slack_configs"):
                    for rule_id, detail in _url_problems(value):
                        c.add(rule_id, detail, where)
    # 라우트
    if cfg.route_error == "missing":
        c.add("am-route-missing", "", cfg.name)
    elif cfg.route_error == "not_mapping":
        c.add("am-route-not-mapping", f"route={y.data.get('route')!r}", cfg.name)
    if cfg.route is not None:
        known_receivers = cfg.receiver_names
        time_names = cfg.time_interval_names
        for route in cfg.route.walk():
            where = f"{cfg.name} · {route.where}"
            if route.matchers_error == "route_not_mapping":
                c.add("am-route-not-mapping", route.matchers_error_detail, where)
                continue
            if route.matchers_error == "matchers_not_list":
                c.add("am-matcher-syntax", route.matchers_error_detail, where)
            for m in route.matchers:
                if m.error:
                    if m.op in ("=~", "!~") and m.regex_problem and m.regex_problem.startswith("정규식"):
                        c.add("am-matcher-regex-invalid", f"`{m.text}` — {m.regex_problem}", where)
                    else:
                        c.add("am-matcher-syntax", f"`{m.text}` — {m.error}", where)
                elif not m.regex_ok:
                    if m.regex_problem and m.regex_problem.startswith("RE2"):
                        c.add("am-matcher-regex-re2", f"`{m.text}` — {m.regex_problem}", where)
                    else:
                        c.add("am-matcher-regex-invalid", f"`{m.text}` — {m.regex_problem or '정규식 오류'}", where)
                elif m.op == "=~" and m.value == ".*":
                    c.add("am-matcher-empty-regex", f"`{m.text}`", where)
            if route.legacy_given:
                c.add("am-legacy-match", "`match`/`match_re`", where)
            if route.receiver_error:
                c.add("am-receiver-undefined", route.receiver_error, where)
            elif route.receiver and cfg.receivers_error is None and route.receiver not in known_receivers:
                c.add("am-receiver-undefined", f"`{route.receiver}`", where)
            if route.receiver and route.receiver in cfg_policy_forbidden(c, route.receiver):
                pass
            if route.depth == 0:
                if not route.receiver and not route.receiver_error:
                    c.add("am-root-receiver-missing", "route.receiver 가 없다", where)
                if route.matchers or route.legacy_given or route.matchers_error:
                    c.add("am-root-route-matchers", "루트 라우트에 매처가 있다", where)
                if route.mute or route.active:
                    c.add("am-root-route-time-intervals", "루트 라우트에 시간 간격이 있다", where)
            else:
                if not route.matchers and not route.legacy_given and not route.matchers_error \
                        and route.group_by_error != "not_list":
                    c.add("am-route-child-no-matchers", "매처가 없어 모든 알림에 맞는다", where)
            if route.group_by_error == "dup":
                c.add("am-route-group-by-dup", route.group_by_error_detail, where)
            elif route.group_by_error == "wildcard_mixed":
                c.add("am-route-group-by-wildcard-mixed", route.group_by_error_detail, where)
            elif route.group_by_error in ("invalid", "not_list"):
                c.add("am-route-group-by-invalid", route.group_by_error_detail, where)
            else:
                if route.group_by is not None and not route.group_by and not route.group_by_all:
                    c.add("am-route-group-by-empty", "group_by: []", where)
                elif route.eff_group_by and not route.eff_group_by_all and "alertname" not in route.eff_group_by:
                    c.add("am-route-group-by-no-alertname",
                          "group_by: " + ", ".join(route.eff_group_by), where)
            for key in ("group_wait", "group_interval", "repeat_interval"):
                err = getattr(route, f"{key}_error")
                if err:
                    c.add("am-route-interval-invalid", f"{key}={getattr(route, key + '_text')!r} — {err}", where)
            for key in route.interval_zero:
                c.add("am-route-interval-zero", key, where)
            if route.eff_repeat_interval_s < route.eff_group_interval_s:
                c.add("am-route-repeat-shorter-than-group",
                      f"repeat {route.eff_repeat_interval_s:g}s < group_interval {route.eff_group_interval_s:g}s", where)
            if route.eff_group_wait_s > route.eff_group_interval_s:
                c.add("am-route-group-wait-gt-interval",
                      f"group_wait {route.eff_group_wait_s:g}s > group_interval {route.eff_group_interval_s:g}s", where)
            if route.continue_:
                c.add("am-route-continue", "continue: true", where)
            if route.depth > 4:
                c.add("am-route-too-deep", f"깊이 {route.depth}", where)
            for name in list(route.mute) + list(route.active):
                if cfg.time_intervals and name not in time_names or (not cfg.time_intervals and name not in time_names):
                    c.add("am-route-time-interval-undefined", f"`{name}`", where)
            for key in route.unknown_fields:
                c.add("am-route-unknown-field", f"`{key}`", where)
    # 시간 간격
    for ti in cfg.time_intervals:
        where = f"{cfg.name} · time_intervals[{ti.index}] {ti.name or '?'}" + (f" 줄 {ti.line}" if ti.line else "")
        if ti.duplicate:
            c.add("am-time-interval-duplicate", f"`{ti.name}`", where)
        for problem in ti.problems:
            c.add("am-time-interval-invalid", problem, where)
    # 억제 규칙
    if cfg.inhibit_error:
        c.add("am-inhibit-missing-matcher", cfg.inhibit_error, cfg.name)
    for rule in cfg.inhibit_rules:
        where = f"{cfg.name} · {rule.where}"
        if rule.matchers_error == "not_mapping":
            c.add("am-inhibit-missing-matcher", rule.matchers_error_detail, where)
            continue
        if rule.matchers_error == "matchers_not_list":
            c.add("am-matcher-syntax", rule.matchers_error_detail, where)
        for m in rule.source + rule.target:
            if m.error:
                if m.op in ("=~", "!~") and m.regex_problem and m.regex_problem.startswith("정규식"):
                    c.add("am-matcher-regex-invalid", f"`{m.text}` — {m.regex_problem}", where)
                else:
                    c.add("am-matcher-syntax", f"`{m.text}` — {m.error}", where)
            elif not m.regex_ok:
                if m.regex_problem and m.regex_problem.startswith("RE2"):
                    c.add("am-matcher-regex-re2", f"`{m.text}` — {m.regex_problem}", where)
                else:
                    c.add("am-matcher-regex-invalid", f"`{m.text}` — {m.regex_problem or '정규식 오류'}", where)
        if not rule.source or not rule.target:
            missing = []
            if not rule.source:
                missing.append("source_matchers")
            if not rule.target:
                missing.append("target_matchers")
            c.add("am-inhibit-missing-matcher", " · ".join(missing) + " 없음", where)
        if rule.equal_error:
            c.add("am-inhibit-equal-invalid", rule.equal_error, where)
        if rule.legacy:
            c.add("am-inhibit-legacy-match", "`source_match*`/`target_match*`", where)
        if rule.source and rule.target and not rule.matchers_error:
            sk = sorted(m.key() for m in rule.source if not m.error)
            tk = sorted(m.key() for m in rule.target if not m.error)
            if sk == tk:
                c.add("am-inhibit-identical", "source 와 target 매처가 같다", where)
        for key in rule.unknown_fields:
            c.add("am-route-unknown-field", f"inhibit_rules: `{key}`", where)



def _receiver_field_type_problems(kind: str, conf: dict) -> list[str]:
    """Alertmanager YAML 이 형 변환에서 거부하는 수신자 필드 (전부는 아니고 흔한 것)."""
    out: list[str] = []
    if "send_resolved" in conf and not isinstance(conf.get("send_resolved"), bool):
        out.append(f"send_resolved={conf.get('send_resolved')!r} (참/거짓이어야 한다)")
    if kind == "telegram_configs":
        if "chat_id" in conf and (isinstance(conf.get("chat_id"), bool) or not isinstance(conf.get("chat_id"), int)):
            out.append(f"chat_id={conf.get('chat_id')!r} (정수여야 한다)")
        if "bot_token" in conf and not isinstance(conf.get("bot_token"), str):
            out.append(f"bot_token={type(conf.get('bot_token')).__name__} (문자열이어야 한다)")
    if kind == "slack_configs":
        for key in ("channel", "api_url", "username", "icon_emoji", "icon_url"):
            if key in conf and conf.get(key) is not None and not isinstance(conf.get(key), str):
                out.append(f"{key}={conf.get(key)!r} (문자열이어야 한다)")
    if kind == "email_configs":
        if "to" in conf and conf.get("to") is not None and not isinstance(conf.get("to"), str):
            out.append(f"to={conf.get('to')!r} (문자열이어야 한다)")
        if "require_tls" in conf and not isinstance(conf.get("require_tls"), bool):
            out.append(f"require_tls={conf.get('require_tls')!r} (참/거짓이어야 한다)")
    if kind == "webhook_configs":
        if "max_alerts" in conf and (isinstance(conf.get("max_alerts"), bool) or not isinstance(conf.get("max_alerts"), int)):
            out.append(f"max_alerts={conf.get('max_alerts')!r} (정수여야 한다)")
    if kind == "pagerduty_configs":
        if "severity" in conf and conf.get("severity") is not None and not isinstance(conf.get("severity"), str):
            out.append(f"severity={conf.get('severity')!r} (문자열이어야 한다)")
    return out

def cfg_policy_forbidden(c: _Collector, receiver: str) -> list[str]:
    # 기준 확인은 _audit_policy 에서 한다 — 여기서는 빈 목록
    return []


def _audit_policy(c: _Collector, bundle: Bundle) -> None:
    policy = bundle.policy
    if policy.scrape_interval_error:
        c.add("policy-scrape-interval-invalid", policy.scrape_interval_error, None)
    if policy.evaluation_interval_error:
        c.add("policy-eval-interval-invalid", policy.evaluation_interval_error, None)
    if policy.max_for_error:
        c.add("policy-max-for", f"max_for={policy.max_for_text!r} — {policy.max_for_error}", None)
    for err in policy.severity_min_for_errors:
        c.add("policy-min-for", f"severity_min_for — {err}", None)
    if policy.now_error:
        c.add("policy-now-default", f"now={policy.now_text!r} — {policy.now_error}", None)
    has_rules = any(f.groups for f in bundle.rule_files)
    if has_rules and policy.scrape_interval_s is None and not policy.scrape_interval_error:
        c.add("policy-scrape-interval-default", "15s 로 가정", None)
    if bundle.alertmanager is not None and policy.now is None and not policy.now_error:
        c.add("policy-now-default", "현재 시각으로 침묵을 계산한다", None)
    forbidden = set(policy.forbidden_receivers)
    if forbidden and bundle.alertmanager is not None and bundle.alertmanager.route is not None:
        for route in bundle.alertmanager.route.walk():
            if route.receiver and route.receiver in forbidden:
                c.add("policy-forbidden-receiver", f"`{route.receiver}`", route.where)


# --------------------------------------------------------------------------- 시뮬레이션 감사

def _audit_sim(c: _Collector, bundle: Bundle) -> None:
    cfg = bundle.alertmanager
    policy = bundle.policy
    now = policy.now if policy.now is not None else datetime.now(timezone.utc).timestamp()
    # 침묵
    if bundle.has_silences_input:
        if bundle.silences_error == "not_list":
            c.add("sim-silence-not-list", "silences 가 목록이 아니다", None)
        elif bundle.silences_error:
            c.add("sim-silence-invalid", bundle.silences_error, None)
        for s in bundle.silences:
            where = s.where
            if s.error:
                c.add("sim-silence-invalid", s.error_detail, where)
                continue
            if not s.matchers:
                c.add("sim-silence-empty", "matchers 가 비어 있다", where)
                continue
            if s.starts_at is not None and s.ends_at is not None and s.ends_at <= s.starts_at:
                c.add("sim-silence-ends-before-start",
                      f"startsAt {s.starts_text} ≥ endsAt {s.ends_text}", where)
            if s.ends_at is not None and s.ends_at <= now:
                c.add("sim-silence-expired", f"endsAt {s.ends_text}", where)
            elif s.starts_at is not None and s.starts_at > now:
                c.add("sim-silence-future", f"startsAt {s.starts_text}", where)
            if s.starts_at is not None and s.ends_at is not None and s.ends_at - s.starts_at > MAX_SILENCE_S:
                c.add("sim-silence-long", f"{(s.ends_at - s.starts_at) / DAY:.1f}일", where)
            if not s.created_by.strip():
                c.add("sim-silence-no-creator", "createdBy 가 없다", where)
    # 알림
    if bundle.has_alerts_input:
        if bundle.alerts_error == "not_list":
            c.add("sim-alerts-not-list", "alerts 가 목록이 아니다", None)
        elif bundle.alerts_error:
            c.add("sim-alert-not-mapping", bundle.alerts_error, None)
        seen_fp: dict[str, int] = {}
        for a in bundle.alerts:
            if a.error == "not_mapping":
                c.add("sim-alert-not-mapping", f"#{a.index}", None)
            elif a.error == "no_alertname":
                c.add("sim-alert-no-labels", f"#{a.index}", None)
            if a.error is None:
                if a.fingerprint in seen_fp:
                    c.add("sim-alert-duplicate", f"{a.where} = alert[{seen_fp[a.fingerprint]}]", a.where)
                else:
                    seen_fp[a.fingerprint] = a.index
    if cfg is None or cfg.route is None:
        return
    # 억제 규칙 — 같은 알림이 양쪽에 맞는 경우
    if bundle.has_alerts_input:
        for rule in cfg.inhibit_rules:
            if rule.matchers_error or not rule.source or not rule.target:
                continue
            for a in bundle.alerts:
                if a.error is None and rule.match_source(a.labels) and rule.match_target(a.labels):
                    c.add("sim-inhibit-self-class", f"inhibit_rules[{rule.index}] · {a.where}", rule.where)
                    break
    if not bundle.has_alerts_input:
        return
    results = AM.simulate(cfg, bundle.alerts, bundle.silences, now)
    for res in results:
        a = res.alert
        if a.error is not None:
            continue
        where = a.where
        if not res.matches or not res.receivers:
            c.add("sim-route-unmatched", "맞는 라우트·수신자가 없다" if res.matches else "맞는 라우트가 없다", where)
        else:
            if all(m.is_root for m in res.matches):
                c.add("sim-route-default", f"route → `{res.receivers[0]}`", where)
            if len(res.matches) > 1:
                c.add("sim-route-multiple", " / ".join(f"`{r}`" for r in res.receivers), where)
            first = res.matches[0]
            if not first.group_labels:
                c.add("sim-group-key-broad", f"묶음 라벨 없음 → `{first.group_key}`", where)
            elif "alertname" not in first.group_labels:
                c.add("sim-group-key-broad", f"묶음 {first.group_key}", where)
        if res.silenced:
            c.add("sim-alert-silenced", "침묵 " + ", ".join(res.silenced_by), where)
        if res.inhibited:
            sources = [f"alert[{i}] {bundle.alerts[i].alertname}" for i in res.inhibited_by]
            c.add("sim-alert-inhibited", "억제원 " + ", ".join(sources), where)


# --------------------------------------------------------------------------- 진입점

def audit_bundle(bundle: Bundle) -> AuditResult:
    c = _Collector()
    policy = bundle.policy
    # 묶음 수준
    if not bundle.rule_files and bundle.alertmanager is None:
        c.add("bundle-no-input", "규칙 파일도 Alertmanager 설정도 없다 — 알림·침묵만으로는 라우팅을 계산할 수 없다", None)
        if not bundle.has_anything():
            return _finish(c)
        if bundle.has_alerts_input or bundle.has_silences_input:
            return _finish(c)
    if bundle.rule_files and bundle.alertmanager is None:
        c.add("bundle-no-alertmanager", "", None)
    if bundle.alertmanager is not None and not bundle.rule_files:
        c.add("bundle-no-rules", "", None)
    if bundle.alertmanager is not None and not bundle.has_alerts_input:
        c.add("bundle-no-alerts", "", None)
    # 규칙 파일
    if bundle.rule_files:
        all_rules = _audit_rule_files(c, bundle)
        _audit_rule_graph(c, all_rules)
    # Alertmanager 설정
    if bundle.alertmanager is not None:
        _audit_am_config(c, bundle.alertmanager)
    # 기준
    _audit_policy(c, bundle)
    # 시뮬레이션
    _audit_sim(c, bundle)
    return _finish(c)


def compare_results(before: AuditResult, after: AuditResult) -> dict:
    """전/후 — 규칙 단위로 해결·새로 생김·남음."""
    b = before.rules_hit
    a = after.rules_hit
    resolved = sorted(b - a, key=lambda r: (AREA_ORDER.index(RULES[r].area), r))
    new = sorted(a - b, key=lambda r: (AREA_ORDER.index(RULES[r].area), r))
    remaining = sorted(b & a, key=lambda r: (AREA_ORDER.index(RULES[r].area), r))
    return {
        "before_score": before.score, "after_score": after.score,
        "before_verdict": before.verdict_ko(), "after_verdict": after.verdict_ko(),
        "resolved": resolved, "new": new, "remaining": remaining,
        "resolved_count": len(resolved), "new_count": len(new), "remaining_count": len(remaining),
        "before_rules_hit": len(b), "after_rules_hit": len(a),
    }
