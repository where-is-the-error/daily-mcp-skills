"""사람이 읽는 보고 — 점수·판정·표·고칠 순서, 그리고 늘 한계."""

from __future__ import annotations

from collections import Counter

from . import rules as rulebook
from .audit import AuditResult
from .fix import Action, ApplyResult
from .model import Catalog, Finding, SEVERITY_MARK, display_width

LIMITS = (
    "모르는 것: 번역의 뜻·품질·문화 적합성, 코드가 실제로 이 키를 쓰는지(파일만 봄), "
    "기계번역, 스크린샷·이미지 속 글자, 앱스토어 심사. 용어집·길이 예산을 주지 않으면 "
    "그 두 검사는 건너뛴다. 원문이 없는 카탈로그는 구조를 견줄 수 없다."
)

_IMPACT = {
    "원문이 그대로 나감": {"missing-key", "state-new", "po-fuzzy", "po-untranslated",
                    "empty-translation", "whitespace-translation", "state-needs-review"},
    "깨지거나 오류": {"placeholder-missing", "placeholder-extra", "placeholder-type",
                 "placeholder-count", "placeholder-name", "icu-syntax", "icu-arg-missing",
                 "icu-arg-extra", "icu-arg-type", "icu-select-keys", "icu-broken",
                 "html-missing", "html-extra", "html-unbalanced", "url-missing",
                 "email-missing", "plural-missing-other", "plural-forms-short",
                 "plural-form-empty", "plural-flat-target", "duplicate-key", "parse-error",
                 "control-char"},
    "문법이 틀림": {"plural-missing-category", "plural-invented", "plural-unknown-category",
                "plural-extra-category", "icu-plural-exact", "placeholder-index"},
    "용어·일관성": {"glossary-missing", "glossary-do-not-translate", "glossary-forbidden",
                "inconsistent-translation", "untranslated-identical",
                "identical-across-locales"},
    "길이·형식": {"length-over-budget", "length-over-budget-block", "bom", "crlf",
              "encoding-fallback", "orphan-key", "source-missing", "source-empty",
              "key-empty", "po-obsolete", "po-header-plural-mismatch", "po-malformed",
              "state-stale", "untranslated-ratio", "ellipsis-style", "punctuation-end",
              "newline-count", "leading-space", "trailing-space", "plural-unknown-locale"},
}


def _rule_title(rule_id: str) -> str:
    found = rulebook.rule(rule_id)
    return found.title if found else rule_id


def _group_impacts(result: AuditResult) -> dict[str, int]:
    out: dict[str, int] = {}
    for label, rules in _IMPACT.items():
        count = sum(1 for finding in result.findings if finding.rule in rules)
        if count:
            out[label] = count
    return out


def finding_line(finding: Finding) -> str:
    return (f"{SEVERITY_MARK.get(finding.severity, '?')} [{finding.locale or '-'}] "
            f"{finding.key} — {finding.detail}")


def render_summary(result: AuditResult, limit: int = 12) -> str:
    catalog = result.catalog
    counts = result.counts()
    lines = [f"■ {catalog.root}"]
    lines.append(f"메시지 {len(catalog.messages):,}개 · 로케일 {len(catalog.locales)}개 "
                 f"({', '.join(catalog.locales[:8])}{'…' if len(catalog.locales) > 8 else ''}) "
                 f"· 파일 {len(catalog.files)}개 · 형식 {', '.join(sorted(set(catalog.formats))) or '-'}")
    lines.append(f"점수 {result.score}/100 · 판정 {result.verdict} "
                 f"(막음 {counts.get('block', 0)} · 주의 {counts.get('warn', 0)} · "
                 f"참고 {counts.get('info', 0)})")
    for label, count in _group_impacts(result).items():
        lines.append(f"  · {label}: {count}건")
    lines.append("")
    lines.append("로케일          번역      없음      빔   원문과같음   번역률")
    for locale, stats in result.stats.get("locales", {}).items():
        lines.append(f"{locale:<12} {stats['present']:>7,} {stats['missing']:>7,} "
                     f"{stats['empty']:>5,} {stats['same']:>8,}   {stats['coverage']:>6.1%}")
    if result.findings:
        lines.append("")
        lines.append("많이 걸린 규칙")
        for rule_id, count in list(result.rules_hit().items())[:8]:
            rule = rulebook.rule(rule_id)
            severity = rule.severity if rule else "warn"
            lines.append(f"  {SEVERITY_MARK.get(severity, '?')} {rule_id} ×{count:,} — "
                         f"{_rule_title(rule_id)}")
        lines.append("")
        lines.append("먼저 볼 것")
        ordered = sorted(result.findings,
                         key=lambda f: ({"block": 0, "warn": 1, "info": 2}[f.severity], f.rule))
        for finding in ordered[:limit]:
            lines.append("  " + finding_line(finding))
        if len(result.findings) > limit:
            lines.append(f"  … 외 {len(result.findings) - limit:,}건 (find_problems)")
    else:
        lines.append("")
        lines.append("걸린 것이 없습니다 — 이대로 배포해도 됩니다.")
    lines.append("")
    lines.append(LIMITS)
    return "\n".join(lines)


def render_findings(result: AuditResult, items: list[Finding], limit: int = 50) -> str:
    if not items:
        return "조건에 맞는 발견이 없습니다."
    lines = [finding_line(finding) for finding in items[:limit]]
    if len(items) > limit:
        lines.append(f"… 외 {len(items) - limit:,}건")
    counts = Counter(finding.severity for finding in items)
    lines.append(f"합계 막음 {counts.get('block', 0):,} · 주의 {counts.get('warn', 0):,} · "
                 f"참고 {counts.get('info', 0):,}")
    return "\n".join(lines)


def render_locales(result: AuditResult) -> str:
    catalog = result.catalog
    lines = [f"소스 {catalog.source_locale} · 로케일 {len(catalog.locales)}개 · "
             f"키 {len(catalog.messages):,}개 · 번역률"]
    for locale, stats in result.stats.get("locales", {}).items():
        states = Counter(f.rule for f in result.findings
                         if f.locale == locale and f.rule.startswith("state-"))
        extra = ""
        if states:
            extra = " · 상태 " + ", ".join(f"{k[6:]} {v}" for k, v in states.items())
        lines.append(f"  {locale:<10} 번역 {stats['present']:>6,} / 없음 {stats['missing']:>6,} "
                     f"/ 빔 {stats['empty']:>4,} / 원문과같음 {stats['same']:>4,} "
                     f"/ {stats['coverage']:.1%}{extra}")
    return "\n".join(lines) + "\n" + LIMITS


def render_states(result: AuditResult) -> str:
    rules = ["state-new", "state-needs-review", "state-stale", "po-fuzzy", "po-untranslated",
             "po-obsolete", "po-header-plural-mismatch", "po-malformed"]
    lines = []
    for rule_id in rules:
        items = [f for f in result.findings if f.rule == rule_id]
        if not items:
            continue
        by_locale = Counter(f.locale for f in items)
        lines.append(f"{SEVERITY_MARK[rulebook.severity(rule_id)]} {rule_id} ×{len(items):,} — "
                     f"{_rule_title(rule_id)}")
        lines.append("    " + ", ".join(f"{locale or '-'} {count:,}" for locale, count in
                                        by_locale.most_common(8)))
        for finding in items[:3]:
            lines.append("    " + finding_line(finding))
    if not lines:
        lines.append("상태에서 걸린 것이 없습니다 (new·needs_review·fuzzy·obsolete 없음).")
    lines.append("")
    lines.append("String Catalog 의 new 는 '번역률 100%'와 별개로 소스 언어가 출하된다. "
                 "fuzzy 도 gettext 가 기본적으로 빼고 컴파일한다.")
    return "\n".join(lines)


def render_plural(result: AuditResult) -> str:
    lines = ["로케일별 필요한 복수형 범주(정수 0~999, CLDR):"]
    for locale, categories in result.stats.get("plural", {}).items():
        lines.append(f"  {locale:<10} {', '.join(categories) if categories else '모름'}")
    lines.append("")
    items = [f for f in result.findings if f.rule.startswith("plural-")]
    if items:
        for finding in items[:30]:
            lines.append("  " + finding_line(finding))
        if len(items) > 30:
            lines.append(f"  … 외 {len(items) - 30}건")
    else:
        lines.append("복수형에서 걸린 것이 없습니다.")
    lines.append("")
    lines.append("한국어·일본어·중국어는 other 하나면 되고, 폴란드어는 one/few/many, "
                 "아랍어는 zero/one/two/few/many/other 를 쓴다. gettext 의 msgstr[n] 은 "
                 "이 순서로 읽는다.")
    return "\n".join(lines)


def render_placeholders(result: AuditResult) -> str:
    items = [f for f in result.findings if f.rule in {
        "placeholder-missing", "placeholder-extra", "placeholder-type", "placeholder-count",
        "placeholder-name", "placeholder-index", "icu-syntax", "icu-arg-missing",
        "icu-arg-extra", "icu-arg-type", "icu-select-keys", "icu-broken", "icu-plural-exact",
        "html-missing", "html-extra", "html-unbalanced", "url-missing", "email-missing",
        "newline-count", "leading-space", "trailing-space", "control-char",
        "ellipsis-style", "punctuation-end"}]
    if not items:
        return "자리표시자·태그에서 걸린 것이 없습니다.\n" + LIMITS
    lines = [finding_line(finding) for finding in items[:40]]
    if len(items) > 40:
        lines.append(f"… 외 {len(items) - 40:,}건")
    lines.append("")
    lines.append("자리표시자는 기계가 고치지 않는다 — 문장을 다시 써야 하기 때문이다.")
    return "\n".join(lines)


def render_glossary(result: AuditResult) -> str:
    items = [f for f in result.findings if f.rule.startswith("glossary-")]
    if not result.catalog.glossary:
        return "용어집을 주지 않았습니다 — --glossary 로 JSON 을 주면 용어 검사를 한다."
    if not items:
        return "용어집과 어긋난 곳이 없습니다."
    lines = [finding_line(finding) for finding in items[:40]]
    if len(items) > 40:
        lines.append(f"… 외 {len(items) - 40}건")
    return "\n".join(lines)


def render_length(result: AuditResult) -> str:
    items = [f for f in result.findings if f.rule.startswith("length-")]
    if not result.catalog.budgets:
        return "길이 예산을 주지 않았습니다 — --budgets 로 JSON 을 주면 UI 폭을 잰다."
    if not items:
        return "길이 예산을 넘은 번역이 없습니다."
    lines = [finding_line(finding) for finding in items[:40]]
    if len(items) > 40:
        lines.append(f"… 외 {len(items) - 40}건")
    lines.append("폭은 동아시아 넓은 글자 2, 결합문자 0 으로 센다.")
    return "\n".join(lines)


def render_consistency(result: AuditResult) -> str:
    items = [f for f in result.findings
             if f.rule in ("inconsistent-translation", "identical-across-locales")]
    if not items:
        return "같은 원문의 다른 번역, 여러 언어의 같은 문장이 없습니다."
    lines = [finding_line(finding) for finding in items[:30]]
    if len(items) > 30:
        lines.append(f"… 외 {len(items) - 30}건")
    return "\n".join(lines)


def render_fix_plan(plan: list[Action], limit: int = 20) -> str:
    additions = [action for action in plan if action.kind == "add"]
    manual = [action for action in plan if action.kind == "manual"]
    lines = [f"추가할 키 {len(additions):,}개 · 손으로 고칠 것 {len(manual):,}건"]
    for action in additions[:limit]:
        lines.append("  " + action.line())
    if len(additions) > limit:
        lines.append(f"  … 외 {len(additions) - limit:,}개")
    if manual:
        lines.append("")
        lines.append("손으로 고칠 것 (규칙별)")
        by_rule = {}
        for action in manual:
            by_rule.setdefault(action.rule, []).append(action)
        for rule_id, actions in sorted(by_rule.items(), key=lambda item: -len(item[1]))[:12]:
            rule = rulebook.rule(rule_id)
            lines.append(f"  {SEVERITY_MARK.get(rule.severity if rule else 'warn', '?')} "
                         f"{rule_id} ×{len(actions)} — {_rule_title(rule_id)}")
            if rule:
                lines.append(f"      → {rule.fix}")
            lines.append(f"      예: [{actions[0].locale}] {actions[0].key} — {actions[0].detail}")
    lines.append("")
    lines.append("apply_plan 은 '추가'만 한다 — 기존 번역은 바꾸지 않고, 원본 폴더도 건드리지 않는다.")
    return "\n".join(lines)


def render_apply(result: ApplyResult) -> str:
    lines = [f"새 폴더: {result.out}",
             f"추가한 키 {result.added:,}개 · 쓴 파일 {len(result.files)}개 · 건너뜀 {result.skipped}"]
    if result.files:
        lines.append("  " + ", ".join(result.files[:8]) + (" …" if len(result.files) > 8 else ""))
    lines.append(f"점수 {result.score_before} → {result.score_after}")
    lines.append(f"기존 번역이 사라지거나 바뀐 것: {len(result.lost)}건")
    for key, locale in result.lost[:5]:
        lines.append(f"  잃음 [{locale}] {key}")
    for error in result.errors:
        lines.append(f"  오류: {error}")
    lines.append("")
    lines.append("추가한 키는 원문 그대로이고 '미번역' 상태다 — 번역을 대신하지 않는다.")
    return "\n".join(lines)


def render_compare(comparison: dict) -> str:
    before: AuditResult = comparison["before"]
    after: AuditResult = comparison["after"]
    lines = [f"점수 {before.score} → {after.score} · 판정 {before.verdict} → {after.verdict}"]
    resolved = comparison["resolved"]
    appeared = comparison["appeared"]
    if resolved:
        lines.append("해결된 규칙")
        for (rule_id, locale), count in sorted(resolved.items(), key=lambda item: -item[1])[:12]:
            lines.append(f"  − {rule_id} [{locale or '-'}] {count}")
    if appeared:
        lines.append("새로 생긴 규칙")
        for (rule_id, locale), count in sorted(appeared.items(), key=lambda item: -item[1])[:12]:
            lines.append(f"  + {rule_id} [{locale or '-'}] {count}")
    lost = comparison["lost"]
    lines.append(f"기존 번역이 사라지거나 바뀐 것: {len(lost)}건")
    for key, locale in lost[:8]:
        lines.append(f"  잃음 [{locale}] {key}")
    return "\n".join(lines)


def render_rules(area: str = "") -> str:
    lines = []
    for rule in rulebook.by_area(area):
        lines.append(f"{SEVERITY_MARK[rule.severity]} {rule.id:<28} [{rule.area}] {rule.title}")
    lines.append("")
    lines.append(f"규칙 {rulebook.stats()['total']}개 — "
                 f"막음 {rulebook.stats().get('block', 0)} · "
                 f"주의 {rulebook.stats().get('warn', 0)} · "
                 f"참고 {rulebook.stats().get('info', 0)}")
    return "\n".join(lines)


def render_rule(rule_id: str) -> str:
    rule = rulebook.rule(rule_id)
    if rule is None:
        return f"모르는 규칙입니다: {rule_id}"
    return "\n".join([
        f"{SEVERITY_MARK[rule.severity]} {rule.id} — {rule.title}",
        f"영역: {rule.area} · 심각도: {rule.severity}",
        f"왜: {rule.why}",
        f"고치기: {rule.fix}",
    ])


def render_overview(catalog: Catalog, result: AuditResult) -> str:
    summary = catalog.summary()
    lines = [
        "i18n-guard — 번역률이 아니라 배포 가능성을 잰다.",
        f"카탈로그: {summary['root']}",
        f"메시지 {summary['messages']:,} · 로케일 {summary['locales']} "
        f"({', '.join(catalog.locales)}) · 파일 {summary['files']} · 형식 {', '.join(summary['formats'])}",
        f"소스 {catalog.source_locale} · 점수 {result.score} · 판정 {result.verdict}",
        "",
        "읽는 형식: gettext .po · Apple .xcstrings/.strings · JSON(nested/flat) · Flutter .arb",
        "검사: 커버리지 · String Catalog 상태 · 자리표시자/ICU/HTML · 복수형(CLDR) · "
        "용어집 · UI 길이 · 일관성 · 형식",
        "",
        "모르는 것: " + LIMITS,
    ]
    if catalog.notes:
        lines.append("")
        lines.append("읽기 메모")
        for note in catalog.notes[:8]:
            lines.append("  · " + note)
    return "\n".join(lines)


def render_key(result: AuditResult, key: str) -> str:
    message = result.catalog.messages.get(key)
    if message is None:
        return f"키를 찾지 못했습니다: {key}"
    lines = [f"{key}", f"원문: {message.source!r}"]
    if message.source_plural:
        lines.append(f"복수 원문: {message.source_plural!r}")
    if message.context:
        lines.append(f"문맥: {message.context}")
    for locale, translation in message.translations.items():
        state = f" ({translation.state})" if translation.state else ""
        flag = " [" + ",".join(sorted(translation.flags)) + "]" if translation.flags else ""
        text = translation.merged_text()
        lines.append(f"  {locale:<10} {text!r}{state}{flag}")
        for category, value in translation.plural.items():
            lines.append(f"      {category}: {value!r}")
    related = [f for f in result.findings if result._key_matches(f.key, key)]
    if related:
        lines.append("발견")
        lines.extend("  " + finding_line(f) for f in related[:10])
    return "\n".join(lines)


def decor(catalog: Catalog) -> str:
    return (f"소스 {catalog.source_locale} · 로케일 {len(catalog.locales)} · "
            f"키 {len(catalog.messages):,} · 평균 폭 "
            f"{sum(display_width(m.source or '') for m in catalog.messages.values()) // max(1, len(catalog.messages))}")
