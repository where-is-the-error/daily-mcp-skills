"""GPX 읽기 — 1.0 과 1.1, 이름공간은 걷어내고 로컬 이름으로만 본다.

원칙 셋:
1. **읽지 못한 것은 통과가 아니라 보류다.** 파싱이 실패하면 `parse_error` 를 남기고
   점수 계산에서 막음으로 다룬다.
2. **DOCTYPE 은 읽지 않는다.** 내부 엔티티를 여러 겹 펼치는 파일(billion laughs)은
   크기 제한만으로는 막을 수 없다. 발견하면 파싱 전에 멈추고 그 사실을 말한다.
3. **모르는 태그는 버리지 않고 이름만 모아 둔다.** `extensions` 안에 무엇이 들었는지가
   곧 이 파일이 무엇을 말하는지다(심박·기기 일련번호·정확도).

값은 모두 문자열로 보관하고, 숫자·시각 변환은 읽는 쪽에서 한다. 원본 XML 은
다시 쓰지 않는다 — 고칠 때는 이 모델에서 새 GPX 를 만든다(`scrub.py`).
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

from .model import GpxFile, Point, Segment, Track, Waypoint

MAX_BYTES = 64 * 1024 * 1024
MAX_POINTS = 2_000_000

_BOM = b"\xef\xbb\xbf"
_DOCTYPE = re.compile(rb"<!DOCTYPE", re.IGNORECASE)
_TIME = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})(\.\d+)?(Z|[+-]\d{2}:?\d{2})?$")


def local(tag: str) -> str:
    """`{ns}trkpt` → `trkpt`."""
    return tag.rsplit("}", 1)[-1]


def parse_time(value: str | None) -> tuple[datetime | None, bool]:
    """ISO 8601 → (시각, 시간대가 적혀 있었나).

    시간대가 없으면 UTC 로 읽고 **그 사실을 돌려준다**(`time-naive` 규칙이 쓴다).
    """
    if not value:
        return None, True
    text = value.strip()
    match = _TIME.match(text)
    if not match:
        return None, True
    year, month, day, hour, minute, second, frac, zone = match.groups()
    micro = 0
    if frac:
        micro = int(round(float(frac) * 1_000_000))
    try:
        stamp = datetime(int(year), int(month), int(day), int(hour), int(minute),
                         min(59, int(second)), min(999_999, micro))
    except ValueError:
        return None, True
    if zone is None:
        return stamp.replace(tzinfo=timezone.utc), False
    if zone == "Z":
        return stamp.replace(tzinfo=timezone.utc), True
    sign = 1 if zone[0] == "+" else -1
    digits = zone[1:].replace(":", "")
    offset_minutes = sign * (int(digits[:2]) * 60 + int(digits[2:4]))
    from datetime import timedelta

    return stamp.replace(tzinfo=timezone(timedelta(minutes=offset_minutes))), True


def _float(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        out = float(value.strip())
    except (TypeError, ValueError):
        return None
    if out != out or out in (float("inf"), float("-inf")):
        return None
    return out


def _text(element) -> str:
    return (element.text or "").strip() if element is not None else ""


def _child_text(element, name: str) -> str:
    if element is None:
        return ""
    for child in element:
        if local(child.tag) == name:
            return _text(child)
    return ""


def collect_extensions(element, prefix: str = "", out: dict[str, str] | None = None,
                       depth: int = 0) -> dict[str, str]:
    """`<extensions>` 안의 잎 태그를 `부모/자식` 이름으로 모은다. 값은 80자까지만."""
    if out is None:
        out = {}
    if element is None or depth > 6:
        return out
    for child in element:
        name = local(child.tag)
        key = f"{prefix}{name}"
        kids = list(child)
        if kids:
            collect_extensions(child, key + "/", out, depth + 1)
        else:
            value = _text(child)
            if value:
                out[key] = value[:80]
            else:
                out.setdefault(key, "")
    return out


def _point(element, seg: int, index: int, bad: list[str]) -> Point | None:
    lat = _float(element.get("lat"))
    lon = _float(element.get("lon"))
    if lat is None or lon is None:
        bad.append("좌표 없음")
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        bad.append(f"좌표 범위 밖 {lat},{lon}")
        return None
    ele = None
    stamp = None
    naive = False
    ext: dict[str, str] = {}
    for child in element:
        name = local(child.tag)
        if name == "ele":
            ele = _float(_text(child))
        elif name == "time":
            stamp, naive = parse_time(_text(child))
        elif name == "extensions":
            ext.update(collect_extensions(child))
        elif name in ("hdop", "vdop", "pdop", "sat", "fix", "course", "speed"):
            ext[name] = _text(child)
    return Point(lat=lat, lon=lon, ele=ele, time=stamp, seg=seg, index=index, ext=ext,
                 naive_time=bool(stamp) and not naive)


def parse_bytes(data: bytes, path: str = "<memory>") -> GpxFile:
    """바이트 → GpxFile. 실패해도 예외를 던지지 않고 `parse_error` 에 담는다."""
    gpx = GpxFile(path=path, size=len(data))
    if data.startswith(_BOM):
        gpx.has_bom = True
        data = data[len(_BOM):]
    head = data[:4096]
    if _DOCTYPE.search(head):
        gpx.doctype = True
        gpx.parse_error = "DOCTYPE 선언이 있어 읽지 않았습니다(엔티티 확장 공격 방지)"
        return gpx
    try:
        root = ET.fromstring(data)
    except (ET.ParseError, ValueError) as exc:
        # 인코딩 선언과 실제 바이트가 다르면 ElementTree 가 먼저 죽는다 — 다시 시도한다.
        # 이때 선언까지 지운다(str 에 multi-byte 인코딩 선언이 남으면 또 거부된다).
        try:
            text = data.decode("utf-8", errors="replace")
            text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text)
            root = ET.fromstring(text)
            gpx.notes.append("인코딩을 UTF-8 로 다시 읽었습니다")
        except (ET.ParseError, ValueError):
            gpx.parse_error = f"XML 을 읽지 못했습니다: {exc}"
            return gpx
    if local(root.tag) != "gpx":
        gpx.parse_error = f"루트가 <gpx> 가 아닙니다: <{local(root.tag)}>"
        return gpx
    gpx.version = root.get("version", "")
    gpx.creator = root.get("creator", "")
    gpx.encoding = "BOM" if gpx.has_bom else ""

    bad: list[str] = []
    total = 0
    seg_counter = 0  # 파일 전체에서 구간 번호는 겹치지 않는다(트랙이 달라도)
    for child in root:
        name = local(child.tag)
        if name == "metadata":
            for field in child:
                key = local(field.tag)
                if key == "author":
                    gpx.metadata["author_name"] = _child_text(field, "name")
                    gpx.metadata["author_email"] = _child_text(field, "email")
                    for link in field:
                        if local(link.tag) == "link":
                            gpx.metadata["author_link"] = link.get("href", "")
                elif key == "link":
                    gpx.metadata["link"] = field.get("href", "")
                elif key == "bounds":
                    gpx.metadata["bounds"] = (
                        f"{field.get('minlat')},{field.get('minlon')} "
                        f"{field.get('maxlat')},{field.get('maxlon')}")
                else:
                    value = _text(field)
                    if value:
                        gpx.metadata[key] = value
        elif name == "author":  # GPX 1.0
            gpx.metadata["author_name"] = _child_text(child, "name")
            gpx.metadata["author_email"] = _child_text(child, "email")
        elif name in ("name", "desc", "keywords", "time", "url", "urlname", "copyright"):
            value = child.get("href", "") if name == "url" else _text(child)
            if value:
                gpx.metadata[name] = value
        elif name == "extensions":
            gpx.extensions = collect_extensions(child)
        elif name == "trk":
            track = Track(
                name=_child_text(child, "name"),
                desc=_child_text(child, "desc"),
                cmt=_child_text(child, "cmt"),
                type=_child_text(child, "type"),
                src=_child_text(child, "src"),
                number=_child_text(child, "number"),
            )
            for part in child:
                part_name = local(part.tag)
                if part_name == "extensions":
                    track.extensions = collect_extensions(part)
                elif part_name == "trkseg":
                    segment = Segment()
                    for item in part:
                        if local(item.tag) != "trkpt":
                            continue
                        total += 1
                        if total > MAX_POINTS:
                            gpx.parse_error = f"점이 {MAX_POINTS:,}개를 넘어 멈췄습니다"
                            return gpx
                        point = _point(item, seg_counter, total - 1, bad)
                        if point is not None:
                            segment.points.append(point)
                    track.segments.append(segment)
                    seg_counter += 1
            gpx.tracks.append(track)
        elif name == "rte":
            route: list[Point] = []
            for item in child:
                if local(item.tag) == "rtept":
                    point = _point(item, 0, len(route), bad)
                    if point is not None:
                        route.append(point)
            gpx.routes.append(route)
        elif name == "wpt":
            lat, lon = _float(child.get("lat")), _float(child.get("lon"))
            if lat is None or lon is None:
                bad.append("웨이포인트 좌표 없음")
                continue
            stamp = None
            for item in child:
                if local(item.tag) == "time":
                    stamp, _ = parse_time(_text(item))
            gpx.waypoints.append(Waypoint(
                lat=lat, lon=lon,
                name=_child_text(child, "name"),
                desc=_child_text(child, "desc"),
                cmt=_child_text(child, "cmt"),
                sym=_child_text(child, "sym"),
                type=_child_text(child, "type"),
                time=stamp,
            ))
        # 그 밖의 태그는 무시하되, 루트 확장은 모아 둔다.

    gpx.bad_points = len(bad)
    if bad:
        gpx.notes.append("; ".join(sorted(set(bad))[:3]))
    return gpx


def parse_file(path: str | Path) -> GpxFile:
    target = Path(path)
    size = target.stat().st_size
    if size > MAX_BYTES:
        gpx = GpxFile(path=str(target), size=size)
        gpx.parse_error = f"파일이 {size / 1024 / 1024:.1f}MB 로 너무 큽니다(상한 64MB)"
        return gpx
    return parse_bytes(target.read_bytes(), path=str(target))
