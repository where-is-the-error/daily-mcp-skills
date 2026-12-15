"""변경 내용 추적 — 누가, 언제, 무엇을 넣고 지웠는가.

Word 의 기록은 세 가지로 남는다.

* `w:ins` / `w:del` — 글자·문단을 넣고 지운 기록 (`w:delText` 에 지운 글자가 남는다)
* `*PrChange` — 서식이 바뀐 기록 (이전 값까지 남는다)
* `w:moveFrom` / `w:moveTo` — 옮긴 기록

화면에서 표시를 끄는 것은 기록을 지우는 것이 아니다. `w:revisionView` 는 표시만 끈다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from xml.etree import ElementTree as ET

from . import rules
from .model import Finding
from .ooxml import FALLBACK, attr, walk, w
from .package import Package

REVISION_TAGS = {"ins", "del", "moveFrom", "moveTo"}
FORMAT_TAGS = {"rPrChange", "pPrChange", "tblPrChange", "trPrChange", "tcPrChange",
               "sectPrChange", "numberingChange", "cellIns", "cellDel", "pPrChange"}
SETTINGS = "word/settings.xml"


def _date(text: str) -> datetime | None:
    if not text:
        return None
    try:
        cleaned = text.replace("Z", "+00:00")
        stamp = datetime.fromisoformat(cleaned)
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


@dataclass
class Revisions:
    inserted: int = 0
    deleted: int = 0
    format_changes: int = 0
    moves: int = 0
    in_table: int = 0
    authors: dict[str, int] = field(default_factory=dict)
    deleted_text: list[str] = field(default_factory=list)
    inserted_text: list[str] = field(default_factory=list)
    dates: list[datetime] = field(default_factory=list)
    per_part: dict[str, int] = field(default_factory=dict)
    comment_markup: int = 0

    @property
    def total(self) -> int:
        return self.inserted + self.deleted + self.format_changes + self.moves

    def as_dict(self) -> dict:
        return {
            "inserted": self.inserted,
            "deleted": self.deleted,
            "format_changes": self.format_changes,
            "moves": self.moves,
            "in_table": self.in_table,
            "total": self.total,
            "authors": dict(self.authors),
            "deleted_text": list(self.deleted_text),
            "inserted_text": list(self.inserted_text),
            "first": min(self.dates).isoformat() if self.dates else None,
            "last": max(self.dates).isoformat() if self.dates else None,
        }


def _text_of(node: ET.Element, tag: str) -> str:
    out: list[str] = []
    for child in walk(node):
        if child.tag == w(tag):
            out.append(child.text or "")
    return "".join(out).strip()


def _count_table_revisions(body: ET.Element) -> int:
    count = 0
    for table in walk(body):
        if table.tag != w("tbl"):
            continue
        for node in walk(table):
            name = node.tag.rsplit("}", 1)[-1]
            if name in ("ins", "del", "moveFrom", "moveTo") or name in FORMAT_TAGS:
                count += 1
    return count


def scan(package: Package) -> Revisions:
    scan_result = Revisions()
    parts = [package.main_part] + [
        name for name in package.names()
        if name.startswith(("word/header", "word/footer", "word/footnotes", "word/endnotes"))
        and name.endswith(".xml")
    ]
    for part in parts:
        if not package.has(part):
            continue
        try:
            root = package.xml(part)
        except Exception:
            continue
        local = 0
        for node in walk(root):
            name = node.tag.rsplit("}", 1)[-1]
            if name in REVISION_TAGS:
                local += 1
                author = attr(node, "author").strip()
                if author:
                    scan_result.authors[author] = scan_result.authors.get(author, 0) + 1
                stamp = _date(attr(node, "date"))
                if stamp:
                    scan_result.dates.append(stamp)
                if name == "ins":
                    scan_result.inserted += 1
                    text = _text_of(node, "t")
                    if text:
                        scan_result.inserted_text.append(text)
                elif name == "del":
                    scan_result.deleted += 1
                    text = _text_of(node, "delText") or _text_of(node, "t")
                    if text:
                        scan_result.deleted_text.append(text)
                else:
                    scan_result.moves += 1
            elif name in FORMAT_TAGS:
                local += 1
                scan_result.format_changes += 1
        if local:
            scan_result.per_part[part] = local
        if part == package.main_part:
            scan_result.in_table = _count_table_revisions(root)

    comments_part = "word/comments.xml"
    if package.has(comments_part):
        try:
            root = package.xml(comments_part)
            scan_result.comment_markup = sum(
                1 for node in walk(root) if node.tag.rsplit("}", 1)[-1] in REVISION_TAGS
            )
        except Exception:
            scan_result.comment_markup = 0
    return scan_result


def settings_state(package: Package) -> dict[str, bool]:
    """settings.xml 의 추적 관련 스위치."""
    out = {"track_changes": False, "markup_hidden": False, "present": package.has(SETTINGS)}
    if not package.has(SETTINGS):
        return out
    try:
        root = package.xml(SETTINGS)
    except Exception:
        return out
    for node in walk(root):
        name = node.tag.rsplit("}", 1)[-1] if node.tag.startswith("{") else node.tag
        if name == "trackChanges":
            value = attr(node, "val").lower()
            out["track_changes"] = value not in ("0", "false", "off")
        elif name == "revisionView":
            value = attr(node, "markup").lower()
            out["markup_hidden"] = value in ("0", "false", "off")
    return out


def _sample(items: list[str], limit: int = 2, width: int = 42) -> str:
    out: list[str] = []
    for item in items[:limit]:
        text = " ".join(item.split())
        out.append(text[:width] + ("…" if len(text) > width else ""))
    return " / ".join(out)


def report(package: Package, revision: Revisions | None = None) -> tuple[list[Finding], Revisions]:
    revision = revision or scan(package)
    found: list[Finding] = []
    settings = settings_state(package)
    subject = package.path.name

    if revision.total:
        found.append(rules.finding(
            "rev-present", subject,
            f"변경 기록 {revision.total}건 (추가 {revision.inserted} · 삭제 {revision.deleted} · "
            f"서식 {revision.format_changes} · 이동 {revision.moves})",
            f"파트 {len(revision.per_part)}곳",
        ))
    if revision.deleted_text:
        found.append(rules.finding(
            "rev-deleted-text", subject,
            f"지운 글자 {len(revision.deleted_text)}덩이",
            _sample(revision.deleted_text),
        ))
    if revision.inserted:
        found.append(rules.finding(
            "rev-inserted-text", subject,
            f"아직 확정되지 않은 추가 {revision.inserted}건",
            _sample(revision.inserted_text),
        ))
    if revision.authors:
        names = list(revision.authors)
        shown = ", ".join(names[:3]) + (f" 외 {len(names) - 3}명" if len(names) > 3 else "")
        found.append(rules.finding("rev-author", subject,
                                   f"변경자 {len(names)}명", shown))
    if revision.format_changes:
        found.append(rules.finding("rev-format-change", subject,
                                   f"서식 변경 기록 {revision.format_changes}건"))
    if revision.moves:
        found.append(rules.finding("rev-move", subject, f"이동 기록 {revision.moves}건"))
    if revision.total >= 100:
        found.append(rules.finding("rev-count-high", subject,
                                   f"변경 기록 {revision.total}건"))
    if settings["track_changes"]:
        found.append(rules.finding("rev-settings-on", subject,
                                   "settings.xml 의 w:trackChanges 가 켜져 있다",
                                   "이 파일을 여는 사람의 편집이 모두 기록된다"))
    if settings["markup_hidden"]:
        found.append(rules.finding("rev-view-markup-off", subject,
                                   "w:revisionView markup=false — 표시만 꺼져 있다",
                                   "기록을 확정한 것이 아니라 화면에서 감춘 것"))
    if revision.comment_markup:
        found.append(rules.finding("rev-in-comment", subject,
                                   f"메모 안에 변경 기록 {revision.comment_markup}건"))
    if revision.in_table:
        found.append(rules.finding("rev-in-table", subject, f"표 안의 기록 {revision.in_table}건"))
    now = datetime.now(timezone.utc)
    future = [stamp for stamp in revision.dates if stamp > now]
    if future:
        found.append(rules.finding("rev-date-future", subject,
                                   f"변경 시각 {len(future)}건이 미래",
                                   max(future).isoformat()))
    return found, revision
