"""MCP 배선 — 스물여섯 개 툴. SBOM(CycloneDX·SPDX)을 내보내기 전에 읽고 잰다.

    python -m sbom_guard.server

    {"mcpServers": {"sbom-guard": {
      "command": "python", "args": ["-m", "sbom_guard.server"],
      "env": {"SBOM_GUARD_DIR": "/path/to/sbom-bundle"}}}}

`SBOM_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않는다.
네트워크를 쓰지 않고, 아무것도 실행하지 않으며, 원본은 건드리지 않는다 — 새 폴더만 쓴다.
"""

from __future__ import annotations

import functools
import json
import os
from pathlib import Path

from . import audit as audit_mod
from . import report
from .diff import diff_sboms as diff_sboms_mod
from .errors import PurlError
from .fix import fix_document, write_fixed as write_fixed_mod
from .lint import lint_doc
from .purl import parse_purl
from .rule_defs import AREA_ORDER, BLOCK, HOLD, NOTE, RULES, WARN
from .sbom import Bundle, load_bundle_dir, load_file, load_text
from .spdx_expr import parse_expression

try:
    from mcp.server.mcpserver import MCPServer
except Exception as exc:  # pragma: no cover
    raise SystemExit("mcp 패키지가 필요합니다: pip install 'mcp>=2.3,<3'") from exc

TOOL_COUNT = 26

mcp = MCPServer(
    name="sbom-guard",
    title="sbom-guard",
    version="0.1.0",
    instructions=(
        "SBOM(CycloneDX JSON 1.2~1.7 · SPDX JSON 2.2/2.3)을 내보내기 전에 읽고 잽니다. "
        "읽기 전용 · 네트워크 없음 · 실행 없음. load_bundle(폴더) 또는 load_document(텍스트)로 묶음을 모읍니다. "
        "list_documents·stats·components_report·dependency_graph·license_report·completeness_report·"
        "vex_report·hash_report·doc_report 로 문서를 살펴보고, audit 는 점수·판정과 걸린 규칙 "
        f"{len(RULES)}종을, release_gate 는 통과/주의/보류 판정만, findings 는 영역·심각도별 목록을 봅니다. "
        "audit_file 은 경로의 문서 하나만 검사합니다. write_fixed 는 뜻이 보존되는 수정만 새 폴더에 쓰고 다시 채점하며, "
        "plan_fixes 는 쓸 수정 목록을 미리 보여 주고, compare_audits·compare_bundles 로 전/후를 비교합니다. "
        "diff_sboms 는 기준 SBOM 과 새 SBOM 의 컴포넌트·간선·취약점 변화를 봅니다. "
        "check_purl·check_spdx_expression 은 purl·SPDX 라이선스 식 하나를 읽습니다. "
        "XML·tag-value·SPDX 3.x 는 판정하지 않고 확인(hold)으로 남깁니다."
    ),
)

_BUNDLE = Bundle()
_STATE: dict = {"last": None, "prev": None, "compare": None}


def safe(fn):
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, FileNotFoundError, FileExistsError, KeyError, OSError) as exc:
            return f"오류: {exc}"
    return inner


def _root() -> Path | None:
    root = os.environ.get("SBOM_GUARD_DIR")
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
            raise ValueError(f"{path} 는 SBOM_GUARD_DIR 밖입니다")
    return resolved


def _need_anything() -> None:
    if not _BUNDLE.has_anything():
        raise ValueError("먼저 묶음을 불러오세요 (load_bundle · load_document)")


def _opened(label: str) -> str:
    result = audit_mod.audit_bundle(_BUNDLE)
    _STATE["prev"] = None
    _STATE["last"] = result
    lines = [f"열었습니다 — {label}", report.header(_BUNDLE, result), result.summary_line(), ""]
    lines.extend(report.finding_lines(result, limit=4))
    return "\n".join(lines)


# --------------------------------------------------------------------------- 불러오기


@mcp.tool()
@safe
def reset() -> str:
    """불러온 문서를 전부 지운다."""
    global _BUNDLE
    _BUNDLE = Bundle()
    _STATE.update({"last": None, "prev": None, "compare": None})
    return "초기화했습니다 — 문서 없음"


@mcp.tool()
@safe
def load_bundle(path: str) -> str:
    """폴더 하나를 묶음으로 읽는다 — baseline/ 밖의 문서와 baseline/ 안의 기준선."""
    global _BUNDLE
    resolved = _inside(path)
    _BUNDLE = load_bundle_dir(resolved)
    if not _BUNDLE.has_anything():
        raise ValueError(f"읽을 문서가 없습니다: {resolved}")
    return _opened(str(resolved))


@mcp.tool()
@safe
def load_document(text: str, name: str = "inline.json", baseline: bool = False) -> str:
    """문서 텍스트 하나(JSON)를 묶음에 더한다. name 은 파일 이름(경로 모양)."""
    if not text or not text.strip():
        raise ValueError("빈 문서입니다")
    _BUNDLE.add_text(name, text, baseline=baseline)
    return _opened(name)


# --------------------------------------------------------------------------- 문서 보기


@mcp.tool()
@safe
def list_documents() -> str:
    """불러온 문서와 기준선 목록 — 형식·버전·컴포넌트 수·크기."""
    _need_anything()
    return "\n".join(report.documents_lines(_BUNDLE))


@mcp.tool()
@safe
def stats() -> str:
    """문서·컴포넌트·간선·취약점·SPDX 패키지 수."""
    _need_anything()
    result = audit_mod.audit_bundle(_BUNDLE)
    return json.dumps({"header": report.header(_BUNDLE, result), **result.stats},
                      ensure_ascii=False, indent=2)


@mcp.tool()
@safe
def components_report(limit: int = 20) -> str:
    """컴포넌트 목록 — 이름@버전 · type · purl · 라이선스 수 · bom-ref."""
    _need_anything()
    lines: list[str] = []
    for doc in _BUNDLE.all_docs():
        if not doc.is_cyclonedx:
            continue
        d = doc.data or {}
        lines.append(f"# {doc.file}")
        rows = []
        stack = list(d.get("components") or [])
        while stack:
            c = stack.pop(0)
            if not isinstance(c, dict):
                continue
            sub = c.get("components")
            if isinstance(sub, list):
                stack[0:0] = sub
            nm = c.get("name") or "?"
            ver = c.get("version")
            purl = c.get("purl") or "-"
            lics = len(c.get("licenses") or [])
            ref = c.get("bom-ref") or "-"
            rows.append(f"  {nm}@{ver or '?'} · {c.get('type') or '?'} · purl {purl} · 라이선스 {lics} · ref {ref}")
        lines.extend(rows[:limit])
        if len(rows) > limit:
            lines.append(f"  … 외 {len(rows) - limit}개")
    if not lines:
        return "CycloneDX 문서가 없습니다"
    return "\n".join(lines)


@mcp.tool()
@safe
def dependency_graph() -> str:
    """CycloneDX 의존성 그래프 — 노드·간선·순환·끊긴 참조·닿지 않는 컴포넌트."""
    _need_anything()
    from .lint_cdx import _Ctx, _component_items, _known_refs
    from .graph import analyze as analyze_graph
    lines: list[str] = []
    for doc in _BUNDLE.all_docs():
        if not doc.is_cyclonedx:
            continue
        ctx = _Ctx(doc)
        items = _component_items(ctx)
        root = None
        meta = (doc.data or {}).get("metadata")
        if isinstance(meta, dict) and isinstance(meta.get("component"), dict):
            r = meta["component"].get("bom-ref")
            root = r if isinstance(r, str) and r else None
        rep = analyze_graph(_known_refs(ctx, items), (doc.data or {}).get("dependencies") or [], root)
        lines.append(f"# {doc.file}")
        lines.extend(report.graph_lines(rep))
    if not lines:
        return "CycloneDX 문서가 없습니다"
    return "\n".join(lines)


@mcp.tool()
@safe
def license_report() -> str:
    """라이선스 id·갈래 집계 (없음·카피레프트 포함)."""
    _need_anything()
    st = audit_mod.license_stats(_BUNDLE)
    lines = [f"컴포넌트·패키지 {st['total']} · 라이선스 없음 {st['missing']} · 카피레프트 {st['copyleft']}",
             "갈래: " + ", ".join(f"{k} {v}" for k, v in st["by_class"].items())]
    for k, v in list(st["by_id"].items())[:30]:
        lines.append(f"  {k:40} {v}")
    return "\n".join(lines)


@mcp.tool()
@safe
def completeness_report() -> str:
    """컴포넌트가 채운 비율 — 버전·식별자·해시·라이선스·공급자·작성자·그래프."""
    _need_anything()
    st = audit_mod.completeness_stats(_BUNDLE)
    n = st["components"]
    if not n:
        return "CycloneDX 컴포넌트가 없습니다"
    lines = [f"컴포넌트 {n}"]
    for key in ("version", "identifier", "hash", "license", "supplier", "author", "dependency_listed"):
        pct = 100.0 * st[key] / n
        lines.append(f"  {key:18} {st[key]:5}/{n} ({pct:.1f}%)")
    return "\n".join(lines)


@mcp.tool()
@safe
def vex_report() -> str:
    """취약점·VEX — id·analysis.state·affects 수와 vex 영역에 걸린 규칙."""
    _need_anything()
    lines: list[str] = []
    for doc in _BUNDLE.all_docs():
        if not doc.is_cyclonedx:
            continue
        vulns = (doc.data or {}).get("vulnerabilities")
        if not isinstance(vulns, list):
            continue
        lines.append(f"# {doc.file} — 취약점 {len(vulns)}")
        for v in vulns:
            if not isinstance(v, dict):
                continue
            an = v.get("analysis") if isinstance(v.get("analysis"), dict) else {}
            lines.append(f"  {v.get('id') or '(id 없음)'} · state {an.get('state') or '-'} · "
                         f"justification {an.get('justification') or '-'} · "
                         f"affects {len(v.get('affects') or [])}")
    result = _STATE.get("last") or audit_mod.audit_bundle(_BUNDLE)
    vex_findings = [f for f in result.findings if RULES[f.rule].area == "vex"]
    lines.append(f"vex 규칙 걸림 {len(vex_findings)}건")
    lines.extend(report.finding_lines(vex_findings, limit=10))
    return "\n".join(lines) if lines else "취약점 정보가 없습니다"


@mcp.tool()
@safe
def hash_report() -> str:
    """해시 — 알고리즘 분포·약한 해시·빠진 해시·hash 영역에 걸린 규칙."""
    _need_anything()
    from collections import Counter
    from .hashes import normalize_alg
    algs: Counter = Counter()
    no_hash = 0
    total = 0
    for doc in _BUNDLE.all_docs():
        if not doc.is_cyclonedx:
            continue
        stack = list((doc.data or {}).get("components") or [])
        while stack:
            c = stack.pop()
            if not isinstance(c, dict):
                continue
            stack.extend(c.get("components") or [])
            total += 1
            hs = c.get("hashes") or []
            if not hs:
                no_hash += 1
            for h in hs if isinstance(hs, list) else []:
                if isinstance(h, dict) and isinstance(h.get("alg"), str):
                    algs[normalize_alg(h["alg"]) or h["alg"]] += 1
    lines = [f"컴포넌트 {total} · 해시 없음 {no_hash}",
             "알고리즘: " + ", ".join(f"{k} {v}" for k, v in algs.most_common())]
    result = _STATE.get("last") or audit_mod.audit_bundle(_BUNDLE)
    hf = [f for f in result.findings if RULES[f.rule].area == "hash"]
    lines.append(f"hash 규칙 걸림 {len(hf)}건")
    lines.extend(report.finding_lines(hf, limit=10))
    return "\n".join(lines)


@mcp.tool()
@safe
def doc_report() -> str:
    """문서 머리·metadata 영역에 걸린 규칙과 문서 목록."""
    _need_anything()
    result = _STATE.get("last") or audit_mod.audit_bundle(_BUNDLE)
    dm = [f for f in result.findings if RULES[f.rule].area in ("doc", "meta")]
    lines = list(report.documents_lines(_BUNDLE))
    lines.append(f"doc·meta 규칙 걸림 {len(dm)}건")
    lines.extend(report.finding_lines(dm, limit=15))
    return "\n".join(lines)


# --------------------------------------------------------------------------- 채점


@mcp.tool()
@safe
def audit(limit: int = 10, grouped: bool = False) -> str:
    """점수·판정과 걸린 규칙. grouped=True 면 규칙별로 묶어 보여 준다."""
    _need_anything()
    result = audit_mod.audit_bundle(_BUNDLE)
    lines = [report.header(_BUNDLE, result), result.summary_line(), ""]
    if grouped:
        lines.extend(report.grouped_lines(result, limit=limit))
    else:
        lines.extend(report.finding_lines(result, limit=limit))
    return "\n".join(lines)


@mcp.tool()
@safe
def release_gate() -> str:
    """내보내기 판정만 — PASS / WARN / FAIL 과 막는 규칙·남은 주의."""
    _need_anything()
    result = audit_mod.audit_bundle(_BUNDLE)
    _STATE["last"] = result
    label = {"pass": "PASS", "warn": "WARN", "hold": "FAIL"}[result.verdict]
    lines = [f"RELEASE GATE: {label} · 점수 {result.score}/100 · "
             f"막음 {result.counts[BLOCK]} · 주의 {result.counts[WARN]} · "
             f"참고 {result.counts[NOTE]} · 확인 {result.counts[HOLD]}"]
    blockers = [f for f in result.findings if f.severity in (BLOCK, HOLD)]
    warns = [f for f in result.findings if f.severity == WARN]
    for f in blockers[:10]:
        lines.append("  막음 " + report.finding_line(f).strip())
    if len(blockers) > 10:
        lines.append(f"  … 막음 외 {len(blockers) - 10}건")
    for f in warns[:5]:
        lines.append("  주의 " + report.finding_line(f).strip())
    if len(warns) > 5:
        lines.append(f"  … 주의 외 {len(warns) - 5}건")
    return "\n".join(lines)


@mcp.tool()
@safe
def findings(area: str = "", severity: str = "", limit: int = 20, offset: int = 0) -> str:
    """걸린 것 목록 — area(doc·meta·comp·dep·lic·hash·vex·complete·spdx) · severity 로 거른다."""
    _need_anything()
    if area and area not in AREA_ORDER:
        raise ValueError(f"그런 영역이 없습니다: {area} — {', '.join(AREA_ORDER)}")
    if severity and severity not in (BLOCK, WARN, NOTE, HOLD):
        raise ValueError(f"심각도는 {BLOCK}·{WARN}·{NOTE}·{HOLD}")
    result = audit_mod.audit_bundle(_BUNDLE)
    result.findings = report.filter_findings(result.findings, area=area or None,
                                             severity=severity or None)
    if not result.findings:
        return "걸린 것이 없습니다"
    return "\n".join(report.finding_lines(result, limit=limit, offset=offset))


@mcp.tool()
@safe
def audit_file(path: str) -> str:
    """경로의 문서 하나만 검사한다 (묶음은 그대로 둔다)."""
    p = _inside(path)
    doc = load_file(p)
    res = audit_mod.summarize(sorted(lint_doc(doc), key=lambda f: f.sort_key()), {})
    lines = [f"{doc.file} — {doc.format} {doc.spec_version or '-'} · {doc.size}바이트",
             res.summary_line()]
    lines.extend(report.finding_lines(res, limit=20))
    return "\n".join(lines)


@mcp.tool()
@safe
def compare_bundles(before: str, after: str) -> str:
    """두 폴더의 audit 을 견준다 — 해결 규칙·새 규칙·점수."""
    b = audit_mod.audit_bundle(load_bundle_dir(_inside(before)))
    a = audit_mod.audit_bundle(load_bundle_dir(_inside(after)))
    comp = audit_mod.compare_audits(b, a)
    return "\n".join(report.compare_lines(comp))


@mcp.tool()
@safe
def compare_audits() -> str:
    """직전 audit 과 지금 audit 을 견준다 (write_fixed 뒤에 쓰면 전/후 비교)."""
    prev, last = _STATE.get("prev"), _STATE.get("last")
    if prev is None or last is None:
        raise ValueError("비교할 전/후 audit 이 없습니다 — write_fixed 뒤에 부르세요")
    return "\n".join(report.compare_lines(audit_mod.compare_audits(prev, last)))


@mcp.tool()
@safe
def plan_fixes() -> str:
    """고칠 수 있는 것만 미리 보여 준다 (파일은 쓰지 않는다)."""
    _need_anything()
    lines: list[str] = []
    total = 0
    for doc in _BUNDLE.all_docs():
        _, acts = fix_document(doc)
        for a in acts:
            lines.append(f"  [{a.rule}] {a.description} ({a.file} · {a.path})")
        total += len(acts)
    if not lines:
        return "자동으로 고칠 것이 없습니다"
    return f"자동 수정 {total}건:\n" + "\n".join(lines)


@mcp.tool()
@safe
def write_fixed(out_dir: str) -> str:
    """고칠 수 있는 것만 새 폴더에 쓰고 다시 채점해 전/후를 비교한다 (원본 불변)."""
    _need_anything()
    before = audit_mod.audit_bundle(_BUNDLE)
    out = _inside(out_dir)
    info = write_fixed_mod(_BUNDLE, out)
    after_bundle = load_bundle_dir(out)
    after = audit_mod.audit_bundle(after_bundle)
    comp = audit_mod.compare_audits(before, after)
    _STATE["prev"] = before
    _STATE["last"] = after
    _STATE["compare"] = comp
    lines = [f"새 폴더에 썼습니다 — {out} · 문서 {len(info['written'])}개 · 자동 적용 {info['action_count']}건"]
    lines.extend(report.compare_lines(comp))
    return "\n".join(lines)


@mcp.tool()
@safe
def diff_sboms(base: str, current: str) -> str:
    """기준 SBOM 과 새 SBOM 의 컴포넌트·간선·취약점 변화 (CycloneDX)."""
    def first_cdx(path: str):
        for doc in load_bundle_dir(_inside(path)).all_docs():
            if doc.is_cyclonedx:
                return doc
        raise ValueError(f"CycloneDX 문서가 없습니다: {path}")
    d = diff_sboms_mod(first_cdx(base), first_cdx(current))
    lines = [d.summary_line()]
    for k in d.added[:10]:
        lines.append(f"  + {k}")
    for k in d.removed[:10]:
        lines.append(f"  - {k}")
    for v in d.version_changed[:10]:
        lines.append(f"  ~ {v['key']}: {v['from']} → {v['to']}")
    for l in d.license_changed[:10]:
        lines.append(f"  L {l['key']}: {l['from']} → {l['to']}")
    for v in d.vulns_added[:10]:
        lines.append(f"  V+ {v}")
    for v in d.vulns_removed[:10]:
        lines.append(f"  V- {v}")
    return "\n".join(lines)


# --------------------------------------------------------------------------- 한 조각 읽기


@mcp.tool()
@safe
def check_purl(value: str) -> str:
    """Package URL 하나를 읽는다 — type·namespace·name·version·qualifiers·subpath·정본."""
    try:
        p = parse_purl(value)
    except PurlError as exc:
        return f"문법 오류({exc.kind}): {exc.message}"
    return (f"type {p.type} · namespace {p.namespace} · name {p.name} · version {p.version}\n"
            f"qualifiers {p.qualifiers} · subpath {p.subpath}\n"
            f"type_case_ok {p.type_case_ok} · qualifiers_sorted {p.qualifiers_sorted}\n"
            f"canonical {p.canonical()}")


@mcp.tool()
@safe
def check_spdx_expression(value: str) -> str:
    """SPDX 라이선스 식 하나를 읽는다 — id·예외·폐기 id·의무 갈래."""
    res = parse_expression(value)
    if not res.valid:
        return f"문법 오류: {res.error}"
    lines = [f"ids {res.ids} · exceptions {res.exceptions} · deprecated {res.deprecated}"]
    if res.unknown_ids:
        lines.append(f"모르는 id {res.unknown_ids}")
    if res.unknown_exceptions:
        lines.append(f"모르는 예외 {res.unknown_exceptions}")
    lines.append(f"의무 갈래(모든 OR 가지 공통) {sorted(res.required_classes)}")
    lines.append(f"등장 갈래 전체 {sorted(res.classes())}")
    if res.mixed_ops_unparenthesized:
        lines.append("AND 와 OR 을 괄호 없이 섞었다")
    return "\n".join(lines)


# --------------------------------------------------------------------------- 카탈로그


@mcp.tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 목록과 개수. area: doc·meta·comp·dep·lic·hash·vex·complete·spdx."""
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
    text = "\n".join(report.overview_lines())
    if _BUNDLE.has_anything():
        result = audit_mod.audit_bundle(_BUNDLE)
        text += "\n\n" + report.header(_BUNDLE, result) + "\n" + result.summary_line()
    return text


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
