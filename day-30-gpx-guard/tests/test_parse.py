"""GPX 읽기 — 잘 읽는 것보다 '읽지 못한 것을 통과로 바꾸지 않는 것'이 중요하다."""

from __future__ import annotations

from datetime import timezone

import pytest

from gpx_guard import gpx
from gpx_guard.gpx import local, parse_bytes, parse_file, parse_time

from conftest import gpx_text, straight


def test_local_strips_namespace():
    assert local("{http://www.topografix.com/GPX/1/1}trkpt") == "trkpt"
    assert local("trkpt") == "trkpt"


@pytest.mark.parametrize("text,naive_expected", [
    ("2026-12-01T00:00:00Z", False),
    ("2026-12-01T00:00:00+09:00", False),
    ("2026-12-01T00:00:00.123Z", False),
    ("2026-12-01 00:00:00", True),
    ("2026-12-01T00:00:00", True),
    ("", None),
    (None, None),
    ("어제", None),
    ("2026-13-01T00:00:00Z", None),
])
def test_parse_time(text, naive_expected):
    stamp, naive = parse_time(text)
    if naive_expected is None:
        assert stamp is None
    else:
        assert stamp is not None
        assert naive is not naive_expected


def test_parse_time_offset_applied():
    stamp, _ = parse_time("2026-12-01T09:00:00+09:00")
    assert stamp.astimezone(timezone.utc).hour == 0


def test_parse_time_naive_is_utc():
    stamp, naive = parse_time("2026-12-01T09:00:00")
    assert stamp.tzinfo == timezone.utc
    assert naive is False


def test_parse_basic():
    parsed = parse_bytes(gpx_text(straight(5), trk_name="달리기").encode())
    assert parsed.parse_error == ""
    assert len(parsed.points) == 5
    assert parsed.tracks[0].name == "달리기"
    assert parsed.version == "1.1"


def test_parse_gpx10_metadata():
    text = ('<?xml version="1.0"?><gpx version="1.0" creator="Old">'
            "<name>옛 파일</name><author><name>홍길동</name></author>"
            "<trk><trkseg><trkpt lat=\"37.5\" lon=\"127.0\"><ele>10</ele>"
            "<time>2026-01-01T00:00:00Z</time></trkpt></trkseg></trk></gpx>")
    parsed = parse_bytes(text.encode())
    assert parsed.version == "1.0"
    assert parsed.metadata["name"] == "옛 파일"
    assert parsed.metadata["author_name"] == "홍길동"
    assert len(parsed.points) == 1


def test_parse_metadata_author_and_link():
    parsed = parse_bytes(gpx_text(straight(2), author_name="김병권",
                                  author_email="a@b.c", metadata_name="이름",
                                  desc="설명").encode())
    assert parsed.metadata["author_name"] == "김병권"
    assert parsed.metadata["author_email"] == "a@b.c"
    assert parsed.metadata["name"] == "이름"
    assert parsed.metadata["desc"] == "설명"


def test_parse_doctype_is_refused():
    text = ('<?xml version="1.0"?><!DOCTYPE gpx [<!ENTITY a "aaaa">]>'
            '<gpx version="1.1" creator="x"><trk><trkseg>'
            '<trkpt lat="1" lon="2"/></trkseg></trk></gpx>')
    parsed = parse_bytes(text.encode())
    assert parsed.doctype is True
    assert "DOCTYPE" in parsed.parse_error
    assert parsed.points == []


def test_parse_broken_xml():
    parsed = parse_bytes(b"<gpx><trk>")
    assert parsed.parse_error
    assert parsed.points == []


def test_parse_wrong_root():
    parsed = parse_bytes(b"<kml><Document/></kml>")
    assert "루트" in parsed.parse_error


def test_parse_empty():
    parsed = parse_bytes(b'<gpx version="1.1" creator="x"></gpx>')
    assert parsed.parse_error == ""
    assert parsed.points == []
    assert parsed.waypoints == []


def test_parse_bad_coordinates_are_counted():
    text = gpx_text([])
    text = text.replace("<trk>", '<trk><trkseg><trkpt lat="999" lon="2"/></trkseg>')
    parsed = parse_bytes(text.encode())
    assert parsed.bad_points == 1
    assert parsed.points == []


def test_parse_missing_coordinate_attribute():
    text = ('<gpx version="1.1" creator="x"><trk><trkseg><trkpt lon="2"/>'
            '</trkseg></trk></gpx>')
    parsed = parse_bytes(text.encode())
    assert parsed.bad_points == 1


def test_parse_bom_is_noted():
    text = '\ufeff' + gpx_text(straight(2))
    parsed = parse_bytes(text.encode("utf-8"))
    assert parsed.has_bom is True
    assert parsed.points


def test_parse_bad_encoding_falls_back():
    text = gpx_text(straight(2)).encode("utf-8")
    parsed = parse_bytes(text.replace(b"UTF-8", b"EUC-KR"))
    assert parsed.parse_error == "" or parsed.points


def test_parse_namespaces_are_ignored():
    text = ('<g:gpx xmlns:g="http://www.topografix.com/GPX/1/1" version="1.1" creator="x">'
            '<g:trk><g:trkseg><g:trkpt lat="37.5" lon="127.0">'
            '<g:ele>1</g:ele></g:trkpt></g:trkseg></g:trk></g:gpx>')
    parsed = parse_bytes(text.encode())
    assert len(parsed.points) == 1
    assert parsed.points[0].ele == 1.0


def test_parse_point_extensions():
    text = gpx_text([(37.5, 127.0, 10, "2026-01-01T00:00:00Z")],
                    ext="<extensions><gpxtpx:TrackPointExtension>"
                        "<gpxtpx:hr>150</gpxtpx:hr></gpxtpx:TrackPointExtension></extensions>")
    parsed = parse_bytes(text.encode())
    assert parsed.points[0].ext["TrackPointExtension/hr"] == "150"


def test_parse_gpx10_accuracy_fields():
    text = ('<gpx version="1.0" creator="x"><trk><trkseg><trkpt lat="1" lon="2">'
            "<hdop>9.5</hdop><sat>4</sat></trkpt></trkseg></trk></gpx>")
    parsed = parse_bytes(text.encode())
    assert parsed.points[0].ext["hdop"] == "9.5"
    assert parsed.points[0].ext["sat"] == "4"


def test_parse_track_extensions():
    text = gpx_text(straight(2),
                    track_ext="<extensions><gpxdata:serial>ABC123</gpxdata:serial></extensions>")
    parsed = parse_bytes(text.encode())
    assert "serial" in parsed.tracks[0].extensions


def test_parse_waypoints():
    text = gpx_text(straight(2), waypoints=[(37.5, 127.0, "집"), (37.6, 127.1, "회사")])
    parsed = parse_bytes(text.encode())
    assert len(parsed.waypoints) == 2
    assert parsed.waypoints[0].name == "집"


def test_parse_routes():
    text = ('<gpx version="1.1" creator="x"><rte><rtept lat="37.5" lon="127.0"/>'
            '<rtept lat="37.6" lon="127.1"/></rte><trk><trkseg>'
            '<trkpt lat="37.5" lon="127.0"/></trkseg></trk></gpx>')
    parsed = parse_bytes(text.encode())
    assert len(parsed.routes) == 1
    assert len(parsed.routes[0]) == 2


def test_parse_segments_are_kept_separate():
    text = gpx_text([], segments=[straight(3), straight(4)])
    parsed = parse_bytes(text.encode())
    assert len(parsed.tracks[0].segments) == 2
    assert [len(s.points) for s in parsed.tracks[0].segments] == [3, 4]


def test_parse_multiple_tracks():
    text = ('<gpx version="1.1" creator="x">'
            + "<trk><name>A</name><trkseg><trkpt lat=\"37.5\" lon=\"127.0\"/></trkseg></trk>"
            + "<trk><name>B</name><trkseg><trkpt lat=\"37.6\" lon=\"127.1\"/></trkseg></trk>"
            + "</gpx>")
    parsed = parse_bytes(text.encode())
    assert [t.name for t in parsed.tracks] == ["A", "B"]
    assert len(parsed.points) == 2


def test_parse_naive_time_flag():
    text = ('<gpx version="1.1" creator="x"><trk><trkseg><trkpt lat="1" lon="2">'
            "<time>2026-01-01T00:00:00</time></trkpt></trkseg></trk></gpx>")
    parsed = parse_bytes(text.encode())
    assert parsed.points[0].naive_time is True


def test_parse_timezone_time_is_not_naive():
    parsed = parse_bytes(gpx_text(straight(2)).encode())
    assert all(not p.naive_time for p in parsed.points)


def test_parse_file_missing_size_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(gpx, "MAX_BYTES", 10)
    path = tmp_path / "big.gpx"
    path.write_text(gpx_text(straight(5)), encoding="utf-8")
    parsed = parse_file(path)
    assert "너무 큽니다" in parsed.parse_error


def test_parse_point_limit(monkeypatch):
    monkeypatch.setattr(gpx, "MAX_POINTS", 3)
    parsed = parse_bytes(gpx_text(straight(10)).encode())
    assert "넘어" in parsed.parse_error


def test_count_helpers():
    parsed = parse_bytes(gpx_text([(37.5, 127.0, 10, "2026-01-01T00:00:00Z"),
                                   (37.6, 127.1, None, None)]).encode())
    assert parsed.count_times() == 1
    assert parsed.count_elevations() == 1


def test_text_fields_include_metadata_and_waypoints():
    parsed = parse_bytes(gpx_text(straight(2), trk_name="이름", waypoints=[(1, 2, "집")]).encode())
    where = dict(parsed.text_fields())
    assert where["trk[0]/name"] == "이름"
    assert where["wpt[0]/name"] == "집"


def test_parse_file_roundtrip(sample):
    parsed = parse_file(sample)
    assert parsed.parse_error == ""
    assert len(parsed.points) == 20


def test_parse_empty_waypoint_only():
    text = ('<gpx version="1.1" creator="x"><wpt lat="37.5" lon="127.0">'
            "<name>집</name></wpt></gpx>")
    parsed = parse_bytes(text.encode())
    assert parsed.points == []
    assert len(parsed.waypoints) == 1
