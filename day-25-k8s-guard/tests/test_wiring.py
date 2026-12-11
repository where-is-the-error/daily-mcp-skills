"""배선 — Service selector·targetPort, Ingress, NetworkPolicy."""

from __future__ import annotations

import pytest

from conftest import deployment

DEPLOY = deployment("""        - name: web
          image: "nginx:1.25.3@sha256:3333333333333333333333333333333333333333333333333333333333333333"
          ports: [{name: http, containerPort: 8080}]
""")


def _service(selector="app: web", ports=None, extra=""):
    ports = ports or "    - name: http\n      port: 80\n      targetPort: http\n"
    return f"""apiVersion: v1
kind: Service
metadata: {{name: web, namespace: app}}
spec:
  {extra}selector: {{{selector}}}
  ports:
{ports}"""


def test_service_matches_deployment(audit_of):
    result = audit_of({"d.yaml": DEPLOY, "s.yaml": _service()})
    assert "service-selector-matches-nothing" not in {f.rule for f in result.findings}
    endpoints = result.stats["endpoints"][0]
    assert endpoints["workloads"] == ["Deployment/app/web"]
    assert endpoints["pods"] == 1


def test_pod_count_uses_replicas(audit_of):
    many = deployment("""        - name: web
          image: "nginx:1.25.3@sha256:3333333333333333333333333333333333333333333333333333333333333333"
          ports: [{name: http, containerPort: 8080}]
""", replicas=4)
    result = audit_of({"d.yaml": many, "s.yaml": _service()})
    assert result.stats["endpoints"][0]["pods"] == 4


def test_other_namespace_pods_are_not_counted(audit_of):
    other = DEPLOY.replace("namespace: app", "namespace: other")
    result = audit_of({"d.yaml": other, "s.yaml": _service()})
    assert result.stats["endpoints"][0]["workloads"] == []
    # 같은 네임스페이스에 워크로드가 없으면 '묶음에 없다'고 단정하지 않는다
    assert "service-selector-matches-nothing" not in {f.rule for f in result.findings}


def test_externalname_needs_no_selector(rules_of):
    text = """apiVersion: v1
kind: Service
metadata: {name: db, namespace: app}
spec:
  type: ExternalName
  externalName: db.example.com
"""
    assert "service-selector-empty" not in rules_of({"s.yaml": text})


def test_headless_without_selector_is_allowed(rules_of):
    text = """apiVersion: v1
kind: Service
metadata: {name: peers, namespace: app}
spec:
  clusterIP: None
  ports: [{name: peer, port: 9000}]
"""
    assert "service-selector-empty" not in rules_of({"s.yaml": text})


def test_service_only_bundle_does_not_claim_mismatch(rules_of):
    assert "service-selector-matches-nothing" not in rules_of({"s.yaml": _service()})


def test_numeric_target_port_needs_no_declaration(rules_of):
    text = _service(ports="    - name: http\n      port: 80\n      targetPort: 3000\n")
    assert "service-target-port-mismatch" not in rules_of({"d.yaml": DEPLOY, "s.yaml": text})


def test_ingress_default_backend(audit_of):
    ingress = """apiVersion: networking.k8s.io/v1
kind: Ingress
metadata: {name: web, namespace: app}
spec:
  defaultBackend: {service: {name: missing, port: {number: 80}}}
"""
    result = audit_of({"s.yaml": _service(), "i.yaml": ingress})
    assert "ingress-service-missing" in {f.rule for f in result.findings}


def test_ingress_port_number_resolves(audit_of):
    ingress = """apiVersion: networking.k8s.io/v1
kind: Ingress
metadata: {name: web, namespace: app}
spec:
  rules:
    - http:
        paths:
          - path: /api
            pathType: Prefix
            backend: {service: {name: web, port: {number: 80}}}
"""
    result = audit_of({"s.yaml": _service(), "i.yaml": ingress})
    assert "ingress-service-port-mismatch" not in {f.rule for f in result.findings}


def test_network_policy_silences_info(audit_of):
    policy = """apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: {name: deny, namespace: app}
spec: {podSelector: {}, policyTypes: [Ingress]}
"""
    result = audit_of({"d.yaml": DEPLOY, "s.yaml": _service(), "n.yaml": policy})
    assert "no-network-policy" not in {f.rule for f in result.findings}


def test_network_report_lists_zero_workloads(audit_of):
    from k8s_guard.report import render_network
    text = render_network(audit_of({"d.yaml": DEPLOY, "s.yaml": _service(selector="app: api")}))
    assert "워크로드 0개" in text and "없음" in text


def test_duplicate_service_ports(rules_of):
    ports = ("    - {name: http, port: 80, targetPort: http}\n"
             "    - {name: https, port: 80, targetPort: http}\n")
    assert "service-port-duplicate" in rules_of({"s.yaml": _service(ports=ports)})


def test_externalname_is_not_exposed(rules_of):
    text = """apiVersion: v1
kind: Service
metadata: {name: db, namespace: app}
spec: {type: ExternalName, externalName: db.example.com}
"""
    assert "service-exposed" not in rules_of({"s.yaml": text})
