"""감사 — 이 묶음을 지금 적용하면 무엇이 거부되고, 무엇이 뜨지 않고, 무엇이 끊기는가."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from . import rules as rulebook
from .model import (AuditResult, Bundle, Doc, Finding, WORKLOAD_KINDS, int_or_percent,
                    is_dns_label, is_dns_subdomain, is_env_name, parse_quantity)

REMOVED_APIS = {
    "extensions/v1beta1": "1.16",
    "apps/v1beta1": "1.16",
    "apps/v1beta2": "1.16",
    "networking.k8s.io/v1beta1": "1.22",
    "policy/v1beta1": "1.25",
    "batch/v1beta1": "1.25",
    "autoscaling/v2beta1": "1.25",
    "autoscaling/v2beta2": "1.26",
    "rbac.authorization.k8s.io/v1beta1": "1.22",
    "apiextensions.k8s.io/v1beta1": "1.22",
    "admissionregistration.k8s.io/v1beta1": "1.22",
    "scheduling.k8s.io/v1beta1": "1.22",
    "coordination.k8s.io/v1beta1": "1.22",
}
QOS_ORDER = ("Guaranteed", "Burstable", "BestEffort")
_SECRET_NAME = re.compile(
    r"(PASSWORD|PASSWD|PWD|SECRET|TOKEN|API_?KEY|ACCESS_?KEY|PRIVATE_?KEY|CREDENTIAL)", re.I)
# 이름이 가리키는 것(_NAME·_PATH·_FILE·_URL)은 값이 아니라 식별자다.
_SECRET_REFERENCE = re.compile(r"(_NAME|_PATH|_FILE|_URL|_ENDPOINT|_REF|_DIR)$", re.I)
_PROBE_KINDS = ("readinessProbe", "livenessProbe", "startupProbe")


@dataclass
class CompareResult:
    before: Bundle
    after: Bundle
    findings: list[Finding] = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    def counts(self) -> dict[str, int]:
        out = {"block": 0, "warn": 0, "info": 0}
        for finding in self.findings:
            out[finding.severity] = out.get(finding.severity, 0) + 1
        return out


class _Collector:
    def __init__(self) -> None:
        self.findings: list[Finding] = []
        self._seen: set[tuple] = set()

    def add(self, rule_id: str, target: str, detail: str, fix: str = "") -> None:
        signature = (rule_id, target, detail)
        if signature in self._seen:
            return
        self._seen.add(signature)
        meta = rulebook.rule(rule_id)
        self.findings.append(Finding(rule=rule_id, severity=meta.severity if meta else "warn",
                                     target=target, detail=detail,
                                     fix=fix or (meta.fix if meta else "")))


def _selector(doc: Doc) -> dict:
    return (doc.spec().get("selector") or {}) if isinstance(doc.spec().get("selector"), dict) else {}


def _selector_labels(doc: Doc) -> dict:
    labels = _selector(doc).get("matchLabels") or {}
    return labels if isinstance(labels, dict) else {}


def _selector_matches(selector: dict, labels: dict) -> bool:
    if not selector:
        return False
    for key, value in selector.items():
        if labels.get(key) != value:
            return False
    return True


def _expr_matches(expressions, labels: dict) -> bool:
    for expr in expressions or []:
        if not isinstance(expr, dict):
            return False
        key = expr.get("key")
        operator = expr.get("operator")
        values = expr.get("values") or []
        present = key in labels
        if operator == "In" and not (present and labels.get(key) in values):
            return False
        if operator == "NotIn" and present and labels.get(key) in values:
            return False
        if operator == "Exists" and not present:
            return False
        if operator == "DoesNotExist" and present:
            return False
        if operator not in ("In", "NotIn", "Exists", "DoesNotExist"):
            return False
    return True


def _matches_workload(selector: dict, expressions, labels: dict) -> bool:
    if selector and not _selector_matches(selector, labels):
        return False
    return _expr_matches(expressions, labels)


def _pod_workloads(bundle: Bundle, namespace: str = "") -> list[Doc]:
    docs = [doc for doc in bundle.workloads() if doc.kind != "CronJob" or doc.pod_spec()]
    return [doc for doc in docs if not namespace or doc.namespace == namespace]


def _matched_workloads(bundle: Bundle, service: Doc) -> list[Doc]:
    selector = service.spec().get("selector") or {}
    if not isinstance(selector, dict) or not selector:
        return []
    return [doc for doc in _pod_workloads(bundle, service.namespace)
            if _selector_matches(selector, doc.pod_labels())]


def _container_ports(doc: Doc) -> tuple[set[str], set[int]]:
    names: set[str] = set()
    numbers: set[int] = set()
    for container in doc.all_containers():
        for port in container.get("ports") or []:
            if not isinstance(port, dict):
                continue
            if port.get("name"):
                names.add(str(port["name"]))
            if isinstance(port.get("containerPort"), int):
                numbers.add(port["containerPort"])
    return names, numbers


def _probe_target(container: dict, probe_name: str):
    probe = container.get(probe_name)
    if not isinstance(probe, dict):
        return None
    for kind in ("httpGet", "tcpSocket", "grpc"):
        handler = probe.get(kind)
        if isinstance(handler, dict):
            return kind, handler.get("path"), handler.get("port")
    if isinstance(probe.get("exec"), dict):
        return "exec", None, tuple(probe["exec"].get("command") or ())
    return "other", None, None


def _qos(doc: Doc) -> str:
    containers = doc.all_containers()
    if not containers:
        return "-"
    any_request = False
    guaranteed = True
    for container in containers:
        resources = container.get("resources") or {}
        requests = resources.get("requests") or {}
        limits = resources.get("limits") or {}
        if not requests and not limits:
            guaranteed = False
            continue
        if requests:
            any_request = True
        else:
            guaranteed = False
        for key, limit in limits.items():
            if key not in requests:
                guaranteed = False
            elif parse_quantity(requests[key]) != parse_quantity(limit):
                guaranteed = False
        if not limits:
            guaranteed = False
    if guaranteed:
        return "Guaranteed"
    if any_request:
        return "Burstable"
    return "BestEffort"


def _config_data(bundle: Bundle, name: str, namespace: str) -> dict | None:
    doc = bundle.get("ConfigMap", name, namespace)
    if doc is None or doc.error:
        return None
    data = dict(doc.body.get("data") or {})
    data.update({key: "" for key in (doc.body.get("binaryData") or {})})
    return data


def _secret_data(bundle: Bundle, name: str, namespace: str) -> dict | None:
    doc = bundle.get("Secret", name, namespace)
    if doc is None or doc.error:
        return None
    data = dict(doc.body.get("data") or {})
    data.update(doc.body.get("stringData") or {})
    return data


def _namespaced(doc: Doc) -> str:
    return doc.namespace or "default"


def _check_documents(bundle: Bundle, c: _Collector) -> None:
    for file in bundle.files:
        if file.error:
            c.add("yaml-parse-error", file.rel, file.error)
        if file.templated:
            c.add("templated-file", file.rel, "{{ }} 템플릿 — 렌더하지 않아 판정하지 않음")
        for key in file.duplicate_keys[:5]:
            c.add("duplicate-yaml-key", file.rel, f"'{key}' 키가 같은 문서에 두 번")
    for doc in bundle.docs:
        if doc.error:
            c.add("yaml-parse-error", doc.rel, doc.error)
            continue
        if not doc.kind:
            c.add("missing-kind", f"{doc.rel}#{doc.order}", "kind 없음")
        if not doc.name and doc.kind:
            c.add("missing-name", doc.target, "metadata.name 없음")


def _check_schema(bundle: Bundle, doc: Doc, c: _Collector) -> None:
    target = doc.target
    if not doc.kind:
        return
    if not doc.api_version:
        c.add("api-version-missing", target, "apiVersion 없음")
    elif doc.api_version in REMOVED_APIS:
        c.add("api-version-removed", target,
              f"{doc.api_version} 는 1.{REMOVED_APIS[doc.api_version].split('.')[1]} 에서 제거됨")
    if doc.name:
        if doc.kind in ("Service", "Namespace"):
            ok = is_dns_label(doc.name)
        elif doc.kind in ("Role", "ClusterRole", "RoleBinding", "ClusterRoleBinding"):
            ok = True  # RBAC 이름은 path segment — ':' 를 쓸 수 있다
        else:
            ok = is_dns_subdomain(doc.name)
        if not ok:
            c.add("name-invalid", target, f"'{doc.name}' — DNS 규칙(소문자·숫자·-·.)에 맞지 않음")
    if doc.namespace and not is_dns_label(doc.namespace):
        c.add("namespace-invalid", target, f"namespace '{doc.namespace}' 가 DNS 레이블이 아님")
    if doc.namespace and doc.is_cluster_scoped:
        c.add("cluster-scoped-namespace", target, f"{doc.kind} 는 클러스터 범위라 namespace 가 무시됨")
    labels = doc.meta().get("labels")
    for key, value in (labels.items() if isinstance(labels, dict) else []):
        text = str(value)
        if text and (len(text) > 63 or not re.match(r"^[A-Za-z0-9]([-A-Za-z0-9_.]*[A-Za-z0-9])?$", text)):
            c.add("label-invalid", target, f"레이블 '{key}: {text}' 값이 규칙에 맞지 않음")
    if doc.kind in WORKLOAD_KINDS:
        containers = doc.all_containers()
        if not containers:
            c.add("containers-empty", target, "containers 가 비어 있음")
        seen_names: set[str] = set()
        for container in containers:
            name = str(container.get("name") or "")
            if not name:
                c.add("container-name-invalid", target, "이름 없는 컨테이너")
            elif not is_dns_label(name):
                c.add("container-name-invalid", target, f"'{name}' 가 DNS 레이블이 아님")
            elif name in seen_names:
                c.add("duplicate-container-name", target, f"'{name}' 컨테이너가 두 번")
            seen_names.add(name)
            if not str(container.get("image") or "").strip():
                c.add("image-missing", target, f"'{name or '?'}' 컨테이너에 image 없음")
        replicas = doc.spec().get("replicas") if doc.kind != "Pod" else None
        if replicas is not None and (not isinstance(replicas, int) or isinstance(replicas, bool)
                                     or replicas < 0):
            c.add("replicas-invalid", target, f"replicas={replicas!r} — 0 이상의 정수여야 함")
    if doc.kind in ("Deployment", "StatefulSet", "DaemonSet", "ReplicaSet"):
        selector = _selector(doc)
        if not selector.get("matchLabels") and not selector.get("matchExpressions"):
            c.add("selector-empty", target, "spec.selector 가 비어 있음")
        else:
            labels = doc.pod_labels()
            if not _matches_workload(_selector_labels(doc), selector.get("matchExpressions"), labels):
                c.add("selector-template-mismatch", target,
                      "selector 가 template.metadata.labels 를 포함하지 않음 — API 가 거부")
    if doc.kind in ("Namespace",) and not doc.name:
        c.add("missing-name", target, "Namespace 이름 없음")


def _check_duplicates(bundle: Bundle, c: _Collector) -> None:
    seen: dict[tuple[str, str, str], int] = {}
    for doc in bundle.docs:
        if doc.error or not doc.kind or not doc.name:
            continue
        key = (doc.kind, _namespaced(doc) if doc.kind not in ("Namespace",) else "", doc.name)
        seen[key] = seen.get(key, 0) + 1
    for (kind, namespace, name), count in seen.items():
        if count > 1:
            label = f"{kind}/{name}" if not namespace else f"{kind}/{namespace}/{name}"
            c.add("duplicate-object", label, f"같은 객체가 {count}번 — 뒤엣것만 남는다")


def _check_workload(doc: Doc, c: _Collector) -> None:
    if not doc.is_workload or not doc.all_containers():
        return
    target = doc.target
    ports, _numbers = _container_ports(doc)
    resources_any = False
    for container in doc.all_containers():
        resources = container.get("resources") or {}
        limits = resources.get("limits") or {}
        requests = resources.get("requests") or {}
        if limits or requests:
            resources_any = True
        image = str(container.get("image") or "")
        name = str(container.get("name") or "")
        if image and "@sha256:" not in image:
            last = image.rsplit("/", 1)[-1]
            tag = last.split(":")[1] if ":" in last else ""
            if tag in ("", "latest"):
                c.add("image-latest", target, f"{name}: {image} — 태그 없음/latest")
            else:
                c.add("image-no-digest", target, f"{name}: {image} — digest 없음")
        requests = (container.get("resources") or {}).get("requests") or {}
        limits = (container.get("resources") or {}).get("limits") or {}
        if limits and not requests:
            c.add("no-requests", target, f"{name}: limits 만 있고 requests 없음")
        for key, limit in limits.items():
            if key in requests:
                left, right = parse_quantity(requests[key]), parse_quantity(limit)
                if left is not None and right is not None and left > right:
                    c.add("requests-gt-limits", target,
                          f"{name}: {key} requests {requests[key]} > limits {limit}")
    for container in doc.containers():
        name = str(container.get("name") or "")
        own_ports = {str(port.get("name")) for port in (container.get("ports") or [])
                     if isinstance(port, dict) and port.get("name")}
        if not container.get("readinessProbe"):
            c.add("no-readiness-probe", target, f"{name}: readinessProbe 없음")
        if not container.get("livenessProbe"):
            c.add("no-liveness-probe", target, f"{name}: livenessProbe 없음")
        for probe_name in _PROBE_KINDS:
            probe = container.get(probe_name)
            if not isinstance(probe, dict):
                continue
            for kind in ("httpGet", "tcpSocket", "grpc"):
                handler = probe.get(kind)
                if isinstance(handler, dict) and isinstance(handler.get("port"), str):
                    if handler["port"] not in own_ports:
                        c.add("probe-port-missing", target,
                              f"{name} {probe_name}: 포트 이름 '{handler['port']}' 가 ports 에 없음")
        readiness = _probe_target(container, "readinessProbe")
        liveness = _probe_target(container, "livenessProbe")
        if readiness and liveness and readiness == liveness:
            c.add("liveness-equals-readiness", target,
                  f"{name}: liveness 와 readiness 가 같은 검사 {readiness[1] or readiness[2]}")
    if not resources_any:
        c.add("no-resources", target, "모든 컨테이너에 requests/limits 없음 — QoS BestEffort")
    replicas = doc.replicas()
    if doc.kind in ("Deployment", "StatefulSet") and replicas is not None and replicas >= 0:
        spec = doc.spec()
        strategy = spec.get("strategy") if doc.kind == "Deployment" else spec.get("updateStrategy")
        strategy = strategy or {}
        kind = strategy.get("type") or "RollingUpdate"
        if kind == "Recreate":
            if replicas > 0:
                c.add("strategy-recreate", target, f"Recreate — 교체 중 파드 {replicas}개가 모두 내려감")
        else:
            rolling = strategy.get("rollingUpdate") or {}
            surge = int_or_percent(rolling.get("maxSurge", "25%"), replicas, round_up=True) or 0
            unavailable = int_or_percent(rolling.get("maxUnavailable", "25%"), replicas) or 0
            if replicas > 0 and surge == 0 and unavailable == 0:
                c.add("strategy-zero", target, "maxSurge 0 + maxUnavailable 0 — API 가 거부")
            elif replicas == 1 and unavailable >= 1:
                c.add("single-replica-update", target,
                      f"replicas 1 · maxUnavailable {unavailable} — 업데이트 때 잠깐 끊김")
            elif replicas >= 2 and unavailable >= replicas:
                c.add("max-unavailable-all", target,
                      f"maxUnavailable {unavailable} ≥ replicas {replicas} — 전부 내려감")
        if "progressDeadlineSeconds" not in spec:
            c.add("progress-deadline-missing", target, "progressDeadlineSeconds 없음(기본 600초)")
    pod = doc.pod_spec()
    if pod.get("hostNetwork"):
        c.add("host-network", target, "hostNetwork: true — 노드 네트워크 사용")
    if pod.get("hostPID") or pod.get("hostIPC"):
        c.add("host-pid-ipc", target, "hostPID/hostIPC 사용")
    _check_security(doc, c)


def _check_security(doc: Doc, c: _Collector) -> None:
    target = doc.target
    pod = doc.pod_spec()
    pod_sc = pod.get("securityContext") or {}
    root_risky = False
    caps_open = False
    writable = False
    missing_seccomp = False
    for container in doc.all_containers():
        sc = container.get("securityContext") or {}
        name = str(container.get("name") or "?")
        if sc.get("privileged") is True:
            c.add("privileged", target, f"{name}: privileged: true")
        if sc.get("allowPrivilegeEscalation") is not False:
            c.add("privilege-escalation", target, f"{name}: allowPrivilegeEscalation 이 false 가 아님")
        non_root = sc.get("runAsNonRoot", pod_sc.get("runAsNonRoot"))
        user = sc.get("runAsUser", pod_sc.get("runAsUser"))
        if non_root is not True and not (isinstance(user, int) and user > 0):
            root_risky = True
        capabilities = (sc.get("capabilities") or {}).get("drop") or []
        if "ALL" not in {str(item).upper() for item in capabilities}:
            caps_open = True
        if sc.get("readOnlyRootFilesystem") is not True:
            writable = True
        if not (sc.get("seccompProfile") or pod_sc.get("seccompProfile")):
            missing_seccomp = True
    if root_risky:
        c.add("run-as-root", target, "runAsNonRoot 가 아니고 runAsUser 도 0 이하/없음")
    if caps_open:
        c.add("caps-no-drop", target, "capabilities drop: [ALL] 이 없는 컨테이너가 있음")
    if writable:
        c.add("read-only-root-fs", target, "readOnlyRootFilesystem: true 가 아닌 컨테이너가 있음")
    if missing_seccomp:
        c.add("seccomp-missing", target, "seccompProfile 없음")


def _check_service(bundle: Bundle, service: Doc, c: _Collector) -> None:
    target = service.target
    spec = service.spec()
    kind = spec.get("type") or "ClusterIP"
    selector = spec.get("selector") or {}
    ports = [p for p in (spec.get("ports") or []) if isinstance(p, dict)]
    if not selector and kind != "ExternalName" and spec.get("clusterIP") != "None":
        c.add("service-selector-empty", target, "selector 없음 — Endpoints 가 비어 트래픽이 가지 않음")
    matched = _matched_workloads(bundle, service)
    if selector:
        same_ns_workloads = _pod_workloads(bundle, service.namespace)
        if same_ns_workloads and not matched:
            labels = ", ".join(f"{k}={v}" for k, v in list(selector.items())[:3])
            c.add("service-selector-matches-nothing", target,
                  f"이 묶음의 워크로드 {len(same_ns_workloads)}개와 selector({labels})가 하나도 안 맞음")
    if matched:
        names: set[str] = set()
        for doc in matched:
            names |= _container_ports(doc)[0]
        for port in ports:
            target_port = port.get("targetPort")
            if isinstance(target_port, str) and target_port not in names:
                c.add("service-target-port-mismatch", target,
                      f"targetPort '{target_port}' 가 파드 containerPorts 이름에 없음")
    numbers = [p.get("port") for p in ports if isinstance(p.get("port"), int)]
    for number, count in Counter(numbers).items():
        if count > 1:
            c.add("service-port-duplicate", target, f"port {number} 가 {count}번")
    port_names = [p.get("name") for p in ports if p.get("name")]
    for name, count in Counter(port_names).items():
        if count > 1:
            c.add("service-port-name-duplicate", target, f"포트 이름 '{name}' 이 {count}번")
    if kind in ("LoadBalancer", "NodePort"):
        c.add("service-exposed", target, f"type {kind} — 클러스터 밖에 열림")


def _service_port_ok(service: Doc, backend_port) -> bool:
    ports = [p for p in (service.spec().get("ports") or []) if isinstance(p, dict)]
    if backend_port is None:
        return bool(ports)
    if isinstance(backend_port, int):
        return any(p.get("port") == backend_port for p in ports)
    if isinstance(backend_port, str):
        return any(p.get("name") == backend_port for p in ports)
    return False


def _check_ingress(bundle: Bundle, ingress: Doc, c: _Collector) -> None:
    target = ingress.target
    spec = ingress.spec()
    backends: list[tuple[str, str, object]] = []
    default = spec.get("defaultBackend") or spec.get("backend")
    if isinstance(default, dict):
        name = (default.get("service") or {}).get("name") or default.get("serviceName")
        port = ((default.get("service") or {}).get("port") or {}).get("number") or \
               ((default.get("service") or {}).get("port") or {}).get("name") or \
               default.get("servicePort")
        if name:
            backends.append(("default", name, port))
    for rule in spec.get("rules") or []:
        if not isinstance(rule, dict):
            continue
        for path in ((rule.get("http") or {}).get("paths") or []):
            backend = (path or {}).get("backend") or {}
            service = backend.get("service") or {}
            name = service.get("name") or backend.get("serviceName")
            port = (service.get("port") or {}).get("number") or \
                   (service.get("port") or {}).get("name") or backend.get("servicePort")
            if name:
                backends.append((str((path or {}).get("path") or rule.get("host") or "경로"), name, port))
    for where, name, port in backends:
        service = bundle.get("Service", name, ingress.namespace)
        if service is None or service.error:
            c.add("ingress-service-missing", target, f"{where}: Service '{name}' 가 묶음에 없음")
            continue
        if not _service_port_ok(service, port):
            c.add("ingress-service-port-mismatch", target,
                  f"{where}: 포트 {port!r} 가 Service '{name}' 에 없음")
    for tls in spec.get("tls") or []:
        secret = (tls or {}).get("secretName") if isinstance(tls, dict) else None
        if secret and bundle.get("Secret", secret, ingress.namespace) is None:
            c.add("ingress-tls-secret-missing", target, f"TLS secret '{secret}' 가 묶음에 없음")


def _check_config_refs(bundle: Bundle, doc: Doc, c: _Collector) -> None:
    target = doc.target
    namespace = doc.namespace
    for container in doc.all_containers():
        name = str(container.get("name") or "?")
        env_names: list[str] = []
        for env in container.get("env") or []:
            if not isinstance(env, dict):
                continue
            env_name = str(env.get("name") or "")
            env_names.append(env_name)
            if not env_name:
                continue
            if not is_env_name(env_name):
                c.add("env-name-invalid", target, f"{name}: env '{env_name}' 가 C 식별자가 아님")
            value_from = env.get("valueFrom") or {}
            cm = value_from.get("configMapKeyRef")
            if isinstance(cm, dict):
                _check_key_ref(bundle, c, target, name, namespace, "ConfigMap", cm, _config_data)
            secret = value_from.get("secretKeyRef")
            if isinstance(secret, dict):
                _check_key_ref(bundle, c, target, name, namespace, "Secret", secret, _secret_data)
            literal = env.get("value")
            if isinstance(literal, str) and literal and _SECRET_NAME.search(env_name) \
                    and not _SECRET_REFERENCE.search(env_name) \
                    and not literal.startswith(("$(", "${", "{{", "/", "http")):
                c.add("literal-secret", target,
                      f"{name}: '{env_name}' 값이 매니페스트에 그대로 있음")
        for env_name, count in Counter(filter(None, env_names)).items():
            if count > 1:
                c.add("env-name-duplicate", target, f"{name}: env '{env_name}' 가 {count}번")
        for source in container.get("envFrom") or []:
            if not isinstance(source, dict):
                continue
            for key, kind, lookup in (("configMapRef", "ConfigMap", _config_data),
                                      ("secretRef", "Secret", _secret_data)):
                ref = source.get(key)
                if not isinstance(ref, dict) or not ref.get("name"):
                    continue
                if lookup(bundle, ref["name"], namespace) is None:
                    if ref.get("optional"):
                        c.add("optional-ref-missing", target,
                              f"{name}: envFrom {kind} '{ref['name']}' 가 묶음에 없음(optional)")
                    else:
                        rule_id = "envfrom-configmap-missing" if kind == "ConfigMap" else "envfrom-secret-missing"
                        c.add(rule_id, target,
                              f"{name}: envFrom {kind} '{ref['name']}' 가 묶음에 없음")
    _check_volumes(bundle, doc, c)


def _check_key_ref(bundle: Bundle, c: _Collector, target: str, container: str, namespace: str,
                   kind: str, ref: dict, lookup) -> None:
    name = ref.get("name")
    key = ref.get("key")
    if not name:
        return
    data = lookup(bundle, name, namespace)
    if data is None:
        if ref.get("optional"):
            c.add("optional-ref-missing", target,
                  f"{container}: {kind} '{name}' 키 '{key}' 가 묶음에 없음(optional)")
        else:
            rule_id = "configmap-ref-missing" if kind == "ConfigMap" else "secret-ref-missing"
            c.add(rule_id, target, f"{container}: {kind} '{name}' 가 묶음에 없음")
        return
    if key and key not in data:
        rule_id = "configmap-key-missing" if kind == "ConfigMap" else "secret-key-missing"
        keys = ", ".join(sorted(data)[:5]) or "없음"
        if ref.get("optional"):
            return  # optional 키가 없는 것은 정상 패턴이다(argo-cd 등) — 조용히 넘어간다
        c.add(rule_id, target, f"{container}: {kind} '{name}' 에 키 '{key}' 없음(가진 키: {keys})")


def _check_volumes(bundle: Bundle, doc: Doc, c: _Collector) -> None:
    target = doc.target
    namespace = doc.namespace
    pod = doc.pod_spec()
    claim_templates = {str((t or {}).get("metadata", {}).get("name") or "")
                       for t in (doc.spec().get("volumeClaimTemplates") or [])
                       if isinstance(t, dict)}
    for volume in pod.get("volumes") or []:
        if not isinstance(volume, dict):
            continue
        name = str(volume.get("name") or "?")
        cm = volume.get("configMap")
        if isinstance(cm, dict) and cm.get("name"):
            if cm.get("optional") is not True:
                data = _config_data(bundle, cm["name"], namespace)
                if data is None:
                    c.add("volume-ref-missing", target,
                          f"볼륨 '{name}': ConfigMap '{cm['name']}' 가 묶음에 없음")
                else:
                    _check_items(c, target, name, "ConfigMap", cm, data)
        secret = volume.get("secret")
        if isinstance(secret, dict) and secret.get("secretName"):
            if secret.get("optional") is not True:
                data = _secret_data(bundle, secret["secretName"], namespace)
                if data is None:
                    c.add("volume-ref-missing", target,
                          f"볼륨 '{name}': Secret '{secret['secretName']}' 가 묶음에 없음")
                else:
                    _check_items(c, target, name, "Secret", secret, data)
        claim = volume.get("persistentVolumeClaim")
        if isinstance(claim, dict) and claim.get("claimName"):
            claim_name = str(claim["claimName"])
            if doc.kind == "StatefulSet" and claim_name in claim_templates:
                continue
            if bundle.get("PersistentVolumeClaim", claim_name, namespace) is None:
                c.add("pvc-missing", target,
                      f"볼륨 '{name}': PVC '{claim_name}' 가 묶음에 없음")
        projected = volume.get("projected")
        if isinstance(projected, dict):
            for source in projected.get("sources") or []:
                if not isinstance(source, dict):
                    continue
                for key, kind, lookup in (("configMap", "ConfigMap", _config_data),
                                          ("secret", "Secret", _secret_data)):
                    ref = source.get(key)
                    if isinstance(ref, dict) and ref.get("name") and lookup(bundle, ref["name"], namespace) is None:
                        c.add("volume-ref-missing", target,
                              f"볼륨 '{name}': projected {kind} '{ref['name']}' 가 묶음에 없음")


def _check_items(c: _Collector, target: str, volume: str, kind: str, ref: dict, data: dict) -> None:
    for item in ref.get("items") or []:
        if isinstance(item, dict) and item.get("key") not in data:
            c.add("volume-key-missing", target,
                  f"볼륨 '{volume}': {kind} '{ref.get('name') or ref.get('secretName')}' 에 키 '{item.get('key')}' 없음")


def _check_storage(bundle: Bundle, c: _Collector) -> None:
    for pvc in bundle.of_kind("PersistentVolumeClaim"):
        target = pvc.target
        storage = (((pvc.spec().get("resources") or {}).get("requests") or {}).get("storage"))
        quantity = parse_quantity(storage)
        if quantity is None or quantity <= 0:
            c.add("pvc-size-invalid", target, f"storage={storage!r} 를 읽을 수 없음")
        modes = pvc.spec().get("accessModes") or []
        allowed = {"ReadWriteOnce", "ReadOnlyMany", "ReadWriteMany", "ReadWriteOncePod"}
        for mode in modes:
            if mode not in allowed:
                c.add("access-mode-invalid", target, f"accessModes '{mode}' 는 없는 값")
        if not pvc.spec().get("storageClassName") and not pvc.spec().get("volumeName"):
            c.add("pvc-no-storage-class", target, "storageClassName 없음 — 기본 클래스가 없으면 Pending")
    for pvc in bundle.of_kind("PersistentVolumeClaim"):
        modes = pvc.spec().get("accessModes") or []
        if not ({"ReadWriteOnce", "ReadWriteOncePod"} & set(modes)):
            continue
        for workload in bundle.workloads():
            if _namespaced(workload) != _namespaced(pvc):
                continue
            mounts = [v for v in (workload.pod_spec().get("volumes") or [])
                      if isinstance(v, dict) and (v.get("persistentVolumeClaim") or {}).get("claimName") == pvc.name]
            replicas = workload.replicas()
            if mounts and replicas is not None and replicas > 1:
                c.add("rwo-multi-replica", pvc.target,
                      f"RWO 인데 {workload.target} 가 replicas {replicas} 로 마운트")
    for sts in bundle.of_kind("StatefulSet"):
        if not sts.spec().get("serviceName"):
            c.add("statefulset-no-service", sts.target, "serviceName 없음 — 파드별 DNS 가 만들어지지 않음")


def _check_availability(bundle: Bundle, c: _Collector) -> None:
    for hpa in bundle.of_kind("HorizontalPodAutoscaler"):
        target = hpa.target
        spec = hpa.spec()
        ref = spec.get("scaleTargetRef") or {}
        kind, name = ref.get("kind"), ref.get("name")
        target_doc = bundle.get(str(kind), str(name), hpa.namespace) if kind and name else None
        if target_doc is None or target_doc.error:
            c.add("hpa-target-missing", target, f"{kind}/{name} 가 묶음에 없음")
        minimum = spec.get("minReplicas", 1)
        maximum = spec.get("maxReplicas")
        if isinstance(minimum, int) and isinstance(maximum, int) and minimum > maximum:
            c.add("hpa-min-gt-max", target, f"minReplicas {minimum} > maxReplicas {maximum}")
        if target_doc is not None and isinstance(minimum, int):
            replicas = target_doc.replicas()
            if replicas is not None and minimum > replicas:
                c.add("hpa-min-above-replicas", target,
                      f"minReplicas {minimum} > replicas {replicas} — 적용 직후 늘어남")
        cpu_based = False
        for metric in spec.get("metrics") or []:
            if not isinstance(metric, dict):
                continue
            resource = metric.get("resource") or {}
            metric_target = resource.get("target") or {}
            if resource.get("name") == "cpu" and str(metric_target.get("type") or "") == "Utilization":
                cpu_based = True
        if cpu_based and target_doc is not None:
            containers = target_doc.all_containers()
            if containers and not any(((c0.get("resources") or {}).get("requests") or {}).get("cpu")
                                      for c0 in containers):
                c.add("hpa-without-requests", target, "CPU 사용률 기준인데 cpu requests 가 없음")
    for pdb in bundle.of_kind("PodDisruptionBudget"):
        target = pdb.target
        selector = pdb.spec().get("selector") or {}
        labels = selector.get("matchLabels") or {}
        expressions = selector.get("matchExpressions") or []
        matched = [doc for doc in _pod_workloads(bundle, pdb.namespace)
                   if _matches_workload(labels, expressions, doc.pod_labels())]
        if not matched:
            c.add("pdb-selector-matches-nothing", target, "selector 와 맞는 워크로드가 묶음에 없음")
        for doc in matched:
            replicas = doc.replicas()
            minimum = pdb.spec().get("minAvailable")
            if isinstance(minimum, int) and replicas:
                if minimum >= replicas:
                    c.add("pdb-blocks-all", target,
                          f"minAvailable {minimum} ≥ {doc.target} replicas {replicas} — 드레인 불가")
            elif isinstance(minimum, str) and minimum.endswith("%") and replicas:
                try:
                    pct = float(minimum[:-1])
                except ValueError:
                    pct = 0
                if pct >= 100:
                    c.add("pdb-blocks-all", target, f"minAvailable {minimum} — 드레인 불가")
        if pdb.spec().get("maxUnavailable") in (0, "0%"):
            c.add("pdb-max-unavailable-zero", target, "maxUnavailable 0 — 자발적 중단 불가")
    multi = [doc for doc in bundle.workloads()
             if (doc.replicas() or 0) >= 2 and doc.kind in ("Deployment", "StatefulSet")]
    if multi and not bundle.of_kind("PodDisruptionBudget"):
        c.add("no-pdb", "묶음", f"replicas ≥ 2 인 워크로드 {len(multi)}개인데 PDB 없음")


def _check_network(bundle: Bundle, c: _Collector) -> None:
    if bundle.of_kind("Service") and not bundle.of_kind("NetworkPolicy"):
        c.add("no-network-policy", "묶음", "Service 는 있는데 NetworkPolicy 가 없음 — 모든 파드가 서로 통함")


def _check_unknown_kinds(bundle: Bundle, c: _Collector) -> None:
    from .model import KNOWN_KINDS
    crd_kinds = {((doc.spec().get("names") or {}).get("kind")) for doc in bundle.of_kind("CustomResourceDefinition")}
    for doc in bundle.docs:
        if doc.error or not doc.kind or doc.kind in KNOWN_KINDS or doc.kind == "List":
            continue
        if doc.kind in crd_kinds:
            continue
        c.add("unknown-kind", doc.target, f"'{doc.kind}' — CRD 를 모르면 안쪽을 판정하지 않음")


def _check_order(bundle: Bundle, c: _Collector) -> None:
    crds: dict[str, int] = {}
    for doc in bundle.of_kind("CustomResourceDefinition"):
        kind = (doc.spec().get("names") or {}).get("kind")
        if kind:
            crds[str(kind)] = doc.order
    for doc in bundle.docs:
        if doc.error or doc.kind not in crds:
            continue
        if crds[doc.kind] > doc.order:
            c.add("crd-after-cr", doc.target, f"CRD '{doc.kind}' 가 이 문서 뒤에 있음")
    for ns_doc in bundle.of_kind("Namespace"):
        for doc in bundle.docs:
            if doc.error or not doc.namespace or doc.namespace != ns_doc.name:
                continue
            if doc.order < ns_doc.order:
                c.add("namespace-order", doc.target, f"Namespace '{ns_doc.name}' 가 뒤에 있음")
                break


def audit(bundle: Bundle) -> AuditResult:
    c = _Collector()
    _check_documents(bundle, c)
    for doc in bundle.docs:
        if doc.error:
            continue
        _check_schema(bundle, doc, c)
        _check_workload(doc, c)
    _check_duplicates(bundle, c)
    for service in bundle.of_kind("Service"):
        _check_service(bundle, service, c)
    for ingress in bundle.of_kind("Ingress"):
        _check_ingress(bundle, ingress, c)
    for doc in bundle.docs:
        if doc.error or not doc.is_workload:
            continue
        _check_config_refs(bundle, doc, c)
    _check_storage(bundle, c)
    _check_availability(bundle, c)
    _check_network(bundle, c)
    _check_unknown_kinds(bundle, c)
    _check_order(bundle, c)

    result = AuditResult(bundle=bundle)
    result.findings = c.findings
    counts = result.counts()
    # 같은 규칙이 여러 리소스에 걸려도 '고칠 곳'은 하나다 — 고유 규칙 수로 점수를 낸다.
    unique = {"block": 0, "warn": 0, "info": 0}
    for rule_id in {finding.rule for finding in result.findings}:
        unique[rulebook.severity(rule_id)] += 1
    penalty = (min(45, unique["block"] * 6) + min(25, unique["warn"] * 2)
               + min(10, unique["info"] * 0.5))
    result.score = max(0, round(100 - penalty))
    if any(f.rule == "yaml-parse-error" for f in result.findings):
        result.score = min(result.score, 30)
    result.verdict = "보류" if counts.get("block") else ("주의" if counts.get("warn") else "통과")
    result.stats = _stats(bundle, result)
    result.stats["unique_rules"] = unique
    return result


def _stats(bundle: Bundle, result: AuditResult) -> dict:
    kinds = Counter(doc.kind or "?" for doc in bundle.docs if not doc.error)
    workloads = bundle.workloads()
    services = bundle.of_kind("Service")
    endpoints: list[dict] = []
    for service in services:
        matched = _matched_workloads(bundle, service)
        endpoints.append({
            "service": service.name,
            "selector": dict(service.spec().get("selector") or {}),
            "workloads": [doc.target for doc in matched],
            "pods": sum((doc.replicas() or 1) for doc in matched) if matched else 0,
        })
    return {
        "documents": len(bundle.docs),
        "files": len(bundle.files),
        "kinds": dict(sorted(kinds.items(), key=lambda item: (-item[1], item[0]))),
        "workloads": len(workloads),
        "services": len(services),
        "endpoints": endpoints,
        "qos": dict(Counter(_qos(doc) for doc in workloads)),
        "replicas": sum((doc.replicas() or 0) for doc in workloads),
        "warnings": len(result.filtered(severity="warn")),
    }


def compare(before: Bundle, after: Bundle) -> CompareResult:
    result = CompareResult(before=before, after=after)
    c = _Collector()
    before_docs = {(doc.kind, _namespaced(doc), doc.name): doc for doc in before.docs
                   if not doc.error and doc.kind and doc.name}
    after_docs = {(doc.kind, _namespaced(doc), doc.name): doc for doc in after.docs
                  if not doc.error and doc.kind and doc.name}
    for key, doc in before_docs.items():
        kind, namespace, name = key
        other = after_docs.get(key)
        if other is None:
            c.add("removed-object", doc.target, "새 묶음에 없음 — apply 만으로는 지워지지 않음")
            continue
        if kind in ("Deployment", "StatefulSet", "DaemonSet", "ReplicaSet"):
            if _selector(doc) != _selector(other):
                c.add("selector-changed", doc.target, "selector 가 바뀜 — 불변 필드라 apply 거부")
            left, right = doc.replicas(), other.replicas()
            if left is not None and right is not None and right < left:
                c.add("replicas-reduced", doc.target, f"replicas {left} → {right}")
            before_images = {str(c0.get("name")): str(c0.get("image")) for c0 in doc.containers()}
            after_images = {str(c0.get("name")): str(c0.get("image")) for c0 in other.containers()}
            for name_, image in before_images.items():
                if name_ in after_images and after_images[name_] != image:
                    c.add("image-changed", doc.target, f"{name_}: {image} → {after_images[name_]}")
            before_ports = _port_names(doc)
            after_ports = _port_names(other)
            for container, names in before_ports.items():
                if container in after_ports and after_ports[container] != names:
                    c.add("container-port-name-changed", doc.target,
                          f"{container}: 포트 이름 {sorted(names)} → {sorted(after_ports[container])}")
        if kind == "Service":
            if (doc.spec().get("selector") or {}) != (other.spec().get("selector") or {}):
                c.add("service-selector-changed", doc.target, "selector 가 바뀜 — Endpoints 가 다시 계산됨")
        if kind == "PersistentVolumeClaim":
            left = _pvc_size(doc)
            right = _pvc_size(other)
            if left is not None and right is not None and right < left:
                c.add("pvc-shrink", doc.target, f"storage {left} → {right} — PVC 는 줄일 수 없음")
            elif left is not None and right is not None and right > left:
                c.add("pvc-grow", doc.target, f"storage {left} → {right} — 확장 지원 필요")
        if kind in ("ConfigMap", "Secret"):
            left = set(_data_keys(doc))
            right = set(_data_keys(other))
            for key_name in sorted(left - right)[:5]:
                c.add("configmap-key-removed", doc.target, f"키 '{key_name}' 가 빠짐")
    result.findings = c.findings
    result.stats = {
        "before_documents": len(before.docs),
        "after_documents": len(after.docs),
        "added": len(set(after_docs) - set(before_docs)),
        "removed": len(set(before_docs) - set(after_docs)),
    }
    return result


def _port_names(doc: Doc) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for container in doc.all_containers():
        names = {str(port.get("name")) for port in (container.get("ports") or [])
                 if isinstance(port, dict) and port.get("name")}
        out[str(container.get("name"))] = names
    return out


def _pvc_size(doc: Doc) -> float | None:
    return parse_quantity((((doc.spec().get("resources") or {}).get("requests")) or {}).get("storage"))


def _data_keys(doc: Doc) -> list[str]:
    keys = list((doc.body.get("data") or {}))
    keys += list((doc.body.get("stringData") or {}))
    keys += list((doc.body.get("binaryData") or {}))
    return keys
