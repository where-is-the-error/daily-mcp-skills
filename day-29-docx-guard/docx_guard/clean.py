"""고치기 — 기록을 확정하고 남은 것을 지운 새 DOCX 를 쓴다.

원본은 건드리지 않는다. 하는 일은 다섯 가지다.

1. **변경 기록 확정** — `w:ins`/`w:moveTo` 는 내용만 남기고 풀고, `w:del`/`w:moveFrom` 은 지운다.
   서식 변경(`*PrChange`)은 현재 값만 남긴다.
2. **메모 삭제** — 메모 파트와 본문의 메모 표시를 함께 지운다.
3. **숨은 텍스트 삭제** — `w:vanish`, 1pt 이하 글자를 지운다(흰 글자는 옵션).
4. **속성 비우기** — core/app/custom/미리보기를 최소값으로 다시 쓴다.
5. **바깥 참조 끊기** — 외부 서식·altChunk·하위 문서·로컬 경로 링크·DDE 필드를 지운다.

고친 뒤 **다시 재서** 남은 규칙 수를 스스로 확인한다.
"""

from __future__ import annotations

import copy
import posixpath
import re
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

from . import bundle, rules
from .model import Finding
from .ooxml import RunProps, walk, w
from .package import (CT_NAMESPACE, NS, PKG_NAMESPACE, Package, load, serialize,
                      serialize_default, write_package)

W = "{" + NS["w"] + "}"
KEEP_PARTS = {"[Content_Types].xml"}
COMMENT_PARTS = ("word/comments.xml", "word/commentsExtended.xml", "word/commentsIds.xml",
                 "word/commentsExtensible.xml", "word/people.xml")
TEXT_SECTIONS = ("word/header", "word/footer", "word/footnotes", "word/endnotes")
FIELD_DANGER = ("DDE", "DDEAUTO", "INCLUDETEXT", "INCLUDEPICTURE")

XMLNS = re.compile(r'xmlns:([A-Za-z0-9_.-]+)="([^"]+)"')


@dataclass
class CleanResult:
    source: Path
    output: Path
    actions: list[str] = field(default_factory=list)
    before: bundle.Audit | None = None
    after: bundle.Audit | None = None

    @property
    def removed_rules(self) -> list[str]:
        if not self.before or not self.after:
            return []
        left = {item.rule for item in self.before.findings}
        right = {item.rule for item in self.after.findings}
        return sorted(left - right)

    @property
    def stayed_rules(self) -> list[str]:
        if not self.before or not self.after:
            return []
        left = {item.rule for item in self.before.findings}
        right = {item.rule for item in self.after.findings}
        return sorted(left & right)


def _parents(root: ET.Element) -> dict[ET.Element, ET.Element]:
    out: dict[ET.Element, ET.Element] = {}
    for parent in root.iter():
        for child in parent:
            out[child] = parent
    return out


def _replace_with_children(parent: ET.Element, node: ET.Element) -> None:
    index = list(parent).index(node)
    parent.remove(node)
    for offset, child in enumerate(list(node)):
        parent.insert(index + offset, child)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def accept_revisions(root: ET.Element) -> int:
    """변경 기록을 확정한다 — 넣은 것은 남기고 지운 것은 지운다."""
    changed = 0
    for _ in range(6):                     # 중첩된 기록을 풀기 위해 몇 번 돈다
        parents = _parents(root)
        touched = 0
        for node in list(root.iter()):
            name = _local(node.tag)
            parent = parents.get(node)
            if parent is None:
                continue
            if name in ("ins", "moveTo"):
                _replace_with_children(parent, node)
                touched += 1
            elif name in ("del", "moveFrom"):
                parent.remove(node)
                touched += 1
            elif name.endswith("PrChange") or name in ("cellIns", "cellDel", "numberingChange"):
                parent.remove(node)
                touched += 1
            elif name == "delText":
                parent.remove(node)
                touched += 1
        changed += touched
        if not touched:
            break
    return changed


def strip_comment_markup(root: ET.Element) -> int:
    removed = 0
    parents = _parents(root)
    for node in list(root.iter()):
        name = _local(node.tag)
        if name in ("commentRangeStart", "commentRangeEnd", "commentReference"):
            parent = parents.get(node)
            if parent is not None:
                parent.remove(node)
                removed += 1
    return removed


def strip_hidden_runs(root: ET.Element, *, strip_white: bool = False) -> int:
    removed = 0
    parents = _parents(root)
    for node in list(root.iter()):
        if node.tag != w("r"):
            continue
        props = RunProps(node)
        tiny = props.size_half_points and props.size_half_points <= 2
        if props.vanish or tiny or (strip_white and props.color == "FFFFFF"):
            parent = parents.get(node)
            if parent is not None:
                parent.remove(node)
                removed += 1
    return removed


def strip_dangerous_fields(root: ET.Element) -> int:
    """DDE·INCLUDETEXT 필드를 지우고 결과 글자만 남긴다."""
    removed = 0
    parents = _parents(root)
    for node in list(root.iter()):
        name = _local(node.tag)
        if name == "fldSimple":
            instruction = (node.get(w("instr")) or "").upper()
            if any(token in instruction for token in FIELD_DANGER):
                parent = parents.get(node)
                if parent is not None:
                    _replace_with_children(parent, node)
                    removed += 1
        elif name == "instrText":
            text = (node.text or "").upper()
            if any(token in text for token in FIELD_DANGER):
                parent = parents.get(node)
                if parent is not None:
                    parent.remove(node)
                    removed += 1
    return removed


def strip_external_hyperlinks(root: ET.Element, drop_ids: set[str]) -> int:
    """지운 관계를 가리키는 하이퍼링크는 글자만 남긴다 — 빈 링크를 만들지 않는다."""
    from .ooxml import rel_attr

    removed = 0
    parents = _parents(root)
    for node in list(root.iter()):
        if _local(node.tag) != "hyperlink":
            continue
        if rel_attr(node, "id") in drop_ids:
            parent = parents.get(node)
            if parent is not None:
                _replace_with_children(parent, node)
                removed += 1
    return removed


def strip_objects(root: ET.Element) -> int:
    """OLE 개체를 지운다 — 안에 무엇이 들었는지 겉으로 볼 수 없기 때문."""
    removed = 0
    parents = _parents(root)
    for node in list(root.iter()):
        if _local(node.tag) in ("object", "OLEObject"):
            parent = parents.get(node)
            if parent is not None:
                parent.remove(node)
                removed += 1
    return removed


def strip_tracking_settings(root: ET.Element) -> list[str]:
    actions: list[str] = []
    for node in list(root):
        name = _local(node.tag)
        if name == "trackChanges":
            root.remove(node)
            actions.append("settings: trackChanges 제거")
        elif name == "revisionView":
            root.remove(node)
            actions.append("settings: revisionView 제거")
        elif name == "docVars":
            root.remove(node)
            actions.append("settings: docVars 제거")
        elif name == "attachedTemplate":
            root.remove(node)
            actions.append("settings: attachedTemplate 제거")
        elif name == "rsids":
            root.remove(node)
            actions.append("settings: rsids 제거")
    return actions


def strip_rsid_attributes(root: ET.Element) -> int:
    removed = 0
    for node in root.iter():
        for key in [key for key in node.attrib if _local(key).startswith("rsid")]:
            del node.attrib[key]
            removed += 1
    return removed


def _new_core(title: str) -> bytes:
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<cp:coreProperties '
        'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:dcmitype="http://purl.org/dc/dcmitype/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        f"<dc:title>{_esc(title)}</dc:title>"
        "<cp:revision>1</cp:revision>"
        "</cp:coreProperties>"
    )
    return xml.encode("utf-8")


def _new_app() -> bytes:
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Properties '
        'xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" '
        'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
        "<DocSecurity>0</DocSecurity>"
        "<ScaleCrop>false</ScaleCrop>"
        "<Company></Company>"
        "<LinksUpToDate>false</LinksUpToDate>"
        "<SharedDoc>false</SharedDoc>"
        "<HyperlinksChanged>false</HyperlinksChanged>"
        "<AppVersion>16.0000</AppVersion>"
        "</Properties>"
    )
    return xml.encode("utf-8")


def _esc(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _ensure_namespaces(payload: bytes, original: bytes) -> bytes:
    """`mc:Ignorable` 이 가리키는 접두사가 사라지지 않게 원본 선언을 되살린다."""
    declared = dict(XMLNS.findall(original.decode("utf-8", "replace")))
    if not declared:
        return payload
    text = payload.decode("utf-8")
    match = re.search(r"<(?:[A-Za-z0-9_.-]+:)?[A-Za-z0-9_.-]+[^<>]*>", text)
    if not match:
        return payload
    head = match.group(0)
    extra = "".join(f' xmlns:{prefix}="{uri}"' for prefix, uri in declared.items()
                    if f"xmlns:{prefix}=" not in head)
    if not extra:
        return payload
    if head.endswith("/>"):
        patched = head[:-2] + extra + "/>"
    else:
        patched = head[:-1] + extra + ">"
    return (text[: match.start()] + patched + text[match.end():]).encode("utf-8")


def clean(src: str | Path, out: str | Path, *, title: str = "",
          strip_white: bool = False, keep_metadata: bool = False) -> CleanResult:
    source = Path(src)
    package = load(source)
    before = bundle.audit_file(source)
    target = Path(out)
    actions: list[str] = []
    replacements: dict[str, bytes] = {}
    drop: set[str] = set()

    document_parts = [package.main_part] + [
        f"{section}{index}.xml"
        for section in TEXT_SECTIONS
        for index in range(1, 4)
        if package.has(f"{section}{index}.xml")
    ]
    dropped_comment_ids: set[str] = set()
    for name in COMMENT_PARTS:
        if package.has(name):
            drop.add(name)
            actions.append(f"{name} 삭제")

    # 1) 본문·머리글·각주에서 기록·메모·숨김·위험 필드 걷어내기
    for part in document_parts:
        if not package.has(part):
            continue
        original = package.data[part]
        root = package.xml(part)
        root = copy.deepcopy(root)
        count_revision = accept_revisions(root)
        count_comment = strip_comment_markup(root)
        count_hidden = strip_hidden_runs(root, strip_white=strip_white)
        count_fields = strip_dangerous_fields(root)
        count_objects = strip_objects(root)
        count_rsid = strip_rsid_attributes(root)
        if count_revision:
            actions.append(f"{part}: 변경 기록 확정 {count_revision}건")
        if count_comment:
            actions.append(f"{part}: 메모 표시 {count_comment}개 제거")
        if count_hidden:
            actions.append(f"{part}: 숨은 글자 {count_hidden}개 삭제")
        if count_fields:
            actions.append(f"{part}: 위험 필드 {count_fields}개 제거")
        if count_objects:
            actions.append(f"{part}: OLE 개체 {count_objects}개 제거")
        if count_rsid:
            actions.append(f"{part}: rsid {count_rsid}개 제거")
        replacements[part] = _ensure_namespaces(serialize(root), original)

    # 2) 설정 — 추적·docVars·attachedTemplate·rsids
    if package.has("word/settings.xml"):
        original = package.data["word/settings.xml"]
        root = copy.deepcopy(package.xml("word/settings.xml"))
        actions.extend(strip_tracking_settings(root))
        replacements["word/settings.xml"] = _ensure_namespaces(serialize(root), original)

    # 3) 속성 — core/app/custom/미리보기
    if not keep_metadata:
        name = title or source.stem
        replacements["docProps/core.xml"] = _new_core(name)
        actions.append("docProps/core.xml: 작성자·저장자를 비우고 제목만 남김")
        if package.has("docProps/app.xml"):
            replacements["docProps/app.xml"] = _new_app()
            actions.append("docProps/app.xml: Company·Manager·Template·TotalTime 제거")
        for part in ("docProps/custom.xml", "docProps/thumbnail.jpeg", "docProps/thumbnail.wmf"):
            if package.has(part):
                drop.add(part)
                actions.append(f"{part} 삭제")

    # 4) 바깥 참조 — 외부 서식·altChunk·하위 문서·로컬 링크
    drop_ids: dict[str, set[str]] = {}
    drop_targets: set[str] = set()
    for rel in package.all_rels():
        kind = rel.kind
        outside = rel.target
        if kind in ("attachedTemplate", "altChunk", "aFChunk", "subDocument", "oleObject"):
            drop_ids.setdefault(rel.source, set()).add(rel.rid)
            if rel.resolved:
                drop.add(rel.resolved)
            actions.append(f"관계 제거 [{kind}] {outside[:50]}")
        elif rel.external and (outside.lower().startswith(("file:", "\\\\"))
                               or re.match(r"^[A-Za-z]:[\\/]", outside)):
            drop_ids.setdefault(rel.source, set()).add(rel.rid)
            drop_targets.add(rel.resolved or "")
            actions.append(f"관계 제거 [로컬 경로] {outside[:50]}")

    for part in document_parts:
        if not package.has(part) or part not in replacements:
            continue
        root = ET.fromstring(replacements[part])
        unwrapped = strip_external_hyperlinks(root, drop_ids.get(part, set()))
        if unwrapped:
            actions.append(f"{part}: 바깥을 가리키던 링크 {unwrapped}개를 글자만 남김")
            replacements[part] = _ensure_namespaces(serialize(root), package.data[part])

    # 4b) 개체 저장소는 통째로 지운다 — 제출본에 남길 이유가 없다
    for name in package.names():
        if name.lower().startswith(("word/embeddings/", "word/activex/")):
            drop.add(name)
            actions.append(f"개체 저장소 삭제 {name}")

    # 5) 쓰지 않는 그림
    referenced = {rel.resolved for rel in package.all_rels() if rel.resolved}
    for name in package.names():
        if name.startswith("word/media/") and name not in referenced:
            drop.add(name)
            actions.append(f"쓰지 않는 그림 삭제 {name}")

    # 관계 파일 다시 쓰기
    for name in package.names():
        if not name.endswith(".rels"):
            continue
        raw = package.data[name]
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            continue
        changed = False
        folder = posixpath.dirname(name)
        parent = "" if posixpath.dirname(folder) in ("", ".") else posixpath.dirname(folder)
        base = posixpath.basename(name)[: -len(".rels")]
        owner = posixpath.join(parent, base) if parent else base
        part_drop_ids = drop_ids.get(owner, set())
        for node in list(root):
            rid = node.get("Id") or ""
            rel_target = node.get("Target") or ""
            mode = node.get("TargetMode") or "Internal"
            resolved = ""
            if mode != "External" and rel_target:
                resolved = posixpath.normpath(
                    rel_target.lstrip("/") if rel_target.startswith("/")
                    else posixpath.join(parent, rel_target)
                )
            if rid in part_drop_ids or (resolved and resolved in drop):
                root.remove(node)
                changed = True
        if changed:
            replacements[name] = serialize_default(root, PKG_NAMESPACE)

    # Content Types 다시 쓰기
    if package.has("[Content_Types].xml"):
        raw = package.data["[Content_Types].xml"]
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            root = None
        if root is not None:
            changed = False
            for node in list(root):
                local = _local(node.tag)
                if local == "Override":
                    part = (node.get("PartName") or "").lstrip("/")
                    if part in drop:
                        root.remove(node)
                        changed = True
            if changed:
                replacements["[Content_Types].xml"] = serialize_default(root, CT_NAMESPACE)

    write_package(package, target, replacements, drop)
    after = bundle.audit_file(target)
    result = CleanResult(source=source, output=target, actions=actions, before=before, after=after)
    return result


def verify(result: CleanResult) -> list[Finding]:
    """고친 파일이 실제로 비었는지 — 다시 잰 결과에서 막음만 골라 본다."""
    if not result.after:
        return []
    return [finding for finding in result.after.findings if finding.severity == "block"]
