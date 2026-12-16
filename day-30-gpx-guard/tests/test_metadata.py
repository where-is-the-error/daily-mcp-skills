"""작성 정보·생체 — 좌표 밖에서 사람을 가리키는 것."""

from __future__ import annotations

import pytest

from gpx_guard import metadata
from gpx_guard.gpx import parse_bytes

from conftest import gpx_text, straight

HR = ("<extensions><gpxtpx:TrackPointExtension><gpxtpx:hr>140</gpxtpx:hr>"
      "</gpxtpx:TrackPointExtension></extensions>")
POWER = "<extensions><power>250</power></extensions>"
CAD = "<extensions><gpxtpx:TrackPointExtension><gpxtpx:cad>85</gpxtpx:cad></gpxtpx:TrackPointExtension></extensions>"
TEMP = "<extensions><gpxtpx:TrackPointExtension><gpxtpx:atemp>12</gpxtpx:atemp></gpxtpx:TrackPointExtension></extensions>"


def run(**kwargs):
    parsed = parse_bytes(gpx_text(straight(3), **kwargs).encode())
    return metadata.analyze(parsed)


def rules_of(report):
    return [f.rule for f in report.findings]


def test_creator_app_detected():
    report = run(creator="StravaGPX")
    assert report.app == "strava"
    assert "meta-creator-app" in rules_of(report)


def test_cleaned_creator_has_no_finding():
    report = run(creator="gpx-guard")
    assert "meta-creator-app" not in rules_of(report)


def test_author_name_and_email():
    report = run(author_name="김병권", author_email="a@b.c")
    assert "meta-author-name" in rules_of(report)
    assert "meta-author-email" in rules_of(report)


def test_author_email_is_masked():
    report = run(author_email="runner@example.com")
    finding = [f for f in report.findings if f.rule == "meta-author-email"][0]
    assert "runner" not in finding.evidence


def test_track_names_are_aggregated():
    text = ('<gpx version="1.1" creator="x">'
            + "".join(f"<trk><name>T{i}</name><trkseg><trkpt lat=\"37.5\" lon=\"127.{i}\"/>"
                      "</trkseg></trk>" for i in range(4))
            + "</gpx>")
    report = metadata.analyze(parse_bytes(text.encode()))
    names = [f for f in report.findings if f.rule == "meta-track-name"]
    assert len(names) == 1
    assert "4개" in names[0].message


def test_track_src():
    text = ('<gpx version="1.1" creator="x"><trk><src>Garmin Connect</src><trkseg>'
            '<trkpt lat="37.5" lon="127.0"/></trkseg></trk></gpx>')
    report = metadata.analyze(parse_bytes(text.encode()))
    assert "meta-creator-app" in rules_of(report)


def test_keywords_and_copyright():
    text = ('<gpx version="1.1" creator="x"><metadata><keywords>안산 출근</keywords>'
            "<copyright>김병권</copyright></metadata><trk><trkseg>"
            '<trkpt lat="37.5" lon="127.0"/></trkseg></trk></gpx>')
    report = metadata.analyze(parse_bytes(text.encode()))
    assert "meta-keywords" in rules_of(report)
    assert "meta-copyright" in rules_of(report)


def test_metadata_link():
    text = ('<gpx version="1.1" creator="x"><metadata><link href="https://strava.com/x"/>'
            "</metadata><trk><trkseg><trkpt lat=\"37.5\" lon=\"127.0\"/></trkseg></trk></gpx>")
    report = metadata.analyze(parse_bytes(text.encode()))
    assert "meta-link" in rules_of(report)


def test_heart_rate():
    report = run(ext=HR)
    assert "sens-heart-rate" in rules_of(report)


def test_power_cadence_temp():
    assert "sens-power" in rules_of(run(ext=POWER))
    assert "sens-cadence" in rules_of(run(ext=CAD))
    assert "sens-temperature" in rules_of(run(ext=TEMP))


def test_serial_number():
    report = run(track_ext="<extensions><serial>WAHOO-1234</serial></extensions>")
    assert "sens-serial" in rules_of(report)


def test_user_id():
    report = run(track_ext="<extensions><userId>8844221</userId></extensions>")
    assert "sens-user-id" in rules_of(report)


def test_extensions_summary():
    report = run(ext=HR)
    assert "sens-extensions" in rules_of(report)
    assert report.extensions


def test_no_extensions_no_sens():
    report = run()
    assert "sens-extensions" not in rules_of(report)


def test_to_dict():
    data = run(creator="Garmin").to_dict()
    assert data["creator"] == "Garmin"
    assert data["app"] == "garmin"


@pytest.mark.parametrize("creator,app", [
    ("StravaGPX", "strava"), ("Garmin Connect", "garmin"), ("OsmAnd 4.2", "osmand"),
    ("Komoot", "komoot"), ("My app", ""), ("", ""),
])
def test_app_name(creator, app):
    assert metadata.app_name(creator) == app


def test_point_extensions_counted():
    parsed = parse_bytes(gpx_text(straight(3), ext=HR).encode())
    assert parsed.point_extensions().get("TrackPointExtension/hr") == 3
