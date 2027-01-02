"""실측·대조 도구 — 오프라인으로 검증 가능한 부분 + 저장된 결과의 불변식."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from helpers import ROOT, audit

crosscheck = pytest.importorskip("crosscheck")
corpus_probe = pytest.importorskip("corpus_probe")


def test_looks_like_redis_acl(tmp_path):
    good = tmp_path / "users.acl"
    good.write_text("user app on #" + "a" * 64 + " ~app:* +get\n")
    assert corpus_probe.looks_like_redis_acl(good) is True
    comment = tmp_path / "commented.acl"
    comment.write_text("# comment\nuser app on >pw ~app:* +get\n")
    assert corpus_probe.looks_like_redis_acl(comment) is True
    mosq = tmp_path / "mosquitto.acl"
    mosq.write_text("user alice\ntopic read sensors/#\n")
    assert corpus_probe.looks_like_redis_acl(mosq) is False
    empty = tmp_path / "empty.acl"
    empty.write_text("")
    assert corpus_probe.looks_like_redis_acl(empty) is False


def test_predicted_start_failure_matches_rules():
    ok = audit("port 6379\nbind 127.0.0.1\nrequirepass Strong-Password-2027!x\nprotected-mode yes\n")
    assert crosscheck.predicted_start_failure(ok.findings) == []
    bad = audit("fooobar yes\nport 6379\nbind 127.0.0.1\n")
    assert crosscheck.predicted_start_failure(bad.findings) == ["file-unknown-directive"]
    aclbad = audit("aclfile u.acl\nport 6379\nbind 127.0.0.1\n", acl_text="user default off\n# c\n")
    assert "acl-file-comment-line" in crosscheck.predicted_start_failure(aclbad.findings)
    assert "net-bind-wildcard" not in crosscheck.STARTUP_RULES
    assert "auth-open-remote" not in crosscheck.STARTUP_RULES


def test_corpus_probe_on_tiny_corpus(tmp_path):
    corpus = tmp_path / "corpus"
    (corpus / "conf").mkdir(parents=True)
    (corpus / "acl").mkdir(parents=True)
    (corpus / "conf" / "a.conf").write_text("port 6379\nbind 127.0.0.1\nprotected-mode no\n")
    (corpus / "conf" / "b.conf").write_text("port 6379\nbind 0.0.0.0\nprotected-mode yes\n")
    (corpus / "acl" / "u.acl").write_text("# comment\nuser default off\nuser app on #" + "a" * 64 + " ~a:* +get\n")
    (corpus / "manifest.json").write_text(json.dumps([
        {"kind": "conf", "repo": "r/a", "path": "a.conf", "file": "a.conf"},
        {"kind": "conf", "repo": "r/b", "path": "b.conf", "file": "b.conf"},
        {"kind": "acl", "repo": "r/a", "path": "u.acl", "file": "u.acl"},
    ]))
    out = tmp_path / "report.json"
    assert corpus_probe.main(["--corpus", str(corpus), "--out", str(out)]) == 0
    report = json.loads(out.read_text())
    assert report["conf"]["files"] == 2 and report["conf"]["errors"] == 0
    assert report["conf"]["verdicts"].get("warn", 0) + report["conf"]["verdicts"].get("hold", 0) == 2
    assert report["acl"]["files"] == 1 and report["acl"]["redis_like"] == 1
    assert report["acl"]["comment_files"] == 1 and report["acl"]["blocked"] == 1


def test_saved_crosscheck_results_invariants():
    path = ROOT / "work" / "crosscheck.json"
    assert path.exists(), "work/crosscheck.json — tools/crosscheck.py 결과"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert "8.0.2" in data["redis"]
    assert data["acl"]["started"] is True
    assert data["acl"]["getuser_mismatch"] == 0 and data["acl"]["getuser_checked"] >= 15
    assert data["acl"]["dryrun_mismatch"] == 0 and data["acl"]["dryrun_match"] == data["acl"]["dryrun_cases"]
    assert data["acl"]["dryrun_cases"] >= 500
    assert data["acl"]["disabled_users_skipped"] >= 40
    assert data["config"]["mismatch"] == 0 and data["config"]["match"] == data["config"]["compared_values"]
    assert data["config"]["compared_values"] >= 700
    c = data["corpus_conf"]
    assert c["files"] == 130 and c["disagree"] == 0 and c["agree"] == c["compared"]
    assert c["env_dir_missing"] >= 1 and c["compared"] + c["env_dir_missing"] == c["files"]
    a = data["corpus_acl"]
    assert a["files"] == 83 and a["disagree"] == 0 and a["agree"] == a["files"]
    assert a["accepted"] + a["rejected"] == a["files"]


def test_saved_corpus_report_invariants():
    path = ROOT / "work" / "corpus-report.json"
    assert path.exists()
    data = json.loads(path.read_text(encoding="utf-8"))
    conf = data["conf"]
    assert conf["files"] == 130 and conf["errors"] == 0
    assert conf["directives"] >= 4700
    assert sum(conf["verdicts"].values()) == conf["files"]
    assert conf["median_ms"] < 50
    top = dict(conf["top_rules"])
    assert top.get("persist-sanitize-dump-payload-no", 0) == 130
    assert top.get("acl-default-nopass", 0) >= 50
    acl = data["acl"]
    assert acl["files"] == 83 and acl["redis_like"] >= 50
    assert acl["comment_files"] >= 10
    assert acl["clean"] + acl["blocked"] == acl["redis_like"]
    # 원문 파일 자체는 저장소에 없다
    assert not list((ROOT / "work").glob("*.conf")) and not list((ROOT / "work").glob("*.acl"))
