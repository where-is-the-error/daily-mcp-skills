"""시나리오 — before/after 예제, 라우팅·억제 결과, 기준."""

from __future__ import annotations

import testkit as T
from alert_guard import alertmanager as AM
from alert_guard import audit as A
from alert_guard import rule_defs as R


def test_before_example_numbers():
    bundle, res = T.load_example("before")
    assert res.score == 0 and res.verdict == "hold"
    assert res.counts == {"block": 61, "warn": 122, "note": 103, "hold": 0}
    assert len(res.rules_hit) == 127
    assert bundle.alertmanager is not None and bundle.alertmanager.route is not None
    assert len(bundle.alerts) == 8 and len(bundle.silences) == 6


def test_after_example_numbers():
    bundle, res = T.load_example("after")
    assert res.score == 100 and res.verdict == "pass"
    assert res.counts == {"block": 0, "warn": 0, "note": 3, "hold": 0}
    assert res.rules_hit == {"am-route-continue", "sim-alert-inhibited"}


def test_before_after_comparison():
    _, before = T.load_example("before")
    _, after = T.load_example("after")
    diff = A.compare_results(before, after)
    assert diff["resolved_count"] == 125 and diff["new_count"] == 0 and diff["remaining_count"] == 2
    assert "rule-for-on-record" in diff["resolved"] and "am-root-route-matchers" in diff["resolved"]


def test_before_key_findings_present():
    _, res = T.load_example("before")
    for rule_id in ("bundle-yaml-duplicate-key", "group-name-duplicate", "group-limit-invalid",
                    "group-query-offset-negative", "template-value-in-label", "rule-label-reserved",
                    "expr-empty-selector", "expr-regex-re2-unsupported", "am-root-route-matchers",
                    "am-url-secret", "am-receiver-field-type", "sim-silence-empty", "policy-forbidden-receiver"):
        assert rule_id in res.rules_hit, rule_id


def test_after_simulation_matches_amtool_and_alertmanager():
    bundle, _ = T.load_example("after")
    results = AM.simulate(bundle.alertmanager, bundle.alerts, bundle.silences, bundle.policy.now)
    by_name = {r.alert.alertname: r for r in results}
    assert by_name["HighLatency"].receivers == ["api-team"]       # critical 이지만 team=api 자식이 이김
    assert by_name["HighErrorRate"].receivers == ["slack"]
    assert by_name["NodeDown"].receivers == ["pager"]
    assert by_name["HostDiskFull"].receivers == ["slack"]
    assert by_name["HighErrorRate"].inhibited_by == [0]
    assert by_name["HostDiskFull"].inhibited_by == [2]
    assert by_name["HighLatency"].silenced is False


def test_after_group_keys():
    bundle, _ = T.load_example("after")
    results = AM.simulate(bundle.alertmanager, bundle.alerts, bundle.silences, bundle.policy.now)
    keys = {r.alert.alertname: r.matches[0].group_key for r in results}
    assert keys["HighErrorRate"] == "alertname=HighErrorRate,team=api"
    assert keys["NodeDown"] == "alertname=NodeDown,team=infra"


def test_before_simulation_notes():
    bundle, res = T.load_example("before")
    assert "sim-route-unmatched" in res.rules_hit      # 루트 매처 때문에 경고 알림이 안 맞음
    assert "sim-alert-silenced" in res.rules_hit       # DiskFull 이 s-long 에 걸림
    assert "sim-alert-inhibited" in res.rules_hit      # DiskFull 이 NodeDown 에 억제
    assert "sim-alert-duplicate" in res.rules_hit
    assert "sim-silence-expired" in res.rules_hit


def test_area_counts_have_all_areas():
    _, res = T.load_example("before")
    assert set(res.area_counts) == set(R.AREA_ORDER)
    assert all(v > 0 for v in res.area_counts.values())


def test_findings_filter_by_area_and_severity():
    _, res = T.load_example("before")
    blocks = [f for f in res.findings if f.severity == "block"]
    assert all(R.RULES[f.rule].severity == "block" for f in blocks)
    assert res.by_area("am_route")


def test_audit_empty_bundle():
    res = A.audit_bundle(T.M.Bundle())
    assert res.verdict == "hold" and res.rules_hit == {"bundle-no-input"}


def test_hold_result_makes_verdict_hold():
    res = T.result(rules=T.rules_text(T.make_group([T.record_rule("job:new:sum", "job:other:sum * 2")])))
    assert res.verdict == "hold" and "record-missing-definition" in res.rules_hit


def test_warn_only_is_warn_verdict():
    res = T.result(rules=T.alert_text(**{"for": "30s"}))
    assert res.verdict == "warn" and res.score == 92


def test_score_floor_zero():
    _, res = T.load_example("before")
    assert res.score == 0


def test_compare_results_generic():
    before = T.result(rules=T.alert_text(**{"for": "30s"}))
    after = T.result(rules=T.alert_text())
    diff = A.compare_results(before, after)
    assert diff["resolved"] == ["rule-for-shorter-than-interval"] and diff["new"] == []


def test_group_labels_merge_into_policy_and_alert():
    rules = T.rules_text(T.make_group([T.alert_rule(labels={"severity": "warning"})], labels={"team": "api", "owner": "sre"}))
    res = T.result(rules=rules, required_labels=["team", "owner"])
    assert "policy-required-label-missing" not in res.rules_hit
    res2 = T.result(rules=rules, required_labels=["team", "missing"])
    assert "policy-required-label-missing" in res2.rules_hit


def test_simulation_with_pending_alert_routes_but_does_not_inhibit():
    rule = {"source_matchers": ['severity="critical"'], "target_matchers": ['severity="warning"'], "equal": ["job"]}
    bundle = T.bundle(rules=T.alert_text(), am=T.am_text(lambda d: d.update({"inhibit_rules": [rule]})),
                      alerts=T.alerts_text(T.alert_item("Src", state="pending", severity="critical", job="api"),
                                           T.alert_item("Dst", severity="warning", job="api")))
    cfg = bundle.alertmanager
    results = AM.simulate(cfg, bundle.alerts, bundle.silences, T.NOW)
    assert results[0].receivers and results[1].inhibited is False
