#!/usr/bin/env python3
"""예제 GPX 만들기 — 실제 좌표(서울숲 근처)를 쓰되 사람은 없다.

    python3 examples/make_examples.py

만드는 것:
- `examples/before/ride.gpx`      올리기 전 파일 (집에서 나가 집으로 돌아온 5km 러닝)
- `examples/set/*.gpx`            같은 자리에서 시작한 3일치 (여러 기록이 집을 좁히는 예)
- `examples/after/ride-public.gpx` scrub 결과 (이 스크립트가 아니라 CLI 가 만든다)

좌표는 실제 지형이 아니라 **모양만** 흉내 낸 합성 트랙이다. 사람·집·계정은 가상이다.
"""

from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = (37.5447, 127.0372)  # 서울숲 근처 — 예제용 공개 장소(칸 경계에서 떨어진 값)
KST = timezone(timedelta(hours=9))


def loop_points(center: tuple[float, float], seed: int, radius: float = 1250.0,
                speed: float = 3.0) -> list[tuple[float, float, float, float]]:
    """집에서 나가 한 바퀴 돌아 집으로 — (lat, lon, ele, 경과초).

    거리는 `R·sin(πt)` 로 0 에서 시작해 최대 R 까지 나갔다가 0 으로 돌아온다.
    각도는 `2πt` 로 한 바퀴 — 나간 길과 다른 길로 돌아오는 고리 모양이 된다.
    """
    rnd = random.Random(seed)
    steps = 900
    out: list[tuple[float, float, float, float]] = []
    distance = 0.0
    for i in range(steps):
        t = i / (steps - 1)
        angle = 2 * math.pi * t
        r = radius * abs(math.sin(math.pi * t)) + 18 * math.sin(21 * math.pi * t)
        # 미터 → 도
        lat = center[0] + (r * math.sin(angle)) / 111_320.0
        lon = center[1] + (r * math.cos(angle)) / (111_320.0 * math.cos(math.radians(center[0])))
        ele = 18 + 12 * math.sin(3 * math.pi * t) + 1.5 * math.sin(40 * math.pi * t) + rnd.uniform(-0.6, 0.6)
        if out:
            from gpx_guard.geo import haversine
            distance += haversine(out[-1][0], out[-1][1], lat, lon)
        out.append((lat, lon, ele, distance / speed))
    return out


def write_gpx(path: Path, points, start: datetime, creator: str, track_name: str,
              author: tuple[str, str] | None, waypoints, with_time: bool = True,
              with_hr: bool = False, serial: str = "") -> None:
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<gpx version="1.1" creator=' + f'"{creator}"' +
             ' xmlns="http://www.topografix.com/GPX/1/1"'
             ' xmlns:gpxtpx="http://www.garmin.com/xmlschemas/TrackPointExtension/v1"'
             ' xmlns:gpxdata="http://www.cluetrust.com/XML/GPXDATA/1/0">']
    if author:
        name, email = author
        lines.append("  <metadata>")
        lines.append(f"    <name>{track_name}</name>")
        lines.append(f'    <author><name>{name}</name><email id="kim" domain="example.com">{email}</email></author>')
        lines.append("  </metadata>")
    for lat, lon, name in waypoints:
        lines.append(f'  <wpt lat="{lat:.6f}" lon="{lon:.6f}"><name>{name}</name><sym>Flag, Red</sym></wpt>')
    lines.append("  <trk>")
    lines.append(f"    <name>{track_name}</name>")
    lines.append("    <type>running</type>")
    lines.append("    <trkseg>")
    for lat, lon, ele, elapsed in points:
        lines.append(f'      <trkpt lat="{lat:.7f}" lon="{lon:.7f}">')
        lines.append(f"        <ele>{ele:.1f}</ele>")
        if with_time:
            stamp = start + timedelta(seconds=elapsed)
            lines.append(f"        <time>{stamp.isoformat()}</time>")
        if with_hr:
            hr = 128 + int(22 * math.sin(elapsed / 90)) + (elapsed % 7)
            lines.append("        <extensions><gpxtpx:TrackPointExtension>"
                         f"<gpxtpx:hr>{min(184, hr)}</gpxtpx:hr>"
                         "<gpxtpx:cad>84</gpxtpx:cad></gpxtpx:TrackPointExtension></extensions>")
        lines.append("      </trkpt>")
    lines.append("    </trkseg>")
    if serial:
        lines.append(f"    <extensions><gpxdata:serial>{serial}</gpxdata:serial></extensions>")
    lines.append("  </trk>")
    lines.append("</gpx>")
    lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    # --- 올리기 전 파일: 출발 전 4분 머묾 + 고리 코스 + 이름/이메일/경유지/심박/기기번호
    core = loop_points(BASE, seed=30)
    dwell = []
    rnd = random.Random(7)
    for i in range(11):
        lat = BASE[0] + rnd.uniform(-6, 6) / 111_320.0
        lon = BASE[1] + rnd.uniform(-6, 6) / 111_320.0
        dwell.append((lat, lon, 18.4 + rnd.uniform(-0.2, 0.2), -240.0 + i * 24.0))
    # 출발 전 머묾은 시각을 0초부터 다시 매긴다
    start = datetime(2026, 12, 8, 7, 5, 0, tzinfo=KST)
    dwell = [(lat, lon, ele, 0.0 + i * 24.0) for i, (lat, lon, ele, _) in enumerate(dwell)]
    running = [(lat, lon, ele, 264.0 + elapsed) for lat, lon, ele, elapsed in core]
    # 출발 직후 GPS 튐 — 2초에 300m (달리기 상한 12m/s 를 크게 넘는다). 반경 500m 안이라 scrub 이 지운다.
    glitch = (running[0][0] + 300 / 111_320.0, running[0][1], 19.0, running[0][3] + 2.0)
    running = [running[0], glitch] + running[1:]
    # 도착 후 6분 쿨다운 — 집 앞에 머문 자리가 남는다( scrub 이 지운다 ). 중복 점 2개 포함.
    last = running[-1]
    cooldown = []
    for i in range(9):
        jitter = random.Random(90 + i).uniform(-4, 4) / 111_320.0
        cooldown.append((last[0] + jitter, last[1] + jitter, 18.6, last[3] + 30.0 + i * 45.0))
    cooldown.append(cooldown[-1])
    points = dwell + running + cooldown
    write_gpx(HERE / "before" / "ride.gpx", points, start,
              creator="StravaGPX", track_name="아침 러닝 — 집에서 출발",
              author=("김병권", "runner@example.com"),
              waypoints=[(BASE[0], BASE[1], "집")], with_hr=True,
              serial="WAHOO-ELEMNT-8F31C2")

    # --- 같은 자리에서 시작한 3일치 (여러 기록이 집을 좁힌다)
    for day in (8, 15, 22):  # 모두 화요일 07:05 — 같은 요일·시각이 세 번 겹친다
        pts = loop_points(BASE, seed=30 + day, radius=900 + day)
        stamp = datetime(2026, 12, day, 7, 5, 0, tzinfo=KST)
        shifted = []
        for i, (lat, lon, ele, elapsed) in enumerate(pts):
            jitter = random.Random(day * 1000 + i).uniform(-1.5, 1.5) / 111_320.0
            shifted.append((lat + jitter, lon + jitter, ele, elapsed))
        write_gpx(HERE / "set" / f"ride-12{day:02d}.gpx", shifted, stamp,
                  creator="StravaGPX", track_name="화요일 러닝",
                  author=("김병권", "runner@example.com"),
                  waypoints=[], with_time=True)
    print("examples/before/ride.gpx · examples/set/ride-1208.gpx 외 2개")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
