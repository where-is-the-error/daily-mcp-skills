"""전/후 비교 — 유효 설정과 사용자 권한이 무엇이 달라졌는지."""

from __future__ import annotations

from .acl import user_fingerprint
from .audit import AuditResult, compare_audits
from .bundle import Bundle


def diff_bundles(before: Bundle, after: Bundle, db=None) -> dict:
    from .conf import effective_config
    from .commands import load_db
    db = db or load_db()
    b_eff = {}
    a_eff = {}
    if before.conf is not None:
        b_eff = {k: v for k, v in effective_config(before.conf, db).items() if not k.startswith("__")}
    if after.conf is not None:
        a_eff = {k: v for k, v in effective_config(after.conf, db).items() if not k.startswith("__")}
    changed = []
    for key in sorted(set(b_eff) | set(a_eff)):
        if b_eff.get(key) != a_eff.get(key):
            changed.append({"key": key, "before": b_eff.get(key), "after": a_eff.get(key)})
    b_users = {n: user_fingerprint(u) for n, u in before.users.items()}
    a_users = {n: user_fingerprint(u) for n, u in after.users.items()}
    added = sorted(set(a_users) - set(b_users))
    removed = sorted(set(b_users) - set(a_users))
    changed_users = []
    for name in sorted(set(b_users) & set(a_users)):
        if b_users[name] != a_users[name]:
            fields = []
            for field in ("enabled", "nopass", "allkeys", "allchannels", "sanitize_payload"):
                if b_users[name][field] != a_users[name][field]:
                    fields.append(f"{field} {b_users[name][field]}→{a_users[name][field]}")
            if b_users[name]["passwords"] != a_users[name]["passwords"]:
                old, new = b_users[name]["passwords"], a_users[name]["passwords"]
                added_pw = len(set(new) - set(old))
                removed_pw = len(set(old) - set(new))
                fields.append(f"비밀번호 해시 +{added_pw} −{removed_pw}")
            if b_users[name]["keys"] != a_users[name]["keys"]:
                fields.append("키 패턴 변경")
            if b_users[name]["channels"] != a_users[name]["channels"]:
                fields.append("채널 패턴 변경")
            if b_users[name]["rules"] != a_users[name]["rules"]:
                fields.append("명령 규칙 변경")
            if b_users[name]["selectors"] != a_users[name]["selectors"]:
                fields.append("선택자 변경")
            changed_users.append({"user": name, "fields": fields})
    return {"config_changed": changed, "users_added": added, "users_removed": removed,
            "users_changed": changed_users}


def diff_audits(before: AuditResult, after: AuditResult) -> dict:
    return compare_audits(before, after)
