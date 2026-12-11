"""적용 순서·변경 비교·점수."""

from __future__ import annotations

from conftest import deployment

CRD = """apiVersion: apiextensions.k8s.io/v1
kind: CustomResourceDefinition
metadata: {name: widgets.example.com}
spec:
  group: example.com
  scope: Namespaced
  names: {plural: widgets, singular: widget, kind: Widget}
  versions: [{name: v1, served: true, storage: true, schema: {openAPIV3Schema: {type: object}}}]
"""

CR = """apiVersion: example.com/v1
kind: Widget
metadata: {name: w, namespace: app}
"""


def test_crd_first_is_quiet(rules_of):
    assert "crd-after-cr" not in rules_of({"a.yaml": CRD, "b.yaml": CR})


def test_crd_after_cr_is_warned(audit_of):
    result = audit_of({"a.yaml": CR, "b.yaml": CRD})
    finding = [f for f in result.findings if f.rule == "crd-after-cr"]
    assert finding and finding[0].severity == "warn"


def test_namespace_first_is_quiet(rules_of):
    assert "namespace-order" not in rules_of({
        "a-ns.yaml": "apiVersion: v1\nkind: Namespace\nmetadata: {name: app}\n",
        "b-app.yaml": deployment("        - {name: web, image: 'nginx:1.25.3'}\n")})


def test_order_report_grouped(audit_of, before_audit):
    from k8s_guard.report import render_order
    text = render_order(before_audit)
    assert "CustomResourceDefinition" in text and "순서 때문에" in text


def test_compare_reports_prune_semantics(compare_of):
    before = {"c.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: a, namespace: app}\n"}
    after = {"c.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: b, namespace: app}\n"}
    result = compare_of(before, after)
    findings = [f for f in result.findings if f.rule == "removed-object"]
    assert findings and "--prune" in findings[0].detail or "apply" in findings[0].detail


def test_compare_identity_is_empty(compare_of):
    files = {"d.yaml": deployment("        - {name: web, image: 'nginx:1.25.3'}\n")}
    result = compare_of(files, files)
    assert result.findings == []


def test_compare_stats(compare_of):
    before = {"a.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: a, namespace: app}\n"}
    after = {"a.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: a, namespace: app}\n",
             "b.yaml": "apiVersion: v1\nkind: Secret\nmetadata: {name: b, namespace: app}\n"}
    result = compare_of(before, after)
    assert result.stats["added"] == 1 and result.stats["removed"] == 0
    assert result.stats["after_documents"] == 2


def test_compare_pvc_shrink_is_block(compare_of):
    first = {"p.yaml": """apiVersion: v1
kind: PersistentVolumeClaim
metadata: {name: data, namespace: app}
spec: {accessModes: [ReadWriteOnce], storageClassName: standard, resources: {requests: {storage: 10Gi}}}
"""}
    second = {"p.yaml": first["p.yaml"].replace("10Gi", "5Gi")}
    result = compare_of(first, second)
    finding = [f for f in result.findings if f.rule == "pvc-shrink"]
    assert finding and finding[0].severity == "block"


def test_score_and_verdicts(before_audit, after_audit):
    assert before_audit.verdict == "보류"
    assert after_audit.verdict == "통과" and after_audit.score == 100
    assert 0 <= before_audit.score < 50
    assert before_audit.stats["unique_rules"]["block"] >= 5


def test_score_counts_unique_rules_not_findings(make_bundle):
    from k8s_guard.audit import audit
    one = audit(make_bundle({"x.yaml": deployment("        - {name: web, image: 'nginx:latest'}\n")}))
    two = audit(make_bundle({"a.yaml": deployment("        - {name: a, image: 'nginx:latest'}\n", name="a"),
                             "b.yaml": deployment("        - {name: b, image: 'nginx:latest'}\n", name="b")}))
    assert one.score == two.score
    assert one.stats["unique_rules"] == two.stats["unique_rules"]


def test_empty_bundle_after_broken_file(make_bundle):
    from k8s_guard.audit import audit
    result = audit(make_bundle({"bad.yaml": "kind: ConfigMap\n  bad: [\n"}))
    assert result.verdict == "보류"
    assert "yaml-parse-error" in {f.rule for f in result.findings}
