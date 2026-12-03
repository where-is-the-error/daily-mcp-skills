"""공개 사진으로 실측한다 — 파일은 저장소에 넣지 않고, 잰 숫자만 남긴다.

위키미디어 공용(Commons)에서 'EXIF 가 붙은 사진'이 모인 분류를 골라 원본을 내려받아
  · 무엇이 들었는지 (위치·사람·기기·썸네일)
  · 그냥 지우면 남는 것 (EXIF 만 지우는 흔한 방법)
  · 이 도구로 지운 뒤 (남은 필드 0 · 픽셀 동일)
을 잰다. 내려받은 파일은 임시 폴더에서 쓰고 지운다.

    python3 tools/corpus_probe.py --limit 24
    python3 tools/corpus_probe.py --limit 4 --keep   # 파일을 남겨 눈으로 확인
"""

from __future__ import annotations

import argparse
import json
import shutil
import statistics
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from photo_guard import model, strip  # noqa: E402
from photo_guard.audit import audit  # noqa: E402
from photo_guard import jpeg as jpegmod  # noqa: E402

API = "https://commons.wikimedia.org/w/api.php"
UA = "photo-guard-corpus-probe/0.1 (metadata research; contact: local)"

CATEGORIES = [
    "Category:Taken with iPhone 13",
    "Category:Taken with iPhone 13 Mini",
    "Category:Taken with Samsung Galaxy S23",
    "Category:Taken with Canon EOS 5D Mark IV",
]


def _get(url: str, timeout: int = 40) -> bytes:
    """429 를 만나면 기다렸다 다시 — 위키미디어는 초당 요청을 제한한다."""
    delay = 3.0
    for attempt in range(4):
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as exc:
            if exc.code != 429 or attempt == 3:
                raise
            time.sleep(delay)
            delay *= 2
    raise RuntimeError("unreachable")


def api(params: dict):
    params = dict(params, maxlag="5")
    url = API + "?" + urllib.parse.urlencode(params)
    return json.loads(_get(url))


def list_files(category: str, limit: int) -> list[str]:
    data = api({"action": "query", "list": "categorymembers", "cmtitle": category,
                "cmtype": "file", "cmlimit": str(min(limit * 3, 50)), "format": "json"})
    return [m["title"] for m in data.get("query", {}).get("categorymembers", [])]


def file_info(titles: list[str]) -> list[dict]:
    out: list[dict] = []
    for i in range(0, len(titles), 20):
        chunk = titles[i:i + 20]
        data = api({"action": "query", "titles": "|".join(chunk), "prop": "imageinfo",
                    "iiprop": "url|size|mime|extmetadata", "format": "json"})
        for page in data.get("query", {}).get("pages", {}).values():
            info = (page.get("imageinfo") or [{}])[0]
            if not info.get("url"):
                continue
            meta = info.get("extmetadata", {})
            out.append({
                "title": page.get("title", ""),
                "url": info["url"],
                "size": info.get("size", 0),
                "mime": info.get("mime", ""),
                "license": (meta.get("LicenseShortName", {}) or {}).get("value", ""),
            })
    return out


def download(url: str, dest: Path) -> bool:
    try:
        data = _get(url, timeout=90)
    except Exception:
        return False
    if not data:
        return False
    dest.write_bytes(data)
    time.sleep(0.8)
    return True


def naive_exif_only(photo) -> str:
    """EXIF 칸만 지운 파일을 만들어, 남은 위치 출처를 돌려준다 (파일은 쓰지 않음)."""
    if photo.fmt != "JPEG" or photo.jpeg is None:
        return ""
    segs = [s for s in photo.jpeg.segments if s.label() != "EXIF"]
    out = bytearray(b"\xFF\xD8")
    for seg in segs:
        if seg.marker == jpegmod.SOS:
            continue
        if seg.marker in jpegmod.STANDALONE:
            out += bytes([0xFF, seg.marker])
        else:
            out += bytes([0xFF, seg.marker]) + (len(seg.payload) + 2).to_bytes(2, "big") + seg.payload
    out += photo.jpeg.tail
    path = Path(tempfile.mkdtemp()) / "exif-only.jpg"
    path.write_bytes(bytes(out))
    try:
        after = model.load(path)
        return "+".join(after.gps_sources())
    finally:
        shutil.rmtree(path.parent, ignore_errors=True)


def probe_one(item: dict, workdir: Path, local: Path | None = None) -> dict | None:
    if local is not None:
        path = local
        name = local.name
    else:
        name = "f_%03d%s" % (abs(hash(item["title"])) % 1000, Path(item["url"]).suffix.lower() or ".jpg")
        path = workdir / name
        if not download(item["url"], path):
            return None
    try:
        photo = model.load(path)
    except model.PhotoError:
        if local is None:
            path.unlink(missing_ok=True)
        return None
    a = audit(photo)
    loc = photo.location()
    thumb = photo.thumbnail()
    row = {
        "title": item.get("title") or name, "license": item.get("license", ""), "bytes": photo.size,
        "fmt": photo.fmt, "width": photo.width, "height": photo.height,
        "fields": photo.field_count(), "score": a.score, "verdict": a.verdict,
        "blocks": a.counts()["block"], "warns": a.counts()["warn"],
        "gps": bool(loc), "gps_sources": photo.gps_sources(),
        "gps_xmp_only": bool(loc and not photo.gps_sources().count("EXIF") and photo.gps_sources()),
        "maker": photo.maker(), "serial": bool(photo.serials()),
        "owner": bool(photo.people()), "thumbnail": len(thumb) if thumb else 0,
        "thumb_differs": "thumbnail-differs" in a.triggered(),
        "meta_bytes": sum(sz for nm, sz in photo.inventory()
                          if nm in ("EXIF", "XMP", "XMP-EXT", "IPTC", "COM", "APP12", "Ducky", "ICC")),
        "naive_exif_only_gps": "",
    }
    if photo.fmt == "JPEG":
        row["naive_exif_only_gps"] = naive_exif_only(photo)
    out = workdir / ("clean_" + Path(name).stem + ".jpg")
    t0 = time.perf_counter()
    try:
        result = strip.apply(photo, out)
    except model.PhotoError as exc:
        row["error"] = str(exc)
        return row
    row["strip_ms"] = round((time.perf_counter() - t0) * 1000)
    row["after_fields"] = result.after.field_count()
    row["after_gps"] = bool(result.after.location())
    row["pixels_same"] = result.pixel_same
    row["reencoded"] = result.reencoded
    row["after_bytes"] = result.written
    row["removed_bytes"] = result.removed_bytes
    out.unlink(missing_ok=True)
    if local is None:
        path.unlink(missing_ok=True)
    return row


def summarize(rows: list[dict], label: str) -> dict:
    ok = [r for r in rows if "error" not in r and "after_fields" in r]
    gps = [r for r in ok if r["gps"]]
    xmp = [r for r in ok if "XMP" in r["gps_sources"] or "XMP-EXT" in r["gps_sources"]]
    naive_left = [r for r in ok if r["naive_exif_only_gps"]]
    thumbs = [r for r in ok if r["thumbnail"] > 0]
    differs = [r for r in ok if r["thumb_differs"]]
    serials = [r for r in ok if r["serial"]]
    owners = [r for r in ok if r["owner"]]
    pixel_same = [r for r in ok if r["pixels_same"]]
    reenc = [r for r in ok if r["reencoded"]]
    fields = [r["fields"] for r in ok]
    after = [r["after_fields"] for r in ok]
    mb = [r["meta_bytes"] for r in ok]
    ms = [r["strip_ms"] for r in ok if "strip_ms" in r]
    print()
    print(f"## {label} — {len(ok)}장")
    print(f"  위경도 있음             {len(gps):3}/{len(ok)}")
    print(f"  XMP·확장 XMP 에도 좌표  {len(xmp):3}/{len(ok)}")
    print(f"  EXIF 만 지우면 남는 GPS {len(naive_left):3}/{len(ok)}")
    print(f"  EXIF 썸네일             {len(thumbs):3}/{len(ok)}  (본 사진과 다른 장면 {len(differs)})")
    print(f"  기기 일련번호           {len(serials):3}/{len(ok)}")
    print(f"  이름·저작자             {len(owners):3}/{len(ok)}")
    print(f"  메타데이터 평균         {statistics.mean(mb):,.0f}B (최대 {max(mb) if mb else 0:,}B)")
    print(f"  필드 합계               {sum(fields):,} → 지운 뒤 {sum(after):,}")
    print(f"  픽셀 동일               {len(pixel_same):3}/{len(ok)}  (회전 보정 재인코딩 {len(reenc)})")
    if ms:
        print(f"  지우기 평균             {statistics.mean(ms):,.0f}ms (최대 {max(ms):,}ms)")
    print(f"  남은 필드 0 인 사진      {sum(1 for a in after if a == 0)}/{len(ok)}")
    return {"rows": ok, "gps": len(gps), "xmp": len(xmp), "naive_left": len(naive_left),
            "thumbs": len(thumbs), "differs": len(differs), "serials": len(serials),
            "owners": len(owners), "pixel_same": len(pixel_same), "fields": sum(fields),
            "after": sum(after), "zero": sum(1 for a in after if a == 0)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=24)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--json", default="")
    ap.add_argument("--dir", default="", help="로컬 공개 표본 폴더 (*.jpg)")
    ap.add_argument("--commons", action="store_true", help="위키미디어 공용에서 내려받아 잰다")
    args = ap.parse_args(argv)

    workdir = Path(tempfile.mkdtemp(prefix="photo-guard-corpus-"))
    rows: list[dict] = []
    label = ""
    try:
        if args.dir:
            files = sorted(Path(args.dir).rglob("*.jpg"))[: args.limit]
            label = f"공개 EXIF 표본 {Path(args.dir).name}"
            print(f"{label} — {len(files)}장")
            for i, path in enumerate(files, 1):
                row = probe_one({"title": path.name}, workdir, local=path)
                if row:
                    rows.append(row)
                    print(f"  [{i}/{len(files)}] {row['fmt']:4} {row['fields']:3}필드 "
                          f"gps={'Y' if row['gps'] else '-'} {row['verdict']:2} "
                          f"{row['width']}×{row['height']} {row['title'][:44]}")
        else:
            titles: list[str] = []
            per = max(2, args.limit // len(CATEGORIES))
            for cat in CATEGORIES:
                for title in list_files(cat, per):
                    time.sleep(1.2)
                    if title not in titles:
                        titles.append(title)
            infos = [i for i in file_info(titles) if 0 < i["size"] < 9_000_000]
            infos.sort(key=lambda i: i["size"])
            picked = infos[: args.limit]
            label = "위키미디어 공용"
            print(f"분류 {len(CATEGORIES)}종에서 후보 {len(titles)}장 → 받을 {len(picked)}장 (9MB 미만)")
            for i, item in enumerate(picked, 1):
                row = probe_one(item, workdir)
                if row:
                    rows.append(row)
                    print(f"  [{i}/{len(picked)}] {row['fmt']:4} {row['fields']:3}필드 "
                          f"gps={'Y' if row['gps'] else '-'} {row['verdict']:2} "
                          f"{row['width']}×{row['height']} {row['title'][:44]}")
    finally:
        if not args.keep:
            shutil.rmtree(workdir, ignore_errors=True)
        else:
            print(f"파일 보관: {workdir}")

    summarize(rows, label)

    if args.json:
        Path(args.json).write_text(json.dumps(rows, ensure_ascii=False, indent=2))
        print(f"JSON: {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
