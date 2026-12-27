"""Alertmanager — 매처·라우트(route.go 그대로)·상속·억제·침묵."""

from __future__ import annotations

import pytest

import testkit as T
from alert_guard import alertmanager as AM


# --------------------------------------------------------------------------- 매처

@pytest.mark.parametrize("text, name, op, value", [
    ('severity="critical"', "severity", "=", "critical"),
    ('severity="critical"', "severity", "=", "critical"),
    ('severity = "critical"', "severity", "=", "critical"),
    ('job=~"api|web"', "job", "=~", "api|web"),
    ('job!="api"', "job", "!=", "api"),
    ('job!~"api.*"', "job", "!~", "api.*"),
    ('"service name"="a b"', "service name", "=", "a b"),
    ('team="api"  ', "team", "=", "api"),
])
def test_parse_matcher_ok(text, name, op, value):
    m = AM.parse_matcher(text)
    assert m.error is None and (m.name, m.op, m.value) == (name, op, value)


@pytest.mark.parametrize("text", ["severity", 'severity=critical', '=critical', "severity=~", 'severity="x" junk',
                                  'bad name="x"'])
def test_parse_matcher_errors(text):
    assert AM.parse_matcher(text).error is not None


def test_matcher_regex_errors():
    bad = AM.parse_matcher('job=~"["')
    assert bad.error is not None and bad.regex_problem is not None
    re2 = AM.parse_matcher('job=~"(?=api).*"')
    assert re2.error is None and re2.regex_ok is False and re2.regex_problem.startswith("RE2")


def test_matcher_escapes():
    m = AM.parse_matcher(r'msg="a\"b\\c\nd"')
    assert m.value == 'a"b\\c\nd'


def test_matcher_matches_semantics():
    m = AM.parse_matcher('job=~"api"')
    assert m.matches({"job": "api"}) and not m.matches({"job": "api-1"}) and not m.matches({})
    assert AM.parse_matcher('job!=""').matches({"job": "api"})
    assert not AM.parse_matcher('job!=""').matches({})
    assert AM.parse_matcher('job!~".*"').matches({}) is False


def test_legacy_matchers_sorted_and_flagged():
    out = AM.matchers_from_legacy({"severity": "critical"}, regex=False)
    assert out[0].legacy is True and out[0].op == "=" and out[0].matches({"severity": "critical"})
    out2 = AM.matchers_from_legacy({"job": "api|web"}, regex=True)
    assert out2[0].op == "=~"


# --------------------------------------------------------------------------- 라우트

def _cfg(yaml_text: str) -> AM.AMConfig:
    cfg = AM.load_alertmanager(yaml_text)
    assert cfg.route is not None
    return cfg


def test_route_match_first_child_wins():
    cfg = _cfg(T.am_text())
    matched = AM.match_routes(cfg.route, {"alertname": "X", "severity": "critical", "team": "api"})
    assert [r.receiver for r in matched] == ["paper"]


def test_route_match_root_when_no_child():
    cfg = _cfg(T.am_text())
    matched = AM.match_routes(cfg.route, {"alertname": "X", "severity": "warning", "team": "api"})
    assert [r.receiver for r in matched] == ["default"]
    assert matched[0].depth == 0


def test_route_continue_checks_siblings():
    cfg = _cfg(T.am_text(lambda d: d["route"].update({"routes": [
        {"matchers": ['severity="warning"'], "receiver": "paper", "continue": True},
        {"matchers": ['team="api"'], "receiver": "default"}]})))
    matched = AM.match_routes(cfg.route, {"alertname": "X", "severity": "warning", "team": "api"})
    assert sorted(r.receiver for r in matched) == ["default", "paper"]


def test_route_without_continue_stops_at_first_sibling():
    cfg = _cfg(T.am_text(lambda d: d["route"].update({"routes": [
        {"matchers": ['severity="warning"'], "receiver": "paper"},
        {"matchers": ['team="api"'], "receiver": "default"}]})))
    matched = AM.match_routes(cfg.route, {"alertname": "X", "severity": "warning", "team": "api"})
    assert [r.receiver for r in matched] == ["paper"]


def test_route_child_match_replaces_parent_receiver():
    # route.go — 자식이 맞으면 부모 라우트의 receiver 는 쓰지 않는다 (continue 라도)
    cfg = _cfg(T.am_text(lambda d: d["route"]["routes"][0].update({
        "continue": True,
        "routes": [{"matchers": ['team="api"'], "receiver": "default"}]})))
    matched = AM.match_routes(cfg.route, {"alertname": "X", "severity": "critical", "team": "api"})
    assert [r.receiver for r in matched] == ["default"]


def test_route_inheritance():
    cfg = _cfg(T.am_text(lambda d: d["route"]["routes"][0].update({"group_wait": "10s", "repeat_interval": "1h"})))
    child = cfg.route.children[0]
    assert cfg.route.eff_group_by == ["alertname", "team"]
    assert child.eff_group_by == ["alertname", "team"]
    assert child.eff_group_wait_s == 10.0
    assert child.eff_group_interval_s == 300.0      # 기본 5m
    assert child.eff_repeat_interval_s == 3600.0
    assert cfg.route.eff_repeat_interval_s == 14400.0  # 기본 4h


def test_route_group_by_explicit_empty_replaces_inherited():
    cfg = _cfg(T.am_text(lambda d: d["route"]["routes"][0].update({"group_by": []})))
    child = cfg.route.children[0]
    assert child.eff_group_by == [] and child.eff_group_by_all is False


def test_route_group_by_wildcard():
    cfg = _cfg(T.am_text(lambda d: d["route"].update({"group_by": ["..."]})))
    assert cfg.route.eff_group_by_all is True
    gl = AM.group_labels_for(cfg.route, {"alertname": "X", "team": "api"})
    assert gl == {"alertname": "X", "team": "api"}


def test_route_parse_errors_collected():
    cfg = _cfg(T.am_text(lambda d: d["route"]["routes"][0].update({"matchers": ["severity"], "group_by": ["a", "a"]})))
    child = cfg.route.children[0]
    assert child.matchers[0].error is not None
    assert child.group_by_error == "dup"


def test_root_matchers_still_block_matching():
    cfg = _cfg(T.am_text(lambda d: d["route"].update({"matchers": ['severity="critical"']})))
    assert AM.match_routes(cfg.route, {"alertname": "X", "severity": "warning"}) == []


def test_group_key_and_labels():
    cfg = _cfg(T.am_text())
    labels = {"alertname": "HighErrorRate", "severity": "warning", "team": "api"}
    matched = AM.match_routes(cfg.route, labels)[0]
    gl = AM.group_labels_for(matched, labels)
    assert gl == {"alertname": "HighErrorRate", "team": "api"}


def test_route_tree_walk_counts():
    cfg = _cfg(T.am_text())
    assert sum(1 for _ in cfg.route.walk()) == 2


# --------------------------------------------------------------------------- 억제·침묵·시뮬레이션

def _sim(alerts, silences="", am_mut=None):
    cfg = _cfg(T.am_text(am_mut))
    a, err = AM.load_alerts_data(__import__("yaml").safe_load(T.alerts_text(*alerts)))
    assert err is None
    s, serr = AM.load_silences_data(__import__("yaml").safe_load(silences)) if silences else ([], None)
    return AM.simulate(cfg, a, s, T.NOW)


def test_simulation_receivers_and_group():
    results = _sim([T.alert_item(severity="warning")])
    assert results[0].receivers == ["default"]
    assert results[0].matches[0].group_key == "alertname=GoodAlert,team=api"


def test_inhibition_two_sided_exclusion():
    # source·target 양쪽에 모두 맞는 알림은 서로를 억제하지 않는다 (inhibit.go)
    rule = {"source_matchers": ['severity=~"critical|warning"'], "target_matchers": ['severity=~"critical|warning"'],
            "equal": ["job"]}
    results = _sim([T.alert_item("A", severity="critical", job="api"),
                    T.alert_item("B", severity="warning", job="api")],
                   am_mut=lambda d: d.update({"inhibit_rules": [rule]}))
    assert results[1].inhibited is False


def test_inhibition_one_sided_source_inhibits():
    rule = {"source_matchers": ['severity="critical"'], "target_matchers": ['severity="warning"'], "equal": ["job"]}
    results = _sim([T.alert_item("A", severity="critical", job="api"),
                    T.alert_item("B", severity="warning", job="api")],
                   am_mut=lambda d: d.update({"inhibit_rules": [rule]}))
    assert results[1].inhibited_by == [0] and results[0].inhibited is False


def test_inhibition_requires_equal_labels():
    rule = {"source_matchers": ['severity="critical"'], "target_matchers": ['severity="warning"'], "equal": ["job"]}
    results = _sim([T.alert_item("A", severity="critical", job="api"),
                    T.alert_item("B", severity="warning", job="web")],
                   am_mut=lambda d: d.update({"inhibit_rules": [rule]}))
    assert results[1].inhibited is False


def test_inhibition_equal_missing_both_is_equal():
    rule = {"source_matchers": ['severity="critical"'], "target_matchers": ['severity="warning"'], "equal": ["cluster"]}
    results = _sim([T.alert_item("A", severity="critical", job="api"),
                    T.alert_item("B", severity="warning", job="api")],
                   am_mut=lambda d: d.update({"inhibit_rules": [rule]}))
    assert results[1].inhibited is True


def test_pending_alert_does_not_inhibit():
    rule = {"source_matchers": ['severity="critical"'], "target_matchers": ['severity="warning"'], "equal": ["job"]}
    results = _sim([T.alert_item("A", state="pending", severity="critical", job="api"),
                    T.alert_item("B", severity="warning", job="api")],
                   am_mut=lambda d: d.update({"inhibit_rules": [rule]}))
    assert results[1].inhibited is False


def test_silenced_alert_still_inhibits():
    # 실제 Alertmanager 0.35.1 로 확인한 동작: 침묵된 source 도 억제원이 된다
    rule = {"source_matchers": ['severity="critical"'], "target_matchers": ['severity="warning"'], "equal": ["job"]}
    silences = T.silences_text(T.silence_item(matchers=['alertname="A"']))
    results = _sim([T.alert_item("A", severity="critical", job="api"),
                    T.alert_item("B", severity="warning", job="api")], silences,
                   am_mut=lambda d: d.update({"inhibit_rules": [rule]}))
    assert results[0].silenced is True and results[1].inhibited is True


def test_silence_states():
    silences = [
        AM.SilenceItem(index=1, matchers=[AM.parse_matcher('alertname="GoodAlert"')], starts_at=0, ends_at=T.NOW + 1, id="s1"),
        AM.SilenceItem(index=2, matchers=[AM.parse_matcher('alertname="GoodAlert"')], starts_at=T.NOW + 1, ends_at=T.NOW + 100, id="s2"),
        AM.SilenceItem(index=3, matchers=[AM.parse_matcher('alertname="GoodAlert"')], starts_at=T.NOW - 100, ends_at=T.NOW, id="s3"),
    ]
    assert [s.active_at(T.NOW) for s in silences] == [True, False, False]
    results = _sim([T.alert_item(severity="warning")], T.silences_text(T.silence_item()))
    assert results[0].silenced_by == ["s-1"]


def test_silence_api_v2_matcher_dicts():
    silences, err = AM.load_silences_data({"silences": [{
        "id": "x", "matchers": [
            {"name": "alertname", "value": "GoodAlert", "isRegex": False, "isEqual": True},
            {"name": "team", "value": "api", "isRegex": False, "isEqual": False}],
        "startsAt": "2026-12-25T00:00:00Z", "endsAt": "2026-12-26T02:00:00Z", "createdBy": "a", "comment": "c"}]})
    assert err is None and silences[0].error is None
    assert silences[0].matches({"alertname": "GoodAlert", "team": "web"})
    assert not silences[0].matches({"alertname": "GoodAlert", "team": "api"})


def test_silence_load_errors():
    silences, err = AM.load_silences_data({"silences": [{"matchers": ["severity=critical"]}]})
    assert err is None and silences[0].error == "invalid"
    assert "not list" not in silences[0].error


def test_load_alerts_shapes():
    alerts, err = AM.load_alerts_data([{"labels": {"alertname": "X", "n": 3}, "state": "firing"}])
    assert err is None and alerts[0].labels == {"alertname": "X", "n": "3"} and alerts[0].state == "firing"
    alerts2, err2 = AM.load_alerts_data({"alerts": [{"alertname": "Y", "severity": "warning"}]})
    assert err2 is None and alerts2[0].labels["alertname"] == "Y"
    bad, list_err = AM.load_alerts_data({"alerts": 5})
    assert bad == [] and list_err == "not_list"


def test_parse_rfc3339():
    ts, err = AM.parse_rfc3339("2026-12-26T00:00:00Z")
    assert err is None and ts == T.NOW
    assert AM.parse_rfc3339("nope")[0] is None
    assert AM.parse_rfc3339("2020-01-01T00:00:00")[0] is not None   # 시간대 없음 → UTC


def test_load_alertmanager_errors_and_top_keys():
    cfg = AM.load_alertmanager("route: [unclosed\n")
    assert not cfg.yaml.ok
    cfg2 = AM.load_alertmanager("route:\n  receiver: r\nmystery: 1\nreceivers: []\n")
    assert cfg2.unknown_top == ["mystery"] and cfg2.route_error is None
    cfg3 = AM.load_alertmanager("receivers: []\n")
    assert cfg3.route_error == "missing" and cfg3.receivers_error is None
