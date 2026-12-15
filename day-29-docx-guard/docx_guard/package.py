"""패키지 — ZIP 그릇과 그 안의 파트·관계·콘텐츠 형식.

DOCX 는 ZIP 하나다. 이 모듈은 그 ZIP 을 **읽기만** 한다(풀지 않고 메모리에서 연다).
OOXML 의 규칙 세 가지를 여기서 확인한다.

* `[Content_Types].xml` — 파트마다 형식이 등록되어 있는가
* `_rels/*.rels` — 관계가 가리키는 파트가 실제로 있는가
* ZIP 자체 — 중복 항목·암호·시각

암호가 걸린 항목은 읽지 못한다. 읽지 못한 것을 '깨끗하다'고 말하지 않기 위해
`Package.encrypted` 로 표시한다.
"""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "ct": "http://schemas.openxmlformats.org/package/2006/content-types",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
    "dc": "http://purl.org/dc/elements/1.1/",
    "dcterms": "http://purl.org/dc/terms/",
    "dcmitype": "http://purl.org/dc/dcmitype/",
    "xsi": "http://www.w3.org/2001/XMLSchema-instance",
    "ep": "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties",
    "vt": "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes",
    "cust": "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "w14": "http://schemas.microsoft.com/office/word/2010/wordml",
    "v": "urn:schemas-microsoft-com:vml",
    "o": "urn:schemas-microsoft-com:office:office",
    "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
}

REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/"
PKG_NAMESPACE = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NAMESPACE = "http://schemas.openxmlformats.org/package/2006/content-types"

CT_MAIN = ("application/vnd.openxmlformats-officedocument."
           "wordprocessingml.document.main+xml")
CT_MACRO = "application/vnd.ms-word.document.macroEnabled.main+xml"


class PackageError(ValueError):
    """패키지를 열 수 없다 — OOXML 이 아니거나 손상."""


@dataclass(frozen=True)
class Entry:
    name: str
    size: int
    compress: int
    method: int
    crc: int
    date_time: tuple[int, int, int, int, int, int]
    encrypted: bool
    flag_bits: int

    @property
    def stored(self) -> bool:
        return self.method == zipfile.ZIP_STORED


@dataclass(frozen=True)
class Rel:
    rid: str
    type: str
    target: str
    mode: str
    source: str
    resolved: str | None

    @property
    def kind(self) -> str:
        """관계 종류를 짧은 이름으로 — `.../relationships/image` → `image`."""
        if self.type.startswith(REL_TYPE):
            return self.type[len(REL_TYPE):]
        if self.type.startswith(PKG_REL):
            return "pkg-" + self.type[len(PKG_REL):]
        tail = self.type.rsplit("/", 1)[-1]
        return tail or self.type

    @property
    def external(self) -> bool:
        return self.mode == "External"


@dataclass
class ContentTypes:
    defaults: dict[str, str] = field(default_factory=dict)
    overrides: dict[str, str] = field(default_factory=dict)
    present: bool = False
    parsed: bool = True

    def type_of(self, part: str) -> str | None:
        key = part.lstrip("/")
        if key in self.overrides:
            return self.overrides[key]
        ext = part.rsplit(".", 1)[-1].lower() if "." in part else ""
        return self.defaults.get(ext)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _named(tag: str, ns_key: str) -> bool:
    return tag.startswith("{" + NS[ns_key] + "}")


@dataclass
class Package:
    path: Path
    entries: list[Entry]
    data: dict[str, bytes]
    duplicates: list[str]
    zip_comment: bytes
    content_types: ContentTypes
    rels: dict[str, list[Rel]]
    main_part: str
    _xml_cache: dict[str, ET.Element] = field(default_factory=dict, repr=False)
    broken_xml: list[str] = field(default_factory=list)

    # ---------------------------------------------------------------- 읽기
    @property
    def parts(self) -> dict[str, Entry]:
        return {entry.name: entry for entry in self.entries}

    def names(self) -> list[str]:
        return [entry.name for entry in self.entries]

    def has(self, part: str) -> bool:
        return part in self.data

    def size_of(self, part: str) -> int:
        entry = self.parts.get(part)
        return entry.size if entry else 0

    def xml(self, part: str) -> ET.Element:
        if part in self._xml_cache:
            return self._xml_cache[part]
        raw = self.data.get(part)
        if raw is None:
            raise PackageError(f"파트가 없습니다: {part}")
        try:
            root = ET.fromstring(raw)
        except ET.ParseError as exc:
            self.broken_xml.append(part)
            raise PackageError(f"XML 을 읽을 수 없습니다: {part} ({exc})") from exc
        self._xml_cache[part] = root
        return root

    def text_of(self, part: str) -> str:
        return self.data.get(part, b"").decode("utf-8", "replace")

    # -------------------------------------------------------------- 관계
    def rels_of(self, source: str) -> list[Rel]:
        return self.rels.get(source, [])

    def all_rels(self) -> list[Rel]:
        out: list[Rel] = []
        for items in self.rels.values():
            out.extend(items)
        return out

    def rel_targets(self) -> set[str]:
        return {rel.resolved for rel in self.all_rels() if rel.resolved}

    def external_rels(self) -> list[Rel]:
        return [rel for rel in self.all_rels() if rel.external]

    def rels_by_kind(self, kind: str) -> list[Rel]:
        return [rel for rel in self.all_rels() if rel.kind == kind]

    # -------------------------------------------------------------- 요약
    @property
    def encrypted(self) -> bool:
        return any(entry.encrypted for entry in self.entries)

    @property
    def is_wordpackage(self) -> bool:
        main = self.content_types.type_of(self.main_part)
        return self.has(self.main_part) and main in (CT_MAIN, CT_MACRO)


def _resolve(source: str, target: str) -> str:
    if target.startswith("/"):
        return posixpath.normpath(target.lstrip("/"))
    base = posixpath.dirname(source) if source else ""
    return posixpath.normpath(posixpath.join(base, target))


SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def _looks_external(target: str) -> bool:
    """TargetMode 이 빠진 파일도 실제로는 바깥을 가리키는 경우가 있다."""
    text = target.strip()
    if not text:
        return False
    if text.startswith("\\\\") or text.lower().startswith("file:"):
        return True
    if "://" in text:
        return True
    return bool(SCHEME.match(text)) and not re.match(r"^[A-Za-z]:[\\/]", text)


def _read_rels(source: str, raw: bytes) -> list[Rel]:
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise PackageError(f"관계 파일을 읽을 수 없습니다: {source or '/'} ({exc})") from exc
    out: list[Rel] = []
    for node in root:
        if _local(node.tag) != "Relationship":
            continue
        rid = node.get("Id") or ""
        rtype = node.get("Type") or ""
        target = node.get("Target") or ""
        mode = node.get("TargetMode") or ("External" if _looks_external(target) else "Internal")
        resolved = None if mode == "External" else _resolve(source, target)
        out.append(Rel(rid, rtype, target, mode, source, resolved))
    return out


def _read_content_types(raw: bytes) -> ContentTypes:
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return ContentTypes(present=True, parsed=False)
    types = ContentTypes(present=True)
    for node in root:
        local = _local(node.tag)
        if local == "Default":
            ext = (node.get("Extension") or "").lower()
            types.defaults[ext] = node.get("ContentType") or ""
        elif local == "Override":
            part = (node.get("PartName") or "").lstrip("/")
            types.overrides[part] = node.get("ContentType") or ""
    return types


def _main_part(rels: dict[str, list[Rel]]) -> str:
    for rel in rels.get("", []):
        if rel.kind in ("officeDocument", "pkg-officeDocument"):
            return rel.resolved or "word/document.xml"
    return "word/document.xml"


def load(path: str | Path, *, max_part_size: int = 64 * 1024 * 1024) -> Package:
    """ZIP 을 열어 파트·관계·형식을 읽는다. 파일은 메모리에만 올린다."""
    target = Path(path)
    if not target.exists():
        raise PackageError(f"파일이 없습니다: {target}")
    if not target.is_file():
        raise PackageError(f"파일이 아닙니다: {target}")
    if target.stat().st_size == 0:
        raise PackageError(f"빈 파일입니다: {target}")

    entries: list[Entry] = []
    data: dict[str, bytes] = {}
    duplicates: list[str] = []
    seen: set[str] = set()
    comment = b""

    try:
        with zipfile.ZipFile(target) as archive:
            comment = archive.comment or b""
            for info in archive.infolist():
                if info.filename in seen:
                    if info.filename not in duplicates:
                        duplicates.append(info.filename)
                    continue
                seen.add(info.filename)
                encrypted = bool(info.flag_bits & 0x1)
                entries.append(Entry(
                    name=info.filename,
                    size=info.file_size,
                    compress=info.compress_size,
                    method=info.compress_type,
                    crc=info.CRC,
                    date_time=info.date_time,
                    encrypted=encrypted,
                    flag_bits=info.flag_bits,
                ))
                if encrypted:
                    continue
                if info.file_size > max_part_size:
                    continue
                try:
                    data[info.filename] = archive.read(info)
                except (RuntimeError, zipfile.BadZipFile, OSError) as exc:
                    raise PackageError(f"파트를 읽을 수 없습니다: {info.filename} ({exc})") from exc
    except zipfile.BadZipFile as exc:
        raise PackageError(f"ZIP 이 아닙니다: {target.name if hasattr(target, 'name') else target}") from exc

    content_types = ContentTypes()
    if b"[Content_Types].xml" in data or "[Content_Types].xml" in data:
        content_types = _read_content_types(data.get("[Content_Types].xml", b""))

    rels: dict[str, list[Rel]] = {}
    for entry in entries:
        base = posixpath.basename(entry.name)
        if not base.endswith(".rels"):
            continue
        raw = data.get(entry.name)
        if raw is None:
            continue
        folder = posixpath.dirname(entry.name)          # word/_rels
        if not folder.endswith("_rels"):
            continue
        parent = posixpath.dirname(folder)              # word
        owner = posixpath.join(parent, base[: -len(".rels")]) if parent else base[: -len(".rels")]
        rels.setdefault(owner, []).extend(_read_rels(owner, raw))

    package = Package(
        path=target,
        entries=entries,
        data=data,
        duplicates=duplicates,
        zip_comment=comment,
        content_types=content_types,
        rels=rels,
        main_part=_main_part(rels),
    )
    return package


def open_bytes(raw: bytes, name: str = "<memory>") -> Package:
    """메모리 위의 ZIP 바이트를 같은 방식으로 연다 — 테스트·검증용."""
    stream = io.BytesIO(raw)
    tmp = Path("/tmp") / f"docx-guard-{abs(hash(name)) % 10**8}.docx"
    tmp.write_bytes(stream.getvalue())
    return load(tmp)


def write_package(package: Package, out: str | Path, replacements: dict[str, bytes],
                  drop: set[str] | None = None) -> Path:
    """파트를 바꿔 새 ZIP 을 쓴다 — 원본은 건드리지 않는다.

    `replacements` 에 없는 파트는 원본 바이트를 그대로 복사한다.
    `drop` 의 파트는 쓰지 않는다.
    """
    dropped = drop or set()
    target = Path(out)
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for entry in package.entries:
            if entry.name in dropped:
                continue
            payload = replacements.get(entry.name)
            if payload is None:
                payload = package.data.get(entry.name)
            if payload is None:
                continue
            info = zipfile.ZipInfo(entry.name, date_time=entry.date_time)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            archive.writestr(info, payload)
    return target


def serialize(root: ET.Element) -> bytes:
    """XML 을 문서 선언과 함께 다시 쓴다. 네임스페이스 접두사는 등록된 것을 쓴다."""
    for prefix, uri in NS_PREFIX.items():
        try:
            ET.register_namespace(prefix, uri)
        except ValueError:  # pragma: no cover - 예약 접두사
            pass
    body = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return body


def serialize_default(root: ET.Element, uri: str) -> bytes:
    """기본 네임스페이스로 다시 쓴다 — `_rels`·`[Content_Types]` 는 접두사가 없어야 한다."""
    try:
        ET.register_namespace("", uri)
    except ValueError:  # pragma: no cover
        pass
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


NS_PREFIX = {
    "w": NS["w"],
    "r": NS["r"],
    "wp": NS["wp"],
    "a": NS["a"],
    "pic": NS["pic"],
    "mc": NS["mc"],
    "w14": NS["w14"],
    "v": NS["v"],
    "o": NS["o"],
    "m": NS["m"],
    "ct": NS["ct"],
    "rel": NS["rel"],
    "cp": NS["cp"],
    "dc": NS["dc"],
    "dcterms": NS["dcterms"],
    "xsi": NS["xsi"],
    "ep": NS["ep"],
    "vt": NS["vt"],
    "cust": NS["cust"],
}
