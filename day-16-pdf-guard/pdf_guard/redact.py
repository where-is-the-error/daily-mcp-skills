"""가린 것을 지운다 — 원본은 건드리지 않고 새 파일에 쓴다.

지우는 방법은 두 가지를 함께 쓴다.
1) PyMuPDF 의 redact 주석: 그 사각형 안의 글자와 이미지를 파일에서 뺀다.
2) 검증: 다시 열어 그 자리에 글자가 0자인지, 다른 글자가 사라지지 않았는지 센다.

'가리는 것'과 '지우는 것'은 다르다. 이 파일은 지운다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from .inspect import inspect
from .model import (DocFacts, Rect, center_in, mask, rect_area, rect_contains_rect,
                    rect_intersection, union)
from .rules import (BLOCK, WARN, Finding, Options, RULES, SEVERITY_LABEL)

SECRET_KINDS = ("rrn", "card", "passport")
CONTACT_KINDS = ("phone", "email", "account")
KIND_LABEL = {"rrn": "주민등록번호", "card": "카드번호", "passport": "여권번호",
              "phone": "전화번호", "email": "이메일", "account": "계좌번호"}


@dataclass(frozen=True)
class RedactItem:
    page: int
    rect: Rect
    rule_id: str
    reason: str

    @property
    def label(self) -> str:
        return SEVERITY_LABEL[RULES[self.rule_id].severity]


@dataclass
class RedactPlan:
    items: list[RedactItem]
    strip_metadata: bool = True
    drop_attachments: bool = True

    @property
    def pages(self) -> int:
        return len({item.page for item in self.items})


@dataclass
class RedactResult:
    output: str
    items: int
    pages: int
    strip_metadata: bool
    before: DocFacts
    after: DocFacts
    findings: list[Finding] = field(default_factory=list)
    removed_chars: int = 0
    lost_chars: int = 0
    attachments_removed: int = 0
    size_before: int = 0
    size_after: int = 0

    @property
    def clean(self) -> bool:
        return not any(finding.severity == BLOCK for finding in self.findings)


def _merge(rects: list[Rect], gap: float = 1.5) -> list[Rect]:
    """겹치거나 붙어 있는 사각형을 하나로 — 주석 수를 줄인다."""
    pending = list(rects)
    merged: list[Rect] = []
    while pending:
        current = pending.pop()
        changed = True
        while changed:
            changed = False
            for index, other in enumerate(pending):
                if (current[0] - gap <= other[2] and other[0] - gap <= current[2]
                        and current[1] - gap <= other[3] and other[1] - gap <= current[3]):
                    current = union([current, other])
                    pending.pop(index)
                    changed = True
                    break
        merged.append(current)
    return sorted(merged)


def plan(facts: DocFacts, *, include_secrets: bool = True, include_contact: bool = False,
         strip_metadata: bool = True, drop_attachments: bool = True,
         include_tiny: bool = True, options: Options | None = None) -> RedactPlan:
    options = options or Options()
    per_page: dict[int, list[RedactItem]] = {}
    if include_tiny:
        for page in facts.pages:
            tiny = [char for char in page.chars
                    if char.ch.strip() and char.size < options.tiny_pt]
            if len(tiny) < 3:
                continue
            for line in page.lines:
                marks = [char for char in line if char.ch.strip() and char.size < options.tiny_pt]
                if not marks:
                    continue
                per_page.setdefault(page.number, []).append(
                    RedactItem(page.number, union([char.bbox for char in marks]), "tiny-text",
                               f"2pt 미만 글자 {len(marks)}자 — 복사하면 읽힘"))
    for item in facts.hidden:
        if not item.flat:
            continue  # 렌더에서 글자가 보이는 것은 지우지 않는다 — 그림·표의 글자다
        if item.kind == "white":
            rule_id = "white-text"
        elif item.kind == "image":
            rule_id = "hidden-image-text"
        elif item.kind == "annot":
            rule_id = "hidden-annot-text"
        else:
            rule_id = "hidden-box-text"
        per_page.setdefault(item.page, []).append(
            RedactItem(item.page, item.rect, rule_id, f"덮인 글자 {item.chars}자"))
    for hit in facts.secrets:
        if hit.kind in SECRET_KINDS and include_secrets:
            rule_id = "secret-pattern"
        elif hit.kind in CONTACT_KINDS and include_contact:
            rule_id = "contact-info"
        else:
            continue
        for rect in hit.rects:
            per_page.setdefault(hit.page, []).append(
                RedactItem(hit.page, rect, rule_id,
                           f"{KIND_LABEL.get(hit.kind, hit.kind)} {hit.sample}"))

    items: list[RedactItem] = []
    for page, entries in per_page.items():
        boxes = _merge([entry.rect for entry in entries])
        for box in boxes:
            best = None
            best_area = 0.0
            for entry in entries:
                overlap = rect_intersection(box, entry.rect)
                area = rect_area(overlap) if overlap else 0.0
                if area > best_area:
                    best, best_area = entry, area
            if best is None:
                continue
            items.append(RedactItem(page, box, best.rule_id, best.reason))
    items.sort(key=lambda item: (item.page, item.rect[1], item.rect[0]))
    return RedactPlan(items, strip_metadata, drop_attachments)


def apply_plan(source: str | Path, plan_: RedactPlan, out_path: str | Path, *,
               dpi: int = 150) -> RedactResult:
    src = Path(source)
    out = Path(out_path)
    if out.resolve() == src.resolve():
        raise ValueError("원본과 같은 경로에는 쓰지 않습니다 — 다른 이름을 주세요")

    before = inspect(src, dpi=dpi)
    doc = pymupdf.open(str(src))
    if doc.needs_pass:
        doc.close()
        raise RuntimeError("비밀번호가 걸린 PDF 는 고칠 수 없습니다")
    try:
        by_page: dict[int, list[RedactItem]] = {}
        for item in plan_.items:
            by_page.setdefault(item.page, []).append(item)
        for number, entries in by_page.items():
            if not 1 <= number <= doc.page_count:
                continue
            page = doc[number - 1]
            for entry in entries:
                page.add_redact_annot(pymupdf.Rect(*entry.rect), fill=(0, 0, 0))
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_REMOVE,
                                  graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                                  text=pymupdf.PDF_REDACT_TEXT_REMOVE)
        if plan_.strip_metadata:
            doc.set_metadata({})
            try:
                doc.del_xml_metadata()
            except Exception:
                pass
        removed_attachments = 0
        if plan_.drop_attachments:
            for name in list(doc.embfile_names() or []):
                try:
                    doc.embfile_del(name)
                    removed_attachments += 1
                except Exception:
                    continue
        out.parent.mkdir(parents=True, exist_ok=True)
        doc.save(str(out), garbage=4, deflate=True, clean=True)
    finally:
        doc.close()

    after = inspect(out, dpi=dpi)
    removed = before.chars - after.chars
    lost = 0
    for page_before in before.pages:
        rects = [item.rect for item in plan_.items if item.page == page_before.number]
        page_after = after.page(page_before.number)
        kept_before = sum(1 for char in page_before.chars if char.ch.strip()
                          and not any(center_in(rect, char) for rect in rects))
        kept_after = sum(1 for char in (page_after.chars if page_after else []) if char.ch.strip())
        lost += max(0, kept_before - kept_after)
    after.stats["lost_chars"] = lost
    after.stats["pages_before"] = before.page_count
    after.stats["size_before"] = before.size_bytes
    findings = _verify(before, after, plan_)
    return RedactResult(str(out), len(plan_.items), plan_.pages, plan_.strip_metadata,
                        before, after, findings, removed, lost, removed_attachments,
                        before.size_bytes, after.size_bytes)


def _verify(before: DocFacts, after: DocFacts, plan_: RedactPlan) -> list[Finding]:
    findings: list[Finding] = []
    remaining = 0
    for item in plan_.items:
        page = after.page(item.page)
        if page is None:
            continue
        left = [char for char in page.chars if char.ch.strip()
                and center_in(item.rect, char)]
        remaining += len(left)
    if remaining:
        findings.append(Finding("secret-after-redact", BLOCK, plan_.items[0].page if plan_.items else 0,
                                f"지운 자리에 글자 {remaining}자가 남았습니다",
                                "렌더가 아니라 파일에서 남은 글자입니다",
                                "다른 자리(주석·첨부·메타데이터)에 있는지 확인하세요"))
    secrets_left = [hit for hit in after.secrets if hit.kind in SECRET_KINDS]
    if secrets_left:
        hit = secrets_left[0]
        findings.append(Finding("secret-after-redact", BLOCK, hit.page,
                                f"{hit.kind} 모양 {sum(item.count for item in secrets_left)}건이 남음",
                                f"'{hit.sample}'", "한 번 더 지우거나 원본을 확인하세요"))
    lost = int(after.stats.get("lost_chars", 0) or 0)
    if lost:
        findings.append(Finding("text-lost", WARN, 0,
                                f"지운 자리 밖에서 {lost}자가 사라졌습니다",
                                "사각형이 글자 일부를 더 포함했을 수 있습니다",
                                "compare 로 원본과 대조하세요"))
    if not plan_.strip_metadata and after.metadata.get("author", "").strip():
        findings.append(Finding("metadata-after-redact", WARN, 0,
                                f"작성자 '{after.metadata['author']}' 가 남음", "",
                                "strip_metadata 를 켜세요"))
    if after.page_count != before.page_count:
        findings.append(Finding("page-count-changed", WARN, 0,
                                f"{before.page_count}쪽 → {after.page_count}쪽"))
    if after.size_bytes > before.size_bytes * 1.02:
        findings.append(Finding("size-changed", WARN, 0,
                                f"{before.size_bytes / 1048576:.1f}MB → {after.size_bytes / 1048576:.1f}MB"))
    return findings


def verify_only(before: DocFacts, after: DocFacts, plan_: RedactPlan) -> list[Finding]:
    return _verify(before, after, plan_)


def plan_text(plan_: RedactPlan, before: DocFacts) -> str:
    lines = [f"지울 자리 {len(plan_.items)}곳 · {plan_.pages}쪽"
             + (" · 메타데이터도 비움" if plan_.strip_metadata else " · 메타데이터는 그대로")
             + (" · 첨부도 버림" if plan_.drop_attachments else " · 첨부는 그대로")]
    if not plan_.items:
        lines.append("지울 자리가 없습니다 — 덮인 글자도, 번호도 찾지 못했습니다.")
        return "\n".join(lines)
    current = None
    for item in plan_.items:
        if item.page != current:
            current = item.page
            lines.append(f"[{item.page}쪽]")
        lines.append(f"  · ({item.rect[0]:.0f},{item.rect[1]:.0f})–({item.rect[2]:.0f},{item.rect[3]:.0f}) "
                     f"— {RULES[item.rule_id].title} · {item.reason}")
    return "\n".join(lines)
