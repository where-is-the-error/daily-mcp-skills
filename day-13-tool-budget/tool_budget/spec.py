"""스펙 읽기 — OpenAPI 3.0 · 3.1 · Swagger 2.0 을 조작 목록으로 편다.

읽는 것: 경로·메서드·operationId·요약·설명·태그·파라미터·요청 본문·응답 스키마·보안·deprecated.
읽지 못한 것은 조용히 버리지 않고 warnings 에 적는다 (외부 $ref, 순환 $ref, 해석 못 한 형식).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable

from .types import Body, Operation, Param, Response, Shield

MAX_DEPTH = 8
MAX_NODES = 6000


class SpecError(ValueError):
    """스펙으로 읽을 수 없을 때."""


_HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")


class Resolver:
    def __init__(self, root: dict) -> None:
        self.root = root
        self.warnings: list[str] = []
        self.nodes = 0

    # ---------------------------------------------------------------- refs
    def follow(self, node: Any, depth: int = 0, seen: tuple[str, ...] = ()) -> Any:
        if depth > MAX_DEPTH:
            if "깊이" not in " ".join(self.warnings[-3:]):
                self.warnings.append(f"$ref 깊이 {MAX_DEPTH} 를 넘어 잘랐습니다 — 그 아래는 검사하지 않습니다.")
            return {}
        if not isinstance(node, dict):
            return node
        ref = node.get("$ref")
        if not isinstance(ref, str):
            return node
        if not ref.startswith("#/"):
            self.warnings.append(f"외부 $ref 는 읽지 않습니다: {ref}")
            return {k: v for k, v in node.items() if k != "$ref"}
        if ref in seen:
            self.warnings.append(f"순환 $ref 를 잘랐습니다: {ref}")
            return {}
        target: Any = self.root
        for part in ref[2:].split("/"):
            part = part.replace("~1", "/").replace("~0", "~")
            if not isinstance(target, dict) or part not in target:
                self.warnings.append(f"$ref 대상을 찾지 못했습니다: {ref}")
                return {}
            target = target[part]
        merged = self.follow(target, depth + 1, seen + (ref,))
        if not isinstance(merged, dict):
            return merged
        siblings = {k: v for k, v in node.items() if k != "$ref"}
        if siblings:
            out = dict(merged)
            out.update({k: self.follow(v, depth + 1, seen + (ref,)) for k, v in siblings.items()})
            return out
        return merged

    def schema(self, node: Any, depth: int = 0, seen: tuple[str, ...] = ()) -> dict:
        """$ref 를 풀고 allOf 를 합친 스키마. 스키마 하나당 노드 수 상한을 넘으면 잘라낸다."""
        if depth == 0:
            self.nodes = 0
        self.nodes += 1
        if self.nodes > MAX_NODES:
            if not any("노드 상한" in w for w in self.warnings):
                self.warnings.append(f"스키마 노드 상한 {MAX_NODES}개를 넘어 일부를 잘랐습니다 — 그 아래는 검사하지 않습니다.")
            return {}
        ref = node.get("$ref") if isinstance(node, dict) else None
        child_seen = seen + (ref,) if isinstance(ref, str) else seen
        resolved = self.follow(node, depth, seen)
        if not isinstance(resolved, dict):
            return {}
        out: dict = {}
        # allOf: 속성·필수·타입을 합친다
        if isinstance(resolved.get("allOf"), list):
            merged_props: dict = {}
            merged_required: list[str] = []
            merged_type = resolved.get("type")
            merged_desc = resolved.get("description")
            for part in resolved["allOf"]:
                sub = self.schema(part, depth + 1, child_seen)
                merged_props.update(sub.get("properties") or {})
                for name in sub.get("required") or []:
                    if name not in merged_required:
                        merged_required.append(name)
                merged_type = merged_type or sub.get("type")
                merged_desc = merged_desc or sub.get("description")
            out.update({k: v for k, v in resolved.items() if k != "allOf"})
            if merged_props:
                out["properties"] = merged_props
            if merged_required:
                out["required"] = merged_required
            if merged_type:
                out["type"] = merged_type
            if merged_desc:
                out["description"] = merged_desc
            resolved = out
        for key in ("oneOf", "anyOf"):
            if isinstance(resolved.get(key), list):
                resolved[key] = [self.schema(part, depth + 1, child_seen) for part in resolved[key][:8]]
        for key in ("properties",):
            if isinstance(resolved.get(key), dict):
                resolved[key] = {
                    name: self.schema(sub, depth + 1, child_seen)
                    for name, sub in list(resolved[key].items())[:80]
                }
        for key in ("items", "additionalProperties", "not"):
            if isinstance(resolved.get(key), dict):
                resolved[key] = self.schema(resolved[key], depth + 1, child_seen)
        return resolved


def parse(text: str) -> dict:
    """JSON 우선, 아니면 YAML. dict 가 아니면 SpecError."""
    stripped = text.lstrip()
    if not stripped:
        raise SpecError("빈 스펙입니다.")
    if stripped[0] in "{[":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise SpecError(f"JSON 을 읽지 못했습니다: {exc}") from exc
    else:
        try:
            import yaml  # type: ignore
        except Exception as exc:  # pragma: no cover - PyYAML 은 환경에 있다
            raise SpecError("YAML 스펙을 읽으려면 PyYAML 이 필요합니다.") from exc
        try:
            data = yaml.safe_load(text)
        except Exception as exc:
            raise SpecError(f"YAML 을 읽지 못했습니다: {exc}") from exc
    if not isinstance(data, dict):
        raise SpecError("스펙의 최상위가 객체가 아닙니다.")
    return data


def flavor_of(data: dict) -> str:
    if "openapi" in data:
        version = str(data.get("openapi", ""))
        return f"openapi {version}".strip() if version else "openapi"
    if "swagger" in data:
        return f"swagger {data.get('swagger')}".strip()
    if "paths" in data:
        return "unknown (paths 만 있음)"
    return "unknown"


def snake(value: str) -> str:
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", value)
    value = re.sub(r"[^0-9A-Za-z가-힣]+", "_", value)
    return re.sub(r"_+", "_", value).strip("_").lower()


def derive_name(method: str, path: str, operation_id: str) -> str:
    if operation_id.strip():
        return snake(operation_id)
    parts = [p for p in re.split(r"[/{}]+", path) if p]
    tail = "_".join(parts)
    return snake(f"{method}_{tail}")


def _deep(node: Any, depth: int = 0) -> int:
    if depth > 6 or not isinstance(node, dict):
        return depth
    best = depth
    if isinstance(node.get("properties"), dict):
        for value in list(node["properties"].values())[:20]:
            best = max(best, _deep(value, depth + 1))
    if isinstance(node.get("items"), dict):
        best = max(best, _deep(node["items"], depth))
    return best


def _type_of(schema: dict) -> str:
    kind = schema.get("type")
    if isinstance(kind, list):
        return "|".join(str(k) for k in kind)
    if kind:
        return str(kind)
    if "oneOf" in schema or "anyOf" in schema:
        return "oneOf"
    if "allOf" in schema:
        return "allOf"
    if "properties" in schema:
        return "object"
    if "items" in schema:
        return "array"
    return "unknown"


def _params_from_schema(schema: dict, location: str, resolver: Resolver, prefix: str = "") -> list[Param]:
    out: list[Param] = []
    props = schema.get("properties")
    if not isinstance(props, dict):
        return out
    required = [r for r in (schema.get("required") or []) if isinstance(r, str)]
    for name, raw in list(props.items())[:80]:
        sub = resolver.schema(raw)
        enum = sub.get("enum")
        out.append(
            Param(
                name=f"{prefix}{name}",
                location=location,
                required=name in required,
                type=_type_of(sub),
                description=str(sub.get("description") or ""),
                enum=tuple(str(v) for v in enum) if isinstance(enum, list) else (),
                default=sub.get("default"),
                has_default="default" in sub,
                depth=_deep(sub),
                raw=sub,
            )
        )
    return out


def _param(spec: dict, resolver: Resolver) -> Param | None:
    if not isinstance(spec, dict):
        return None
    spec = resolver.follow(spec)
    if not isinstance(spec, dict):
        return None
    name = str(spec.get("name") or "")
    if not name:
        return None
    schema = spec.get("schema") if isinstance(spec.get("schema"), dict) else spec
    resolved = resolver.schema(schema)
    enum = resolved.get("enum") if isinstance(resolved.get("enum"), list) else spec.get("enum")
    description = str(spec.get("description") or resolved.get("description") or "")
    return Param(
        name=name,
        location=str(spec.get("in") or "query"),
        required=bool(spec.get("required")),
        type=_type_of(resolved),
        description=description,
        enum=tuple(str(v) for v in enum) if isinstance(enum, list) else (),
        default=resolved.get("default", spec.get("default")),
        has_default="default" in resolved or "default" in spec,
        depth=_deep(resolved),
        raw=resolved,
    )


def _body_v3(operation: dict, resolver: Resolver) -> Body | None:
    body = operation.get("requestBody")
    if not isinstance(body, dict):
        return None
    body = resolver.follow(body)
    content = body.get("content") if isinstance(body.get("content"), dict) else {}
    content_type, media = "", {}
    for key in ("application/json", "application/*+json", "application/x-www-form-urlencoded", "multipart/form-data"):
        if key in content and isinstance(content[key], dict):
            content_type, media = key, content[key]
            break
    if not content_type and content:
        content_type = next(iter(content))
        media = content[content_type] if isinstance(content[content_type], dict) else {}
    schema = resolver.schema(media.get("schema") or {}) if isinstance(media, dict) else {}
    return Body(
        required=bool(body.get("required")),
        content_type=content_type,
        schema=schema,
        description=str(body.get("description") or ""),
        properties=tuple(_params_from_schema(schema, "body", resolver)),
        depth=_deep(schema),
    )


def _body_v2(operation: dict, params: Iterable[dict], resolver: Resolver) -> Body | None:
    for spec in params:
        if isinstance(spec, dict):
            spec = resolver.follow(spec)
        if isinstance(spec, dict) and spec.get("in") == "body":
            schema = resolver.schema(spec.get("schema") or {})
            return Body(
                required=bool(spec.get("required")),
                content_type="application/json",
                schema=schema,
                description=str(spec.get("description") or ""),
                properties=tuple(_params_from_schema(schema, "body", resolver)),
                depth=_deep(schema),
            )
    return None


def _responses_v3(operation: dict, resolver: Resolver) -> tuple[Response, ...]:
    out: list[Response] = []
    raw = operation.get("responses")
    if not isinstance(raw, dict):
        return ()
    for status, item in list(raw.items())[:40]:
        item = resolver.follow(item)
        if not isinstance(item, dict):
            continue
        content = item.get("content") if isinstance(item.get("content"), dict) else {}
        schema = None
        content_type = ""
        for key in ("application/json", "application/*+json", "text/plain"):
            if key in content and isinstance(content[key], dict):
                schema = resolver.schema(content[key].get("schema") or {})
                content_type = key
                break
        if schema is None and content:
            first = next(iter(content))
            media = content[first] if isinstance(content[first], dict) else {}
            schema = resolver.schema(media.get("schema") or {}) if media else None
            content_type = first
        out.append(Response(status=str(status), description=str(item.get("description") or ""),
                            schema=schema, content_type=content_type))
    return tuple(out)


def _responses_v2(operation: dict, resolver: Resolver) -> tuple[Response, ...]:
    out: list[Response] = []
    raw = operation.get("responses")
    if not isinstance(raw, dict):
        return ()
    for status, item in list(raw.items())[:40]:
        item = resolver.follow(item)
        if not isinstance(item, dict):
            continue
        schema = item.get("schema")
        out.append(Response(status=str(status), description=str(item.get("description") or ""),
                            schema=resolver.schema(schema) if isinstance(schema, dict) else None,
                            content_type="application/json"))
    return tuple(out)


def load(text: str, source: str = "") -> Shield:
    """스펙 문자열 → Shield. 읽지 못한 것은 warnings 에 남긴다."""
    data = parse(text)
    resolver = Resolver(data)
    flavor = flavor_of(data)
    paths = data.get("paths")
    if not isinstance(paths, dict):
        raise SpecError("paths 가 없습니다 — 조작 목록을 만들 수 없습니다.")

    global_security = _security_of(data.get("security"))
    operations: list[Operation] = []
    for path, item in paths.items():
        if not isinstance(item, dict):
            continue
        item = resolver.follow(item)
        path_params = item.get("parameters") if isinstance(item.get("parameters"), list) else []
        for method in _HTTP_METHODS:
            operation = item.get(method)
            if not isinstance(operation, dict):
                continue
            operation = resolver.follow(operation)
            raw_params = list(path_params) + list(operation.get("parameters") or [])
            params: list[Param] = []
            for spec in raw_params[:200]:
                parsed = _param(spec, resolver)
                if parsed is not None:
                    params.append(parsed)
            if flavor.startswith("swagger"):
                body = _body_v2(operation, raw_params, resolver)
                responses = _responses_v2(operation, resolver)
            else:
                body = _body_v3(operation, resolver)
                responses = _responses_v3(operation, resolver)
            operation_id = str(operation.get("operationId") or "")
            operations.append(
                Operation(
                    method=method,
                    path=str(path),
                    operation_id=derive_name(method, str(path), operation_id),
                    summary=str(operation.get("summary") or ""),
                    description=str(operation.get("description") or ""),
                    tags=tuple(str(t) for t in (operation.get("tags") or []) if str(t).strip()),
                    params=tuple(params),
                    body=body,
                    responses=responses,
                    security=_security_of(operation.get("security")) or global_security,
                    deprecated=bool(operation.get("deprecated")),
                    source=source,
                )
            )
    if not operations:
        raise SpecError("조작이 0개입니다 — 경로 아래에 메서드가 없습니다.")

    schemes = data.get("components", {}).get("securitySchemes") if isinstance(data.get("components"), dict) else None
    if not isinstance(schemes, dict):
        schemes = data.get("securityDefinitions") if isinstance(data.get("securityDefinitions"), dict) else {}
    servers = data.get("servers") if isinstance(data.get("servers"), list) else []
    server_urls = [str(s.get("url")) for s in servers if isinstance(s, dict) and s.get("url")]
    if not server_urls and data.get("host"):
        server_urls = [f"{data.get('schemes', ['https'])[0] if isinstance(data.get('schemes'), list) else 'https'}://{data.get('host')}{data.get('basePath') or ''}"]

    return Shield(
        title=str((data.get("info") or {}).get("title") or "") if isinstance(data.get("info"), dict) else "",
        version=str((data.get("info") or {}).get("version") or "") if isinstance(data.get("info"), dict) else "",
        flavor=flavor,
        operations=tuple(operations),
        security_schemes=tuple(str(k) for k in schemes.keys()),
        servers=tuple(server_urls),
        source=source,
        warnings=tuple(_unique_warnings(resolver.warnings)),
        raw=data,
    )


def load_path(path: str | Path) -> Shield:
    path = Path(path)
    return load(path.read_text(encoding="utf-8"), source=path.name)


def _security_of(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    out: list[str] = []
    for item in value:
        if isinstance(item, dict):
            out.extend(str(k) for k in item.keys())
    return tuple(dict.fromkeys(out))


def _unique_warnings(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        short = item.split(":")[0]
        if short in seen:
            continue
        seen.add(short)
        out.append(item)
    return out[:12]
