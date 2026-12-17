"""MCP 배선 — 열여덟 툴. 원본 CSS 는 건드리지 않고, `write_fixed_css` 만 새 파일을 쓴다.

    python -m font_guard.server

    {"mcpServers": {"font-guard": {
      "command": "python", "args": ["-m", "font_guard.server"],
      "env": {"FONT_GUARD_DIR": "/path/to/site"}}}}

`FONT_GUARD_DIR` 를 주면 경로가 그 폴더 밖으로 나가지 않는다.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import report
from . import rules as rules_mod
from .bundle import Workspace, compare_faces, overview
from .face import Face

mcp = MCPServer(
    name="font-guard",
    title="font-guard",
    version="0.1.0",
    instructions=(
        "웹폰트를 올리기 전에 무엇이 깨지는지 읽습니다. open_site 로 CSS·글·폰트를 열고 "
        "audit_site 로 점수·판정(통과/주의/보류)을 봅니다. coverage_report 는 이 사이트의 글자 중 "
        "폰트가 못 그리는 글자를, license_report 는 fsType·라이선스 문장을, metrics_report 는 "
        "줄 상자·기준선을, weight_report 는 CSS 무게와 파일 무게를, glyph_report 는 빈 글리프를 "
        "봅니다. fix_plan 은 CSS 로 고칠 것과 폰트 파일을 바꿔야 할 것을 나누고, "
        "write_fixed_css 는 고친 CSS 를 새 파일로 써서 스스로 다시 잽니다(원본 덮어쓰기 거부). "
        "읽지 못한 폰트는 통과로 바꾸지 않습니다."
    ),
)

_STATE: dict[str, Workspace] = {}
_MAX_FONTS = 24


def safe(fn):
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, FileNotFoundError, KeyError, OSError) as exc:
            return f"오류: {exc}"
    return inner


def _root() -> Path | None:
    root = os.environ.get("FONT_GUARD_DIR")
    return Path(root).expanduser().resolve() if root else None


def _resolve(path: str, must_exist: bool = True) -> Path:
    root = _root()
    candidate = Path(path).expanduser()
    if root and not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if root:
        try:
            resolved.relative_to(root)
        except ValueError:
            raise ValueError(f"{path} 는 FONT_GUARD_DIR 밖입니다")
    if must_exist and not resolved.exists():
        raise FileNotFoundError(str(resolved))
    return resolved


def _workspace(name: str = "default") -> Workspace:
    if name not in _STATE:
        _STATE[name] = Workspace()
    return _STATE[name]


@mcp.tool()
@safe
def open_font(path: str, session: str = "default") -> str:
    """폰트 파일 하나를 연다. 용기(TTF/OTF/TTC/WOFF/WOFF2)와 표·글자 수를 요약한다."""
    resolved = _resolve(path)
    workspace = _workspace(session)
    face = workspace.open_font(str(resolved))
    lines = [f"열었습니다 — {resolved.name}",
             f"{face.format} · {face.flavor} · {face.size_bytes / 1024:.1f}KB · UPM {face.upm} · "
             f"글리프 {face.maxp.num_glyphs if face.maxp else '?'}",
             f"패밀리 '{face.family or '?'}' · 스타일 '{face.subfamily or '?'}' · "
             f"매핑 {len(face.cmap.mapping) if face.cmap else 0}자"]
    if face.problems:
        lines.append("읽기 문제: " + "; ".join(face.problems))
    return "\n".join(lines)


@mcp.tool()
@safe
def font_report(text: str = "", session: str = "default") -> str:
    """연 폰트 하나를 자세히 — 무게·가변축·라이선스 비트·(글을 주면) 덮음 비율."""
    workspace = _workspace(session)
    if workspace.face is None:
        raise ValueError("폰트를 먼저 여세요 (open_font)")
    return report.font_report(workspace.face, text=text)


@mcp.tool()
@safe
def open_site(css: str, text: str = "", html: str = "", session: str = "default") -> str:
    """CSS·쓰는 글·(선택)HTML 을 열어 폰트 파일과 물린다. 바로 감사까지 한다."""
    workspace = _workspace(session)
    site = workspace.open_site(str(_resolve(css)), text=text,
                               html_path=str(_resolve(html)) if html else None)
    lines = [f"열었습니다 — {site.css.path}",
             f"@font-face {len(site.css.faces)}개 · 패밀리 {', '.join(site.families()) or '없음'}",
             f"쓰는 글자 {site.profile.unique}자 · 읽은 폰트 "
             f"{sum(1 for binding in site.bindings if binding.loaded)}개"]
    for binding in site.bindings[:6]:
        state = "읽음" if binding.loaded else binding.error
        lines.append(f"  {binding.rule.label()} ← {state}")
    workspace.needs_audit()
    lines.append(f"점수 {workspace.audit.score}/100 · 판정 {workspace.audit.verdict_label}")
    return "\n".join(lines)


@mcp.tool()
@safe
def site_report(session: str = "default") -> str:
    """연 사이트의 배선 — CSS·스택·패밀리·파일."
    """
    return report.site_report(_workspace(session).needs_site())


@mcp.tool()
@safe
def audit_site(limit: int = 6, session: str = "default") -> str:
    """점수·판정과 영역별 항목(막음/주의/참고)을 증거와 함께."""
    workspace = _workspace(session)
    return report.audit_report(workspace.needs_audit(), per_area=limit)


@mcp.tool()
@safe
def coverage_report(session: str = "default") -> str:
    """이 사이트가 쓰는 글자를 첫 패밀리가 얼마나 덮는지, 빠진 글자와 그 글자가 무엇인지."""
    return report.coverage_report(_workspace(session).needs_site())


@mcp.tool()
@safe
def license_report(session: str = "default") -> str:
    """fsType 비트(임베드 허용 범위)와 파일 안의 라이선스·저작권 문장."""
    return report.license_report(_workspace(session).needs_site())


@mcp.tool()
@safe
def metrics_report(session: str = "default") -> str:
    """UPM·hhea·typo/win 지표·대문자/소문자 높이·기울기 — 줄 상자가 잘리는지."""
    return report.metrics_report(_workspace(session).needs_site())


@mcp.tool()
@safe
def weight_report(session: str = "default") -> str:
    """CSS 가 선언한 무게·기울기와 파일의 실제 값, 페이지의 굵게/기울임 신호."""
    return report.weight_report(_workspace(session).needs_site())


@mcp.tool()
@safe
def glyph_report(session: str = "default") -> str:
    """매핑된 글리프가 비어 있는지(두부), 폭 0 글자, 숫자 폭이 고른지."""
    return report.glyph_report(_workspace(session).needs_site())


@mcp.tool()
@safe
def fix_plan(session: str = "default") -> str:
    """CSS 로 고칠 것 / 폰트 파일을 바꿔야 할 것 / 콘텐츠·라이선스 — 순서대로."""
    return _workspace(session).plan_text()


@mcp.tool()
@safe
def write_fixed_css(output: str, display: str = "swap", session: str = "default") -> str:
    """고친 @font-face 를 새 파일로 쓰고, 그 파일을 다시 읽어 전/후를 잰다(원본 덮어쓰기 거부)."""
    workspace = _workspace(session)
    record = workspace.write_fixed(str(_resolve(output, must_exist=False)), display=display)
    comparison = record["comparison"]
    lines = [f"새 CSS: {record['path']}",
             f"바꾼 것 {len(record['changes'])}개"]
    for change in record["changes"][:8]:
        lines.append(f"  - {change}")
    lines.append(f"전 {comparison['before_score']}/100 {comparison['before_verdict']} → "
                 f"후 {comparison['after_score']}/100 {comparison['after_verdict']}")
    if comparison["fixed"]:
        lines.append("사라진 규칙: " + ", ".join(comparison["fixed"]))
    if comparison["remaining"]:
        lines.append("남은 규칙: " + ", ".join(comparison["remaining"]))
    return "\n".join(lines)


@mcp.tool()
@safe
def write_required_chars(output: str, session: str = "default") -> str:
    """쓰는 글자 목록을 파일로 — 서브셋 도구에 그대로 넣을 수 있게."""
    path = _workspace(session).write_required(str(_resolve(output, must_exist=False)))
    return f"쓰는 글자 목록: {path}"


@mcp.tool()
@safe
def compare_css(other_css: str, text: str = "", session: str = "default") -> str:
    """지금 사이트와 다른 CSS(전/후)를 같은 글자로 재어 비교."""
    return _workspace(session).compare_text(str(_resolve(other_css)), text=text)


@mcp.tool()
@safe
def compare_fonts(other: str, session: str = "default") -> str:
    """연 폰트와 다른 폰트 — 글자·UPM·글리프·무게·fsType."""
    workspace = _workspace(session)
    if workspace.face is None:
        raise ValueError("폰트를 먼저 여세요 (open_font)")
    other_face = Face.load(str(_resolve(other)))
    return compare_faces(workspace.face, other_face)


@mcp.tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 목록(영역: format/coverage/glyph/metric/weight/license/css)."""
    specs = rules_mod.rule_catalog(area)
    lines = [f"규칙 {len(specs)}종" + (f" — {area}" if area else "")]
    for spec in specs:
        lines.append(f"{spec.id:26s} {rules_mod.SEVERITY_LABEL[spec.severity]}  {spec.title}")
    return "\n".join(lines)


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나의 뜻·괜찮은 때·고치는 법."""
    spec = rules_mod.RULES.get(rule)
    if spec is None:
        raise ValueError(f"그런 규칙이 없습니다: {rule}")
    return (f"[{spec.id}] {spec.title}\n영역 {spec.area} · 심각도 "
            f"{rules_mod.SEVERITY_LABEL[spec.severity]}\n왜: {spec.why}\n"
            f"괜찮은 때: {spec.fine_when}\n고치기: {spec.fix}")


@mcp.tool()
@safe
def overview() -> str:
    """이 서버가 무엇을 하고 무엇을 하지 않는지."""
    return overview_text()


def overview_text() -> str:
    return (
        "font-guard — 웹폰트를 올리기 전에 '이 글자가 나오는지, 이 라이선스로 되는지'를 재는 MCP.\n"
        "규칙 73종 · 툴 18개 · TTF/OTF/TTC/WOFF/WOFF2 를 직접 읽는다(외부 폰트 라이브러리 없이).\n"
        "점수: 막음 -25 · 주의 -8 · 참고 0 · 판정: 막음이 있으면 보류.\n"
        "한계: CFF 윤곽·WOFF2 변형 glyf 의 빈 글리프, 화면에 그려진 디자인 품질, 라이선스의 법적\n"
        "해석은 판정하지 않습니다. 원격 URL 폰트는 받아오지 않습니다."
    )


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
