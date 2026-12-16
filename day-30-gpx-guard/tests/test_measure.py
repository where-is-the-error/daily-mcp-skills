"""측정 — 단위와 규칙을 말한 대로 세는가."""

from __future__ import annotations

import pytest

from gpx_guard import measure
from gpx_guard.gpx import parse_bytes

from conftest import gpx_text, straight


def parsed(points=None, **kwargs):
    return parse_bytes(gpx_text(points if points is not None else straight(10), **kwargs).encode())


def test_distance_of_straight_line():
    m = measure.measure(parsed(straight(20)))
    # 위도 0.001도 × 19 = 2.112km 근처
    assert m.distance == pytest.approx(19 * 111.19, rel=0.01)


def test_points_and_segments():
    m = measure.measure(parsed(straight(7)))
    assert m.points == 7 and m.segments == 1


def test_start_and_end_points():
    m = measure.measure(parsed(straight(5)))
    assert m.start.index == 0
    assert m.end.index == 4


def test_elapsed_and_moving():
    m = measure.measure(parsed(straight(5, speed=3.0)))
    assert m.elapsed == pytest.approx(4 * 111.19 / 3.0, rel=0.02)
    assert m.moving_time == pytest.approx(m.elapsed, rel=0.02)
    assert m.paused_time == pytest.approx(0.0, abs=0.5)


def test_speed_average_is_distance_over_time():
    m = measure.measure(parsed(straight(5, speed=3.0)))
    assert m.avg_speed == pytest.approx(3.0, rel=0.02)
    assert m.moving_avg_speed == pytest.approx(3.0, rel=0.02)


def test_gap_counts_as_pause():
    points = [(37.5, 127.0, 10, "2026-01-01T00:00:00Z"),
              (37.5001, 127.0, 10, "2026-01-01T00:00:30Z"),
              (37.0002, 127.0, 10, "2026-01-01T00:05:30Z"),  # 5분 끊김 + 5.5km 점프
              (37.5003, 127.0, 10, "2026-01-01T00:06:00Z")]
    m = measure.measure(parsed(points))
    assert m.paused_time > 200
    assert m.moving_time < m.elapsed


def test_no_time_means_no_speed():
    m = measure.measure(parsed(straight(5), time=False))
    assert m.elapsed is None and m.moving_time is None and m.avg_speed is None
    assert any("시각이 없어" in note for note in m.notes)


def test_time_coverage():
    points = [(37.5, 127.0, 10, "2026-01-01T00:00:00Z"),
              (37.5001, 127.0, 10, None),
              (37.5002, 127.0, 10, None),
              (37.5003, 127.0, 10, None)]
    m = measure.measure(parsed(points))
    assert m.time_coverage == pytest.approx(0.25)


def test_elevation_coverage():
    m = measure.measure(parsed(straight(4), ele=False))
    assert m.ele_coverage == 0.0
    assert m.climb is None
    assert any("고도가 없어" in note for note in m.notes)


def test_climb_threshold_ignores_noise():
    points = [(37.5 + 0.0001 * i, 127.0, 10 + (0.5 if i % 2 else 0.0),
               f"2026-01-01T00:00:{i:02d}Z") for i in range(10)]
    m = measure.measure(parsed(points))
    assert m.climb == 0.0
    assert m.climb_raw > 0


def test_climb_counts_real_rise():
    points = [(37.5 + 0.0001 * i, 127.0, 10 + 5 * i, f"2026-01-01T00:00:{i:02d}Z")
              for i in range(6)]
    m = measure.measure(parsed(points))
    assert m.climb == pytest.approx(25.0)
    assert m.descent == pytest.approx(0.0)


def test_descent_counts():
    points = [(37.5, 127.0, 30, "2026-01-01T00:00:00Z"),
              (37.5001, 127.0, 20, "2026-01-01T00:00:30Z"),
              (37.5002, 127.0, 10, "2026-01-01T00:01:00Z")]
    m = measure.measure(parsed(points))
    assert m.descent == pytest.approx(20.0)


def test_distance_3d_added_when_elevations_exist():
    points = [(37.5 + 0.001 * i, 127.0, 10 + 100 * i, f"2026-01-01T00:0{i}:00Z")
              for i in range(3)]
    m = measure.measure(parsed(points))
    assert m.distance_3d > m.distance * 1.3


def test_distance_3d_missing_when_partial():
    points = [(37.5, 127.0, 10, "2026-01-01T00:00:00Z"),
              (37.5001, 127.0, None, "2026-01-01T00:00:30Z")]
    m = measure.measure(parsed(points))
    assert m.distance_3d is None


def test_segments_do_not_bridge_gap():
    text = gpx_text([], segments=[[(37.5, 127.0, 10, "2026-01-01T00:00:00Z"),
                                   (37.5001, 127.0, 10, "2026-01-01T00:00:10Z")],
                                  [(38.5, 128.0, 10, "2026-01-01T01:00:00Z"),
                                   (38.5001, 128.0, 10, "2026-01-01T01:00:10Z")]])
    m = measure.measure(parse_bytes(text.encode()))
    assert m.distance < 100
    assert m.segments == 2


def test_zero_distance():
    points = [(37.5, 127.0, 10, "2026-01-01T00:00:00Z")] * 5
    m = measure.measure(parsed(points))
    assert m.distance == 0.0


def test_empty_points():
    m = measure.measure(parse_bytes(b'<gpx version="1.1" creator="x"></gpx>'))
    assert m.points == 0
    assert any("점이 없습니다" in note for note in m.notes)


def test_to_dict_keys():
    data = measure.measure(parsed(straight(5))).to_dict()
    for key in ("points", "distance_m", "elapsed_s", "moving_s", "climb_m",
                "time_coverage", "ele_coverage", "notes"):
        assert key in data


def test_max_speed_pair_reported():
    points = [(37.5, 127.0, 10, "2026-01-01T00:00:00Z"),
              (37.5001, 127.0, 10, "2026-01-01T00:00:10Z"),
              (37.5100, 127.0, 10, "2026-01-01T00:00:11Z")]
    m = measure.measure(parsed(points))
    assert m.max_speed > 1000
    assert "seg0" in m.max_speed_where


@pytest.mark.parametrize("activity,limit", [
    ("running", 12.0), ("Ride", 30.0), ("hiking", 6.0), ("cycling", 30.0),
    ("swim", 4.0), ("", 25.0), (None, 25.0), ("skating", 25.0),
])
def test_speed_threshold(activity, limit):
    value, basis = measure.speed_threshold(activity)
    assert value == limit
    assert basis


def test_speed_threshold_basis_is_explicit():
    value, basis = measure.speed_threshold("running")
    assert "43km/h" in basis
