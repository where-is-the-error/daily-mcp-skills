"""테스트 도우미 — GPX 글자를 직접 만든다(파일 없이도 대부분을 시험한다)."""

from __future__ import annotations

from pathlib import Path

import pytest


def gpx_text(points, version="1.1", creator="TestApp", trk_name="", trk_type="",
             author_name="", author_email="", metadata_name="", desc="",
             waypoints=(), segments=None, ele=True, time=True, ext="",
             track_ext="", prefix='<?xml version="1.0" encoding="UTF-8"?>\n') -> str:
    """점 목록 → GPX 글자. points 는 (lat, lon, ele|None, time|None) 튜플."""
    rows = []
    groups = segments if segments is not None else [points]
    for segment in groups:
        rows.append("<trkseg>")
        for lat, lon, elevation, stamp in segment:
            rows.append(f'<trkpt lat="{lat}" lon="{lon}">')
            if ele and elevation is not None:
                rows.append(f"<ele>{elevation}</ele>")
            if time and stamp is not None:
                rows.append(f"<time>{stamp}</time>")
            if ext:
                rows.append(ext)
            rows.append("</trkpt>")
        rows.append("</trkseg>")
    meta = ""
    if metadata_name or author_name or author_email or desc:
        meta = ["<metadata>"]
        if metadata_name:
            meta.append(f"<name>{metadata_name}</name>")
        if desc:
            meta.append(f"<desc>{desc}</desc>")
        if author_name or author_email:
            meta.append("<author>")
            if author_name:
                meta.append(f"<name>{author_name}</name>")
            if author_email:
                meta.append(f"<email>{author_email}</email>")
            meta.append("</author>")
        meta.append("</metadata>")
        meta = "".join(meta)
    wpts = "".join(
        f'<wpt lat="{lat}" lon="{lon}"><name>{name}</name></wpt>' for lat, lon, name in waypoints)
    return (prefix
            + f'<gpx version="{version}" creator="{creator}" '
              'xmlns="http://www.topografix.com/GPX/1/1" '
              'xmlns:gpxtpx="http://www.garmin.com/xmlschemas/TrackPointExtension/v1" '
              'xmlns:gpxdata="http://www.cluetrust.com/XML/GPXDATA/1/0">'
            + meta + wpts
            + "<trk>" + (f"<name>{trk_name}</name>" if trk_name else "")
            + (f"<type>{trk_type}</type>" if trk_type else "")
            + "".join(rows) + (track_ext or "") + "</trk></gpx>")


def straight(n: int = 10, step: float = 0.001, lat0: float = 37.5, lon0: float = 127.0,
             speed: float = 3.0, start_iso: str = "2026-12-01T00:00:00+00:00",
             back: bool = False):
    """일정 간격의 직선 점 — 거리·속도 계산 확인용."""
    from datetime import datetime, timedelta

    start = datetime.fromisoformat(start_iso)
    out = []
    for i in range(n):
        k = i if not back else (n - 1 - i)
        out.append((lat0 + step * k, lon0, 20.0 + i * 0.1,
                    (start + timedelta(seconds=i * step * 111_320 / speed)).isoformat()))
    return out


@pytest.fixture()
def write(tmp_path: Path):
    def _write(text: str, name: str = "track.gpx") -> Path:
        path = tmp_path / name
        path.write_text(text, encoding="utf-8")
        return path
    return _write


@pytest.fixture()
def sample(write):
    return write(gpx_text(straight(20), trk_name="아침 러닝"))


HR_EXT = ("<extensions><gpxtpx:TrackPointExtension>"
          "<gpxtpx:hr>140</gpxtpx:hr></gpxtpx:TrackPointExtension></extensions>")
