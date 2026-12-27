"""고치기 — 자동으로 할 수 있는 것만 새 파일에 쓰고, 다시 읽어 채점한다.

자동 수정은 뜻이 분명히 보존되는 것만 한다:
- 알림 `labels` 안의 `$value` → 주석 `value` 로 옮긴다 (라벨 값이 바뀌면 새 알림이 되어 for 가 끝나지 않는다)
- 알림 `labels.alertname` 제거 (Prometheus 가 `alert` 이름으로 덮어쓴다)
- 녹화 규칙의 `for`·`keep_firing_for` 제거 (Prometheus 가 "invalid field" 로 거부한다)
- 똑같은 규칙이 두 번 있으면 뒤엣것 제거 (평가만 두 배)
- Alertmanager 예전 `match`·`match_re` → `matchers`, `source_match*`·`target_match*` → `*_matchers`

소리는 내지 않는다. 판단이 필요한 것(임계치·for·수신자·키 교체)은 `skipped` 에 남기고 사람 몫으로 둔다.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import alertmanager as AM
from . import ruleset as RS
from .audit import AuditResult, audit_bundle, compare_results
from .model import Bundle, Policy
from .rule_defs import NOTE, RULES

ALLOWED_SUFFIXES = {".yml", ".yaml"}


@dataclass
class FixOutcome:
    path: str
    kind: str                     # rules | alertmanager
    text: str
    changes: list[str]
    skipped: list[str]
    before: AuditResult | None = None
    after: AuditResult | None = None

    def to_dict(self) -> dict:
        return {"path": self.path, "kind": self.kind, "changes": self.changes, "skipped": self.skipped,
                "compare": compare_results(self.before, self.after) if self.before and self.after else None}


def _rule_signature_raw(r: dict) -> tuple:
    labels = r.get("labels") if isinstance(r.get("labels"), dict) else {}
    annotations = r.get("annotations") if isinstance(r.get("annotations"), dict) else {}
    return (r.get("alert"), r.get("record"), " ".join(str(r.get("expr", "")).split()),
            json.dumps({str(k): str(v) for k, v in labels.items()}, sort_keys=True, ensure_ascii=False),
            json.dumps({str(k): str(v) for k, v in annotations.items()}, sort_keys=True, ensure_ascii=False),
            str(r.get("for")), str(r.get("keep_firing_for")))


def fix_rules_text(entry: RS.RuleFileEntry) -> tuple[str | None, list[str], list[str]]:
    """규칙 YAML 텍스트 → (고친 텍스트, 바꾼 것, 사람 몫)."""
    changes: list[str] = []
    skipped: list[str] = []
    data = copy.deepcopy(entry.yaml.data)
    if not isinstance(data, dict) or not isinstance(data.get("groups"), list):
        return None, [], ["규칙 파일 구조를 읽지 못해 고치지 않는다"]
    seen: set[tuple] = set()
    for g in data["groups"]:
        if not isinstance(g, dict) or not isinstance(g.get("rules"), list):
            continue
        new_rules = []
        for r in g["rules"]:
            if not isinstance(r, dict):
                new_rules.append(r)
                continue
            kind = "alert" if r.get("alert") is not None else "record" if r.get("record") is not None else "invalid"
            name = r.get("alert") or r.get("record") or "?"
            if kind == "record":
                for key in ("for", "keep_firing_for"):
                    if key in r:
                        r.pop(key)
                        changes.append(f"record {name}: `{key}` 제거 (녹화 규칙에 없는 필드 — Prometheus 가 거부)")
                if r.get("__name__") is not None:
                    skipped.append(f"record {name}: `__name__` 필드는 사람이 확인")
            labels = r.get("labels")
            if isinstance(labels, dict):
                for key, value in list(labels.items()):
                    if isinstance(value, str) and "$value" in value:
                        labels.pop(key)
                        annotations = r.get("annotations")
                        if not isinstance(annotations, dict):
                            annotations = {}
                            r["annotations"] = annotations
                        if "value" not in annotations:
                            annotations["value"] = "{{ $value | humanize }}"
                        changes.append(f"{kind} {name}: labels.{key} 의 `$value` → annotations.value")
                for key, value in list(labels.items()):
                    if isinstance(value, str) and "$value" in value:
                        pass
                if not labels:
                    r.pop("labels", None)
            if kind == "alert" and isinstance(r.get("labels"), dict) and "alertname" in r["labels"]:
                r["labels"].pop("alertname")
                if not r["labels"]:
                    r.pop("labels", None)
                changes.append(f"alert {name}: labels.alertname 제거 (Prometheus 가 `alert` 값으로 덮어쓴다)")
            sig = _rule_signature_raw(r)
            if sig in seen:
                changes.append(f"중복 규칙 제거: {kind} {name}")
                continue
            seen.add(sig)
            new_rules.append(r)
        g["rules"] = new_rules
    text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, default_flow_style=False)
    return text, changes, skipped


def _legacy_matchers(match: dict | None, match_re: dict | None) -> list[str]:
    out: list[str] = []
    for key, value in (match or {}).items():
        out.append(f"{key}={_am_quote(str(value))}")
    for key, value in (match_re or {}).items():
        out.append(f"{key}=~{_am_quote(str(value))}")
    return out


def _am_quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _fix_route(raw: dict, changes: list[str], path: str = "route") -> None:
    legacy = _legacy_matchers(raw.get("match"), raw.get("match_re"))
    if legacy:
        existing = raw.get("matchers") if isinstance(raw.get("matchers"), list) else []
        merged = []
        for item in legacy + existing:
            if item not in merged:
                merged.append(item)
        raw["matchers"] = merged
        raw.pop("match", None)
        raw.pop("match_re", None)
        changes.append(f"{path}: 예전 match/match_re → matchers {len(legacy)}개")
    children = raw.get("routes")
    if isinstance(children, list):
        for index, child in enumerate(children):
            if isinstance(child, dict):
                _fix_route(child, changes, f"{path}.routes[{index}]")


def fix_alertmanager_text(cfg: AM.AMConfig) -> tuple[str | None, list[str], list[str]]:
    changes: list[str] = []
    skipped: list[str] = []
    data = copy.deepcopy(cfg.yaml.data)
    if not isinstance(data, dict):
        return None, [], ["Alertmanager 설정 구조를 읽지 못해 고치지 않는다"]
    if isinstance(data.get("route"), dict):
        _fix_route(data["route"], changes)
    inhibit = data.get("inhibit_rules")
    if isinstance(inhibit, list):
        for index, rule in enumerate(inhibit):
            if not isinstance(rule, dict):
                continue
            for prefix in ("source", "target"):
                legacy = _legacy_matchers(rule.get(f"{prefix}_match"), rule.get(f"{prefix}_match_re"))
                if legacy:
                    existing = rule.get(f"{prefix}_matchers") if isinstance(rule.get(f"{prefix}_matchers"), list) else []
                    merged = []
                    for item in legacy + existing:
                        if item not in merged:
                            merged.append(item)
                    rule[f"{prefix}_matchers"] = merged
                    rule.pop(f"{prefix}_match", None)
                    rule.pop(f"{prefix}_match_re", None)
                    changes.append(f"inhibit_rules[{index}]: {prefix}_match* → {prefix}_matchers {len(legacy)}개")
            if "equal" in rule and rule.get("equal") is None:
                rule.pop("equal")
    text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, default_flow_style=False)
    return text, changes, skipped


def _clone_bundle_with(bundle: Bundle, *, rule_files=None, alertmanager=None) -> Bundle:
    return Bundle(
        rule_files=list(rule_files if rule_files is not None else bundle.rule_files),
        alertmanager=alertmanager if alertmanager is not None else bundle.alertmanager,
        alerts=list(bundle.alerts), alerts_error=bundle.alerts_error,
        has_alerts_input=bundle.has_alerts_input,
        silences=list(bundle.silences), silences_error=bundle.silences_error,
        has_silences_input=bundle.has_silences_input, policy=copy.deepcopy(bundle.policy),
    )


def apply_rules_fix(bundle: Bundle, entry: RS.RuleFileEntry, out_path: str,
                    before: AuditResult | None = None) -> FixOutcome:
    text, changes, skipped = fix_rules_text(entry)
    if text is None:
        raise ValueError(skipped[0] if skipped else "고칠 수 없다")
    target = Path(out_path)
    if target.suffix.lower() not in ALLOWED_SUFFIXES:
        raise ValueError("출력은 .yml 또는 .yaml 로 주세요")
    if target.exists():
        raise FileExistsError(f"이미 있는 파일이다 — 덮어쓰지 않는다: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    new_entry = RS.load_rules_text(target.name, text)
    files = list(bundle.rule_files)
    if entry in files:
        files[files.index(entry)] = new_entry
    else:
        files.append(new_entry)
    after_bundle = _clone_bundle_with(bundle, rule_files=files)
    after = audit_bundle(after_bundle)
    before_result = before or audit_bundle(bundle)
    return FixOutcome(str(target), "rules", text, changes, skipped, before_result, after)


def apply_alertmanager_fix(bundle: Bundle, out_path: str,
                           before: AuditResult | None = None) -> FixOutcome:
    cfg = bundle.alertmanager
    if cfg is None:
        raise ValueError("불러온 Alertmanager 설정이 없다 — load_alertmanager 로 먼저 넣으세요")
    text, changes, skipped = fix_alertmanager_text(cfg)
    if text is None:
        raise ValueError(skipped[0] if skipped else "고칠 수 없다")
    target = Path(out_path)
    if target.suffix.lower() not in ALLOWED_SUFFIXES:
        raise ValueError("출력은 .yml 또는 .yaml 로 주세요")
    if target.exists():
        raise FileExistsError(f"이미 있는 파일이다 — 덮어쓰지 않는다: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    new_cfg = AM.load_alertmanager(text, target.name)
    after_bundle = _clone_bundle_with(bundle, alertmanager=new_cfg)
    after = audit_bundle(after_bundle)
    before_result = before or audit_bundle(bundle)
    return FixOutcome(str(target), "alertmanager", text, changes, skipped, before_result, after)


# --------------------------------------------------------------------------- 계획

AUTO_RULES = {"template-value-in-label", "rule-label-reserved", "rule-for-on-record",
              "rule-keep-firing-on-record", "rule-duplicate-exact", "am-legacy-match",
              "am-inhibit-legacy-match"}


def harden_plan(result: AuditResult) -> dict:
    """걸린 규칙을 '자동 수정 가능' 과 '사람 몫' 으로 나눈다."""
    auto: dict[str, list[str]] = {}
    human: dict[str, list[str]] = {}
    for f in result.by_severity():
        if f.severity == NOTE:
            continue
        bucket = auto if f.rule in AUTO_RULES else human
        bucket.setdefault(f.rule, []).append(f.detail or f.where or "")
    return {"auto": auto, "human": human,
            "auto_count": sum(len(v) for v in auto.values()),
            "human_count": sum(len(v) for v in human.values())}


def verification_plan(bundle: Bundle) -> list[str]:
    """붙이기 전에 실제 Prometheus·Alertmanager 로 확인할 순서 (이 도구는 실행하지 않는다)."""
    steps = [
        "1. 규칙 문법 — `promtool check rules 규칙.yml` 이 0으로 끝나는지 (이 도구의 막음 0과 같은지)",
        "2. 규칙 lint — `promtool check rules --lint=all 파일.yml` 로 중복 규칙·모범 확인",
        "3. 설정 문법 — `amtool check-config alertmanager.yml` 이 SUCCESS 인지",
        "4. 라우팅 — `amtool config routes test --config.file=alertmanager.yml alertname=… severity=…` 결과가 "
        "이 도구의 route_simulate 와 같은지",
        "5. 억제 — 테스트 Alertmanager 에 source·target 알림을 넣고 `/api/v2/alerts?inhibited=true` 에서 "
        "target 이 inhibitedBy 로 보이는지",
        "6. 침묵 — 활성 침묵의 matchers 가 의도한 알림에만 맞는지 `amtool silence query` 로 확인",
        "7. 규칙 평가 — `promtool test rules` 로 합성 시계열에서 `for`·`keep_firing_for` 가 의도대로 발화/해제되는지",
        "8. 실환경 — `curl $PROM/api/v1/rules` 의 health·lastError 가 ok 인지, `ALERTS` 로 발화 이력 확인",
    ]
    if bundle.policy.scrape_interval_s is None:
        steps.insert(0, "0. 기준의 `scrape_interval` 이 15s 가정이다 — 실제 값을 `set_policy` 로 넣고 다시 재세요")
    return steps


def summarize_plan(plan: dict) -> list[str]:
    lines: list[str] = []
    lines.append(f"자동 수정 가능 {plan['auto_count']}건:")
    if not plan["auto"]:
        lines.append("  (없음)")
    for rule_id, details in plan["auto"].items():
        lines.append(f"  - {rule_id} ({len(details)}): {details[0]}")
    lines.append(f"사람 몫 {plan['human_count']}건:")
    if not plan["human"]:
        lines.append("  (없음)")
    for rule_id, details in list(plan["human"].items())[:20]:
        lines.append(f"  - {rule_id} ({len(details)}): {details[0]}")
    if len(plan["human"]) > 20:
        lines.append(f"  … 외 {len(plan['human']) - 20}종")
    return lines


def rule_title(rule_id: str) -> str:
    return RULES[rule_id].title if rule_id in RULES else rule_id
