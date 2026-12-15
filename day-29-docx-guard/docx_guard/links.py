"""바깥 참조 — 문서 밖을 가리키는 것.

문서 안에는 본문에 보이지 않는 주소가 산다. 관계(`_rels`)의 외부 대상, 필드 명령
(`INCLUDETEXT` · `DDE`), 그리고 글자 안에 박힌 로컬 경로(`C:\\Users\\...`)다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import rules
from .model import Finding
from .ooxml import field_instructions, hyperlink_targets
from .package import Package

DRIVE_PATH = re.compile(r"[A-Za-z]:\\[^\s\"'<>|]{2,}")
FILE_URL = re.compile(r"file:///[^\s\"'<>]{2,}")
UNC_PATH = re.compile(r"\\\\[A-Za-z0-9._-]+\\[^\s\"'<>]{1,}")
UNIX_HOME = re.compile(r"/(?:Users|home)/[A-Za-z0-9._-]+")
DDE_FIELDS = ("DDE", "DDEAUTO")
INCLUDE_FIELDS = ("INCLUDETEXT", "INCLUDEPICTURE", "INCLUDEPICTURE\"", "IMPORT")

INTERESTING_KINDS = ("attachedTemplate", "altChunk", "subDocument", "oleObject",
                     "image", "hyperlink", "externalLink", "aFChunk")


@dataclass
class ExternalScan:
    external: list[tuple[str, str]] = field(default_factory=list)   # (kind, target)
    local_paths: list[str] = field(default_factory=list)
    unc_paths: list[str] = field(default_factory=list)
    hyperlinks: list[tuple[str, str]] = field(default_factory=list)
    fields: list[str] = field(default_factory=list)
    kinds: dict[str, int] = field(default_factory=dict)
    targets: dict[str, list[str]] = field(default_factory=dict)
    inside_xml: list[str] = field(default_factory=list)

    def has_field(self, names: tuple[str, ...]) -> list[str]:
        out: list[str] = []
        for text in self.fields:
            upper = text.upper()
            if any(name.upper() in upper for name in names):
                out.append(" ".join(text.split()))
        return out

    def as_dict(self) -> dict:
        return {
            "external": len(self.external),
            "kinds": dict(self.kinds),
            "targets": {key: list(value) for key, value in self.targets.items()},
            "hyperlinks": len(self.hyperlinks),
            "local_paths": list(self.local_paths),
            "unc_paths": list(self.unc_paths),
            "fields": list(self.fields),
            "inside_xml": list(self.inside_xml),
        }


def classify(target: str) -> str:
    text = target.strip()
    if text.startswith("\\\\"):
        return "unc"
    if text.lower().startswith("file:///"):
        return "local"
    if re.match(r"^[A-Za-z]:[\\/]", text):
        return "local"
    if text.startswith("/") and not text.startswith("//"):
        return "local"
    if text.lower().startswith(("http://", "https://")):
        return "web"
    if text.lower().startswith("mailto:"):
        return "mail"
    return "other"


def scan(package: Package) -> ExternalScan:
    result = ExternalScan()
    for rel in package.all_rels():
        kind = rel.kind
        result.kinds[kind] = result.kinds.get(kind, 0) + 1
        result.targets.setdefault(kind, []).append(rel.target)
        if not rel.external:
            continue
        result.external.append((kind, rel.target))
        family = classify(rel.target)
        if family == "unc" and rel.target not in result.unc_paths:
            result.unc_paths.append(rel.target)
        elif family == "local" and rel.target not in result.local_paths:
            result.local_paths.append(rel.target)

    try:
        result.hyperlinks = hyperlink_targets(package)
    except Exception:
        result.hyperlinks = []

    for part in [package.main_part] + [name for name in package.names()
                                       if name.startswith(("word/header", "word/footer",
                                                           "word/footnotes", "word/endnotes"))
                                       and name.endswith(".xml")]:
        if not package.has(part):
            continue
        try:
            root = package.xml(part)
        except Exception:
            continue
        for instruction in field_instructions(root):
            cleaned = " ".join(instruction.split())
            if cleaned and cleaned not in result.fields:
                result.fields.append(cleaned)

    # XML 안에 글자로 박힌 경로 — 관계에 없는 것까지 본다(엔티티는 ET 가 풀어 준다).
    for name in package.names():
        if not name.endswith(".xml") and not name.endswith(".rels"):
            continue
        try:
            root = package.xml(name)
        except Exception:
            continue
        for node in root.iter():
            values = [node.text or ""] + list(node.attrib.values())
            for value in values:
                if not value:
                    continue
                for pattern, bucket in ((DRIVE_PATH, "local"), (FILE_URL, "local"),
                                        (UNC_PATH, "unc"), (UNIX_HOME, "local")):
                    for match in pattern.finditer(value):
                        found = match.group(0)
                        if found.startswith("\\\\") or found.startswith("\\\\"):
                            continue
                        if bucket == "local" and found not in result.local_paths:
                            result.local_paths.append(found)
                            if name not in result.inside_xml:
                                result.inside_xml.append(name)
                        if bucket == "unc" and found not in result.unc_paths:
                            result.unc_paths.append(found)
    return result


def report(package: Package, scan_result: ExternalScan | None = None
           ) -> tuple[list[Finding], ExternalScan]:
    scan_result = scan_result or scan(package)
    found: list[Finding] = []
    subject = package.path.name

    local = [value for value in scan_result.local_paths]
    if local:
        found.append(rules.finding(
            "ext-local-path", subject, f"내 컴퓨터 경로 {len(local)}개",
            " / ".join(local[:2]),
        ))
    attached = scan_result.targets.get("attachedTemplate", [])
    if attached:
        found.append(rules.finding("ext-attached-template", subject,
                                   "서식 파일을 밖에서 불러온다", attached[0]))
    linked = [target for kind in ("image", "externalLink")
              for target in scan_result.targets.get(kind, []) if target.startswith(("http", "file", "\\\\"))]
    if linked:
        found.append(rules.finding("ext-linked-image", subject,
                                   f"링크된 그림·외부 통합 {len(linked)}개", linked[0]))
    alt = scan_result.targets.get("altChunk", []) + scan_result.targets.get("aFChunk", [])
    if alt:
        found.append(rules.finding("ext-altchunk", subject,
                                   f"외부 HTML 조각 {len(alt)}개", alt[0]))
    subs = scan_result.targets.get("subDocument", [])
    if subs:
        found.append(rules.finding("ext-subdocument", subject,
                                   f"하위 문서 참조 {len(subs)}개", subs[0]))
    includes = scan_result.has_field(INCLUDE_FIELDS)
    if includes:
        found.append(rules.finding("ext-include-field", subject,
                                   f"외부 파일을 읽는 필드 {len(includes)}개", includes[0][:60]))
    dde = scan_result.has_field(DDE_FIELDS)
    if dde:
        found.append(rules.finding("ext-dde-field", subject,
                                   f"DDE 필드 {len(dde)}개", dde[0][:60]))
    if scan_result.unc_paths:
        found.append(rules.finding("ext-unc-path", subject,
                                   f"사내 서버 경로 {len(scan_result.unc_paths)}개",
                                   " / ".join(scan_result.unc_paths[:2])))
    if len(scan_result.external) >= 3:
        found.append(rules.finding("ext-relations", subject,
                                   f"외부 관계 {len(scan_result.external)}개",
                                   ", ".join(f"{kind}×{count}" for kind, count
                                             in sorted(scan_result.kinds.items())[:4])))
    if scan_result.hyperlinks:
        private = [target for _, target in scan_result.hyperlinks
                   if classify(target) in ("local", "unc")]
        found.append(rules.finding(
            "ext-hyperlink", subject, f"하이퍼링크 {len(scan_result.hyperlinks)}개",
            f"그중 사설 주소 {len(private)}개" if private else scan_result.hyperlinks[0][1][:60],
        ))
    return found, scan_result
