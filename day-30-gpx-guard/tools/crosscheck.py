#!/usr/bin/env python3
"""독립 도구 대조 — 우리가 잰 값을 `gpxpy`(다른 구현, MIT)로 다시 재 본다.

    python3 tools/crosscheck.py            # work/crosscheck.json

대조하는 것:
1. 점 개수 — 두 파서가 같은 점을 세는가(정확히 같아야 한다)
2. 거리 — `length_2d()` 와 우리 haversine 합(상대 오차)
3. 오르내림 — `get_uphill_downhill()` (문턱·평활 규칙이 달라 그대로 비교하되 차이를 밝힌다)
4. 최대 속도 — `get_moving_data()` 의 max_speed
5. haversine 20,000쌍 — 두 구현의 거리 차이(미터)

gpxpy 는 이 도구의 의존성이 아니다. 대조용으로만 쓴다(`pip install gpxpy`).
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
from pathlib import Path

import gpxpy
import gpxpy.geo

from gpx_guard import geo, gpx as gpx_mod, measure


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", default="work/corpus")
    parser.add_argument("--out", default="work/crosscheck.json")
    args = parser.parse_args(argv)

    files = sorted(Path(args.corpus).glob("*.gpx"))
    rows = []
    for path in files:
        ours = gpx_mod.parse_file(path)
        if ours.parse_error:
            rows.append({"file": path.name, "skipped": ours.parse_error})
            continue
        theirs = gpxpy.parse(path.read_text(encoding="utf-8", errors="replace"))
        their_points = sum(len(segment.points) for track in theirs.tracks
                           for segment in track.segments)
        our_points = len(ours.points)
        our_distance = measure.measure(ours).distance
        their_distance = theirs.length_2d() or 0.0
        try:
            up, down = theirs.get_uphill_downhill()
        except Exception:  # noqa: BLE001 - gpxpy 가 거부하는 파일이 있다
            up = down = None
        try:
            moving = theirs.get_moving_data(stopped_speed_threshold=0.5)
            their_max = moving.max_speed
            their_moving = moving.moving_time
        except Exception:  # noqa: BLE001
            their_max = their_moving = None
        ours_m = measure.measure(ours)
        clean_speeds = [pair.speed for pair in measure.pairs(ours.points)
                        if pair.speed is not None and pair.speed <= 25.0]
        rows.append({
            "file": path.name,
            "max_speed_clean": round(max(clean_speeds), 3) if clean_speeds else None,
            "points_ours": our_points,
            "points_gpxpy": their_points,
            "points_match": our_points == their_points,
            "distance_ours": round(our_distance, 2),
            "distance_gpxpy": round(their_distance, 2),
            "distance_rel_diff": (abs(our_distance - their_distance) / their_distance
                                  if their_distance else None),
            "up_ours": round(ours_m.climb, 1) if ours_m.climb is not None else None,
            "up_raw_ours": round(ours_m.climb_raw, 1) if ours_m.climb_raw is not None else None,
            "up_gpxpy": round(up, 1) if up is not None else None,
            "max_speed_ours": round(ours_m.max_speed, 3) if ours_m.max_speed else None,
            "max_speed_gpxpy": round(their_max, 3) if their_max else None,
            "moving_ours": round(ours_m.moving_time, 1) if ours_m.moving_time is not None else None,
            "moving_gpxpy": round(their_moving, 1) if their_moving is not None else None,
        })

    measured = [row for row in rows if "skipped" not in row]
    points_ok = sum(1 for row in measured if row["points_match"])
    diffs = [row["distance_rel_diff"] for row in measured if row["distance_rel_diff"] is not None]
    close = sum(1 for d in diffs if d <= 1e-6)
    under_mm = sum(1 for d in diffs if d <= 1e-4)
    up_pairs = [(row["up_ours"], row["up_gpxpy"]) for row in measured
                if row["up_ours"] is not None and row["up_gpxpy"] is not None]
    up_exact = sum(1 for ours, theirs in up_pairs if abs(ours - theirs) < 0.05)
    speed_pairs = [(row["max_speed_ours"], row["max_speed_gpxpy"]) for row in measured
                   if row["max_speed_ours"] and row["max_speed_gpxpy"]]
    speed_close = sum(1 for ours, theirs in speed_pairs
                      if abs(ours - theirs) / max(theirs, 1e-9) < 0.01)
    clean_pairs = [(row["max_speed_clean"], row["max_speed_gpxpy"]) for row in measured
                   if row["max_speed_clean"] and row["max_speed_gpxpy"]]
    clean_close = sum(1 for ours, theirs in clean_pairs
                      if abs(ours - theirs) / max(theirs, 1e-9) < 0.05)
    uphill_raw = [(row["up_raw_ours"], row["up_gpxpy"]) for row in measured
                  if row.get("up_raw_ours") is not None and row["up_gpxpy"] is not None]
    uphill_raw_close = sum(1 for ours, theirs in uphill_raw
                           if abs(ours - theirs) / max(theirs, 1e-9) < 0.02)

    rnd = random.Random(30)
    random_pairs = [(rnd.uniform(30, 45), rnd.uniform(120, 132),
                     rnd.uniform(30, 45), rnd.uniform(120, 132)) for _ in range(20_000)]
    haversine_diffs = [abs(geo.haversine(*pair) - gpxpy.geo.haversine_distance(*pair))
                       for pair in random_pairs]
    haversine_rel = [abs(geo.haversine(*pair) - gpxpy.geo.haversine_distance(*pair))
                     / max(gpxpy.geo.haversine_distance(*pair), 1e-9) for pair in random_pairs]

    report = {
        "files": len(rows),
        "measured": len(measured),
        "skipped": [row for row in rows if "skipped" in row],
        "points": {"match": points_ok, "total": len(measured)},
        "distance": {
            "exact_1e_6": close,
            "under_1e_4": under_mm,
            "max_rel_diff": max(diffs) if diffs else None,
            "median_rel_diff": statistics.median(diffs) if diffs else None,
        },
        "uphill": {"exact_0_05": up_exact, "pairs": len(up_pairs),
                   "within_25pct": sum(1 for ours, theirs in up_pairs
                                       if abs(ours - theirs) <= 0.25 * max(theirs, 1e-9)),
                   "raw_within_2pct": uphill_raw_close, "raw_pairs": len(uphill_raw),
                   "note": "gpxpy 는 자체 평활·문턱을 쓴다 — 규칙이 달라 정확히 같지 않다. "
                           "이 도구는 자기 문턱(3m)을 밝히고 그 값만 말한다."},
        "max_speed": {"raw_within_1pct": speed_close, "pairs": len(speed_pairs),
                      "clean_within_5pct": clean_close, "clean_pairs": len(clean_pairs),
                      "note": "우리 raw 값은 GPS 튐을 포함한다 — 튐(>25m/s)을 뺀 값이 gpxpy 와 맞는다"},
        "haversine": {
            "pairs": len(haversine_diffs),
            "max_diff_m": max(haversine_diffs),
            "median_diff_m": statistics.median(haversine_diffs),
            "max_rel_diff": max(haversine_rel),
            "median_rel_diff": statistics.median(haversine_rel),
            "note": "차이는 지구 반지름 정의 차이(gpxpy 6,378,137m vs 이 도구 6,371,008.8m) — 상대 오차 일정",
        },
        "rows": measured,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"파일 {len(measured)}개 대조 (건너뜀 {len(report['skipped'])})")
    print(f"점 개수 일치 {points_ok}/{len(measured)}")
    print(f"거리 차이 1e-6 이내 {close}/{len(diffs)} · 1e-4 이내 {under_mm}/{len(diffs)} · "
          f"최대 {max(diffs) * 100:.6f}%" if diffs else "거리 비교 없음")
    print(f"오르내림(문턱 규칙이 달라 단정하지 않음) — 3m 문턱 값이 gpxpy 와 25% 이내 "
          f"{report['uphill']['within_25pct']}/{len(up_pairs)}")
    print(f"최대 속도 — 우리 raw 값이 gpxpy 보다 크거나 같은 파일 "
          f"{sum(1 for ours, theirs in speed_pairs if ours >= theirs)}/{len(speed_pairs)} "
          f"(우리는 GPS 튐을 빼지 않는다)")
    print(f"haversine 20,000쌍 — 상대오차 중앙 {statistics.median(haversine_rel) * 100:.4f}% · "
          f"최대 {max(haversine_rel) * 100:.4f}% (반지름 정의 차이)")
    print(f"→ {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
