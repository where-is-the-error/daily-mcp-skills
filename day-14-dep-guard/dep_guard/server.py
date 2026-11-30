"""MCP 배선 — 열한 툴. 읽기 전용.

    DEP_GUARD_DATA=/path/to/data/packages python -m dep_guard.server

    {"mcpServers": {"dep-guard": {
      "command": "python", "args": ["-m", "dep_guard.server"],
      "env": {"DEP_GUARD_DATA": "/path/to/data/packages"}}}}

검사 중에 네트워크로 나가지 않는다. 스냅샷(`python -m dep_guard.fetch`)이 없으면
"확인하지 못했다"고 말한다 — 빈손으로 통과시키지 않는다.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import audit as audit_module
from . import manifest as manifest_module
from . import report, rules, spdx, typosquat
from .models import Dependency, canonical_ecosystem, canonical_name
from .store import Store
from .versions import try_parse

LIMITS = report.LIMITS

OVERVIEW = """dep-guard — 새 의존성을 설치하기 전에, 이 패키지가 무엇을 들고 오는지 잰다.

1. read_manifest 로 package.json / requirements.txt / pyproject.toml 을 읽습니다 → ref.
2. audit 으로 의존성 전부에 규칙 46종을 걸어 점수·판정·막는 항목을 받습니다.
3. check_dependency 로 한 패키지만, license_policy 로 라이선스만, upgrade_path 로
   '조언을 피하는 가장 가까운 버전'만 따로 볼 수 있습니다.
4. typosquat_check 는 인기 이름과의 편집 거리·닮은꼴 글자만 봅니다.
5. compare_versions 는 같은 패키지의 두 버전 사이에서 라이선스·의존성·설치 훅·조언이
   어떻게 바뀌었는지 보여줍니다.

재는 것: 레지스트리 메타데이터(버전·라이선스·deprecated·설치 훅·관리자 수),
OSV 조언, deps.dev 라이선스, 매니페스트의 요구사항 문자열.
판정하지 않는 것: 코드 내용, lockfile 안의 하위 의존성, 법률 해석, 사설 레지스트리.

태도
· 스냅샷을 받은 시각을 결과에 적는다. 그 뒤에 바뀐 것은 모른다.
· 규칙마다 '문제 아닌 때'(fine_when)를 적고, 예외에 해당하면 조용히 넘어간다.
· 패키지 이름이 비슷하다는 것은 '악성'이 아니라 '확인하라'는 뜻이다.
· 어떤 파일도 고치지 않고, 설치하지 않고, 네트워크로 나가지 않는다.

""" + LIMITS

mcp = MCPServer(
    name="dep-guard",
    title="dep-guard",
    version="0.1.0",
    instructions=(
        "새 의존성을 설치하기 전에 라이선스·취약점·유지보수·설치 훅·이름 유사성을 잽니다. "
        "read_manifest 로 읽고, audit 으로 규칙 46종을 걸고, upgrade_path 로 안전한 다음 버전을 찾습니다. "
        "코드를 실행하지 않고, 설치하지 않고, 네트워크로 나가지 않습니다."
    ),
)

STORE = Store()
_MANIFESTS: dict[str, object] = {}
_COUNTER = {"value": 0}


def _root() -> Path | None:
    root = os.environ.get("DEP_GUARD_DATA")
    return Path(root) if root else None


def _path(value: str) -> str:
    path = Path(value).expanduser()
    if path.is_absolute():
        return str(path)
    root = _root()
    return str(root.parent / path) if root and not path.exists() else str(path)


def _fail(exc: Exception) -> str:
    return f"⚠️ {exc}"


def _ref(manifest) -> str:
    _COUNTER["value"] += 1
    ref = f"m{_COUNTER['value']:04d}"
    _MANIFESTS[ref] = manifest
    return ref


def _resolve(ref: str = "", path: str = "", text: str = "", filename: str = ""):
    if ref:
        manifest = _MANIFESTS.get(ref)
        if manifest is None:
            raise KeyError(f"모르는 매니페스트 ref: {ref} — read_manifest 로 먼저 읽으세요")
        return manifest, ref
    if text.strip():
        manifest = manifest_module.detect(filename or "package.json", text)
        return manifest, _ref(manifest)
    if not path.strip():
        raise ValueError("ref · path · text 중 하나가 필요합니다")
    full = _path(path)
    target = Path(full)
    if not target.exists():
        raise FileNotFoundError(f"파일이 없습니다: {full}")
    manifest = manifest_module.detect(target)
    return manifest, _ref(manifest)


def _policy(allow: str = "", block: str = "", project_license: str = "") -> spdx.Policy:
    policy = spdx.Policy()
    if allow.strip():
        policy.allow_ids = tuple(item.strip() for item in allow.split(",") if item.strip())
    if block.strip():
        policy.block_ids = tuple(item.strip() for item in block.split(",") if item.strip())
    if project_license.strip():
        policy.project_license = project_license.strip()
    return policy


@mcp.tool()
def read_manifest(path: str = "", text: str = "", filename: str = "") -> str:
    """매니페스트를 읽어 의존성·묶음·해석 못 한 줄을 돌려준다 (판정 없음).

    path: 파일 경로. text: 내용을 직접 줄 때. filename: text 의 형식을 알려줄 이름
    (package.json · requirements.txt · pyproject.toml).
    """
    try:
        manifest, ref = _resolve(path=path, text=text, filename=filename)
        kinds = manifest.by_kind()
        lines = [f"{manifest.ecosystem} · {manifest.path or '(inline)'} · 의존성 {len(manifest.deps)}개"
                 + (f" · {', '.join(f'{key} {value}' for key, value in sorted(kinds.items()))}" if kinds else "")]
        if manifest.project_name:
            lines.append(f"프로젝트: {manifest.project_name}"
                         + (f" · 라이선스 {manifest.project_license}" if manifest.project_license else "")
                         + (f" · python {manifest.python_version}" if manifest.python_version else ""))
        lines.append("")
        for dep in manifest.deps:
            extras = f"[{','.join(dep.extras)}]" if dep.extras else ""
            lines.append(f"  {dep.kind:<8} {dep.name}{extras} @ {dep.spec or '(없음)'}")
        if manifest.notes:
            lines.append("")
            lines.extend("  · " + note for note in manifest.notes)
        lines.append("")
        lines.append(f"매니페스트 ref: {ref}")
        lines.append(report.LIMITS)
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def audit(ref: str = "", path: str = "", text: str = "", filename: str = "",
          severity: str = "info", allow: str = "", block: str = "") -> str:
    """의존성 전부에 규칙 46종을 걸어 점수·판정·막는 항목을 돌려준다.

    severity: info(전부) · warn(막음+주의) · block(막음만).
    allow·block: 쉼표로 구분한 SPDX id — 프로젝트 정책을 덮어쓴다.
    """
    try:
        manifest, _ = _resolve(ref, path, text, filename)
        policy = _policy(allow, block, manifest.project_license)
        result = audit_module.audit(manifest, STORE, policy)
        show_all = severity.lower() != "warn" and severity.lower() != "block"
        lines = [report.audit_text(result, show_all=show_all)]
        if severity.lower() == "block":
            lines = ["\n".join(report.header(result) + [""] + report.summary_lines(result))]
            lines.extend(item.message for item in result.blocking())
        return "\n".join(line for line in lines if line.strip())
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def check_dependency(name: str, ecosystem: str = "npm", spec: str = "", kind: str = "runtime") -> str:
    """패키지 하나만 잰다. spec 을 비우면 최신 버전으로 본다.

    ecosystem: npm 또는 pypi. spec: 예 '^4.17.20', '==2.31.0'.
    """
    try:
        eco = canonical_ecosystem(ecosystem)
        dep = Dependency(name=name, ecosystem=eco, spec=spec.strip(), kind=kind, source="(inline)")
        meta = STORE.load(eco, name)
        report_value = audit_module.check_dependency(dep, meta)
        lines = report.dep_lines(report_value)
        if meta is None:
            lines.append("")
            lines.append(f"스냅샷이 없습니다 — `python -m dep_guard.fetch {eco} {name}` 로 먼저 받으세요.")
        lines.append("")
        lines.append(report.LIMITS)
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def find_problems(ref: str, severity: str = "warn") -> str:
    """읽어 둔 매니페스트의 걸린 항목만. severity: block · warn · info."""
    try:
        manifest, _ = _resolve(ref=ref)
        result = audit_module.audit(manifest, STORE)
        wanted = {"block": {"block"}, "warn": {"block", "warn"}, "info": {"block", "warn", "info"}}
        allowed = wanted.get(severity.lower(), {"block", "warn", "info"})
        picked = [item for item in result.findings if item.severity in allowed]
        if not picked:
            return (f"{severity} 이상으로 걸린 항목이 없습니다 — 판정 {result.verdict} · {result.score}/100.\n\n"
                    + report.LIMITS)
        lines = [f"걸린 항목 {len(picked)}개 ({severity} 이상)"]
        for item in picked:
            lines.append(f"  [{rules.SEVERITY_LABEL[item.severity]}] {item.message}")
            lines.append(f"      규칙 {item.rule} · 문제 아닌 때: {item.fine_when}")
        lines.append("")
        lines.append(report.LIMITS)
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def license_policy(name: str, ecosystem: str = "npm", allow: str = "", block: str = "") -> str:
    """한 패키지의 버전별 라이선스를 정책에 맞대어 허용/확인/막음으로 나눈다."""
    try:
        eco = canonical_ecosystem(ecosystem)
        meta = STORE.load(eco, name)
        if meta is None:
            return f"스냅샷이 없습니다: {eco}:{name}"
        lines = report.license_lines(meta, _policy(allow, block))
        lines.append("")
        lines.append(report.LIMITS)
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def upgrade_path(name: str, current: str, ecosystem: str = "npm", limit: int = 3) -> str:
    """조언·라이선스·deprecated 를 모두 피하는 가장 가까운 버전을 찾는다."""
    try:
        eco = canonical_ecosystem(ecosystem)
        meta = STORE.load(eco, name)
        if meta is None:
            return f"스냅샷이 없습니다: {eco}:{name}"
        if try_parse(current) is None:
            return f"버전으로 읽을 수 없습니다: {current}"
        same, major = audit_module.upgrade_path(meta, current, limit=limit)
        lines = report.upgrade_lines(meta, current, same, major, audit_module.fix_hints(meta, current))
        lines.append("")
        lines.append("스냅샷에 없는 버전은 후보에 넣지 않습니다. 실제 API 차이는 이 도구가 재지 않습니다.")
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def typosquat_check(name: str, ecosystem: str = "npm") -> str:
    """이름이 인기 패키지와 얼마나 가까운지만 잰다 (악성 판정 아님)."""
    try:
        eco = canonical_ecosystem(ecosystem)
        found = typosquat.suspects(name, eco)
        scope = typosquat.scope_confusion(name, eco)
        lines = [f"{name} ({eco})"]
        if not found and not scope:
            lines.append("  인기 목록의 이름과 편집 거리 2 이내로 가깝지 않습니다.")
        for candidate, reason in found:
            lines.append(f"  ≈ {candidate} — {reason}")
        if scope:
            lines.append(f"  스코프만 다르고 이름은 인기 패키지 '{scope}' 와 같습니다.")
        lines.append("")
        lines.append("이 검사는 이름만 봅니다. 저장소·관리자·코드를 확인하기 전에는 설치하지 마세요.")
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def compare_versions(name: str, left: str, right: str, ecosystem: str = "npm") -> str:
    """같은 패키지의 두 버전 사이에서 무엇이 바뀌었는지 (라이선스·의존성·설치 훅·조언)."""
    try:
        eco = canonical_ecosystem(ecosystem)
        meta = STORE.load(eco, name)
        if meta is None:
            return f"스냅샷이 없습니다: {eco}:{name}"
        old, new = meta.version(left), meta.version(right)
        if old is None or new is None:
            return f"스냅샷에 없는 버전입니다: {left if old is None else ''} {right if new is None else ''}".strip()
        lines = [f"{meta.name} {left} → {right}"]
        lines.append(f"  라이선스   {old.license or '?'} → {new.license or '?'}"
                     + ("   ⚠ 바뀜" if (old.license or "").upper() != (new.license or "").upper() else ""))
        lines.append(f"  직접 의존성 {old.dependencies} → {new.dependencies}")
        lines.append(f"  관리자     {old.maintainers} → {new.maintainers}")
        added = set(new.install_scripts) - set(old.install_scripts)
        removed = set(old.install_scripts) - set(new.install_scripts)
        if added or removed:
            lines.append(f"  설치 훅    추가 {sorted(added) or '없음'} · 제거 {sorted(removed) or '없음'}")
        else:
            lines.append("  설치 훅    변화 없음")
        lines.append(f"  조언       {len(old.advisories)} → {len(new.advisories)}")
        if new.deprecated and not old.deprecated:
            lines.append(f"  deprecated 새로 붙음: {new.deprecated[:120]}")
        lines.append("")
        lines.append("두 버전 모두 스냅샷에 있어야 합니다 — 없는 버전은 '모름'이고, 여기서는 비교하지 않습니다.")
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def package_facts(name: str, ecosystem: str = "npm", versions: int = 5) -> str:
    """스냅샷에 적힌 사실만 — 버전·날짜·라이선스·deprecated·설치 훅·조언 수."""
    try:
        eco = canonical_ecosystem(ecosystem)
        meta = STORE.load(eco, name)
        if meta is None:
            return f"스냅샷이 없습니다: {eco}:{name} — `python -m dep_guard.fetch {eco} {name}`"
        return "\n".join(report.package_lines(meta, max(1, versions)))
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def rule_catalog(chapter: str = "") -> str:
    """규칙 46종과 각 규칙의 '문제 아닌 때'. chapter 로 거를 수 있다."""
    try:
        lines = report.rule_lines()
        if chapter.strip():
            lines = [line for line in lines if chapter.strip() in line]
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def overview() -> str:
    """이 서버가 무엇을 하고 무엇을 판정하지 않는지."""
    return OVERVIEW + "\n" + "\n".join(report.coverage_lines(STORE))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="dep-guard MCP 서버 (stdio)")
    parser.add_argument("--data", default=None, help="스냅샷 폴더 (DEP_GUARD_DATA)")
    args = parser.parse_args(argv)
    if args.data:
        os.environ["DEP_GUARD_DATA"] = args.data
        globals()["STORE"] = Store(args.data)
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
