"""파일 하나·여러 파일 — 점수와 판정이 규칙에서 나오는가."""

from __future__ import annotations

import math

import pytest

from gpx_guard import bundle, report, scrub
from gpx_guard.gpx import parse_bytes

from conftest import gpx_text, straight

HOME = (37.5447, 127.0372)


def loop(n: int = 50, radius: float = 0.004):
    out = []
    for i in range(n):
        t = i / (n - 1)
        r = radius * abs(math.sin(math.pi * t))
        out.append((HOME[0] + r * math.sin(2 * math.pi * t),
                    HOME[1] + r * math.cos(2 * math.pi * t),
                    20.0, f"2026-01-01T00:{i // 60:02d}:{i % 60:02d}+09:00"))
    return out


def test_audit_readable(sample):
    audit = bundle.audit_file(sample)
    assert audit.readable
    assert audit.measurement.points == 20
    assert 0 <= audit.score <= 100
    assert audit.verdict in ("통과", "주의", "보류")


def test_audit_counts_match_findings(sample):
    audit = bundle.audit_file(sample)
    seen = audit.counts()
    assert sum(seen.values()) == len(audit.findings)


def test_score_is_weighted(sample):
    audit = bundle.audit_file(sample)
    expected = max(0, 100 - 10 * audit.counts()["block"] - 3 * audit.counts()["warn"])
    assert audit.score == expected


def test_verdict_pending_when_block(tmp_path):
    path = tmp_path / "trip.gpx"
    path.write_text(gpx_text(loop(), author_name="김병권", trk_name="집에서 출발"),
                    encoding="utf-8")
    audit = bundle.audit_file(path)
    assert audit.verdict == "보류"
    assert audit.counts()["block"] >= 2


def test_round_trip_finding(tmp_path):
    path = tmp_path / "trip.gpx"
    path.write_text(gpx_text(loop()), encoding="utf-8")
    audit = bundle.audit_file(path)
    assert any(f.rule == "priv-round-trip" for f in audit.findings)


def test_unreadable_file_is_pending(tmp_path):
    path = tmp_path / "broken.gpx"
    path.write_text("<gpx><trk>", encoding="utf-8")
    audit = bundle.audit_file(path)
    assert audit.readable is False
    assert audit.verdict == "보류"
    assert any(f.rule == "fmt-unreadable" for f in audit.findings)


def test_doctype_file_is_pending(tmp_path):
    path = tmp_path / "doctype.gpx"
    path.write_text('<!DOCTYPE gpx><gpx version="1.1" creator="x"><trk><trkseg>'
                    '<trkpt lat="1" lon="2"/></trkseg></trk></gpx>', encoding="utf-8")
    audit = bundle.audit_file(path)
    assert any(f.rule == "fmt-doctype" for f in audit.findings)


def test_empty_file_finding(tmp_path):
    path = tmp_path / "empty.gpx"
    path.write_text('<gpx version="1.1" creator="x"></gpx>', encoding="utf-8")
    audit = bundle.audit_file(path)
    assert any(f.rule == "fmt-empty" for f in audit.findings)


def test_wrong_version(tmp_path):
    path = tmp_path / "v2.gpx"
    path.write_text(gpx_text(straight(3), version="2.0"), encoding="utf-8")
    audit = bundle.audit_file(path)
    assert any(f.rule == "fmt-version-unknown" for f in audit.findings)


def test_missing_creator(tmp_path):
    path = tmp_path / "n.gpx"
    path.write_text(gpx_text(straight(3), creator=""), encoding="utf-8")
    audit = bundle.audit_file(path)
    assert any(f.rule == "fmt-creator-missing" for f in audit.findings)


def test_no_tracks_only_waypoints(tmp_path):
    path = tmp_path / "w.gpx"
    path.write_text('<gpx version="1.1" creator="x"><wpt lat="37.5" lon="127.0">'
                    "<name>집</name></wpt></gpx>", encoding="utf-8")
    audit = bundle.audit_file(path)
    assert any(f.rule == "fmt-no-tracks" for f in audit.findings)


def test_short_track(tmp_path):
    path = tmp_path / "s.gpx"
    path.write_text(gpx_text([(37.5, 127.0, 10, "2026-01-01T00:00:00Z"),
                              (37.5001, 127.0, 10, "2026-01-01T00:01:00Z")]), encoding="utf-8")
    audit = bundle.audit_file(path)
    assert any(f.rule == "mea-short" for f in audit.findings)


def test_bounds_mismatch(tmp_path):
    text = gpx_text(straight(5)).replace(
        "<trk>", '<metadata><bounds minlat="1" minlon="1" maxlat="2" maxlon="2"/></metadata><trk>')
    path = tmp_path / "b.gpx"
    path.write_text(text, encoding="utf-8")
    audit = bundle.audit_file(path)
    assert any(f.rule == "meta-bounds-mismatch" for f in audit.findings)


def test_home_option(tmp_path):
    path = tmp_path / "h.gpx"
    path.write_text(gpx_text(straight(5, lat0=37.5005)), encoding="utf-8")
    audit = bundle.audit_file(path, home=(37.5005, 127.0))
    assert any(f.rule == "priv-home-near" for f in audit.findings)


def test_tz_option(tmp_path):
    path = tmp_path / "t.gpx"
    path.write_text(gpx_text(straight(3)), encoding="utf-8")
    audit = bundle.audit_file(path, tz="Asia/Seoul")
    assert audit.routine.hour == 9


def test_to_dict(sample):
    data = bundle.audit_file(sample).to_dict()
    for key in ("path", "score", "verdict", "counts", "measurement", "findings"):
        assert key in data


def test_of_area_filters(sample):
    audit = bundle.audit_file(sample)
    for area in ("fmt", "mea", "qual", "priv", "meta", "text", "sens", "way", "rout"):
        for finding in audit.of_area(area):
            assert finding.rule in {rule.rule for rule in __import__(
                "gpx_guard.rules", fromlist=["x"]).by_area(area)}


def test_sorted_puts_blocks_first(sample):
    audit = bundle.audit_file(sample)
    severities = [f.severity for f in audit.sorted()]
    assert severities == sorted(severities, key=lambda s: {"block": 0, "warn": 1, "info": 2}[s])


def test_scan_multiple_files(tmp_path):
    for i in range(3):
        (tmp_path / f"{i}.gpx").write_text(
            gpx_text(straight(10, lat0=37.5447 + i * 0.00001),
                     author_name="김병권"), encoding="utf-8")
    result = bundle.scan(tmp_path, tz="Asia/Seoul")
    assert len(result.audits) == 3
    assert result.clusters.files == 3
    assert result.summary()["files"] == 3
    assert result.worst == "보류"


def test_scan_dir_recursive(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "a.gpx").write_text(gpx_text(straight(5)), encoding="utf-8")
    (tmp_path / "b.gpx").write_text(gpx_text(straight(5)), encoding="utf-8")
    assert len(bundle.scan(tmp_path).audits) == 2


def test_scan_missing_dir():
    with pytest.raises(FileNotFoundError):
        bundle.scan("/nonexistent/path")


def test_scan_empty_dir(tmp_path):
    with pytest.raises(FileNotFoundError):
        bundle.scan(tmp_path)


def test_scan_to_dict(tmp_path):
    (tmp_path / "a.gpx").write_text(gpx_text(straight(5)), encoding="utf-8")
    data = bundle.scan(tmp_path).to_dict()
    assert data["summary"]["files"] == 1
    assert data["files"]


def test_report_brief_contains_score(sample):
    text = report.render_brief(bundle.audit_file(sample))
    assert "/100" in text and "판정" in text


def test_report_summary_contains_limits(sample):
    text = report.render_summary(bundle.audit_file(sample))
    assert "한계" in text


def test_report_measure(sample):
    text = report.render_measure(bundle.audit_file(sample))
    assert "거리" in text and "m" in text


def test_report_place(tmp_path):
    path = tmp_path / "l.gpx"
    path.write_text(gpx_text(loop()), encoding="utf-8")
    text = report.render_place(bundle.audit_file(path))
    assert "왕복" in text


def test_report_area_unknown_rule_list(tmp_path):
    path = tmp_path / "l.gpx"
    path.write_text(gpx_text(loop()), encoding="utf-8")
    text = report.render_area(bundle.audit_file(path), "priv")
    assert "priv-round-trip" in text


def test_report_scan(tmp_path):
    (tmp_path / "a.gpx").write_text(gpx_text(straight(5)), encoding="utf-8")
    (tmp_path / "b.gpx").write_text(gpx_text(straight(5)), encoding="utf-8")
    text = report.render_scan(bundle.scan(tmp_path))
    assert "파일 2개" in text


def test_report_clean(tmp_path):
    path = tmp_path / "l.gpx"
    path.write_text(gpx_text(loop(), trk_name="집에서"), encoding="utf-8")
    cleaned = scrub.clean_and_verify(path, tmp_path / "out.gpx", radius=300, strip_time=True)
    text = report.render_clean(cleaned)
    assert "→" in text and "남은 규칙" in text


def test_report_json_is_json(sample):
    import json
    data = json.loads(report.render_json(bundle.audit_file(sample).to_dict()))
    assert data["score"] >= 0
