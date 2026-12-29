"""테스트 공용 도우미 — 문자열에서 묶음을 만들고 lint/diff/audit 를 돌린다."""

from __future__ import annotations

from pathlib import Path

from proto_guard.audit import audit_bundle
from proto_guard.bundle import Bundle, build
from proto_guard.diff import diff_bundle
from proto_guard.finding import Finding
from proto_guard.lint import lint_bundle

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


def p3(body: str, pkg: str = "acme.v1") -> str:
    return f'syntax = "proto3";\n\npackage {pkg};\n\n{body}\n'


def p2(body: str, pkg: str = "acme.v1") -> str:
    return f'syntax = "proto2";\n\npackage {pkg};\n\n{body}\n'


def bundle_of(files: dict[str, str] | str, baseline: dict[str, str] | str | None = None,
              name: str = "test.proto") -> Bundle:
    b = Bundle()
    if isinstance(files, str):
        b.sources = {name: files}
    else:
        b.sources = dict(files)
    if baseline is not None:
        if isinstance(baseline, str):
            b.baseline_sources = {name: baseline}
        else:
            b.baseline_sources = dict(baseline)
    build(b)
    return b


def lint_of(files: dict[str, str] | str, name: str = "test.proto") -> list[Finding]:
    return lint_bundle(bundle_of(files, name=name))


def hits(files: dict[str, str] | str, name: str = "test.proto") -> set[str]:
    return {f.rule for f in lint_of(files, name=name)}


def audit_of(files: dict[str, str] | str, baseline: dict[str, str] | str | None = None):
    return audit_bundle(bundle_of(files, baseline=baseline))


def diff_hits(base: dict[str, str] | str, cur: dict[str, str] | str,
              name: str = "test.proto") -> set[str]:
    return {f.rule for f in diff_bundle(bundle_of(cur, baseline=base, name=name)).findings}


def diff_of(base: dict[str, str] | str, cur: dict[str, str] | str, name: str = "test.proto"):
    return diff_bundle(bundle_of(cur, baseline=base, name=name))


def messages_of(files: dict[str, str] | str, name: str = "test.proto"):
    return bundle_of(files, name=name)


# 작은 서비스 픽스처: 요청·응답 이름을 명시한 메서드 하나
def service_snippet(method_decl: str, extra_messages: str = "", service_name: str = "TestService",
                    service_comment: str = "// Test service.\n", rpc_comment: str = "// RPC.\n") -> str:
    return p3(
        extra_messages
        + f"{service_comment}service {service_name} {{\n"
        + f"  {rpc_comment}{method_decl}\n"
        + "}\n"
    )
