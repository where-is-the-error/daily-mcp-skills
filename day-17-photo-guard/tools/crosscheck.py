"""우리 EXIF 읽기를 Pillow 의 독립 구현과 대조한다 — 같은 값을 다르게 읽지 않는지.

    python3 tools/crosscheck.py /path/to/photos

Pillow 는 EXIF 를 따로 구현하므로, 두 구현이 같은 사진에서 같은 기기·시각·좌표를
읽으면 읽기 자체의 오류 가능성이 줄어든다. (지우기 정확도는 이 대조로 재지 않는다.)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image  # noqa: E402

from photo_guard import model  # noqa: E402

IFD0_TAGS = {0x010F: "Make", 0x0110: "Model", 0x0112: "Orientation",
             0x0131: "Software", 0x0132: "DateTime", 0x013B: "Artist"}
EXIF_TAGS = {0x9003: "DateTimeOriginal", 0xA431: "BodySerialNumber",
             0xA430: "CameraOwnerName", 0xA434: "LensModel"}


def _norm(value) -> str:
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    if isinstance(value, (list, tuple)) and value and not isinstance(value[0], tuple):
        value = value[0]
    return str(value).strip().strip("\x00").strip()


def compare_file(path: Path) -> tuple[int, int, list[str]]:
    photo = model.load(path)
    if photo.exif is None:
        return 0, 0, []
    compared = matched = 0
    issues: list[str] = []
    try:
        with Image.open(path) as img:
            ex = img.getexif()
            exif_ifd = ex.get_ifd(0x8769) if hasattr(ex, "get_ifd") else {}
            gps_ifd = ex.get_ifd(0x8825) if hasattr(ex, "get_ifd") else {}
    except Exception:
        return 0, 0, [f"{path.name}: Pillow 가 열지 못함"]
    for tag, name in IFD0_TAGS.items():
        if tag not in ex:
            continue
        compared += 1
        if name == "Orientation":
            raw = photo.exif.get("Orientation")
            ours = raw.value[0] if raw and raw.value else 1
        else:
            ours = photo.exif.str(name)
        theirs = _norm(ex[tag])
        if _norm(ours) == theirs:
            matched += 1
        else:
            issues.append(f"{path.name}: {name} 우리='{ours}' Pillow='{theirs}'")
    for tag, name in EXIF_TAGS.items():
        if tag not in exif_ifd:
            continue
        compared += 1
        ours = photo.exif.str(name)
        theirs = _norm(exif_ifd[tag])
        if _norm(ours) == theirs:
            matched += 1
        else:
            issues.append(f"{path.name}: {name} 우리='{ours}' Pillow='{theirs}'")
    if 0x0002 in gps_ifd and 0x0004 in gps_ifd:
        import math

        def to_deg(values):
            vals = [float(v[0]) / float(v[1]) if isinstance(v, tuple) else float(v) for v in values]
            return vals[0] + vals[1] / 60 + vals[2] / 3600 if len(vals) >= 3 else vals[0]

        def _ref(tag: int) -> str:
            raw = gps_ifd.get(tag, "")
            if isinstance(raw, bytes):
                raw = raw.decode("ascii", "replace")
            return str(raw).strip("\x00 ").upper()

        try:
            lat = to_deg(gps_ifd[0x0002])
            lon = to_deg(gps_ifd[0x0004])
        except Exception as exc:
            issues.append(f"{path.name}: Pillow GPS 변환 실패 {exc}")
            return compared, matched, issues
        if math.isnan(lat) or math.isnan(lon):
            issues.append(f"{path.name}: Pillow 가 GPS 를 숫자로 읽지 못함 (대조 제외)")
            return compared, matched, issues
        if _ref(0x0001).startswith("S"):
            lat = -abs(lat)
        if _ref(0x0003).startswith("W"):
            lon = -abs(lon)
        compared += 2
        ours = photo.exif_location()
        if ours is not None and abs(ours.latitude - lat) < 1e-5:
            matched += 1
        else:
            issues.append(f"{path.name}: GPSLatitude 우리={ours.latitude if ours else None} Pillow={lat}")
        if ours is not None and abs(ours.longitude - lon) < 1e-5:
            matched += 1
        else:
            issues.append(f"{path.name}: GPSLongitude 우리={ours.longitude if ours else None} Pillow={lon}")
    return compared, matched, issues


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--limit", type=int, default=300)
    args = ap.parse_args(argv)
    files = sorted(Path(args.dir).rglob("*.jpg"))[: args.limit]
    total = matched = 0
    issues: list[str] = []
    for path in files:
        try:
            c, m, i = compare_file(path)
        except Exception as exc:
            issues.append(f"{path.name}: 읽기 실패 {exc}")
            continue
        total += c
        matched += m
        issues.extend(i)
    print(f"사진 {len(files)}장 · 대조한 값 {total:,}개 · 일치 {matched:,}개 "
          f"({(matched / total * 100) if total else 0:.1f}%) · 불일치 {len(issues)}")
    for line in issues[:20]:
        print("  ·", line)
    return 0 if not issues else 1


if __name__ == "__main__":
    raise SystemExit(main())
