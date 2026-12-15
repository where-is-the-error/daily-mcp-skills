"""한 문서를 열어 열 개 영역을 한 번에 잰다 — `Audit`.

`audit(path)` 는 파일 하나(또는 폴더 안의 여러 파일)를 열어 규칙 전체를 돌린다.
읽기 전용이다. 원본 파일은 열기만 하고 쓰지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import access, comments, hidden, links, media, metadata, ooxml, pii
from . import revisions, rules, structure
from .model import DocInfo, Finding, counts, score, verdict
from .package import Package, PackageError, load

LIMITS = (
    "읽지 못한 것은 통과로 바꾸지 않는다 · PDF 로 바꾼 뒤의 모양은 보지 않는다 · "
    "문서를 여는 프로그램의 화면(변경 내용 표시)은 흉내 내지 않는다 · "
    "이미지 안의 글자(OCR)와 얼굴은 보지 않는다 · 매크로·OLE 안쪽은 열지 않는다 · "
    "원본을 고치지 않는다(고친 사본은 새 파일로만)"
)


@dataclass
class Audit:
    path: Path
    package: Package | None
    findings: list[Finding] = field(default_factory=list)
    info: DocInfo | None = None
    stats: dict = field(default_factory=dict)
    open_error: str = ""

    @property
    def name(self) -> str:
        return self.path.name

    def counts(self) -> dict[str, int]:
        return counts(self.findings)

    @property
    def score(self) -> int:
        return score(self.findings)

    @property
    def verdict(self) -> str:
        return verdict(self.findings)

    def of_area(self, area: str) -> list[Finding]:
        return rules.by_area(self.findings, area)

    def to_dict(self) -> dict:
        return {
            "path": str(self.path),
            "name": self.name,
            "score": self.score,
            "verdict": self.verdict,
            "counts": self.counts(),
            "areas": rules.area_counts(self.findings),
            "open_error": self.open_error,
            "info": {
                "main_part": self.info.main_part if self.info else "",
                "parts": self.info.parts if self.info else 0,
                "size": self.info.size if self.info else 0,
                "title": self.info.title if self.info else "",
                "creator": self.info.creator if self.info else "",
                "app": self.info.app if self.info else "",
            },
            "stats": self.stats,
            "findings": [
                {"rule": f.rule, "severity": f.severity, "subject": f.subject,
                 "message": f.message, "evidence": f.evidence, "where": f.where}
                for f in self.findings
            ],
            "limits": LIMITS,
        }


def _docx_paths(target: Path) -> list[Path]:
    if target.is_file():
        return [target]
    if target.is_dir():
        return sorted(path for path in target.rglob("*")
                      if path.is_file() and path.suffix.lower() in (".docx", ".docm", ".dotx"))
    return [target]


def audit_file(path: str | Path) -> Audit:
    target = Path(path)
    try:
        package = load(target)
    except PackageError as exc:
        audit = Audit(path=target, package=None, open_error=str(exc))
        audit.findings = [rules.finding("pkg-open-failed", target.name, str(exc))]
        return audit

    audit = Audit(path=target, package=package)
    stats: dict = {}

    meta_findings, meta = metadata.report(package)
    structure_scan = structure.scan(package)
    structure_scan.doc_security = _doc_security(meta)
    structure_findings, structure_scan = structure.report(package, structure_scan)
    revision_findings, revision = revisions.report(package)
    comment_findings, comment_scan = comments.report(package)
    hidden_findings, hidden_scan = hidden.report(package)
    link_findings, link_scan = links.report(package)
    media_findings, media_scan = media.report(package)
    access_findings, access_scan = access.report(package)
    pii_findings, pii_counts = pii.report(package)

    collected: list[Finding] = []
    for group in (structure_findings, meta_findings, revision_findings, comment_findings,
                  hidden_findings, link_findings, media_findings, access_findings, pii_findings):
        collected.extend(group)
    audit.findings = rules.sorted_findings(collected)

    audit.info = DocInfo(
        path=str(target),
        main_part=package.main_part,
        parts=structure_scan.parts,
        size=structure_scan.size,
        title=meta.core.get("title", ""),
        creator=meta.core.get("creator", ""),
        app=meta.app.get("Application", ""),
        extra={"revision": meta.core.get("revision", "")},
    )
    stats.update({
        "structure": structure_scan.as_dict(),
        "metadata": meta.as_dict(),
        "revisions": revision.as_dict(),
        "comments": {
            "count": len(comment_scan.comments),
            "authors": sorted({item.author for item in comment_scan.comments if item.author}),
            "orphans": len(comment_scan.orphans),
            "unresolved": len(comment_scan.unresolved),
            "has_extended": comment_scan.has_extended,
        },
        "hidden": hidden_scan.as_dict(),
        "external": link_scan.as_dict(),
        "media": media_scan.as_dict(),
        "access": access_scan.as_dict(),
        "pii": pii_counts,
        "text": {"paragraphs": access_scan.paragraphs,
                 "characters": len(ooxml.visible_text(package))},
    })
    audit.stats = stats
    return audit


def _doc_security(meta: metadata.Metadata) -> int:
    try:
        return int(meta.app.get("DocSecurity", "0"))
    except ValueError:
        return 0


def audit(target: str | Path) -> list[Audit]:
    """파일 하나 또는 폴더 안의 모든 docx. 폴더면 이름 순."""
    paths = _docx_paths(Path(target))
    return [audit_file(path) for path in paths]


def summary(audits: list[Audit]) -> dict:
    """여러 문서를 한 번에 — 가장 나쁜 판정과 합계."""
    total = {"block": 0, "warn": 0, "info": 0}
    stats = {
        "documents": len(audits),
        "with_revisions": 0,
        "with_comments": 0,
        "with_hidden": 0,
        "with_company": 0,
        "with_orphan_media": 0,
        "with_local_paths": 0,
        "with_macros": 0,
        "unreadable": 0,
    }
    verdicts: dict[str, int] = {}
    for item in audits:
        for key, value in item.counts().items():
            total[key] = total.get(key, 0) + value
        verdicts[item.verdict] = verdicts.get(item.verdict, 0) + 1
        data = item.stats or {}
        if data.get("revisions", {}).get("total"):
            stats["with_revisions"] += 1
        if data.get("comments", {}).get("count"):
            stats["with_comments"] += 1
        if data.get("hidden", {}).get("total"):
            stats["with_hidden"] += 1
        if data.get("metadata", {}).get("app", {}).get("Company"):
            stats["with_company"] += 1
        if data.get("media", {}).get("orphans"):
            stats["with_orphan_media"] += 1
        if data.get("external", {}).get("local_paths"):
            stats["with_local_paths"] += 1
        if data.get("structure", {}).get("vba"):
            stats["with_macros"] += 1
        if item.open_error:
            stats["unreadable"] += 1
    worst = "통과"
    for value in ("보류", "주의"):
        if verdicts.get(value):
            worst = value
            break
    return {"documents": len(audits), "worst": worst, "verdicts": verdicts,
            "counts": total, "stats": stats}
