"""테스트 도우미 — 깨끗한 규칙·설정을 기준선으로 두고 한 군데씩 망가뜨린다."""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from alert_guard import alertmanager as AM  # noqa: E402
from alert_guard import audit as A  # noqa: E402
from alert_guard import model as M  # noqa: E402
from alert_guard import ruleset as RS  # noqa: E402

EXAMPLES = ROOT / "examples"
NOW = 1798243200.0     # 2026-12-26T00:00:00Z
DEL = object()

BASE_ALERT = {
    "alert": "GoodAlert",
    "expr": 'up{job="api"} == 0',
    "for": "5m",
    "labels": {"severity": "warning"},
    "annotations": {
        "summary": "{{ $labels.job }} down",
        "description": "{{ $value | humanize }}",
        "runbook_url": "https://runbooks.example.test/good-alert",
        "dashboard": "https://grafana.example.test/d/api?var-job={{ $labels.job }}",
    },
}

BASE_ANNOTATIONS = copy.deepcopy(BASE_ALERT["annotations"])
BASE_RECORD = {"record": "job:up:sum", "expr": "sum by (job) (up)"}

BASE_AM = {
    "global": {"resolve_timeout": "5m"},
    "route": {
        "receiver": "default",
        "group_by": ["alertname", "team"],
        "routes": [{"matchers": ['severity="critical"'], "receiver": "paper"}],
    },
    "receivers": [
        {"name": "default", "webhook_configs": [{"url": "https://alerts.example.test/hook"}]},
        {"name": "paper", "webhook_configs": [{"url": "https://alerts.example.test/paper"}]},
    ],
}


def _apply(rule: dict, over: dict) -> dict:
    for key, value in over.items():
        if value is DEL:
            rule.pop(key, None)
        else:
            rule[key] = copy.deepcopy(value)
    return rule


def alert_rule(**over) -> dict:
    return _apply(copy.deepcopy(BASE_ALERT), over)


def record_rule(name: str = "job:up:sum", expr: str = "sum by (job) (up)", **over) -> dict:
    rule = copy.deepcopy(BASE_RECORD)
    rule["record"] = name
    rule["expr"] = expr
    return _apply(rule, over)


def make_group(rules, name: str = "g", interval="1m", labels=None, **extra) -> dict:
    group: dict = {"name": name}
    if interval is not DEL:
        group["interval"] = interval
    if labels is not None:
        group["labels"] = labels
    else:
        group["labels"] = {"team": "api"}
    group["rules"] = rules
    group.update(extra)
    return group


def rules_text(*groups) -> str:
    return yaml.safe_dump({"groups": list(groups)}, sort_keys=False, allow_unicode=True)


def group_text(rules=None, **group_over) -> str:
    rules = [alert_rule()] if rules is None else rules
    return rules_text(make_group(rules, **group_over))


def alert_text(**over) -> str:
    return rules_text(make_group([alert_rule(**over)]))


def am_dict(mut=None) -> dict:
    data = copy.deepcopy(BASE_AM)
    if mut is not None:
        replaced = mut(data)
        if isinstance(replaced, dict):
            data = replaced
    return data


def am_text(mut=None) -> str:
    return yaml.safe_dump(am_dict(mut), sort_keys=False, allow_unicode=True)


def alerts_text(*items) -> str:
    return yaml.safe_dump({"alerts": list(items)}, sort_keys=False, allow_unicode=True)


def alert_item(alertname="GoodAlert", state="firing", **labels) -> dict:
    return {"labels": {"alertname": alertname, "team": "api", **labels}, "state": state}


def silences_text(*items) -> str:
    return yaml.safe_dump({"silences": list(items)}, sort_keys=False, allow_unicode=True)


def silence_item(**over) -> dict:
    item = {
        "id": "s-1",
        "matchers": ['alertname="GoodAlert"'],
        "startsAt": "2026-12-25T20:00:00Z",
        "endsAt": "2026-12-26T02:00:00Z",
        "createdBy": "alice",
        "comment": "test",
    }
    item.update(over)
    return item


def bundle(*, rules=None, am=None, alerts=None, silences=None, scrape="15s", evaluation="1m", now=NOW,
           required_labels=None, required_annotations=None, forbidden_receivers=None, max_for=None,
           severity_min_for=None, policy_yaml=None) -> M.Bundle:
    b = M.Bundle()
    if scrape:
        M.set_policy(b, scrape_interval=scrape)
    if evaluation:
        M.set_policy(b, evaluation_interval=evaluation)
    if now is not None:
        M.set_policy(b, now=now)
    if required_labels or required_annotations or forbidden_receivers or max_for or severity_min_for:
        M.set_policy(b, required_labels=required_labels, required_annotations=required_annotations,
                     forbidden_receivers=forbidden_receivers, max_for=max_for, severity_min_for=severity_min_for)
    if policy_yaml is not None:
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8") as handle:
            handle.write(policy_yaml)
            path = Path(handle.name)
        M.load_policy_file(b, path)
        path.unlink(missing_ok=True)
    if rules is not None:
        M.add_rules_text(b, "rules.yml", rules)
    if am is not None:
        M.add_alertmanager_text(b, am, "alertmanager.yml")
    if alerts is not None:
        M.add_alerts_text(b, alerts)
    if silences is not None:
        M.add_silences_text(b, silences)
    return b


def result(**kw) -> A.AuditResult:
    return A.audit_bundle(bundle(**kw))


def hits(**kw) -> set[str]:
    if "rules" not in kw:
        kw["rules"] = alert_text()
    return result(**kw).rules_hit


def load_example(name: str) -> tuple[M.Bundle, A.AuditResult]:
    bundle_ = M.Bundle()
    M.load_bundle_dir(bundle_, EXAMPLES / name)
    return bundle_, A.audit_bundle(bundle_)
