"""ProtoJSON·MCP 표면 — 메시지를 JSON Schema 로, RPC 를 MCP 툴로 투영한다.

실제 네트워크·런타임 없이 스키마만 만든다. ProtoJSON 규칙(64비트 정수=문자열,
bytes=base64, enum=이름 문자열, Timestamp=RFC 3339 문자열, oneof=평평한 필드)을 따른다.
"""

from __future__ import annotations

import re
from typing import Any

from .lint import to_snake
from .model import (
    DURATION, EMPTY, FIELD_MASK, FLOAT_TYPES, INT32_TYPES, INT64_TYPES, INT_TYPES, OPERATION,
    SCALAR_SET, TIMESTAMP, Field, Message, Model,
)

SCALAR_SCHEMA: dict[str, dict] = {
    "double": {"type": "number"},
    "float": {"type": "number"},
    "int32": {"type": "integer", "format": "int32"},
    "uint32": {"type": "integer", "format": "int32"},
    "sint32": {"type": "integer", "format": "int32"},
    "fixed32": {"type": "integer", "format": "int32"},
    "sfixed32": {"type": "integer", "format": "int32"},
    "int64": {"type": "string", "format": "int64"},
    "uint64": {"type": "string", "format": "uint64"},
    "sint64": {"type": "string", "format": "int64"},
    "fixed64": {"type": "string", "format": "uint64"},
    "sfixed64": {"type": "string", "format": "int64"},
    "bool": {"type": "boolean"},
    "string": {"type": "string"},
    "bytes": {"type": "string", "contentEncoding": "base64"},
}

WKT_SCHEMA: dict[str, dict] = {
    TIMESTAMP: {"type": "string", "format": "date-time"},
    DURATION: {"type": "string", "pattern": r"^-?[0-9]+(\.[0-9]+)?s$"},
    FIELD_MASK: {"type": "string"},
    EMPTY: {"type": "object"},
}


def _ref_name(fq: str) -> str:
    return fq


def _defs_key(fq: str) -> str:
    return "#/$defs/" + fq.replace("~", "~0").replace("/", "~1")


def _field_item_schema(model: Model, fld: Field, defs: dict[str, Any], seen: set[str]) -> dict:
    if fld.resolved_kind == "scalar":
        return dict(SCALAR_SCHEMA.get(fld.resolved_type or "", {}))
    if fld.resolved_kind == "enum":
        en = model.enums.get(fld.resolved_type or "")
        if en is None:
            return {"type": "string"}
        return {"type": "string", "enum": [v.name for v in en.values]}
    if fld.resolved_kind == "message":
        fq = fld.resolved_type or ""
        if fq in WKT_SCHEMA:
            return dict(WKT_SCHEMA[fq])
        if fq.startswith("google."):
            return {"type": "object"}
        if fq in model.messages:
            _register_def(model, fq, defs, seen)
            return {"$ref": _defs_key(fq)}
    return {}


def _register_def(model: Model, fq: str, defs: dict[str, Any], seen: set[str]) -> None:
    if fq in defs or fq in seen:
        return
    msg = model.messages.get(fq)
    if msg is None:
        return
    seen.add(fq)
    defs[fq] = _message_object(model, msg, defs, seen)


def _message_object(model: Model, msg: Message, defs: dict[str, Any], seen: set[str]) -> dict:
    props: dict[str, Any] = {}
    required: list[str] = []
    oneofs: dict[str, list[str]] = {}
    for fld in msg.fields:
        if fld.resolved_kind == "group":
            continue
        schema = _field_item_schema(model, fld, defs, seen)
        if fld.label == "repeated":
            schema = {"type": "array", "items": schema}
        elif fld.is_map:
            value_schema = {"type": "string"}
            if fld.map_value_kind == "scalar":
                value_schema = dict(SCALAR_SCHEMA.get(fld.map_value_type or "", {"type": "string"}))
            elif fld.map_value_kind == "enum":
                en = model.enums.get(fld.map_value_type or "")
                value_schema = {"type": "string", "enum": [v.name for v in en.values]} if en else {"type": "string"}
            elif fld.map_value_kind == "message" and fld.map_value_type in model.messages:
                _register_def(model, fld.map_value_type or "", defs, seen)
                value_schema = {"$ref": _defs_key(fld.map_value_type or "")}
            schema = {"type": "object", "additionalProperties": value_schema}
        if fld.comment:
            schema = {**schema, "description": fld.comment.splitlines()[0]}
        props[fld.json_name] = schema
        if fld.label == "required" or "REQUIRED" in fld.field_behaviors():
            if fld.json_name not in required:
                required.append(fld.json_name)
        if fld.oneof:
            oneofs.setdefault(fld.oneof, []).append(fld.json_name)
    out: dict[str, Any] = {"type": "object", "properties": props}
    if required:
        out["required"] = required
    if oneofs:
        out["x-proto-oneof"] = oneofs
    if msg.comment:
        out["description"] = msg.comment.splitlines()[0]
    out["additionalProperties"] = False
    return out


def message_schema(model: Model, message: Message) -> dict:
    defs: dict[str, Any] = {}
    body = _message_object(model, message, defs, set())
    out: dict[str, Any] = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": message.fq_name,
        **body,
    }
    if defs:
        out["$defs"] = defs
    return out


def schema_by_name(model: Model, name: str) -> dict:
    msg = model.message(name)
    if msg is None:
        raise KeyError(f"메시지를 찾을 수 없습니다: {name}")
    return message_schema(model, msg)


def _annotations(method_name: str) -> dict:
    read = method_name.startswith(("Get", "List", "BatchGet"))
    destructive = method_name.startswith(("Delete", "Remove", "Purge", "Destroy")) or "Delete" in method_name
    idempotent = read or destructive
    out: dict[str, bool] = {}
    if read:
        out["readOnlyHint"] = True
    if destructive:
        out["destructiveHint"] = True
    if idempotent:
        out["idempotentHint"] = True
    out["openWorldHint"] = False
    return out


def mcp_tools(model: Model) -> list[dict]:
    tools: list[dict] = []
    for svc in sorted(model.services.values(), key=lambda s: s.fq_name):
        for m in svc.methods:
            if m.client_streaming or m.server_streaming:
                continue
            req = model.messages.get(m.input_fq or "")
            schema = message_schema(model, req) if req is not None else {"type": "object"}
            desc = m.comment.splitlines()[0] if m.comment else ""
            tools.append({
                "name": to_snake(m.name),
                "description": desc,
                "service": svc.fq_name,
                "method": m.name,
                "inputSchema": schema,
                "annotations": _annotations(m.name),
            })
    tools.sort(key=lambda t: (t["service"], t["name"]))
    return tools


def surface_summary(model: Model) -> dict:
    tools = mcp_tools(model)
    skipped = sum(1 for s in model.services.values() for m in s.methods
                  if m.client_streaming or m.server_streaming)
    names = [t["name"] for t in tools]
    collisions = sorted({n for n in names if names.count(n) > 1})
    return {"tools": len(tools), "streaming_skipped": skipped, "collisions": collisions,
            "messages_with_json": len(model.messages)}
