"""툴 정의 만들기와 값 매기기 — 툴 하나가 컨텍스트에서 차지하는 몫을 잰다.

토큰은 tiktoken(cl100k_base)이 있으면 실제로 세고, 없으면 글자 수에 보정 계수를 곱해 추정한다.
어느 쪽인지 항상 함께 밝힌다 (Cost.tokens_exact).
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Iterable

from .types import Cost, Operation, Param, ToolDef

# 실측 보정: 이 저장소 tools/token_calibration.py 가 실제 툴 정의 1,024개로 잰 값.
FALLBACK_CHARS_PER_TOKEN = 3.7
CONTEXT_WINDOW = 200_000
DEFAULT_BUDGET_TOOLS = 40
DEFAULT_BUDGET_TOKENS = 20_000


@lru_cache(maxsize=1)
def _encoder():
    try:
        import tiktoken  # type: ignore

        return tiktoken.get_encoding("cl100k_base")
    except Exception:
        return None


def exact_available() -> bool:
    return _encoder() is not None


@lru_cache(maxsize=20_000)
def count_tokens(text: str) -> tuple[int, bool]:
    encoder = _encoder()
    if encoder is not None:
        return len(encoder.encode(text, disallowed_special=())), True
    return max(1, round(len(text) / FALLBACK_CHARS_PER_TOKEN)), False


def sanitize_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_")
    if not cleaned:
        cleaned = "tool"
    if cleaned[0].isdigit():
        cleaned = f"t_{cleaned}"
    return cleaned[:64]


def param_schema(param: Param) -> dict:
    schema: dict = {}
    raw = param.raw if isinstance(param.raw, dict) else {}
    for key in ("type", "enum", "default", "items", "format", "minimum", "maximum",
                "minLength", "maxLength", "pattern", "oneOf", "anyOf", "properties", "required"):
        if key in raw:
            schema[key] = raw[key]
    if "type" not in schema:
        schema["type"] = param.type.split("|")[0] if param.type else "string"
    if param.description:
        schema["description"] = param.description[:400]
    if param.enum and "enum" not in schema:
        schema["enum"] = list(param.enum)
    if param.has_default and "default" not in schema:
        schema["default"] = param.default
    return schema


def input_schema(operation: Operation) -> dict:
    properties: dict = {}
    required: list[str] = []
    for param in operation.params:
        if param.location in {"body", "formData"}:
            continue
        properties[param.name] = param_schema(param)
        if param.required:
            required.append(param.name)
    body = operation.body
    if body is not None and body.properties:
        body_props = {p.name: param_schema(p) for p in body.properties}
        body_schema: dict = {"type": "object", "properties": body_props}
        body_required = [p.name for p in body.properties if p.required]
        if body_required:
            body_schema["required"] = body_required
        if body.description:
            body_schema["description"] = body.description[:400]
        properties["body"] = body_schema
        if body.required:
            required.append("body")
    schema: dict = {"type": "object", "properties": properties}
    if required:
        schema["required"] = sorted(dict.fromkeys(required))
    return schema


def description_for(operation: Operation) -> str:
    summary = operation.summary.strip()
    body = operation.description.strip()
    if summary and body and body != summary:
        text = f"{summary}\n\n{body}"
    else:
        text = summary or body
    if not text:
        text = f"{operation.method.upper()} {operation.path}"
    if operation.deprecated:
        text = f"[deprecated] {text}"
    return text


def tool_for(operation: Operation, name: str = "") -> ToolDef:
    return ToolDef(
        name=sanitize_name(name or operation.operation_id or f"{operation.method}_{operation.path}"),
        description=description_for(operation),
        input_schema=input_schema(operation),
        operations=(operation.key,),
    )


def cost_of(tools: Iterable[ToolDef]) -> Cost:
    tools = list(tools)
    chars = 0
    tokens = 0
    exact = True
    per_tool: list[int] = []
    for tool in tools:
        text = tool.json_text()
        count, is_exact = count_tokens(text)
        chars += len(text)
        tokens += count
        exact = exact and is_exact
        per_tool.append(count)
    covered: set[str] = set()
    for tool in tools:
        covered.update(tool.operations)
    return Cost(tools=len(tools), operations_covered=len(covered), chars=chars, tokens=tokens,
                tokens_exact=exact, per_tool=tuple(per_tool))


def token_note(exact: bool) -> str:
    if exact:
        return "토큰: tiktoken cl100k_base 실측"
    return f"토큰: 추정 (글자 {FALLBACK_CHARS_PER_TOKEN}자 ≈ 1토큰, tiktoken 없음)"


def group_actions(operations: Iterable[Operation]) -> dict[str, list[Operation]]:
    """리소스(태그)별로 묶는다. 태그가 없으면 경로의 첫 조각."""
    groups: dict[str, list[Operation]] = {}
    for operation in operations:
        if operation.tags:
            key = operation.tags[0]
        else:
            parts = [p for p in operation.path.split("/") if p and not p.startswith("{")]
            key = parts[0] if parts else "root"
        groups.setdefault(key, []).append(operation)
    return groups


def words(text: str) -> set[str]:
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return {w for w in re.split(r"[^0-9A-Za-z가-힣]+", text.lower()) if w}


def similarity(a: str, b: str) -> float:
    left, right = words(a), words(b)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def json_text(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
