from __future__ import annotations

import json

import pytest

from helpers import AFTER_DIR, BEFORE_DIR, STRONG
from redis_guard.audit import audit_paths
from redis_guard.bundle import load_bundle
from redis_guard.fix import plan_fixes, write_fixed
from redis_guard.report import (acl_check_lines, acl_list_lines, area_lines, catalog_lines, compare_lines,
                                diff_lines, directives_lines, effective_lines, explain_rule, finding_lines,
                                fix_outcome_lines, fix_plan_lines, grouped_lines, header, overview_lines,
                                stats_dict, summary_line, user_explain_lines, users_lines)


@pytest.fixture(scope="module")
def before():
    return audit_paths([BEFORE_DIR])


@pytest.fixture(scope="module")
def after():
    return audit_paths([AFTER_DIR])


def test_header_and_summary(before, after):
    h = header(before)
    assert "redis.conf + users.acl" in h and "지시어 48개" in h and "사용자 24명" in h and "규칙 133종" in h
    assert "include 1개(못 읽음 1)" in h
    assert summary_line(before) == "점수 0/100 · 판정 보류 (막음 17 · 주의 72 · 참고 23 · 확인 0)"
    assert "점수 100/100 · 판정 통과" in summary_line(after)
    assert "지시어 43개" in header(after)


def test_finding_lines_limit_offset_and_filters(before, after):
    lines = finding_lines(before, limit=5)
    assert len(lines) == 6 and lines[0].startswith("■ [") and "나머지 107건" in lines[-1]
    lines = finding_lines(before, limit=3, offset=10)
    assert len(lines) == 4 and "나머지 99건" in lines[-1]
    block_only = finding_lines(before, limit=100, severity="block")
    assert all("■ [" in l for l in block_only) and len(block_only) == 17
    auth_only = finding_lines(before, limit=100, area="auth")
    assert all(("[auth-" in l or l.startswith("■ [")) for l in auth_only)
    assert finding_lines(after) == ["걸린 규칙이 없습니다."]


def test_grouped_and_area_lines(before, after):
    g = grouped_lines(before, limit=5)
    assert len(g) == 6 and g[0].startswith("■ [") or g[0].startswith("▲ [")
    assert "×" in g[0] and "나머지 규칙" in g[-1]
    assert grouped_lines(after) == ["걸린 규칙이 없습니다."]
    areas = area_lines(before)
    assert len(areas) == 10
    acl_line = next(a for a in areas if a.startswith("사용자·권한"))
    assert "64건" in acl_line
    assert any(a.startswith("TLS (tls) — 0건") for a in areas)


def test_catalog_and_explain_rule():
    cat = catalog_lines()
    assert any(l.startswith("■ 파일·문법 (file) — 23종") for l in cat)
    assert any("file-dataset-missing" in l for l in cat)
    assert cat[-2].startswith("규칙 133종 = 막음 34 · 주의 58 · 참고 38 · 확인 3")
    file_only = catalog_lines("file")
    assert any("file-" in l for l in file_only) and not any("acluser" in l for l in file_only)
    with pytest.raises(ValueError):
        catalog_lines("nope")
    exp = explain_rule("net-bind-wildcard")
    assert "[net-bind-wildcard]" in exp[0] and "네트워크" in exp[1] and "보는 것" in exp[2]
    assert "자동 수정" in explain_rule("acl-plaintext-password")[3]
    with pytest.raises(ValueError):
        explain_rule("no-such-rule")


def test_overview_lists_limits_and_tools():
    ov = "\n".join(overview_lines(tool_count=26))
    assert "redis-guard" in ov and "판정하지 않는 것" in ov and "툴 26개" in ov
    assert "ACL DRYRUN" in ov and "Redis 6.2" in ov and "loadmodule" in ov


def test_effective_and_directives_mask_secrets(before, after):
    eff = effective_lines(before, keyword="requirepass")
    assert any("requirepass = (비밀번호 있음" in l for l in eff) and not any("admin1234" in l for l in eff)
    eff_all = "\n".join(effective_lines(before, limit=10))
    assert "유효 설정" in eff_all and "나머지" in eff_all
    assert effective_lines(after, keyword="protected-mode")[1].strip() == "protected-mode = yes"
    ds = "\n".join(directives_lines(before, limit=200))
    assert "admin1234" not in ds and "requirepass" in ds and "include 1개" in ds
    assert "user" in ds
    assert directives_lines(after, limit=3)[0].startswith("지시어 43개")


def test_users_lines_and_acl_list(before, after):
    lines = users_lines(after)
    assert lines[0] == "사용자 4명"
    app = next(l for l in lines if l.strip().startswith("app"))
    assert "on" in app and "비밀번호 해시 1개" in app and "~app:*" in app and "&app:events:*" in app
    limited = users_lines(before, limit=3)
    assert "나머지 21명" in limited[-1]
    lst = acl_list_lines(after)
    assert lst[0] == "user default off resetchannels -@all"
    assert any(l.startswith("user app on #") for l in lst)
    assert not any("Strong" in l for l in lst)


def test_user_explain_and_acl_check_lines(after, before):
    lines = user_explain_lines(after, "worker", limit=10)
    assert lines[0].startswith("사용자 worker · on")
    assert any("키: ~jobs:*" in l for l in lines)
    assert any("채널: &jobs:queue:*" in l for l in lines)
    assert any("명령 규칙: -@all +@read +@write -@dangerous -@admin" in l for l in lines)
    assert any("위험 0 · 관리 0" in l for l in lines)
    with pytest.raises(ValueError):
        user_explain_lines(after, "ghost")
    ok = acl_check_lines(after, "app", "GET", keys="app:1")
    assert "허용" in ok[0] and "root" in ok[0] and "+@read" in ok[0]
    denied = acl_check_lines(after, "app", "GET", keys="read:1")
    assert "거부" in denied[0] and "read:1" in denied[0]
    wrong = acl_check_lines(after, "reader", "SET", keys="read:1")
    assert "거부" in wrong[0]
    pub_denied = acl_check_lines(after, "app", "PUBLISH", channel="app:events:x")
    assert "거부" in pub_denied[0] and "publish" in pub_denied[0]
    from helpers import audit as _audit
    from helpers import STRONG_HASH as _H
    pubres = _audit("aclfile u.acl\nport 6379\nbind 127.0.0.1\n",
                    acl_text=f"user default off\nuser pub on #{_H} ~events:* &app:events:* -@all +publish\n")
    pub_ok = acl_check_lines(pubres, "pub", "PUBLISH", channel="app:events:x")
    assert "허용" in pub_ok[0] and "+publish" in pub_ok[0]
    pub_bad = acl_check_lines(pubres, "pub", "PUBLISH", channel="other")
    assert "거부" in pub_bad[0] and "other" in pub_bad[0]
    sel = acl_check_lines(after, "default", "GET", keys="x")
    assert "거부" in sel[0] and "꺼져" in sel[0]
    keyed_no_keys = acl_check_lines(after, "app", "GET")
    assert "키를 주지 않아" in keyed_no_keys[1]
    assert "거부" in acl_check_lines(before, "reader", "DEL", keys="read:1")[0]
    with pytest.raises(ValueError):
        acl_check_lines(after, "ghost", "GET")


def test_fix_and_compare_lines(before, tmp_path):
    plan = plan_fixes(before.bundle)
    lines = fix_plan_lines(plan)
    assert lines[0].startswith("자동 수정 17건 · 15종")
    assert any("protected-mode no → protected-mode yes" in l for l in lines)
    assert any("삭제" in l for l in lines)
    assert "사람 몫" in lines[-1]
    outcome = write_fixed(before.bundle, tmp_path / "out")
    ol = fix_outcome_lines(outcome)
    assert "자동 적용 17건" in ol[0] and "새 파일에 썼습니다" in ol[0]
    assert "점수 0 → 0" in ol[1] and "막음 17 → 16" in ol[2] and "해결 17종" in ol[3]
    assert "사용자 지문 동일" in ol[4]
    cmp = outcome["compare"]
    cl = compare_lines(cmp)
    assert "before 0/100 보류" in cl[0] and "after 0/100 보류" in cl[0]
    assert "해결 17종" in cl[1] and "남음" in "\n".join(cl)
    assert compare_lines({"before": {"score": 100, "verdict": "pass", "findings": 0},
                          "after": {"score": 100, "verdict": "pass", "findings": 0},
                          "resolved_rules": [], "new_rules": [], "persisted_rules": [],
                          "resolved_findings": 0, "counts_delta": {}})[-1] == "달라진 규칙이 없습니다."


def test_diff_lines_and_stats_dict():
    from redis_guard.diff import diff_bundles
    b = load_bundle([BEFORE_DIR])
    a = load_bundle([AFTER_DIR])
    lines = diff_lines(diff_bundles(b, a))
    assert lines[0].startswith("유효 설정 변화")
    assert any("protected-mode" in l for l in lines)
    assert any("사용자 변경 app" in l for l in lines)
    same = diff_lines(diff_bundles(a, a))
    assert "설정·사용자 모두 같습니다." in same
    payload = stats_dict(audit_paths([AFTER_DIR]))
    assert payload["score"] == 100 and payload["verdict"] == "pass"
    assert payload["top_rules"] == [] and payload["commands_known"] == 394
    assert json.dumps(payload, ensure_ascii=False).count("Strong") == 0
