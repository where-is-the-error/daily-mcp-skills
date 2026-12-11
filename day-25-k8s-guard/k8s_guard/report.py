"""사람이 읽는 보고 — 점수·판정·배선 표, 그리고 늘 한계."""

from __future__ import annotations

from collections import Counter

from . import rules as rulebook
from .audit import CompareResult, _qos, _matched_workloads, _container_ports, _selector_labels
from .model import AuditResult, Bundle, Doc, Finding, SEVERITY_MARK, int_or_percent

LIMITS = (
    "모르는 것: 클러스터에 이미 있는 것(Namespace·CRD·StorageClass·기본값·애드미션 웹훅), "
    "실제 스케줄·이미지 실행·헬스, Helm/Kustomize 렌더 결과, 오퍼레이터가 만드는 객체, "
    "서비스 메시·CNI 정책의 실제 적용. 이 도구는 클러스터에 접속하지 않고 파일만 읽으며, "
    "아무것도 고치거나 적용하지 않는다. '묶음에 없다'는 '클러스터에 없다'가 아니다."
)

_IMPACT = {
    "적용이 거부됨": {"api-version-missing", "api-version-removed", "name-invalid",
                "namespace-invalid", "label-invalid", "containers-empty", "image-missing",
                "container-name-invalid", "selector-empty", "selector-template-mismatch",
                "replicas-invalid", "duplicate-object", "requests-gt-limits", "strategy-zero",
                "service-port-duplicate", "env-name-invalid", "pvc-size-invalid",
                "access-mode-invalid", "hpa-min-gt-max", "selector-changed", "pvc-shrink",
                "duplicate-yaml-key", "missing-kind", "missing-name", "yaml-parse-error"},
    "파드가 뜨지 않음": {"configmap-ref-missing", "configmap-key-missing", "secret-ref-missing",
                   "secret-key-missing", "volume-ref-missing", "volume-key-missing",
                   "pvc-missing", "envfrom-configmap-missing", "envfrom-secret-missing",
                   "probe-port-missing", "image-latest", "no-resources"},
    "트래픽이 끊김": {"service-selector-empty", "service-selector-matches-nothing",
                "service-target-port-mismatch", "ingress-service-missing",
                "ingress-service-port-mismatch", "ingress-tls-secret-missing",
                "service-selector-changed", "service-exposed"},
    "업데이트·드레인이 막힘": {"strategy-recreate", "max-unavailable-all", "single-replica-update",
                     "pdb-blocks-all", "pdb-max-unavailable-zero", "pdb-selector-matches-nothing",
                     "hpa-target-missing", "hpa-without-requests", "replicas-reduced"},
    "설정·보안 노출": {"privileged", "privilege-escalation", "run-as-root", "host-network",
                "host-pid-ipc", "literal-secret", "caps-no-drop", "read-only-root-fs",
                "seccomp-missing", "no-network-policy"},
    "확인·참고": {"templated-file", "unknown-kind", "cluster-scoped-namespace", "env-name-duplicate",
              "duplicate-container-name", "no-readiness-probe", "no-liveness-probe",
              "image-no-digest", "no-requests", "progress-deadline-missing",
              "liveness-equals-readiness", "optional-ref-missing", "pvc-no-storage-class",
              "rwo-multi-replica", "statefulset-no-service", "hpa-min-above-replicas",
              "no-pdb", "crd-after-cr", "namespace-order", "removed-object", "image-changed",
              "pvc-grow", "container-port-name-changed", "configmap-key-removed",
              "service-port-name-duplicate"},
}


def _rule_title(rule_id: str) -> str:
    found = rulebook.rule(rule_id)
    return found.title if found else rule_id


def _group_impacts(result: AuditResult) -> dict[str, int]:
    out: dict[str, int] = {}
    for label, rules in _IMPACT.items():
        count = sum(1 for finding in result.findings if finding.rule in rules)
        if count:
            out[label] = count
    return out


def finding_line(finding: Finding) -> str:
    return f"{SEVERITY_MARK.get(finding.severity, '?')} {finding.target} — {finding.detail}"


def render_summary(result: AuditResult, limit: int = 10) -> str:
    bundle = result.bundle
    counts = result.counts()
    summary = bundle.summary()
    lines = [f"■ {bundle.root}"]
    lines.append(f"파일 {summary['files']}개 · 문서 {summary['documents']}개 · "
                 f"워크로드 {result.stats.get('workloads', 0)}개 · "
                 f"Service {result.stats.get('services', 0)}개")
    kinds = summary["kinds"]
    lines.append("종류: " + " · ".join(f"{kind} {count}" for kind, count in list(kinds.items())[:10]))
    lines.append(f"점수 {result.score}/100 · 판정 {result.verdict} "
                 f"(막음 {counts.get('block', 0)} · 주의 {counts.get('warn', 0)} · "
                 f"참고 {counts.get('info', 0)})")
    for label, count in _group_impacts(result).items():
        lines.append(f"  · {label}: {count}건")
    if result.findings:
        lines.append("")
        lines.append("많이 걸린 규칙")
        for rule_id, count in list(result.rules_hit().items())[:8]:
            lines.append(f"  {SEVERITY_MARK.get(rulebook.severity(rule_id), '?')} "
                         f"{rule_id} ×{count:,} — {_rule_title(rule_id)}")
        lines.append("")
        lines.append("먼저 볼 것")
        for finding in result.ordered()[:limit]:
            lines.append("  " + finding_line(finding))
        if len(result.findings) > limit:
            lines.append(f"  … 외 {len(result.findings) - limit:,}건 (find_problems)")
    elif not summary["templated"] and not summary["errors"]:
        lines.append("")
        lines.append("걸린 것이 없습니다 — 이대로 적용해도 됩니다.")
    lines.append("")
    lines.append(LIMITS)
    return "\n".join(lines)


def render_findings(result: AuditResult, items: list[Finding], limit: int = 50) -> str:
    if not items:
        return "조건에 맞는 발견이 없습니다."
    lines = [finding_line(finding) for finding in items[:limit]]
    if len(items) > limit:
        lines.append(f"… 외 {len(items) - limit:,}건")
    counts = Counter(finding.severity for finding in items)
    lines.append(f"합계 막음 {counts.get('block', 0):,} · 주의 {counts.get('warn', 0):,} · "
                 f"참고 {counts.get('info', 0):,}")
    lines.append("")
    lines.append(LIMITS)
    return "\n".join(lines)


def render_resources(result: AuditResult) -> str:
    bundle = result.bundle
    lines = ["종류            namespace     이름                     replicas"]
    order = sorted(bundle.docs, key=lambda d: (d.kind or "", d.namespace or "", d.name))
    for doc in order:
        if doc.error:
            lines.append(f"{'?':<15} {doc.rel:<13} (읽지 못함)")
            continue
        replicas = doc.replicas()
        lines.append(f"{doc.kind or '?':<15} {(doc.namespace or '-'):<13} "
                     f"{(doc.name or '?'):<24} {'' if replicas is None else replicas}")
    counts = Counter(doc.kind or "?" for doc in bundle.docs)
    lines.append("")
    lines.append(" · ".join(f"{kind} {count}" for kind, count in counts.most_common()))
    return "\n".join(lines)


def render_resource(result: AuditResult, query: str) -> str:
    matches = [doc for doc in result.bundle.docs if query.lower() in doc.target.lower()]
    if not matches:
        return f"'{query}' 와 맞는 리소스가 없습니다."
    lines: list[str] = []
    for doc in matches[:5]:
        lines.append(f"■ {doc.target}  ({doc.api_version})  — {doc.rel}#{doc.order}")
        if doc.is_workload:
            replicas = doc.replicas()
            lines.append(f"  replicas {replicas if replicas is not None else '-'} · QoS {_qos(doc)}")
            for container in doc.containers():
                lines.append(f"  · {container.get('name')}: {container.get('image')}")
        findings = [f for f in result.findings if f.target == doc.target]
        if findings:
            lines.append("  걸린 것:")
            for finding in sorted(findings, key=lambda f: f.severity):
                lines.append(f"    {SEVERITY_MARK.get(finding.severity, '?')} {finding.rule} — "
                             f"{finding.detail}")
        else:
            lines.append("  걸린 것 없음")
        lines.append("")
    return "\n".join(lines).rstrip()


def render_workloads(result: AuditResult) -> str:
    workloads = result.bundle.workloads()
    if not workloads:
        return "워크로드가 없습니다."
    lines = ["워크로드           replicas  전략            교체 중 최대     QoS         이미지"]
    for doc in workloads:
        replicas = doc.replicas()
        strategy = "-"
        detail = "-"
        if doc.kind in ("Deployment", "StatefulSet"):
            raw = doc.spec().get("strategy") if doc.kind == "Deployment" else doc.spec().get("updateStrategy")
            raw = raw or {}
            kind = raw.get("type") or "RollingUpdate"
            strategy = kind
            if kind == "RollingUpdate" and replicas is not None:
                rolling = raw.get("rollingUpdate") or {}
                surge = int_or_percent(rolling.get("maxSurge", "25%"), replicas, round_up=True) or 0
                down = int_or_percent(rolling.get("maxUnavailable", "25%"), replicas) or 0
                detail = f"↓{down} · ↑{surge}"
            elif kind == "Recreate":
                detail = f"↓{replicas}"
        image = doc.containers()[0].get("image") if doc.containers() else "-"
        lines.append(f"{doc.target:<18} {str(replicas if replicas is not None else '-'):>8}  "
                     f"{strategy:<15} {detail:<16} {_qos(doc):<11} {image}")
    lines.append("")
    lines.append("↓ = 한 번에 내려가는 파드 수 · ↑ = 임시로 더 뜨는 파드 수 (정수/퍼센트 계산)")
    return "\n".join(lines)


def render_placement(result: AuditResult) -> str:
    lines: list[str] = []
    for doc in result.bundle.workloads():
        lines.append(f"■ {doc.target} — QoS {_qos(doc)}")
        for container in doc.all_containers():
            resources = container.get("resources") or {}
            requests = resources.get("requests") or {}
            limits = resources.get("limits") or {}
            probes = [name for name in ("readinessProbe", "livenessProbe", "startupProbe")
                      if container.get(name)]
            lines.append(f"  · {container.get('name')}: "
                         f"requests {requests or '없음'} · limits {limits or '없음'}")
            lines.append(f"    probe: {', '.join(probes) if probes else '없음'}")
        lines.append("")
    return "\n".join(lines).rstrip()


def render_network(result: AuditResult) -> str:
    bundle = result.bundle
    lines: list[str] = []
    for service in bundle.of_kind("Service"):
        selector = service.spec().get("selector") or {}
        matched = _matched_workloads(bundle, service)
        ports = []
        for port in service.spec().get("ports") or []:
            if isinstance(port, dict):
                ports.append(f"{port.get('port')}→{port.get('targetPort', port.get('port'))}")
        lines.append(f"■ {service.target}  type {service.spec().get('type') or 'ClusterIP'}")
        lines.append(f"  selector {selector or '없음'} → 워크로드 {len(matched)}개 "
                     f"({', '.join(doc.target for doc in matched) or '없음'})")
        lines.append(f"  포트 {', '.join(ports) or '없음'}")
    for ingress in bundle.of_kind("Ingress"):
        lines.append(f"■ {ingress.target}")
        for rule in ingress.spec().get("rules") or []:
            host = (rule or {}).get("host") or "*"
            for path in (((rule or {}).get("http") or {}).get("paths") or []):
                backend = ((path or {}).get("backend") or {})
                service = (backend.get("service") or {})
                lines.append(f"  {host}{path.get('path') or '/'} → "
                             f"{service.get('name') or backend.get('serviceName')} "
                             f"{((service.get('port') or {}).get('name') or (service.get('port') or {}).get('number'))}")
    if not bundle.of_kind("NetworkPolicy"):
        lines.append("")
        lines.append("NetworkPolicy 없음 — 파드 사이 통신이 기본 허용")
    return "\n".join(lines) or "Service·Ingress 가 없습니다."


def render_config(result: AuditResult) -> str:
    bundle = result.bundle
    lines = ["참조                        종류      대상                 상태"]
    for doc in bundle.workloads():
        namespace = doc.namespace
        for container in doc.all_containers():
            name = container.get("name")
            for env in container.get("env") or []:
                value_from = (env or {}).get("valueFrom") or {}
                for key, kind in (("configMapKeyRef", "ConfigMap"), ("secretKeyRef", "Secret")):
                    ref = value_from.get(key)
                    if not isinstance(ref, dict):
                        continue
                    target = f"{ref.get('name')}/{ref.get('key')}"
                    dest = bundle.get(kind, str(ref.get("name")), namespace)
                    state = "없음" if dest is None else (
                        "있음" if str(ref.get("key")) in _keys(dest) else "키 없음")
                    if ref.get("optional"):
                        state += " (optional)"
                    lines.append(f"{doc.target}·{name}  {kind:<9} {target:<20} {state}")
            for source in container.get("envFrom") or []:
                for key, kind in (("configMapRef", "ConfigMap"), ("secretRef", "Secret")):
                    ref = (source or {}).get(key)
                    if not isinstance(ref, dict):
                        continue
                    dest = bundle.get(kind, str(ref.get("name")), namespace)
                    lines.append(f"{doc.target}·{name}  {kind:<9} {ref.get('name'):<20} "
                                 f"{'있음' if dest else '없음'}")
        for volume in doc.pod_spec().get("volumes") or []:
            for key, kind in (("configMap", "ConfigMap"), ("secret", "Secret"),
                              ("persistentVolumeClaim", "PersistentVolumeClaim")):
                ref = (volume or {}).get(key)
                if not isinstance(ref, dict):
                    continue
                name = ref.get("name") or ref.get("secretName") or ref.get("claimName")
                dest = bundle.get(kind, str(name), namespace)
                lines.append(f"{doc.target} 볼륨 {volume.get('name')}  {kind:<9} {name:<20} "
                             f"{'있음' if dest else '없음'}")
    return "\n".join(lines) if len(lines) > 1 else "ConfigMap·Secret 참조가 없습니다."


def _keys(doc: Doc) -> set[str]:
    keys = set(doc.body.get("data") or {})
    keys |= set(doc.body.get("stringData") or {})
    keys |= set(doc.body.get("binaryData") or {})
    return keys


def render_storage(result: AuditResult) -> str:
    bundle = result.bundle
    lines: list[str] = []
    for pvc in bundle.of_kind("PersistentVolumeClaim"):
        storage = (((pvc.spec().get("resources") or {}).get("requests")) or {}).get("storage")
        lines.append(f"■ {pvc.target}  {storage} · {', '.join(pvc.spec().get('accessModes') or [])} · "
                     f"class {pvc.spec().get('storageClassName') or '(기본)'}")
        for workload in bundle.workloads():
            for volume in workload.pod_spec().get("volumes") or []:
                ref = (volume or {}).get("persistentVolumeClaim") or {}
                if ref.get("claimName") == pvc.name:
                    lines.append(f"  ← {workload.target} replicas {workload.replicas()}")
    for sts in bundle.of_kind("StatefulSet"):
        templates = sts.spec().get("volumeClaimTemplates") or []
        if templates:
            lines.append(f"■ {sts.target} volumeClaimTemplates {len(templates)}개 · "
                         f"serviceName {sts.spec().get('serviceName') or '없음'}")
    return "\n".join(lines) or "PVC·StatefulSet 볼륨이 없습니다."


def render_availability(result: AuditResult) -> str:
    bundle = result.bundle
    lines: list[str] = []
    for doc in bundle.workloads():
        replicas = doc.replicas()
        if replicas is None:
            continue
        lines.append(f"{doc.target:<26} replicas {replicas}")
    for hpa in bundle.of_kind("HorizontalPodAutoscaler"):
        ref = hpa.spec().get("scaleTargetRef") or {}
        lines.append(f"■ {hpa.target}  {ref.get('kind')}/{ref.get('name')} "
                     f"min {hpa.spec().get('minReplicas', 1)} · max {hpa.spec().get('maxReplicas')}")
    for pdb in bundle.of_kind("PodDisruptionBudget"):
        lines.append(f"■ {pdb.target}  minAvailable {pdb.spec().get('minAvailable')} · "
                     f"maxUnavailable {pdb.spec().get('maxUnavailable')}")
    if not bundle.of_kind("PodDisruptionBudget"):
        lines.append("")
        lines.append("PodDisruptionBudget 없음 — 드레인 때 파드가 한꺼번에 내려갈 수 있음")
    return "\n".join(lines) or "오토스케일·중단 예산 설정이 없습니다."


def render_security(result: AuditResult) -> str:
    lines: list[str] = []
    for doc in result.bundle.workloads():
        pod = doc.pod_spec()
        pod_sc = pod.get("securityContext") or {}
        lines.append(f"■ {doc.target}  hostNetwork {bool(pod.get('hostNetwork'))} · "
                     f"runAsNonRoot {pod_sc.get('runAsNonRoot')} · "
                     f"seccomp {(pod_sc.get('seccompProfile') or {}).get('type', '없음')}")
        for container in doc.all_containers():
            sc = container.get("securityContext") or {}
            caps = (sc.get("capabilities") or {})
            lines.append(f"  · {container.get('name')}: privileged {bool(sc.get('privileged'))} · "
                         f"escalation {sc.get('allowPrivilegeEscalation')} · "
                         f"rootFS read-only {sc.get('readOnlyRootFilesystem')} · "
                         f"drop {caps.get('drop') or '없음'}")
    return "\n".join(lines) or "워크로드가 없습니다."


ORDER = ["CustomResourceDefinition", "Namespace", "ResourceQuota", "LimitRange", "PriorityClass",
         "StorageClass", "ServiceAccount", "Secret", "ConfigMap", "PersistentVolumeClaim",
         "Service", "Deployment", "StatefulSet", "DaemonSet", "Job", "CronJob",
         "HorizontalPodAutoscaler", "PodDisruptionBudget", "Ingress", "NetworkPolicy"]


def render_order(result: AuditResult) -> str:
    bundle = result.bundle
    groups: dict[str, list[Doc]] = {}
    for doc in bundle.docs:
        if doc.error:
            continue
        groups.setdefault(doc.kind, []).append(doc)
    lines = ["적용 순서 제안 (kubectl apply 는 한 번에 보내므로, 순서가 문제되는 것만 표시)"]
    index = 1
    for kind in ORDER:
        if kind not in groups:
            continue
        names = ", ".join(doc.name or "?" for doc in groups[kind][:6])
        lines.append(f"{index:>2}. {kind:<24} {names}")
        index += 1
    others = [kind for kind in groups if kind not in ORDER]
    for kind in others:
        lines.append(f"{index:>2}. {kind:<24} " + ", ".join(doc.name for doc in groups[kind][:6]))
        index += 1
    problems = [f for f in result.findings if f.rule in ("crd-after-cr", "namespace-order")]
    if problems:
        lines.append("")
        lines.append("순서 때문에 첫 apply 가 실패하는 것")
        for finding in problems:
            lines.append(f"  ▲ {finding.target} — {finding.detail}")
    return "\n".join(lines)


def render_compare(result: CompareResult) -> str:
    counts = result.counts()
    lines = [f"전 {result.stats.get('before_documents', 0)}개 문서 → 후 {result.stats.get('after_documents', 0)}개 "
             f"(추가 {result.stats.get('added', 0)} · 빠짐 {result.stats.get('removed', 0)})"]
    if not result.findings:
        lines.append("바뀐 위험 없음")
        return "\n".join(lines)
    lines.append(f"막음 {counts.get('block', 0)} · 주의 {counts.get('warn', 0)} · 참고 {counts.get('info', 0)}")
    for finding in result.findings:
        lines.append(finding_line(finding))
    lines.append("")
    lines.append("PVC 축소·selector 변경은 apply 가 거부합니다. 삭제가 필요한 변경은 중단 시간을 먼저 계산하세요.")
    return "\n".join(lines)


def render_rules(area: str = "") -> str:
    items = rulebook.by_area(area)
    if not items:
        return f"'{area}' 영역이 없습니다. 영역: {', '.join(rulebook.AREAS)}"
    lines = [f"규칙 {rulebook.count()}종" + (f" · {area}" if area else "")]
    current = None
    for rule in items:
        if rule.area != current:
            current = rule.area
            block = sum(1 for r in items if r.area == current and r.severity == "block")
            lines.append("")
            lines.append(f"[{current}] 막음 {block}종")
        lines.append(f"  {SEVERITY_MARK.get(rule.severity, '?')} {rule.id:<30} {rule.title}")
    return "\n".join(lines)


def render_rule(rule_id: str) -> str:
    found = rulebook.rule(rule_id)
    if not found:
        return f"'{rule_id}' 규칙이 없습니다. rule_catalog 로 목록을 보세요."
    return "\n".join([
        f"{SEVERITY_MARK.get(found.severity, '?')} {found.id} — {found.title}",
        f"영역: {found.area} · 심각도: {found.severity}",
        "",
        f"왜: {found.why}",
        f"고치기: {found.fix}",
    ])


def render_overview(result: AuditResult) -> str:
    bundle = result.bundle
    summary = bundle.summary()
    lines = [
        f"k8s-guard — 매니페스트 {summary['documents']}개 문서 · {summary['files']}개 파일",
        f"워크로드 {result.stats.get('workloads', 0)} · Service {result.stats.get('services', 0)} · "
        f"점수 {result.score}/100 · 판정 {result.verdict}",
        f"규칙 {rulebook.count()}종 · 툴 17개 · 읽기 전용(클러스터 접속 없음)",
        "",
        "하는 일: YAML 문법 → 스키마 → 배선(selector·port·ref) → 적용 순서 → 변경 위험",
        "안 하는 일: 클러스터 조회·apply·수정, Helm 렌더, 이미지 실행, 성능·비용 계산",
    ]
    if summary["templated"]:
        lines.append(f"건너뛴 템플릿 {len(summary['templated'])}개: "
                     + ", ".join(summary["templated"][:5]))
    if summary["errors"]:
        lines.append(f"읽지 못한 파일 {len(summary['errors'])}개: " + ", ".join(summary["errors"][:5]))
    lines.append("")
    lines.append(LIMITS)
    return "\n".join(lines)
