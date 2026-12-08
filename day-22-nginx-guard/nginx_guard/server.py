"""MCP 배선 — 열네 툴. 읽기만 하고, 설정 파일을 고치지 않는다.

    python -m nginx_guard.server

    {"mcpServers": {"nginx-guard": {
      "command": "python", "args": ["-m", "nginx_guard.server"],
      "env": {"NGINX_GUARD_DIR": "/path/to/nginx"}}}}

`NGINX_GUARD_DIR` 를 주면 경로가 그 폴더 안으로 제한된다. 이 서버는 파일을 쓰지 않고,
`nginx -t` 를 대신 실행하지도 않는다 — 문법·라우팅을 직접 계산하고, 계산하지 못한 것은
'모른다'고 말한다.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import report
from .audit import audit, compare
from .model import Model, load_model
from .resolver import Request, resolve
from .rules import RULES

LIMITS = """이 도구가 서는 자리와 모르는 것
· 설정의 뜻을 계산합니다 — nginx 를 띄우지 않습니다. `map`·`if`·변수는 아는 것만 계산하고 나머지는 '모른다'고 적습니다.
· 파일을 고치지 않습니다. 새 파일도 쓰지 않습니다. 고칠 방법만 보여 줍니다.
· 인증서·비밀 키 파일의 내용을 읽지 않습니다. 경로가 설정에 있는지만 봅니다.
· 정적 파일 존재는 `root` 폴더를 줬을 때만 확인합니다. 안 주면 `try_files` 의 파일 검사 결과를 모른다고 남깁니다.
· nginx 정규식은 PCRE, 여기서는 Python `re` 입니다. 문법이 다른 패턴은 '읽지 못했다'고 남깁니다.
· `include` 의 상대 경로는 설정 파일이 있는 폴더 기준입니다 — nginx 기본 prefix 와 다를 수 있습니다."""

mcp = MCPServer(
    name="nginx-guard",
    title="nginx-guard",
    version="0.1.0",
    instructions=(
        "배포 전에 nginx 설정을 잽니다. open_config 로 설정을 열고, check 로 점수·판정(통과/주의/보류)을 냅니다. "
        "resolve_request 는 요청 하나가 어느 server·location·upstream 으로 가는지 계산하고, header_flow 는 "
        "`add_header` 상속으로 실제 나가는 헤더를 보여 줍니다. list_locations·list_servers·upstream_map·"
        "tls_summary 로 구조를 보고, compare_configs 로 고치기 전후를 견줍니다. 설정 파일은 고치지 않습니다."
    ),
)

_STATE: dict[str, object] = {}


def safe(fn):
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, FileNotFoundError, KeyError, OSError) as exc:
            return f"오류: {exc}"
    return inner


def _root() -> Path | None:
    root = os.environ.get("NGINX_GUARD_DIR")
    return Path(root).expanduser() if root else None


def _resolve_path(path: str) -> str:
    root = _root()
    candidate = Path(path).expanduser()
    if root and not candidate.is_absolute():
        candidate = root / candidate
    if root:
        try:
            candidate.resolve().relative_to(root.resolve())
        except ValueError:
            raise ValueError(f"{path} 는 NGINX_GUARD_DIR 밖입니다")
    if not candidate.exists():
        raise FileNotFoundError(str(candidate))
    if candidate.is_dir():
        candidate = candidate / "nginx.conf"
        if not candidate.exists():
            raise FileNotFoundError(str(candidate))
    return str(candidate)


def _load(path: str, prefix: str = "") -> Model:
    return load_model(_resolve_path(path), prefix=prefix or None)


def _model(prefix: str = "") -> Model:
    model = _STATE.get("model")
    if model is None:
        raise ValueError("먼저 open_config 로 설정을 여세요 (또는 path 를 주세요)")
    return model


def _audit(model: Model):
    cached = _STATE.get("audit")
    if cached is None or _STATE.get("audit_model") is not model:
        cached = audit(model)
        _STATE["audit"] = cached
        _STATE["audit_model"] = model
    return cached


@mcp.tool()
@safe
def open_config(path: str, prefix: str = "") -> str:
    """nginx.conf 를 열어 server·location·upstream·include 를 센다. 이후 툴은 path 를 생략할 수 있다."""
    model = _load(path, prefix)
    _STATE["model"] = model
    stats = model.summary()
    lines = [f"열었습니다: {model.loaded.root}",
             f"파일 {stats['files']} · server {stats['servers']} · location {stats['locations']} "
             f"· upstream {stats['upstreams']} · map {stats['maps']} · include {stats['includes']}"]
    if model.loaded.includes:
        for include in model.loaded.includes[:8]:
            state = "없음" if include.missing else f"{len(include.files)}개"
            lines.append(f"  include {include.pattern} → {state}")
    if model.errors:
        lines.append(f"문법 오류 {len(model.errors)}개 — check 로 자리를 본다")
    return "\n".join(lines)


@mcp.tool()
@safe
def check(path: str = "", prefix: str = "", limit: int = 12) -> str:
    """점수(0~100)·판정(통과/주의/보류)·발견을 낸다. path 를 주면 그 설정을 연다."""
    model = _load(path, prefix) if path else _model(prefix)
    if path:
        _STATE["model"] = model
    result = _audit(model)
    return report.render_summary(result, limit=limit)


@mcp.tool()
@safe
def find_findings(severity: str = "", rule: str = "", area: str = "", limit: int = 50) -> str:
    """발견을 severity(block/warn/info)·규칙 id·영역으로 걸러 한 줄씩."""
    result = _audit(_model())
    items = result.findings
    if severity:
        items = [f for f in items if f.severity == severity]
    if rule:
        items = [f for f in items if f.rule == rule]
    if area:
        items = [f for f in items if f.area == area]
    if not items:
        return "조건에 맞는 발견이 없습니다."
    lines = [report.finding_line(f) for f in items[: max(1, limit)]]
    if len(items) > limit:
        lines.append(f"... 외 {len(items) - limit}건")
    return "\n".join(lines)


@mcp.tool()
@safe
def resolve_request(uri: str, host: str = "localhost", method: str = "GET",
                    port: int = 0, scheme: str = "http", root: str = "") -> str:
    """요청 하나가 어느 server·location·handler·upstream 으로 가는지, 넘기는 URI 와 함께."""
    model = _model()
    request = Request(uri=uri, host=host, method=method, port=port or None, scheme=scheme)
    return report.render_resolution(resolve(model, request, root_dir=root or None), model)


@mcp.tool()
@safe
def list_servers() -> str:
    """server 별 listen·server_name·location 수."""
    return report.render_servers(_model())


@mcp.tool()
@safe
def list_locations(server: str = "0") -> str:
    """한 server 의 location 트리 — 종류(=·^~·정규식·named)와 handler."""
    model = _model()
    target = report._server_by_ref(model, server)
    lines = [f"{', '.join(target.names)} — {target.file}:{target.line}"]
    for loc in target.locations:
        report._render_location(lines, loc, 1)
    return "\n".join(lines)


@mcp.tool()
@safe
def header_flow(uri: str, host: str = "localhost", method: str = "GET",
                port: int = 0, scheme: str = "http") -> str:
    """이 요청에 실제로 붙는 add_header — 상속으로 지워진 것까지."""
    model = _model()
    request = Request(uri=uri, host=host, method=method, port=port or None, scheme=scheme)
    return report.render_headers(model, request)


@mcp.tool()
@safe
def upstream_map() -> str:
    """upstream 별 server·가중치·backup·keepalive."""
    return report.render_upstreams(_model())


@mcp.tool()
@safe
def tls_summary() -> str:
    """ssl_protocols·ciphers·인증서 경로·HSTS 를 server 별로."""
    return report.render_tls(_model())


@mcp.tool()
@safe
def compare_configs(before: str, after: str, prefix: str = "") -> str:
    """고치기 전 설정과 후 설정을 견준다 — 점수·판정·해결된 규칙."""
    old = audit(_load(before, prefix))
    new = audit(_load(after, prefix))
    return report.render_compare(compare(old, new))


@mcp.tool()
@safe
def fix_plan(limit: int = 10) -> str:
    """무거운 것부터 고칠 순서 — 규칙·자리·고치는 법."""
    result = _audit(_model())
    if not result.fix_plan:
        return "고칠 것이 없습니다."
    lines = []
    for index, finding in enumerate(result.fix_plan[: max(1, limit)], start=1):
        lines.append(f"{index}. [{finding.severity}] {finding.rule}  {finding.where}")
        if finding.evidence:
            lines.append(f"   {finding.evidence}")
        lines.append(f"   → {finding.fix}")
    return "\n".join(lines)


@mcp.tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 목록 — 영역별 id·심각도·제목. area 로 거를 수 있다."""
    return report.render_rules(area)


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나의 왜·고치는 법·근거."""
    return report.render_explain(rule)


@mcp.tool()
@safe
def overview() -> str:
    """영역별 발견 수와 많이 걸린 규칙."""
    model = _model()
    return report.render_overview(model, _audit(model)) + "\n\n" + LIMITS


def main() -> None:  # pragma: no cover - 엔트리포인트
    mcp.run()


if __name__ == "__main__":  # pragma: no cover
    main()
