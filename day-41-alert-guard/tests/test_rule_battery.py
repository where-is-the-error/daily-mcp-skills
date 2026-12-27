"""규칙 배터리 — 규칙 207종 전부가 최소 한 번은 실제로 걸리는지 1:1 로 확인한다."""

from __future__ import annotations

import copy

import pytest
import yaml

import testkit as T
from alert_guard import audit as A
from alert_guard import model as M
from alert_guard import ruleset as RS
from alert_guard.rule_defs import RULES

DEL = T.DEL
NOW = T.NOW


def _alert(**over):
    return T.alert_text(**over)


def _group(rules=None, **kw):
    return T.group_text(rules=rules, **kw)


def _rec(*rules, **kw):
    return T.rules_text(T.make_group(list(rules), **kw))


def _dup_rulefile():
    b = T.bundle(am=T.am_text(), alerts=T.alerts_text(T.alert_item(severity="warning")))
    M.add_rules_text(b, "rules.yml", _alert())
    M.add_rules_text(b, "rules.yml", _alert())
    return b


def _non_utf8():
    b = T.bundle(am=T.am_text(), alerts=T.alerts_text(T.alert_item(severity="warning")))
    entry = RS.load_rules_text("bad.yml", "", text_error="UTF-8 로 읽지 못했다")
    entry.non_utf8 = "UTF-8 로 읽지 못했다"
    b.rule_files.append(entry)
    return b


def _am(mut):
    return T.am_text(mut)


def _routes_add(route: dict):
    def mut(d):
        d["route"]["routes"].append(route)
    return mut


def _child_set(key, value):
    def mut(d):
        d["route"]["routes"][0][key] = value
    return mut


def _root_set(key, value):
    def mut(d):
        d["route"][key] = value
    return mut


def _receiver_append(receiver: dict):
    def mut(d):
        d["receivers"].append(receiver)
    return mut


def _receiver_default_add(key, value):
    def mut(d):
        d["receivers"][0][key] = value
    return mut


def _webhook_url(url: str):
    def mut(d):
        d["receivers"][0]["webhook_configs"] = [{"url": url}]
    return mut


def _clean_alerts():
    return T.alerts_text(T.alert_item(severity="warning"))


def _inhibit_conf(rule: dict):
    def mut(d):
        d["inhibit_rules"] = [rule]
    return mut


TRIGGERS = {
    # ------------------------------------------------------------------ bundle 16
    "bundle-no-input": lambda: M.Bundle(),
    "bundle-empty-file": lambda: {"rules": "", "am": _am(None), "alerts": _clean_alerts()},
    "bundle-non-utf8": _non_utf8,
    "bundle-yaml-tab": lambda: {"rules": "groups:\n\t- name: g\n", "am": _am(None), "alerts": _clean_alerts()},
    "bundle-yaml-error": lambda: {"rules": "groups: [unclosed\n"},
    "bundle-yaml-duplicate-key": lambda: {"rules": "groups:\n  - name: g\n    name: h\n    rules: []\n"},
    "bundle-not-mapping": lambda: {"rules": "- a\n- b\n"},
    "bundle-bom": lambda: {"rules": "\ufeff" + _alert()},
    "bundle-rules-too-large": lambda: {"rules": _alert() + "\n# " + "x" * 1_100_000},
    "bundle-rules-no-groups": lambda: {"rules": "foo: bar\n"},
    "bundle-rules-unknown-top-key": lambda: {"rules": yaml.safe_dump(
        {"extra": 1, "groups": [T.make_group([T.alert_rule()])]}, sort_keys=False)},
    "bundle-rules-groups-not-list": lambda: {"rules": "groups: {a: 1}\n"},
    "bundle-rulefile-duplicate-name": _dup_rulefile,
    "bundle-no-rules": lambda: {"am": _am(None), "alerts": _clean_alerts()},
    "bundle-no-alertmanager": lambda: {"rules": _alert()},
    "bundle-no-alerts": lambda: {"rules": _alert(), "am": _am(None)},

    # ------------------------------------------------------------------ group 15
    "group-not-mapping": lambda: {"rules": T.rules_text("just a string")},
    "group-name-missing": lambda: {"rules": yaml.safe_dump({"groups": [{"rules": [T.alert_rule()]}]})},
    "group-name-invalid": lambda: {"rules": _group(name="")},
    "group-name-duplicate": lambda: {"rules": T.rules_text(
        T.make_group([T.alert_rule()], name="g"), T.make_group([T.alert_rule(expr='up{job="db"} == 0')], name="g"))},
    "group-rules-missing": lambda: {"rules": yaml.safe_dump({"groups": [{"name": "g"}]})},
    "group-rules-not-list": lambda: {"rules": yaml.safe_dump({"groups": [{"name": "g", "rules": "x"}]})},
    "group-interval-invalid": lambda: {"rules": _group(interval="1x")},
    "group-interval-zero": lambda: {"rules": _group(interval="0s")},
    "group-interval-too-small": lambda: {"rules": _group(interval="5s")},
    "group-limit-invalid": lambda: {"rules": _group(limit=0)},
    "group-labels-invalid": lambda: {"rules": _group(labels={"bad label": "x"})},
    "group-query-offset-negative": lambda: {"rules": _group(query_offset="-5m")},
    "group-rule-not-mapping": lambda: {"rules": _group(rules=["oops"])},
    "group-unknown-field": lambda: {"rules": _group(concurrency=4)},
    "group-partial-response-invalid": lambda: {"rules": _group(partial_response_strategy="ignore")},

    # ------------------------------------------------------------------ rule 39
    "rule-both-alert-record": lambda: {"rules": _group([{**T.alert_rule(), "record": "job:x:sum"}])},
    "rule-neither-alert-record": lambda: {"rules": _group([{"expr": "up == 0"}])},
    "rule-alert-name-invalid": lambda: {"rules": _alert(alert="")},
    "rule-alert-name-style": lambda: {"rules": _alert(alert="low_alert_name")},
    "rule-alert-name-too-long": lambda: {"rules": _alert(alert="A" + "b" * 60)},
    "rule-expr-missing": lambda: {"rules": _alert(expr=DEL)},
    "rule-expr-not-string": lambda: {"rules": _alert(expr=["up == 0"])},
    "rule-expr-empty": lambda: {"rules": _alert(expr="")},
    "rule-expr-scalar": lambda: {"rules": _alert(expr="1")},
    "rule-record-name-invalid": lambda: {"rules": _rec(T.record_rule(name="bad name!"))},
    "rule-record-name-convention": lambda: {"rules": _rec(T.record_rule(name="rec_no_colons"))},
    "rule-for-invalid": lambda: {"rules": _alert(**{"for": "300"})},
    "rule-for-on-record": lambda: {"rules": _rec(T.record_rule(**{"for": "5m"}))},
    "rule-keep-firing-invalid": lambda: {"rules": _alert(keep_firing_for="soon")},
    "rule-keep-firing-on-record": lambda: {"rules": _rec(T.record_rule(keep_firing_for="5m"))},
    "rule-labels-not-map": lambda: {"rules": _alert(labels=["severity", "warning"])},
    "rule-label-name-invalid": lambda: {"rules": _alert(labels={"severity": "warning", "bad-label": "x"})},
    "rule-label-reserved": lambda: {"rules": _alert(labels={"severity": "warning", "alertname": "X"})},
    "rule-annotations-not-map": lambda: {"rules": _alert(annotations="text")},
    "rule-annotation-key-invalid": lambda: {"rules": _alert(annotations={
        "summary": "x", "Bad Key": "y"})},
    "rule-annotation-empty": lambda: {"rules": _alert(annotations={
        "summary": "", "description": "{{ $value | humanize }}", "runbook_url": "https://r", "dashboard": "https://d"})},
    "rule-unknown-field": lambda: {"rules": _alert(obstacle=1)},
    "rule-duplicate-exact": lambda: {"rules": T.rules_text(
        T.make_group([T.alert_rule()], name="g1"), T.make_group([T.alert_rule()], name="g2"))},
    "rule-duplicate-alert-name": lambda: {"rules": T.rules_text(T.make_group([
        T.alert_rule(),
        T.alert_rule(expr='up{job="web"} == 0', labels={"severity": "warning", "component": "web"}),
    ]))},
    "rule-duplicate-record-expr": lambda: {"rules": _rec(
        T.record_rule("job:a:sum", "sum by (job) (up)"), T.record_rule("job:b:sum", "sum by (job) (up)"))},
    "rule-for-missing": lambda: {"rules": _alert(**{"for": DEL})},
    "rule-for-zero": lambda: {"rules": _alert(**{"for": "0s"})},
    "rule-for-shorter-than-interval": lambda: {"rules": _alert(**{"for": "30s"})},
    "rule-for-not-multiple": lambda: {"rules": _alert(**{"for": "90s"})},
    "rule-for-very-long": lambda: {"rules": _alert(**{"for": "25h"})},
    "rule-keep-firing-shorter-than-interval": lambda: {"rules": _alert(keep_firing_for="30s")},
    "rule-for-plus-keep-long": lambda: {"rules": _alert(**{"for": "20h"}, keep_firing_for="5h")},
    "rule-severity-missing": lambda: {"rules": _alert(labels={"team": "api"})},
    "rule-severity-invalid": lambda: {"rules": _alert(labels={"severity": "urgent"})},
    "rule-severity-empty": lambda: {"rules": _alert(labels={"severity": ""})},
    "rule-summary-missing": lambda: {"rules": _alert(annotations={
        "description": "{{ $value | humanize }}", "runbook_url": "https://r", "dashboard": "https://d"})},
    "rule-description-missing": lambda: {"rules": _alert(annotations={
        "summary": "x", "runbook_url": "https://r", "dashboard": "https://d"})},
    "rule-runbook-missing": lambda: {"rules": _alert(annotations={
        "summary": "x", "description": "{{ $value | humanize }}", "dashboard": "https://d"})},
    "rule-dashboard-missing": lambda: {"rules": _alert(annotations={
        "summary": "x", "description": "{{ $value | humanize }}", "runbook_url": "https://r"})},

    # ------------------------------------------------------------------ expr 39
    "expr-parse-error": lambda: {"rules": _alert(expr="up == 0 ~ 1")},
    "expr-unexpected-token": lambda: {"rules": _alert(expr="up == 0 0")},
    "expr-unexpected-eof": lambda: {"rules": _alert(expr="up ==")},
    "expr-unclosed-paren": lambda: {"rules": _alert(expr="sum(up == 0")},
    "expr-unclosed-brace": lambda: {"rules": _alert(expr='up{job="api"')},
    "expr-unclosed-bracket": lambda: {"rules": _alert(expr="rate(up[5m")},
    "expr-unclosed-string": lambda: {"rules": _alert(expr='up{job="api} == 0')},
    "expr-unknown-function": lambda: {"rules": _alert(expr="humanize_rate(up[5m]) > 0")},
    "expr-experimental-function": lambda: {"rules": _alert(expr="first_over_time(up[5m]) > 0")},
    "expr-arity": lambda: {"rules": _alert(expr="rate(up[5m], 1) > 0")},
    "expr-arg-type": lambda: {"rules": _alert(expr="rate(up) > 0")},
    "expr-scalar-comparison-no-bool": lambda: {"rules": _alert(expr="1 > 0")},
    "expr-set-op-scalar": lambda: {"rules": _alert(expr="vector(1) and 1")},
    "expr-invalid-regex": lambda: {"rules": _alert(expr='up{job=~"["} == 0')},
    "expr-regex-re2-unsupported": lambda: {"rules": _alert(expr='up{job=~"(?=api).*"} == 0')},
    "expr-invalid-duration": lambda: {"rules": _alert(expr="rate(up[0m]) > 0")},
    "expr-empty-selector": lambda: {"rules": _alert(expr='{job=~".*"} == 0')},
    "expr-bad-label-name": lambda: {"rules": _alert(expr="sum by (1bad) (up) > 0")},
    "expr-bad-matcher": lambda: {"rules": _alert(expr="up{job=api} == 0")},
    "expr-duplicate-matcher": lambda: {"rules": _alert(expr='up{job="api",job="api"} == 0')},
    "expr-conflicting-matchers": lambda: {"rules": _alert(expr='up{job="api",job="web"} == 0')},
    "expr-no-comparison": lambda: {"rules": _alert(expr='up{job="api"}')},
    "expr-comparison-in-agg-without-bool": lambda: {"rules": _alert(expr="sum(up > 0) > 0")},
    "expr-rate-on-gauge": lambda: {"rules": _alert(expr="rate(node_memory_MemAvailable_bytes[5m]) < 0")},
    "expr-window-below-scrape": lambda: {"rules": _alert(expr="rate(http_requests_total[10s]) > 0")},
    "expr-window-below-2x-scrape": lambda: {"rules": _alert(expr="rate(http_requests_total[20s]) > 0")},
    "expr-window-below-4x-scrape": lambda: {"rules": _alert(expr="rate(http_requests_total[30s]) > 0")},
    "expr-irate-window-large": lambda: {"rules": _alert(expr="irate(http_requests_total[10m]) > 0")},
    "expr-absent-plain": lambda: {"rules": _alert(expr="absent(up)")},
    "expr-absent-over-time-window": lambda: {"rules": _alert(expr='absent_over_time(up{job="api"}[30s]) > 0')},
    "expr-histogram-quantile-no-le": lambda: {"rules": _alert(
        expr="histogram_quantile(0.9, sum by (job) (rate(http_request_duration_seconds_bucket[5m]))) > 0.5")},
    "expr-histogram-quantile-range": lambda: {"rules": _alert(
        expr="histogram_quantile(95, sum by (le) (rate(http_request_duration_seconds_bucket[5m]))) > 0.5")},
    "expr-histogram-quantile-not-bucket": lambda: {"rules": _alert(
        expr="histogram_quantile(0.9, sum by (le) (rate(http_request_duration_seconds[5m]))) > 0.5")},
    "expr-aggregation-no-grouping": lambda: {"rules": _alert(expr="sum(rate(http_requests_total[5m])) > 0")},
    "expr-aggregation-duplicate-label": lambda: {"rules": _alert(expr="sum by (job, job) (up) > 0")},
    "expr-time-modifier-in-alert": lambda: {"rules": _alert(expr="up offset 1h == 0")},
    "expr-topk-in-alert": lambda: {"rules": _alert(expr="topk(3, up) > 0")},
    "expr-label-replace-in-alert": lambda: {"rules": _alert(
        expr='label_replace(up == 0, "svc", "$1", "job", "(.*)") > 0')},
    "expr-subquery-no-step": lambda: {"rules": _alert(
        expr="max_over_time(rate(http_requests_total[5m])[1h:]) > 0")},

    # ------------------------------------------------------------------ template 12
    "template-unclosed": lambda: {"rules": _alert(annotations={
        **T.BASE_ANNOTATIONS, "summary": "oops {{ $labels.job "})},
    "template-empty": lambda: {"rules": _alert(annotations={**T.BASE_ANNOTATIONS, "summary": "{{ }}"})},
    "template-value-in-label": lambda: {"rules": _alert(
        labels={"severity": "warning", "value": "{{ $value }}"})},
    "template-label-absent": lambda: {"rules": _alert(
        expr="sum by (job) (up) > 0", annotations={**T.BASE_ANNOTATIONS,
                                                   "dashboard": "https://d?i={{ $labels.instance }}"})},
    "template-bad-labels-ref": lambda: {"rules": _alert(annotations={
        **T.BASE_ANNOTATIONS, "description": "{{ $label.job }}"})},
    "template-unknown-variable": lambda: {"rules": _alert(annotations={
        **T.BASE_ANNOTATIONS, "description": "{{ $extra }}"})},
    "template-unbalanced-control": lambda: {"rules": _alert(annotations={
        **T.BASE_ANNOTATIONS, "summary": "{{ if eq $value 0 }}down"})},
    "template-unknown-function": lambda: {"rules": _alert(annotations={
        **T.BASE_ANNOTATIONS, "description": "{{ humanizeSeconds $value }}"})},
    "template-query-function": lambda: {"rules": _alert(annotations={
        **T.BASE_ANNOTATIONS, "description": '{{ query "up" | first | value }}'})},
    "template-humanize-missing": lambda: {"rules": _alert(annotations={
        **T.BASE_ANNOTATIONS, "description": "{{ $value }}"})},
    "template-control-in-label": lambda: {"rules": _alert(
        labels={"severity": "warning", "env": "{{ if eq $value 0 }}down{{ end }}"})},
    "template-annotation-too-long": lambda: {"rules": _alert(annotations={
        **T.BASE_ANNOTATIONS, "description": "x" * 501})},

    # ------------------------------------------------------------------ record 6
    "record-expr-scalar": lambda: {"rules": _rec(T.record_rule("job:one:sum", "1"))},
    "record-refers-later-in-group": lambda: {"rules": _rec(
        T.record_rule("job:first:sum", "job:second:sum * 2"), T.record_rule("job:second:sum", "sum by (job) (up)"))},
    "record-missing-definition": lambda: {"rules": _rec(T.record_rule("job:new:sum", "job:other:sum * 2"))},
    "record-unused": lambda: {"rules": _rec(T.record_rule())},
    "record-cycle": lambda: {"rules": _rec(
        T.record_rule("job:a:sum", "job:b:sum + 1"), T.record_rule("job:b:sum", "job:a:sum + 1"))},
    "record-same-expr-as-alert": lambda: {"rules": _rec(
        T.alert_rule(expr="up == 0"), T.record_rule("job:down:sum", "up == 0"))},

    # ------------------------------------------------------------------ am_route 52
    "am-parse-error": lambda: {"rules": _alert(), "am": "route: [unclosed\n", "alerts": _clean_alerts()},
    "am-not-mapping": lambda: {"rules": _alert(), "am": "- a\n- b\n", "alerts": _clean_alerts()},
    "am-empty": lambda: {"rules": _alert(), "am": "", "alerts": _clean_alerts()},
    "am-unknown-top-key": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        lambda d: d.update({"mystery": 1}))},
    "am-route-missing": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        lambda d: d.pop("route"))},
    "am-route-not-mapping": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        lambda d: d.update({"route": "x"}))},
    "am-root-receiver-missing": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        lambda d: d["route"].pop("receiver"))},
    "am-root-route-matchers": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _root_set("matchers", ['severity="critical"']))},
    "am-root-route-time-intervals": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        lambda d: (d["route"].update({"mute_time_intervals": ["t"]}),
                   d.update({"time_intervals": [{"name": "t", "time_intervals": [
                       {"times": [{"start_time": "00:00", "end_time": "06:00"}]}]}]})))},
    "am-receivers-missing": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        lambda d: d.pop("receivers"))},
    "am-receivers-not-list": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        lambda d: d.update({"receivers": "x"}))},
    "am-receiver-name-missing": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _receiver_append({"webhook_configs": [{"url": "https://alerts.example.test/x"}]}))},
    "am-receiver-duplicate": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _receiver_append({"name": "default", "webhook_configs": [{"url": "https://alerts.example.test/x"}]}))},
    "am-receiver-undefined": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _child_set("receiver", "ghost"))},
    "am-receiver-empty": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _receiver_append({"name": "empty1"}))},
    "am-receiver-multi-integration": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _receiver_default_add("email_configs", [{"to": "a@example.test", "smarthost": "mail.example.test:25"}]))},
    "am-receiver-unknown-field": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _receiver_append({"name": "typo", "slack_config": []}))},
    "am-receiver-field-type": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _receiver_append({"name": "tg", "telegram_configs": [{"chat_id": "<CHAT_ID>", "bot_token": "x"}]}))},
    "am-webhook-url-missing": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _webhook_url(None) if False else (lambda d: d["receivers"][0].update({"webhook_configs": [{}]})))},
    "am-webhook-url-invalid": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _webhook_url("not a url"))},
    "am-webhook-url-insecure": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _webhook_url("http://alerts.example.test/hook"))},
    "am-url-secret": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _webhook_url("https://hooks.example.test/services/T00000000/B00000000/EXAMPLEEXAMPLEEXAMPLEEXAMPLEEXAMPLE1"))},
    "am-slack-api-url-missing": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _receiver_append({"name": "s", "slack_configs": [{"channel": "#alerts"}]}))},
    "am-email-to-missing": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _receiver_default_add("email_configs", [{"smarthost": "mail.example.test:25"}]))},
    "am-smtp-missing": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _receiver_default_add("email_configs", [{"to": "a@example.test"}]))},
    "am-matcher-syntax": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _child_set("matchers", ["severity"]))},
    "am-matcher-regex-invalid": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _child_set("matchers", ['severity=~"["']))},
    "am-matcher-regex-re2": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _child_set("matchers", ['severity=~"(?=crit).*"']))},
    "am-matcher-empty-regex": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _child_set("matchers", ['severity=~".*"']))},
    "am-legacy-match": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        lambda d: (d["route"]["routes"][0].pop("matchers"), d["route"]["routes"][0].update({"match": {"severity": "critical"}})))},
    "am-route-group-by-invalid": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _child_set("group_by", ["bad-label"]))},
    "am-route-group-by-dup": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _root_set("group_by", ["alertname", "alertname"]))},
    "am-route-group-by-wildcard-mixed": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _root_set("group_by", ["...", "alertname"]))},
    "am-route-group-by-no-alertname": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _child_set("group_by", ["team"]))},
    "am-route-group-by-empty": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _child_set("group_by", []))},
    "am-route-interval-invalid": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _child_set("group_wait", "1x"))},
    "am-route-interval-zero": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _child_set("group_interval", "0s"))},
    "am-route-repeat-shorter-than-group": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _child_set("repeat_interval", "1m"))},
    "am-route-group-wait-gt-interval": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _root_set("group_wait", "10m"))},
    "am-route-child-no-matchers": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _routes_add({"receiver": "paper"}))},
    "am-route-continue": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _child_set("continue", True))},
    "am-route-too-deep": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        lambda d: d["route"]["routes"][0].update({"routes": [{"matchers": ['team="api"'], "receiver": "paper",
            "routes": [{"matchers": ['job="api"'], "receiver": "paper",
                        "routes": [{"matchers": ['env="prod"'], "receiver": "paper",
                                    "routes": [{"matchers": ['instance="a"'], "receiver": "paper"}]}]}]}]}))},
    "am-route-time-interval-undefined": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _child_set("mute_time_intervals", ["ghost"]))},
    "am-route-unknown-field": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _child_set("mystery", 1))},
    "am-time-interval-duplicate": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        lambda d: d.update({"time_intervals": [
            {"name": "t", "time_intervals": [{"times": [{"start_time": "00:00", "end_time": "06:00"}]}]},
            {"name": "t", "time_intervals": [{"times": [{"start_time": "00:00", "end_time": "06:00"}]}]}]}))},
    "am-time-interval-invalid": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        lambda d: d.update({"time_intervals": [
            {"name": "t", "time_intervals": [{"times": [{"start_time": "25:00"}]}]}]}))},
    "am-inhibit-missing-matcher": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _inhibit_conf({"source_matchers": ['severity="critical"'], "equal": ["job"]}))},
    "am-inhibit-equal-invalid": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _inhibit_conf({"source_matchers": ['severity="critical"'], "target_matchers": ['severity="warning"'],
                       "equal": ["bad!"]}))},
    "am-inhibit-identical": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _inhibit_conf({"source_matchers": ['severity="critical"'], "target_matchers": ['severity="critical"']}))},
    "am-inhibit-legacy-match": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _inhibit_conf({"source_match": {"severity": "critical"}, "target_matchers": ['severity="warning"']}))},
    "am-global-resolve-invalid": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        lambda d: d["global"].update({"resolve_timeout": "5x"}))},
    "am-templates-invalid": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        lambda d: d.update({"templates": "not-a-list"}))},

    # ------------------------------------------------------------------ am_sim 19
    "sim-alerts-not-list": lambda: {"rules": _alert(), "am": _am(None), "alerts": "alerts: 5\n"},
    "sim-alert-not-mapping": lambda: {"rules": _alert(), "am": _am(None), "alerts": "alerts:\n  - oops\n"},
    "sim-alert-no-labels": lambda: {"rules": _alert(), "am": _am(None),
                                    "alerts": T.alerts_text({"labels": {"severity": "warning"}, "state": "firing"})},
    "sim-alert-duplicate": lambda: {"rules": _alert(), "am": _am(None),
                                    "alerts": T.alerts_text(T.alert_item(severity="warning"),
                                                            T.alert_item(severity="warning"))},
    "sim-route-unmatched": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        lambda d: d["route"].update({"routes": [{"matchers": ['team="api"']}]}))},
    "sim-route-default": lambda: {"rules": _alert(), "am": _am(None), "alerts": _clean_alerts()},
    "sim-route-multiple": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        lambda d: d["route"].update({"routes": [
            {"matchers": ['severity="warning"'], "receiver": "paper", "continue": True},
            {"matchers": ['team="api"'], "receiver": "paper"}]}))},
    "sim-group-key-broad": lambda: {"rules": _alert(), "alerts": _clean_alerts(), "am": _am(
        _root_set("group_by", []))},
    "sim-silence-not-list": lambda: {"rules": _alert(), "am": _am(None), "alerts": _clean_alerts(),
                                     "silences": "silences: 5\n"},
    "sim-silence-invalid": lambda: {"rules": _alert(), "am": _am(None), "alerts": _clean_alerts(),
                                    "silences": T.silences_text(T.silence_item(matchers=["severity=critical"]))},
    "sim-silence-empty": lambda: {"rules": _alert(), "am": _am(None), "alerts": _clean_alerts(),
                                  "silences": T.silences_text(T.silence_item(matchers=[]))},
    "sim-silence-ends-before-start": lambda: {"rules": _alert(), "am": _am(None), "alerts": _clean_alerts(),
                                              "silences": T.silences_text(T.silence_item(
                                                  startsAt="2026-12-26T10:00:00Z", endsAt="2026-12-26T09:00:00Z"))},
    "sim-silence-expired": lambda: {"rules": _alert(), "am": _am(None), "alerts": _clean_alerts(),
                                    "silences": T.silences_text(T.silence_item(
                                        startsAt="2026-12-20T00:00:00Z", endsAt="2026-12-21T00:00:00Z"))},
    "sim-silence-future": lambda: {"rules": _alert(), "am": _am(None), "alerts": _clean_alerts(),
                                   "silences": T.silences_text(T.silence_item(
                                       startsAt="2027-01-01T00:00:00Z", endsAt="2027-01-02T00:00:00Z"))},
    "sim-silence-long": lambda: {"rules": _alert(), "am": _am(None), "alerts": _clean_alerts(),
                                 "silences": T.silences_text(T.silence_item(
                                     startsAt="2026-12-25T00:00:00Z", endsAt="2027-01-10T00:00:00Z"))},
    "sim-silence-no-creator": lambda: {"rules": _alert(), "am": _am(None), "alerts": _clean_alerts(),
                                       "silences": T.silences_text(T.silence_item(createdBy=""))},
    "sim-alert-silenced": lambda: {"rules": _alert(), "am": _am(None), "alerts": _clean_alerts(),
                                   "silences": T.silences_text(T.silence_item())},
    "sim-alert-inhibited": lambda: {"rules": _alert(),
                                    "am": _am(_inhibit_conf({"source_matchers": ['severity="critical"'],
                                                             "target_matchers": ['severity="warning"'],
                                                             "equal": ["job"]})),
                                    "alerts": T.alerts_text(
                                        T.alert_item("SrcDown", severity="critical", job="api"),
                                        T.alert_item(severity="warning", job="api"))},
    "sim-inhibit-self-class": lambda: {"rules": _alert(),
                                       "am": _am(_inhibit_conf({"source_matchers": ['severity="critical"'],
                                                                "target_matchers": ['severity="critical"']})),
                                       "alerts": T.alerts_text(
                                           T.alert_item("CritDown", severity="critical", job="api"))},

    # ------------------------------------------------------------------ policy 9
    "policy-scrape-interval-invalid": lambda: {"rules": _alert(), "scrape": "1x"},
    "policy-eval-interval-invalid": lambda: {"rules": _alert(), "evaluation": "1x"},
    "policy-scrape-interval-default": lambda: {"rules": _alert(), "scrape": None},
    "policy-required-label-missing": lambda: {"rules": _alert(), "required_labels": ["owner"]},
    "policy-required-annotation-missing": lambda: {"rules": _alert(), "required_annotations": ["owner"]},
    "policy-forbidden-receiver": lambda: {"rules": _alert(), "am": _am(None), "alerts": _clean_alerts(),
                                          "forbidden_receivers": ["paper"]},
    "policy-min-for": lambda: {"rules": _alert(), "severity_min_for": {"warning": "10m"}},
    "policy-max-for": lambda: {"rules": _alert(), "max_for": "2m"},
    "policy-now-default": lambda: {"rules": _alert(), "am": _am(None), "alerts": _clean_alerts(), "now": None},
}


def _run(factory) -> A.AuditResult:
    made = factory()
    if isinstance(made, M.Bundle):
        return A.audit_bundle(made)
    return T.result(**made)


def test_battery_covers_catalog_exactly():
    assert set(TRIGGERS) == set(RULES), (set(RULES) - set(TRIGGERS), set(TRIGGERS) - set(RULES))


@pytest.mark.parametrize("rule_id", sorted(TRIGGERS))
def test_rule_fires(rule_id: str):
    assert rule_id in _run(TRIGGERS[rule_id]).rules_hit


def test_clean_baseline_has_no_block_or_warn():
    res = T.result(rules=_alert(), am=T.am_text(), alerts=_clean_alerts(),
                   silences=T.silences_text(T.silence_item(matchers=['alertname="ScheduledMaintenance"'])))
    bad = [f for f in res.findings if f.severity in ("block", "warn", "hold")]
    assert bad == [], [f"{f.rule} {f.detail}" for f in bad]
    assert res.score == 100 and res.verdict == "pass"
