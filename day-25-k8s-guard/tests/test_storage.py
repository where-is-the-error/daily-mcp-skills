"""저장 — PVC 크기·모드·RWO 공유·StatefulSet."""

from __future__ import annotations

from conftest import deployment

PVC = """apiVersion: v1
kind: PersistentVolumeClaim
metadata: {name: data, namespace: app}
spec:
  accessModes: [ReadWriteOnce]
  storageClassName: standard
  resources: {requests: {storage: 5Gi}}
"""


def _mounting(replicas: int = 1, namespace: str = "app") -> str:
    text = deployment("""        - name: web
          image: "nginx:1.25.3@sha256:7777777777777777777777777777777777777777777777777777777777777777"
          volumeMounts: [{name: data, mountPath: /data}]
""", replicas=replicas)
    text = text.replace("      volumes:", "") if "      volumes:" in text else text
    return text.rstrip() + """
      volumes:
        - name: data
          persistentVolumeClaim: {claimName: data}
"""


def test_pvc_with_volume_name_needs_no_class(rules_of):
    pvc = PVC.replace("storageClassName: standard", "volumeName: pv-1")
    assert "pvc-no-storage-class" not in rules_of({"p.yaml": pvc})


def test_pvc_in_other_namespace_is_missing(rules_of):
    pvc = PVC.replace("namespace: app", "namespace: other")
    text = _mounting()
    rules = rules_of({"p.yaml": pvc, "x.yaml": text})
    assert "pvc-missing" in rules


def test_statefulset_claim_template_is_not_a_missing_pvc(rules_of):
    text = """apiVersion: apps/v1
kind: StatefulSet
metadata: {name: db, namespace: app}
spec:
  serviceName: db
  replicas: 1
  selector: {matchLabels: {app: db}}
  template:
    metadata: {labels: {app: db}}
    spec:
      containers:
        - name: db
          image: "postgres:16.2"
          volumeMounts: [{name: data, mountPath: /var/lib/postgresql/data}]
      volumes: []
  volumeClaimTemplates:
    - metadata: {name: data}
      spec:
        accessModes: [ReadWriteOnce]
        resources: {requests: {storage: 10Gi}}
"""
    rules = rules_of({"x.yaml": text})
    assert "pvc-missing" not in rules and "statefulset-no-service" not in rules


def test_storage_report_lists_mount(audit_of):
    from k8s_guard.report import render_storage
    text = render_storage(audit_of({"p.yaml": PVC, "x.yaml": _mounting()}))
    assert "5Gi" in text and "ReadWriteOnce" in text and "replicas 1" in text


def test_pvc_size_units(audit_of):
    pvc = PVC.replace("5Gi", "1Ti")
    result = audit_of({"p.yaml": pvc})
    assert "pvc-size-invalid" not in {f.rule for f in result.findings}


def test_valid_access_modes(rules_of):
    pvc = PVC.replace("[ReadWriteOnce]", "[ReadWriteMany]")
    assert "access-mode-invalid" not in rules_of({"p.yaml": pvc})


def test_empty_dir_has_no_storage_findings(audit_of):
    text = deployment("""        - name: web
          image: "nginx:1.25.3@sha256:8888888888888888888888888888888888888888888888888888888888888888"
          volumeMounts: [{name: cache, mountPath: /cache}]
      volumes:
        - name: cache
          emptyDir: {}
""")
    rules = {f.rule for f in audit_of({"x.yaml": text}).findings}
    assert not rules & {"pvc-missing", "pvc-size-invalid", "rwo-multi-replica"}
