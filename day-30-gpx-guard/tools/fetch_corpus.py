#!/usr/bin/env python3
"""공개 GPX 코퍼스 내려받기 — 분석만 하고 저장소에는 넣지 않는다.

    python3 tools/fetch_corpus.py                 # work/corpus 로
    python3 tools/fetch_corpus.py --out /tmp/gpx

두 공개 저장소의 테스트·예제 파일만 쓴다(사람의 실제 계정에서 받은 것이 아니다):
- GPSBabel/gpsbabel `reference/` — 형식 변환测试용 실측 파일 (GPL-2.0 저장소, 파일은 내려받아 읽기만)
- tkrajina/gpxpy `test_files/` — 파서 시험용 파일 (MIT)

파일은 저장소에 커밋하지 않는다. `work/corpus/manifest.json` 에 URL·크기·sha256 만 남긴다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
import urllib.request
from pathlib import Path

GPSBABEL = "https://raw.githubusercontent.com/GPSBabel/gpsbabel/master/"
GPXPY = "https://raw.githubusercontent.com/tkrajina/gpxpy/master/"

GPSBABEL_FILES = [
    "reference/track/wahoo-element-bolt.gpx",
    "reference/track/vitovtt-sample.gpx",
    "reference/track/trackfilter-sdistance.gpx",
    "reference/track/trackfilter.gpx",
    "reference/track/tracks.gpx",
    "reference/track/trk_reverse_test-fwd.gpx",
    "reference/googletakeout/googletakeout.gpx",
    "reference/googletimeline/googletimeline.gpx",
    "reference/umsonstdraussen.gpx",
    "reference/dusky.gpx",
    "reference/expertgps.gpx",
    "reference/metadata.gpx",
    "reference/metadata~gpx.gpx",
    "reference/gpx-antimeridian.gpx",
    "reference/dop-test.gpx",
    "reference/track_with_dilution_errors.gpx",
    "reference/bounds-test.gpx",
    "reference/route/bend-input.gpx",
    "reference/route/route.gpx",
    "reference/qstarz_bl-1000.gpx",
    "reference/garmin_gpi.gpx",
    "reference/igc1.gpx",
    "reference/igc1_baro.gpx",
    "reference/gdb-sample.gpx",
    "reference/gdb-sample-v3-ilinks.gpx",
    "reference/lowrance-v2.gpx",
    "reference/transform-wpt.gpx",
    "reference/transform-rte.gpx",
    "reference/unicsv-local-utc.gpx",
    "reference/unicsv-utc.gpx",
    "reference/simplify_error_crosstrack.gpx",
    "reference/simplify_error_length.gpx",
    "reference/humminbird-rte-v3~gpx.gpx",
    "reference/arc-project.gpx",
    "reference/basecamp.gpx",
    "reference/gc/GC7FA4.gpx",
    "reference/gc/GCGCA8.gpx",
    "reference/gis.osm_places_free_1.gpx",
    "reference/osm-data.gpx",
    "reference/empty.gpx",
    "reference/unknowntag.gpx",
    "reference/v900_advanced_mode.gpx",
    "reference/grapheme.gpx",
    "reference/bngtest.gpx",
    "reference/grid-utm~csv.gpx",
    "reference/LineStyles.gpx",
    "reference/NegElev.~tpo.gpx",
    "reference/global.gpx",
    "reference/wptsequence.gpx",
    "reference/gpxpassthrough11.gpx",
]

GPXPY_FILES = [
    "test_files/cerknicko-jezero.gpx",
    "test_files/cerknicko-jezero-no-creator.gpx",
    "test_files/cerknicko-jezero-with-elevations-zero.gpx",
    "test_files/cerknicko-jezero-without-elevations.gpx",
    "test_files/cerknicko-without-times.gpx",
    "test_files/korita-zbevnica.gpx",
    "test_files/Mojstrovka.gpx",
    "test_files/around-visnjan-with-car.gpx",
    "test_files/brouter_with_link.gpx",
    "test_files/track-with-empty-segment.gpx",
    "test_files/track-with-extremes.gpx",
    "test_files/track-with-less-sec-time.gpx",
    "test_files/track-with-small-floats.gpx",
    "test_files/track_with_dilution_errors.gpx",
    "test_files/track_with_speed.gpx",
    "test_files/route.gpx",
    "test_files/first_and_last_elevation.gpx",
    "test_files/gpx1.0_with_all_fields.gpx",
    "test_files/gpx1.1_with_all_fields.gpx",
    "test_files/gpx1.1_with_extensions.gpx",
    "test_files/gpx1.1_with_extensions_without_namespaces.gpx",
    "test_files/gpx_with_garmin_extension.gpx",
    "test_files/custom_schema_locations.gpx",
    "test_files/default_schema_locations.gpx",
    "test_files/unicode.gpx",
    "test_files/unicode_with_bom.gpx",
    "test_files/gpx-with-node-with-comments.gpx",
]


def download(url: str, target: Path) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": "gpx-guard-corpus/1.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read()
    target.write_bytes(data)
    return {"url": url, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="work/corpus")
    parser.add_argument("--sleep", type=float, default=0.2)
    args = parser.parse_args(argv)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    manifest = []
    for prefix, files in ((GPSBABEL, GPSBABEL_FILES), (GPXPY, GPXPY_FILES)):
        for relative in files:
            name = relative.replace("/", "__")
            target = out / name
            if target.exists():
                data = target.read_bytes()
                manifest.append({"file": name, "url": prefix + relative, "bytes": len(data),
                                 "sha256": hashlib.sha256(data).hexdigest(), "cached": True})
                continue
            try:
                entry = download(prefix + relative, target)
            except Exception as exc:  # noqa: BLE001 - 내려받기 실패는 기록하고 넘어간다
                manifest.append({"file": name, "url": prefix + relative, "error": str(exc)})
                continue
            entry["file"] = name
            manifest.append(entry)
            time.sleep(args.sleep)
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                                       encoding="utf-8")
    ok = [item for item in manifest if "error" not in item]
    print(f"{len(ok)}/{len(manifest)} files · {sum(item.get('bytes', 0) for item in ok) / 1024:.0f}KB "
          f"→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
