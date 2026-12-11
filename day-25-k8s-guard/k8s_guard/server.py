"""MCP 배선 — 열일곱 툴. 읽기 전용: 파일도 클러스터도 고치지 않는다.

    python -m k8s_guard.server

    {"mcpServers": {"k8s-guard": {
      "command": "python", "args": ["-m", "k8s_guard.server"],
      "env": {"K8S_GUARD_DIR": "/path/to/manifests"}}}}

`K8S_GUARD_DIR` 를 주면 경로가 그 폴더 안으로 제한된다. 네트워크·kubectl 을 쓰지 않는다.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import report
from .audit import audit, compare
from .loader import load_bundle

mcp = MCPServer(
    name="k8s-guard",
    title="k8s-guard",
    version="0.1.0",
    instructions=(
        "쿠버네티스 매니페스트를 적용하기 전에 잽니다. open_bundle 로 폴더를 열고 release_gate 로 "
        "점수·판정(통과/주의/보류)을 냅니다. 문법이 아니라 결과를 봅니다: selector 가 파드 레이블과 "
        "맞는지, targetPort 이름이 컨테이너에 있는지, ConfigMap·Secret 키가 있는지, "
        "maxUnavailable 이 전부를 내리는지, PDB 가 드레인을 막는지. 클러스터에 접속하지 않고 "
        "아무것도 적용·수정하지 않습니다."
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
    root = os.environ.get("K8S_GUARD_DIR")
    return Path(root).expanduser().resolve() if root else None


def _resolve(path: str) -> str:
    root = _root()
    candidate = Path(path).expanduser()
    if root and not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if root:
        try:
            resolved.relative_to(root)
        except ValueError:
            raise ValueError(f"{path} 는 K8S_GUARD_DIR 밖입니다")
    if not resolved.exists():
        raise FileNotFoundError(str(resolved))
    return str(resolved)


def _open(path: str = ""):
    if path:
        bundle = load_bundle(_resolve(path))
        _STATE["bundle"] = bundle
        _STATE.pop("audit", None)
    bundle = _STATE.get("bundle")
    if bundle is None:
        raise ValueError("먼저 open_bundle 로 매니페스트 폴더를 여세요")
    return bundle


def _audit(path: str = ""):
    bundle = _open(path)
    if _STATE.get("audit") is None or _STATE.get("audit_for") is not bundle:
        _STATE["audit"] = audit(bundle)
        _STATE["audit_for"] = bundle
    return _STATE["audit"]


@mcp.tool()
@safe
def open_bundle(path: str) -> str:
    """매니페스트 폴더(또는 파일)를 연다. 이후 툴은 path 생략 가능."""
    bundle = _open(path)
    summary = bundle.summary()
    lines = [f"열었습니다: {summary['root']}",
             f"파일 {summary['files']}개 · 문서 {summary['documents']}개",
             "종류: " + " · ".join(f"{kind} {count}" for kind, count in list(summary["kinds"].items())[:12])]
    if summary["templated"]:
        lines.append(f"템플릿이라 건너뜀: {', '.join(summary['templated'][:5])}")
    if summary["errors"]:
        lines.append(f"읽지 못함: {', '.join(summary['errors'][:5])}")
    for note in bundle.notes[:5]:
        lines.append(f"  · {note}")
    return "\n".join(lines)


@mcp.tool()
@safe
def release_gate(path: str = "", limit: int = 10) -> str:
    """점수·판정·영향별 요약. path 를 주면 그 폴더를 연다."""
    return report.render_summary(_audit(path), limit=limit)


@mcp.tool()
@safe
def list_resources(path: str = "") -> str:
    """kind·namespace·이름·replicas 목록."""
    return report.render_resources(_audit(path))


@mcp.tool()
@safe
def find_problems(severity: str = "", rule: str = "", target: str = "", kind: str = "",
                  limit: int = 50) -> str:
    """발견을 심각도(block/warn/info)·규칙·대상·kind 로 걸러 한 줄씩."""
    result = _audit()
    items = result.filtered(severity=severity, rule=rule, target=target, kind=kind)
    return report.render_findings(result, items, limit=limit)


@mcp.tool()
@safe
def inspect_resource(query: str) -> str:
    """리소스 하나(이름 일부)의 요약과 걸린 것."""
    return report.render_resource(_audit(), query)


@mcp.tool()
@safe
def workload_report(path: str = "") -> str:
    """워크로드별 replicas·전략·업데이트 중 내려가는 파드 수·QoS·이미지."""
    return report.render_workloads(_audit(path))


@mcp.tool()
@safe
def placement_report(path: str = "") -> str:
    """컨테이너별 requests/limits·probe — QoS 와 스케줄 가능성."""
    return report.render_placement(_audit(path))


@mcp.tool()
@safe
def network_report(path: str = "") -> str:
    """Service selector 가 맞는 워크로드·파드 수, 포트, Ingress 배선."""
    return report.render_network(_audit(path))


@mcp.tool()
@safe
def config_report(path: str = "") -> str:
    """ConfigMap·Secret 참조와 키가 있는지."""
    return report.render_config(_audit(path))


@mcp.tool()
@safe
def storage_report(path: str = "") -> str:
    """PVC 크기·모드·StorageClass, RWO 를 여러 파드가 쓰는지."""
    return report.render_storage(_audit(path))


@mcp.tool()
@safe
def availability_report(path: str = "") -> str:
    """replicas·HPA·PDB — 드레인과 업데이트 때 몇 개가 내려가는지."""
    return report.render_availability(_audit(path))


@mcp.tool()
@safe
def security_report(path: str = "") -> str:
    """privileged·root·hostNetwork·capabilities·seccomp."""
    return report.render_security(_audit(path))


@mcp.tool()
@safe
def apply_order(path: str = "") -> str:
    """적용 순서 제안 + CRD/Namespace 순서 문제."""
    return report.render_order(_audit(path))


@mcp.tool()
@safe
def compare_bundles(before: str, after: str) -> str:
    """전/후 묶음 — selector 변경·PVC 축소·이미지·포트 이름 변경."""
    return report.render_compare(compare(_open(before), load_bundle(_resolve(after))))


@mcp.tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 목록 — 영역(문서/스키마/워크로드/배선/설정·비밀/저장/가용성/보안/적용 순서/변경)별."""
    return report.render_rules(area)


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나의 뜻·이유·고치는 법."""
    return report.render_rule(rule)


@mcp.tool()
@safe
def overview() -> str:
    """묶음 요약과 이 도구가 모르는 것."""
    return report.render_overview(_audit())


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
