"""출력 — 같은 사실을 사람이 읽는 순서로.

점수·판정 → 쿼리별 → 걸린 것(막음/주의/참고) → 계획 → 예측 대 실측 → 인덱스 후보.
"""

from __future__ import annotations

from typing import Any

from . import advise, predict as PR, rules
from .audit import Audit, QueryResult
from .catalog import Catalog, Table, format_rows
from .plan import Plan

MARK = {"block": "■", "warn": "▲", "info": "·"}
VERDICT_MARK = {"보류": "■", "주의": "▲", "통과": "✓"}


def clean_sql(sql: str) -> str:
    body = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
    return " ".join(body.split())


def _ms(value: float | None) -> str:
    if value is None:
        return "?"
    if value >= 100:
        return f"{value:,.0f}ms"
    if value >= 10:
        return f"{value:,.1f}ms"
    return f"{value:,.2f}ms"


def render_summary(audit: Audit, limit: int = 8) -> str:
    counts = audit.counts()
    lines = [
        f"점수 {audit.score}/100 · 판정 {audit.verdict} "
        f"(막음 {counts['block']} · 주의 {counts['warn']} · 참고 {counts['info']}) · "
        f"쿼리 {len(audit.queries)}개",
    ]
    source = audit.catalog.summary()
    lines.append(f"대상 {audit.source} — 테이블 {source['tables']} · 인덱스 {source['indexes']} · "
                 f"행 {format_rows(source['rows'], True)}")
    shown = 0
    for finding in audit.findings:
        if finding["severity"] == "info":
            continue
        lines.append(f"{MARK[finding['severity']]} [{finding['query']}] {finding['message']}")
        if finding["evidence"]:
            lines.append(f"    증거 {finding['evidence']}")
        shown += 1
        if shown >= limit:
            break
    if shown == 0:
        lines.append("✓ 막음·주의에 걸린 것이 없습니다.")
    return "\n".join(lines)


def render_queries(audit: Audit) -> str:
    lines = []
    for query in audit.queries:
        counts = query.counts()
        top = next((f for f in query.findings if f["severity"] != "info"), None)
        tail = f" — {top['message']}" if top else ""
        lines.append(f"{VERDICT_MARK[query.verdict]} {query.name} · {query.score}/100 "
                     f"(막음 {counts['block']} · 주의 {counts['warn']} · 참고 {counts['info']}){tail}")
    return "\n".join(lines)


def render_query(result: QueryResult, findings_limit: int = 30) -> str:
    counts = result.counts()
    lines = [f"[{result.name}] {result.verdict} · {result.score}/100 "
             f"(막음 {counts['block']} · 주의 {counts['warn']} · 참고 {counts['info']})",
             f"SQL  {clean_sql(result.sql)[:160]}"]
    if result.error:
        lines.append(f"해석 오류  {result.error}")
    if result.findings:
        lines.append("걸린 것")
        for finding in result.findings[:findings_limit]:
            lines.append(f"  {MARK[finding['severity']]} {finding['rule']} — {finding['message']}")
            if finding["evidence"]:
                lines.append(f"      증거 {finding['evidence']}")
            if finding["fix"] and finding["severity"] != "info":
                lines.append(f"      고치기 {finding['fix']}")
        if len(result.findings) > findings_limit:
            lines.append(f"  … 외 {len(result.findings) - findings_limit}개")
    else:
        lines.append("걸린 것 없음")
    lines.append("계획(실측)")
    plan_text = result.plan.render() or "(없음)"
    lines.extend(f"  {line}" for line in plan_text.splitlines())
    if result.prediction and result.prediction.tables:
        lines.append("예측 대 실측")
        lines.append("  " + " | ".join(f"{d['alias']}: {d['predicted']}→{d['actual']}"
                                        + ("" if d["agree"] in (True, None) else " ✗")
                                        for d in result.diffs))
    if result.candidates:
        lines.append("인덱스 후보")
        for candidate in result.candidates[:4]:
            lines.append(f"  {candidate.ddl()}   ({candidate.reason})")
    return "\n".join(lines)


def render_plan(plan: Plan, prediction: PR.Prediction | None = None,
                diffs: list[dict[str, Any]] | None = None) -> str:
    lines = ["계획(EXPLAIN QUERY PLAN)"]
    if plan.error:
        lines.append(f"  오류: {plan.error}")
        return "\n".join(lines)
    for node in plan.nodes:
        lines.append("  " * node.depth + node.detail)
    if prediction and prediction.tables:
        lines.append("")
        lines.append("예측 대 실측")
        for diff in diffs or []:
            flag = "" if diff.get("agree") in (True, None) else "  ← 어긋남"
            lines.append(f"  {diff['alias']}: 예측 {diff['predicted']} · 실측 {diff['actual']}{flag}")
            if diff.get("note"):
                lines.append(f"      {diff['note']}")
    return "\n".join(lines)


def render_candidates(candidates: list[advise.Candidate], table: Table | None = None) -> str:
    if not candidates:
        return "인덱스 후보 없음"
    lines = [f"인덱스 후보 {len(candidates)}개"]
    for candidate in candidates:
        lines.append(f"· {candidate.ddl()}")
        lines.append(f"    이유 {candidate.reason} · 컬럼 {', '.join(candidate.columns)}")
    if table is not None:
        rows = format_rows(table.rows, table.rows_exact) if table.rows is not None else "?"
        lines.append(f"    현재 {table.name}: {rows}행 · 인덱스 {len(table.indexes)}개")
    return "\n".join(lines)


def render_measurement(measurement: advise.Measurement) -> str:
    if measurement.error:
        return f"측정 실패: {measurement.error}"
    speed = measurement.speedup
    speed_text = f"×{speed:,.0f}" if speed and speed >= 10 else (f"×{speed:,.1f}" if speed else "-")
    same = "같음" if measurement.same_rows else "다름!"
    return "\n".join([
        f"전 {_ms(measurement.before_ms)} → 후 {_ms(measurement.after_ms)}  ({speed_text})",
        f"행 {measurement.rows_before} → {measurement.rows_after} ({same}) · "
        f"중앙값 {measurement.repeats}회 · 메모리 사본",
        "계획 전: " + (measurement.plan_before.splitlines()[-1] if measurement.plan_before else "-"),
        "계획 후: " + (measurement.plan_after.splitlines()[-1] if measurement.plan_after else "-"),
        measurement.ddl.strip(),
    ])


def render_table(table: Table) -> str:
    rows = format_rows(table.rows, table.rows_exact) if table.rows is not None else "?"
    kind = "뷰" if table.is_view else ("WITHOUT ROWID" if table.without_rowid else "테이블")
    lines = [f"{table.name} ({kind}) — {rows}행 · 인덱스 {len(table.indexes)}개"]
    for column in table.columns:
        marks = []
        if column.pk:
            marks.append("PK")
        if column.notnull:
            marks.append("NOT NULL")
        if column.generated:
            marks.append("GENERATED")
        suffix = f"  [{', '.join(marks)}]" if marks else ""
        lines.append(f"  {column.name} {column.type} ({column.affinity}){suffix}")
    if table.rowid_alias is not None:
        lines.append(f"  ↔ rowid 별칭: {table.rowid_alias.name}")
    for index in table.indexes:
        unique = "UNIQUE " if index.unique else ""
        partial = " PARTIAL" if index.partial else ""
        columns = ", ".join(f"{c}{' DESC' if d else ''}"
                            for c, d in zip(index.columns, index.desc or [False] * len(index.columns)))
        coll = ", ".join(index.collations) if any(c != "BINARY" for c in index.collations) else ""
        lines.append(f"  {unique}INDEX {index.name} ({columns})"
                     + (f" COLLATE {coll}" if coll else "") + partial)
    return "\n".join(lines)


def render_tables(catalog: Catalog) -> str:
    lines = [f"테이블 {len(catalog.tables)} · 뷰 {len(catalog.views)} · 인덱스 {catalog.index_count}"
             f" · 통계 {'있음' if catalog.has_stats else '없음'}"
             f" · {catalog.sqlite_version}"]
    for table in catalog.all_tables():
        rows = format_rows(table.rows, table.rows_exact) if table.rows is not None else "?"
        lines.append(f"· {table.name} — {len(table.columns)}컬럼 · {rows}행 · 인덱스 {len(table.indexes)}개")
    for name in catalog.views:
        lines.append(f"· {name} (뷰)")
    return "\n".join(lines)


def render_rule(rule_id: str) -> str:
    rule = rules.RULES.get(rule_id)
    if rule is None:
        near = [r for r in rules.RULES if rule_id.lower() in r.lower()][:5]
        hint = f"\n비슷한 규칙: {', '.join(near)}" if near else ""
        return f"규칙을 찾지 못했습니다: {rule_id}{hint}"
    return "\n".join([
        f"{rule.id} · {rule.area} · {rule.severity}",
        f"제목  {rule.title}",
        f"왜:   {rule.why}",
        f"고치기 {rule.fix}",
        f"괜찮을 때 {rule.ok_when}",
    ])


def render_rules(area: str = "") -> str:
    items = [r for r in rules.RULES.values() if not area or r.area == area]
    lines = [f"규칙 합계 {len(rules.RULES)}종" + (f" · {area} {len(items)}종" if area else "")]
    for name in (rules.AREAS if not area else [area]):
        group = [r for r in items if r.area == name]
        if not group:
            continue
        counts = {sev: sum(1 for r in group if r.severity == sev) for sev in ("block", "warn", "info")}
        lines.append(f"[{name}] {len(group)}종 — 막음 {counts['block']} · 주의 {counts['warn']} · 참고 {counts['info']}")
        for rule in group:
            lines.append(f"  {MARK[rule.severity]} {rule.id} — {rule.title}")
    return "\n".join(lines)


def render_overview(audit: Audit) -> str:
    source = audit.catalog.summary()
    lines = [
        f"대상 {audit.source}",
        f"테이블 {source['tables']} · 뷰 {source['views']} · 인덱스 {source['indexes']} · "
        f"행 {format_rows(source['rows'], True)} · {source['bytes']:,}B",
        f"쿼리 {len(audit.queries)}개 · 점수 {audit.score}/100 · 판정 {audit.verdict}",
        f"규칙 {len(rules.RULES)}종 · 툴 17개",
        "",
        "이 도구가 모르는 것:",
        "· 실제 비용 — 통계가 없으면 계획만 보고, 시간은 재지 않는다",
        "· 다른 DB — SQLite 문법·계획만 읽는다(PostgreSQL·MySQL 계획은 다르다)",
        "· 동시성 — 락·트랜잭션·캐시는 범위 밖",
        "· 인덱스 생성 효과 — 메모리 사본에서 잰 값이며, 실제 쓰기 비용은 다르다",
    ]
    return "\n".join(lines)


def render_workload(audit: Audit, limit: int = 12) -> str:
    by_rule = audit.by_rule()
    ranked = sorted(by_rule.items(), key=lambda item: (-len(item[1]),
                                                      rules.RULES[item[0]].severity != "block"))
    lines = [f"워크로드 {len(audit.queries)}쿼리 · 점수 {audit.score}/100 · 판정 {audit.verdict}"]
    for rule_id, items in ranked[:limit]:
        rule = rules.RULES[rule_id]
        queries = ", ".join(sorted({item["query"] for item in items}))
        lines.append(f"{MARK[rule.severity]} {rule_id} ×{len(items)} — {rule.title}")
        lines.append(f"    쿼리 {queries} · {items[0]['message']}")
    if not ranked:
        lines.append("걸린 규칙 없음")
    return "\n".join(lines)


def render_compare(before: QueryResult, after: QueryResult) -> str:
    before_rules = {f["rule"] for f in before.findings}
    after_rules = {f["rule"] for f in after.findings}
    fixed = sorted(before_rules - after_rules)
    added = sorted(after_rules - before_rules)
    lines = [f"전 {before.score}/100 ({before.verdict}) → 후 {after.score}/100 ({after.verdict})",
             f"해결 {len(fixed)} · 남음 {len(before_rules & after_rules)} · 새로 생김 {len(added)}"]
    if fixed:
        lines.append("해결: " + ", ".join(fixed))
    if added:
        lines.append("새로: " + ", ".join(added))
    lines.append("계획 전: " + " | ".join(a.detail for a in before.plan.accesses[:4]))
    lines.append("계획 후: " + " | ".join(a.detail for a in after.plan.accesses[:4]))
    return "\n".join(lines)
