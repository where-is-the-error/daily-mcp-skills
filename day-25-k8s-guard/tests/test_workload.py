"""워크로드 — 이미지·리소스·probe·업데이트 계산."""

from __future__ import annotations

from conftest import deployment

BASE = """        - name: web
          image: "nginx:1.25.3@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
          ports: [{name: http, containerPort: 8080}]
          resources:
            requests: {cpu: 100m, memory: 128Mi}
            limits: {cpu: 100m, memory: 128Mi}
          readinessProbe: {httpGet: {path: /ready, port: http}}
          livenessProbe: {httpGet: {path: /live, port: http}}
"""


def test_digest_pinned_image_has_no_image_findings(rules_of):
    rules = rules_of({"x.yaml": deployment(BASE)})
    assert "image-latest" not in rules and "image-no-digest" not in rules


def test_tagged_digest_is_fine(rules_of):
    rules = rules_of({"x.yaml": deployment(BASE.replace("nginx:1.25.3@", "nginx:1.25.3@"))})
    assert "image-latest" not in rules


def test_init_container_needs_no_probe(rules_of, audit_of):
    text = deployment(BASE + """      initContainers:
        - name: migrate
          image: "nginx:1.25.3@sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
          resources:
            requests: {cpu: 50m, memory: 64Mi}
            limits: {cpu: 50m, memory: 64Mi}
""")
    rules = rules_of({"x.yaml": text})
    assert "no-readiness-probe" not in rules and "no-liveness-probe" not in rules


def test_init_container_resources_count(audit_of):
    text = deployment("""        - name: web
          image: "nginx:1.25.3@sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
          resources:
            requests: {cpu: 100m, memory: 128Mi}
            limits: {cpu: 100m, memory: 128Mi}
          readinessProbe: {httpGet: {path: /ready, port: 8080}}
          livenessProbe: {httpGet: {path: /live, port: 8080}}
      initContainers:
        - name: migrate
          image: "nginx:1.25.3@sha256:dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
          resources:
            requests: {cpu: 50m, memory: 64Mi}
            limits: {cpu: 50m, memory: 64Mi}
""")
    assert "no-resources" not in {f.rule for f in audit_of({"x.yaml": text}).findings}


def test_numeric_probe_port_needs_no_declaration(rules_of):
    text = deployment("""        - name: web
          image: "nginx:1.25.3@sha256:eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"
          readinessProbe: {httpGet: {path: /ready, port: 8080}}
""")
    assert "probe-port-missing" not in rules_of({"x.yaml": text})


def test_exec_probe_uses_command(rules_of):
    text = deployment("""        - name: web
          image: "nginx:1.25.3@sha256:ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"
          readinessProbe: {exec: {command: ["cat", "/tmp/ready"]}}
          livenessProbe: {exec: {command: ["cat", "/tmp/ready"]}}
""")
    assert "liveness-equals-readiness" in rules_of({"x.yaml": text})


def test_rolling_update_percent_math(audit_of):
    text = deployment(BASE, replicas=10, strategy="""    type: RollingUpdate
    rollingUpdate: {maxSurge: 30%, maxUnavailable: 20%}
""")
    stats = audit_of({"x.yaml": text}).stats
    assert stats["workloads"] == 1
    # 10개 · 20% → 2개 내려가고 30% → 3개 더 뜬다 (워크로드 보고서가 이 값을 쓴다)
    from k8s_guard.report import render_workloads
    lines = render_workloads(audit_of({"x.yaml": text}))
    assert "↓2 · ↑3" in lines


def test_percent_rounds_like_kubernetes(audit_of):
    text = deployment(BASE, replicas=3, strategy="""    type: RollingUpdate
    rollingUpdate: {maxSurge: 50%, maxUnavailable: 50%}
""")
    from k8s_guard.report import render_workloads
    assert "↓1 · ↑2" in render_workloads(audit_of({"x.yaml": text}))


def test_daemonset_has_no_replica_rules(rules_of):
    text = """apiVersion: apps/v1
kind: DaemonSet
metadata: {name: agent, namespace: app}
spec:
  selector: {matchLabels: {app: agent}}
  template:
    metadata: {labels: {app: agent}}
    spec:
      containers:
        - name: agent
          image: "agent:1.0.0@sha256:1111111111111111111111111111111111111111111111111111111111111111"
          resources:
            requests: {cpu: 10m}
            limits: {cpu: 10m}
          readinessProbe: {httpGet: {path: /ready, port: 8080}}
          livenessProbe: {httpGet: {path: /live, port: 8080}}
"""
    rules = rules_of({"x.yaml": text})
    assert "single-replica-update" not in rules and "max-unavailable-all" not in rules


def test_cronjob_pod_spec_is_read(audit_of):
    text = """apiVersion: batch/v1
kind: CronJob
metadata: {name: nightly, namespace: app}
spec:
  schedule: "0 3 * * *"
  jobTemplate:
    spec:
      template:
        spec:
          containers:
            - name: job
              image: busybox:1.36
"""
    result = audit_of({"x.yaml": text})
    assert result.stats["workloads"] == 1
    assert "no-resources" in {f.rule for f in result.findings}


def test_statefulset_rolling_update(audit_of):
    text = """apiVersion: apps/v1
kind: StatefulSet
metadata: {name: db, namespace: app}
spec:
  serviceName: db
  replicas: 3
  updateStrategy:
    type: RollingUpdate
    rollingUpdate: {partition: 0}
  selector: {matchLabels: {app: db}}
  template:
    metadata: {labels: {app: db}}
    spec:
      containers:
        - name: db
          image: "postgres:16.2"
"""
    assert "single-replica-update" not in {f.rule for f in audit_of({"x.yaml": text}).findings}


def test_probe_port_name_from_other_container_is_not_used(rules_of):
    text = deployment("""        - name: web
          image: "nginx:1.25.3@sha256:2222222222222222222222222222222222222222222222222222222222222222"
          ports: [{name: http, containerPort: 8080}]
          readinessProbe: {httpGet: {path: /ready, port: metrics}}
        - name: sidecar
          image: "envoy:1.30.0"
          ports: [{name: metrics, containerPort: 9090}]
""")
    assert "probe-port-missing" in rules_of({"x.yaml": text})
