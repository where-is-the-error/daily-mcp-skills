"""규칙 89종이 실제로 걸리는지 — 규칙마다 가장 작은 매니페스트 하나.

이 파일이 '문서에만 있는 규칙'을 막는다. compare 전용 규칙은 before/after 두 묶음으로 잰다.
"""

from __future__ import annotations

import pytest

from conftest import deployment

BASE = """        - name: web
          image: nginx:1.25
          ports:
            - name: http
              containerPort: 8080
          resources:
            requests: {cpu: 100m, memory: 128Mi}
            limits: {cpu: 100m, memory: 128Mi}
          readinessProbe:
            httpGet: {path: /ready, port: http}
          livenessProbe:
            httpGet: {path: /live, port: http}
"""

SECURE = """      securityContext:
        runAsNonRoot: true
        runAsUser: 1000
        seccompProfile: {type: RuntimeDefault}
"""

CONTAINER = "        - name: web\n          image: nginx:1.25\n"

SERVICE = """apiVersion: v1
kind: Service
metadata:
  name: web
  namespace: app
spec:
  selector: {app: web}
  ports:
    - name: http
      port: 80
      targetPort: 8080
"""

CASES: dict[str, dict[str, str]] = {
    # 문서
    "yaml-parse-error": {"bad.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: x\n data:\n  a: b\n"},
    "templated-file": {"chart.yaml": "{{- if .Values.on }}\napiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: x\n{{- end }}\n"},
    "duplicate-yaml-key": {"dup.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: x\ndata:\n  a: b\n  a: c\n"},
    "missing-kind": {"x.yaml": "apiVersion: v1\nmetadata:\n  name: x\n"},
    "missing-name": {"x.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata: {}\n"},
    "unknown-kind": {"r.yaml": "apiVersion: argoproj.io/v1alpha1\nkind: Rollout\nmetadata:\n  name: r\n  namespace: app\n"},
    # 스키마
    "api-version-missing": {"x.yaml": "kind: ConfigMap\nmetadata:\n  name: x\n"},
    "api-version-removed": {"x.yaml": "apiVersion: extensions/v1beta1\nkind: Deployment\nmetadata:\n  name: x\n  namespace: app\n"},
    "name-invalid": {"x.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: My_Config\n"},
    "namespace-invalid": {"x.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: x\n  namespace: App_NS\n"},
    "label-invalid": {"x.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: x\n  labels:\n    team: Bad Value!\n"},
    "cluster-scoped-namespace": {"x.yaml": "apiVersion: v1\nkind: Namespace\nmetadata:\n  name: app\n  namespace: app\n"},
    "containers-empty": {"x.yaml": deployment("        []\n")},
    "image-missing": {"x.yaml": deployment("        - name: web\n")},
    "container-name-invalid": {"x.yaml": deployment("        - name: Web_App\n          image: nginx:1.25\n")},
    "duplicate-container-name": {"x.yaml": deployment(CONTAINER + CONTAINER)},
    "selector-empty": {"x.yaml": """apiVersion: apps/v1
kind: Deployment
metadata: {name: web, namespace: app}
spec:
  replicas: 1
  selector: {}
  template:
    metadata: {labels: {app: web}}
    spec:
      containers:
        - {name: web, image: nginx:1.25}
"""},
    "selector-template-mismatch": {"x.yaml": deployment(CONTAINER, selector="app: web", labels="app: api")},
    "replicas-invalid": {"x.yaml": deployment(CONTAINER, replicas=-1)},
    "duplicate-object": {"a.yaml": deployment(CONTAINER, name="web"),
                          "b.yaml": deployment(CONTAINER, name="web")},
    # 워크로드
    "image-latest": {"x.yaml": deployment("        - name: web\n          image: nginx:latest\n")},
    "image-no-digest": {"x.yaml": deployment(CONTAINER)},
    "no-resources": {"x.yaml": deployment(CONTAINER)},
    "no-requests": {"x.yaml": deployment("""        - name: web
          image: nginx:1.25
          resources:
            limits: {cpu: 100m, memory: 128Mi}
""")},
    "requests-gt-limits": {"x.yaml": deployment("""        - name: web
          image: nginx:1.25
          resources:
            requests: {cpu: "2", memory: 128Mi}
            limits: {cpu: 1, memory: 128Mi}
""")},
    "no-readiness-probe": {"x.yaml": deployment(CONTAINER)},
    "no-liveness-probe": {"x.yaml": deployment("""        - name: web
          image: nginx:1.25
          readinessProbe: {httpGet: {path: /ready, port: 8080}}
""")},
    "liveness-equals-readiness": {"x.yaml": deployment("""        - name: web
          image: nginx:1.25
          readinessProbe: {httpGet: {path: /healthz, port: 8080}}
          livenessProbe: {httpGet: {path: /healthz, port: 8080}}
""")},
    "probe-port-missing": {"x.yaml": deployment("""        - name: web
          image: nginx:1.25
          ports: [{name: http, containerPort: 8080}]
          readinessProbe: {httpGet: {path: /ready, port: metrics}}
""")},
    "strategy-zero": {"x.yaml": deployment(BASE, replicas=2, strategy="""    type: RollingUpdate
    rollingUpdate: {maxSurge: 0, maxUnavailable: 0}
""")},
    "strategy-recreate": {"x.yaml": deployment(BASE, replicas=2, strategy="    type: Recreate\n")},
    "max-unavailable-all": {"x.yaml": deployment(BASE, replicas=2, strategy="""    type: RollingUpdate
    rollingUpdate: {maxSurge: 1, maxUnavailable: 2}
""")},
    "single-replica-update": {"x.yaml": deployment(BASE, replicas=1, strategy="""    type: RollingUpdate
    rollingUpdate: {maxSurge: 0, maxUnavailable: 1}
""")},
    "progress-deadline-missing": {"x.yaml": deployment(BASE)},
    # 배선
    "service-selector-empty": {"s.yaml": """apiVersion: v1
kind: Service
metadata: {name: web, namespace: app}
spec:
  ports: [{name: http, port: 80}]
"""},
    "service-selector-matches-nothing": {
        "d.yaml": deployment(CONTAINER, labels="app: web"),
        "s.yaml": SERVICE.replace("app: web", "app: api")},
    "service-target-port-mismatch": {
        "d.yaml": deployment("""        - name: web
          image: nginx:1.25
          ports: [{name: web, containerPort: 8080}]
"""),
        "s.yaml": SERVICE.replace("targetPort: 8080", "targetPort: http")},
    "service-port-duplicate": {"s.yaml": SERVICE + """    - name: metrics
      port: 80
      targetPort: 9090
"""},
    "service-port-name-duplicate": {"s.yaml": SERVICE + """    - name: http
      port: 8081
      targetPort: 8081
"""},
    "service-exposed": {"s.yaml": SERVICE.replace("spec:\n", "spec:\n  type: LoadBalancer\n")},
    "ingress-service-missing": {"i.yaml": """apiVersion: networking.k8s.io/v1
kind: Ingress
metadata: {name: web, namespace: app}
spec:
  rules:
    - http:
        paths:
          - path: /
            pathType: Prefix
            backend: {service: {name: web, port: {number: 80}}}
"""},
    "ingress-service-port-mismatch": {
        "s.yaml": SERVICE,
        "i.yaml": """apiVersion: networking.k8s.io/v1
kind: Ingress
metadata: {name: web, namespace: app}
spec:
  rules:
    - http:
        paths:
          - path: /
            pathType: Prefix
            backend: {service: {name: web, port: {name: metrics}}}
"""},
    "ingress-tls-secret-missing": {
        "s.yaml": SERVICE,
        "i.yaml": """apiVersion: networking.k8s.io/v1
kind: Ingress
metadata: {name: web, namespace: app}
spec:
  tls: [{hosts: [a.example.com], secretName: web-tls}]
  rules:
    - http:
        paths:
          - path: /
            pathType: Prefix
            backend: {service: {name: web, port: {number: 80}}}
"""},
    "no-network-policy": {"d.yaml": deployment(CONTAINER), "s.yaml": SERVICE},
    # 설정·비밀
    "configmap-ref-missing": {"x.yaml": deployment("""        - name: web
          image: nginx:1.25
          env:
            - name: LOG_LEVEL
              valueFrom: {configMapKeyRef: {name: absent, key: LOG_LEVEL}}
""")},
    "configmap-key-missing": {
        "c.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: cfg, namespace: app}\ndata: {OTHER: x}\n",
        "x.yaml": deployment("""        - name: web
          image: nginx:1.25
          env:
            - name: LOG_LEVEL
              valueFrom: {configMapKeyRef: {name: cfg, key: LOG_LEVEL}}
""")},
    "secret-ref-missing": {"x.yaml": deployment("""        - name: web
          image: nginx:1.25
          env:
            - name: DB_PASS
              valueFrom: {secretKeyRef: {name: absent, key: password}}
""")},
    "secret-key-missing": {
        "s.yaml": "apiVersion: v1\nkind: Secret\nmetadata: {name: db, namespace: app}\ndata: {other: eA==}\n",
        "x.yaml": deployment("""        - name: web
          image: nginx:1.25
          env:
            - name: DB_PASS
              valueFrom: {secretKeyRef: {name: db, key: password}}
""")},
    "optional-ref-missing": {"x.yaml": deployment("""        - name: web
          image: nginx:1.25
          env:
            - name: LOG_LEVEL
              valueFrom: {configMapKeyRef: {name: absent, key: LOG_LEVEL, optional: true}}
""")},
    "volume-ref-missing": {"x.yaml": deployment("""        - name: web
          image: nginx:1.25
          volumeMounts: [{name: cfg, mountPath: /etc/cfg}]
      volumes:
        - name: cfg
          configMap: {name: absent}
""")},
    "volume-key-missing": {
        "c.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: cfg, namespace: app}\ndata: {other: x}\n",
        "x.yaml": deployment("""        - name: web
          image: nginx:1.25
          volumeMounts: [{name: cfg, mountPath: /etc/cfg}]
      volumes:
        - name: cfg
          configMap: {name: cfg, items: [{key: app.conf, path: app.conf}]}
""")},
    "literal-secret": {"x.yaml": deployment("""        - name: web
          image: nginx:1.25
          env:
            - {name: DATABASE_PASSWORD, value: hunter2}
""")},
    "env-name-invalid": {"x.yaml": deployment("""        - name: web
          image: nginx:1.25
          env:
            - {name: log-level, value: info}
""")},
    "env-name-duplicate": {"x.yaml": deployment("""        - name: web
          image: nginx:1.25
          env:
            - {name: LOG_LEVEL, value: info}
            - {name: LOG_LEVEL, value: debug}
""")},
    "envfrom-configmap-missing": {"x.yaml": deployment("""        - name: web
          image: nginx:1.25
          envFrom: [{configMapRef: {name: absent}}]
""")},
    "envfrom-secret-missing": {"x.yaml": deployment("""        - name: web
          image: nginx:1.25
          envFrom: [{secretRef: {name: absent}}]
""")},
    # 저장
    "pvc-missing": {"x.yaml": deployment("""        - name: web
          image: nginx:1.25
          volumeMounts: [{name: data, mountPath: /data}]
      volumes:
        - name: data
          persistentVolumeClaim: {claimName: absent}
""")},
    "pvc-size-invalid": {"p.yaml": """apiVersion: v1
kind: PersistentVolumeClaim
metadata: {name: data, namespace: app}
spec:
  accessModes: [ReadWriteOnce]
  storageClassName: standard
  resources: {requests: {storage: lots}}
"""},
    "access-mode-invalid": {"p.yaml": """apiVersion: v1
kind: PersistentVolumeClaim
metadata: {name: data, namespace: app}
spec:
  accessModes: [ReadWriteOnceOnly]
  storageClassName: standard
  resources: {requests: {storage: 1Gi}}
"""},
    "pvc-no-storage-class": {"p.yaml": """apiVersion: v1
kind: PersistentVolumeClaim
metadata: {name: data, namespace: app}
spec:
  accessModes: [ReadWriteOnce]
  resources: {requests: {storage: 1Gi}}
"""},
    "rwo-multi-replica": {
        "p.yaml": """apiVersion: v1
kind: PersistentVolumeClaim
metadata: {name: data, namespace: app}
spec:
  accessModes: [ReadWriteOnce]
  storageClassName: standard
  resources: {requests: {storage: 1Gi}}
""",
        "x.yaml": deployment("""        - name: web
          image: nginx:1.25
          volumeMounts: [{name: data, mountPath: /data}]
      volumes:
        - name: data
          persistentVolumeClaim: {claimName: data}
""", replicas=2)},
    "statefulset-no-service": {"x.yaml": """apiVersion: apps/v1
kind: StatefulSet
metadata: {name: db, namespace: app}
spec:
  replicas: 1
  selector: {matchLabels: {app: db}}
  template:
    metadata: {labels: {app: db}}
    spec:
      containers:
        - {name: db, image: "postgres:16.2"}
"""},
    # 가용성
    "hpa-target-missing": {"h.yaml": """apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata: {name: web, namespace: app}
spec:
  scaleTargetRef: {kind: Deployment, name: web}
  minReplicas: 1
  maxReplicas: 3
"""},
    "hpa-min-gt-max": {"h.yaml": """apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata: {name: web, namespace: app}
spec:
  scaleTargetRef: {kind: Deployment, name: web}
  minReplicas: 3
  maxReplicas: 2
""", "x.yaml": deployment(BASE) if False else deployment(CONTAINER)},
    "hpa-without-requests": {
        "x.yaml": deployment("        - name: web\n          image: nginx:1.25\n"),
        "h.yaml": """apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata: {name: web, namespace: app}
spec:
  scaleTargetRef: {kind: Deployment, name: web}
  minReplicas: 1
  maxReplicas: 3
  metrics:
    - type: Resource
      resource: {name: cpu, target: {type: Utilization, averageUtilization: 70}}
"""},
    "hpa-min-above-replicas": {
        "x.yaml": deployment(BASE),
        "h.yaml": """apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata: {name: web, namespace: app}
spec:
  scaleTargetRef: {kind: Deployment, name: web}
  minReplicas: 3
  maxReplicas: 5
"""},
    "pdb-selector-matches-nothing": {
        "x.yaml": deployment(CONTAINER),
        "p.yaml": """apiVersion: policy/v1
kind: PodDisruptionBudget
metadata: {name: web, namespace: app}
spec:
  minAvailable: 1
  selector: {matchLabels: {app: other}}
"""},
    "pdb-blocks-all": {
        "x.yaml": deployment(CONTAINER),
        "p.yaml": """apiVersion: policy/v1
kind: PodDisruptionBudget
metadata: {name: web, namespace: app}
spec:
  minAvailable: 2
  selector: {matchLabels: {app: web}}
"""},
    "pdb-max-unavailable-zero": {
        "x.yaml": deployment(CONTAINER),
        "p.yaml": """apiVersion: policy/v1
kind: PodDisruptionBudget
metadata: {name: web, namespace: app}
spec:
  maxUnavailable: 0
  selector: {matchLabels: {app: web}}
"""},
    "no-pdb": {"x.yaml": deployment(CONTAINER, replicas=2)},
    # 보안
    "privileged": {"x.yaml": deployment("""        - name: web
          image: nginx:1.25
          securityContext: {privileged: true}
""")},
    "privilege-escalation": {"x.yaml": deployment(CONTAINER)},
    "run-as-root": {"x.yaml": deployment(CONTAINER)},
    "host-network": {"x.yaml": deployment(CONTAINER, extra="      hostNetwork: true\n")},
    "host-pid-ipc": {"x.yaml": deployment(CONTAINER, extra="      hostPID: true\n")},
    "caps-no-drop": {"x.yaml": deployment(CONTAINER, extra=SECURE)},
    "read-only-root-fs": {"x.yaml": deployment(CONTAINER, extra=SECURE)},
    "seccomp-missing": {"x.yaml": deployment(CONTAINER)},
    # 적용 순서
    "crd-after-cr": {"x.yaml": """apiVersion: example.com/v1
kind: Widget
metadata: {name: w, namespace: app}
---
apiVersion: apiextensions.k8s.io/v1
kind: CustomResourceDefinition
metadata: {name: widgets.example.com}
spec:
  group: example.com
  scope: Namespaced
  names: {plural: widgets, singular: widget, kind: Widget}
  versions: [{name: v1, served: true, storage: true, schema: {openAPIV3Schema: {type: object}}}]
"""},
    "namespace-order": {
        "a-app.yaml": deployment(CONTAINER),
        "z-ns.yaml": "apiVersion: v1\nkind: Namespace\nmetadata: {name: app}\n"},
}

COMPARE_CASES: dict[str, tuple[dict[str, str], dict[str, str]]] = {
    "selector-changed": (
        {"d.yaml": deployment(CONTAINER)},
        {"d.yaml": deployment(CONTAINER, selector="app: web", labels="app: web").replace(
            "matchLabels:\n      app: web", "matchLabels:\n      app: web2")}),
    "service-selector-changed": (
        {"s.yaml": SERVICE},
        {"s.yaml": SERVICE.replace("app: web", "app: web2")}),
    "replicas-reduced": (
        {"d.yaml": deployment(CONTAINER, replicas=3)},
        {"d.yaml": deployment(CONTAINER, replicas=1)}),
    "image-changed": (
        {"d.yaml": deployment(CONTAINER)},
        {"d.yaml": deployment(CONTAINER).replace("nginx:1.25", "nginx:1.26")}),
    "container-port-name-changed": (
        {"d.yaml": deployment("        - name: web\n          image: nginx:1.25\n          ports: [{name: http, containerPort: 8080}]\n")},
        {"d.yaml": deployment("        - name: web\n          image: nginx:1.25\n          ports: [{name: web, containerPort: 8080}]\n")}),
    "removed-object": (
        {"c.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: gone, namespace: app}\ndata: {a: b}\n"},
        {"c.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: kept, namespace: app}\ndata: {a: b}\n"}),
    "pvc-shrink": (
        {"p.yaml": "apiVersion: v1\nkind: PersistentVolumeClaim\nmetadata: {name: data, namespace: app}\nspec: {accessModes: [ReadWriteOnce], storageClassName: standard, resources: {requests: {storage: 10Gi}}}\n"},
        {"p.yaml": "apiVersion: v1\nkind: PersistentVolumeClaim\nmetadata: {name: data, namespace: app}\nspec: {accessModes: [ReadWriteOnce], storageClassName: standard, resources: {requests: {storage: 5Gi}}}\n"}),
    "pvc-grow": (
        {"p.yaml": "apiVersion: v1\nkind: PersistentVolumeClaim\nmetadata: {name: data, namespace: app}\nspec: {accessModes: [ReadWriteOnce], storageClassName: standard, resources: {requests: {storage: 5Gi}}}\n"},
        {"p.yaml": "apiVersion: v1\nkind: PersistentVolumeClaim\nmetadata: {name: data, namespace: app}\nspec: {accessModes: [ReadWriteOnce], storageClassName: standard, resources: {requests: {storage: 10Gi}}}\n"}),
    "configmap-key-removed": (
        {"c.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: cfg, namespace: app}\ndata: {A: '1', B: '2'}\n"},
        {"c.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: cfg, namespace: app}\ndata: {A: '1'}\n"}),
}


@pytest.mark.parametrize("rule_id", sorted(CASES))
def test_single_rule_fires(rule_id, rules_of):
    assert rule_id in rules_of(CASES[rule_id]), f"{rule_id} 규칙이 안 걸렸다"


@pytest.mark.parametrize("rule_id", sorted(COMPARE_CASES))
def test_compare_rule_fires(rule_id, compare_of):
    before, after = COMPARE_CASES[rule_id]
    result = compare_of(before, after)
    assert rule_id in {finding.rule for finding in result.findings}


def test_every_catalog_rule_is_measured():
    from k8s_guard.rules import rules
    measured = set(CASES) | set(COMPARE_CASES)
    missing = {rule.id for rule in rules()} - measured
    assert not missing, f"규칙에만 있고 테스트가 없는 것: {sorted(missing)}"


def test_examples_cover_a_third_of_rules(before_audit):
    assert len({finding.rule for finding in before_audit.findings}) >= 30
