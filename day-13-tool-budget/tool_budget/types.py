"""자료형 — 스펙의 한 조작, 그 조작이 툴이 되었을 때의 정의, 그리고 발견.

여기서 '툴'은 MCP 클라이언트가 보는 도구 하나(name · description · inputSchema)다.
스펙을 읽어 만든 사실(fact)과, 그 사실에서 계산한 비용·판정을 섞지 않는다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Iterable

SEVERITY_ORDER = {"block": 0, "warn": 1, "info": 2}
SEVERITY_LABEL = {"block": "막음", "warn": "주의", "info": "참고"}
SEVERITY_PENALTY = {"block": 15, "warn": 8, "info": 3}


@dataclass(frozen=True)
class Param:
    name: str
    location: str  # path | query | header | cookie | body
    required: bool = False
    type: str = "string"
    description: str = ""
    enum: tuple[str, ...] = ()
    default: Any = None
    has_default: bool = False
    depth: int = 0  # 스키마 중첩 깊이 (객체·배열을 파고든 횟수)
    raw: dict = field(default_factory=dict, compare=False)

    def key(self) -> str:
        return f"{self.location}:{self.name}"


@dataclass
class Body:
    required: bool = False
    content_type: str = ""
    schema: dict = field(default_factory=dict)
    description: str = ""
    properties: tuple[Param, ...] = ()
    depth: int = 0


@dataclass
class Response:
    status: str
    description: str = ""
    schema: dict | None = None
    content_type: str = ""


@dataclass
class Operation:
    method: str
    path: str
    operation_id: str = ""
    summary: str = ""
    description: str = ""
    tags: tuple[str, ...] = ()
    params: tuple[Param, ...] = ()
    body: Body | None = None
    responses: tuple[Response, ...] = ()
    security: tuple[str, ...] = ()
    deprecated: bool = False
    source: str = ""  # 어떤 스펙 파일에서 왔는지 (원문 이름)

    @property
    def key(self) -> str:
        return f"{self.method.upper()} {self.path}"

    @property
    def path_params(self) -> tuple[str, ...]:
        out, buf = [], ""
        for ch in self.path:
            if ch == "{":
                buf = ""
            elif ch == "}":
                if buf:
                    out.append(buf)
                buf = ""
            elif buf is not None:
                buf += ch
        return tuple(out)

    def response(self, status: str = "") -> Response | None:
        if status:
            for item in self.responses:
                if item.status == status:
                    return item
        for item in self.responses:
            if item.status.startswith("2"):
                return item
        return self.responses[0] if self.responses else None

    def success_schema(self) -> dict | None:
        for item in self.responses:
            if item.status.startswith("2") and item.schema is not None:
                return item.schema
        return None

    def errors(self) -> tuple[Response, ...]:
        return tuple(r for r in self.responses if r.status.startswith("4") or r.status.startswith("5"))

    def is_destructive(self) -> bool:
        return self.method.upper() in {"DELETE", "PUT", "PATCH"} or (
            self.method.upper() == "POST" and "delete" in self.path.lower()
        )

    def is_read(self) -> bool:
        return self.method.upper() == "GET" or "search" in self.path.lower()


@dataclass
class Shield:
    """스펙 한 개의 사실 — 읽은 것, 읽지 못한 것, 원문 위치."""

    title: str = ""
    version: str = ""
    flavor: str = ""  # openapi 3.0 | openapi 3.1 | swagger 2.0 | unknown
    operations: tuple[Operation, ...] = ()
    security_schemes: tuple[str, ...] = ()
    servers: tuple[str, ...] = ()
    source: str = ""
    warnings: tuple[str, ...] = ()
    raw: dict = field(default_factory=dict, repr=False)

    def get(self, ref: str) -> Operation:
        ref = ref.strip()
        for op in self.operations:
            if op.operation_id == ref:
                return op
        for op in self.operations:
            if op.key.lower() == ref.lower():
                return op
        from .spec import snake  # 순환 import 를 피하려고 여기서

        folded = snake(ref)
        for op in self.operations:
            if op.operation_id == folded:
                return op
        raise KeyError(f"조작을 찾을 수 없습니다: {ref} (read_spec 로 먼저 읽으세요)")

    def operations_by_tag(self) -> dict[str, list[Operation]]:
        groups: dict[str, list[Operation]] = {}
        for op in self.operations:
            tag = op.tags[0] if op.tags else "default"
            groups.setdefault(tag, []).append(op)
        return groups


@dataclass
class ToolDef:
    """MCP 클라이언트가 실제로 받는 도구 정의. inputSchema 는 JSON Schema."""

    name: str
    description: str
    input_schema: dict
    operations: tuple[str, ...] = ()  # 이 툴이 덮는 조작 key 들

    def as_dict(self) -> dict:
        return {"name": self.name, "description": self.description, "inputSchema": self.input_schema}

    def json_text(self) -> str:
        return json.dumps(self.as_dict(), ensure_ascii=False, separators=(",", ":"), sort_keys=True)

    def chars(self) -> int:
        return len(self.json_text())


@dataclass
class Cost:
    tools: int = 0
    operations_covered: int = 0
    chars: int = 0
    tokens: int = 0
    tokens_exact: bool = False
    per_tool: tuple[int, ...] = ()

    @property
    def share_of_window(self) -> float:
        return self.tokens / 200_000


@dataclass
class Plan:
    strategy: str
    budget_tools: int
    budget_tokens: int
    tools: tuple[ToolDef, ...] = ()
    cost: Cost = field(default_factory=Cost)
    dropped: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def covered(self) -> int:
        return sum(len(t.operations) for t in self.tools)

    @property
    def over_tools(self) -> bool:
        return self.cost.tools > self.budget_tools

    @property
    def over_tokens(self) -> bool:
        return self.cost.tokens > self.budget_tokens

    def overlaps(self) -> tuple[str, ...]:
        seen: dict[str, int] = {}
        for tool in self.tools:
            for key in tool.operations:
                seen[key] = seen.get(key, 0) + 1
        return tuple(sorted(k for k, n in seen.items() if n > 1))


@dataclass
class Finding:
    rule: str
    severity: str
    title: str
    evidence: str
    fix: str = ""
    subject: str = ""  # 조작 key 또는 툴 이름
    fine_when: str = ""

    def line(self) -> str:
        return f"[{SEVERITY_LABEL.get(self.severity, self.severity)}] {self.title}"


@dataclass
class CheckResult:
    findings: tuple[Finding, ...] = ()
    skipped: tuple[str, ...] = ()
    score: int = 100
    verdict: str = "pass"
    argues: str = ""

    def blocking(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "block"]

    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "warn"]

    def infos(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "info"]

    def ordered(self) -> list[Finding]:
        return sorted(self.findings, key=lambda f: (SEVERITY_ORDER.get(f.severity, 9), f.rule, f.subject))


def unique(items: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out
