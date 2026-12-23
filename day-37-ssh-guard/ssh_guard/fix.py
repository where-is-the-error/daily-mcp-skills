"""고치기 계획과 안전한 새 sshd 설정 쓰기 — 원본은 건드리지 않는다.

`write_hardened_sshd` 는 원본 앞에 **하드닝 블록을 먼저** 붙인 새 파일을 쓴다.
sshd_config 는 첫 값이 이기므로, 앞에 붙은 값이 유효 설정이 된다 (Ubuntu 의
`Include /etc/ssh/sshd_config.d/*.conf` 를 맨 위에 둔 drop-in 과 같은 효과).
쓴 뒤 새 파일을 **다시 읽어** 전/후를 비교한다.
"""

from __future__ import annotations

import copy
from pathlib import Path

from . import bundle as bundle_mod
from . import sshd as sshd_mod
from .audit import AuditResult, audit_bundle
from .crypto import HARDENED_BLOCK
from .rules import BLOCK, HOLD, LABEL_KO, NOTE, RULES, WARN

ALLOWED_SUFFIXES = {".conf", ".sshd", ".txt", ".cfg", ".config"}

ORDER_STEPS = [
    "① 백업 — 바꿀 파일마다 `cp -a <file> <file>.bak-$(date +%F)` 로 복사하고 되돌릴 명령을 적어 둔다",
    "② 병렬 경로 — 지금 쓰는 세션은 열어 둔 채 비 root 관리자 계정과 새 공개키를 **추가**한다 (기존 경로는 그대로)",
    "③ 확인 — 새 관리자 계정으로 **별도 SSH 프로세스**에서 `ssh -i <키> -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=5 admin@host true` 가 성공하는지 본다",
    "④ 닫기 — 위가 성공한 뒤에만 root 로그인·비밀번호 로그인·옛 포트/방화벽 규칙을 닫는다",
    "⑤ 실제 상태 확인 — 서버에서 `sshd -t` → reload → `sshd -T -C user=admin,host=…,addr=…` · `ss -ltnp` · `systemctl status ssh.socket` · `sshd -T | grep -Ei 'permitroot|password|pubkey'`",
]


def _ordered_findings(result: AuditResult) -> list:
    order = {BLOCK: 0, HOLD: 1, WARN: 2, NOTE: 3}
    return sorted(result.findings, key=lambda f: (order[f.severity], f.rule, f.file or "", f.line or 0))


def harden_plan(b: bundle_mod.Bundle, result: AuditResult) -> str:
    """걸린 규칙을 '기계적으로 고칠 것'과 '사람이 정할 것'으로 나눠 순서대로 낸다."""
    auto_candidates = {
        "sshd-permit-root-yes", "sshd-password-auth-yes", "sshd-kbdint-yes", "sshd-empty-passwords",
        "sshd-pubkey-disabled", "sshd-hostbased-enabled", "sshd-gssapi-enabled", "sshd-authmethods-password",
        "sshd-max-auth-tries", "sshd-login-grace-long", "sshd-login-grace-unlimited", "sshd-max-sessions-high",
        "sshd-permit-user-environment", "sshd-ignore-rhosts-no", "sshd-strict-modes-no",
        "sshd-x11-forwarding", "sshd-allow-tcp-forwarding", "sshd-gateway-ports", "sshd-permit-tunnel",
        "sshd-agent-forwarding", "sshd-usedns-yes", "sshd-clientalive-zero", "sshd-loglevel-low",
        "sshd-banner-missing", "sshd-subsystem-sftp-missing",
        "crypto-kex-weak", "crypto-ciphers-weak", "crypto-macs-weak", "crypto-pubkey-ssh-rsa",
        "crypto-hostbased-ssh-rsa", "crypto-casignature-ssh-rsa", "crypto-kex-no-modern",
        "crypto-ciphers-no-aead", "crypto-macs-no-etm", "crypto-single-algorithm",
        "client-strict-hostkey-no", "client-knownhosts-devnull", "client-forward-agent",
        "client-forward-x11", "client-identitiesonly-missing", "client-serveralive-zero",
        "crypto-client-hostkey-weak", "crypto-client-kex-weak", "crypto-client-ciphers-weak",
        "crypto-client-macs-weak", "crypto-client-pubkey-ssh-rsa", "crypto-client-single-algorithm",
        "perm-config-writable", "perm-ssh-dir-writable", "perm-ssh-dir-loose",
        "perm-authorized-keys-writable", "perm-known-hosts-writable", "perm-public-key-writable",
        "ak-unrestricted-key", "ak-root-unrestricted", "ak-from-wildcard", "ak-port-forwarding-open",
        "ak-agent-forwarding-open", "ak-permitopen-any", "ak-permitlisten-any", "ak-duplicate-key",
        "ak-weak-key-dss", "ak-rsa-small", "ak-environment-option", "ak-tunnel-option",
        "kh-weak-key", "kh-wildcard-host", "kh-conflict",
        "key-private-perms", "key-private-unencrypted", "key-private-kdf-rounds",
        "client-identity-unencrypted", "client-identity-perms",
    }
    lines: list[str] = [result.summary_line(), "", "안전한 순서 (잠금 방지):"]
    lines.extend("  " + step for step in ORDER_STEPS)
    auto: list = []
    manual: list = []
    for f in _ordered_findings(result):
        if f.rule in auto_candidates:
            auto.append(f)
        elif f.severity in (BLOCK, HOLD, WARN):
            manual.append(f)
    lines.append("")
    lines.append(f"기계적으로 고칠 수 있는 것 — {len(auto)}건")
    for f in auto[:20]:
        lines.append(f"  [{f.severity}] {f.rule} — {f.hint}")
    if len(auto) > 20:
        lines.append(f"  … +{len(auto) - 20}건")
    lines.append("")
    lines.append(f"사람이 정해야 하는 것 — {len(manual)}건")
    for f in manual[:20]:
        lines.append(f"  [{f.severity}] {f.rule} — {f.hint}  ({f.detail})")
    if len(manual) > 20:
        lines.append(f"  … +{len(manual) - 20}건")
    lines.append("")
    lines.append("자동 고치기: write_hardened_sshd 는 sshd 앞에 하드닝 블록을 붙인 새 파일을 쓰고 다시 잰다.")
    lines.append("AllowUsers·ListenAddress·HostKey 경로·키 교체처럼 서버 사정을 아는 값은 사람이 정합니다.")
    return "\n".join(lines)


def _strip_weak_hostkey(original: str) -> str:
    """HostKey 는 쌓이는 지시어라 앞에 붙이는 것으로는 DSA 호스트 키를 뺄 수 없다 — 새 파일에서 그 줄만 지운다."""
    kept: list[str] = []
    for line in original.splitlines():
        low = line.strip().lower()
        if low.startswith("hostkey ") and ("dsa" in low or "dss" in low):
            continue
        kept.append(line)
    return "\n".join(kept)


def hardened_text(original: str) -> str:
    body = _strip_weak_hostkey(original)
    body = body if body.endswith("\n") else body + "\n"
    return HARDENED_BLOCK + "\n" + body


def write_hardened_sshd(b: bundle_mod.Bundle, out_path: str | Path, *, overwrite: bool = False) -> tuple[str, AuditResult, AuditResult]:
    """새 파일에 하드닝 블록 + 원본을 써서 다시 잰다. (안내문, before, after)"""
    if b.sshd is None:
        raise ValueError("먼저 sshd_config 을 불러오세요 (load_sshd · load_sshd_text)")
    out = Path(out_path).expanduser()
    if out.suffix.lower() not in ALLOWED_SUFFIXES:
        raise ValueError("출력은 .conf · .sshd · .txt · .cfg · .config 로 주세요")
    if b.sshd_path and out.resolve() == Path(b.sshd_path).resolve():
        raise ValueError("원본 경로에는 쓰지 않습니다 — 새 파일 이름을 주세요")
    if out.exists() and not overwrite:
        raise FileExistsError(f"{out} 가 이미 있습니다 — overwrite=true 로만 덮습니다")
    before = audit_bundle(b)
    text = hardened_text(b.sshd.text)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    after_bundle = copy.copy(b)
    after_bundle.sshd = sshd_mod.parse_sshd_text(text, name=out.name, path=str(out))
    after_bundle.sshd_path = str(out.resolve())
    after_bundle.sshd_mode = None
    after = audit_bundle(after_bundle)
    report = compare_text(before, after)
    lines = [
        f"새 파일을 썼습니다 — {out} ({len(text.splitlines())}줄, 원본은 그대로)",
        "sshd_config 는 첫 값이 이기므로 앞에 붙은 ssh-guard 블록이 유효 설정이 됩니다. "
        "운영 서버에서는 `sshd -t` 로 문법을 확인한 뒤 reload 하세요.",
        "",
        report,
        "",
        "남은 것은 사람 몫입니다: AllowUsers·ListenAddress·HostKey·권한·키 교체 · "
        "그리고 ②의 병렬 경로 확인이 끝나기 전에는 reload 하지 마세요.",
    ]
    return "\n".join(lines), before, after


def compare_text(before: AuditResult, after: AuditResult) -> str:
    b_rules = before.rules_hit
    a_rules = after.rules_hit
    resolved = sorted(b_rules - a_rules)
    added = sorted(a_rules - b_rules)
    remaining = sorted(a_rules)
    lines = [
        f"before — {before.summary_line()}",
        f"after  — {after.summary_line()}",
        f"해결 {len(resolved)}개 · 새로 생김 {len(added)}개 · 남음 {len(remaining)}개",
    ]
    if resolved:
        lines.append("해결: " + ", ".join(resolved))
    if added:
        lines.append("새로 생김: " + ", ".join(added))
    if remaining:
        lines.append("남음: " + ", ".join(remaining))
    return "\n".join(lines)


def compare_dict(before: AuditResult, after: AuditResult) -> dict:
    return {
        "before": before.as_dict(),
        "after": after.as_dict(),
        "resolved": sorted(before.rules_hit - after.rules_hit),
        "added": sorted(after.rules_hit - before.rules_hit),
        "remaining": sorted(after.rules_hit),
        "score_delta": after.score - before.score,
        "verdict_before": before.verdict,
        "verdict_after": after.verdict,
    }
