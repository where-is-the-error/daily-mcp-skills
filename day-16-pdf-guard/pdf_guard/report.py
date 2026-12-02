"""사람이 읽는 보고서 — 판정은 rules.py 가 하고, 이 파일은 문장으로 옮기기만 한다.

숫자 뒤에는 항상 '무엇을 쟀는지'를 붙인다. 모르는 것은 통과로 바꾸지 않고 '모른다'고 적는다.
"""

from __future__ import annotations

from .model import DocFacts, HiddenText, mm
from .rules import Finding, Report, RULES, SEVERITY_LABEL, SEVERITY_ORDER

HIDDEN_LABEL = {
    "box": "검은 도형이 덮음",
    "annot": "주석이 덮음",
    "image": "이미지가 덮음",
    "white": "흰 글자",
}

SECRET_LABEL = {
    "rrn": "주민등록번호 모양",
    "card": "카드번호 모양",
    "passport": "여권번호 모양",
    "phone": "전화번호",
    "email": "이메일 주소",
    "account": "계좌번호로 보이는 숫자",
}

LIMITS = """한계 — 이 도구가 보지 않는 것
· 스캔 이미지 안의 글자는 읽지 않습니다(OCR 없음). 이미지 '아래'에 남은 글자만 찾습니다.
· 비밀번호가 걸린 PDF 는 열지 않고, 열 수 없다고 말합니다.
· 덮인 글자인지는 150DPI 로 그린 픽셀이 평평한지로 봅니다 — 아주 얇은 선이나 반투명 덮개는
  사람 눈과 다르게 판정될 수 있습니다.
· '주민등록번호 모양'은 모양만 봅니다. 진짜 번호인지, 유효한 번호인지는 검증하지 않습니다.
· 200쪽을 넘는 문서는 앞 200쪽만 봅니다(그 사실을 보고서에 적습니다).
· 이 도구는 지우는 일만 합니다. 지운 자리에 무엇을 넣을지(마스킹 문구·서명)는 정하지 않습니다."""


def _size(kb: int) -> str:
    if kb >= 1024 * 1024:
        return f"{kb / 1024 / 1024:.1f}MB"
    return f"{kb / 1024:.1f}KB"


def name_of(facts: DocFacts) -> str:
    return facts.path.rsplit("/", 1)[-1] or facts.path


def summary_text(facts: DocFacts) -> str:
    pages = f"{facts.page_count}쪽"
    if not facts.complete:
        pages += f" (앞 {facts.pages_inspected}쪽만 봄)"
    lines = [
        f"{name_of(facts)} — {facts.version or 'PDF'} · {pages} · {_size(facts.size_bytes)}",
        f"글자 {facts.chars:,}자 · 이미지 {sum(len(page.images) for page in facts.pages)}개"
        f" · 도형 {sum(len(page.shapes) for page in facts.pages)}개"
        f" · 주석 {sum(len(page.annots) for page in facts.pages)}개"
        f" · 폼 칸 {sum(page.widgets for page in facts.pages)}개",
    ]
    meta = [(key, value) for key, value in facts.metadata.items()
            if value and key in ("title", "author", "creator", "producer", "subject")]
    if meta:
        lines.append("메타데이터: " + " · ".join(f"{key}={value[:40]}" for key, value in meta))
    if facts.attachments:
        lines.append(f"첨부 {len(facts.attachments)}개: " + ", ".join(facts.attachments[:6]))
    if facts.hidden:
        flat = [item for item in facts.hidden if item.flat]
        if flat:
            lines.append(f"덮인 글자 {len(flat)}곳 — 눈에 안 보이는데 파일에는 남아 있음"
                         f" (후보 {len(facts.hidden)}곳 중)")
        else:
            lines.append(f"덮인 글자 후보 {len(facts.hidden)}곳 — 모두 렌더에서 대비가 보여 "
                         f"'가려지지 않음'으로 뺐습니다")
    if facts.secrets:
        lines.append("번호 모양: " + " · ".join(
            f"{SECRET_LABEL.get(hit.kind, hit.kind)} {hit.count}건" for hit in facts.secrets))
    for warning in facts.warnings:
        lines.append(f"⚠️ {warning}")
    return "\n".join(lines)


def _finding_line(finding: Finding) -> list[str]:
    lines = [f"  [{finding.where}] {finding.rule_id} — {finding.message}"]
    if finding.detail:
        lines.append(f"      {finding.detail}")
    if finding.fix:
        lines.append(f"      → {finding.fix}")
    return lines


def report_text(report: Report, facts: DocFacts, *, severity: str = "info",
                include_limits: bool = True) -> str:
    wanted = {"block": (0,), "warn": (0, 1), "info": (0, 1, 2)}.get(severity.lower(), (0, 1, 2))
    order = {SEVERITY_LABEL[key]: index for index, key in enumerate(("block", "warn", "info"))}
    lines = [
        f"점수 {report.score}/100 · 판정 {report.verdict} · 규칙 {report.rules_checked}종 확인",
        f"막음 {len(report.by_severity('block'))} · 주의 {len(report.by_severity('warn'))}"
        f" · 참고 {len(report.by_severity('info'))}",
    ]
    shown = [finding for finding in report.findings
             if order[SEVERITY_LABEL[finding.severity]] in wanted]
    if not shown:
        lines.append("")
        lines.append("걸린 항목이 없습니다 — 다만 '없다'는 이 규칙들 안에서 없다는 뜻입니다.")
    current = None
    for finding in shown:
        label = SEVERITY_LABEL[finding.severity]
        if label != current:
            current = label
            lines.append("")
            lines.append(f"[{label}]")
        lines.extend(_finding_line(finding))
    if facts.hidden:
        flat = [item for item in facts.hidden if item.flat]
        if flat:
            lines.append("")
            lines.append(f"렌더로 확인한 것: 덮인 글자 {len(flat)}곳은 화면에서 평평합니다(안 보임). "
                         f"나머지 {len(facts.hidden) - len(flat)}곳은 대비가 보여 '가려지지 않음'으로 뺐습니다.")
    if include_limits:
        lines.append("")
        lines.append(LIMITS)
    return "\n".join(lines)


def hidden_text(facts: DocFacts) -> str:
    if not facts.hidden:
        return ("덮인 글자를 찾지 못했습니다 — 다만 이 판정은 도형·주석·이미지·흰 글자만 봅니다.\n"
                "스캔 이미지 안의 글자는 읽지 않습니다.")
    lines = [f"덮인 글자 후보 {len(facts.hidden)}곳 · 그중 화면에서 평평한 것 "
             f"{sum(1 for item in facts.hidden if item.flat)}곳"]
    current = None
    for item in facts.hidden:
        if item.page != current:
            current = item.page
            lines.append(f"[{item.page}쪽]")
        state = "화면에서 안 보임" if item.flat else "화면에서 보임(문제 아님)"
        lines.append(
            f"  · {HIDDEN_LABEL.get(item.kind, item.kind)} · 글자 {item.chars}자 · {state}"
            f" · ({item.rect[0]:.0f},{item.rect[1]:.0f})–({item.rect[2]:.0f},{item.rect[3]:.0f})pt"
            f" · 렌더 std {item.std:.1f} · '{item.sample}'")
    lines.append("")
    lines.append("가린 것과 지운 것은 다릅니다 — 이 글자는 복사·검색에 그대로 나옵니다. "
                 "redact_plan → apply_redact 로 지우세요.")
    return "\n".join(lines)


def secrets_text(facts: DocFacts) -> str:
    if not facts.secrets:
        return "주민등록번호·카드·여권·전화·이메일·계좌번호 모양을 찾지 못했습니다."
    lines = ["값은 보고서에 그대로 옮기지 않습니다 — 모양과 자리만 적습니다."]
    for hit in facts.secrets:
        lines.append(f"  · {SECRET_LABEL.get(hit.kind, hit.kind)} {hit.count}건 · {hit.page}쪽"
                     f" · '{hit.sample}' · 자리 {len(hit.rects)}곳")
    return "\n".join(lines)


def compare_text(before: DocFacts, before_report: Report, after: DocFacts,
                 after_report: Report, *, lost_chars: int = 0) -> str:
    lines = [
        f"전 → 후 ({name_of(before)} → {name_of(after)})",
        f"점수 {before_report.score} → {after_report.score}"
        f" · 판정 {before_report.verdict} → {after_report.verdict}",
        f"막음 {len(before_report.by_severity('block'))} → {len(after_report.by_severity('block'))}"
        f" · 주의 {len(before_report.by_severity('warn'))} → {len(after_report.by_severity('warn'))}",
        f"글자 {before.chars:,} → {after.chars:,}자"
        + (f" (지운 자리 밖에서 {lost_chars}자 사라짐)" if lost_chars else ""),
        f"쪽 {before.page_count} → {after.page_count}"
        f" · 크기 {_size(before.size_bytes)} → {_size(after.size_bytes)}",
        f"덮인 글자 후보 {len(before.hidden)} → {len(after.hidden)}곳",
        f"번호 모양 {sum(hit.count for hit in before.secrets)} → {sum(hit.count for hit in after.secrets)}건",
    ]
    left = [finding for finding in after_report.findings if finding.severity == "block"]
    if left:
        lines.append("")
        lines.append("아직 남은 막음 항목:")
        for finding in left:
            lines.append(f"  · [{finding.where}] {finding.rule_id} — {finding.message}")
    else:
        lines.append("")
        lines.append("남은 막음 항목 0 — 다만 이 판정은 이 규칙들 안에서 0입니다.")
    return "\n".join(lines)
