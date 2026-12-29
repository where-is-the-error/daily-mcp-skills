"""MCP 배선 — 스물두 개 툴. Protobuf/gRPC 스키마를 붙이기 전에 읽고 잰다.

    python -m proto_guard.server

    {"mcpServers": {"proto-guard": {
      "command": "python", "args": ["-m", "proto_guard.server"],
      "env": {"PROTO_GUARD_DIR": "/path/to/proto-bundle"}}}}

`PROTO_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않는다.
네트워크를 쓰지 않고, 아무것도 실행하지 않으며, 원본은 건드리지 않는다 — 새 폴더만 쓴다.
"""

from __future__ import annotations

import functools
import json
import os
from pathlib import Path

from . import audit as audit_mod
from . import fix as fix_mod
from . import report
from .bundle import Bundle, add_source, build, load_bundle_dir, load_baseline_dir, load_proto_file
from .diff import classify, diff_bundle
from .errors import ProtoGuardError
from .model import Model
from .rule_defs import AREA_ORDER, BLOCK, HOLD, NOTE, RULES, WARN
from .surface import mcp_tools as surface_tools
from .surface import message_schema, schema_by_name, surface_summary

try:
    from mcp.server.mcpserver import MCPServer
except Exception as exc:  # pragma: no cover
    raise SystemExit("mcp 패키지가 필요합니다: pip install 'mcp>=2.3,<3'") from exc

TOOL_COUNT = 22

mcp = MCPServer(
    name="proto-guard",
    title="proto-guard",
    version="0.1.0",
    instructions=(
        "Protobuf(.proto)·gRPC 스키마를 배포 전에 읽고 잽니다. 네트워크·실행 없음. "
        "load_bundle(폴더) 또는 load_proto·load_baseline 으로 묶음을 모읍니다. "
        "list_files·list_messages·inspect_message·list_services·inspect_service·find_symbol 로 스키마를 살펴보고, "
        "json_surface 로 메시지의 ProtoJSON JSON Schema 를, mcp_tools 로 RPC 를 MCP 툴 입력 스키마로 투영합니다. "
        "compare_baseline 은 기준선 대비 breaking/dangerous/compatible 변화를, audit 은 점수·판정과 걸린 규칙 "
        f"{sum(1 for _ in RULES)}종을, findings 로 영역·심각도별 목록을 봅니다. "
        "harden_plan 은 자동/사람 몫을 나누고, write_fixed 는 뜻이 보존되는 수정본만 새 폴더에 쓰고 다시 읽어 채점하며 "
        "compare_audits 로 전/후를 비교합니다. 기준선이 없으면 호환성 비교는 '확인(hold)' 으로 남겨 통과로 바꾸지 않습니다."
    ),
)

_BUNDLE = Bundle()
_STATE: dict = {"last": None, "baseline": None}


def safe(fn):
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, FileNotFoundError, FileExistsError, KeyError, OSError, ProtoGuardError) as exc:
            return f"오류: {exc}"
    return inner


def _root() -> Path | None:
    root = os.environ.get("PROTO_GUARD_DIR")
    return Path(root).expanduser().resolve() if root else None


def _inside(path: str | Path) -> Path:
    root = _root()
    candidate = Path(path).expanduser()
    if root and not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if root:
        try:
            resolved.relative_to(root)
        except ValueError:
            raise ValueError(f"{path} 는 PROTO_GUARD_DIR 밖입니다")
    return resolved


def _need_anything() -> None:
    if not _BUNDLE.has_anything():
        raise ValueError("먼저 묶음을 불러오세요 (load_bundle · load_proto)")


def _opened(label: str) -> str:
    result = audit_mod.audit_bundle(_BUNDLE)
    _STATE["baseline"] = _STATE.get("last")
    _STATE["last"] = result
    lines = [f"열었습니다 — {label}", report.header(_BUNDLE, result), result.summary_line(),
             result.diff.summary_line(), ""]
    lines.extend(report.finding_lines(result, limit=4))
    return "\n".join(lines)


# --------------------------------------------------------------------------- 불러오기


@mcp.tool()
@safe
def reset() -> str:
    """불러온 .proto·기준선을 전부 지운다."""
    global _BUNDLE
    _BUNDLE = Bundle()
    _STATE["last"] = None
    _STATE["baseline"] = None
    return "초기화했습니다 — 파일 없음 · 기준선 없음"


@mcp.tool()
@safe
def load_bundle(path: str) -> str:
    """폴더 하나를 묶음으로 읽는다 — baseline/ 밖의 **/*.proto 와 baseline/**/*.proto."""
    resolved = _inside(path)
    if not resolved.is_dir():
        raise ValueError(f"{path} 는 폴더가 아닙니다")
    global _BUNDLE
    _BUNDLE = load_bundle_dir(resolved)
    return _opened(f"묶음 {resolved}")


@mcp.tool()
@safe
def load_proto(text: str, name: str = "sample.proto") -> str:
    """.proto 소스 텍스트를 현재 묶음에 더한다 (한 파일)."""
    if not name.endswith(".proto"):
        name += ".proto"
    add_source(_BUNDLE, name, text)
    return _opened(f"파일 {name}")


@mcp.tool()
@safe
def load_baseline(text: str, name: str = "baseline.proto") -> str:
    """기준선 .proto 소스 텍스트를 더한다 — 새 파일과 비교해 breaking/dangerous/compatible 을 계산한다."""
    if not name.endswith(".proto"):
        name += ".proto"
    add_source(_BUNDLE, name, text, baseline=True)
    return _opened(f"기준선 {name}")


# --------------------------------------------------------------------------- 스키마 살펴보기


@mcp.tool()
@safe
def list_files() -> str:
    """불러온 .proto 파일 목록 — 구문·package·메시지/필드/enum/서비스 수·import."""
    _need_anything()
    model = _BUNDLE.model
    lines: list[str] = []
    for path in sorted(set(_BUNDLE.sources) | set(model.files)):
        if path in _BUNDLE.errors:
            msg, line, _ = _BUNDLE.errors[path]
            lines.append(f"  {path} — 구문 오류: {msg} (줄 {line})")
            continue
        info = model.files.get(path)
        if info is None:
            continue
        msgs = _count_messages(info.messages)
        fields = sum(len(m.fields) for m in _walk_messages(info.messages))
        svcs = sum(len(s.methods) for s in info.services)
        lines.append(f"  {path} — {info.syntax} · package {info.package or '(없음)'} · "
                     f"메시지 {msgs} · 필드 {fields} · enum {len(info.enums)} · 서비스 {len(info.services)} "
                     f"(메서드 {svcs}) · import {len(info.imports)}")
    return "\n".join(lines) if lines else "파일이 없습니다"


def _walk_messages(messages):
    for m in messages:
        yield m
        yield from _walk_messages(m.nested_messages)


def _count_messages(messages) -> int:
    return sum(1 for _ in _walk_messages(messages))


@mcp.tool()
@safe
def list_messages(prefix: str = "") -> str:
    """메시지 목록 (전체 이름·필드 수·oneof·한 줄 설명). prefix 로 이름을 거른다."""
    _need_anything()
    lines = []
    for fq, msg in sorted(_MODEL().messages.items()):
        if prefix and prefix not in fq:
            continue
        tag = " [리소스 후보]" if fq in _resource_candidates(_MODEL()) else ""
        desc = msg.comment.splitlines()[0] if msg.comment else ""
        lines.append(f"  {fq}{tag} — 필드 {len(msg.fields)} · oneof {len(msg.oneofs)}"
                     + (f" · {desc}" if desc else ""))
    return "\n".join(lines) if lines else "맞는 메시지가 없습니다"


def _MODEL() -> Model:
    return _BUNDLE.model


def _resource_candidates(model: Model) -> set[str]:
    from .lint import AipLinter
    al = AipLinter(_BUNDLE)
    return al._resource_candidates()


@mcp.tool()
@safe
def inspect_message(name: str) -> str:
    """메시지 하나 — 필드(번호·이름·타입·라벨·JSON 이름·옵션)·oneof·reserved·중첩 타입·설명."""
    _need_anything()
    msg = _MODEL().message(name)
    if msg is None:
        raise ValueError(f"메시지를 찾을 수 없습니다: {name}")
    lines = [f"메시지 {msg.fq_name} ({msg.file_path} 줄 {msg.line})"]
    if msg.comment:
        lines.append(f"  설명: {msg.comment.splitlines()[0]}")
    if msg.reserved_ranges or msg.reserved_names:
        rng = ", ".join(f"{a} to {b if b is not None else 'max'}" for a, b in msg.reserved_ranges)
        names = ", ".join(sorted(msg.reserved_names))
        lines.append(f"  reserved: {rng or '—'} / {names or '—'}")
    for fld in msg.fields:
        label = fld.label
        opts = []
        if fld.deprecated():
            opts.append("deprecated")
        if fld.explicit_optional:
            opts.append("explicit optional")
        for beh in fld.field_behaviors():
            opts.append(beh)
        if fld.oneof:
            opts.append(f"oneof {fld.oneof}")
        lines.append(f"  {fld.number:>4}  {fld.name:<24} {fld.type_str:<34} {label:<9} json={fld.json_name}"
                     + (f"  [{', '.join(opts)}]" if opts else ""))
    for sub in msg.nested_messages:
        lines.append(f"  중첩 메시지: {sub.fq_name}")
    for en in msg.nested_enums:
        lines.append(f"  중첩 enum: {en.fq_name} ({len(en.values)}값)")
    return "\n".join(lines)


@mcp.tool()
@safe
def list_services() -> str:
    """서비스·RPC 목록 — 입력 → 출력·스트리밍·HTTP 매핑."""
    _need_anything()
    lines = []
    for fq, svc in sorted(_MODEL().services.items()):
        lines.append(f"  {fq} ({svc.file_path} 줄 {svc.line}) — 메서드 {len(svc.methods)}")
        for m in svc.methods:
            stream = ""
            if m.client_streaming or m.server_streaming:
                stream = f" [{'bidi' if m.client_streaming and m.server_streaming else ('client' if m.client_streaming else 'server')}-stream]"
            lines.append(f"    rpc {m.name}({m.input_type_str}) returns ({m.output_type_str}){stream}")
    return "\n".join(lines) if lines else "서비스가 없습니다"


@mcp.tool()
@safe
def inspect_service(name: str) -> str:
    """서비스 하나 — 메서드별 입력/출력·스트리밍·google.api.http 매핑·설명."""
    _need_anything()
    svc = _MODEL().service(name)
    if svc is None:
        raise ValueError(f"서비스를 찾을 수 없습니다: {name}")
    lines = [f"서비스 {svc.fq_name} ({svc.file_path} 줄 {svc.line})"]
    if svc.comment:
        lines.append(f"  설명: {svc.comment.splitlines()[0]}")
    for m in svc.methods:
        lines.append(f"  rpc {m.name}  {m.input_fq or m.input_type_str} → {m.output_fq or m.output_type_str}")
        if m.comment:
            lines.append(f"    설명: {m.comment.splitlines()[0]}")
        http = m.http_rule()
        if http:
            verb, path, body = http
            lines.append(f"    http: {verb.upper()} {path}" + (f' body="{body}"' if body else ""))
        if m.client_streaming or m.server_streaming:
            lines.append(f"    streaming: client={m.client_streaming} server={m.server_streaming}")
    return "\n".join(lines)


@mcp.tool()
@safe
def find_symbol(query: str, limit: int = 30) -> str:
    """메시지·enum·서비스·필드·RPC 를 이름 일부로 찾는다."""
    _need_anything()
    model = _MODEL()
    q = query.lower()
    hits: list[str] = []
    for fq, msg in sorted(model.messages.items()):
        if q in fq.lower():
            hits.append(f"  message {fq}")
        for fld in msg.fields:
            if q in fld.name.lower() or q in fld.json_name.lower():
                hits.append(f"  field {msg.fq_name}.{fld.name} : {fld.type_str} = {fld.number} (json {fld.json_name})")
    for fq, en in sorted(model.enums.items()):
        if q in fq.lower():
            hits.append(f"  enum {fq}")
        for v in en.values:
            if q in v.name.lower():
                hits.append(f"  enum value {en.fq_name}.{v.name} = {v.number}")
    for fq, svc in sorted(model.services.items()):
        if q in fq.lower():
            hits.append(f"  service {fq}")
        for m in svc.methods:
            if q in m.name.lower():
                hits.append(f"  rpc {svc.fq_name}.{m.name} ({m.input_type_str}) → {m.output_type_str}")
    if not hits:
        return f"'{query}' 에 맞는 심볼이 없습니다"
    out = hits[:limit]
    if len(hits) > limit:
        out.append(f"  … 나머지 {len(hits) - limit}건")
    return "\n".join(out)


# --------------------------------------------------------------------------- JSON·MCP 표면


@mcp.tool()
@safe
def json_surface(message: str = "") -> str:
    """메시지 하나의 ProtoJSON JSON Schema(64비트 정수=문자열, bytes=base64, enum=이름, oneof=평평).
    message 를 비우면 투영 가능한 메시지 목록을 보여준다."""
    _need_anything()
    model = _MODEL()
    if not message:
        lines = [f"메시지 {len(model.messages)}개를 JSON Schema 로 투영할 수 있습니다:",
                 "  " + ", ".join(sorted(model.messages)[:40]) + (" …" if len(model.messages) > 40 else "")]
        return "\n".join(lines)
    schema = schema_by_name(model, message)
    return json.dumps(schema, ensure_ascii=False, indent=2)


@mcp.tool()
@safe
def mcp_tools() -> str:
    """RPC 를 MCP 툴로 투영한 목록 — 이름(snake_case)·설명·입력 스키마 필드·힌트. 스트리밍 RPC 는 제외."""
    _need_anything()
    model = _MODEL()
    summary = surface_summary(model)
    lines = [f"MCP 툴 {summary['tools']}개 (스트리밍 제외 {summary['streaming_skipped']}개)"
             + (f" · 이름 충돌: {', '.join(summary['collisions'])}" if summary["collisions"] else "")]
    for tool in surface_tools(model):
        ann = tool["annotations"]
        hints = ", ".join(k for k, v in ann.items() if v)
        props = tool["inputSchema"].get("properties", {})
        req = tool["inputSchema"].get("required", [])
        lines.append(f"  {tool['name']} — {tool['service']}.{tool['method']}")
        lines.append(f"    설명: {tool['description'] or '(설명 없음)'}")
        lines.append(f"    입력 {len(props)}필드 (필수 {', '.join(req) or '없음'}) · {hints or '힌트 없음'}")
    return "\n".join(lines)


# --------------------------------------------------------------------------- 감사·diff


@mcp.tool()
@safe
def compare_baseline(limit: int = 30) -> str:
    """기준선 대비 breaking/dangerous/compatible 변화 목록."""
    _need_anything()
    result = diff_bundle(_BUNDLE)
    return "\n".join(report.diff_lines(result, limit=limit))


@mcp.tool()
@safe
def audit(limit: int = 20, grouped: bool = False) -> str:
    """점수·판정(통과/주의/보류)과 걸린 규칙 — limit 건까지, grouped=True 면 규칙별로 묶어서."""
    _need_anything()
    result = audit_mod.audit_bundle(_BUNDLE)
    _STATE["baseline"] = _STATE.get("last")
    _STATE["last"] = result
    lines = [report.header(_BUNDLE, result), result.summary_line(), result.diff.summary_line()]
    if grouped:
        lines.extend(report.grouped_lines(result, limit=limit))
    else:
        lines.extend(report.finding_lines(result, limit=limit))
    return "\n".join(lines)


@mcp.tool()
@safe
def findings(area: str = "", severity: str = "") -> str:
    """걸린 규칙 목록 — area(file·message·enum·service·aip·json·diff) · severity(block·warn·note·hold) 로 거른다."""
    _need_anything()
    if area and area not in AREA_ORDER:
        raise ValueError(f"그런 영역이 없습니다: {area} — {', '.join(AREA_ORDER)}")
    if severity and severity not in (BLOCK, WARN, NOTE, HOLD):
        raise ValueError("severity 는 block · warn · note · hold 중 하나입니다")
    result = audit_mod.audit_bundle(_BUNDLE)
    lines = report.finding_lines(result.findings, limit=400, area=area or None,
                                 severity=severity or None)
    if not lines:
        return "걸린 규칙이 없습니다"
    return "\n".join(lines) + f"\n— {len(lines)}건"


# --------------------------------------------------------------------------- 고치기·검증


@mcp.tool()
@safe
def harden_plan() -> str:
    """걸린 규칙을 자동 수정 가능과 사람 몫으로 나눈다."""
    _need_anything()
    result = audit_mod.audit_bundle(_BUNDLE)
    items = fix_mod.plan_fixes(_BUNDLE, result)
    auto = [i for i in items if i.auto]
    lines = [f"자동 {len(auto)}건 · 사람 {len(items) - len(auto)}건"]
    for it in items[:60]:
        tag = "자동" if it.auto else "사람"
        lines.append(f"  [{tag}] {it.rule}: {it.description} ({it.file} 줄 {it.line})")
    return "\n".join(lines)


@mcp.tool()
@safe
def write_fixed(out_dir: str) -> str:
    """자동 수정본을 새 폴더에 쓰고 다시 읽어 채점한다 (원본 불변·덮어쓰기 거부).
    자동으로 하는 것: 안 쓰는 import 삭제 · 빈 oneof 삭제 · proto3 enum 0 값 추가 ·
    enum allow_alias 추가 · 지운 필드/enum 값의 번호·이름 reserved."""
    _need_anything()
    if not _BUNDLE.source_dir:
        raise ValueError("폴더에서 load_bundle 한 묶음만 새 폴더에 쓸 수 있습니다")
    dest = _inside(out_dir)
    before = audit_mod.audit_bundle(_BUNDLE)
    outcome = fix_mod.write_fixed(_BUNDLE.source_dir, dest)
    _STATE["baseline"] = before
    _STATE["last"] = outcome["after"]
    comp = outcome["comparison"]
    lines = [f"새 폴더: {outcome['out']}",
             f"자동 적용 {len(outcome['applied'])}건 · 바뀐 파일 {len(outcome['files_changed'])}개"]
    for it in outcome["applied"]:
        lines.append(f"  자동 [{it.rule}] {it.description} ({it.file} 줄 {it.line})")
    lines.append(f"before: {before.summary_line()}")
    lines.append(f"after : {outcome['after'].summary_line()}")
    lines.append(f"해결 규칙 {comp['resolved_rule_count']}종 (지적 {comp['resolved_finding_count']}건) · "
                 f"새로 생김(막음·주의) {len(comp['new_rules'])}종 · 호환 참고 {len(comp['new_notes'])}종")
    return "\n".join(lines)


@mcp.tool()
@safe
def compare_audits() -> str:
    """이전과 마지막 audit 을 비교 — 해결·새로 생김·남음."""
    _need_anything()
    if _STATE.get("last") is None:
        _STATE["last"] = audit_mod.audit_bundle(_BUNDLE)
    if _STATE.get("baseline") is None:
        return "이전 결과가 없습니다 — 첫 audit 입니다. " + _STATE["last"].summary_line()
    comp = fix_mod.compare_audits(_STATE["baseline"], _STATE["last"])
    lines = [f"점수 {comp['score'][0]} → {comp['score'][1]} · 판정 {comp['verdict'][0]} → {comp['verdict'][1]}",
             f"해결 규칙 {comp['resolved_rule_count']}종 (지적 {comp['resolved_finding_count']}건) · "
             f"새로 생김 {len(comp['new_rules'])}종 · 남은 규칙 {comp['after_rules_hit']}종"]
    if comp["new_rules"]:
        lines.append("새로 생김: " + ", ".join(comp["new_rules"]))
    return "\n".join(lines)


@mcp.tool()
@safe
def verification_plan() -> str:
    """밖에서 실제로 확인할 순서 — protoc/buf 컴파일·breaking·lint, 와이어 왕복, 소비자 테스트."""
    _need_anything()
    model = _MODEL()
    msg_count = len(model.messages)
    svc_count = len(model.services)
    method_count = sum(len(s.methods) for s in model.services.values())
    lines = [
        "이 도구는 아무것도 실행하지 않았습니다. 밖에서 확인할 순서:",
        f"1. 컴파일 — protoc / buf build 로 {msg_count}개 메시지·{svc_count}개 서비스({method_count} RPC)를 실제 빌드",
        "2. 버전 검사 — buf breaking --against <기준선 git ref> (또는 protoc descriptor 비교)",
        "3. 스타일 — buf lint / api-linter (이 도구의 AIP 규칙과 교차 확인)",
        "4. 와이어 왕복 — 낡은 작성자 → 새 읽기, 새 작성자 → 낡은 읽기, 낡은 읽기→수정→다시 쓰기에서 모르는 필드 보존",
        "5. ProtoJSON 왕복 — 필드 이름·enum 이름·64비트 정수 문자열·oneof 모양 확인",
        "6. gRPC 동작 — 데드라인·취소·재시도(멱등성)·상태 코드·스트리밍 수명주기는 스키마 밖이라 별도 테스트",
        "7. 배포 순서 — 읽기(reader) 먼저 → 쓰기(writer) → 구 필드 제거는 rollback 창이 닫힌 뒤 reserved 와 함께",
    ]
    return "\n".join(lines)


# --------------------------------------------------------------------------- 카탈로그


@mcp.tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 목록과 개수. area: file·message·enum·service·aip·json·diff."""
    if area and area not in AREA_ORDER:
        raise ValueError(f"그런 영역이 없습니다: {area} — {', '.join(AREA_ORDER)}")
    return "\n".join(report.catalog_lines(area or None))


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나의 제목·영역·심각도·자동수정 여부."""
    if rule not in RULES:
        raise ValueError(f"그런 규칙이 없습니다: {rule}")
    return "\n".join(report.explain_lines(rule))


@mcp.tool()
@safe
def overview() -> str:
    """이 서버가 무엇을 하고 무엇을 하지 않는지 (불러온 묶음이 있으면 요약도)."""
    text = "\n".join(report.overview_lines(_BUNDLE if _BUNDLE.has_anything() else None))
    if _BUNDLE.has_anything():
        result = audit_mod.audit_bundle(_BUNDLE)
        text += "\n\n" + report.header(_BUNDLE, result) + "\n" + result.summary_line()
    return text


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
