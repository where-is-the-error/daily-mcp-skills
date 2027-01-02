"""MCP 배선 — 스물여섯 툴. redis.conf 와 ACL 파일을 붙이기 전에 읽고 잰다.

    python -m redis_guard.server

    {"mcpServers": {"redis-guard": {
      "command": "python", "args": ["-m", "redis_guard.server"],
      "env": {"REDIS_GUARD_DIR": "/path/to/redis-configs"}}}}

`REDIS_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않는다.
`REDIS_GUARD_ALLOWED_TOOLS` 를 쉼표로 준 툴만 등록한다 — 모르는 이름·빈 값이면 시작을 멈춘다
(redis/mcp-redis 의 툴 허용 목록과 같은 태도).
네트워크를 쓰지 않고, Redis 를 실행하지 않으며, 원본은 건드리지 않는다 — 새 파일만 쓴다.
"""

from __future__ import annotations

import functools
import json
import os
from pathlib import Path

from . import __version__
from .acl import allowed_entries, check_permission, render_acl_line, user_fingerprint
from .audit import audit_bundle, audit_paths, compare_audits as compare_audits_mod
from .bundle import load_bundle
from .commands import CATEGORIES, load_db
from .conf import bind_addresses, effective_config
from .diff import diff_bundles
from .fix import plan_fixes as plan_fixes_mod, write_fixed as write_fixed_mod
from .report import (acl_check_lines, catalog_lines, compare_lines, diff_lines, directives_lines,
                     effective_lines, explain_rule as explain_rule_mod, finding_lines,
                     fix_outcome_lines, fix_plan_lines, grouped_lines, header, overview_lines,
                     stats_dict, summary_line, user_explain_lines, users_lines)
from .rule_defs import AREA_ORDER, RULE_COUNT, SEVERITY_ORDER

try:
    from mcp.server.mcpserver import MCPServer
except Exception as exc:  # pragma: no cover
    raise SystemExit("mcp 패키지가 필요합니다: pip install 'mcp>=2.3,<3'") from exc

TOOL_NAMES = [
    "reset", "load_config", "load_text", "stats", "bind_report", "effective_config_report",
    "directives_report", "users_report", "acl_explain", "acl_check", "acl_list", "command_info",
    "command_search", "categories_report", "audit", "release_gate", "findings", "area_report",
    "audit_file", "plan_fixes", "write_fixed", "compare_audits", "compare_bundles", "rule_catalog",
    "explain_rule", "overview",
]
TOOL_COUNT = len(TOOL_NAMES)


def _allowed() -> list[str] | None:
    raw = os.environ.get("REDIS_GUARD_ALLOWED_TOOLS")
    if raw is None:
        return None
    names = [n.strip() for n in raw.split(",") if n.strip()]
    if not names:
        raise SystemExit("REDIS_GUARD_ALLOWED_TOOLS 가 설정됐지만 툴 이름이 하나도 없습니다 — 비우려면 변수를 지우세요")
    unknown = [n for n in names if n not in TOOL_NAMES]
    if unknown:
        raise SystemExit(f"REDIS_GUARD_ALLOWED_TOOLS 에 모르는 툴 이름: {', '.join(unknown)}")
    return names


_ALLOWED = _allowed()

mcp = MCPServer(
    name="redis-guard",
    title="redis-guard",
    version=__version__,
    instructions=(
        "redis.conf 와 Redis ACL 파일을 붙이기 전에 읽고 잽니다. 읽기 전용 · 오프라인 · Redis 실행 없음. "
        "load_config(경로·디렉터리) 또는 load_text(텍스트)로 엽니다. "
        f"audit 는 점수·판정과 걸린 규칙 {RULE_COUNT}종을, release_gate 는 통과/주의/보류만, findings 는 영역·심각도별 목록을 봅니다. "
        "users_report·acl_explain·acl_list 로 사용자와 유효 권한을 보고, acl_check 는 Redis ACL DRYRUN 처럼 "
        "명령·키·채널 하나를 허용/거부로 계산합니다. command_info·command_search·categories_report 는 Redis 8.0.2 명령 표를 봅니다. "
        "plan_fixes·write_fixed 는 뜻을 지키는 수정만 새 폴더에 쓰고 다시 채점하며, compare_audits·compare_bundles 로 전/후를 비교합니다. "
        "모르는 것은 통과로 바꾸지 않고 확인(hold)으로 남깁니다."
    ),
)


def tool():
    def deco(fn):
        if _ALLOWED is not None and fn.__name__ not in _ALLOWED:
            return fn
        return mcp.tool()(fn)
    return deco


_STATE: dict = {"bundle": None, "last": None, "prev": None}


def safe(fn):
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, FileNotFoundError, FileExistsError, KeyError, OSError) as exc:
            return f"오류: {exc}"
    return inner


def _root() -> Path | None:
    root = os.environ.get("REDIS_GUARD_DIR")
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
            raise ValueError(f"{path} 는 REDIS_GUARD_DIR 밖입니다")
    return resolved


def _need():
    if _STATE["bundle"] is None:
        raise ValueError("먼저 설정을 불러오세요 (load_config · load_text)")
    return _STATE["bundle"]


def _opened(label: str, bundle) -> str:
    result = audit_bundle(bundle)
    _STATE.update({"bundle": bundle, "last": result, "prev": None})
    lines = [f"열었습니다 — {label}", header(result), summary_line(result), ""]
    lines.extend(finding_lines(result, limit=5))
    return "\n".join(lines)


# --------------------------------------------------------------------------- 불러오기


@tool()
@safe
def reset() -> str:
    """불러온 설정을 지운다."""
    _STATE.update({"bundle": None, "last": None, "prev": None})
    return "초기화했습니다 — 설정 없음"


@tool()
@safe
def load_config(path: str, acl_path: str = "") -> str:
    """redis.conf 파일 또는 설정·ACL 이 든 디렉터리를 읽는다. acl_path 로 ACL 파일을 직접 지정할 수 있다."""
    resolved = _inside(path)
    acl_resolved = _inside(acl_path) if acl_path else None
    bundle = load_bundle([resolved], acl_path=acl_resolved)
    return _opened(str(resolved), bundle)


@tool()
@safe
def load_text(text: str, acl_text: str = "", name: str = "redis.conf") -> str:
    """redis.conf 텍스트(와 선택적 ACL 텍스트)를 읽는다."""
    from .audit import audit_text
    from .bundle import load_bundle_text
    bundle = load_bundle_text(text, conf_name=name, acl_text=acl_text if acl_text != "" else None)
    return _opened(name, bundle)


# --------------------------------------------------------------------------- 보기


@tool()
@safe
def stats() -> str:
    """규모와 채점 요약 — 지시어·사용자·규칙·점수·판정·상위 규칙 (JSON)."""
    return json.dumps(stats_dict(audit_bundle(_need())), ensure_ascii=False, indent=2)


@tool()
@safe
def bind_report() -> str:
    """bind 해석 — 명시 여부·실제 주소·와일드카드·루프백만·공인 주소."""
    bundle = _need()
    if bundle.conf is None:
        return "설정 파일이 없습니다."
    eff = effective_config(bundle.conf)
    info = bind_addresses(eff)
    info["explicit"] = bundle.conf.last("bind") is not None
    info["raw"] = eff.get("bind", "")
    return json.dumps(info, ensure_ascii=False, indent=2)


@tool()
@safe
def effective_config_report(filter: str = "", limit: int = 0) -> str:
    """유효 설정 — 같은 지시어는 마지막 값, 안 쓴 값은 Redis 8.0.2 기본값."""
    result = audit_bundle(_need())
    return "\n".join(effective_lines(result, keyword=filter, limit=limit))


@tool()
@safe
def directives_report(limit: int = 30) -> str:
    """지시어 목록 — 파일·줄·정규화한 인자 (비밀번호 값은 출력하지 않음)."""
    return "\n".join(directives_lines(audit_bundle(_need()), limit=limit))


@tool()
@safe
def users_report(limit: int = 0) -> str:
    """사용자 목록 — on/off·비밀번호 해시 수·키·채널·명령 규칙·선택자·출처."""
    return "\n".join(users_lines(audit_bundle(_need()), limit=limit))


@tool()
@safe
def acl_explain(username: str, limit: int = 20) -> str:
    """사용자 하나의 유효 권한 — 키·채널·명령 규칙·선택자·쓸 수 있는 명령 수·위험/관리 명령."""
    return "\n".join(user_explain_lines(audit_bundle(_need()), username, limit=limit))


@tool()
@safe
def acl_check(username: str, command: str, keys: str = "", channel: str = "", args: str = "") -> str:
    """Redis ACL DRYRUN — 이 사용자가 명령·키·채널을 쓸 수 있는지 허용/거부와 근거를 계산한다."""
    bundle = _need()
    db = load_db()
    if username not in bundle.users:
        raise ValueError(f"사용자 '{username}' 이 없다 — 있는 사용자: {', '.join(bundle.users)}")
    key_list = [k for k in keys.replace(",", " ").split() if k]
    arg_list = [a for a in args.split() if a] if args else []
    res = check_permission(bundle.users[username], db, command, keys=key_list,
                           channel=channel or None, args=arg_list)
    lines = [f"ACL CHECK — {username} · {command}{(' ' + args) if args else ''} → {'허용' if res.allowed else '거부'} ({res.detail})"]
    if res.layer:
        lines.append(f"층: {res.layer}")
    if res.rule:
        lines.append(f"마지막으로 맞은 규칙: {res.rule}")
    if res.entry:
        lines.append(f"명령 표: {res.entry}")
    return "\n".join(lines)


@tool()
@safe
def acl_list() -> str:
    """사용자를 ACL LIST 모양의 한 줄씩으로 다시 그린다 (비밀번호는 SHA-256 해시만)."""
    bundle = _need()
    return "\n".join(render_acl_line(u) for u in bundle.users.values())


@tool()
@safe
def command_info(command: str) -> str:
    """명령 하나의 사실 — 카테고리·플래그·인자 수·키 필요 여부·하위 명령 (Redis 8.0.2 표)."""
    db = load_db()
    name = command.strip().lower()
    entry = db.get(name)
    if entry is None:
        near = [c.name for c in db.search(name[:3], limit=8)] if name else []
        return json.dumps({"known": False, "command": command, "near": near}, ensure_ascii=False, indent=2)
    return json.dumps({
        "known": True, "name": entry.name, "arity": entry.arity, "flags": list(entry.flags),
        "categories": list(entry.categories), "needs_keys": entry.needs_keys,
        "first_key": entry.first_key, "last_key": entry.last_key, "step": entry.step,
        "readonly": entry.is_readonly, "write": entry.is_write, "pubsub": entry.is_pubsub,
        "dangerous": entry.is_dangerous, "admin": entry.is_admin,
        "subcommands": db.subcommands(entry.name) if db.is_container(entry.name) else [],
    }, ensure_ascii=False, indent=2)


@tool()
@safe
def command_search(text: str = "", category: str = "", limit: int = 20) -> str:
    """명령 표 검색 — 이름 일부 또는 카테고리(@read · dangerous …)로 찾는다."""
    db = load_db()
    if category and category.lstrip("@").lower() not in CATEGORIES:
        raise ValueError(f"모르는 카테고리 {category!r} — {' · '.join(CATEGORIES)}")
    rows = db.search(text, category, limit=limit)
    if not rows:
        return "찾은 명령이 없습니다."
    out = []
    for c in rows:
        out.append(f"{c.name} — {'@' + ' @'.join(c.categories) if c.categories else '(카테고리 없음)'} · "
                   f"플래그 {', '.join(c.flags) or '없음'} · 키 필요 {'예' if c.needs_keys else '아니오'}")
    return "\n".join(out)


@tool()
@safe
def categories_report() -> str:
    """Redis 8.0.2 명령 카테고리 21개와 각각의 명령 수."""
    db = load_db()
    out = []
    for cat in CATEGORIES:
        names = db.in_category(cat)
        out.append(f"@{cat} — {len(names)}개: {', '.join(names[:8])}{' …' if len(names) > 8 else ''}")
    return "\n".join(out)


# --------------------------------------------------------------------------- 감사


@tool()
@safe
def audit(limit: int = 20, grouped: bool = False) -> str:
    """채점 — 점수·판정과 걸린 규칙 목록 (grouped=True 면 규칙별로 묶어서)."""
    result = audit_bundle(_need())
    _STATE["last"] = result
    lines = [header(result), summary_line(result), ""]
    lines.extend(grouped_lines(result, limit=limit) if grouped else finding_lines(result, limit=limit))
    return "\n".join(lines)


@tool()
@safe
def release_gate() -> str:
    """판정만 — 통과(PASS) / 주의(WARN) / 보류(FAIL)."""
    result = audit_bundle(_need())
    _STATE["last"] = result
    c = result.counts
    if result.verdict == "pass":
        head = f"GATE: 통과 (PASS) · 점수 {result.score}/100 · {result.label}"
    elif result.verdict == "warn":
        head = f"GATE: 주의 (WARN) · 점수 {result.score}/100 · 막음 {c['block']} · 주의 {c['warn']} · {result.label}"
    else:
        head = f"GATE: 보류 (FAIL) · 점수 {result.score}/100 · 막음 {c['block']} · 확인 {c['hold']} · {result.label}"
    return head + "\n" + summary_line(result)


@tool()
@safe
def findings(area: str = "", severity: str = "", limit: int = 20, offset: int = 0) -> str:
    """지적 목록 — 영역(file·net·auth·danger·persist·repl·tls·cluster·hygiene·acluser)과 심각도(block·warn·note·hold)로 거른다."""
    if area and area not in AREA_ORDER:
        raise ValueError(f"모르는 영역 {area!r} — {' · '.join(AREA_ORDER)}")
    if severity and severity not in SEVERITY_ORDER:
        raise ValueError(f"모르는 심각도 {severity!r} — {' · '.join(SEVERITY_ORDER)}")
    result = audit_bundle(_need())
    subset = [f for f in result.findings
              if (not area or f.area == area) and (not severity or f.severity == severity)]
    lines = [result.summary_line(), f"조건에 맞는 지적 {len(subset)}건"]
    lines.extend(finding_lines(result, limit=limit, offset=offset, area=area, severity=severity))
    return "\n".join(lines)


@tool()
@safe
def area_report() -> str:
    """영역별 집계 — 어느 영역에서 무엇이 걸렸는지."""
    result = audit_bundle(_need())
    return "\n".join([result.summary_line(), ""] + __import__("redis_guard.report", fromlist=["area_lines"]).area_lines(result))


@tool()
@safe
def audit_file(path: str, acl_path: str = "") -> str:
    """경로의 파일을 한 번만 채점한다 (불러온 설정은 그대로)."""
    resolved = _inside(path)
    acl_resolved = _inside(acl_path) if acl_path else None
    result = audit_paths([resolved], acl_path=acl_resolved)
    lines = [result.label, summary_line(result), ""]
    lines.extend(finding_lines(result, limit=8))
    return "\n".join(lines)


# --------------------------------------------------------------------------- 고치기 · 비교


@tool()
@safe
def plan_fixes() -> str:
    """자동 수정 계획 — 무엇을 고칠 수 있는지 (쓰지 않는다)."""
    return "\n".join(fix_plan_lines(plan_fixes_mod(_need())))


@tool()
@safe
def write_fixed(out_dir: str) -> str:
    """자동 수정 — 새 폴더에만 쓰고 다시 읽어 채점한다. 뜻 지문이 바뀌면 쓰지 않고 거부한다."""
    bundle = _need()
    out = _inside(out_dir)
    before = audit_bundle(bundle)
    outcome = write_fixed_mod(bundle, out)
    _STATE["prev"] = before
    _STATE["last"] = outcome["after"]
    _STATE["bundle"] = outcome["after"].bundle
    return "\n".join(fix_outcome_lines(outcome))


@tool()
@safe
def compare_audits() -> str:
    """직전 채점과 지금 채점을 비교한다 (write_fixed 뒤)."""
    if _STATE["prev"] is None or _STATE["last"] is None:
        raise ValueError("비교할 전/후가 없습니다 — write_fixed 뒤에 부르세요")
    prev, last = _STATE["prev"], _STATE["last"]
    cmp = compare_audits_mod(prev, last)
    counts = (f"막음 {prev.counts['block']} → {last.counts['block']} · 주의 {prev.counts['warn']} → {last.counts['warn']} · "
              f"참고 {prev.counts['note']} → {last.counts['note']} · 확인 {prev.counts['hold']} → {last.counts['hold']}")
    return "\n".join([counts] + compare_lines(cmp))


@tool()
@safe
def compare_bundles(before_path: str, after_path: str, before_acl: str = "", after_acl: str = "") -> str:
    """두 묶음(설정·ACL)의 유효 설정·사용자·채점을 비교한다."""
    b = load_bundle([_inside(before_path)], acl_path=_inside(before_acl) if before_acl else None)
    a = load_bundle([_inside(after_path)], acl_path=_inside(after_acl) if after_acl else None)
    diff = diff_bundles(b, a)
    b_res = audit_bundle(b)
    a_res = audit_bundle(a)
    return "\n".join(diff_lines(diff, compare_audits_mod(b_res, a_res)))


# --------------------------------------------------------------------------- 규칙


@tool()
@safe
def rule_catalog(area: str = "") -> str:
    """규칙 목록 — 영역별로 id·심각도·제목."""
    return "\n".join(catalog_lines(area))


@tool()
@safe
def explain_rule(rule_id: str) -> str:
    """규칙 하나 설명 — 무엇을 보는지·심각도·자동 수정 여부."""
    return "\n".join(explain_rule_mod(rule_id))


@tool()
@safe
def overview() -> str:
    """무엇을 하고 무엇을 하지 않는지 · 툴 목록."""
    lines = overview_lines(tool_count=TOOL_COUNT)
    lines.append("")
    lines.append("툴: " + ", ".join(TOOL_NAMES))
    return "\n".join(lines)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
