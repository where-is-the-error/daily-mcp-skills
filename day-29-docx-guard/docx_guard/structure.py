"""패키지 검사 — OOXML 그릇 자체가 성한가.

읽지 못한 문서를 '깨끗하다'고 말하지 않기 위한 층이다. ZIP 의 중복 항목, 암호,
`[Content_Types].xml` 과 실제 파트의 어긋남, 관계가 가리키는 곳의 부재를 본다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import rules
from .model import Finding
from .package import CT_MAIN, CT_MACRO, Package, PackageError

EXECUTABLE = (".exe", ".js", ".jse", ".vbs", ".bat", ".cmd", ".ps1", ".scr", ".jar",
              ".msi", ".lnk", ".hta", ".wsf")


@dataclass
class StructureScan:
    parts: int = 0
    size: int = 0
    duplicates: list[str] = field(default_factory=list)
    missing_parts: list[str] = field(default_factory=list)
    unlisted_parts: list[str] = field(default_factory=list)
    broken_xml: list[str] = field(default_factory=list)
    stored_parts: list[str] = field(default_factory=list)
    zip_comment: bool = False
    future_entries: list[str] = field(default_factory=list)
    encrypted: bool = False
    vba: bool = False
    ole: list[str] = field(default_factory=list)
    activex: list[str] = field(default_factory=list)
    executables: list[str] = field(default_factory=list)
    signature: bool = False
    protection: str = ""
    doc_security: int = 0
    is_word: bool = False

    def as_dict(self) -> dict:
        return {
            "parts": self.parts,
            "size": self.size,
            "duplicates": list(self.duplicates),
            "missing_parts": list(self.missing_parts),
            "unlisted_parts": list(self.unlisted_parts),
            "broken_xml": list(self.broken_xml),
            "stored_parts": list(self.stored_parts),
            "zip_comment": self.zip_comment,
            "future_entries": list(self.future_entries),
            "encrypted": self.encrypted,
            "vba": self.vba,
            "ole": list(self.ole),
            "activex": list(self.activex),
            "executables": list(self.executables),
            "signature": self.signature,
            "protection": self.protection,
            "is_word": self.is_word,
        }


def scan(package: Package) -> StructureScan:
    result = StructureScan(
        parts=len(package.entries),
        size=package.path.stat().st_size if package.path.exists() else 0,
        duplicates=list(package.duplicates),
        zip_comment=bool(package.zip_comment),
        encrypted=package.encrypted,
        is_word=package.is_wordpackage,
    )
    names = set(package.names())

    for rel in package.all_rels():
        if rel.external or not rel.resolved:
            continue
        if rel.resolved not in names and rel.resolved not in result.missing_parts:
            result.missing_parts.append(rel.resolved)

    if package.content_types.present:
        for name in package.names():
            if name.endswith("/"):
                continue
            if package.content_types.type_of(name) is None:
                result.unlisted_parts.append(name)

    for entry in package.entries:
        if entry.stored and entry.name.endswith(".xml") and entry.size > 4096:
            result.stored_parts.append(entry.name)
        try:
            stamp = datetime(*entry.date_time)      # ZIP 은 지역 시각을 담는다
        except ValueError:
            continue
        if stamp > datetime.now():
            result.future_entries.append(entry.name)

    result.vba = any(name.lower().endswith("vbaproject.bin") for name in names)
    result.signature = any(name.startswith("_xmlsignatures/") for name in names)
    for name in names:
        lower = name.lower()
        if lower.startswith("word/embeddings/") or lower.endswith("oleobject1.bin"):
            if lower not in result.ole:
                result.ole.append(name)
        if "activex" in lower and lower.endswith(".xml"):
            if name not in result.activex:
                result.activex.append(name)
    for rel in package.rels_by_kind("oleObject"):
        target = rel.resolved or rel.target
        if target not in result.ole:
            result.ole.append(target)
    for name in names:
        lower = name.lower()
        if any(lower.endswith(ext) for ext in EXECUTABLE):
            result.executables.append(name)
        if "/embeddings/" in lower and any(ext in lower for ext in EXECUTABLE):
            if name not in result.executables:
                result.executables.append(name)

    if package.has("word/settings.xml"):
        try:
            root = package.xml("word/settings.xml")
            for node in root.iter():
                if node.tag.rsplit("}", 1)[-1] == "documentProtection":
                    result.protection = (
                        node.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}edit")
                        or "on"
                    )
        except PackageError:
            pass

    # XML 파싱 — 깨진 파트를 모은다(예외는 삼키고 목록으로 남긴다).
    for name in sorted(names):
        if not name.endswith(".xml") or name.startswith("customXml/"):
            continue
        try:
            package.xml(name)
        except PackageError:
            if name not in result.broken_xml:
                result.broken_xml.append(name)

    return result


def report(package: Package, scan_result: StructureScan | None = None,
           open_error: str = "") -> tuple[list[Finding], StructureScan]:
    result = scan_result or scan(package)
    found: list[Finding] = []
    subject = package.path.name

    if open_error:
        found.append(rules.finding("pkg-open-failed", subject, open_error))
    if not result.is_word:
        main_type = package.content_types.type_of(package.main_part)
        found.append(rules.finding(
            "pkg-not-docx", subject,
            "word/document.xml 이 없거나 Word 문서 형식이 아니다",
            f"{package.main_part} type={main_type or '없음'} · CT_MAIN={CT_MAIN.split('.')[-1]}"
            if main_type else "word/document.xml 없음",
        ))
    if result.duplicates:
        found.append(rules.finding("pkg-duplicate-entry", subject,
                                   f"ZIP 중복 항목 {len(result.duplicates)}개",
                                   " / ".join(result.duplicates[:2])))
    if not package.content_types.present:
        found.append(rules.finding("pkg-content-types", subject,
                                   "[Content_Types].xml 이 없다"))
    elif not package.content_types.parsed:
        found.append(rules.finding("pkg-content-types", subject,
                                   "[Content_Types].xml 을 읽을 수 없다"))
    if result.missing_parts:
        found.append(rules.finding("pkg-missing-part", subject,
                                   f"관계가 가리키는 파트가 없다 {len(result.missing_parts)}개",
                                   " / ".join(result.missing_parts[:3])))
    if result.unlisted_parts:
        found.append(rules.finding("pkg-unlisted-part", subject,
                                   f"Content Types 에 없는 파트 {len(result.unlisted_parts)}개",
                                   " / ".join(result.unlisted_parts[:3])))
    if result.broken_xml:
        found.append(rules.finding("pkg-xml-broken", subject,
                                   f"XML 파트가 깨져 있다 {len(result.broken_xml)}개",
                                   " / ".join(result.broken_xml[:2])))
    if result.stored_parts:
        found.append(rules.finding("pkg-stored-part", subject,
                                   f"압축되지 않은 XML {len(result.stored_parts)}개",
                                   result.stored_parts[0]))
    if result.zip_comment:
        found.append(rules.finding("pkg-zip-comment", subject, "ZIP 주석이 붙어 있다"))
    if result.future_entries:
        found.append(rules.finding("pkg-time-future", subject,
                                   f"미래 시각 항목 {len(result.future_entries)}개",
                                   result.future_entries[0]))
    if result.encrypted:
        found.append(rules.finding("sec-encrypted", subject,
                                   "암호가 걸린 항목이 있어 안을 읽지 못한다"))
    if result.vba:
        found.append(rules.finding("sec-vba", subject, "vbaProject.bin 이 들어 있다"))
    if result.ole:
        found.append(rules.finding("sec-ole", subject,
                                   f"OLE 개체 {len(result.ole)}개", " / ".join(result.ole[:2])))
    if result.activex:
        found.append(rules.finding("sec-activex", subject,
                                   f"ActiveX 관련 파트 {len(result.activex)}개",
                                   result.activex[0]))
    if result.executables:
        found.append(rules.finding("sec-executable-attachment", subject,
                                   f"실행 파일 첨부 {len(result.executables)}개",
                                   " / ".join(result.executables[:2])))
    if result.protection:
        found.append(rules.finding("sec-docprotection", subject,
                                   "편집 제한이 걸려 있다", f"edit={result.protection}"))
    if result.signature:
        found.append(rules.finding("sec-signature", subject, "디지털 서명 파트가 있다"))
    if result.doc_security:
        found.append(rules.finding("sec-docsecurity-flag", subject,
                                   f"DocSecurity={result.doc_security}"))
    return found, result


__all__ = ["StructureScan", "scan", "report", "CT_MACRO", "EXECUTABLE"]
