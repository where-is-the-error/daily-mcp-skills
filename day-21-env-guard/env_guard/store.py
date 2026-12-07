"""비밀 저장소의 '키 이름 목록' 읽기 — 값은 받지 않는다.

Infisical MCP 와 Vault MCP 에서 가져온 태도: 비밀은 (환경·폴더·경로)로 주소가 정해지고,
도구는 그 주소의 **이름**을 다룬다. 값은 도구 밖에 둔다. 그래서 이 파서는
값이 섞여 들어오면 **읽기를 거부**하고 그 사실을 보고한다.
"""

from __future__ import annotations

import json
from pathlib import Path

from .model import Entry, Layer, STORE

HEADER_RE = None


def parse_store(text: str, path: str = "store.json") -> Layer:
    layer = Layer(name=Path(path).name, kind=STORE, path=path)
    stripped = text.strip()
    if not stripped:
        return layer
    if stripped[0] in "{[":
        return _parse_json(stripped, layer)
    return _parse_text(text, layer)


def _parse_json(text: str, layer: Layer) -> Layer:
    try:
        doc = json.loads(text)
    except json.JSONDecodeError:
        layer.meta["parse_error"] = True
        return layer
    docs = doc if isinstance(doc, list) else [doc]
    for d in docs:
        if not isinstance(d, dict):
            continue
        source = str(d.get("source") or d.get("provider") or "")
        environment = str(d.get("environment") or d.get("env") or "")
        folder = str(d.get("folder") or d.get("path") or "")
        layer.meta.setdefault("sources", []).append(
            {"source": source, "environment": environment, "folder": folder})
        keys = d.get("keys") or d.get("secrets") or []
        if isinstance(keys, dict):
            keys = [{"key": k, "value": v} for k, v in keys.items()]
        for item in keys:
            if isinstance(item, str):
                layer.entries.append(Entry(key=item, line=0))
                continue
            if not isinstance(item, dict):
                continue
            key = item.get("key") or item.get("name") or item.get("secretKey")
            if not key:
                continue
            e = Entry(key=str(key), line=0,
                      service=str(item.get("environment") or environment),
                      source=str(item.get("folder") or folder))
            for field in ("value", "secretValue", "plainText"):
                if field in item and str(item.get(field) or "") != "":
                    layer.meta["has_values"] = True
                    e.flags.add("has-value")
            layer.entries.append(e)
    return layer


def _parse_text(text: str, layer: Layer) -> Layer:
    meta: dict[str, str] = {}
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("#"):
            body = s.lstrip("#").strip()
            for part in body.replace(",", " ").split():
                if "=" in part:
                    k, v = part.split("=", 1)
                    meta[k.strip().lower()] = v.strip()
                elif part.lower() in {"infisical", "vault", "doppler", "aws-secrets-manager"}:
                    meta["source"] = part.lower()
                elif part.startswith("/"):
                    meta["folder"] = part
            continue
        if "=" in s:
            key, value = s.split("=", 1)
            e = Entry(key=key.strip(), value=value.strip() or None, line=0)
            if value.strip():
                e.flags.add("has-value")
                layer.meta["has_values"] = True
            layer.entries.append(e)
            continue
        if s.isupper() or all(c.isalnum() or c in "_" for c in s):
            layer.entries.append(Entry(key=s, line=0))
    if meta:
        layer.meta["sources"] = [{"source": meta.get("source", ""),
                                  "environment": meta.get("environment", meta.get("env", "")),
                                  "folder": meta.get("folder", meta.get("path", ""))}]
    return layer


def strip_values(layer: Layer) -> Layer:
    """값을 들고 있으면 지운다 — 보고서에 값이 나가지 않도록."""
    for e in layer.entries:
        e.value = None
    return layer


def store_environments(layer: Layer) -> set[str]:
    envs = set()
    for e in layer.entries:
        if e.service:
            envs.add(e.service)
    for src in layer.meta.get("sources") or []:
        if src.get("environment"):
            envs.add(str(src["environment"]))
    return envs
