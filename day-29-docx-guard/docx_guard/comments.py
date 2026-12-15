"""메모 — 본문 밖에 붙은 말.

메모는 `word/comments.xml` 에 따로 산다. 본문에서 메모가 가리키는 곳
(`w:commentRangeStart` · `w:commentReference`)이 사라지면 메모만 남는다(고아).
해결 표시는 `word/commentsExtended.xml` 의 `w15:done` 에 있다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from xml.etree import ElementTree as ET

from . import pii, rules
from .model import Finding
from .ooxml import attr, paragraphs, paragraph_text, walk
from .package import Package

COMMENTS = "word/comments.xml"
EXTENDED = "word/commentsExtended.xml"


def local_attrs(el: ET.Element) -> dict[str, str]:
    return {key.rsplit("}", 1)[-1]: value for key, value in el.attrib.items()}


@dataclass
class Comment:
    id: str
    author: str
    initials: str
    date: str
    text: str
    done: bool | None = None
    para_id: str = ""

    @property
    def length(self) -> int:
        return len(self.text)

    @property
    def touches_pii(self) -> bool:
        return bool(pii.hits(self.text))


@dataclass
class CommentScan:
    comments: list[Comment] = field(default_factory=list)
    referenced_ids: set[str] = field(default_factory=set)
    has_extended: bool = False

    @property
    def orphans(self) -> list[Comment]:
        return [item for item in self.comments if item.id not in self.referenced_ids]

    @property
    def unresolved(self) -> list[Comment]:
        return [item for item in self.comments if item.done is False]


def _done_map(package: Package) -> dict[str, bool]:
    if not package.has(EXTENDED):
        return {}
    try:
        root = package.xml(EXTENDED)
    except Exception:
        return {}
    out: dict[str, bool] = {}
    for node in walk(root):
        if node.tag.rsplit("}", 1)[-1] != "commentEx":
            continue
        values = local_attrs(node)
        para_id = values.get("paraId", "")
        if not para_id:
            continue
        done = values.get("done", "0").lower()
        out[para_id] = done in ("1", "true")
    return out


def _referenced(package: Package) -> set[str]:
    ids: set[str] = set()
    parts = [package.main_part] + [name for name in package.names()
                                   if name.startswith(("word/header", "word/footer"))
                                   and name.endswith(".xml")]
    for part in parts:
        if not package.has(part):
            continue
        try:
            root = package.xml(part)
        except Exception:
            continue
        for node in walk(root):
            name = node.tag.rsplit("}", 1)[-1]
            if name in ("commentReference", "commentRangeStart", "commentRangeEnd"):
                value = local_attrs(node).get("id", "")
                if value:
                    ids.add(value)
    return ids


def scan(package: Package) -> CommentScan:
    result = CommentScan(has_extended=package.has(EXTENDED))
    result.referenced_ids = _referenced(package)
    if not package.has(COMMENTS):
        return result
    try:
        root = package.xml(COMMENTS)
    except Exception:
        return result
    done = _done_map(package)
    for node in walk(root):
        if node.tag.rsplit("}", 1)[-1] != "comment":
            continue
        values = local_attrs(node)
        text = " ".join(
            paragraph_text(paragraph).strip()
            for paragraph in paragraphs(node)
            if paragraph_text(paragraph).strip()
        )
        para_id = ""
        for child in walk(node):
            child_values = local_attrs(child)
            if child_values.get("paraId"):
                para_id = child_values["paraId"]
        result.comments.append(Comment(
            id=values.get("id", ""),
            author=values.get("author", ""),
            initials=values.get("initials", ""),
            date=values.get("date", ""),
            text=text,
            done=done.get(para_id) if para_id in done else None,
            para_id=para_id,
        ))
    return result


def report(package: Package, scan_result: CommentScan | None = None
           ) -> tuple[list[Finding], CommentScan]:
    scan_result = scan_result or scan(package)
    found: list[Finding] = []
    subject = package.path.name
    comments = scan_result.comments

    if comments:
        found.append(rules.finding(
            "cmt-present", subject,
            f"메모 {len(comments)}개",
            " / ".join(" ".join(item.text.split())[:32] for item in comments[:2]),
        ))
    authors = sorted({item.author for item in comments if item.author})
    if authors:
        found.append(rules.finding(
            "cmt-author", subject, f"메모 작성자 {len(authors)}명",
            ", ".join(authors[:3]) + (f" 외 {len(authors) - 3}명" if len(authors) > 3 else ""),
        ))
    if scan_result.unresolved:
        found.append(rules.finding(
            "cmt-unresolved", subject, f"해결되지 않은 메모 {len(scan_result.unresolved)}개",
            " ".join(scan_result.unresolved[0].text.split())[:40],
        ))
    if scan_result.orphans:
        found.append(rules.finding(
            "cmt-orphan", subject, f"본문에서 참조가 끊긴 메모 {len(scan_result.orphans)}개",
            " ".join(scan_result.orphans[0].text.split())[:40],
        ))
    initials = sorted({item.initials for item in comments if item.initials})
    if initials:
        found.append(rules.finding("cmt-initials", subject,
                                   f"이니셜 {len(initials)}개", ", ".join(initials[:4])))
    if comments and not scan_result.has_extended:
        found.append(rules.finding("cmt-no-extended", subject,
                                   "commentsExtended 가 없다 — 해결 상태를 저장할 곳이 없음"))
    sensitive = [item for item in comments if item.touches_pii]
    if sensitive:
        kinds = sorted({kind for item in sensitive for kind in pii.counts(item.text)})
        found.append(rules.finding(
            "cmt-sensitive", subject, f"개인정보가 든 메모 {len(sensitive)}개",
            ", ".join(pii.KIND_TITLE[kind] for kind in kinds),
        ))
    long_comments = [item for item in comments if item.length >= 500]
    if long_comments:
        found.append(rules.finding("cmt-long", subject, f"500자 이상 메모 {len(long_comments)}개",
                                   f"가장 긴 메모 {max(item.length for item in long_comments)}자"))
    missing_date = [item for item in comments if not item.date]
    if missing_date:
        found.append(rules.finding("cmt-date-missing", subject,
                                   f"작성 시각이 없는 메모 {len(missing_date)}개"))
    return found, scan_result


def dates(scan_result: CommentScan) -> list[datetime]:
    out: list[datetime] = []
    for item in scan_result.comments:
        if not item.date:
            continue
        try:
            out.append(datetime.fromisoformat(item.date.replace("Z", "+00:00")))
        except ValueError:
            continue
    return out


__all__ = ["Comment", "CommentScan", "scan", "report", "dates", "local_attrs", "attr"]
