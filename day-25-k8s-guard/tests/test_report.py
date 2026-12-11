"""보고 — 사람이 읽는 출력과 한계 문구."""

from __future__ import annotations

from k8s_guard import report, rules as rulebook


def test_summary_has_score_verdict_and_limits(before_audit):
    text = report.render_summary(before_audit)
    assert "점수" in text and "판정 보류" in text
    assert "모르는 것" in text and "클러스터에 접속하지 않고" in text
    assert "먼저 볼 것" in text
    assert "파일 11개 · 문서 13개" in text


def test_summary_after_is_clean(after_audit):
    text = report.render_summary(after_audit)
    assert "100/100" in text and "판정 통과" in text
    assert "걸린 것이 없습니다" in text


def test_summary_limit(after_audit, before_audit):
    text = report.render_summary(before_audit, limit=3)
    assert "외 37건" in text or "외 " in text


def test_findings_empty_and_filtered(before_audit):
    assert report.render_findings(before_audit, []) == "조건에 맞는 발견이 없습니다."
    blocks = before_audit.filtered(severity="block")
    text = report.render_findings(before_audit, blocks, limit=2)
    assert "■" in text and "합계 막음" in text and "외 " in text


def test_resources_table(before_audit):
    text = report.render_resources(before_audit)
    assert "Deployment" in text and "web" in text
    assert "종류" in text


def test_resource_inspect(before_audit):
    text = report.render_resource(before_audit, "Deployment/mochi/web")
    assert "mochi-prod-2024" not in text  # 값은 보고서에 나오지 않는다
    assert "configmap-key-missing" in text
    assert "맞는 리소스가 없습니다" in report.render_resource(before_audit, "nope")


def test_resource_inspect_without_findings(after_audit):
    text = report.render_resource(after_audit, "Deployment/mochi/web")
    assert "걸린 것 없음" in text


def test_workload_report(after_audit):
    text = report.render_workloads(after_audit)
    assert "RollingUpdate" in text and "↓0 · ↑1" in text


def test_workload_report_empty(make_bundle):
    from k8s_guard.audit import audit
    text = report.render_workloads(audit(make_bundle({"c.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: c}\n"})))
    assert text == "워크로드가 없습니다."


def test_placement_report(before_audit):
    text = report.render_placement(before_audit)
    assert "QoS" in text and "probe:" in text


def test_network_report(before_audit):
    text = report.render_network(before_audit)
    assert "type LoadBalancer" in text and "워크로드 0개" in text
    assert "Ingress" in text


def test_config_and_storage_reports(before_audit):
    assert "mochi-config/log_level" in report.render_config(before_audit)
    assert "5Gi" in report.render_storage(before_audit)


def test_availability_and_security_reports(before_audit):
    availability = report.render_availability(before_audit)
    assert "min 3 · max 2" in availability and "minAvailable 2" in availability
    security = report.render_security(before_audit)
    assert "privileged True" in security


def test_order_report(after_audit):
    text = report.render_order(after_audit)
    lines = [line for line in text.splitlines() if line[:2].strip().isdigit()]
    assert lines[0].endswith("widgets.example.com")  # CRD 먼저
    assert "Namespace" in lines[1]  # 그다음 Namespace
    assert "순서 때문에" not in text


def test_compare_report(after_bundle, before_bundle):
    from k8s_guard.audit import compare
    text = report.render_compare(compare(before_bundle, after_bundle))
    assert "selector 가 바뀜" in text and "전 13개 문서" in text


def test_compare_report_empty(after_bundle):
    from k8s_guard.audit import compare
    text = report.render_compare(compare(after_bundle, after_bundle))
    assert "바뀐 위험 없음" in text


def test_rules_listing_and_explain():
    text = report.render_rules()
    assert f"규칙 {rulebook.count()}종" in text
    assert "state-new" not in text
    assert "[배선]" in text
    assert "배선" in report.render_rules("배선")
    assert "없습니다" in report.render_rules("없는영역")
    assert "왜:" in report.render_rule("service-selector-matches-nothing")
    assert "없습니다" in report.render_rule("nope")


def test_overview(before_audit):
    text = report.render_overview(before_audit)
    assert "읽기 전용" in text and "안 하는 일" in text
    assert "모르는 것" in text


def test_report_never_prints_secret_values(before_audit):
    text = "\n".join([
        report.render_summary(before_audit),
        report.render_config(before_audit),
        report.render_security(before_audit),
        report.render_resources(before_audit),
    ])
    assert "mochi-prod-2024" not in text
