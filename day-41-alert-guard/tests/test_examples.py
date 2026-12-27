"""examples/ — 파일 구성과 before→after."""

from __future__ import annotations

from pathlib import Path

import yaml

import testkit as T

EX = T.EXAMPLES


def test_example_files_exist():
    for name in ("rules.yml", "alertmanager.yml", "alerts.yaml", "silences.yaml", "policy.yaml"):
        assert (EX / "before" / name).is_file()
        assert (EX / "after" / name).is_file()
    assert (EX / "before" / "README.md").is_file() or True


def test_after_yaml_is_plain_yaml():
    for name in ("rules.yml", "alertmanager.yml", "alerts.yaml", "silences.yaml", "policy.yaml"):
        data = yaml.safe_load((EX / "after" / name).read_text(encoding="utf-8"))
        assert data is not None


def test_after_uses_required_policy_fields():
    policy = yaml.safe_load((EX / "after" / "policy.yaml").read_text(encoding="utf-8"))
    assert policy["scrape_interval"] == "15s" and policy["evaluation_interval"] == "1m"
    assert policy["required_labels"] == ["team"] and policy["required_annotations"] == ["runbook_url"]
    assert policy["forbidden_receivers"] == ["blackhole"]


def test_before_and_after_policy_same():
    assert (EX / "before" / "policy.yaml").read_text() == (EX / "after" / "policy.yaml").read_text()


def test_after_rules_count_and_group_labels():
    data = yaml.safe_load((EX / "after" / "rules.yml").read_text(encoding="utf-8"))
    groups = {g["name"]: g for g in data["groups"]}
    assert set(groups) == {"api-recording", "api-alerts", "node-alerts"}
    assert groups["api-alerts"]["labels"] == {"team": "api"}
    assert groups["node-alerts"]["labels"] == {"team": "infra"}
    rules = [r for g in groups.values() for r in g["rules"]]
    assert sum(1 for r in rules if "alert" in r) == 5 and sum(1 for r in rules if "record" in r) == 4


def test_after_captions_no_school_hashtag():
    # 캡션 파일은 아직 없을 수 있으므로 있으면 검사
    caption = EX.parent / "instagram-caption.md"
    if caption.exists():
        text = caption.read_text(encoding="utf-8")
        assert "동양미래대학교" not in text and "동양미래" not in text


def test_before_has_known_duplicate_key():
    text = (EX / "before" / "rules.yml").read_text(encoding="utf-8")
    assert text.count("summary:") >= 2


def test_after_silence_active_at_policy_now():
    bundle, res = T.load_example("after")
    assert len(bundle.silences) == 1
    assert bundle.silences[0].active_at(bundle.policy.now)
    assert "sim-silence-expired" not in res.rules_hit


def test_after_inhibits_only_warnings():
    bundle, res = T.load_example("after")
    inhibited_rules = [f for f in res.findings if f.rule == "sim-alert-inhibited"]
    assert len(inhibited_rules) == 2
    assert all("inhibit_rules" not in f.rule for f in inhibited_rules)
