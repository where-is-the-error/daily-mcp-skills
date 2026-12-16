#!/usr/bin/env python3
"""실제 파일에 scrub 을 걸고 **다른 도구로** 확인한다.

    python3 tools/scrub_probe.py           # work/scrub-report.json

하는 일:
1. 공개 코퍼스에서 '왕복'이나 '출발 머묾'이 있는 파일을 고른다.
2. 반경 500m(짧은 파일은 300m)로 잘라 새 파일을 만든다.
3. `gpxpy` 로 새 파일을 다시 읽어 확인한다 — 반경 안에 남은 점 0, metadata 0, 점 수가 줄었다.
4. 우리 리포트로 전/후 점수와 사라진 규칙을 센다.

이미 만든 파일을 지우지 않고 `work/scrubbed/` 에 남긴다(검사용, 저장소에 넣지 않는다).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import gpxpy

from gpx_guard import bundle, geo, gpx as gpx_mod, scrub


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", default="work/corpus")
    parser.add_argument("--out", default="work/scrub-report.json")
    parser.add_argument("--workdir", default="work/scrubbed")
    args = parser.parse_args(argv)

    corpus = Path(args.corpus)
    workdir = Path(args.workdir)
    workdir.mkdir(parents=True, exist_ok=True)

    rows = []
    for path in sorted(corpus.glob("*.gpx")):
        audit0 = bundle.audit_file(path)
        if not audit0.readable or not audit0.place or audit0.place.start is None:
            continue
        risky = (audit0.place.round_trip
                 or audit0.place.start_dwell.seconds >= 120
                 or audit0.place.end_dwell.seconds >= 360)
        if not risky:
            continue
        radius = 500.0 if audit0.measurement.distance >= 2000 else 300.0
        target = workdir / f"{path.stem}-public.gpx"
        try:
            cleaned = scrub.clean_and_verify(path, target, radius=radius, strip_time=True)
        except ValueError as exc:
            rows.append({"file": path.name, "error": str(exc)})
            continue
        written = gpx_mod.parse_file(target)
        centers = cleaned.result.centers
        nearest = min((min(geo.haversine(lat, lon, p.lat, p.lon) for lat, lon in centers)
                       for p in written.points), default=0.0)
        theirs = gpxpy.parse(target.read_text(encoding="utf-8"))  # 다른 파서로 열리는가
        their_points = sum(len(s.points) for t in theirs.tracks for s in t.segments)
        rows.append({
            "file": path.name,
            "radius": radius,
            "points_before": cleaned.result.points_before,
            "points_after": cleaned.result.points_after,
            "removed": cleaned.result.removed,
            "nearest_to_center_after": round(nearest, 1),
            "gpxpy_reads_it": True,
            "gpxpy_points": their_points,
            "points_match": their_points == len(written.points),
            "metadata_after": dict(written.metadata),
            "creator_after": written.creator,
            "score_before": cleaned.before.score,
            "score_after": cleaned.after.score,
            "verdict_before": cleaned.before.verdict,
            "verdict_after": cleaned.after.verdict,
            "resolved": cleaned.gone,
            "remaining": cleaned.left,
        })

    ok = [row for row in rows if "error" not in row]
    report = {
        "files": len(rows),
        "scrubbed": len(ok),
        "errors": [row for row in rows if "error" in row],
        "points_before": sum(row["points_before"] for row in ok),
        "points_after": sum(row["points_after"] for row in ok),
        "all_clear_of_radius": sum(1 for row in ok if row["nearest_to_center_after"] > row["radius"]),
        "gpxpy_reads_all": sum(1 for row in ok if row["gpxpy_reads_it"]),
        "points_match": sum(1 for row in ok if row["points_match"]),
        "metadata_gone": sum(1 for row in ok if not row["metadata_after"]),
        "creator_cleaned": sum(1 for row in ok if row["creator_after"] == "gpx-guard"),
        "score_before": [row["score_before"] for row in ok],
        "score_after": [row["score_after"] for row in ok],
        "rows": rows,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"대상 {report['scrubbed']}/{report['files']}개 파일")
    print(f"점 {report['points_before']:,} → {report['points_after']:,}")
    print(f"반경 밖으로 나감 {report['all_clear_of_radius']}/{len(ok)} · "
          f"gpxpy 로 읽힘 {report['gpxpy_reads_all']}/{len(ok)} · "
          f"점 수 일치 {report['points_match']}/{len(ok)}")
    print(f"metadata 사라짐 {report['metadata_gone']}/{len(ok)} · creator 정리 "
          f"{report['creator_cleaned']}/{len(ok)}")
    if ok:
        print(f"점수 전 평균 {sum(report['score_before']) / len(ok):.0f} → 후 평균 "
              f"{sum(report['score_after']) / len(ok):.0f}")
    for row in report["errors"]:
        print(f"  건너뜀 {row['file']}: {row['error']}")
    print(f"→ {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
