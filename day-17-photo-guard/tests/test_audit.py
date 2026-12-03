"""점수·판정 — 많이 걸렸다가 아니라 무엇이 걸렸나."""

from __future__ import annotations

from conftest import photo_stub

from photo_guard import model, rules
from photo_guard.audit import FREE_RULES, audit


def test_clean_photo_scores_100(gps_path, img_dir):
    photo = model.load(img_dir / "clean.jpg")
    a = audit(photo)
    assert a.score == 100
    assert a.verdict == "통과"
    assert a.counts()["block"] == 0


def test_gps_photo_is_held(gps_photo):
    a = audit(gps_photo)
    assert a.verdict == "보류"
    assert a.score == 0
    assert len(a.blocks) >= 5


def test_warn_only_is_caution(png_path):
    a = audit(model.load(png_path))
    assert a.verdict == "주의"
    assert a.counts()["block"] == 0
    assert 0 < a.score < 100


def test_unsupported_format_is_held(tmp_path):
    path = tmp_path / "x.heic"
    path.write_bytes(b"\x00\x00\x00\x18ftypheic" + b"\x00" * 40)
    a = audit(model.load(path))
    assert a.verdict == "보류"


def test_no_metadata_is_free():
    photo = photo_stub()
    a = audit(photo)
    assert "no-metadata" in {f.rule.id for f in a.findings}
    assert a.score == 100
    assert "no-metadata" in FREE_RULES


def test_counts_and_groups(gps_photo):
    a = audit(gps_photo)
    counts = a.counts()
    assert counts["block"] == len(a.blocks)
    assert counts["warn"] == len(a.warns)
    assert counts["info"] == len(a.infos)
    assert sum(counts.values()) == len(a.findings)


def test_by_domain_order(gps_photo):
    domains = [d for d, _ in audit(gps_photo).by_domain()]
    assert domains[0] == "위치"
    assert domains == [d for d in rules.DOMAINS if d in domains]


def test_triggered_is_unique_and_ordered(gps_photo):
    ids = audit(gps_photo).triggered()
    assert len(ids) == len(set(ids))
    assert ids[0] == "serial-number"  # 같은 심각도 안에서 도메인 순서(기기)가 먼저


def test_score_never_negative(gps_photo):
    assert audit(gps_photo).score >= 0


def test_score_ceiling_100():
    assert audit(photo_stub()).score <= 100
