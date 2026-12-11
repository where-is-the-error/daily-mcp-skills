"""가용성 — HPA·PDB."""

from __future__ import annotations

from conftest import deployment

DEPLOY = deployment("""        - name: web
          image: "nginx:1.25.3@sha256:9999999999999999999999999999999999999999999999999999999999999999"
          resources:
            requests: {cpu: 100m, memory: 128Mi}
            limits: {cpu: 100m, memory: 128Mi}
""", replicas=3)


def hpa(minimum=3, maximum=6, name="web", cpu=True):
    metrics = ""
    if cpu:
        metrics = """  metrics:
    - type: Resource
      resource: {name: cpu, target: {type: Utilization, averageUtilization: 70}}
"""
    return f"""apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata: {{name: web, namespace: app}}
spec:
  scaleTargetRef: {{kind: Deployment, name: {name}}}
  minReplicas: {minimum}
  maxReplicas: {maximum}
{metrics}"""


def pdb(minimum=None, maximum=None, selector="app: web"):
    spec = ""
    if minimum is not None:
        spec += f"  minAvailable: {minimum}\n"
    if maximum is not None:
        spec += f"  maxUnavailable: {maximum}\n"
    return f"""apiVersion: policy/v1
kind: PodDisruptionBudget
metadata: {{name: web, namespace: app}}
spec:
{spec}  selector: {{matchLabels: {{{selector}}}}}
"""


def test_healthy_hpa_has_no_findings(rules_of):
    rules = rules_of({"d.yaml": DEPLOY, "h.yaml": hpa()})
    assert not rules & {"hpa-target-missing", "hpa-min-gt-max", "hpa-without-requests",
                        "hpa-min-above-replicas"}


def test_hpa_by_percent_min_available_blocks(rules_of):
    assert "pdb-blocks-all" in rules_of({"d.yaml": DEPLOY, "p.yaml": pdb(minimum="100%")})


def test_pdb_percent_below_100_is_fine(rules_of):
    assert "pdb-blocks-all" not in rules_of({"d.yaml": DEPLOY, "p.yaml": pdb(minimum="50%")})


def test_pdb_max_unavailable_one_is_fine(rules_of):
    rules = rules_of({"d.yaml": DEPLOY, "p.yaml": pdb(maximum=1)})
    assert "pdb-max-unavailable-zero" not in rules and "pdb-blocks-all" not in rules


def test_hpa_on_memory_does_not_need_cpu_requests(rules_of):
    metrics = """  metrics:
    - type: Resource
      resource: {name: memory, target: {type: Utilization, averageUtilization: 70}}
"""
    text = hpa().replace("""  metrics:
    - type: Resource
      resource: {name: cpu, target: {type: Utilization, averageUtilization: 70}}
""", metrics)
    assert "hpa-without-requests" not in rules_of({"d.yaml": DEPLOY, "h.yaml": text})


def test_hpa_target_statefulset(audit_of):
    sts = """apiVersion: apps/v1
kind: StatefulSet
metadata: {name: db, namespace: app}
spec:
  serviceName: db
  replicas: 2
  selector: {matchLabels: {app: db}}
  template:
    metadata: {labels: {app: db}}
    spec:
      containers:
        - name: db
          image: "postgres:16.2"
          resources:
            requests: {cpu: 100m, memory: 128Mi}
"""
    text = """apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata: {name: db, namespace: app}
spec:
  scaleTargetRef: {kind: StatefulSet, name: db}
  minReplicas: 2
  maxReplicas: 4
  metrics:
    - type: Resource
      resource: {name: cpu, target: {type: Utilization, averageUtilization: 70}}
"""
    assert "hpa-target-missing" not in {f.rule for f in audit_of({"x.yaml": sts, "h.yaml": text}).findings}


def test_no_pdb_requires_multi_replica(rules_of):
    single = deployment("        - {name: web, image: 'nginx:1.25.3'}\n", replicas=1)
    assert "no-pdb" not in rules_of({"d.yaml": single})
    assert "no-pdb" in rules_of({"d.yaml": DEPLOY})


def test_availability_report_lists_hpa_and_pdb(audit_of):
    from k8s_guard.report import render_availability
    text = render_availability(audit_of({"d.yaml": DEPLOY, "h.yaml": hpa(), "p.yaml": pdb(minimum=2)}))
    assert "min 3 · max 6" in text and "minAvailable 2" in text
