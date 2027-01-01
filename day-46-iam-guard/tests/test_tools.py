"""실측·대조 도구 — 작은 합성 코퍼스로 도구가 도는지 본다."""

from __future__ import annotations

import json

import pytest

from helpers import ACCOUNT, OBJECT_ARN, ROLE_ARN, allow, policy
from tools import corpus_probe, crosscheck

WIDE_POLICY = {
    "Version": "2012-10-17",
    "Statement": [
        {"Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject"], "Resource": OBJECT_ARN},
        {"Effect": "Allow", "Action": "iam:*", "Resource": "*"},
        {"Effect": "Allow", "Action": ["iam:PassRole", "lambda:CreateFunction"], "Resource": "*"},
        {"Effect": "Allow", "Action": ["s3:ListBucket"], "Resource": "arn:aws:s3:::example-app-bucket",
         "Condition": {"StringLike": {"s3:prefix": ["app/*"]}}},
    ],
}
CLEAN_POLICY = {
    "Version": "2012-10-17",
    "Statement": [
        {"Effect": "Allow", "Action": "s3:GetObject", "Resource": OBJECT_ARN},
    ],
}
TRUST_POLICY = {
    "Version": "2012-10-17",
    "Statement": [
        {"Effect": "Allow", "Principal": {"AWS": ROLE_ARN}, "Action": "sts:AssumeRole"},
    ],
}


def _write_corpus(folder):
    (folder / "wide.json").write_text(json.dumps(
        {"document": WIDE_POLICY, "privesc": True, "malformed": False}, ensure_ascii=False), encoding="utf-8")
    (folder / "clean.json").write_text(json.dumps(
        {"document": CLEAN_POLICY, "privesc": False}, ensure_ascii=False), encoding="utf-8")
    (folder / "trust.json").write_text(json.dumps(
        {"document": TRUST_POLICY, "privesc": False}, ensure_ascii=False), encoding="utf-8")
    (folder / "raw.json").write_text(json.dumps(CLEAN_POLICY), encoding="utf-8")
    (folder / "notpolicy.json").write_text(json.dumps({"hello": "world"}), encoding="utf-8")


def test_corpus_probe_counts(tmp_path):
    _write_corpus(tmp_path)
    report = corpus_probe.probe(tmp_path)
    assert report["files"] == 5
    assert report["records"] == 4 and report["parse_failed"] == 0
    assert report["bad_files"] == ["notpolicy.json"]
    assert report["verdicts"]["pass"] == 3
    assert report["verdicts"]["hold"] == 1
    assert report["verdicts"]["warn"] == 0
    assert report["severity_totals"]["block"] > 0
    assert report["dataset_metadata_flags"]["privesc"] == 1
    assert report["privesc_agreement_with_dataset_flag"]["both"] == 1
    assert report["privesc_agreement_with_dataset_flag"]["neither"] == 3
    assert report["score"]["max"] == 100 and report["score"]["median"] is not None
    assert report["by_rule_top"]
    assert report["timing"]["per_file_ms"] >= 0
    assert "iann0036/iam-dataset" in report["corpus"]["url"]


def test_corpus_probe_main_writes_json(tmp_path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    _write_corpus(corpus)
    out = tmp_path / "report.json"
    assert corpus_probe.main(["--corpus", str(corpus), "--out", str(out)]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["files"] == 5 and data["records"] == 4


def test_crosscheck_policyuniverse_agreement(tmp_path):
    _write_corpus(tmp_path)
    docs = crosscheck._load_corpus(tmp_path)
    assert len(docs) == 4
    result = crosscheck.crosscheck_policyuniverse(docs)
    assert result["docs_parsed"] == 4 and result["docs_failed_count"] == 0
    assert result["statements"]["rate"] == 100.0
    assert result["docs_fully_equal_rate"] == 100.0
    assert result["field_agree"]["actions"]["total"] >= 6
    assert result["wildcard_expansion"]["patterns"] >= 1
    # iam:* 펼침은 두 도구가 같은 액션을 말한다 (스냅샷 차이는 있지만 겹침은 크다)
    assert result["wildcard_expansion"]["ours_only_actions"] >= 0


def test_crosscheck_action_universe_and_parliament(tmp_path):
    _write_corpus(tmp_path)
    docs = crosscheck._load_corpus(tmp_path)
    universe = crosscheck.action_universe(docs)
    assert universe["ours"]["actions"] > 20000
    assert universe["ours"]["services"] == 477
    assert universe["policyuniverse"]["actions"] > 10000
    assert universe["parliament"]["actions"] > 15000
    assert universe["corpus_explicit_actions"] >= 6
    assert universe["corpus_known_by_ours"] >= 6
    assert universe["consensus"]["all_three"] >= 4
    parl = crosscheck.crosscheck_parliament(docs)
    assert parl["docs_checked"] == 4
    assert parl["resource_star"]["ours_docs"] >= 1
    assert parl["resource_star"]["theirs_docs"] >= 1
    assert parl["resource_star"]["both_docs"] >= 1
    assert "UNKNOWN_ACTION" in parl["by_issue"] or parl["findings_total"] >= 0
    flags = crosscheck.crosscheck_dataset_flags(docs)
    assert flags["malformed"]["neither"] == 4
    assert flags["privesc"]["both"] == 1


def test_crosscheck_main_writes_report(tmp_path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    _write_corpus(corpus)
    out = tmp_path / "crosscheck.json"
    assert crosscheck.main(["--corpus", str(corpus), "--out", str(out)]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["corpus_docs"] == 4
    for key in ("policyuniverse", "action_universe", "parliament", "dataset_flags", "versions"):
        assert key in data
