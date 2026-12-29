"""fix — 자동 수정본을 새 폴더에 쓰고 다시 잰다."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest

from helpers import EXAMPLES
from proto_guard import fix as fix_mod
from proto_guard.audit import audit_bundle
from proto_guard.bundle import load_bundle_dir

BEFORE = EXAMPLES / "before"
AFTER = EXAMPLES / "after"


def _hash_tree(root: Path) -> dict[str, str]:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def test_plan_splits_auto_and_manual():
    bundle = load_bundle_dir(BEFORE)
    result = audit_bundle(bundle)
    items = fix_mod.plan_fixes(bundle, result)
    auto = [i for i in items if i.auto]
    assert len(auto) == 7
    assert {i.rule for i in auto} == {
        "import-unused", "oneof-empty", "enum-value-number-duplicate",
        "diff-field-removed-unreserved", "diff-enum-value-removed-unreserved",
    }
    assert any(not i.auto for i in items)
    assert all(i.description for i in items)
    assert items[0].to_dict()["rule"] in {r.rule for r in items}


def test_write_fixed_creates_new_folder_and_rescores(tmp_path):
    before_hashes = _hash_tree(BEFORE)
    out = tmp_path / "fixed"
    outcome = fix_mod.write_fixed(BEFORE, out)
    assert _hash_tree(BEFORE) == before_hashes, "원본이 변하면 안 된다"
    assert outcome["files_changed"] == [
        "protos/acme/library/v1/library.proto",
        "protos/acme/library/v1/library_service.proto",
    ]
    assert len(outcome["applied"]) == 7
    before, after = outcome["before"], outcome["after"]
    assert before.counts["block"] == 64 and before.counts["warn"] == 34
    assert after.counts["block"] == 59 and after.counts["warn"] == 32
    comp = outcome["comparison"]
    assert comp["resolved_rule_count"] == 5
    assert comp["resolved_finding_count"] == 7
    assert comp["new_rules"] == []
    assert comp["new_notes"] == ["diff-enum-value-removed-reserved", "diff-field-removed-reserved"]
    after_rules = {f.rule for f in after.findings}
    for gone in ("oneof-empty", "enum-value-number-duplicate", "import-unused",
                 "diff-field-removed-unreserved", "diff-enum-value-removed-unreserved"):
        assert gone not in after_rules
    # 고친 파일 다시 읽기 — reserved/allow_alias/삭제가 텍스트에 반영
    lib = (out / "protos/acme/library/v1/library.proto").read_text()
    assert 'reserved "legacy_shelf";' in lib and "reserved 14;" in lib
    assert "option allow_alias = true;" in lib
    assert 'reserved "STATE_ARCHIVED";' in lib and "reserved 3;" in lib
    assert "oneof empty_pick" not in lib
    svc = (out / "protos/acme/library/v1/library_service.proto").read_text()
    assert 'reserved "next_page_token";' in svc
    assert 'import "google/protobuf/duration.proto";' not in svc
    assert 'import "google/protobuf/field_mask.proto";' not in svc
    # 다시 읽은 묶음이 실제로 파싱된다
    reloaded = load_bundle_dir(out)
    assert not reloaded.errors


def test_write_fixed_refuses_overwrite_and_unsafe_targets(tmp_path):
    out = tmp_path / "fixed"
    fix_mod.write_fixed(BEFORE, out)
    with pytest.raises(FileExistsError):
        fix_mod.write_fixed(BEFORE, out)
    with pytest.raises(ValueError):
        fix_mod.write_fixed(BEFORE, BEFORE)
    with pytest.raises(ValueError):
        fix_mod.write_fixed(BEFORE, BEFORE.parent)
    with pytest.raises(ValueError):
        fix_mod.write_fixed(BEFORE, BEFORE / "inside")
    with pytest.raises(FileNotFoundError):
        fix_mod.write_fixed(tmp_path / "nope", tmp_path / "x")


def test_write_fixed_on_clean_after_is_noop(tmp_path):
    out = tmp_path / "fixed-after"
    outcome = fix_mod.write_fixed(AFTER, out)
    assert outcome["applied"] == []
    assert outcome["files_changed"] == []
    assert outcome["comparison"]["resolved_rules"] == []
    assert outcome["comparison"]["new_rules"] == [] and outcome["comparison"]["new_notes"] == []
    assert outcome["after"].score == 100 and outcome["after"].verdict == "pass"


def test_compare_audits_reports_resolved_and_new():
    bundle = load_bundle_dir(BEFORE)
    before = audit_bundle(bundle)
    after = audit_bundle(load_bundle_dir(AFTER))
    comp = fix_mod.compare_audits(before, after)
    assert comp["score"] == [0, 100] and comp["verdict"] == ["hold", "pass"]
    assert comp["resolved_rule_count"] > 50
    assert comp["new_rules"] == [] and comp["new_notes"] == []
    assert comp["before_rules_hit"] == 80 and comp["after_rules_hit"] == 4


def test_fixable_flag_matches_auto_rules():
    from proto_guard.rule_defs import RULES
    for rid, rule in RULES.items():
        if rule.fixable:
            assert rid in fix_mod.AUTO_RULES
    for rid in fix_mod.AUTO_RULES:
        assert RULES[rid].fixable
