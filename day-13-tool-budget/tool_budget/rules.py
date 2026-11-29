"""규칙 45종 — 스펙이 '툴 표면'이 되었을 때 무엇이 문제인가.

규칙마다 붙는 것:
  doc        무엇을 보는가
  fine_when  언제 문제가 아닌가 (예외)
  check      이 스펙의 숫자로 쓴 근거(evidence)

판정은 근거 문장이 한다. 점수는 근거를 세는 편의일 뿐이다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Iterable

from . import plan as plan_module
from . import sizing
from .types import Finding, Operation, Plan, Shield, ToolDef

VERBS = {
    "get", "list", "create", "update", "delete", "remove", "patch", "put", "post",
    "search", "fetch", "read", "write", "set", "add", "upsert", "replace", "upsert",
    "download", "upload", "cancel", "start", "stop", "run", "trigger", "check", "verify",
    "send", "submit", "approve", "reject", "merge", "close", "open", "lock", "unlock",
}
FILLER = {"api", "v1", "v2", "v3", "v4", "rest", "by", "id", "the", "a", "to", "of", "all", "me"}


@dataclass
class Rule:
    id: str
    chapter: str
    severity: str
    title: str
    doc: str
    fine_when: str
    check: Callable[["Context"], list[Finding]]


@dataclass
class Context:
    shield: Shield
    plan: Plan
    budget_tools: int = sizing.DEFAULT_BUDGET_TOOLS
    budget_tokens: int = sizing.DEFAULT_BUDGET_TOKENS

    @property
    def tools(self) -> list[ToolDef]:
        return list(self.plan.tools)

    @property
    def operations(self) -> list[Operation]:
        return list(self.shield.operations)


def _f(rule: Rule, evidence: str, subject: str = "", fix: str = "") -> Finding:
    return Finding(rule=rule.id, severity=rule.severity, title=rule.title, evidence=evidence,
                   fix=fix, subject=subject, fine_when=rule.fine_when)


# ------------------------------------------------------------------ 표면
def _count(r: Rule, ctx: Context) -> list[Finding]:
    n = len(ctx.tools)
    if n <= ctx.budget_tools:
        return []
    return [_f(r, f"툴 {n:,}개 · 예산 {ctx.budget_tools}개 (초과 {n - ctx.budget_tools:,}개). "
                  f"조작 {len(ctx.operations):,}개를 전부 개별 툴로 만들면 이만큼이 된다.",
               fix="meta 또는 grouped 전략으로 줄이거나, 실제로 쓸 조작만 골라 노출한다.")]


def _extreme(r: Rule, ctx: Context) -> list[Finding]:
    n = len(ctx.tools)
    if n <= 150:
        return []
    return [_f(r, f"툴 {n:,}개 — 모델이 한 번에 고를 수 있는 목록이 아니다. "
                  f"툴 선택 정확도는 목록이 길어질수록 떨어진다.",
               fix=f"예산 40개 안으로 줄인다. 지금은 {n:,}개다.")]


def _cost(r: Rule, ctx: Context) -> list[Finding]:
    cost = ctx.plan.cost
    if cost.tokens <= ctx.budget_tokens:
        return []
    return [_f(r, f"툴 정의 {cost.tokens:,} 토큰 · 예산 {ctx.budget_tokens:,} 토큰 "
                  f"({cost.tokens / max(1, ctx.budget_tokens):.1f}배). "
                  f"컨텍스트 200,000토큰의 {cost.share_of_window * 100:.1f}%.",
               fix="정의를 줄이거나 툴 수를 줄인다. 설명을 지워서가 아니라 표면을 줄여서.")]


def _share(r: Rule, ctx: Context) -> list[Finding]:
    share = ctx.plan.cost.share_of_window
    if share <= 0.10:
        return []
    return [_f(r, f"툴 정의가 컨텍스트 창의 {share * 100:.1f}% ({ctx.plan.cost.tokens:,} / 200,000 토큰). "
                  f"대화·코드·결과가 들어갈 자리가 그만큼 줄어든다.",
               fix="표면을 줄인다 — 툴 정의는 대화 전에 이미 자리를 차지한다.")]


def _every(r: Rule, ctx: Context) -> list[Finding]:
    n, m = len(ctx.tools), len(ctx.operations)
    if n < 30 or n != m:
        return []
    return [_f(r, f"조작 {m:,}개 = 툴 {n:,}개. 하나도 고르지 않았다 — 전부 노출은 계획이 아니다.",
               fix="전략을 고른다: 개별(all) · 묶음(grouped) · 메타(meta) · 혼합(hybrid).")]


def _desc_empty(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        if not op.summary.strip() and not op.description.strip():
            out.append(_f(r, f"{op.key} — 설명이 없다. 모델은 이름만 보고 고른다.", subject=op.key,
                          fix="summary 한 줄을 스펙에 적는다."))
    return out[:10]


def _desc_long(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for tool in ctx.tools:
        if len(tool.description) > 1200:
            out.append(_f(r, f"{tool.name} 설명 {len(tool.description):,}자 — 툴 하나가 컨텍스트를 먹는다.",
                          subject=tool.name, fix="첫 두 줄로 요약하고 나머지는 api_search 로 찾게 한다."))
    return out[:10]


def _desc_only_summary(r: Rule, ctx: Context) -> list[Finding]:
    ops = [op for op in ctx.operations if op.summary.strip()]
    if len(ops) < 5:
        return []
    same = [op for op in ops if not op.description.strip() or op.description.strip() == op.summary.strip()]
    if len(same) / len(ops) < 0.5:
        return []
    return [_f(r, f"설명이 요약과 같은 조작 {len(same)}/{len(ops)} — 이름 이상의 정보가 없다. "
                  f"'언제 쓰는지'가 없으면 모델은 비슷한 이름 사이에서 고른다.",
               fix="요약에 조건을 붙인다 (예: '이슈 목록 — state 로 필터, 최근 30개').")]


def _param_explosion(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for tool in ctx.tools:
        n = len((tool.input_schema.get("properties") or {}))
        if n > 12:
            out.append(_f(r, f"{tool.name} 입력 {n}개 — 모델이 한 번에 채우기 어렵다.", subject=tool.name,
                          fix="필수만 남기고 나머지는 기본값·별도 툴로."))
    return out[:10]


def _schema_depth(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        depth = op.body.depth if op.body else 0
        if depth > 3:
            out.append(_f(r, f"{op.key} 요청 본문 깊이 {depth} — 중첩 객체를 JSON 으로 조립해야 한다.",
                          subject=op.key, fix="본문을 평평하게 만들거나 예제를 설명에 넣는다."))
    return out[:10]


def _freeform_object(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        if not op.body:
            continue
        for prop in op.body.properties:
            if prop.type == "object" and not (prop.raw.get("properties")):
                out.append(_f(r, f"{op.key} 본문 '{prop.name}' 이 자유 객체 — 무엇을 넣어야 하는지 스펙이 말하지 않는다.",
                              subject=op.key, fix="properties 를 선언한다."))
    return out[:10]


def _unbounded_array(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        for prop in op.params + (op.body.properties if op.body else ()):
            if prop.type.startswith("array") and not prop.raw.get("maxItems"):
                out.append(_f(r, f"{op.key} '{prop.name}' 배열에 maxItems 가 없다 — 모델이 500개를 넣을 수 있다.",
                              subject=op.key, fix="maxItems 를 적고 설명에 '최대 N개'를 쓴다."))
    return out[:8]


def _required_everything(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        props = [p for p in op.params if p.location != "body"]
        if len(props) >= 4 and all(p.required for p in props):
            out.append(_f(r, f"{op.key} 파라미터 {len(props)}개가 전부 필수 — 기본값을 줄 수 있는 것을 필수로 두었다.",
                          subject=op.key, fix="기본값이 있는 것은 required 에서 뺀다."))
    return out[:8]


def _boolean_flags(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        flags = [p.name for p in op.params if p.type.startswith("boolean")]
        if len(flags) >= 2:
            out.append(_f(r, f"{op.key} boolean 플래그 {len(flags)}개 ({', '.join(flags[:5])}) — 조합을 모델이 추측한다.",
                          subject=op.key, fix="플래그를 enum 모드 하나로 합친다."))
    return out[:8]


def _enum_undocumented(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        for p in op.params:
            if len(p.enum) >= 6 and not p.description:
                out.append(_f(r, f"{op.key} '{p.name}' enum {len(p.enum)}개인데 설명이 없다.",
                              subject=op.key, fix="각 값의 뜻을 설명에 적는다."))
    return out[:8]


def _default_hidden(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        for p in op.params:
            if p.has_default and p.description and str(p.default) not in p.description:
                out.append(_f(r, f"{op.key} '{p.name}' 기본값 {p.default!r} 이 설명에 없다.",
                              subject=op.key, fix="설명에 기본값을 적는다."))
    return out[:6]


# ------------------------------------------------------------------ 이름
def _name_collision(r: Rule, ctx: Context) -> list[Finding]:
    seen: dict[str, list[str]] = {}
    for op in ctx.operations:
        seen.setdefault(sizing.sanitize_name(op.operation_id), []).append(op.key)
    out = []
    for name, keys in seen.items():
        if len(keys) > 1:
            out.append(_f(r, f"'{name}' 로 정규화되는 조작 {len(keys)}개 — 클라이언트에는 툴이 하나만 보인다: "
                             + " · ".join(keys[:4]), subject=name,
                          fix="이름에 리소스·버전을 넣어 유일하게 만든다."))
    return out[:10]


def _name_long(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        if len(op.operation_id) > 64:
            out.append(_f(r, f"{op.key} 이름 {len(op.operation_id)}자 — 64자에서 잘린다.", subject=op.key,
                          fix="operationId 를 짧게."))
    return out[:6]


def _name_vague(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        tokens = [t for t in re.split(r"[_-]", op.operation_id.lower()) if t]
        rest = tokens[1:] if tokens and tokens[0] in VERBS else tokens
        core = [t for t in rest if t not in FILLER and not t.isdigit()]
        if not core:
            out.append(_f(r, f"{op.key} 이름 '{op.operation_id}' 에 대상이 없다 — 이름만 보고 무엇에 하는 일인지 모른다.",
                          subject=op.key, fix="동사 + 대상 (delete_repo 처럼)."))
    return out[:10]


def _name_versioned(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        if re.search(r"(^|_)v\d+($|_)", op.operation_id):
            out.append(_f(r, f"{op.key} 이름에 버전이 들어갔다 — 툴 목록이 버전별로 두 배가 된다.",
                          subject=op.key, fix="현재 버전만 노출하고 경로 버전은 서버가 처리한다."))
    return out[:6]


def _path_param(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        declared = {p.name for p in op.params if p.location == "path"}
        for name in op.path_params:
            if name not in declared:
                out.append(_f(r, f"{op.key} 경로의 '{{{name}}}' 이 parameters 에 없다 — 호출하면 404 다.",
                              subject=op.key, fix="경로 파라미터를 선언한다 (required: true)."))
    return out[:10]


# ------------------------------------------------------------------ 중복
def _duplicate_operation(r: Rule, ctx: Context) -> list[Finding]:
    seen: dict[str, int] = {}
    for op in ctx.operations:
        seen[op.key.lower()] = seen.get(op.key.lower(), 0) + 1
    return [_f(r, f"{key} 가 {n}번 선언됐다 — 뒤의 것이 앞의 것을 가린다.", subject=key,
               fix="하나만 남긴다.") for key, n in seen.items() if n > 1][:6]


def _near_duplicate(r: Rule, ctx: Context) -> list[Finding]:
    tools = ctx.tools[:400]
    if len(tools) < 2:
        return []
    signatures = [sizing.words(tool.name + " " + tool.description) for tool in tools]
    index: dict[str, list[int]] = {}
    for i, signature in enumerate(signatures):
        for word in sorted(signature)[:20]:
            index.setdefault(word, []).append(i)
    pairs: set[tuple[int, int]] = set()
    budget = 0
    for word, ids in index.items():
        if len(ids) < 2 or len(ids) > 120:
            continue
        for a in range(len(ids)):
            for b in range(a + 1, len(ids)):
                pairs.add((ids[a], ids[b]))
                budget += 1
                if budget > 60_000:
                    break
            if budget > 60_000:
                break
    out = []
    for i, j in sorted(pairs):
        left, right = tools[i], tools[j]
        union = signatures[i] | signatures[j]
        if not union:
            continue
        score = len(signatures[i] & signatures[j]) / len(union)
        if score >= 0.86:
            out.append(_f(r, f"'{left.name}' 와 '{right.name}' 유사도 {score:.2f} — 모델이 둘 중 무엇을 부를지 모른다.",
                          subject=f"{left.name}|{right.name}", fix="하나로 합치거나 설명에 차이를 적는다."))
        if len(out) >= 8:
            break
    return out


def _version_alias(r: Rule, ctx: Context) -> list[Finding]:
    groups: dict[str, set[str]] = {}
    for op in ctx.operations:
        normalized = re.sub(r"/v\d+(?=/|$)", "", op.path)
        groups.setdefault(f"{op.method.upper()} {normalized}", set()).add(op.path)
    out = []
    for key, paths in groups.items():
        if len(paths) > 1:
            out.append(_f(r, f"{key} 가 버전만 다른 경로 {len(paths)}개로 중복: " + " · ".join(sorted(paths)[:4]),
                          subject=key, fix="최신 버전만 노출한다."))
    return out[:6]


def _crud_overexposure(r: Rule, ctx: Context) -> list[Finding]:
    groups: dict[str, set[str]] = {}
    for op in ctx.operations:
        parts = [p for p in op.path.split("/") if p and not p.startswith("{")]
        resource = parts[1] if len(parts) > 1 else (parts[0] if parts else "root")
        groups.setdefault(resource, set()).add(op.method.upper())
    out = []
    for resource, methods in groups.items():
        if len(methods) >= 5:
            out.append(_f(r, f"'{resource}' 에 메서드 {len(methods)}종 ({', '.join(sorted(methods))}) — "
                             f"리소스당 툴 하나로 묶을 후보다.",
                          subject=resource, fix="grouped 전략으로 리소스 툴 하나에 action enum 으로."))
    return out[:6]


def _list_search_overlap(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        if "search" not in op.path.lower():
            continue
        base = re.sub(r"/search.*$", "", op.path)
        siblings = [o for o in ctx.operations if o.path == base and o.method.upper() == "GET"]
        if siblings:
            out.append(_f(r, f"{op.key} 와 {siblings[0].key} — 검색과 목록이 따로 있다. 모델은 검색을 고르고 필터를 잊는다.",
                          subject=op.key, fix="목록 + 쿼리 파라미터 하나로 합친다."))
    return out[:6]


def _deprecated(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        if op.deprecated:
            out.append(_f(r, f"{op.key} 는 deprecated 인데 툴로 노출된다 — 모델은 폐기 예정인 길을 고른다.",
                          subject=op.key, fix="노출에서 뺀다."))
    return out[:10]


# ------------------------------------------------------------------ 계약
def _no_error_schema(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        if op.success_schema() is None:
            continue
        errors = [e for e in op.errors() if e.schema is not None]
        if not errors:
            out.append(_f(r, f"{op.key} 성공 스키마는 있는데 4xx/5xx 스키마가 없다 — 실패했을 때 모델이 읽을 형식이 없다.",
                          subject=op.key, fix="에러 응답 스키마를 하나로 정의하고 모든 조작이 같은 것을 쓴다."))
    return out[:10]


def _no_4xx(r: Rule, ctx: Context) -> list[Finding]:
    if not ctx.operations:
        return []
    if any(op.errors() for op in ctx.operations):
        return []
    return [_f(r, f"조작 {len(ctx.operations)}개 중 4xx/5xx 를 선언한 것이 없다 — 에러는 문서 밖에서 온다.",
               fix="최소한 400·401·429 를 적는다.")]


def _auth_undeclared(r: Rule, ctx: Context) -> list[Finding]:
    if ctx.shield.security_schemes:
        return []
    mutating = [op for op in ctx.operations if op.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}]
    if not mutating:
        return []
    return [_f(r, f"securitySchemes 가 없는데 쓰기 조작 {len(mutating)}개 — 어떤 키로 부르는지 스펙이 말하지 않는다.",
               subject=mutating[0].key, fix="securitySchemes 와 security 를 선언한다.")]


def _destructive(r: Rule, ctx: Context) -> list[Finding]:
    words = ("delete", "remove", "삭제", "주의", "irreversible", "confirm", "되돌릴")
    out = []
    for op in ctx.operations:
        if op.method.upper() != "DELETE":
            continue
        text = f"{op.summary} {op.description}".lower()
        if not any(w in text for w in words):
            out.append(_f(r, f"{op.key} 는 삭제인데 설명에 '되돌릴 수 없다'는 말이 없다.",
                          subject=op.key, fix="설명 첫 줄에 삭제임을 적는다."))
    return out[:8]


def _pagination(r: Rule, ctx: Context) -> list[Finding]:
    page_names = {"page", "limit", "offset", "cursor", "per_page", "perPage", "top", "skip"}
    out = []
    for op in ctx.operations:
        if op.method.upper() != "GET" or "{" in op.path:
            continue
        schema = op.success_schema() or {}
        is_list = schema.get("type") == "array" or any(
            isinstance(v, dict) and v.get("type") == "array" for v in (schema.get("properties") or {}).values()
        )
        if not is_list:
            continue
        if not any(p.name in page_names for p in op.params):
            out.append(_f(r, f"{op.key} 는 목록을 돌려주는데 page·limit·cursor 가 없다 — 한 번에 몇 개인지 모른다.",
                          subject=op.key, fix="페이지 파라미터와 다음 페이지 표시를 넣는다."))
    return out[:8]


def _unbounded_response(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        schema = op.success_schema() or {}
        if schema.get("type") == "array" and not schema.get("maxItems"):
            out.append(_f(r, f"{op.key} 응답 배열에 maxItems 가 없다 — 툴 결과가 컨텍스트를 넘길 수 있다.",
                          subject=op.key, fix="maxItems 와 기본 limit 을 정한다."))
    return out[:6]


def _body_required_missing(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        body = op.body
        if body and body.properties and not (body.schema.get("required") or []):
            if op.method.upper() == "PATCH":
                continue  # PATCH 는 보낸 필드만 바꾸는 것이 정상 — 빈 본문도 뜻이 있다
            out.append(_f(r, f"{op.key} 본문에 속성 {len(body.properties)}개인데 required 가 없다 — 빈 본문도 통과한다.",
                          subject=op.key, fix="꼭 필요한 필드를 required 로."))
    return out[:8]


def _rate_limit(r: Rule, ctx: Context) -> list[Finding]:
    if not ctx.operations:
        return []
    if any(any(e.status.startswith("429") for e in op.errors()) for op in ctx.operations):
        return []
    return [_f(r, f"429 응답을 선언한 조작이 없다 — 호출 한도에 걸렸을 때 모델이 재시도할 근거가 없다.",
               fix="429 와 Retry-After 를 스펙에 적는다.")]


def _idempotency(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        if op.method.upper() != "POST" or "{" in op.path.split("/")[-1]:
            continue
        names = {p.name.lower() for p in op.params}
        if not any("idempot" in n for n in names):
            out.append(_f(r, f"{op.key} 는 생성인데 idempotency key 가 없다 — 같은 요청이 두 번 만들어질 수 있다.",
                          subject=op.key, fix="Idempotency-Key 헤더를 받는다."))
    return out[:6]


def _error_shape(r: Rule, ctx: Context) -> list[Finding]:
    shapes: dict[str, list[str]] = {}
    for op in ctx.operations:
        for error in op.errors():
            if error.schema:
                keys = tuple(sorted((error.schema.get("properties") or {}).keys()))
                shapes.setdefault(str(keys), []).append(f"{op.key} {error.status}")
    if len(shapes) < 3:
        return []
    return [_f(r, f"에러 응답 스키마가 {len(shapes)}가지 모양 — 같은 실패를 매번 다른 형식으로 받는다.",
               fix="에러 스키마 하나로 통일한다 (code·message·detail).")]


def _binary_json(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        schema = op.success_schema() or {}
        if schema.get("format") == "binary" and "json" in (op.response() or "application/json").content_type:
            out.append(_f(r, f"{op.key} 는 binary 를 JSON 으로 — 툴 결과에 파일이 섞인다.",
                          subject=op.key, fix="multipart 또는 별도 다운로드 조작으로."))
    return out[:6]


def _single_value_enum(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        for p in op.params:
            if len(p.enum) == 1:
                out.append(_f(r, f"{op.key} '{p.name}' enum 이 값 하나({p.enum[0]!r}) — 선택지가 아니라 숨은 상수다.",
                              subject=op.key, fix="고정값이면 파라미터에서 빼고 설명에 적는다."))
    return out[:6]


def _untyped_param(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        unknown = [p.name for p in op.params if p.type in {"unknown", ""}]
        if unknown:
            out.append(_f(r, f"{op.key} '{unknown[0]}' 타입이 선언되지 않았다 ({len(unknown)}개) — 모델이 문자열로 보낸다.",
                          subject=op.key, fix="schema type 을 적는다."))
    return out[:8]


def _first_word(segment: str) -> str:
    """getUsers → get, search → search (camelCase·snake_case 첫 낱말)."""
    parts = re.findall(r"[A-Z]?[a-z]+|[A-Z]+", segment) or [segment]
    return parts[0].lower()


def _path_verb(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        segments = [s for s in op.path.split("/") if s and not s.startswith("{")]
        verbs = [s for s in segments if _first_word(s) in VERBS]
        if verbs:
            out.append(_f(r, f"{op.key} 경로에 동사 '{verbs[0]}' — 메서드와 이름이 같은 말을 두 번 한다.",
                          subject=op.key, fix="경로는 명사만 (POST /pets)."))
    return out[:8]


def _deep_path(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        depth = len([s for s in op.path.split("/") if s])
        if depth > 5:
            out.append(_f(r, f"{op.key} 경로 깊이 {depth} — 툴 이름에 경로 조각이 그대로 붙는다.",
                          subject=op.key, fix="operationId 를 짧게, 또는 경로를 줄인다."))
    return out[:6]


def _no_tags(r: Rule, ctx: Context) -> list[Finding]:
    untagged = [op for op in ctx.operations if not op.tags]
    if len(untagged) < 5 or len(untagged) < len(ctx.operations) * 0.5:
        return []
    return [_f(r, f"태그 없는 조작 {len(untagged)}/{len(ctx.operations)} — 묶음(grouped) 전략이 경로 첫 조각으로 떨어진다.",
               fix="태그를 붙이면 리소스 툴 이름이 안정된다.")]


def _error_in_200(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        if op.errors():
            continue
        schema = op.success_schema() or {}
        props = schema.get("properties") or {}
        if isinstance(props, dict) and {"error", "errors", "success", "code"} & set(props):
            out.append(_f(r, f"{op.key} 는 200 하나로 성공·실패를 모두 돌려준다 — 모델이 코드를 읽어야 실패를 안다.",
                          subject=op.key, fix="실패는 4xx 로 분리한다."))
    return out[:6]


def _param_desc(r: Rule, ctx: Context) -> list[Finding]:
    out = []
    for op in ctx.operations:
        params = [p for p in op.params if p.location != "body"]
        if len(params) < 4:
            continue
        missing = [p.name for p in params if not p.description]
        if len(missing) / len(params) > 0.5:
            out.append(_f(r, f"{op.key} 파라미터 {len(params)}개 중 {len(missing)}개에 설명이 없다 — 이름만 보고 값을 정한다.",
                          subject=op.key, fix="파라미터 설명을 채운다 (형식·단위·예)."))
    return out[:8]


RULES: list[Rule] = [
    # 표면
    Rule("tool-count-over-budget", "표면", "warn", "툴이 예산을 넘는다",
         "조작을 전부 툴로 만들었을 때 개수와 예산을 비교한다.",
         "예산 안이면 경고하지 않는다. 예산은 도구의 선언값(기본 40개)이다.", _count),
    Rule("tool-count-extreme", "표면", "block", "툴이 150개를 넘는다",
         "한 번에 고를 수 없는 목록인지 본다.",
         "150개 이하면 경고하지 않는다 — 작은 API 는 전부 노출해도 된다.", _extreme),
    Rule("context-cost-over-budget", "표면", "block", "툴 정의가 토큰 예산을 넘는다",
         "만든 툴 정의를 직렬화해 토큰을 세고 예산과 비교한다.",
         "정의가 예산 이하면 경고하지 않는다.", _cost),
    Rule("context-cost-dominates", "표면", "warn", "툴 정의가 컨텍스트의 10%를 넘는다",
         "200,000토큰 창에서 툴 정의가 차지하는 비율.",
         "창 크기는 가정값이다 — 200k 가 아닌 모델이면 비율은 달라진다.", _share),
    Rule("every-endpoint-exposed", "표면", "info", "모든 엔드포인트를 노출했다",
         "조작 수와 툴 수가 같은지, 그리고 그 수가 충분히 큰지 본다.",
         "30개 미만이면 계획 없이 전부 노출해도 문제 없다고 본다.", _every),
    Rule("description-empty", "표면", "block", "설명 없는 조작",
         "summary 와 description 이 모두 비었는지 본다.",
         "이름이 뜻을 다 담고 있어도 경고한다 — 모델은 이름만으로 조건을 알 수 없다.", _desc_empty),
    Rule("description-too-long", "표면", "warn", "툴 설명이 1,200자를 넘는다",
         "툴 정의의 description 길이를 본다.",
         "상세한 API 는 길어질 수 있다 — 1,200자 이하면 넘긴다.", _desc_long),
    Rule("description-only-summary", "표면", "info", "설명이 요약과 같다",
         "description 이 summary 와 같거나 비어 있는 비율을 본다.",
         "조작이 5개 미만이면 비율이 의미 없다.", _desc_only_summary),
    Rule("param-count-explosion", "표면", "warn", "입력이 12개를 넘는다",
         "툴 하나의 최상위 입력 속성 수를 센다.",
         "본문이 하나의 객체로 묶여 있으면 최상위는 적다 — 깊이 규칙이 따로 본다.", _param_explosion),
    Rule("schema-depth-over", "표면", "warn", "요청 본문이 3단계보다 깊다",
         "본문 스키마의 중첩 깊이를 잰다.",
         "본문이 없으면 해당 없다.", _schema_depth),
    Rule("freeform-object-param", "표면", "warn", "자유 객체 파라미터",
         "properties 없이 object 인 입력을 찾는다.",
         "additionalProperties 로 열어 둔 것이 의도이고 설명에 형식이 있으면 문제가 아니다 — 설명 유무는 이 규칙이 보지 않는다.", _freeform_object),
    Rule("unbounded-array-param", "표면", "warn", "maxItems 없는 배열 입력",
         "배열 입력에 상한이 있는지 본다.",
         "서버가 상한을 두고 에러로 알려주면 스펙 문제는 아니다 — 그 사실은 스펙에 없다.", _unbounded_array),
    Rule("required-everything", "표면", "info", "모든 파라미터가 필수",
         "파라미터 4개 이상이 전부 required 인지 본다.",
         "정말 전부 필요한 조작이 있다 — 4개 미만은 보지 않는다.", _required_everything),
    Rule("boolean-flag-param", "표면", "info", "boolean 플래그가 여러 개",
         "같은 조작에 boolean 파라미터가 2개 이상인지 본다.",
         "플래그가 서로 독립이고 설명이 명확하면 괜찮다 — 설명 품질은 이 규칙이 재지 않는다.", _boolean_flags),
    Rule("enum-undocumented", "표면", "info", "설명 없는 enum",
         "enum 값이 6개 이상인데 파라미터 설명이 없는지 본다.",
         "값 이름이 자명한 경우(요일 등)는 넘긴다 — 자명함은 재지 않는다.", _enum_undocumented),
    Rule("default-hidden", "표면", "info", "설명에 없는 기본값",
         "기본값이 있는데 설명에 그 값이 없는지 본다.",
         "기본값을 설명에 적는 것이 관례지만, 스키마의 default 만으로 충분한 클라이언트도 있다.", _default_hidden),
    # 이름
    Rule("tool-name-collision", "이름", "block", "툴 이름이 겹친다",
         "operationId 를 정규화했을 때 같은 이름이 되는 조작을 찾는다.",
         "클라이언트가 이름을 다르게 만든다면 겹치지 않지만, 표준 MCP 는 이름이 유일해야 한다.", _name_collision),
    Rule("tool-name-too-long", "이름", "warn", "툴 이름이 64자를 넘는다",
         "이름 길이를 잰다.",
         "64자 이하면 넘긴다.", _name_long),
    Rule("tool-name-vague", "이름", "warn", "이름에 대상이 없다",
         "동사·버전·채움말을 뺀 뒤 남는 말이 있는지 본다.",
         "'get' 하나로 끝나는 범용 툴을 의도했다면 이름을 바꿔야 한다 — 이 규칙은 의도를 모른다.", _name_vague),
    Rule("tool-name-versioned", "이름", "info", "이름에 버전이 들어갔다",
         "이름 토큰에 v1·v2 같은 버전이 있는지 본다.",
         "버전을 나란히 노출하는 것이 의도면 괜찮다 — 그 경우 version-alias 가 함께 걸린다.", _name_versioned),
    Rule("path-param-undeclared", "이름", "block", "경로 파라미터가 선언되지 않았다",
         "경로의 {이름} 이 parameters 에 있는지 본다.",
         "경로에 중괄호가 없으면 해당 없다.", _path_param),
    # 중복
    Rule("duplicate-operation", "중복", "block", "같은 조작이 두 번 선언됐다",
         "메서드+경로가 중복인지 본다.",
         "YAML 에서 키가 중복되면 파서가 하나만 남긴다 — 그 경우 이 규칙은 보지 못한다.", _duplicate_operation),
    Rule("near-duplicate-tools", "중복", "warn", "거의 같은 툴 두 개",
         "이름·설명 단어의 자카드 유사도 0.86 이상인 쌍을 찾는다.",
         "설명이 짧으면 유사도가 과대평가된다 — 단어 2개 이하는 비교하지 않는다.", _near_duplicate),
    Rule("version-alias", "중복", "warn", "버전만 다른 같은 경로",
         "경로에서 /vN 을 지운 뒤 같은 메서드·경로가 되는지 본다.",
         "두 버전을 동시에 지원하는 것이 제품 결정이면 괜찮다 — 툴 표면은 두 배가 된다.", _version_alias),
    Rule("crud-overexposure", "중복", "info", "한 리소스에 메서드가 5종 이상",
         "리소스별 메서드 종류를 센다.",
         "리소스가 원래 CRUD 다섯 가지를 다 가지는 것이 자연스럽다 — 묶을 후보라는 뜻이지 오류가 아니다.", _crud_overexposure),
    Rule("list-search-overlap", "중복", "info", "목록과 검색이 따로 있다",
         "/search 경로와 같은 리소스의 GET 목록을 찾는다.",
         "검색이 완전히 다른 인덱스를 쓰면 분리가 맞다 — 이 규칙은 경로만 본다.", _list_search_overlap),
    Rule("deprecated-exposed", "중복", "warn", "폐기 예정 조작을 노출했다",
         "deprecated: true 인 조작을 찾는다.",
         "폐기했지만 당분간 필요한 경우가 있다 — 그 판단은 사람 몫이다.", _deprecated),
    # 계약
    Rule("no-error-schema", "계약", "warn", "성공 스키마만 있고 에러 스키마가 없다",
         "2xx 스키마가 있는 조작 중 4xx/5xx 스키마가 없는 것을 찾는다.",
         "에러를 상태 코드로만 돌려주는 API 는 본문이 없다 — 그 경우 모델은 코드를 읽는다.", _no_error_schema),
    Rule("no-4xx-at-all", "계약", "info", "4xx 를 하나도 선언하지 않았다",
         "전체 조작에 4xx/5xx 가 있는지 본다.",
         "스펙이 에러를 공통 컴포넌트로만 두고 조작에 붙이지 않을 수 있다 — 그 경우 이 규칙이 오판한다.", _no_4xx),
    Rule("auth-undeclared", "계약", "block", "쓰기 조작이 있는데 인증이 선언되지 않았다",
         "securitySchemes 유무와 쓰기 조작 수를 함께 본다.",
         "정말 공개 API 면 인증이 없는 것이 맞다 — 그러면 이 경고는 틀린 것이다.", _auth_undeclared),
    Rule("destructive-without-warning", "계약", "warn", "삭제 설명에 경고가 없다",
         "DELETE 조작의 설명에 삭제·되돌릴 수 없음 표시가 있는지 본다.",
         "이미 이름이 delete 로 시작해 자명하면 사람은 알지만, 모델은 확인을 요구하라는 지시가 필요하다.", _destructive),
    Rule("no-pagination", "계약", "warn", "목록인데 페이지 파라미터가 없다",
         "경로 파라미터 없는 GET 이 배열을 돌려주는데 page·limit·cursor 가 없는지 본다.",
         "서버가 항상 작은 목록만 돌려주면 문제가 아니다 — 그 약속이 스펙에 적혀 있어야 한다.", _pagination),
    Rule("unbounded-response", "계약", "info", "응답 배열에 상한이 없다",
         "성공 응답이 배열인데 maxItems 가 없는지 본다.",
         "서버가 별도 한도를 두면 스펙만으로는 알 수 없다.", _unbounded_response),
    Rule("body-required-missing", "계약", "warn", "본문에 required 가 없다",
         "본문 속성이 있는데 required 목록이 없는지 본다.",
         "빈 본문이 정말 허용되면 문제가 아니다.", _body_required_missing),
    Rule("rate-limit-undeclared", "계약", "info", "429 를 선언하지 않았다",
         "429 응답이 어디에도 있는지 본다.",
         "한도가 없는 내부 API 는 429 가 없다.", _rate_limit),
    Rule("idempotency-missing", "계약", "info", "생성에 idempotency key 가 없다",
         "POST 생성 조작에 idempotency 파라미터·헤더가 있는지 본다.",
         "중복 생성이 무해한 리소스(로그 등)는 필요 없다.", _idempotency),
    Rule("error-shape-inconsistent", "계약", "info", "에러 응답 모양이 여러 가지",
         "4xx/5xx 스키마의 속성 키 조합을 센다.",
         "상태 코드별로 다른 형식이 의도일 수 있다 — 3가지 미만이면 넘긴다.", _error_shape),
    Rule("binary-in-json", "계약", "info", "JSON 응답에 binary",
         "2xx 스키마의 format: binary 와 content-type 을 본다.",
         "base64 로 인코딩해 JSON 에 넣는 설계면 의도다 — 그러면 format 은 byte 다.", _binary_json),
    Rule("param-description-missing", "계약", "warn", "파라미터 설명이 없다",
         "파라미터 4개 이상인 조작에서 설명 없는 비율을 본다.",
         "이름이 자명한 경우가 많다 — 50% 이하면 넘긴다.", _param_desc),
    Rule("single-value-enum", "계약", "warn", "값이 하나뿐인 enum",
         "enum 의 값이 1개인 파라미터를 찾는다.",
         "API 가 나중에 값을 늘릴 자리로 남겨 둔 것일 수 있다 — 지금은 선택지가 아니다.", _single_value_enum),
    Rule("untyped-param", "계약", "warn", "타입 없는 파라미터",
         "schema type 이 없는 파라미터를 찾는다.",
         "자유 형식(JSON 문자열)을 의도했다면 type: string 이 맞다 — 이 규칙은 선언이 없을 때만 말한다.", _untyped_param),
    Rule("path-verb", "이름", "info", "경로에 동사",
         "경로 조각에 get·create 같은 동사가 있는지 본다.",
         "RPC 스타일 API 는 경로에 동사를 쓰는 것이 규칙이다 — 그 경우 이름이 중복될 뿐이다.", _path_verb),
    Rule("deep-path", "이름", "info", "경로가 5단계보다 깊다",
         "경로 조각 수를 센다.",
         "리소스 계층이 원래 깊은 API 가 있다 — 5단계 이하면 넘긴다.", _deep_path),
    Rule("no-tags", "중복", "info", "태그가 거의 없다",
         "태그 없는 조작의 비율을 본다.",
         "경로가 곧 리소스인 단순 API 는 태그가 없어도 묶을 수 있다.", _no_tags),
    Rule("error-code-in-200", "계약", "info", "실패를 200 으로 돌려준다",
         "4xx 가 없고 2xx 스키마에 error·code·success 같은 속성이 있는지 본다.",
         "결과 코드를 본문에 담는 API 설계가 있다 — 그러면 모델이 코드를 읽어야 한다.", _error_in_200),
]

CATALOG = {rule.id: rule for rule in RULES}


def by_chapter() -> dict[str, list[Rule]]:
    out: dict[str, list[Rule]] = {}
    for rule in RULES:
        out.setdefault(rule.chapter, []).append(rule)
    return out


def counts() -> dict[str, int]:
    out = {"total": len(RULES)}
    for rule in RULES:
        out[rule.severity] = out.get(rule.severity, 0) + 1
    return out


def get(rule_id: str) -> Rule:
    if rule_id not in CATALOG:
        raise KeyError(f"규칙이 없습니다: {rule_id}")
    return CATALOG[rule_id]
