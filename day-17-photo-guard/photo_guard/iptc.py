"""IPTC(APP13 Photoshop 8BIM) 읽기 — 사진 밖에 적힌 '어디서·누가'.

신문사·사진 agency 사진은 IPTC IIM 에 도시·장소·촬영자·저작권을 적는다. EXIF 와
XMP 와 또 다른 그릇이라, 앞의 둘만 지우면 여기에 남는다. 8BIM 자원 id 0x0404 가
IPTC-NAA 레코드이고, 레코드는 `0x1C record dataset length(2) value` 로 이어진다.
값이 32767바이트를 넘으면 길이 필드가 4바이트로 늘어난다(확장 길이).
"""

from __future__ import annotations

from dataclasses import dataclass, field

PHOTOSHOP_HEADER = b"Photoshop 3.0\x00"

DATASETS = {
    (1, 90): "CodedCharacterSet",
    (2, 5): "ObjectName",
    (2, 15): "Category",
    (2, 25): "Keywords",
    (2, 40): "SpecialInstructions",
    (2, 55): "DateCreated",
    (2, 60): "TimeCreated",
    (2, 80): "By-line",
    (2, 85): "By-lineTitle",
    (2, 90): "City",
    (2, 92): "SubLocation",
    (2, 95): "ProvinceState",
    (2, 100): "CountryCode",
    (2, 101): "CountryName",
    (2, 103): "TransmissionReference",
    (2, 105): "Headline",
    (2, 110): "Credit",
    (2, 115): "Source",
    (2, 116): "CopyrightNotice",
    (2, 118): "Contact",
    (2, 120): "CaptionAbstract",
    (2, 122): "WriterEditor",
}

SENSITIVE = {"City", "SubLocation", "ProvinceState", "CountryName", "CountryCode",
             "By-line", "CopyrightNotice", "Credit", "Contact", "CaptionAbstract",
             "ObjectName", "Headline", "SpecialInstructions"}


@dataclass
class IptcData:
    records: dict[str, str] = field(default_factory=dict)
    keywords: list[str] = field(default_factory=list)
    resources: list[int] = field(default_factory=list)
    parsed: bool = True
    error: str = ""

    def get(self, name: str) -> str:
        return self.records.get(name, "")

    def sensitive(self) -> dict[str, str]:
        return {k: v for k, v in self.records.items() if k in SENSITIVE and v}


def _read_8bim(data: bytes) -> list[tuple[int, bytes]]:
    """8BIM 자원 목록 (id, 데이터). 이름은 건너뛴다(패딩 포함)."""
    out: list[tuple[int, bytes]] = []
    pos = 0
    n = len(data)
    while pos + 12 <= n:
        if data[pos:pos + 4] != b"8BIM":
            nxt = data.find(b"8BIM", pos + 1)
            if nxt < 0:
                break
            pos = nxt
            continue
        res_id = int.from_bytes(data[pos + 4:pos + 6], "big")
        # Pascal 문자열 이름: 1바이트 길이 + 내용, 짝수 패딩
        name_len = data[pos + 6]
        name_field = 1 + name_len
        if name_field % 2:
            name_field += 1
        size_off = pos + 6 + name_field
        if size_off + 4 > n:
            break
        size = int.from_bytes(data[size_off:size_off + 4], "big")
        body_off = size_off + 4
        if body_off + size > n:
            size = max(0, n - body_off)
        out.append((res_id, data[body_off:body_off + size]))
        pos = body_off + size
        if pos % 2:
            pos += 1
    return out


def _decode(value: bytes, utf8: bool) -> str:
    order = ("utf-8", "cp949", "cp1252", "latin-1") if utf8 else ("utf-8", "cp949", "cp1252", "latin-1")
    for enc in order:
        try:
            return value.decode(enc).strip("\x00 ")
        except UnicodeDecodeError:
            continue
    return value.hex()


def parse_iim(data: bytes) -> IptcData:
    out = IptcData(parsed=True)
    pos = 0
    utf8 = False
    n = len(data)
    while pos + 5 <= n:
        if data[pos] != 0x1C:
            nxt = data.find(b"\x1c", pos + 1)
            if nxt < 0:
                break
            pos = nxt
            continue
        record = data[pos + 1]
        dataset = data[pos + 2]
        length = int.from_bytes(data[pos + 3:pos + 5], "big")
        body_off = pos + 5
        if length & 0x8000:
            extra = length & 0x7FFF
            if body_off + extra > n:
                break
            length = int.from_bytes(data[body_off:body_off + extra], "big")
            body_off += extra
        if body_off + length > n:
            break  # 잘린 레코드 — 여기서 멈춘다(남은 바이트를 값으로 쓰지 않는다)
        value = data[body_off:body_off + length]
        pos = body_off + length
        if (record, dataset) == (1, 90):
            if value.startswith(b"\x1b%G"):
                utf8 = True
            continue
        name = DATASETS.get((record, dataset))
        if name is None:
            continue
        text = _decode(value, utf8)
        if name == "Keywords":
            out.keywords.append(text)
        else:
            out.records[name] = text
    return out


def parse_app13(payload: bytes) -> IptcData | None:
    """JPEG APP13 페이로드에서 IPTC 를 꺼낸다. IPTC 자원이 없으면 None."""
    if not payload.startswith(PHOTOSHOP_HEADER):
        return None
    resources = _read_8bim(payload[len(PHOTOSHOP_HEADER):])
    found = None
    ids = [r[0] for r in resources]
    for res_id, body in resources:
        if res_id == 0x0404:
            found = parse_iim(body)
            break
    if found is None:
        found = IptcData(parsed=True)
    found.resources = ids
    return found
