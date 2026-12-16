"""고치기 — 원본을 건드리지 않고, 쓴 파일을 다시 재는가."""

from __future__ import annotations

import math

import pytest

from gpx_guard import bundle, gpx as gpx_mod, geo, scrub
from gpx_guard.gpx import parse_bytes

from conftest import gpx_text, straight


def loop(n: int = 60, radius: float = 0.004, home=(37.5447, 127.0372)):
    out = []
    for i in range(n):
        t = i / (n - 1)
        r = radius * abs(math.sin(math.pi * t))
        out.append((home[0] + r * math.sin(2 * math.pi * t),
                    home[1] + r * math.cos(2 * math.pi * t),
                    20.0, f"2026-01-01T00:{i // 60:02d}:{i % 60:02d}+09:00"))
    return out


@pytest.fixture()
def gpx_file(tmp_path):
    def _make(points=None, name="ride.gpx", **kwargs):
        path = tmp_path / name
        path.write_text(gpx_text(points if points is not None else loop(), **kwargs),
                        encoding="utf-8")
        return path
    return _make


def test_refuses_to_overwrite(gpx_file):
    path = gpx_file()
    with pytest.raises(ValueError):
        scrub.scrub_file(path, path)


def test_radius_too_small(gpx_file, tmp_path):
    with pytest.raises(ValueError):
        scrub.scrub_file(gpx_file(), tmp_path / "out.gpx", radius=10)


def test_removes_points_near_start_and_end(gpx_file, tmp_path):
    source = gpx_file()
    result = scrub.scrub_file(source, tmp_path / "out.gpx", radius=300)
    assert result.removed > 0
    assert result.points_after < result.points_before
    assert result.nearest_remaining > 300


def test_output_is_readable_and_has_no_metadata(gpx_file, tmp_path):
    source = gpx_file(author_name="김병권", author_email="a@b.c", trk_name="집에서 출발",
                      waypoints=[(37.5447, 127.0372, "집")])
    out = tmp_path / "out.gpx"
    scrub.scrub_file(source, out, radius=300)
    parsed = gpx_mod.parse_file(out)
    assert parsed.parse_error == ""
    assert parsed.metadata == {}
    assert parsed.creator == "gpx-guard"
    assert parsed.waypoints == []
    assert parsed.tracks[0].name == ""


def test_output_has_no_extensions(gpx_file, tmp_path):
    source = gpx_file(ext="<extensions><gpxtpx:TrackPointExtension>"
                          "<gpxtpx:hr>140</gpxtpx:hr></gpxtpx:TrackPointExtension></extensions>")
    out = tmp_path / "out.gpx"
    scrub.scrub_file(source, out, radius=300)
    parsed = gpx_mod.parse_file(out)
    assert all(not point.ext for point in parsed.points)


def test_strip_time(gpx_file, tmp_path):
    source = gpx_file()
    out = tmp_path / "out.gpx"
    scrub.scrub_file(source, out, radius=300, strip_time=True)
    parsed = gpx_mod.parse_file(out)
    assert all(point.time is None for point in parsed.points)


def test_strip_elevation(gpx_file, tmp_path):
    source = gpx_file()
    out = tmp_path / "out.gpx"
    scrub.scrub_file(source, out, radius=300, strip_ele=True)
    parsed = gpx_mod.parse_file(out)
    assert all(point.ele is None for point in parsed.points)


def test_keep_names(gpx_file, tmp_path):
    source = gpx_file(trk_name="코스 이름")
    out = tmp_path / "out.gpx"
    scrub.scrub_file(source, out, radius=300, keep_names=True)
    assert gpx_mod.parse_file(out).tracks[0].name == "코스 이름"


def test_waypoints_dropped_by_default(gpx_file, tmp_path):
    source = gpx_file(waypoints=[(37.5447, 127.0372, "집")])
    out = tmp_path / "out.gpx"
    scrub.scrub_file(source, out, radius=300)
    assert gpx_mod.parse_file(out).waypoints == []


def test_waypoints_kept_when_asked(gpx_file, tmp_path):
    source = gpx_file(waypoints=[(37.5447, 127.0372, "집")])
    out = tmp_path / "out.gpx"
    scrub.scrub_file(source, out, radius=300, keep_waypoints=True)
    written = gpx_mod.parse_file(out)
    assert len(written.waypoints) == 1
    # 이름은 keep_names 가 아니라 기본으로 지운다
    assert written.waypoints[0].name == ""


def test_home_center_removes_loop_pass(gpx_file, tmp_path):
    source = gpx_file()
    out = tmp_path / "out.gpx"
    result = scrub.scrub_file(source, out, radius=300, home=(37.5447, 127.0372))
    parsed = gpx_mod.parse_file(out)
    nearest = min(geo.haversine(37.5447, 127.0372, p.lat, p.lon) for p in parsed.points)
    assert nearest > 300
    assert any(abs(lat - 37.5447) < 0.01 and abs(lon - 127.0372) < 0.01
               for lat, lon in result.centers)


def test_all_points_removed_raises(gpx_file, tmp_path):
    source = gpx_file(straight(3, step=0.0001))
    with pytest.raises(ValueError):
        scrub.scrub_file(source, tmp_path / "out.gpx", radius=1000)


def test_simplify_reduces_points_and_reports_deviation(gpx_file, tmp_path):
    source = gpx_file()
    out = tmp_path / "out.gpx"
    result = scrub.scrub_file(source, out, radius=100, simplify_tolerance=15)
    assert result.simplified_to < result.simplified_from
    assert result.max_deviation <= 15.5


def test_start_and_end_moved(gpx_file, tmp_path):
    source = gpx_file()
    result = scrub.scrub_file(source, tmp_path / "out.gpx", radius=300)
    assert result.start_moved == pytest.approx(300, abs=60)
    assert result.end_moved == pytest.approx(300, abs=60)


def test_corridor_detected_on_out_and_back(tmp_path):
    points = [(37.5 + 0.001 * i, 127.0, 20, f"2026-01-01T00:{i:02d}:00+09:00")
              for i in range(1, 30)]
    points += [(37.5 + 0.001 * i, 127.0, 20, f"2026-01-01T01:{i:02d}:00+09:00")
               for i in range(28, 5, -1)]
    source = tmp_path / "out-back.gpx"
    source.write_text(gpx_text(points), encoding="utf-8")
    result = scrub.scrub_file(source, tmp_path / "public.gpx", radius=200)
    assert result.corridor > 0.9
    assert [f.rule for f in result.findings] == ["priv-corridor"]


def test_clean_and_verify_improves_score(tmp_path):
    source = tmp_path / "ride.gpx"
    source.write_text(gpx_text(loop(), author_name="김병권", trk_name="집에서 출발",
                               waypoints=[(37.5447, 127.0372, "집")]), encoding="utf-8")
    report = scrub.clean_and_verify(source, tmp_path / "public.gpx", radius=300,
                                    strip_time=True)
    assert report.before.score < report.after.score
    assert "priv-round-trip" in report.gone
    assert "meta-author-name" in report.gone


def test_clean_report_to_dict(tmp_path):
    source = tmp_path / "ride.gpx"
    source.write_text(gpx_text(loop()), encoding="utf-8")
    data = scrub.clean_and_verify(source, tmp_path / "public.gpx", radius=200).to_dict()
    assert data["before"]["score"] >= data["after"]["score"] - 100
    assert "scrub" in data


def test_result_to_dict(tmp_path):
    source = tmp_path / "ride.gpx"
    source.write_text(gpx_text(loop()), encoding="utf-8")
    data = scrub.scrub_file(source, tmp_path / "public.gpx", radius=200).to_dict()
    for key in ("points_before", "points_after", "removed", "start_moved_m",
                "end_moved_m", "nearest_remaining_m", "corridor"):
        assert key in data


def test_unreadable_source_raises(tmp_path):
    source = tmp_path / "broken.gpx"
    source.write_text("<gpx><trk>", encoding="utf-8")
    with pytest.raises(ValueError):
        scrub.scrub_file(source, tmp_path / "out.gpx")


def test_empty_source_raises(tmp_path):
    source = tmp_path / "empty.gpx"
    source.write_text('<gpx version="1.1" creator="x"></gpx>', encoding="utf-8")
    with pytest.raises(ValueError):
        scrub.scrub_file(source, tmp_path / "out.gpx")


def test_output_directory_is_created(tmp_path):
    source = tmp_path / "ride.gpx"
    source.write_text(gpx_text(loop()), encoding="utf-8")
    out = tmp_path / "deep" / "nested" / "public.gpx"
    scrub.scrub_file(source, out, radius=200)
    assert out.exists()


def test_source_unchanged(tmp_path):
    source = tmp_path / "ride.gpx"
    text = gpx_text(loop())
    source.write_text(text, encoding="utf-8")
    scrub.scrub_file(source, tmp_path / "public.gpx", radius=200)
    assert source.read_text(encoding="utf-8") == text


def test_written_gpx_is_valid_1_1(tmp_path):
    source = tmp_path / "ride.gpx"
    source.write_text(gpx_text(loop()), encoding="utf-8")
    out = tmp_path / "public.gpx"
    scrub.scrub_file(source, out, radius=200)
    text = out.read_text(encoding="utf-8")
    assert text.startswith('<?xml version="1.0" encoding="UTF-8"?>')
    assert 'version="1.1"' in text
    assert "GPX/1/1" in text


def test_segments_survive_when_points_remain(tmp_path):
    points_a = [(37.5 + 0.002 * i, 127.0, 20, None) for i in range(5)]
    points_b = [(37.6 + 0.002 * i, 127.0, 20, None) for i in range(5)]
    source = tmp_path / "two.gpx"
    source.write_text(gpx_text([], segments=[points_a, points_b]), encoding="utf-8")
    out = tmp_path / "public.gpx"
    result = scrub.scrub_file(source, out, radius=100)
    assert result.segments_after == 2


def test_notes_report_counts(tmp_path):
    source = tmp_path / "ride.gpx"
    source.write_text(gpx_text(loop()), encoding="utf-8")
    result = scrub.scrub_file(source, tmp_path / "public.gpx", radius=200)
    assert any("점" in note and "→" in note for note in result.notes)
