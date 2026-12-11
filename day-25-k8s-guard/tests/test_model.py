"""자료 구조 — 수량·이름·퍼센트·선택자·점수."""

from __future__ import annotations

import pytest

from k8s_guard.audit import _matches_workload, _qos, _selector_matches
from k8s_guard.model import (AuditResult, Bundle, Finding, int_or_percent, is_dns_label,
                            is_dns_subdomain, is_env_name, parse_quantity)


@pytest.mark.parametrize("value,expected", [
    ("500m", 0.5), ("1", 1.0), (2, 2.0), ("1Gi", 1024 ** 3), ("10Mi", 10 * 1024 ** 2),
    ("0.5", 0.5), ("2k", 2000), ("1e3", 1000), ("100n", 1e-7),
])
def test_parse_quantity(value, expected):
    assert parse_quantity(value) == pytest.approx(expected)


@pytest.mark.parametrize("value", ["", "lots", None, True, "1GiB", "12 3", "1..2"])
def test_parse_quantity_rejects(value):
    assert parse_quantity(value) is None


@pytest.mark.parametrize("value,ok", [
    ("web", True), ("web-2", True), ("Web", False), ("web_app", False),
    ("-web", False), ("a" * 63, True), ("a" * 64, False), ("", False),
])
def test_dns_label(value, ok):
    assert is_dns_label(value) is ok


def test_dns_subdomain_allows_dots():
    assert is_dns_subdomain("api.example.com")
    assert not is_dns_subdomain("api..example.com")


@pytest.mark.parametrize("value,ok", [("LOG_LEVEL", True), ("_X", True), ("1ST", False),
                                      ("log-level", False), ("", False)])
def test_env_name(value, ok):
    assert is_env_name(value) is ok


@pytest.mark.parametrize("value,total,up,expected", [
    (1, 10, False, 1), ("25%", 10, False, 2), ("25%", 10, True, 3),
    ("50%", 3, False, 1), ("50%", 3, True, 2), (None, 3, False, None),
    ("x", 3, False, None), (True, 3, False, None), (2.0, 3, False, 2),
])
def test_int_or_percent(value, total, up, expected):
    assert int_or_percent(value, total, round_up=up) == expected


def test_selector_matches():
    assert _selector_matches({"app": "web"}, {"app": "web", "tier": "api"})
    assert not _selector_matches({"app": "web"}, {"app": "api"})
    assert not _selector_matches({}, {"app": "web"})


def test_expression_matching():
    labels = {"app": "web", "tier": "api"}
    assert _matches_workload({}, [{"key": "tier", "operator": "In", "values": ["api"]}], labels)
    assert not _matches_workload({}, [{"key": "tier", "operator": "NotIn", "values": ["api"]}], labels)
    assert _matches_workload({}, [{"key": "tier", "operator": "Exists"}], labels)
    assert not _matches_workload({}, [{"key": "zone", "operator": "Exists"}], labels)
    assert _matches_workload({}, [{"key": "zone", "operator": "DoesNotExist"}], labels)
    assert not _matches_workload({}, [{"key": "tier", "operator": "Bogus"}], labels)


def test_qos_guaranteed(make_bundle):
    from k8s_guard.audit import audit
    bundle = make_bundle({"x.yaml": """apiVersion: v1
kind: Pod
metadata: {name: p, namespace: app}
spec:
  containers:
    - name: c
      image: nginx:1.25
      resources:
        requests: {cpu: 100m, memory: 128Mi}
        limits: {cpu: 100m, memory: 128Mi}
"""})
    assert _qos(bundle.docs[0]) == "Guaranteed"


def test_qos_burstable_and_besteffort(make_bundle):
    burstable = make_bundle({"x.yaml": """apiVersion: v1
kind: Pod
metadata: {name: p, namespace: app}
spec:
  containers:
    - name: c
      image: nginx:1.25
      resources:
        requests: {cpu: 100m}
        limits: {cpu: 200m, memory: 128Mi}
"""})
    assert _qos(burstable.docs[0]) == "Burstable"
    empty = make_bundle({"y.yaml": """apiVersion: v1
kind: Pod
metadata: {name: p, namespace: app}
spec:
  containers: [{name: c, image: nginx:1.25}]
"""})
    assert _qos(empty.docs[0]) == "BestEffort"


def test_finding_and_result_helpers(make_bundle):
    from k8s_guard.audit import audit
    result = audit(make_bundle({"x.yaml": """apiVersion: apps/v1
kind: Deployment
metadata: {name: web, namespace: app}
spec:
  replicas: 1
  selector: {matchLabels: {app: web}}
  template:
    metadata: {labels: {app: web}}
    spec:
      containers: [{name: web, image: "nginx:latest"}]
"""}))
    assert result.counts()["block"] == 0
    assert result.counts()["warn"] >= 1
    assert result.verdict in ("주의", "보류")
    assert all(0 <= result.score <= 100 for _ in [0])
    line = result.findings[0].line()
    assert line.startswith(("■", "▲", "·"))
    assert result.filtered(severity="warn") == [f for f in result.findings if f.severity == "warn"]
    assert result.rules_hit()
    assert result.ordered()[0].severity in ("block", "warn", "info")


def test_bundle_get_respects_namespace(make_bundle):
    bundle = make_bundle({
        "a.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: cfg, namespace: one}\n",
        "b.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: cfg, namespace: two}\n"})
    assert bundle.get("ConfigMap", "cfg", "one").namespace == "one"
    assert bundle.get("ConfigMap", "cfg", "three") is None
    assert bundle.get("ConfigMap", "nope") is None


def test_empty_result_shape():
    result = AuditResult(bundle=Bundle(root=None))
    assert result.counts() == {"block": 0, "warn": 0, "info": 0}
    assert result.filtered() == []
    assert isinstance(Finding("x", "warn", "a", "b"), Finding)
