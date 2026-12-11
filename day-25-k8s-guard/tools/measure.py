#!/usr/bin/env python3
"""Day 25 실측 — 공개 매니페스트 코퍼스 · kubernetes-validate 대조 · 변이 탐지.

    python3 tools/measure.py               # 내려받아 재고 work/measure-report.json 에 쓴다
    python3 tools/measure.py --no-fetch    # 이미 받아 둔 /tmp 캐시만 사용

내려받은 매니페스트는 저장소에 넣지 않는다(분석만). 네트워크가 없으면 그 항목은 건너뛴다.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from k8s_guard import rules as rulebook  # noqa: E402
from k8s_guard.audit import audit  # noqa: E402
from k8s_guard.loader import load_bundle  # noqa: E402

CACHE = Path("/tmp/k8s-guard-corpus")

CORPUS = [
    ("kubernetes/examples", "게스트북 all-in-one",
     "https://raw.githubusercontent.com/kubernetes/examples/master/web/guestbook/all-in-one/guestbook-all-in-one.yaml"),
    ("kubernetes/website", "nginx-app 예제",
     "https://raw.githubusercontent.com/kubernetes/website/main/content/en/examples/application/nginx-app.yaml"),
    ("kubernetes/website", "nginx Deployment 예제",
     "https://raw.githubusercontent.com/kubernetes/website/main/content/en/examples/controllers/nginx-deployment.yaml"),
    ("kubernetes/website", "게스트북 frontend Deployment",
     "https://raw.githubusercontent.com/kubernetes/website/main/content/en/examples/application/guestbook/frontend-deployment.yaml"),
    ("ingress-nginx", "클라우드 설치 매니페스트",
     "https://raw.githubusercontent.com/kubernetes/ingress-nginx/main/deploy/static/provider/cloud/deploy.yaml"),
    ("GoogleCloudPlatform/microservices-demo", "온라인 부티크",
     "https://raw.githubusercontent.com/GoogleCloudPlatform/microservices-demo/main/release/kubernetes-manifests.yaml"),
    ("prometheus-operator", "bundle",
     "https://raw.githubusercontent.com/prometheus-operator/prometheus-operator/main/bundle.yaml"),
    ("argo-cd", "install",
     "https://raw.githubusercontent.com/argoproj/argo-cd/master/manifests/install.yaml"),
    ("metallb", "native 매니페스트",
     "https://raw.githubusercontent.com/metallb/metallb/main/config/manifests/metallb-native.yaml"),
    ("local-path-provisioner", "배포",
     "https://raw.githubusercontent.com/rancher/local-path-provisioner/master/deploy/local-path-storage.yaml"),
    ("keda", "manager",
     "https://raw.githubusercontent.com/kedacore/keda/main/config/manager/manager.yaml"),
    ("nginxinc/kubernetes-ingress", "deployment",
     "https://raw.githubusercontent.com/nginxinc/kubernetes-ingress/main/deployments/deployment/nginx-ingress.yaml"),
    ("metrics-server", "deployment",
     "https://raw.githubusercontent.com/kubernetes-sigs/metrics-server/master/manifests/base/deployment.yaml"),
    ("metrics-server", "service",
     "https://raw.githubusercontent.com/kubernetes-sigs/metrics-server/master/manifests/base/service.yaml"),
    ("kube-state-metrics", "deployment",
     "https://raw.githubusercontent.com/kubernetes/kube-state-metrics/main/examples/standard/deployment.yaml"),
    ("kube-state-metrics", "service",
     "https://raw.githubusercontent.com/kubernetes/kube-state-metrics/main/examples/standard/service.yaml"),
]

SCHEMA_RULES = {
    "api-version-missing", "api-version-removed", "name-invalid", "namespace-invalid",
    "label-invalid", "containers-empty", "image-missing", "container-name-invalid",
    "selector-empty", "selector-template-mismatch", "replicas-invalid",
    "duplicate-container-name", "duplicate-object",
}


def fetch(url: str, use_cache: bool = True) -> bytes | None:
    CACHE.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha1(url.encode()).hexdigest()[:16] + ".yaml"
    path = CACHE / name
    if path.exists() and use_cache:
        return path.read_bytes()
    try:
        with urllib.request.urlopen(url, timeout=90) as response:
            data = response.read()
    except (urllib.error.URLError, TimeoutError) as exc:
        print(f"  ! 내려받지 못함: {url} — {exc}")
        return None
    path.write_bytes(data)
    return data


def measure_corpus(use_cache: bool = True) -> dict:
    entries = []
    total_docs = 0
    total_bytes = 0
    total_seconds = 0.0
    rule_counter: Counter[str] = Counter()
    severity_counter: Counter[str] = Counter()
    verdict_counter: Counter[str] = Counter()
    kind_counter: Counter[str] = Counter()
    parse_failures: list[dict] = []
    templated: list[str] = []
    for project, label, url in CORPUS:
        data = fetch(url, use_cache)
        if data is None:
            entries.append({"project": project, "label": label, "url": url, "error": "다운로드 실패"})
            continue
        folder = Path(tempfile.mkdtemp(prefix="k8sguard-"))
        path = folder / "manifest.yaml"
        path.write_bytes(data)
        started = time.perf_counter()
        try:
            bundle = load_bundle(path)
            result = audit(bundle)
        except (ValueError, OSError) as exc:
            entries.append({"project": project, "label": label, "url": url, "bytes": len(data),
                            "error": str(exc)})
            continue
        elapsed = time.perf_counter() - started
        total_docs += len(bundle.docs)
        total_bytes += len(data)
        total_seconds += elapsed
        hits = Counter(finding.rule for finding in result.findings)
        rule_counter.update(hits)
        severity_counter.update(finding.severity for finding in result.findings)
        verdict_counter[result.verdict] += 1
        for doc in bundle.docs:
            kind_counter[doc.kind or "?"] += 1
        for info in bundle.files:
            if info.error:
                parse_failures.append({"project": project, "label": label, "error": info.error})
            if info.templated:
                templated.append(f"{project}/{label}")
        entries.append({
            "project": project, "label": label, "url": url, "bytes": len(data),
            "documents": len(bundle.docs),
            "kinds": len({doc.kind for doc in bundle.docs}),
            "workloads": result.stats["workloads"],
            "services": result.stats["services"],
            "score": result.score, "verdict": result.verdict,
            "findings": len(result.findings),
            "top_rules": hits.most_common(6),
            "seconds": round(elapsed, 3),
            "notes": bundle.notes[:3],
        })
    return {
        "entries": entries,
        "files": len([e for e in entries if "documents" in e]),
        "projects": len({e["project"] for e in entries if "documents" in e}),
        "documents": total_docs,
        "megabytes": round(total_bytes / 1048576, 2),
        "seconds": round(total_seconds, 2),
        "kinds": dict(kind_counter.most_common()),
        "rules": dict(rule_counter.most_common()),
        "severities": dict(severity_counter),
        "rules_hit": len(rule_counter),
        "verdicts": dict(verdict_counter),
        "parse_failures": parse_failures,
        "templated": templated,
    }


def crosscheck(use_cache: bool = True) -> dict:
    """우리 스키마 판정 vs kubernetes-validate. 두 도구가 모두 아는 kind 만 센다."""
    try:
        import kubernetes_validate
        from kubernetes_validate.utils import (SchemaNotFoundError, ValidationError,
                                               VersionNotSupportedError)
    except ImportError:
        return {"available": False, "reason": "kubernetes-validate 없음 (pip install kubernetes-validate)"}
    checked = 0
    both = 0
    only_kv = 0
    only_us = 0
    agree_clean = 0
    unknown_kind = 0
    examples: list[dict] = []
    for project, label, url in CORPUS:
        data = fetch(url, use_cache)
        if data is None:
            continue
        folder = Path(tempfile.mkdtemp(prefix="k8sguard-x-"))
        path = folder / "manifest.yaml"
        path.write_bytes(data)
        try:
            bundle = load_bundle(path)
        except (ValueError, OSError):
            continue
        result = audit(bundle)
        for doc in bundle.docs:
            if doc.error or not doc.kind:
                continue
            our_schema = [f for f in result.findings
                          if f.rule in SCHEMA_RULES and f.target == doc.target]
            try:
                kubernetes_validate.validate(doc.body, "1.30.0", strict=False)
                kv_error = None
            except ValidationError as exc:
                kv_error = str(exc)
            except (SchemaNotFoundError, VersionNotSupportedError, KeyError):
                unknown_kind += 1
                continue
            checked += 1
            if kv_error and our_schema:
                both += 1
                if len(examples) < 6:
                    examples.append({"target": doc.target, "kv": kv_error.splitlines()[0][:120],
                                     "ours": our_schema[0].detail[:120]})
            elif kv_error and not our_schema:
                only_kv += 1
                if len(examples) < 6:
                    examples.append({"target": doc.target, "kv": kv_error.splitlines()[0][:120],
                                     "ours": ""})
            elif our_schema and not kv_error:
                only_us += 1
            else:
                agree_clean += 1
    return {
        "available": True, "checked": checked, "both": both, "only_kubernetes_validate": only_kv,
        "only_us": only_us, "agree_clean": agree_clean, "unknown_kind": unknown_kind,
        "examples": examples,
    }


def _sample_bundle(use_cache: bool = True):
    """변이 실험용 — 온라인 부티크(35문서)를 그대로 쓴다."""
    for project, label, url in CORPUS:
        if "microservices-demo" not in project:
            continue
        data = fetch(url, use_cache)
        if data is None:
            return None
        folder = Path(tempfile.mkdtemp(prefix="k8sguard-m-"))
        path = folder / "manifest.yaml"
        path.write_bytes(data)
        return load_bundle(path)
    return None


def _write_docs(docs: list[dict]) -> Path:
    folder = Path(tempfile.mkdtemp(prefix="k8sguard-mut-"))
    (folder / "m.yaml").write_text(
        "\n---\n".join(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True) for doc in docs),
        encoding="utf-8")
    return folder


def _first(docs: list[dict], kind: str, namespace: str = "") -> dict | None:
    for doc in docs:
        if doc.get("kind") != kind:
            continue
        if namespace and (doc.get("metadata") or {}).get("namespace") != namespace:
            continue
        spec = doc.get("spec") or {}
        if kind in ("Deployment", "StatefulSet") and not (
                (spec.get("template") or {}).get("spec", {}).get("containers")):
            continue
        return doc
    return None


def mutations(use_cache: bool = True) -> dict:
    """실제 매니페스트 하나를 변이시켜, 그 변이를 규칙이 잡는지 센다."""
    bundle = _sample_bundle(use_cache)
    if bundle is None:
        return {"available": False, "reason": "표본 매니페스트를 내려받지 못함"}
    base_docs = [copy.deepcopy(doc.body) for doc in bundle.docs if not doc.error]
    base_result = audit(load_bundle(_write_docs(base_docs)))

    def index_deploy(docs):
        for index, doc in enumerate(docs):
            if doc.get("kind") != "Deployment":
                continue
            containers = (((doc.get("spec") or {}).get("template") or {}).get("spec") or {}).get("containers") or []
            if containers:
                return index
        return None

    def index_service(docs, named_target=True):
        deployments = {}
        for doc in docs:
            if doc.get("kind") != "Deployment":
                continue
            labels = (((doc.get("spec") or {}).get("template") or {}).get("metadata") or {}).get("labels") or {}
            ports = (((doc.get("spec") or {}).get("template") or {}).get("spec") or {}).get("containers") or []
            names = {p.get("name") for c in ports for p in (c.get("ports") or []) if p.get("name")}
            deployments[id(doc)] = (labels, names)
        for index, doc in enumerate(docs):
            if doc.get("kind") != "Service":
                continue
            spec = doc.get("spec") or {}
            selector = spec.get("selector") or {}
            ports = spec.get("ports") or []
            if not ports:
                continue
            matched = [value for labels, value in deployments.values()
                       if selector and all(labels.get(k) == v for k, v in selector.items())]
            if not matched:
                continue
            names = set().union(*[names for _labels, names in deployments.values()
                                  if selector and all(_labels.get(k) == v for k, v in selector.items())])
            if named_target and not any(isinstance(p.get("targetPort"), str) and p["targetPort"] in names
                                        for p in ports):
                continue
            return index
        return None

    cases: list[tuple[str, str, list[dict]]] = []

    def add(name: str, rule: str, fn) -> None:
        docs = copy.deepcopy(base_docs)
        fn(docs)
        cases.append((name, rule, docs))

    def deploy_fn(mutator):
        def apply(docs):
            index = index_deploy(docs)
            if index is None:
                return
            spec = docs[index].setdefault("spec", {})
            template = spec.setdefault("template", {})
            pod = template.setdefault("spec", {})
            mutator(spec, template, pod, pod.setdefault("containers", []))
        return apply

    add("readinessProbe 제거", "no-readiness-probe",
        deploy_fn(lambda s, t, p, cs: cs[0].pop("readinessProbe", None)))
    add("이미지 latest", "image-latest",
        deploy_fn(lambda s, t, p, cs: cs[0].__setitem__("image", "nginx:latest")))
    add("resources 제거", "no-resources",
        deploy_fn(lambda s, t, p, cs: [c.pop("resources", None) for c in cs]))
    add("maxUnavailable 100%", "max-unavailable-all",
        deploy_fn(lambda s, t, p, cs: (s.__setitem__("replicas", 3),
                                       s.__setitem__("strategy", {"type": "RollingUpdate",
                                                                 "rollingUpdate": {"maxSurge": 0,
                                                                                   "maxUnavailable": "100%"}}))))
    add("selector 비움", "selector-empty",
        deploy_fn(lambda s, t, p, cs: s.pop("selector", None)))
    add("template 레이블 어긋남", "selector-template-mismatch",
        deploy_fn(lambda s, t, p, cs: t.setdefault("metadata", {}).setdefault("labels", {}).__setitem__("app", "other")))
    add("replicas 1 · maxUnavailable 1", "single-replica-update",
        deploy_fn(lambda s, t, p, cs: (s.__setitem__("replicas", 1),
                                       s.__setitem__("strategy", {"type": "RollingUpdate",
                                                                 "rollingUpdate": {"maxSurge": 0,
                                                                                   "maxUnavailable": 1}}))))
    add("env 에 비밀번호 그대로", "literal-secret",
        deploy_fn(lambda s, t, p, cs: cs[0].__setitem__("env", [{"name": "DB_PASSWORD", "value": "hunter2"}])))
    add("probe 이름 포트 없음", "probe-port-missing",
        deploy_fn(lambda s, t, p, cs: cs[0].__setitem__("readinessProbe", {"httpGet": {"path": "/ready", "port": "metrics"}})))
    add("privileged", "privileged",
        deploy_fn(lambda s, t, p, cs: cs[0].__setitem__("securityContext", {"privileged": True})))
    add("ConfigMap 참조 없음", "configmap-ref-missing",
        deploy_fn(lambda s, t, p, cs: cs[0].__setitem__("env", [{"name": "LOG_LEVEL", "valueFrom": {"configMapKeyRef": {"name": "absent-cfg", "key": "LOG_LEVEL"}}}])))

    def service_selector(docs):
        index = index_service(docs, named_target=False)
        if index is not None:
            docs[index].setdefault("spec", {})["selector"] = {"app": "no-such-app"}

    def service_target_port(docs):
        index = index_service(docs, named_target=False)
        if index is None:
            return
        ports = docs[index].setdefault("spec", {}).setdefault("ports", [])
        if ports:
            ports[0]["targetPort"] = "no-such-port"

    add("Service selector 어긋남", "service-selector-matches-nothing", service_selector)
    add("targetPort 이름 없음", "service-target-port-mismatch", service_target_port)

    results = []
    detected = 0
    for name, rule, docs in cases:
        result = audit(load_bundle(_write_docs(docs)))
        hit = rule in {finding.rule for finding in result.findings}
        detected += hit
        results.append({"mutation": name, "rule": rule, "detected": hit,
                        "score_after": result.score})
    return {
        "available": True, "sample": "GoogleCloudPlatform/microservices-demo",
        "documents": len(base_docs), "baseline_score": base_result.score,
        "cases": len(cases), "detected": detected, "results": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-fetch", action="store_true", help="캐시만 사용")
    args = parser.parse_args(argv)
    use_cache = True
    print("1) 공개 매니페스트 코퍼스…")
    corpus = measure_corpus(use_cache=True)
    if args.no_fetch:
        corpus = {"entries": [], "note": "no-fetch"}
    print(f"   {corpus.get('projects', 0)}개 프로젝트 · {corpus.get('files', 0)}파일 · "
          f"{corpus.get('documents', 0):,}문서 · {corpus.get('megabytes', 0)}MB · "
          f"{corpus.get('seconds', 0)}초")
    print("2) kubernetes-validate 대조…")
    check = crosscheck(use_cache=use_cache)
    if check.get("available"):
        print(f"   {check['checked']}문서 — 둘 다 오류 {check['both']} · "
              f"validate 만 {check['only_kubernetes_validate']} · 우리만 {check['only_us']} · "
              f"둘 다 깨끗 {check['agree_clean']}")
    else:
        print("   건너뜀:", check.get("reason"))
    print("3) 변이 탐지…")
    mutation = mutations(use_cache=use_cache)
    if mutation.get("available"):
        print(f"   {mutation['cases']}개 변이 중 {mutation['detected']}개 탐지 "
              f"(기준 {mutation['baseline_score']}점)")
    else:
        print("   건너뜀:", mutation.get("reason"))
    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "rules": rulebook.count(),
        "corpus": corpus,
        "kubernetes_validate": check,
        "mutations": mutation,
    }
    work = ROOT / "work"
    work.mkdir(exist_ok=True)
    out = work / "measure-report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
