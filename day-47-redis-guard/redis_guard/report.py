"""사람이 읽는 보고 — 채점·사용자·설명·비교·고치기."""

from __future__ import annotations

import json

from .acl import allowed_entries, check_permission, render_acl_line
from .audit import AuditResult, summarize
from .conf import bind_addresses, effective_config
from .commands import CATEGORIES, CommandDB
from .rule_defs import (AREA_LABEL, AREA_ORDER, RULE_COUNT, RULES, SEVERITY_GLYPH,
                        SEVERITY_LABEL, SEVERITY_ORDER, count_by_area, count_by_severity,
                        get_rule)


def header(result: AuditResult) -> str:
    b = result.bundle
    s = result.stats
    parts = [result.label]
    if b and b.conf is not None:
        parts.append(f"지시어 {s['directives']}개")
        if s["includes"]:
            parts.append(f"include {s['includes']}개(못 읽음 {s['include_unresolved']})")
    if b is not None:
        parts.append(f"사용자 {s['users']}명(켜짐 {s['users_enabled']} · 비밀번호 {s['users_with_password']} · nopass {s['users_nopass']})")
    return " · ".join(parts) + f" · 규칙 {result.rule_count}종"


def summary_line(result: AuditResult) -> str:
    return result.summary_line()


def finding_lines(result: AuditResult, limit: int = 20, offset: int = 0,
                  severity: str = "", area: str = "") -> list[str]:
    subset = [f for f in result.findings
              if (not severity or f.severity == severity) and (not area or f.area == area)]
    out: list[str] = []
    for f in subset[offset:offset + limit] if limit > 0 else subset[offset:]:
        glyph = SEVERITY_GLYPH.get(f.severity, "·")
        where = f"{f.file}:{f.line}" if f.line else f.file
        subj = f" · {f.subject}" if f.subject else ""
        out.append(f"{glyph} [{f.rule}] {f.title} — {f.message} ({where}{subj})")
    shown = min(len(subset) - offset, limit) if limit > 0 else len(subset) - offset
    rest = len(subset) - offset - max(shown, 0)
    if rest > 0:
        out.append(f"… 나머지 {rest}건 (--limit {limit + rest} 또는 --severity·--area 로 좁혀 보기)")
    if not subset:
        out.append("걸린 규칙이 없습니다.")
    return out


def grouped_lines(result: AuditResult, limit: int = 20) -> list[str]:
    from collections import Counter
    counter = Counter((f.rule, f.severity) for f in result.findings)
    out = []
    for (rule, sev), n in sorted(counter.items(), key=lambda kv: (SEVERITY_ORDER.index(kv[0][1]), -kv[1], kv[0][0]))[:limit]:
        r = get_rule(rule)
        glyph = SEVERITY_GLYPH.get(sev, "·")
        out.append(f"{glyph} [{rule}] {r.title if r else ''} × {n}")
    rest = len(counter) - limit
    if rest > 0:
        out.append(f"… 나머지 규칙 {rest}종")
    if not counter:
        out.append("걸린 규칙이 없습니다.")
    return out


def area_lines(result: AuditResult) -> list[str]:
    out = []
    for a in AREA_ORDER:
        n = result.area_counts.get(a, 0)
        rules = [f for f in result.findings if f.area == a]
        c = {s: sum(1 for f in rules if f.severity == s) for s in SEVERITY_ORDER}
        label = AREA_LABEL[a]
        if n:
            out.append(f"{label} ({a}) — {n}건 (막음 {c['block']} · 주의 {c['warn']} · 참고 {c['note']} · 확인 {c['hold']})")
        else:
            out.append(f"{label} ({a}) — 0건")
    return out


def catalog_lines(area: str = "") -> list[str]:
    if area and area not in AREA_ORDER:
        raise ValueError(f"모르는 영역 {area!r} — {' · '.join(AREA_ORDER)}")
    out = []
    total = count_by_severity()
    for a in AREA_ORDER:
        if area and a != area:
            continue
        rs = [r for r in RULES if r.area == a]
        c = {s: sum(1 for r in rs if r.severity == s) for s in SEVERITY_ORDER}
        out.append(f"■ {AREA_LABEL[a]} ({a}) — {len(rs)}종 (막음 {c['block']} · 주의 {c['warn']} · 참고 {c['note']} · 확인 {c['hold']})")
        for r in rs:
            out.append(f"  {SEVERITY_GLYPH[r.severity]} {r.id} — {r.title}")
    out.append("")
    out.append(f"규칙 {RULE_COUNT}종 = 막음 {total['block']} · 주의 {total['warn']} · 참고 {total['note']} · 확인 {total['hold']}")
    out.append("점수 = 100 − 막음×25 − 주의×8 · 막음·확인 있으면 보류")
    return out


def explain_rule(rule_id: str) -> list[str]:
    r = get_rule(rule_id)
    if r is None:
        raise ValueError(f"모르는 규칙 {rule_id!r}")
    return [
        f"[{r.id}] {r.title}",
        f"영역: {AREA_LABEL[r.area]} ({r.area}) · 심각도: {SEVERITY_LABEL[r.severity]} ({r.severity}) · 점수 −{25 if r.severity == 'block' else 8 if r.severity == 'warn' else 0}",
        f"보는 것: {r.looks}",
        f"자동 수정: {'가능' if r.fixable else ('가능(고치기 규칙 있음)' if r.id in _FIXABLE_IDS else '안 함 — 사람이 정한다')}",
    ]


_FIXABLE_IDS = {
    "acl-plaintext-password", "acl-file-comment-line", "net-protected-mode-no",
    "danger-enable-debug-yes", "danger-enable-debug-local", "danger-enable-module-yes",
    "danger-enable-module-local", "danger-enable-protected-configs-yes",
    "danger-enable-protected-configs-local", "repl-replica-read-only-no",
    "persist-appendfsync-no", "persist-stop-writes-no", "persist-rdbchecksum-no",
    "persist-sanitize-dump-payload-no", "hyg-tcp-keepalive-zero",
    "net-unixsocket-world", "net-unixsocket-group", "acl-pubsub-default-allchannels",
    "cluster-allow-reads-when-down-yes",
}


def overview_lines(tool_count: int = 0) -> list[str]:
    c = count_by_severity()
    return [
        "redis-guard — redis.conf 와 ACL 파일을 붙이기 전에 읽는 MCP",
        "읽기 전용 · 오프라인 · Redis 실행 없음 · 런타임 의존성 mcp 뿐",
        "",
        f"규칙 {RULE_COUNT}종 (막음 {c['block']} · 주의 {c['warn']} · 참고 {c['note']} · 확인 {c['hold']})",
        "점수 = 100 − 막음×25 − 주의×8 · 막음·확인 있으면 보류(exit 2) · 주의만 있으면 주의(exit 1) · 아니면 통과(exit 0)",
        "",
        "하는 일:",
        "  · redis.conf 를 Redis 처럼 읽는다 — sdssplitargs(따옴표·이스케이프) · 줄 머리 '#' 만 주석 · include · 마지막 값",
        "  · ACL 파일과 `user` 줄을 Redis ACLSetUser 처럼 적용 — on/off · nopass · SHA-256 해시 · ~/%R~/%W~ · & · +@cat · +cmd|sub · +cmd|firstarg · 선택자 (...)",
        "  · 사용자 하나가 명령·키·채널을 쓸 수 있는지 계산한다 (Redis `ACL DRYRUN` 과 같은 질문)",
        "  · 고칠 수 있는 것만 새 파일에 쓰고 다시 읽어 채점한다 (원본 불변 · 뜻 지문 비교)",
        "",
        "판정하지 않는 것:",
        "  · Redis 를 실제로 띄우지 않는다 — 실행 중인 상태·메모리·복제 지연·네트워크 접근성은 모른다",
        "  · 모듈(loadmodule) 코드·경로의 파일 내용은 보지 않는다",
        "  · TLS 인증서의 유효성·만료·체인은 보지 않는다 (파일 이름과 지시어만 본다)",
        "  · ACL 파일 안 비밀번호의 실제 강도는 흔한 비밀번호 목록까지만 본다",
        "  · 명령 표는 Redis 8.0.2 스냅샷 — 그 뒤에 생긴 명령은 모른다고 막는다(확인·hold)",
        "  · Redis 6.2 는 같은 사용자 줄을 합쳐 읽지만 이 도구는 7.0+ 처럼 중복을 막음으로 본다",
        "",
        f"툴 {tool_count}개 · 명령 표 394개(하위 포함) · 파라미터 203개 (Redis 8.0.2 COMMAND LIST · ACL CAT · CONFIG GET *)",
    ]


def effective_lines(result: AuditResult, keyword: str = "", limit: int = 0) -> list[str]:
    eff = result.effective
    if not eff:
        return ["설정 파일이 없습니다."]
    keys = sorted(k for k in eff if not k.startswith("__") and (not keyword or keyword in k))
    out = [f"유효 설정 {len(keys)}개" + (f" ('{keyword}' 포함)" if keyword else "")]
    for k in keys[:limit] if limit else keys:
        v = eff[k]
        if k in ("requirepass", "masterauth") and v:
            v = f"(비밀번호 있음 · {len(v)}자 — 값은 출력하지 않음)"
        out.append(f"  {k} = {v}")
    if limit and len(keys) > limit:
        out.append(f"… 나머지 {len(keys) - limit}개")
    return out


def directives_lines(result: AuditResult, limit: int = 30) -> list[str]:
    b = result.bundle
    if b is None or b.conf is None:
        return ["설정 파일이 없습니다."]
    ds = b.conf.directives
    out = [f"지시어 {len(ds)}개 (include 펼침 포함 · 파일 {len(b.conf.files)}개)"]
    for d in ds[:limit] if limit else ds:
        args = " ".join(d.args[1:])
        if d.name in ("requirepass", "masterauth") and args:
            args = f"({len(args)}자 비밀번호 — 값은 출력하지 않음)"
        if d.name == "user" and len(d.args) > 2:
            args = " ".join(d.args[1:2]) + " …(비밀번호 원문은 출력하지 않음)"
        out.append(f"  {d.file}:{d.line}  {d.raw_name} {args}".rstrip())
    if limit and len(ds) > limit:
        out.append(f"… 나머지 {len(ds) - limit}개")
    if b.conf.includes:
        out.append(f"include {len(b.conf.includes)}개 — " + ", ".join(
            f"{x['arg']}{'' if x['resolved'] else ' (못 읽음)'}" for x in b.conf.includes[:8]))
    return out


def users_lines(result: AuditResult, limit: int = 0) -> list[str]:
    b = result.bundle
    if b is None:
        return ["불러온 설정이 없습니다."]
    out = [f"사용자 {len(b.users)}명"]
    for u in list(b.users.values())[:limit] if limit else list(b.users.values()):
        state = "on" if u.enabled else "off"
        if u.nopass:
            auth = "nopass"
        elif u.passwords:
            auth = f"비밀번호 해시 {len(u.passwords)}개"
        else:
            auth = "비밀번호 없음"
        keys = "~*" if u.allkeys else (" ".join(k.token() for k in u.keys) or "키 없음")
        chans = "&*" if u.allchannels else (" ".join("&" + c for c in u.channels) or "채널 없음")
        cmds = " ".join(r.token() for r in u.rules) or "-@all"
        where = f"{u.source}:{u.line}" if u.source else u.origin
        sel = f" · 선택자 {len(u.selectors)}개" if u.selectors else ""
        err = f" · 오류 {len(u.errors)}개" if u.errors else ""
        out.append(f"  {u.name or '(빈 이름)'} — {state} · {auth} · {keys} · {chans} · {cmds}{sel}{err} ({where})")
    if limit and len(b.users) > limit:
        out.append(f"… 나머지 {len(b.users) - limit}명")
    return out


def acl_list_lines(result: AuditResult) -> list[str]:
    b = result.bundle
    if b is None:
        return ["불러온 설정이 없습니다."]
    return [render_acl_line(u) for u in b.users.values()]


def user_explain_lines(result: AuditResult, username: str, limit: int = 20) -> list[str]:
    b = result.bundle
    from .commands import load_db
    db = load_db()
    if b is None or username not in b.users:
        raise ValueError(f"사용자 '{username}' 이 없다 — 있는 사용자: {', '.join(b.users) if b else ''}")
    u = b.users[username]
    out = [f"사용자 {u.name or '(빈 이름)'} · {'on' if u.enabled else 'off'} · "
           f"{'nopass' if u.nopass else ('비밀번호 해시 ' + str(len(u.passwords)) + '개') if u.passwords else '비밀번호 없음'} · "
           f"출처 {u.source or u.origin}{':' + str(u.line) if u.line else ''}"]
    if u.errors:
        for e in u.errors:
            out.append(f"  ■ 오류 [{e.rule}] {e.message} (토큰 '{e.token}')")
    out.append(f"  키: {'~*' if u.allkeys else (' '.join(k.token() for k in u.keys) or '없음')}")
    out.append(f"  채널: {'&*' if u.allchannels else (' '.join('&' + c for c in u.channels) or '없음')}")
    out.append(f"  명령 규칙: {' '.join(r.token() for r in u.rules)}")
    for i, sel in enumerate(u.selectors, start=1):
        out.append(f"  선택자 {i}: 키 {'~*' if sel.allkeys else (' '.join(k.token() for k in sel.keys) or '없음')} · "
                   f"채널 {'&*' if sel.allchannels else (' '.join('&' + c for c in sel.channels) or '없음')} · "
                   f"명령 {' '.join(r.token() for r in sel.rules)}")
    if db.commands and not u.errors:
        allowed = allowed_entries(u, db)
        names = sorted(n for n, ok in allowed.items() if ok and not db.is_container(n))
        dangerous = [n for n in names if db.commands[n].is_dangerous]
        admin = [n for n in names if db.commands[n].is_admin]
        keyed = [n for n in names if db.commands[n].needs_keys]
        pubsub = [n for n in names if db.commands[n].is_pubsub]
        out.append(f"  쓸 수 있는 명령 {len(names)}개 (하위 포함) — 키 필요 {len(keyed)} · pubsub {len(pubsub)} · 위험 {len(dangerous)} · 관리 {len(admin)}")
        if dangerous:
            out.append(f"    위험: {', '.join(dangerous[:limit])}{' …' if len(dangerous) > limit else ''}")
        if admin:
            out.append(f"    관리: {', '.join(admin[:limit])}{' …' if len(admin) > limit else ''}")
        if names:
            out.append(f"    명령: {', '.join(names[:limit])}{' …' if len(names) > limit else ''}")
    return out


def acl_check_lines(result: AuditResult, username: str, command: str, keys: str = "",
                    channel: str = "", args: str = "") -> list[str]:
    b = result.bundle
    from .commands import load_db
    db = load_db()
    if b is None or username not in b.users:
        raise ValueError(f"사용자 '{username}' 이 없다 — 있는 사용자: {', '.join(b.users) if b else ''}")
    u = b.users[username]
    key_list = [k for k in keys.replace(",", " ").split() if k]
    arg_list = [a for a in args.split() if a] if args else []
    res = check_permission(u, db, command, keys=key_list, channel=channel or None, args=arg_list)
    word = "허용" if res.allowed else "거부"
    detail = res.detail
    extra = []
    if res.layer:
        extra.append(res.layer)
    if res.rule:
        extra.append(f"규칙 {res.rule}")
    head = f"ACL CHECK — {username} · {command}{(' ' + args) if args else ''}"
    if key_list:
        head += f" · 키 {','.join(key_list)}"
    if channel:
        head += f" · 채널 {channel}"
    out = [f"{head} → {word} ({detail}{' · ' + ' · '.join(extra) if extra else ''})"]
    if res.entry:
        e = db.get(res.entry)
        if e is not None and e.needs_keys and not key_list:
            out.append("  (키를 주지 않아 키 권한은 확인하지 않았다 — keys 인자로 확인)")
    return out


def fix_plan_lines(plan) -> list[str]:
    if plan.refused:
        return [f"고칠 수 없다 — {plan.refused}"]
    if plan.count == 0:
        return ["고칠 것이 없습니다."]
    from collections import Counter
    c = Counter(i.rule for i in plan.items)
    out = [f"자동 수정 {plan.count}건 · {len(c)}종 (새 파일에만 씁니다)"]
    for it in plan.items:
        mark = "삭제" if it.kind == "drop-comment" else f"→ {it.after}"
        before = "" if it.kind == "drop-comment" else f"{it.before} "
        out.append(f"  {it.file}:{it.line} [{it.rule}] {before}{mark}")
    out.append("  사람 몫: 열림(bind·nopass·~*)·비밀번호 선택·모르는 것 — 없는 것을 지어내지 않는다")
    return out


def fix_outcome_lines(outcome: dict) -> list[str]:
    b = outcome["before"]
    a = outcome["after"]
    c = outcome["compare"]
    plan = outcome["plan"]
    out = [f"새 파일에 썼습니다 — {', '.join(outcome['files'])} · 자동 적용 {plan.count}건"]
    out.append(f"점수 {b.score} → {a.score} · 판정 {_ko(b.verdict)} → {_ko(a.verdict)}")
    out.append(f"막음 {b.counts['block']} → {a.counts['block']} · 주의 {b.counts['warn']} → {a.counts['warn']} · "
               f"참고 {b.counts['note']} → {a.counts['note']} · 확인 {b.counts['hold']} → {a.counts['hold']}")
    out.append(f"해결 {len(c['resolved_rules'])}종(지적 {c['resolved_findings']}건) · 새로 생김 {len(c['new_rules'])}종 · 남음 {len(c['persisted_rules'])}종")
    out.append(f"뜻 확인: 바뀐 설정 지시어 {len(outcome['changed_keys'])}개 · 사용자 지문 동일")
    return out


def _ko(verdict: str) -> str:
    return {"pass": "통과", "warn": "주의", "hold": "보류"}[verdict]


def compare_lines(cmp: dict) -> list[str]:
    b, a = cmp["before"], cmp["after"]
    out = [f"before {b['score']}/100 {_ko(b['verdict'])} (지적 {b['findings']}건) → after {a['score']}/100 {_ko(a['verdict'])} (지적 {a['findings']}건)"]
    if cmp["resolved_rules"]:
        out.append(f"해결 {len(cmp['resolved_rules'])}종: " + ", ".join(cmp["resolved_rules"][:20]) + (" …" if len(cmp["resolved_rules"]) > 20 else ""))
    if cmp["new_rules"]:
        out.append(f"새로 생김 {len(cmp['new_rules'])}종: " + ", ".join(cmp["new_rules"][:20]))
    if cmp["persisted_rules"]:
        out.append(f"남음 {len(cmp['persisted_rules'])}종: " + ", ".join(cmp["persisted_rules"][:20]) + (" …" if len(cmp["persisted_rules"]) > 20 else ""))
    if not cmp["resolved_rules"] and not cmp["new_rules"]:
        out.append("달라진 규칙이 없습니다.")
    return out


def diff_lines(diff: dict, cmp: dict | None = None) -> list[str]:
    out = []
    ch = diff["config_changed"]
    out.append(f"유효 설정 변화 {len(ch)}개")
    for item in ch[:40]:
        out.append(f"  {item['key']}: {item['before']!r} → {item['after']!r}")
    if len(ch) > 40:
        out.append(f"  … 나머지 {len(ch) - 40}개")
    if diff["users_added"]:
        out.append("사용자 추가: " + ", ".join(diff["users_added"]))
    if diff["users_removed"]:
        out.append("사용자 삭제: " + ", ".join(diff["users_removed"]))
    if diff["users_changed"]:
        for uc in diff["users_changed"]:
            out.append(f"사용자 변경 {uc['user']}: " + " · ".join(uc["fields"]))
    if not (ch or diff["users_added"] or diff["users_removed"] or diff["users_changed"]):
        out.append("설정·사용자 모두 같습니다.")
    if cmp is not None:
        out.append("")
        out.extend(compare_lines(cmp))
    return out


def stats_dict(result: AuditResult) -> dict:
    payload = dict(result.stats)
    payload.update({"label": result.label, "score": result.score, "verdict": result.verdict,
                    "counts": result.counts, "area_counts": result.area_counts,
                    "rule_count": result.rule_count,
                    "top_rules": _top_rules(result)})
    return payload


def _top_rules(result: AuditResult) -> list[dict]:
    from collections import Counter
    c = Counter(f.rule for f in result.findings)
    return [{"rule": k, "count": v} for k, v in c.most_common(10)]
