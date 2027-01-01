"""정책 문서 모델 — JSON 을 읽어 문장·액션·리소스·주체·조건으로 나눈다.

IAM 정책 문서 하나(신원 정책 · 리소스 정책 · 신뢰 정책 · SCP)를 읽는다.
종류(kind)는 적지 않으면 문장을 보고 정한다:
  · Principal 이 있는 문장 → 리소스 정책, 그 액션이 sts:Assume* 면 신뢰 정책
  · Principal 이 없고 Resource 가 있는 문장 → 신원 정책
  · Principal 도 Resource 도 없으면 → SCP·경계 정책으로 본다
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .actions import ActionDB, get_db
from .jsonpos import JsonPosError, Node, loads_pos

KINDS = ("identity", "resource", "trust", "scp")
KIND_LABEL = {"identity": "신원 정책", "resource": "리소스 정책", "trust": "신뢰 정책",
              "scp": "SCP·경계", "mixed": "섞임", "unknown": "알 수 없음"}
KIND_CHOICES = ("auto", "identity", "resource", "trust", "scp")

# 정책 크기 상한 — 공백을 뺀 글자 수 (AWS IAM 제한)
CONTEXT_LIMITS = {
    "managed": 6144,          # 고객 관리형 정책
    "user-inline": 2048,      # 사용자 인라인
    "role-inline": 10240,     # 역할 인라인
    "trust": 2048,            # 역할 신뢰 정책
    "bucket": 20480,          # S3 버킷 정책
    "scp": 10240,             # 조직 SCP
}
CONTEXT_CHOICES = tuple(CONTEXT_LIMITS)
CONTEXT_LABEL = {
    "managed": "관리형 정책", "user-inline": "사용자 인라인", "role-inline": "역할 인라인",
    "trust": "신뢰 정책", "bucket": "S3 버킷 정책", "scp": "SCP",
}
CONTEXT_ALIASES = {
    "managed-policy": "managed", "managed_policy": "managed", "policy": "managed",
    "user": "user-inline", "user_inline": "user-inline", "inline-user": "user-inline",
    "role": "role-inline", "role_inline": "role-inline", "inline-role": "role-inline",
    "assume-role": "trust", "assume_role": "trust", "trust-policy": "trust",
    "s3": "bucket", "bucket-policy": "bucket",
}

STATEMENT_KEYS = {"Sid", "Effect", "Principal", "NotPrincipal", "Action", "NotAction",
                  "Resource", "NotResource", "Condition"}
PRINCIPAL_TYPES = ("AWS", "Service", "Federated", "CanonicalUser")
TRUST_ACTIONS = {
    "sts:assumerole", "sts:assumerolewithsaml", "sts:assumerolewithwebidentity",
    "sts:assumerolewithcertificate", "sts:tagsession", "sts:setsourceidentity",
    "sts:assumeroot",
}

_WS_RE = re.compile(r"\s+")


@dataclass
class Statement:
    index: int
    line: int
    node: Node
    effect: str | None = None
    action_key: str | None = None
    action_node: Node | None = None
    actions: list[tuple[str, int]] = field(default_factory=list)
    action_type_error: str = ""       # "" | "type" | "item"
    resource_key: str | None = None
    resource_node: Node | None = None
    resources: list[tuple[str, int]] = field(default_factory=list)
    resource_type_error: str = ""
    principal_key: str | None = None
    principal_node: Node | None = None
    principals: list[tuple[str, str, int]] = field(default_factory=list)   # (type, value, line)
    principal_type_error: str = ""    # "" | "type" | "value" | "item"
    condition_node: Node | None = None

    def plain(self) -> dict[str, Any]:
        return self.node.to_plain() if self.node.kind == "object" else {}

    def action_values(self) -> list[str]:
        return [a for a, _line in self.actions]

    def resource_values(self) -> list[str]:
        return [r for r, _line in self.resources]


@dataclass
class PolicyDoc:
    name: str
    text: str
    had_bom: bool
    root: Node | None
    parse_error: JsonPosError | None
    kind_declared: str
    kind_detected: str
    kind: str
    context: str
    context_resolved: str
    statements: list[Statement] = field(default_factory=list)
    version: str | None = None
    version_line: int | None = None
    version_node: Node | None = None
    statement_is_array: bool = True

    @property
    def size_chars(self) -> int:
        body = self.text.lstrip("\ufeff")
        return len(_WS_RE.sub("", body))

    @property
    def limit(self) -> int:
        return CONTEXT_LIMITS[self.context_resolved]

    def statement_plain(self, stmt: Statement) -> dict[str, Any]:
        return stmt.plain()


def _strings(node: Node) -> tuple[list[tuple[str, int]], str]:
    """문자열 또는 문자열 배열 → (값, 줄) 목록. 아니면 오류 종류."""
    if node.kind == "string":
        return [(node.value, node.line)], ""
    if node.kind == "array":
        out: list[tuple[str, int]] = []
        for item in node.items or []:
            if item.kind != "string":
                return out, "item"
            out.append((item.value, item.line))
        return out, ""
    return [], "type"


def _principals(node: Node) -> tuple[list[tuple[str, str, int]], str]:
    """Principal 값 → (type, value, line) 목록과 구조 오류."""
    entries: list[tuple[str, str, int]] = []
    if node.kind == "string":
        return [("*", node.value, node.line)], ""
    if node.kind != "object":
        return [], "type"
    for key, _key_line, value_node in node.pairs or []:
        ptype = key if key in PRINCIPAL_TYPES else "unknown"
        values, err = _strings(value_node)
        if err == "type":
            return entries, "value" if ptype != "unknown" else "type"
        for value, line in values:
            entries.append((ptype if ptype != "unknown" else f"unknown:{key}", value, line))
    return entries, ""


def _build_statement(index: int, node: Node) -> Statement:
    stmt = Statement(index=index, line=node.line, node=node)
    if node.kind != "object":
        return stmt
    found = node.get("Effect")
    if found:
        _k, _line, value = found
        if value.kind == "string":
            stmt.effect = value.value
    for key in ("Action", "NotAction"):
        hit = node.get(key)
        if hit:
            stmt.action_key = key
            stmt.action_node = hit[2]
            stmt.actions, stmt.action_type_error = _strings(hit[2])
            break
    for key in ("Resource", "NotResource"):
        hit = node.get(key)
        if hit:
            stmt.resource_key = key
            stmt.resource_node = hit[2]
            stmt.resources, stmt.resource_type_error = _strings(hit[2])
            break
    for key in ("Principal", "NotPrincipal"):
        hit = node.get(key)
        if hit:
            stmt.principal_key = key
            stmt.principal_node = hit[2]
            stmt.principals, stmt.principal_type_error = _principals(hit[2])
            break
    if node.get("Condition"):
        stmt.condition_node = node.get("Condition")[2]
    return stmt


def _detect_kind(statements: list[Statement]) -> str:
    if not statements:
        return "unknown"
    with_principal = [s for s in statements if s.principal_key]
    without = [s for s in statements if not s.principal_key]
    if with_principal and without:
        return "mixed"
    if with_principal:
        actions = {a.strip().lower() for s in with_principal for a in s.action_values()}
        if any(a in TRUST_ACTIONS or a.startswith("sts:assume") for a in actions):
            return "trust"
        return "resource"
    if any(s.resource_key for s in statements):
        return "identity"
    return "scp"


def resolve_context(context: str) -> str:
    key = (context or "managed").strip().lower()
    key = CONTEXT_ALIASES.get(key, key)
    if key not in CONTEXT_LIMITS:
        raise ValueError(f"모르는 context {context!r} — {' · '.join(CONTEXT_CHOICES)}")
    return key


def resolve_kind(kind: str) -> str:
    key = (kind or "auto").strip().lower()
    if key not in KIND_CHOICES:
        raise ValueError(f"모르는 kind {kind!r} — {' · '.join(KIND_CHOICES)}")
    return key


def load_text(text: str, name: str = "inline.json", kind: str = "auto",
              context: str = "managed") -> PolicyDoc:
    """정책 텍스트를 읽는다. 문법이 깨졌으면 parse_error 를 채워 돌려준다(예외 아님)."""
    declared = resolve_kind(kind)
    ctx = resolve_context(context)
    had_bom = text.startswith("\ufeff")
    body = text[1:] if had_bom else text
    root: Node | None = None
    error: JsonPosError | None = None
    if body.strip() == "":
        error = JsonPosError("문서가 비었다", 1, 1, "empty")
    else:
        try:
            root = loads_pos(body)
        except JsonPosError as exc:
            error = exc
    statements: list[Statement] = []
    version = None
    version_line = None
    version_node = None
    statement_is_array = True
    if root is not None and root.kind == "object":
        hit = root.get("Version")
        if hit:
            version_line = hit[1]
            version_node = hit[2]
            if hit[2].kind == "string":
                version = hit[2].value
        sh = root.get("Statement")
        if sh and sh[2].kind == "array":
            for i, item in enumerate(sh[2].items or []):
                statements.append(_build_statement(i, item))
        elif sh and sh[2].kind == "object":
            statement_is_array = False
            statements.append(_build_statement(0, sh[2]))
        elif sh:
            statement_is_array = False
    detected = _detect_kind(statements) if error is None else "unknown"
    resolved_kind = detected if declared == "auto" else declared
    resolved_ctx = ctx
    if ctx == "auto":
        resolved_ctx = "trust" if resolved_kind == "trust" else "managed"
    return PolicyDoc(
        name=name, text=text, had_bom=had_bom, root=root, parse_error=error,
        kind_declared=declared, kind_detected=detected, kind=resolved_kind,
        context=ctx, context_resolved=resolved_ctx, statements=statements,
        version=version, version_line=version_line, version_node=version_node,
        statement_is_array=statement_is_array,
    )


def load_file(path: str | Path, kind: str = "auto", context: str = "managed") -> PolicyDoc:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"파일이 없습니다: {p}")
    if p.is_dir():
        raise ValueError(f"폴더입니다: {p}")
    text = p.read_text(encoding="utf-8")
    return load_text(text, name=p.name, kind=kind, context=context)


def expand_actions_of(stmt: Statement, db: ActionDB) -> set[str]:
    """문장 하나가 가리키는 액션 이름 집합(소문자). 와일드카드는 펼친다."""
    from .actions import parse_pattern

    out: set[str] = set()
    if stmt.action_key is None:
        return out
    for raw, _line in stmt.actions:
        pat = parse_pattern(raw)
        if not pat.valid:
            out.add(raw.strip().lower())
            continue
        if pat.is_all:
            out.update(e.name.lower() for e in db.list)
            continue
        entries = db.expand(pat.service, pat.action)
        if entries:
            out.update(e.name.lower() for e in entries)
        else:
            # 모르는 서비스·액션은 원문 그대로 둔다 (뜻 보존 비교용)
            out.add(f"{pat.service}:{pat.action}".lower())
    return out
