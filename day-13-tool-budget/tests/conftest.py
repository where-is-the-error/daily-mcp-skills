"""테스트 도우미 — 스펙을 짧게 만들고, 규칙 하나만 걸어 본다."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tool_budget import check, plan, rules, spec
from tool_budget.store import STORE

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


@pytest.fixture(autouse=True)
def clean_store():
    STORE.clear()
    yield
    STORE.clear()


@pytest.fixture
def bloated_text() -> str:
    return (EXAMPLES / "bloated.json").read_text(encoding="utf-8")


@pytest.fixture
def clean_text() -> str:
    return (EXAMPLES / "clean.json").read_text(encoding="utf-8")


def param(name: str, where: str = "query", *, required: bool = False, type: str = "string",
          desc: str = "", **schema) -> dict:
    out = {"name": name, "in": where, "required": required,
           "schema": {"type": type, **schema}}
    if desc:
        out["description"] = desc
    return out


def response(status: str = "200", schema: dict | None = None, desc: str = "ok") -> dict:
    item: dict = {"description": desc}
    if schema is not None:
        item["content"] = {"application/json": {"schema": schema}}
    return item


def operation(opid: str, summary: str = "", *, tags: tuple[str, ...] = ("items",),
              params: list | None = None, body: dict | None = None,
              responses: dict | None = None, deprecated: bool = False,
              description: str = "") -> dict:
    out: dict = {"summary": summary or opid.replace("_", " ").title(), "operationId": opid,
                 "tags": list(tags)}
    if description:
        out["description"] = description
    if params:
        out["parameters"] = params
    if body is not None:
        out["requestBody"] = body
    out["responses"] = responses or {"200": response("200", {"type": "object"})}
    if deprecated:
        out["deprecated"] = True
    return out


def body(properties: dict | None = None, required: list | None = None, *, schema: dict | None = None) -> dict:
    payload = schema or {"type": "object", "properties": properties or {}}
    if required:
        payload["required"] = required
    return {"required": True, "content": {"application/json": {"schema": payload}}}


def make(paths: dict[str, dict[str, dict]], *, title: str = "Test API",
         security: bool = True, errors: bool = True) -> str:
    components: dict[str, Any] = {"schemas": {
        "Error": {"type": "object", "required": ["message"],
                  "properties": {"message": {"type": "string"}}}}}
    document: dict = {"openapi": "3.0.3", "info": {"title": title, "version": "1.0.0"},
                      "components": components, "paths": paths}
    if security:
        components["securitySchemes"] = {"bearer": {"type": "http", "scheme": "bearer"}}
        document["security"] = [{"bearer": []}]
    if errors:
        for methods in paths.values():
            for item in methods.values():
                if isinstance(item, dict):
                    item.setdefault("responses", {})
                    if "400" not in item["responses"]:
                        item["responses"]["400"] = response("400", {"$ref": "#/components/schemas/Error"}, "bad")
    return json.dumps(document, ensure_ascii=False)


def find(rule_id: str, text: str, **context) -> list:
    """규칙 하나만 걸고 걸린 것을 돌려준다 (다른 규칙의 잡음 없이)."""
    shield = spec.load(text)
    result = check.run(shield, **context)
    return [f for f in result.findings if f.rule == rule_id]


def findings(text: str, **context) -> list:
    shield = spec.load(text)
    return list(check.run(shield, **context).findings)


def plan_of(text: str, strategy: str = "all", **kwargs) -> plan.Plan:
    return plan.build(strategy, spec.load(text), **kwargs)
