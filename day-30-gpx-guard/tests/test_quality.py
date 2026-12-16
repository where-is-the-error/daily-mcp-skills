"""품질 — '사람이 낼 수 있는 속도' 같은 가정을 숨기지 않는지까지 본다."""

from __future__ import annotations

import pytest

from gpx_guard import quality
from gpx_guard.gpx import parse_bytes
from gpx_guard.measure import measure

from conftest import gpx_text, straight


def run(points, **kwargs):
    parsed = parse_bytes(gpx_text(points, **kwargs).encode())
    return quality.analyze(parsed, measure(parsed))


def test_clean_track_has_no_quality_block():
    report = run(straight(20))
    assert report.spikes == [] and report.teleports == []
    assert not [f for f in report.findings if f.rule.startswith("qual-") and f.severity == "block"]


def test_speed_limit_is_explicit():
    report = run(straight(5), trk_type="running")
    assert report.speed_limit == 12.0
    assert "43km/h" in report.speed_basis


def test_speed_spike_found():
    points = [(37.5, 127.0, 10, "2026-01-01T00:00:00Z"),
              (37.5001, 127.0, 10, "2026-01-01T00:00:10Z"),
              (37.5200, 127.0, 10, "2026-01-01T00:00:20Z")]
    report = run(points)
    assert len(report.spikes) == 1
    rule = [f for f in report.findings if f.rule == "qual-speed-spike"][0]
    assert "최대" in rule.message


def test_spike_limit_depends_on_activity():
    points = [(37.5, 127.0, 10, "2026-01-01T00:00:00Z"),
              (37.5001, 127.0, 10, "2026-01-01T00:00:02Z"),
              (37.5040, 127.0, 10, "2026-01-01T00:00:04Z")]
    # 초당 217m → 어느 종류든 튄다
    assert run(points, trk_type="running").spikes
    assert run(points, trk_type="cycling").spikes


def test_running_spike_but_not_cycling():
    # 2초에 40m = 20m/s — 달리기로는 튐, 자전거로는 정상
    points = [(37.5, 127.0, 10, "2026-01-01T00:00:00Z"),
              (37.50036, 127.0, 10, "2026-01-01T00:00:02Z")]
    assert run(points, trk_type="running").spikes
    assert not run(points, trk_type="cycling").spikes


def test_teleport_detected():
    points = [(37.5, 127.0, 10, "2026-01-01T00:00:00Z"),
              (37.6, 127.0, 10, "2026-01-01T00:00:01Z")]
    report = run(points)
    assert report.teleports
    assert any(f.rule == "qual-teleport" for f in report.findings)


def test_duplicate_points():
    points = [(37.5, 127.0, 10, "2026-01-01T00:00:00Z")] * 4
    report = run(points)
    assert len(report.duplicates) == 3
    assert any(f.rule == "qual-duplicate" for f in report.findings)


def test_backwards_time():
    points = [(37.5, 127.0, 10, "2026-01-01T00:00:10Z"),
              (37.5001, 127.0, 10, "2026-01-01T00:00:00Z")]
    report = run(points)
    assert len(report.backwards) == 1
    assert any(f.rule == "qual-time-backwards" for f in report.findings)


def test_gap_detected():
    points = [(37.5, 127.0, 10, "2026-01-01T00:00:00Z"),
              (37.5001, 127.0, 10, "2026-01-01T00:10:00Z")]
    report = run(points)
    assert len(report.gaps) == 1
    assert any(f.rule == "qual-gap" for f in report.findings)


def test_short_gap_not_reported():
    points = [(37.5, 127.0, 10, "2026-01-01T00:00:00Z"),
              (37.5001, 127.0, 10, "2026-01-01T00:00:30Z")]
    assert run(points).gaps == []


def test_elevation_spike():
    points = [(37.5, 127.0, 10, "2026-01-01T00:00:00Z"),
              (37.50001, 127.0, 60, "2026-01-01T00:00:05Z"),
              (37.50002, 127.0, 12, "2026-01-01T00:00:10Z")]
    report = run(points)
    assert len(report.ele_spikes) >= 1
    assert any(f.rule == "qual-ele-spike" for f in report.findings)


def test_elevation_change_over_long_distance_is_not_spike():
    points = [(37.5, 127.0, 10, "2026-01-01T00:00:00Z"),
              (37.51, 127.0, 80, "2026-01-01T00:30:00Z")]
    assert run(points).ele_spikes == []


def test_zero_elevations_noted():
    points = [(37.5 + 0.0001 * i, 127.0, 0, f"2026-01-01T00:00:{i:02d}Z") for i in range(5)]
    report = run(points)
    assert any(f.rule == "qual-ele-zero" for f in report.findings)


def test_hdop_poor_accuracy():
    ext = "<extensions><hdop>12.5</hdop></extensions>"
    points = [(37.5 + 0.0001 * i, 127.0, 10, f"2026-01-01T00:00:{i:02d}Z") for i in range(4)]
    report = run(points, ext=ext)
    assert any(f.rule == "qual-hdop" for f in report.findings)


def test_missing_accuracy_is_info():
    report = run(straight(4))
    rule = [f for f in report.findings if f.rule == "qual-no-accuracy"]
    assert rule and rule[0].severity == "info"


def test_stationary_time_reported():
    points = [(37.5, 127.0, 10, "2026-01-01T00:00:00Z")]
    points += [(37.5, 127.0, 10, f"2026-01-01T00:0{i}:00Z") for i in range(1, 6)]
    points += [(37.5 + 0.001 * i, 127.0, 10, f"2026-01-01T00:1{i}:00Z") for i in range(1, 6)]
    report = run(points)
    assert any(f.rule == "qual-stationary" for f in report.findings)


def test_to_dict_shape():
    data = run(straight(5)).to_dict()
    for key in ("pairs", "spikes", "teleports", "duplicates", "backwards", "gaps",
                "ele_spikes", "speed_limit_mps", "speed_basis"):
        assert key in data


def test_finding_where_points_at_pair():
    points = [(37.5, 127.0, 10, "2026-01-01T00:00:00Z"),
              (37.6, 127.0, 10, "2026-01-01T00:00:01Z")]
    report = run(points)
    finding = [f for f in report.findings if f.rule == "qual-teleport"][0]
    assert "seg0" in finding.where
