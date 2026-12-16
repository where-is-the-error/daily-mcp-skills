"""위치와 글자 — 이 파일이 무엇을 말하는가."""

from __future__ import annotations

import pytest

from gpx_guard import privacy
from gpx_guard.gpx import parse_bytes
from gpx_guard.measure import measure

from conftest import gpx_text, straight

HOME = (37.5447, 127.0372)


def run(points, home=None, **kwargs):
    parsed = parse_bytes(gpx_text(points, **kwargs).encode())
    return privacy.analyze_place(parsed, measure(parsed), home)


def loop_points(n: int = 60, radius: float = 0.005):
    """집에서 나가 한 바퀴 돌아 집으로 오는 점 — 위도만 쓴 단순 고리."""
    import math
    out = []
    for i in range(n):
        t = i / (n - 1)
        r = radius * abs(math.sin(math.pi * t))
        lat = HOME[0] + r * math.sin(2 * math.pi * t)
        lon = HOME[1] + r * math.cos(2 * math.pi * t)
        out.append((lat, lon, 20.0, f"2026-01-01T00:{i // 60:02d}:{i % 60:02d}Z"))
    return out


def test_round_trip_detected():
    report = run(loop_points())
    assert report.round_trip is True
    assert any(f.rule == "priv-round-trip" for f in report.findings)


def test_one_way_track_is_not_round_trip():
    report = run(straight(30))
    assert report.round_trip is False


def test_short_loop_is_not_round_trip():
    # 1km 미만은 왕복으로 부르지 않는다
    report = run(loop_points(n=20, radius=0.002))
    assert report.round_trip is False


def test_start_dwell_detected():
    points = [(HOME[0], HOME[1], 20, "2026-01-01T00:00:00Z")]
    points += [(HOME[0], HOME[1], 20, f"2026-01-01T00:0{i}:00Z") for i in range(1, 6)]
    points += [(HOME[0] + 0.001 * i, HOME[1], 20, f"2026-01-01T00:1{i}:00Z") for i in range(1, 8)]
    report = run(points)
    assert report.start_dwell.seconds >= 240
    assert any(f.rule == "priv-start-dwell" for f in report.findings)


def test_short_start_dwell_not_reported():
    report = run(straight(20))
    assert report.start_dwell.seconds < 120
    assert not any(f.rule == "priv-start-dwell" for f in report.findings)


def test_end_dwell_detected():
    points = [(HOME[0] + 0.001 * i, HOME[1], 20, f"2026-01-01T00:{i:02d}:00Z") for i in range(1, 6)]
    points += [(37.5, 127.0, 20, f"2026-01-01T00:{10 + i:02d}:00Z") for i in range(8)]
    report = run(points)
    assert any(f.rule == "priv-end-dwell" for f in report.findings)


def test_home_near_counts_points():
    report = run(straight(10), home=(37.5005, 127.0))
    assert report.home_distance is not None
    assert report.home_points > 0
    assert any(f.rule == "priv-home-near" for f in report.findings)


def test_home_far_has_no_finding():
    report = run(straight(10), home=(10.0, 10.0))
    assert report.home_points == 0
    assert not any(f.rule == "priv-home-near" for f in report.findings)


def test_loop_back_detected():
    # 시작 → 1km 밖 → 시작 근처를 다시 지남 → 다시 멀어짐
    points = [(HOME[0], HOME[1], 20, "2026-01-01T00:00:00Z"),
              (HOME[0] + 0.01, HOME[1], 20, "2026-01-01T00:10:00Z"),
              (HOME[0] + 0.0005, HOME[1], 20, "2026-01-01T00:20:00Z"),
              (HOME[0] + 0.02, HOME[1], 20, "2026-01-01T00:30:00Z"),
              (HOME[0] + 0.021, HOME[1], 20, "2026-01-01T00:40:00Z")]
    report = run(points)
    assert report.loop_back is not None
    assert any(f.rule == "priv-loop-back" for f in report.findings)


def test_bbox_radius():
    report = run(straight(10, step=0.01))
    assert report.radius > 400


def test_center_share():
    report = run(straight(10, step=0.0001))
    assert report.center_share == pytest.approx(1.0)


def test_start_end_distance():
    report = run(straight(10))
    assert report.start_end_distance == pytest.approx(1000.8, rel=0.01)


def test_place_to_dict():
    data = run(loop_points()).to_dict()
    for key in ("points", "start_end_m", "round_trip", "start_dwell_s", "end_dwell_s",
                "loop_back_m", "radius_m"):
        assert key in data


# ------------------------------------------------------------------ 글자
def text(points=None, **kwargs):
    parsed = parse_bytes(gpx_text(points or straight(5), **kwargs).encode())
    return privacy.analyze_text(parsed)


def test_home_word_in_track_name():
    findings = text(trk_name="집에서 출발")
    assert any(f.rule == "text-home-word" for f in findings)


def test_home_word_english():
    findings = text(trk_name="Morning loop from home")
    assert any(f.rule == "text-home-word" for f in findings)


def test_home_word_not_from_particle_word():
    findings = text(trk_name="모집 행사 수집")
    assert not any(f.rule == "text-home-word" for f in findings)


def test_home_word_helper_rejects_compound():
    assert privacy.has_home_word("모집") == ""
    assert privacy.has_home_word("편집") == ""
    assert privacy.has_home_word("집에서 출발") == "집"


def test_work_word():
    findings = text(trk_name="퇴근길")
    assert any(f.rule == "text-work-word" for f in findings)


def test_phone_number():
    findings = text(desc="문의 010-3156-8044")
    assert any(f.rule == "text-phone" for f in findings)


def test_email():
    findings = text(desc="문의 runner@example.com")
    assert any(f.rule == "text-email" for f in findings)


def test_rrn():
    findings = text(desc="주민 900101-1234567")
    assert any(f.rule == "text-rrn" for f in findings)


def test_url():
    findings = text(trk_name="https://strava.com/activities/123")
    assert any(f.rule == "text-url" for f in findings)


def test_creator_url_is_not_text_url():
    findings = text(creator="GPSBabel - https://www.gpsbabel.org")
    assert not any(f.rule == "text-url" for f in findings)


def test_masked_evidence_hides_digits():
    findings = text(desc="문의 010-3156-8044")
    phone = [f for f in findings if f.rule == "text-phone"][0]
    assert "3156" not in phone.evidence


def test_masked_hides_email():
    assert "runner" not in privacy.masked("메일 runner@example.com")


@pytest.mark.parametrize("value,expected", [
    ("집", True), ("우리집", True), ("집에서 출발", True), ("Home", True),
    ("The Original Pancake House", False), ("모집", True), ("", False),
    ("Escondido Elementary School", False),
])
def test_label_like(value, expected):
    assert privacy.label_like(value) is expected


# ------------------------------------------------------------------ 경유지
def ways(points=None, **kwargs):
    parsed = parse_bytes(gpx_text(points or straight(5), **kwargs).encode())
    return privacy.analyze_ways(parsed)


def test_waypoint_home_name():
    findings = ways(waypoints=[(37.5, 127.0, "집")])
    assert any(f.rule == "way-home-name" for f in findings)


def test_waypoint_poi_name_not_home():
    findings = ways(waypoints=[(37.5, 127.0, "The Original Pancake House")])
    assert not any(f.rule == "way-home-name" for f in findings)


def test_waypoint_present():
    findings = ways(waypoints=[(37.5, 127.0, "카페")])
    assert any(f.rule == "way-present" for f in findings)


def test_waypoint_sym():
    parsed = parse_bytes(
        ('<gpx version="1.1" creator="x"><wpt lat="1" lon="2"><name>카페</name>'
         "<sym>Coffee</sym></wpt></gpx>").encode())
    findings = privacy.analyze_ways(parsed)
    assert any(f.rule == "way-sym" for f in findings)


def test_no_waypoints_no_findings():
    assert ways() == []


def test_route_reported():
    parsed = parse_bytes(
        ('<gpx version="1.1" creator="x"><rte><rtept lat="1" lon="2"/>'
         '<rtept lat="3" lon="4"/></rte><trk><trkseg><trkpt lat="1" lon="2"/>'
         "</trkseg></trk></gpx>").encode())
    findings = privacy.analyze_ways(parsed)
    assert any(f.rule == "way-route" for f in findings)
