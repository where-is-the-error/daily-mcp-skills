"""거리·방위·단순화 — 손으로 검산할 수 있는 값으로 확인한다."""

from __future__ import annotations

import math

import pytest

from gpx_guard import geo


def test_haversine_same_point_is_zero():
    assert geo.haversine(37.5, 127.0, 37.5, 127.0) == 0.0


def test_haversine_one_degree_latitude_is_111km():
    # 위도 1도 = 지구 둘레/360 ≈ 111.19km
    assert geo.haversine(0.0, 0.0, 1.0, 0.0) == pytest.approx(111_195, rel=1e-3)


def test_haversine_one_degree_longitude_at_equator():
    assert geo.haversine(0.0, 0.0, 0.0, 1.0) == pytest.approx(111_195, rel=1e-3)


def test_haversine_longitude_shrinks_with_latitude():
    at_60 = geo.haversine(60.0, 0.0, 60.0, 1.0)
    assert at_60 == pytest.approx(111_195 * math.cos(math.radians(60)), rel=2e-3)


def test_haversine_is_symmetric():
    a = geo.haversine(37.5, 127.0, 35.1, 129.0)
    b = geo.haversine(35.1, 129.0, 37.5, 127.0)
    assert a == pytest.approx(b, rel=1e-12)


def test_haversine_known_city_pair():
    # 서울시청 → 부산시청 ≈ 325km
    assert geo.haversine(37.5663, 126.9779, 35.1796, 129.0756) == pytest.approx(325_000, rel=0.02)


def test_haversine_across_antimeridian_is_short():
    # 179.9 와 -179.9 는 0.2도 차이
    assert geo.haversine(0.0, 179.9, 0.0, -179.9) < 25_000


def test_distance_3d_adds_elevation():
    flat = geo.haversine(37.5, 127.0, 37.5, 127.001)
    three = geo.distance_3d(37.5, 127.0, 10.0, 37.5, 127.001, 40.0)
    assert three == pytest.approx(math.hypot(flat, 30.0), rel=1e-9)


def test_distance_3d_without_elevation_is_flat():
    flat = geo.haversine(37.5, 127.0, 37.5, 127.001)
    assert geo.distance_3d(37.5, 127.0, None, 37.5, 127.001, 40.0) == pytest.approx(flat)


@pytest.mark.parametrize("lat1,lon1,lat2,lon2,expected", [
    (0, 0, 1, 0, 0.0),
    (0, 0, 0, 1, 90.0),
    (1, 0, 0, 0, 180.0),
    (0, 0, -1, 0, 180.0),
])
def test_bearing_cardinals(lat1, lon1, lat2, lon2, expected):
    assert geo.bearing(lat1, lon1, lat2, lon2) == pytest.approx(expected, abs=1e-6)


def test_bearing_is_in_range():
    for lon in (-170, -90, -10, 0, 10, 90, 170):
        value = geo.bearing(37.0, 127.0, 38.0, 127.0 + lon / 10)
        assert 0 <= value < 360


@pytest.mark.parametrize("deg,name", [(0, "북"), (44, "북동"), (90, "동"), (135, "남동"),
                                      (180, "남"), (225, "남서"), (270, "서"), (315, "북서"),
                                      (359, "북"), (22, "북"), (23, "북동")])
def test_compass(deg, name):
    assert geo.compass(deg) == name


def test_project_returns_meters():
    x, y = geo.project(37.5, 127.0, 37.501, 127.0)
    assert y == pytest.approx(111.19, rel=1e-2)
    assert x == pytest.approx(0.0, abs=1e-6)


def test_project_east_is_positive_x():
    x, _ = geo.project(37.5, 127.0, 37.5, 127.001)
    assert x > 0


def test_simplify_keeps_ends():
    points = [(0, 0), (0, 1), (0, 2)]
    kept = geo.simplify(points, 10)
    assert kept[0] == 0 and kept[-1] == 2


def test_simplify_drops_collinear_middle():
    points = [(37.5 + 0.001 * i, 127.0) for i in range(5)]
    kept = geo.simplify(points, 1.0)
    assert kept == [0, 4]


def test_simplify_keeps_corner():
    points = [(37.5, 127.0), (37.5, 127.002), (37.6, 127.002)]
    kept = geo.simplify(points, 1.0)
    assert kept == [0, 1, 2]


def test_simplify_tolerance_controls_count():
    points = [(37.5 + 0.0005 * i, 127.0 + 0.0002 * (i % 2)) for i in range(40)]
    loose = geo.simplify(points, 50)
    tight = geo.simplify(points, 0.5)
    assert len(loose) < len(tight) <= len(points)


def test_simplify_two_points():
    assert geo.simplify([(0, 0), (1, 1)], 1.0) == [0, 1]


def test_simplify_single_point():
    assert geo.simplify([(0, 0)], 1.0) == [0]


def test_max_deviation_of_line_is_zero():
    points = [(37.5 + 0.001 * i, 127.0) for i in range(6)]
    kept = geo.simplify(points, 1.0)
    assert geo.max_deviation(points, kept) == pytest.approx(0.0, abs=1e-6)


def test_max_deviation_bounded_by_tolerance():
    points = [(37.5 + 0.0003 * i, 127.0 + (0.0004 if i % 3 == 0 else 0.0)) for i in range(30)]
    kept = geo.simplify(points, 20.0)
    assert geo.max_deviation(points, kept) <= 20.5


def test_max_deviation_needs_two_points():
    assert geo.max_deviation([(0, 0), (1, 1)], [0]) == 0.0


def test_bbox():
    assert geo.bbox([(1.0, 2.0), (3.0, 0.5), (2.0, 1.0)]) == (1.0, 0.5, 3.0, 2.0)


def test_bbox_empty():
    assert geo.bbox([]) is None


def test_crosses_antimeridian_true():
    assert geo.crosses_antimeridian([179.9, -179.9])


def test_crosses_antimeridian_false():
    assert not geo.crosses_antimeridian([126.9, 127.0])


def test_crosses_antimeridian_empty():
    assert not geo.crosses_antimeridian([])


def test_grid_key_groups_nearby_points():
    assert geo.grid_key(37.5447, 127.0372) == geo.grid_key(37.5448, 127.0371)


def test_grid_key_separates_far_points():
    assert geo.grid_key(37.5447, 127.0372) != geo.grid_key(37.5600, 127.0372)


def test_grid_key_decimals():
    assert geo.grid_key(37.5447, 127.0372, 2) == "37.54,127.04"


@pytest.mark.parametrize("meters,text", [(0, "0m"), (999, "999m"), (1000, "1.0km"),
                                         (6161.5, "6.2km"), (25000, "25.0km")])
def test_pretty_distance(meters, text):
    assert geo.pretty_distance(meters) == text


@pytest.mark.parametrize("seconds,text", [(0, "0초"), (45, "45초"), (90, "1분 30초"),
                                          (3600, "1시간 0분"), (3900, "1시간 5분")])
def test_pretty_duration(seconds, text):
    assert geo.pretty_duration(seconds) == text
