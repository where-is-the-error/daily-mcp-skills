"""액션 표 — service:Action 패턴·조회·펼치기·제안·접근 수준."""

from __future__ import annotations

import os

import pytest

from iam_guard import actions
from iam_guard.actions import (
    ActionDB,
    LEVEL_LABELS,
    get_db,
    level_summary,
    load_db,
    parse_pattern,
    sensitive_entries,
)


@pytest.fixture(scope="module")
def db() -> ActionDB:
    return get_db()


def test_data_table_loaded(db):
    assert db.error is None
    assert len(db.list) >= 24000
    assert len(db.services) == 477
    assert db.lookup("s3:GetObject").name == "s3:GetObject"
    assert db.lookup("S3:getobject").name == "s3:GetObject"
    assert db.lookup("s3:Nope") is None


def test_access_levels(db):
    entry = db.lookup("iam:AttachRolePolicy")
    assert entry is not None and "P" in entry.levels
    assert "Permissions management" in entry.level_labels()
    assert set(LEVEL_LABELS) == set("LRWPTU")
    g = db.lookup("s3:GetObject")
    assert "R" in g.levels


def test_parse_pattern_valid_forms():
    p = parse_pattern("s3:GetObject")
    assert p.valid and not p.is_all and p.wildcard_kind == "" and p.service == "s3"
    assert parse_pattern("*").is_all
    svc = parse_pattern("s3:*")
    assert svc.valid and svc.wildcard_kind == "service"
    part = parse_pattern("s3:Get*")
    assert part.valid and part.wildcard_kind == "partial" and part.has_wildcard
    q = parse_pattern("s3:Get?bject")
    assert q.valid and q.wildcard_kind == "partial"


def test_parse_pattern_invalid_forms():
    assert not parse_pattern("").valid and parse_pattern("").error_kind == "syntax"
    assert not parse_pattern("s3GetObject").valid
    assert not parse_pattern("s3:Get:Object").valid
    assert not parse_pattern("a:b:c").valid
    chars = parse_pattern("s3:Get$Object")
    assert not chars.valid and chars.error_kind == "chars"
    assert not parse_pattern("s*:GetObject").valid


def test_whitespace_and_case_flags():
    p = parse_pattern(" s3:GetObject ")
    assert p.has_whitespace and p.text == "s3:GetObject"
    up = parse_pattern("S3:GetObject")
    assert up.valid and not up.service_case_ok


def test_expand_service_and_partial(db):
    s3_all = db.expand("s3", "*")
    assert len(s3_all) > 100 and all(e.service == "s3" for e in s3_all)
    get_star = db.expand("s3", "Get*")
    assert any(e.name == "s3:GetObject" for e in get_star)
    assert all(e.action.lower().startswith("get") for e in get_star)
    assert db.expand("s3", "GetObject") == [db.lookup("s3:GetObject")]
    assert db.expand("s3", "Zzz*") == []
    assert db.expand("nope", "*") == []


def test_suggest_and_service_suggest(db):
    assert "s3:GetObject" in db.suggest("s3", "GetObjct")
    assert any("s3" in s for s in db.service_suggest("s3"))
    assert db.suggest("s3", "GetObjectXyzAbc") is not None


def test_level_summary_and_sensitive(db):
    entries = db.expand("iam", "*")
    summary = level_summary(entries)
    assert summary.get("P", 0) > 50
    sens = sensitive_entries(entries)
    assert len(sens) == summary["P"]
    assert all("P" in e.levels for e in sens)


def test_missing_and_broken_db(tmp_path, monkeypatch):
    empty = load_db(tmp_path / "missing.tsv.gz")
    assert empty.error and empty.list == []
    assert empty.lookup("s3:GetObject") is None
    assert empty.expand("s3", "*") == []
    broken = tmp_path / "broken.tsv.gz"
    broken.write_bytes(b"not gzip")
    bad = load_db(broken)
    assert bad.error


def test_env_override_and_cache(monkeypatch, tmp_path):
    import gzip

    path = tmp_path / "tiny.tsv.gz"
    with gzip.open(path, "wb") as fh:
        fh.write(b"# header\ns3:GetObject\tR\ns3:PutObject\tW\n")
    monkeypatch.setenv("IAM_GUARD_ACTION_DB", str(path))
    actions.reset_cache()
    try:
        tiny = get_db()
        assert tiny.error is None
        assert len(tiny.list) == 2
        assert tiny.services == {"s3"}
        assert tiny.lookup("s3:PutObject").levels == "W"
    finally:
        actions.reset_cache()


def test_empty_table_is_error(tmp_path):
    import gzip

    path = tmp_path / "empty.tsv.gz"
    with gzip.open(path, "wb") as fh:
        fh.write(b"# only header\n")
    db = load_db(path)
    assert db.error == "액션 표가 비었다"
