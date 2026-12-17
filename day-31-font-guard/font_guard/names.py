"""name 표 — 이 폰트가 자기를 무엇이라고 부르는지.

패밀리 이름은 CSS 와 맞춰야 하고, 저작권·라이선스 문장은 **폰트 파일 안에만** 있다.
그래서 이름은 "있으면 좋은 것"이 아니라 판정의 근거다.

같은 이름 ID 에 여러 언어가 있으면 **영어(0x409) → 한국어(0x412) → 기타 Windows →
유니코드 플랫폼 → Mac** 순으로 고른다. 고른 언어도 함께 돌려주어, 화면에 적힌 이름이
어느 언어였는지 숨기지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass

from .binary import FontError, need, u16

NAME_IDS = {
    0: "copyright",
    1: "family",
    2: "subfamily",
    3: "unique_id",
    4: "full_name",
    5: "version",
    6: "postscript_name",
    7: "trademark",
    8: "manufacturer",
    9: "designer",
    10: "description",
    11: "vendor_url",
    12: "designer_url",
    13: "license",
    14: "license_url",
    16: "family_typographic",
    17: "subfamily_typographic",
}

LANGUAGE_NAMES = {
    0x409: "en",
    0x412: "ko",
    0x411: "ja",
    0x804: "zh-Hans",
    0x404: "zh-Hant",
}


@dataclass
class NameRecord:
    name_id: int
    platform: int
    encoding: int
    language: int
    text: str

    @property
    def language_tag(self) -> str:
        if self.platform == 3:
            return LANGUAGE_NAMES.get(self.language, f"0x{self.language:04x}")
        if self.platform == 1:
            return {0: "en", 1: "fr", 2: "de", 3: "it", 11: "ja", 23: "ko"}.get(
                self.language, f"mac:{self.language}")
        return "und"


@dataclass
class Names:
    records: list[NameRecord]

    def all(self, name_id: int) -> list[NameRecord]:
        return [record for record in self.records if record.name_id == name_id]

    def get(self, name_id: int, empty_as_none: bool = True) -> NameRecord | None:
        candidates = self.all(name_id)
        if not candidates:
            return None
        best = max(candidates, key=_preference)
        if empty_as_none and not best.text.strip():
            return None
        return best

    def text(self, name_id: int) -> str | None:
        record = self.get(name_id)
        return record.text if record else None

    def detail(self, name_id: int) -> dict | None:
        record = self.get(name_id)
        if not record:
            return None
        return {"text": record.text, "language": record.language_tag,
                "platform": record.platform}

    @property
    def family(self) -> str | None:
        return self.text(16) or self.text(1)

    @property
    def subfamily(self) -> str | None:
        return self.text(17) or self.text(2)


def _preference(record: NameRecord) -> tuple[int, int]:
    if record.platform == 3:
        language = {0x409: 100, 0x412: 95}.get(record.language, 80)
        return (language, len(record.text))
    if record.platform == 0:
        return (70, len(record.text))
    if record.platform == 1:
        return (60, len(record.text))
    return (10, len(record.text))


def _decode(platform: int, encoding: int, raw: bytes) -> str:
    if platform in (0, 3):
        for codec in ("utf-16-be", "utf-16"):
            try:
                return raw.decode(codec).replace("\x00", "").strip()
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-16-be", errors="replace").replace("\x00", "").strip()
    if platform == 1:
        for codec in ("mac_roman", "latin-1"):
            try:
                return raw.decode(codec).strip()
            except UnicodeDecodeError:
                continue
    return raw.decode("latin-1", errors="replace").strip()


def parse_name(data: bytes, max_records: int = 4096) -> Names:
    need(data, 0, 6, "name 표")
    count = u16(data, 2)
    string_offset = u16(data, 4)
    if count > max_records:
        raise FontError(f"name 레코드가 너무 많습니다 ({count})")
    need(data, 6, count * 12, "name 레코드")
    records: list[NameRecord] = []
    for index in range(count):
        base = 6 + index * 12
        platform = u16(data, base)
        encoding = u16(data, base + 2)
        language = u16(data, base + 4)
        name_id = u16(data, base + 6)
        length = u16(data, base + 8)
        offset = u16(data, base + 10)
        start = string_offset + offset
        if start + length > len(data):
            continue
        text = _decode(platform, encoding, data[start:start + length])
        records.append(NameRecord(name_id, platform, encoding, language, text))
    return Names(records)


def name_id_label(name_id: int) -> str:
    return NAME_IDS.get(name_id, f"nameID {name_id}")
