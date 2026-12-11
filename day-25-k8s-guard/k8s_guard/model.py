"""자료 구조 — 문서·묶음·발견·감사 결과.

쿠버네티스 매니페스트 한 묶음을 '적용했을 때 무엇이 되는가'로 읽기 위한 최소 모델.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

SEVERITY_ORDER = {"block": 0, "warn": 1, "info": 2}
SEVERITY_MARK = {"block": "■", "warn": "▲", "info": "·"}
SEVERITY_NAME = {"block": "막음", "warn": "주의", "info": "참고"}

WORKLOAD_KINDS = ("Deployment", "StatefulSet", "DaemonSet", "ReplicaSet", "Job", "CronJob", "Pod")
KNOWN_KINDS = (
    "Namespace", "ConfigMap", "Secret", "ServiceAccount", "PersistentVolumeClaim",
    "PersistentVolume", "Service", "Endpoints", "EndpointSlice", "Ingress",
    "IngressClass", "NetworkPolicy", "HorizontalPodAutoscaler", "PodDisruptionBudget",
    "CustomResourceDefinition", "Role", "ClusterRole", "RoleBinding", "ClusterRoleBinding",
    "ResourceQuota", "LimitRange", "PriorityClass", "StorageClass", "Deployment",
    "StatefulSet", "DaemonSet", "ReplicaSet", "Job", "CronJob", "Pod", "MutatingWebhookConfiguration",
    "ValidatingWebhookConfiguration",
)
NAMESPACED = (
    "ConfigMap", "Secret", "ServiceAccount", "PersistentVolumeClaim", "Service", "Endpoints",
    "Ingress", "NetworkPolicy", "HorizontalPodAutoscaler", "PodDisruptionBudget",
    "ResourceQuota", "LimitRange", "Deployment", "StatefulSet", "DaemonSet", "ReplicaSet",
    "Job", "CronJob", "Pod", "Role", "RoleBinding",
)
CLUSTER_SCOPED = ("Namespace", "PersistentVolume", "ClusterRole", "ClusterRoleBinding",
                  "StorageClass", "CustomResourceDefinition", "PriorityClass", "IngressClass",
                  "MutatingWebhookConfiguration", "ValidatingWebhookConfiguration")

_DNS_LABEL = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")
_DNS_SUBDOMAIN = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*$")
_QUANTITY = re.compile(r"^([0-9]+(?:\.[0-9]+)?)([eE][+-]?[0-9]+|[EPTGMK]i?|[numk]?)?$")
_QUANTITY_FACTORS = {
    "": 1, "m": 1e-3, "k": 1e3, "M": 1e6, "G": 1e9, "T": 1e12, "P": 1e15, "E": 1e18,
    "Ki": 1024, "Mi": 1024 ** 2, "Gi": 1024 ** 3, "Ti": 1024 ** 4, "Pi": 1024 ** 5,
    "Ei": 1024 ** 6, "n": 1e-9, "u": 1e-6,
}


def is_dns_label(value: str) -> bool:
    return bool(value) and len(value) <= 63 and bool(_DNS_LABEL.match(value))


def is_dns_subdomain(value: str) -> bool:
    return bool(value) and len(value) <= 253 and bool(_DNS_SUBDOMAIN.match(value))


def is_env_name(value: str) -> bool:
    return bool(re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", value or ""))


def parse_quantity(value) -> float | None:
    """'500m' · '1Gi' · '2' · '0.5' → 숫자. 못 읽으면 None."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if not isinstance(value, str):
        return None
    text = value.strip()
    match = _QUANTITY.match(text)
    if not match:
        return None
    number, unit = match.groups()
    unit = unit or ""
    if unit[:1] in ("e", "E") and len(unit) > 1:
        factor = 10.0 ** int(unit[1:])
    else:
        factor = _QUANTITY_FACTORS.get(unit)
    if factor is None:
        return None
    return float(number) * factor


def int_or_percent(value, total: int, round_up: bool = False) -> int | None:
    """maxSurge/maxUnavailable: 정수는 그대로, 퍼센트는 API 와 같이 올림/내림."""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.endswith("%"):
        try:
            pct = float(value[:-1])
        except ValueError:
            return None
        raw = pct / 100 * total
        return int(math.ceil(raw)) if round_up else int(math.floor(raw))
    if isinstance(value, float):
        return int(value)
    return None


@dataclass
class FileInfo:
    rel: str
    documents: int = 0
    bytes: int = 0
    error: str = ""
    templated: bool = False
    duplicate_keys: list[str] = field(default_factory=list)


@dataclass
class Doc:
    """매니페스트 문서 하나. body 는 YAML 원본(딕셔너리)."""

    order: int
    rel: str
    body: dict = field(default_factory=dict)
    api_version: str = ""
    kind: str = ""
    name: str = ""
    namespace: str = ""
    labels: dict = field(default_factory=dict)
    annotations: dict = field(default_factory=dict)
    error: str = ""

    @property
    def target(self) -> str:
        kind = self.kind or "?"
        name = self.name or "?"
        return f"{kind}/{name}" if not self.namespace else f"{kind}/{self.namespace}/{name}"

    @property
    def is_workload(self) -> bool:
        return self.kind in WORKLOAD_KINDS

    @property
    def is_cluster_scoped(self) -> bool:
        return self.kind in CLUSTER_SCOPED

    def meta(self) -> dict:
        return self.body.get("metadata") or {}

    def spec(self) -> dict:
        return self.body.get("spec") or {}

    def pod_spec(self) -> dict:
        """Pod 면 spec, 워크로드면 spec.template.spec, CronJob 이면 한 단계 더."""
        if self.kind == "Pod":
            return self.spec()
        if self.kind == "CronJob":
            job = (self.spec().get("jobTemplate") or {}).get("spec") or {}
            return ((job.get("template") or {}).get("spec")) or {}
        template = self.spec().get("template") or {}
        return template.get("spec") or {}

    def pod_labels(self) -> dict:
        if self.kind == "Pod":
            return dict(self.labels)
        template = self.spec().get("template") or {}
        return dict(((template.get("metadata") or {}).get("labels")) or {})

    def containers(self) -> list[dict]:
        spec = self.pod_spec()
        return [c for c in (spec.get("containers") or []) if isinstance(c, dict)]

    def init_containers(self) -> list[dict]:
        spec = self.pod_spec()
        return [c for c in (spec.get("initContainers") or []) if isinstance(c, dict)]

    def all_containers(self) -> list[dict]:
        return self.containers() + self.init_containers()

    def replicas(self) -> int | None:
        if self.kind in ("Deployment", "ReplicaSet", "StatefulSet"):
            value = self.spec().get("replicas", 1)
            return value if isinstance(value, int) else None
        if self.kind == "Pod":
            return 1
        return None


@dataclass
class Bundle:
    root: Path
    docs: list[Doc] = field(default_factory=list)
    files: list[FileInfo] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def summary(self) -> dict:
        kinds: dict[str, int] = {}
        for doc in self.docs:
            kinds[doc.kind or "?"] = kinds.get(doc.kind or "?", 0) + 1
        return {
            "root": str(self.root),
            "files": len(self.files),
            "documents": len(self.docs),
            "kinds": dict(sorted(kinds.items(), key=lambda item: (-item[1], item[0]))),
            "templated": [f.rel for f in self.files if f.templated],
            "errors": [f.rel for f in self.files if f.error],
        }

    def workloads(self) -> list[Doc]:
        return [doc for doc in self.docs if doc.is_workload and not doc.error]

    def of_kind(self, kind: str) -> list[Doc]:
        return [doc for doc in self.docs if doc.kind == kind and not doc.error]

    def get(self, kind: str, name: str, namespace: str = "") -> Doc | None:
        for doc in self.docs:
            if doc.error or doc.kind != kind or doc.name != name:
                continue
            if namespace and doc.namespace != namespace:
                continue
            return doc
        return None

    def names(self, kind: str) -> list[str]:
        return [doc.name for doc in self.of_kind(kind)]


@dataclass
class Finding:
    rule: str
    severity: str
    target: str
    detail: str
    fix: str = ""
    data: dict = field(default_factory=dict)

    def line(self) -> str:
        return f"{SEVERITY_MARK.get(self.severity, '?')} {self.target} — {self.detail}"


@dataclass
class AuditResult:
    bundle: Bundle
    findings: list[Finding] = field(default_factory=list)
    score: int = 100
    verdict: str = "통과"
    stats: dict = field(default_factory=dict)

    def filtered(self, severity: str = "", rule: str = "", target: str = "",
                 kind: str = "") -> list[Finding]:
        items = self.findings
        if severity:
            items = [f for f in items if f.severity == severity]
        if rule:
            items = [f for f in items if f.rule == rule]
        if target:
            items = [f for f in items if target.lower() in f.target.lower()]
        if kind:
            items = [f for f in items if f.target.split("/")[0] == kind]
        return items

    def counts(self) -> dict[str, int]:
        out = {"block": 0, "warn": 0, "info": 0}
        for finding in self.findings:
            out[finding.severity] = out.get(finding.severity, 0) + 1
        return out

    def rules_hit(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for finding in self.findings:
            out[finding.rule] = out.get(finding.rule, 0) + 1
        return dict(sorted(out.items(), key=lambda item: (-item[1], item[0])))

    def ordered(self) -> list[Finding]:
        return sorted(self.findings, key=lambda f: (SEVERITY_ORDER.get(f.severity, 3), f.rule,
                                                    f.target))
