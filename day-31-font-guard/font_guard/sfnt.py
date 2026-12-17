"""용기(container) 읽기 — TTF · OTF · TTC · WOFF · WOFF2 에서 표를 꺼낸다.

브라우저가 받는 것은 언제나 이 다섯 중 하나다. 내용이 같아도 **용기가 다르면** 전송 크기와
열 수 있는 환경이 달라지므로, 표를 꺼내기 전에 용기부터 기록한다.

WOFF2 는 표 디렉터리와 데이터가 brotli 로 압축돼 있고, `glyf`/`loca` 는 **변형(transform)**
된 채로 들어 있을 수 있다. 변형된 `glyf` 는 이 도구가 풀지 않는다 — 그 사실을 숨기지 않고
`transformed` 로 표시해, 그 표에 기대는 검사(빈 글리프)를 '판정하지 않음'으로 남긴다.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass, field

from .binary import FontError, base128, need, tag, u16, u32

SFNT_TRUETYPE = "\x00\x01\x00\x00"
SFNT_CFF = "OTTO"
SFNT_APPLE = "true"
SFNT_COLLECTION = "ttcf"
WOFF1 = "wOFF"
WOFF2 = "wOF2"

# WOFF2 명세의 알려진 태그 63개(순서가 곧 색인이다).
WOFF2_TAGS = (
    "cmap", "head", "hhea", "hmtx", "maxp", "name", "OS/2", "post", "cvt ", "fpgm",
    "glyf", "loca", "prep", "CFF ", "VORG", "EBDT", "EBLC", "gasp", "hdmx", "kern",
    "LTSH", "PCLT", "VDMX", "vhea", "vmtx", "BASE", "GDEF", "GPOS", "GSUB", "EBSC",
    "JSTF", "MATH", "CBDT", "CBLC", "COLR", "CPAL", "SVG ", "sbix", "acnt", "avar",
    "bdat", "bloc", "bsln", "cvar", "fdsc", "feat", "fmtx", "fvar", "gvar", "hsty",
    "just", "lcar", "mort", "morx", "opbd", "prop", "trak", "Zapf", "Silf", "Glat",
    "Gloc", "Feat", "Sill",
)

REQUIRED_TABLES = ("head", "hhea", "hmtx", "maxp", "cmap")


@dataclass
class TableEntry:
    tag: str
    length: int
    orig_length: int = 0
    offset: int = 0
    checksum: int = 0
    transformed: bool = False


@dataclass
class Container:
    """표를 꺼내기 전에 알아야 하는 것들."""

    format: str                     # "truetype" | "cff" | "collection" | "woff" | "woff2"
    signature_hex: str
    file_size: int
    tables: dict[str, bytes] = field(default_factory=dict)
    entries: dict[str, TableEntry] = field(default_factory=dict)
    flavor: str = ""                # sfntVersion / WOFF flavor 해석
    collection_index: int | None = None
    collection_count: int | None = None
    total_sfnt_size: int | None = None
    transformed: tuple[str, ...] = ()
    damage: list[str] = field(default_factory=list)

    def has(self, name: str) -> bool:
        return name in self.tables

    def table(self, name: str, required: bool = False) -> bytes | None:
        if name in self.tables:
            return self.tables[name]
        if required:
            raise FontError(f"'{name}' 표가 없습니다")
        return None

    @property
    def compression_ratio(self) -> float | None:
        if not self.total_sfnt_size or not self.file_size:
            return None
        return self.file_size / self.total_sfnt_size


def _flavor_name(version: str) -> str:
    if version == SFNT_TRUETYPE:
        return "truetype"
    if version == SFNT_CFF:
        return "cff"
    if version == SFNT_APPLE:
        return "apple-truetype"
    return f"unknown({version!r})"


def _read_sfnt(data: bytes, base: int = 0, collection: tuple[int, int] | None = None) -> Container:
    need(data, base, 12, "sfnt 헤더")
    version = data[base:base + 4].decode("latin-1")
    num_tables = u16(data, base + 4)
    if num_tables == 0:
        raise FontError("표가 하나도 없습니다")
    if num_tables > 4096:
        raise FontError(f"표 개수가 비현실적입니다 ({num_tables})")
    container = Container(
        format=_flavor_name(version) if instance_of_sfnt(version) else "collection",
        signature_hex=data[base:base + 4].hex(),
        file_size=len(data),
        flavor=_flavor_name(version),
    )
    if collection:
        container.collection_index, container.collection_count = collection
    for index in range(num_tables):
        record = base + 12 + 16 * index
        need(data, record, 16, f"표 {index} 디렉터리")
        name = tag(data, record)
        checksum = u32(data, record + 4)
        offset = u32(data, record + 8)
        length = u32(data, record + 12)
        if offset + length > len(data):
            container.damage.append(
                f"{name}: 표가 파일 끝을 넘습니다 (offset {offset} + {length} > {len(data)})"
            )
            continue
        container.tables[name] = data[offset:offset + length]
        container.entries[name] = TableEntry(name, length, length, offset, checksum)
    return container


def instance_of_sfnt(version: str) -> bool:
    return version in (SFNT_TRUETYPE, SFNT_CFF, SFNT_APPLE)


def _read_woff(data: bytes) -> Container:
    need(data, 0, 44, "WOFF 헤더")
    flavor = data[4:8].decode("latin-1")
    length = u32(data, 8)
    num_tables = u16(data, 12)
    total_sfnt_size = u32(data, 16)
    container = Container(
        format="woff",
        signature_hex=data[:4].hex(),
        file_size=len(data),
        flavor=_flavor_name(flavor),
        total_sfnt_size=total_sfnt_size,
    )
    if length != len(data):
        container.damage.append(f"헤더의 길이({length})와 파일 크기({len(data)})가 다릅니다")
    for index in range(num_tables):
        record = 44 + 20 * index
        need(data, record, 20, f"WOFF 표 {index}")
        name = tag(data, record)
        offset = u32(data, record + 4)
        comp_length = u32(data, record + 8)
        orig_length = u32(data, record + 12)
        checksum = u32(data, record + 16)
        if offset + comp_length > len(data):
            container.damage.append(f"{name}: 압축 데이터가 파일 끝을 넘습니다")
            continue
        raw = data[offset:offset + comp_length]
        if comp_length == orig_length:
            body = raw
        else:
            try:
                body = zlib.decompress(raw)
            except zlib.error as exc:
                container.damage.append(f"{name}: zlib 해제 실패 ({exc})")
                continue
        if len(body) != orig_length:
            container.damage.append(
                f"{name}: 해제 길이 {len(body)} != 표 길이 {orig_length}")
        container.tables[name] = body
        container.entries[name] = TableEntry(name, orig_length, orig_length, offset, checksum)
    return container


def _read_woff2(data: bytes) -> Container:
    need(data, 0, 48, "WOFF2 헤더")
    flavor = data[4:8].decode("latin-1")
    length = u32(data, 8)
    num_tables = u16(data, 12)
    total_sfnt_size = u32(data, 16)
    total_compressed = u32(data, 20)
    container = Container(
        format="woff2",
        signature_hex=data[:4].hex(),
        file_size=len(data),
        flavor=_flavor_name(flavor),
        total_sfnt_size=total_sfnt_size,
    )
    if length != len(data):
        container.damage.append(f"헤더의 길이({length})와 파일 크기({len(data)})가 다릅니다")
    offset = 48
    planned: list[tuple[str, int, int | None, bool]] = []
    for index in range(num_tables):
        flags = data[offset] if offset < len(data) else 0
        need(data, offset, 1, f"WOFF2 표 {index} 플래그")
        tag_index = flags & 0x3F
        transform_version = flags >> 6
        offset += 1
        if tag_index == 63:
            name = tag(data, offset)
            offset += 4
        elif tag_index < len(WOFF2_TAGS):
            name = WOFF2_TAGS[tag_index]
        else:
            raise FontError(f"WOFF2 태그 색인 {tag_index} 이 범위를 벗어났습니다")
        orig_length, offset = base128(data, offset)
        transformed = (name in ("glyf", "loca") and transform_version == 0) or (
            name == "hmtx" and transform_version == 1)
        transform_length = None
        if transformed:
            transform_length, offset = base128(data, offset)
        planned.append((name, orig_length, transform_length, transformed))
    need(data, offset, total_compressed, "WOFF2 압축 데이터")
    try:
        import brotli
    except ImportError as exc:  # pragma: no cover - 선택 의존성
        raise FontError(
            "WOFF2 를 풀려면 brotli 가 필요합니다 (pip install brotli)") from exc
    try:
        stream = brotli.decompress(data[offset:offset + total_compressed])
    except Exception as exc:
        raise FontError(f"WOFF2 brotli 해제 실패: {exc}") from exc
    cursor = 0
    for name, orig_length, transform_length, transformed in planned:
        size = transform_length if transform_length is not None else orig_length
        if cursor + size > len(stream):
            container.damage.append(f"{name}: 풀린 스트림이 짧습니다")
            break
        body = stream[cursor:cursor + size]
        cursor += size
        if transformed:
            container.transformed = container.transformed + (name,)
            # 변형된 glyf/loca 는 여기서 풀지 않는다. 길이만 기록하고 내용은 비워 둔다.
            container.entries[name] = TableEntry(
                name, orig_length, orig_length, 0, 0, transformed=True)
            continue
        container.tables[name] = body
        container.entries[name] = TableEntry(name, len(body), orig_length, 0, 0)
    return container


def read_container(data: bytes, collection_index: int = 0) -> Container:
    """앞 네 바이트로 용기를 알아내고 표를 꺼낸다."""
    if len(data) < 4:
        raise FontError(f"파일이 너무 짧습니다 ({len(data)}바이트)")
    signature = data[:4].decode("latin-1")
    if signature == SFNT_COLLECTION:
        need(data, 0, 12, "TTC 헤더")
        count = u32(data, 8)
        if count == 0 or count > 64:
            raise FontError(f"컬렉션 폰트 수가 이상합니다 ({count})")
        if collection_index >= count:
            raise FontError(f"컬렉션 색인 {collection_index} 이 범위를 벗어났습니다 (총 {count})")
        need(data, 12 + 4 * count, 0, "TTC 오프셋")
        base = u32(data, 12 + 4 * collection_index)
        container = _read_sfnt(data, base, (collection_index, count))
        container.format = "collection"
        return container
    if instance_of_sfnt(signature):
        return _read_sfnt(data)
    if signature == WOFF1:
        return _read_woff(data)
    if signature == WOFF2:
        return _read_woff2(data)
    raise FontError(
        "폰트 용기를 알 수 없습니다 (앞 4바이트 "
        f"{data[:4].hex()} — TTF·OTF·TTC·WOFF·WOFF2 만 읽습니다)"
    )


def read_file(path, collection_index: int = 0) -> Container:
    from pathlib import Path

    file_path = Path(path)
    return read_container(file_path.read_bytes(), collection_index)


def missing_required(container: Container) -> list[str]:
    return [name for name in REQUIRED_TABLES if name not in container.tables]
