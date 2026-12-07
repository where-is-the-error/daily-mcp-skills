"""docker-compose · Kubernetes 매니페스트 · Dockerfile · GitHub Actions 읽기.

여기서 뽑는 것은 '값'이 아니라 **이 파일이 어떤 키를 요구하는가** 와
**다른 오브젝트의 어떤 키를 가리키는가** 이다.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from .model import CodeNote, Entry, Layer, SecretRef, Usage, COMPOSE, CONFIGMAP, DOCKERFILE, SECRET, WORKFLOW, WORKLOAD
from .code import COMPOSE_VAR_RE

WORKLOAD_KINDS = {"Deployment", "StatefulSet", "DaemonSet", "CronJob", "Job", "Pod", "ReplicaSet"}


class LineLoader(yaml.SafeLoader):
    """매핑마다 `__line__` 을 남기는 SafeLoader (줄 번호를 포기하지 않으려고)."""


def _construct_mapping(loader, node, deep=False):
    mapping = yaml.SafeLoader.construct_mapping(loader, node, deep=deep)
    mapping["__line__"] = node.start_mark.line + 1
    return mapping


LineLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


def load_yaml_all(text: str):
    return [d for d in yaml.load_all(text, Loader=LineLoader) if d is not None]


def _line(d: dict, default: int = 0) -> int:
    return int(d.get("__line__", default)) if isinstance(d, dict) else default


def _secret(value: str | None, key: str) -> bool:
    from .keys import is_placeholder, is_secret_name, looks_like_secret

    if value is None or is_placeholder(value):
        return False
    if "${" in value or value.startswith("$"):
        return False  # 보간·참조는 값이 아니다
    return looks_like_secret(value) or (is_secret_name(key) and len(value) >= 6)


# ---------------------------------------------------------------- compose

def parse_compose(text: str, path: str) -> tuple[Layer, list[Usage]]:
    layer = Layer(name=Path(path).name, kind=COMPOSE, path=path)
    usages: list[Usage] = []
    try:
        docs = load_yaml_all(text)
    except yaml.YAMLError:
        layer.meta["parse_error"] = True
        return layer, usages
    services = {}
    for doc in docs:
        if isinstance(doc, dict) and isinstance(doc.get("services"), dict):
            services.update(doc["services"])
    for svc, spec in services.items():
        if not isinstance(spec, dict):
            continue
        env = spec.get("environment", {})
        if isinstance(env, dict):
            pairs = [(k, v, _line(env)) for k, v in env.items()
                     if not str(k).startswith("__")
                     and not (isinstance(v, str) and v.strip().startswith("${") and v.strip().endswith("}"))]
        else:
            pairs = []
            for item in env or []:
                s = str(item)
                if "=" in s:
                    k, v = s.split("=", 1)
                    if v.strip().startswith("${") and v.strip().endswith("}"):
                        continue  # 순수 보간은 선언이 아니라 참조다
                    pairs.append((k.strip(), v, 0))
                else:
                    pairs.append((s.strip(), None, 0))
        for k, v, line in pairs:
            e = Entry(key=str(k), value=None if v is None else str(v), line=line, service=svc)
            if v is None:
                e.flags.add("no-value")
            if v is not None and _secret(str(v), str(k)):
                e.flags.add("secret-value")
            layer.entries.append(e)
        env_file = spec.get("env_file")
        files = [env_file] if isinstance(env_file, str) else list(env_file or [])
        layer.meta.setdefault("env_files", []).extend(
            {"service": svc, "file": str(f)} for f in files if f)
        build = spec.get("build")
        if isinstance(build, dict) and isinstance(build.get("args"), dict):
            for k, v in build["args"].items():
                if str(k).startswith("__"):
                    continue
                e = Entry(key=str(k), value=None if v is None else str(v), line=_line(build), service=svc)
                e.flags.add("build-arg")
                if _secret(None if v is None else str(v), str(k)):
                    e.flags.add("secret-value")
                layer.entries.append(e)
    for lineno, line in enumerate(text.splitlines(), 1):
        for m in COMPOSE_VAR_RE.finditer(line):
            key = m.group("key")
            raw = m.group(0)
            access = "hard" if ":?" in raw else "default"
            usages.append(Usage(key=key, path=path, line=lineno, language="compose",
                                access=access, default=m.group("default"),
                                scope="top", snippet=line.strip()[:160]))
    return layer, usages


# ---------------------------------------------------------------- kubernetes

def parse_k8s(text: str, path: str) -> tuple[list[Layer], list[SecretRef], list[Usage]]:
    layers: list[Layer] = []
    refs: list[SecretRef] = []
    usages: list[Usage] = []
    try:
        docs = load_yaml_all(text)
    except yaml.YAMLError:
        return layers, refs, usages
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        kind = str(doc.get("kind", ""))
        meta = doc.get("metadata") or {}
        name = str(meta.get("name", ""))
        if kind == "ConfigMap":
            layer = Layer(name=f"ConfigMap/{name}", kind=CONFIGMAP, path=path)
            layer.meta["object"] = name
            data = doc.get("data") or {}
            for k, v in data.items():
                if str(k).startswith("__"):
                    continue
                e = Entry(key=str(k), value=None if v is None else str(v), line=_line(data))
                if _secret(None if v is None else str(v), str(k)):
                    e.flags.add("secret-value")
                layer.entries.append(e)
            layers.append(layer)
        elif kind == "Secret":
            layer = Layer(name=f"Secret/{name}", kind=SECRET, path=path)
            layer.meta["object"] = name
            for field in ("data", "stringData"):
                data = doc.get(field) or {}
                for k, v in data.items():
                    if str(k).startswith("__"):
                        continue
                    e = Entry(key=str(k), value=None if v is None else str(v), line=_line(data))
                    e.source = field
                    if field == "stringData":
                        e.flags.add("stringdata")
                    layer.entries.append(e)
            layers.append(layer)
        elif kind in WORKLOAD_KINDS:
            spec = doc.get("spec") or {}
            template = spec.get("template") or {}
            pod = template.get("spec") or spec if kind == "Pod" else (template.get("spec") or {})
            containers = (pod.get("containers") or []) + (pod.get("initContainers") or [])
            for c in containers:
                cname = str(c.get("name", ""))
                layer = Layer(name=f"{kind}/{name}/{cname}", kind=WORKLOAD, path=path)
                layer.meta["object"] = name
                for item in c.get("env") or []:
                    if not isinstance(item, dict):
                        continue
                    key = str(item.get("name", ""))
                    line = _line(item)
                    if "value" in item:
                        v = item.get("value")
                        e = Entry(key=key, value=None if v is None else str(v), line=line, service=cname)
                        if _secret(None if v is None else str(v), key):
                            e.flags.add("secret-value")
                        layer.entries.append(e)
                    for from_field, ref_kind in (("secretKeyRef", "secret"), ("configMapKeyRef", "configmap")):
                        frm = item.get("valueFrom") or {}
                        ref = frm.get(from_field) if isinstance(frm, dict) else None
                        if isinstance(ref, dict):
                            refs.append(SecretRef(kind=ref_kind, name=str(ref.get("name", "")),
                                                  key=str(ref.get("key", "")), env=key,
                                                  service=cname, path=path, line=line))
                for src in c.get("envFrom") or []:
                    if not isinstance(src, dict):
                        continue
                    for field, ref_kind in (("secretRef", "secret"), ("configMapRef", "configmap")):
                        ref = src.get(field)
                        if isinstance(ref, dict):
                            refs.append(SecretRef(kind=ref_kind, name=str(ref.get("name", "")),
                                                  service=cname, path=path, line=_line(src)))
                for blob in (c.get("command") or []) + (c.get("args") or []):
                    for m in COMPOSE_VAR_RE.finditer(str(blob)) or []:
                        usages.append(Usage(key=m.group("key"), path=path, line=_line(c),
                                            language="shell", scope="top"))
                layers.append(layer)
    return layers, refs, usages


# ---------------------------------------------------------------- Dockerfile

def parse_dockerfile(text: str, path: str) -> Layer:
    layer = Layer(name=Path(path).name, kind=DOCKERFILE, path=path)
    for lineno, line in enumerate(text.splitlines(), 1):
        m = re.match(r"^\s*(?P<kw>ENV|ARG)\s+(?P<body>.+)$", line, re.I)
        if not m:
            continue
        body = m.group("body").strip()
        pairs = []
        if "=" in body:
            for part in re.findall(r"([A-Za-z_][A-Za-z0-9_]*)=(?:\"([^\"]*)\"|'([^']*)'|(\S*))", body):
                pairs.append((part[0], part[1] or part[2] or part[3] or ""))
        elif m.group("kw").upper() == "ENV":
            bits = body.split(None, 1)
            pairs.append((bits[0], bits[1] if len(bits) > 1 else ""))
        for k, v in pairs:
            e = Entry(key=k, value=v, line=lineno)
            if m.group("kw").upper() == "ARG":
                e.flags.add("build-arg")
            if _secret(v, k):
                e.flags.add("secret-value")
            layer.entries.append(e)
    return layer


# ---------------------------------------------------------------- GitHub Actions

SECRET_EXPR_RE = re.compile(r"\$\{\{\s*secrets\.([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")


def parse_workflow(text: str, path: str) -> tuple[Layer, list[CodeNote]]:
    layer = Layer(name=Path(path).name, kind=WORKFLOW, path=path)
    notes: list[CodeNote] = []
    try:
        docs = load_yaml_all(text)
    except yaml.YAMLError:
        layer.meta["parse_error"] = True
        return layer, notes
    def walk(node, line_hint=0):
        if isinstance(node, dict):
            for k, v in node.items():
                if k == "env" and isinstance(v, dict):
                    for ek, ev in v.items():
                        if str(ek).startswith("__"):
                            continue
                        e = Entry(key=str(ek), value=None if ev is None else str(ev), line=_line(v))
                        if _secret(None if ev is None else str(ev), str(ek)):
                            e.flags.add("secret-value")
                        layer.entries.append(e)
                else:
                    walk(v, _line(node) or line_hint)
        elif isinstance(node, list):
            for item in node:
                walk(item, line_hint)
    for doc in docs:
        walk(doc)
    for lineno, line in enumerate(text.splitlines(), 1):
        for m in SECRET_EXPR_RE.finditer(line):
            layer.meta.setdefault("secret_expressions", set()).add(m.group(1))
        if re.search(r"\becho\b.*(\$\{\{\s*secrets\.|\$\{?[A-Za-z_]*TOKEN|\$\{?[A-Za-z_]*SECRET)", line):
            notes.append(CodeNote(kind="echo", path=path, line=lineno, language="workflow",
                                  snippet=line.strip()[:160]))
    return layer, notes


# ---------------------------------------------------------------- .gitignore

def parse_gitignore(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        out.append(s)
    return out


def gitignore_covers(patterns: list[str], filename: str) -> bool:
    """`.env` 종류 파일이 무시되는지 — 부정 패턴(!)이 있으면 '덮인다'고 하지 않는다."""
    ignored = False
    name = Path(filename).name
    for p in patterns:
        neg = p.startswith("!")
        core = p[1:] if neg else p
        core = core.lstrip("/")
        if core.endswith("/"):
            continue
        match = False
        if core in {".env", ".env*", "*.env", "*"}:
            match = core == "*" or name == ".env" or name.startswith(".env") or name.endswith(".env")
        elif core.startswith("*."):
            match = name.endswith(core[1:])
        elif core.startswith(".env"):
            match = name == core or (core.endswith("*") and name.startswith(core[:-1]))
        elif "/" in core:
            match = filename.endswith(core)
        if match:
            ignored = not neg
    return ignored
