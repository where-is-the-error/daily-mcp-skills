"""자동 수정 — 사실을 지어내지 않고 기계적으로 정해지는 것만 새 파일에 쓴다.

고치는 것 (뜻이 그대로이거나, 규칙이 가리킨 위험한 스위치를 안전한 값으로):
  · `>평문` 비밀번호 → `#<SHA-256>` (같은 비밀번호, 파일에 원문만 사라진다)
  · ACL 파일의 `#` 주석 줄 제거 (Redis 는 원래 이 줄을 값으로 읽지 않고 파일 읽기를 멈춘다)
  · protected-mode no → yes · enable-*-command local/yes → no · replica-read-only no → yes
  · appendfsync no → everysec · stop-writes-on-bgsave-error no → yes · rdbchecksum no → yes
  · sanitize-dump-payload no → yes · tcp-keepalive 0 → 300 · unixsocketperm → 700
  · acl-pubsub-default allchannels → resetchannels · cluster-allow-reads-when-down yes → no
원본은 건드리지 않는다. 새 디렉터리에 쓰고, 다시 읽어 채점한 뒤 뜻 지문이 같은지 확인한다.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .acl import sha256_hex, user_fingerprint
from .audit import AuditResult, audit_bundle, compare_audits
from .bundle import Bundle, load_bundle
from .commands import CommandDB, load_db
from .conf import split_args
from .rule_defs import get_rule

# 지시어 → (나쁜 값 집합, 새 값)
CONF_FIXES: dict[str, tuple[set[str], str]] = {
    "protected-mode": ({"no"}, "yes"),
    "enable-debug-command": ({"yes", "local"}, "no"),
    "enable-module-command": ({"yes", "local"}, "no"),
    "enable-protected-configs": ({"yes", "local"}, "no"),
    "replica-read-only": ({"no"}, "yes"),
    "appendfsync": ({"no"}, "everysec"),
    "stop-writes-on-bgsave-error": ({"no"}, "yes"),
    "rdbchecksum": ({"no"}, "yes"),
    "sanitize-dump-payload": ({"no"}, "yes"),
    "tcp-keepalive": ({"0"}, "300"),
    "acl-pubsub-default": ({"allchannels"}, "resetchannels"),
    "cluster-allow-reads-when-down": ({"yes"}, "no"),
}

FIX_RULE = {
    "protected-mode": "net-protected-mode-no",
    "enable-debug-command": "danger-enable-debug-yes",
    "enable-module-command": "danger-enable-module-yes",
    "enable-protected-configs": "danger-enable-protected-configs-yes",
    "replica-read-only": "repl-replica-read-only-no",
    "appendfsync": "persist-appendfsync-no",
    "stop-writes-on-bgsave-error": "persist-stop-writes-no",
    "rdbchecksum": "persist-rdbchecksum-no",
    "sanitize-dump-payload": "persist-sanitize-dump-payload-no",
    "tcp-keepalive": "hyg-tcp-keepalive-zero",
    "acl-pubsub-default": "acl-pubsub-default-allchannels",
    "cluster-allow-reads-when-down": "cluster-allow-reads-when-down-yes",
}


@dataclass
class FixItem:
    file: str
    line: int
    rule: str
    before: str
    after: str
    kind: str  # conf · hash · drop-comment


@dataclass
class FixPlan:
    items: list[FixItem] = field(default_factory=list)
    conf_text: str | None = None
    acl_text: str | None = None
    conf_name: str = "redis.conf"
    acl_name: str = "users.acl"
    refused: str = ""

    @property
    def count(self) -> int:
        return len(self.items)

    def rules_touched(self) -> list[str]:
        return sorted({i.rule for i in self.items})


def _rewrite_user_line(line: str, items: list[FixItem], file: str, lineno: int) -> str:
    """`user` 줄의 평문 비밀번호 토큰만 `#해시` 로 바꾼다 — 나머지 토큰은 그대로."""
    args = split_args(line)
    if not args or args[0].lower() != "user":
        return line
    changed = False
    out_tokens = [args[0], args[1]] if len(args) > 1 else list(args)
    for tok in args[2:]:
        if tok.startswith(">") and len(tok) > 1:
            pw = tok[1:]
            h = "#" + sha256_hex(pw)
            out_tokens.append(h)
            changed = True
            items.append(FixItem(file, lineno, "acl-plaintext-password", ">…", h[:10] + "…", "hash"))
        else:
            out_tokens.append(tok)
    return " ".join(out_tokens) if changed else line


def plan_fixes(bundle: Bundle, db: CommandDB | None = None) -> FixPlan:
    db = db or load_db()
    plan = FixPlan()
    # ---- 설정 파일
    if bundle.conf is not None and bundle.conf.raw_lines:
        conf = bundle.conf
        plan.conf_name = conf.name
        out_lines: list[str] = []
        for lineno, line in enumerate(conf.raw_lines, start=1):
            stripped = line.lstrip()
            if not stripped or stripped.startswith("#"):
                out_lines.append(line)
                continue
            args = split_args(line)
            if args is None:
                plan.refused = f"{conf.name}:{lineno} 따옴표가 닫히지 않아 고칠 수 없다"
                return plan
            if not args:
                out_lines.append(line)
                continue
            name = args[0].lower()
            new_line = line
            if name in CONF_FIXES and len(args) >= 2:
                bad, good = CONF_FIXES[name]
                if args[1].lower() in bad:
                    new_line = f"{args[0]} {good}"
                    plan.items.append(FixItem(conf.name, lineno, FIX_RULE[name], line.strip(), new_line, "conf"))
            elif name == "unixsocketperm" and len(args) >= 2:
                try:
                    mode = int(args[1], 8)
                except ValueError:
                    mode = -1
                if mode >= 0 and (mode & 0o077):
                    new_line = f"{args[0]} 700"
                    plan.items.append(FixItem(conf.name, lineno, "net-unixsocket-world", line.strip(), new_line, "conf"))
            elif name == "user":
                new_line = _rewrite_user_line(line, plan.items, conf.name, lineno)
            out_lines.append(new_line)
        plan.conf_text = "\n".join(out_lines) + ("\n" if conf.raw_lines else "")

    # ---- ACL 파일
    if bundle.acl is not None and bundle.acl.raw_lines:
        acl = bundle.acl
        plan.acl_name = acl.name
        out_lines = []
        for lineno, line in enumerate(acl.raw_lines, start=1):
            stripped = line.strip()
            if not stripped:
                out_lines.append(line)
                continue
            if stripped.startswith("#"):
                plan.items.append(FixItem(acl.name, lineno, "acl-file-comment-line", stripped[:60], "(줄 삭제)", "drop-comment"))
                continue
            if stripped.lower().startswith("user ") or stripped.lower().startswith("user\t"):
                out_lines.append(_rewrite_user_line(line, plan.items, acl.name, lineno))
                continue
            out_lines.append(line)
        plan.acl_text = "\n".join(out_lines) + ("\n" if acl.raw_lines else "")
    return plan


def _acl_meaning(bundle: Bundle) -> dict:
    return {name: user_fingerprint(u) for name, u in sorted(bundle.users.items())}


def write_fixed(bundle: Bundle, out_dir: str | Path, db: CommandDB | None = None) -> dict:
    db = db or load_db()
    plan = plan_fixes(bundle, db)
    if plan.refused:
        raise ValueError(plan.refused)
    if plan.count == 0:
        raise ValueError("고칠 것이 없습니다")
    out = Path(out_dir).expanduser().resolve()
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"{out} 이 이미 있습니다 — 새 디렉터리를 주세요")
    out.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    if plan.conf_text is not None and bundle.conf is not None:
        p = out / bundle.conf.name
        p.write_text(plan.conf_text, encoding="utf-8")
        written.append(str(p))
    if plan.acl_text is not None and bundle.acl is not None:
        p = out / bundle.acl.name
        p.write_text(plan.acl_text, encoding="utf-8")
        written.append(str(p))
    before = audit_bundle(bundle, db)
    after_bundle = load_bundle([out], db=db)
    after = audit_bundle(after_bundle, db)
    # ---- 뜻 확인: 바뀐 설정은 자동 수정한 지시어뿐, 사용자 지문은 같아야 한다
    changed_conf = sorted(k for k in set(before.effective) | set(after.effective)
                          if before.effective.get(k) != after.effective.get(k) and not k.startswith("__"))
    allowed_conf = sorted(FIX_RULE.values())  # placeholder — 아래에서 이름으로 바꾼다
    allowed_directives = sorted(name for name, (bad, good) in CONF_FIXES.items())
    meaning_errors: list[str] = []
    for key in changed_conf:
        if key not in allowed_directives and key != "unixsocketperm":
            meaning_errors.append(f"설정 '{key}' 이 예상 밖으로 바뀌었다: {before.effective.get(key)!r} → {after.effective.get(key)!r}")
    if bundle.acl is not None and _acl_meaning(bundle) != _acl_meaning(after_bundle):
        meaning_errors.append("사용자 권한 지문이 바뀌었다 — 자동 수정이 뜻을 바꿨다")
    if meaning_errors:
        for w in written:
            try:
                os.remove(w)
            except OSError:
                pass
        raise ValueError("뜻 확인 실패: " + "; ".join(meaning_errors))
    cmp = compare_audits(before, after)
    return {"out_dir": str(out), "files": written, "plan": plan, "before": before, "after": after,
            "compare": cmp, "meaning_ok": True, "changed_keys": changed_conf}
