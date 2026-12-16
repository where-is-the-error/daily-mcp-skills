"""여러 기록 — '한 파일은 힌트, 여러 파일은 주소'."""

from __future__ import annotations

import pytest

from gpx_guard import cluster, geo
from gpx_guard.gpx import parse_bytes

from conftest import gpx_text, straight

HOME = (37.5447, 127.0372)


def track(name: str, lat0: float, lon0: float, **kwargs):
    parsed = parse_bytes(gpx_text(straight(5, lat0=lat0, lon0=lon0), **kwargs).encode(),
                         path=name)
    return parsed


def rules_of(report):
    return [f.rule for f in report.findings]


def test_single_file_is_noted():
    report = cluster.analyze([track("a.gpx", *HOME)])
    assert "multi-single" in rules_of(report)


def test_shared_start_block():
    files = [track(f"{i}.gpx", HOME[0] + i * 0.00005, HOME[1]) for i in range(3)]
    report = cluster.analyze(files)
    assert "multi-shared-start" in rules_of(report)


def test_shared_start_threshold_is_100m_cell():
    near = [track("a.gpx", 37.5447, 127.0372), track("b.gpx", 37.54475, 127.03721)]
    far = [track("a.gpx", 37.5447, 127.0372), track("b.gpx", 37.5600, 127.0372)]
    assert "multi-shared-start" in rules_of(cluster.analyze(near))
    assert "multi-shared-start" not in rules_of(cluster.analyze(far))


def test_home_inferred_when_three_close_files():
    files = [track(f"{i}.gpx", HOME[0] + i * 0.00002, HOME[1] + i * 0.00002) for i in range(3)]
    report = cluster.analyze(files)
    assert "multi-home-inferred" in rules_of(report)
    assert report.start_clusters[0].precision() in ("건물 한 채", "골목")


def test_two_files_do_not_infer_building():
    files = [track("a.gpx", *HOME), track("b.gpx", *HOME)]
    assert "multi-home-inferred" not in rules_of(cluster.analyze(files))


def test_shared_end():
    # 끝점이 같은 자리로 오는 파일들
    files = []
    for i in range(3):
        parsed = parse_bytes(gpx_text(straight(5, lat0=HOME[0] + 0.01 * i, lon0=127.0),
                                      time=False).encode(), path=f"{i}.gpx")
        files.append(parsed)
    report = cluster.analyze(files)
    assert isinstance(report.end_clusters, list)


def test_cluster_spread_is_meters():
    files = [track("a.gpx", HOME[0], HOME[1]), track("b.gpx", HOME[0] + 0.0001, HOME[1])]
    report = cluster.analyze(files)
    assert report.start_clusters[0].spread == pytest.approx(5.56, rel=0.2)


def test_cluster_files_count_unique():
    files = [track("same.gpx", *HOME), track("same.gpx", *HOME)]
    report = cluster.analyze(files)
    assert report.files == 2


def test_unreadable_files_are_skipped():
    broken = parse_bytes(b"<gpx>", path="broken.gpx")
    files = [track("a.gpx", *HOME), broken]
    report = cluster.analyze(files)
    assert report.files == 2
    assert len(report.starts) == 1


def test_to_dict():
    files = [track(f"{i}.gpx", HOME[0], HOME[1]) for i in range(2)]
    data = cluster.analyze(files).to_dict()
    assert data["files"] == 2
    assert data["start_clusters"]


def test_candidates_ranked_without_coordinates():
    files = [track(f"{i}.gpx", HOME[0], HOME[1]) for i in range(3)]
    candidates = cluster.Candidates(cluster.analyze(files)).ranked()
    assert candidates
    assert "center" not in candidates[0]
    assert candidates[0]["files"] == 3


def test_candidates_empty_report():
    assert cluster.Candidates(None).ranked() == []


def test_grid_key_boundary_is_100m_ish():
    a = geo.grid_key(37.5447, 127.0372)
    b = geo.grid_key(37.5457, 127.0372)
    assert a != b
