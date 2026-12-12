"""MCP 배선 — 열여덟 툴. 읽기 전용: 패턴 파일도 고치지 않고, 매칭은 자식 프로세스에서만 한다.

    python -m regex_guard.server

    {"mcpServers": {"regex-guard": {
      "command": "python", "args": ["-m", "regex_guard.server"],
      "env": {"REGEX_GUARD_DIR": "/path/to/patterns"}}}}

`REGEX_GUARD_DIR` 를 주면 경로가 그 폴더 밖으로 나가지 않는다.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import audit as auditmod, report
from . import model, rules

mcp = MCPServer(
    name="regex-guard",
    title="regex-guard",
    version="0.1.0",
    instructions=(
        "정규식을 붙이기 전에 '무엇이 통과하는지'와 '몇 초에 끝나는지'를 잽니다. open_ruleset 로 "
        "패턴 묶음을 열고 release_gate 로 점수·판정(통과/주의/보류)을 냅니다. 검증 정규식의 "
        "구멍($가 끝 개행을 통과, re.match 가 접두사만 봄, \\d 가 아라비아 숫자를 받음)과 "
        "백트래킹 폭발((a+)+, (a|ab)*)을 정적으로 찾고, 공격 문자열을 만들어 자식 프로세스에서 "
        "실제 시간을 잽니다. 고치기는 샘플 대조로 '같은 입력을 받는지' 확인한 뒤에만 제안합니다."
    ),
)

_STATE: dict[str, object] = {}
DEFAULT_TIMEOUT = 0.25


def safe(fn):
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, FileNotFoundError, KeyError, OSError) as exc:
            return f"오류: {exc}"
    return inner


def _root() -> Path | None:
    root = os.environ.get("REGEX_GUARD_DIR")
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
            raise ValueError(f"{path} 는 REGEX_GUARD_DIR 밖입니다")
    if not resolved.exists():
        raise FileNotFoundError(str(resolved))
    return str(resolved)


def _open(path: str = ""):
    if path:
        ruleset = model.load(_resolve(path))
        _STATE["ruleset"] = ruleset
        _STATE.pop("audit", None)
    ruleset = _STATE.get("ruleset")
    if ruleset is None:
        raise ValueError("먼저 open_ruleset 로 패턴 묶음을 여세요")
    return ruleset


def _audit(path: str = "", mode: str = "risky", timeout: float = DEFAULT_TIMEOUT):
    ruleset = _open(path)
    key = (id(ruleset), mode, timeout)
    if _STATE.get("audit") is None or _STATE.get("audit_key") != key:
        _STATE["audit"] = auditmod.audit(ruleset, measure_mode=mode, timeout=timeout)
        _STATE["audit_key"] = key
    return _STATE["audit"]


@mcp.tool()
@safe
def open_ruleset(path: str) -> str:
    """패턴 묶음(폴더 또는 .txt/.json/.py)을 연다. 이후 툴은 path 생략 가능."""
    ruleset = _open(path)
    lines = [f"열었습니다: {ruleset.path}", f"패턴 {len(ruleset)}개"]
    for unit in ruleset.units[:12]:
        lines.append(f"  · {unit.name} — {unit.pattern[:60]} "
                     f"[{unit.where}{('/' + unit.flag_letters()) if unit.flag_letters() else ''}]")
    if len(ruleset) > 12:
        lines.append(f"  … 외 {len(ruleset) - 12}개")
    return "\n".join(lines)


@mcp.tool()
@safe
def release_gate(path: str = "", mode: str = "risky", timeout: float = DEFAULT_TIMEOUT,
                 limit: int = 10) -> str:
    """점수·판정·고칠 곳 요약. mode: none | risky | all."""
    return report.render_summary(_audit(path, mode, timeout), limit=limit)


@mcp.tool()
@safe
def list_patterns(path: str = "") -> str:
    """패턴별 판정·플래그·용도·실측 한 줄씩."""
    return report.render_patterns(_audit(path))


@mcp.tool()
@safe
def inspect_pattern(query: str) -> str:
    """패턴 하나(이름)의 AST 요약·정적 후보·실측·걸린 것·수정 후보."""
    return report.render_pattern(_audit(), query)


@mcp.tool()
@safe
def validation_report(path: str = "", mode: str = "none") -> str:
    """검증 구멍만: 앵커·빈 문자열·문자부류(개행·유니코드)·의도."""
    result = _audit(path, mode)
    items = [f for f in result.findings if f.area in ("앵커", "문자부류", "의도")]
    return report.render_findings(result, items, limit=60)


@mcp.tool()
@safe
def backtracking_report(path: str = "", mode: str = "risky",
                        timeout: float = DEFAULT_TIMEOUT) -> str:
    """반복·백트래킹: 정적 후보와 자식 프로세스 실측 곡선."""
    result = _audit(path, mode, timeout)
    lines = [report.render_findings(result, [f for f in result.findings if f.area == "반복"],
                                   limit=40), "",
             report.render_measure(result)]
    return "\n".join(lines)


@mcp.tool()
@safe
def measure_pattern(name: str, timeout: float = DEFAULT_TIMEOUT) -> str:
    """패턴 하나를 실제로 재 본다 — 길이별 시간과 공격 문자열."""
    return report.render_attack(auditmod.attack(name, _open(), timeout=timeout))


@mcp.tool()
@safe
def attack_string(name: str, timeout: float = DEFAULT_TIMEOUT) -> str:
    """폭발을 일으키는 입력을 찾는다(짧게 재 보고 길이를 늘린다)."""
    result = auditmod.attack(name, _open(), timeout=timeout)
    if "error" in result:
        return f"파싱 오류: {result['error']}"
    return (f"{result['name']} — {result['summary']}\n"
            f"입력: {result['witness']!r}\n"
            f"후보: {', '.join(c['kind'] for c in result['candidates']) or '없음'}")


@mcp.tool()
@safe
def charclass_report(path: str = "") -> str:
    """문자부류만: `.`·부정 클래스·`\\d`/`\\w` 유니코드·IGNORECASE."""
    result = _audit(path, "none")
    return report.render_findings(result, [f for f in result.findings if f.area == "문자부류"],
                                  limit=60)


@mcp.tool()
@safe
def unicode_report(path: str = "") -> str:
    """유니코드만: 자모 분해·결합 문자·제로폭·서로게이트·길이 기준."""
    result = _audit(path, "none")
    return report.render_findings(result, [f for f in result.findings if f.area == "유니코드"],
                                  limit=60)


@mcp.tool()
@safe
def group_report(path: str = "") -> str:
    """캡처·역참조만: 없는 그룹·빈 참조·번호 모호성·안 쓰는 캡처."""
    result = _audit(path, "none")
    return report.render_findings(result, [f for f in result.findings if f.area == "캡처"],
                                  limit=60)


@mcp.tool()
@safe
def find_problems(severity: str = "", area: str = "", rule: str = "", pattern: str = "",
                  limit: int = 60) -> str:
    """걸린 것을 심각도(block/warn/info)·영역·규칙·패턴으로 걸러 한 줄씩."""
    result = _audit()
    items = result.findings
    if severity:
        items = [f for f in items if f.severity == severity]
    if area:
        items = [f for f in items if f.area == area]
    if rule:
        items = [f for f in items if f.rule == rule]
    if pattern:
        items = [f for f in items if pattern in f.pattern]
    return report.render_findings(result, items, limit=limit)


@mcp.tool()
@safe
def fix_pattern(name: str) -> str:
    """수정 후보와 샘플 대조 결과(같은 입력을 받는지)."""
    return report.render_fix(_audit(), name)


@mcp.tool()
@safe
def compare_rulesets(before: str, after: str, timeout: float = DEFAULT_TIMEOUT) -> str:
    """전/후 묶음 — 해결된 규칙·남은 규칙·잃은 매칭."""
    return report.render_compare(auditmod.compare(model.load(_resolve(before)),
                                                  model.load(_resolve(after)), timeout=timeout))


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나의 뜻·이유·고치는 법·괜찮을 때."""
    return report.render_rule(rule)


@mcp.tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 목록 — 영역(문법/앵커/문자부류/반복/캡처/유니코드/이스케이프/의도/비용/고치기)별."""
    return report.render_rules(area)


@mcp.tool()
@safe
def check_pattern(pattern: str, where: str = "fullmatch", flags: str = "") -> str:
    """파일에 넣지 않고 패턴 하나만 즉석에서 잰다."""
    bits = 0
    for letter in flags:
        bits |= model.FLAG_BITS.get(letter.lower(), 0)
    unit = model.PatternUnit(name="inline", pattern=pattern, flags=bits, where=where)
    ruleset = model.RuleSet(name="inline", units=[unit], path="inline")
    _STATE["ruleset"] = ruleset
    _STATE.pop("audit", None)
    result = _audit(mode="risky")
    return report.render_pattern(result, "inline")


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
