"""두 존 파일의 차이 — 레코드 추가·삭제·TTL·SOA serial."""

from __future__ import annotations

from dataclasses import dataclass, field

from .zone import Zone


@dataclass
class ZoneDiff:
    base_name: str
    current_name: str
    added: list[tuple[str, str, str]] = field(default_factory=list)
    removed: list[tuple[str, str, str]] = field(default_factory=list)
    ttl_changed: list[dict] = field(default_factory=list)
    serial_before: int | None = None
    serial_after: int | None = None
    base_records: int = 0
    current_records: int = 0

    def summary_line(self) -> str:
        serial = ""
        if self.serial_before is not None or self.serial_after is not None:
            serial = f" · SOA serial {self.serial_before} → {self.serial_after}"
        return (f"{self.base_name} → {self.current_name} · 레코드 {self.base_records} → {self.current_records} · "
                f"추가 {len(self.added)} · 삭제 {len(self.removed)} · TTL 변경 {len(self.ttl_changed)}{serial}")


def _soa_serial(zone: Zone) -> int | None:
    for rec in zone.records:
        if rec.rtype == "SOA":
            return rec.data.get("serial")
    return None


def diff_zones(base: Zone, current: Zone) -> ZoneDiff:
    out = ZoneDiff(base_name=base.name, current_name=current.name,
                   base_records=len(base.records), current_records=len(current.records))
    base_map = {(r.owner, r.rtype, r.rdata_text): r for r in base.records}
    cur_map = {(r.owner, r.rtype, r.rdata_text): r for r in current.records}
    out.added = sorted(set(cur_map) - set(base_map))
    out.removed = sorted(set(base_map) - set(cur_map))
    for key in sorted(set(base_map) & set(cur_map)):
        b, c = base_map[key], cur_map[key]
        if b.ttl != c.ttl:
            out.ttl_changed.append({"owner": key[0], "type": key[1], "rdata": key[2][:60],
                                    "from": b.ttl, "to": c.ttl})
    out.serial_before = _soa_serial(base)
    out.serial_after = _soa_serial(current)
    return out
