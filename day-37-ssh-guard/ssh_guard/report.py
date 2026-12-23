"""보고서 문장 — findings · 유효 설정 · 키 목록 · 잠금 · 알고리즘 · 비교."""

from __future__ import annotations

from . import bundle as bundle_mod
from . import crypto as crypto_mod
from . import keys as keys_mod
from . import sshconfig as client_mod
from . import sshd as sshd_mod
from .audit import AuditResult, Finding, _cipher_weak
from .rules import LABEL_KO, RULES

LIMITS_LINE = (
    "한계: 실제 서버 상태(sshd -T·sshd.socket·방화벽·fail2ban) · 비밀번호 강도 · 키 소유자(uid) · "
    "접속 성공 여부 · 네트워크 경로는 판정하지 않습니다. 읽지 못한 것은 통과가 아닙니다."
)


def header(b: bundle_mod.Bundle) -> str:
    parts = []
    if b.sshd:
        parts.append(f"sshd_config {b.sshd.name} ({len(b.sshd.entries)}줄 적용)")
    if b.ssh_config:
        parts.append(f"ssh_config {b.ssh_config.name} (별칭 {bundle_mod.client_alias(b.ctx)})")
    if b.authorized_keys:
        parts.append("authorized_keys " + ", ".join(f"{a.name}({len(a.parse.entries)}키)" for a in b.authorized_keys))
    if b.known_hosts:
        parts.append("known_hosts " + ", ".join(f"{k.name}({len(k.parse.entries)}항목)" for k in b.known_hosts))
    if b.keys:
        parts.append("key " + ", ".join(f"{k.name}({k.kind})" for k in b.keys))
    return " · ".join(parts) if parts else "(불러온 파일 없음)"


def context_line(b: bundle_mod.Bundle) -> str:
    ctx = b.ctx
    bits = []
    for key, ko in (("user", "user"), ("host", "host"), ("addr", "addr"), ("lport", "lport"),
                    ("alias", "alias"), ("now", "now")):
        if ctx.get(key) not in (None, ""):
            bits.append(f"{ko}={ctx[key]}")
    return "맥락: " + (" · ".join(bits) if bits else "없음 (Match 조건은 평가하지 않음)")


def finding_lines(result: AuditResult, limit: int = 12, severity: str | None = None) -> list[str]:
    items = result.findings if severity is None else [f for f in result.findings if f.severity == severity]
    if not items:
        return ["걸린 규칙이 없습니다."]
    lines: list[str] = []
    for index, f in enumerate(items[:limit]):
        where = f" — {f.file}:{f.line}" if f.file and f.line else (f" — {f.file}" if f.file else "")
        lines.append(f"■ [{f.rule}] {f.detail}{where}")
        lines.append(f"    할 일: {f.hint}")
        if index == limit - 1 and len(items) > limit:
            lines.append(f"… 그 밖에 {len(items) - limit}건 (전체는 findings 로)")
    return lines


def grouped_lines(result: AuditResult, limit_per_severity: int = 6) -> list[str]:
    out: list[str] = []
    for severity in ("block", "hold", "warn", "note"):
        items = [f for f in result.findings if f.severity == severity]
        if not items:
            continue
        out.append(f"── {LABEL_KO[severity]} {len(items)}건")
        for f in items[:limit_per_severity]:
            where = f" ({f.file}:{f.line})" if f.file and f.line else (f" ({f.file})" if f.file else "")
            out.append(f"  [{f.rule}] {f.detail}{where}")
        if len(items) > limit_per_severity:
            out.append(f"  … +{len(items) - limit_per_severity}건")
    if not out:
        out.append("걸린 규칙이 없습니다.")
    return out


def audit_text(b: bundle_mod.Bundle, result: AuditResult, limit: int = 12) -> str:
    lines = [f"{header(b)}", context_line(b), result.summary_line(), ""]
    lines.extend(finding_lines(result, limit=limit))
    lines.append("")
    lines.append(LIMITS_LINE)
    return "\n".join(lines)


def effective_text(eff: sshd_mod.SshdEffective, keywords: list[str] | None = None) -> str:
    keys = keywords or sorted(eff.values)
    lines = [f"{'지시어':<30} {'값':<46} 출처"]
    for key in keys:
        if key not in eff.values:
            continue
        ev = eff.values[key]
        value = ev.text if ev.text else "(없음)"
        if len(value) > 44:
            value = value[:41] + "…"
        lines.append(f"{key:<30} {value:<46} {ev.source}")
    if eff.unevaluated:
        lines.append("")
        lines.append("평가하지 못한 Match 블록:")
        for block in eff.unevaluated:
            lines.append(f"  Match {block.label()}  ({block.file}:{block.line})")
    return "\n".join(lines)


def client_effective_text(eff: client_mod.ClientEffective) -> str:
    lines = [f"별칭 {eff.alias} · Host 블록 {'찾음' if eff.alias_found else '없음'} · Host * 먼저={'예' if eff.star_first else '아니오'}"]
    lines.append(f"{'지시어':<28} {'값':<44} 출처")
    interesting = [
        "hostname", "user", "port", "stricthostkeychecking", "userknownhostsfile", "identityfile",
        "identitiesonly", "forwardagent", "forwardx11", "proxycommand", "proxyjump",
        "serveraliveinterval", "controlmaster", "pubkeyauthentication", "passwordauthentication",
        "kexalgorithms", "ciphers", "macs", "hostkeyalgorithms", "pubkeyacceptedalgorithms",
    ]
    for key in interesting:
        ev = eff.values.get(key)
        if ev is None:
            continue
        value = ev.text if ev.text else "(없음)"
        if len(value) > 42:
            value = value[:39] + "…"
        lines.append(f"{key:<28} {value:<44} {ev.source}")
    if eff.unevaluated:
        lines.append("평가하지 못한 Match 블록: " + ", ".join(f"Match {m.label()}" for m in eff.unevaluated))
    return "\n".join(lines)


def keys_text(b: bundle_mod.Bundle) -> str:
    if not b.keys and not b.authorized_keys:
        return "불러온 키가 없습니다."
    lines: list[str] = []
    for item in b.keys:
        if item.kind == "private" and item.private:
            lines.append(f"■ 개인키 {item.name}: {item.private.describe()}")
            if item.public:
                lines.append(f"    공개부 {item.public.key_type} {item.public.bits}비트 {item.public.fingerprint}")
            if item.mode is not None:
                lines.append(f"    파일 권한 {item.mode:04o}")
        elif item.kind == "public" and item.public:
            pub = item.public
            lines.append(f"■ 공개키 {item.name}: {pub.key_type} {pub.bits}비트 {pub.fingerprint}"
                         + (f" comment {pub.comment!r}" if pub.comment else ""))
            if pub.cert:
                lines.append(f"    인증서 key_id={pub.cert.key_id!r} principals={pub.cert.principals} "
                             f"valid {pub.cert.valid_after}~{pub.cert.valid_before} CA {pub.cert.signature_key_type} {pub.cert.signature_key_bits}비트")
        else:
            lines.append(f"■ {item.name}: 읽지 못함 — {item.parse_error}")
    for ak in b.authorized_keys:
        lines.append(f"■ authorized_keys {ak.name}: {len(ak.parse.entries)}키 (주석 {ak.parse.skipped_comments})")
        for entry in ak.parse.entries:
            key = entry.key
            opts = entry.option_text or "(옵션 없음)"
            lines.append(f"    L{entry.line} {key.key_type} {key.bits}비트 {key.fingerprint} · {opts}")
    return "\n".join(lines)


def authorized_keys_text(b: bundle_mod.Bundle) -> str:
    if not b.authorized_keys:
        return "불러온 authorized_keys 가 없습니다."
    lines: list[str] = []
    for ak in b.authorized_keys:
        lines.append(f"{ak.name} · {len(ak.parse.entries)}키 · 권한 {ak.mode:04o}" if ak.mode is not None
                     else f"{ak.name} · {len(ak.parse.entries)}키")
        for entry in ak.parse.entries:
            opts = entry.option_text or "(옵션 없음)"
            lines.append(f"  L{entry.line} {entry.key.key_type} {entry.key.bits}비트 {entry.key.fingerprint}  {opts}")
        if ak.parse.issues:
            for code, message, line in ak.parse.issues:
                lines.append(f"  ! L{line} [{code}] {message}")
    return "\n".join(lines)


def known_hosts_text(b: bundle_mod.Bundle) -> str:
    if not b.known_hosts:
        return "불러온 known_hosts 가 없습니다."
    lines: list[str] = []
    for kh in b.known_hosts:
        lines.append(f"{kh.name} · {len(kh.parse.entries)}항목")
        for entry in kh.parse.entries:
            marks = " ".join(entry.markers)
            hosts = " | ".join(entry.hosts)
            lines.append(f"  L{entry.line} {marks} {hosts} → {entry.key.key_type} {entry.key.bits}비트 {entry.key.fingerprint}")
    return "\n".join(lines)


def crypto_text(b: bundle_mod.Bundle) -> str:
    lines: list[str] = []
    if b.sshd:
        eff = sshd_mod.effective_sshd(b.sshd, bundle_mod.sshd_context(b.ctx))
        for keyword, fn in (("kexalgorithms", crypto_mod.weak_kex_detail),
                           ("ciphers", crypto_mod.weak_cipher_detail), ("macs", crypto_mod.weak_mac_detail)):
            ev = eff[keyword]
            tokens = crypto_mod.split_list(ev.text)
            weak = fn(tokens)
            tag = "기본값" if ev.default else ev.source
            lines.append(f"sshd {keyword}: {len(tokens)}개 ({tag}) — 약함 {len(weak)}개"
                         + (f": {', '.join(t for t, _ in weak)}" if weak else ""))
        hk = eff["hostkey"]
        lines.append("sshd HostKey: " + ", ".join(f"{p}[{crypto_mod.hostkey_path_kind(p)}]" for p in hk.values)
                     + f" ({'기본값' if hk.default else hk.source})")
    if b.ssh_config:
        eff = client_mod.effective_client(b.ssh_config, bundle_mod.client_alias(b.ctx), bundle_mod.client_context(b.ctx))
        for keyword, fn in (("kexalgorithms", crypto_mod.weak_kex_detail),
                           ("ciphers", crypto_mod.weak_cipher_detail), ("macs", crypto_mod.weak_mac_detail)):
            ev = eff.values[keyword]
            tokens = crypto_mod.split_list(ev.text)
            weak = fn(tokens)
            tag = "기본값" if ev.default else ev.source
            lines.append(f"ssh {keyword}: {len(tokens)}개 ({tag}) — 약함 {len(weak)}개"
                         + (f": {', '.join(t for t, _ in weak)}" if weak else ""))
    if not lines:
        return "알고리즘을 잴 설정이 없습니다."
    lines.append("")
    lines.append("권장 KEX: " + " ".join(crypto_mod.RECOMMENDED_KEX[:4]))
    lines.append("권장 Ciphers: " + " ".join(crypto_mod.RECOMMENDED_CIPHERS[:4]))
    lines.append("권장 MACs: " + " ".join(crypto_mod.RECOMMENDED_MACS))
    return "\n".join(lines)


def lockout_text(b: bundle_mod.Bundle) -> str:
    if not b.sshd:
        return "sshd_config 이 없어 잠금 위험을 잴 수 없습니다."
    eff = sshd_mod.effective_sshd(b.sshd, bundle_mod.sshd_context(b.ctx))
    pubkey = eff.boolean("pubkeyauthentication")
    password = eff.boolean("passwordauthentication")
    kbdint = eff.boolean("kbdinteractiveauthentication")
    root = eff.text("permitrootlogin").strip().lower()
    ak_keys = sum(len(item.parse.entries) for item in b.authorized_keys)
    allow_users = eff.list("allowusers")
    lines = [
        "인증 경로",
        f"  · 공개키(키)          {'열림' if pubkey else '닫힘'}",
        f"  · 비밀번호            {'열림' if password else '닫힘'}",
        f"  · 키보드 상호작용(PAM) {'열림' if kbdint else '닫힘'}",
        f"  · root 로그인          {root}",
        f"  · AllowUsers/AllowGroups {' '.join(allow_users + eff.list('allowgroups')) or '(제한 없음)'}",
        f"  · authorized_keys      {'불러옴 — ' + str(ak_keys) + '키' if b.authorized_keys else '불러오지 않음 (판정 불가)'}",
        "",
        "안전한 순서: ① 백업 → ② 새 관리자 계정·키로 병렬 경로 추가 → ③ 별도 SSH 프로세스로 키 로그인 확인 → "
        "④ 그다음에 root·비밀번호·옛 리스너 닫기 → ⑤ sshd -T · ss -ltnp · ssh.socket 으로 실제 상태 확인",
    ]
    if "22" not in eff.list("port"):
        lines.append("  ※ Port 가 22 가 아니다 — systemd ssh.socket 이 리스너를 쥐고 있을 수 있다")
    return "\n".join(lines)


def overview_text(tool_count: int) -> str:
    from .rules import area_counts, rule_count, severity_counts
    sc = severity_counts()
    ac = area_counts()
    areas = " · ".join(f"{k} {v}" for k, v in ac.items())
    return "\n".join([
        f"ssh-guard — SSH 설정을 sshd(8)·ssh(1) 처럼 읽고 잠금 없이 조이는 MCP (툴 {tool_count}개 · 규칙 {rule_count()}종)",
        "",
        "무엇을 하나",
        "  · sshd_config: Include·Match·첫 값이 이김을 적용해 sshd -T 처럼 유효 설정을 만든다 (기본값 = OpenSSH 9.6)",
        "  · ssh_config: Host·Match·첫 값이 이김·IdentityFile 누적·%토큰을 적용해 ssh -G 처럼 별칭 하나의 유효 설정을 만든다",
        "  · 키: OpenSSH 공개키 와이어 형식(ed25519·RSA·ECDSA·DSA·FIDO·인증서)과 openssh-key-v1 개인키를 직접 읽는다",
        "  · authorized_keys: 옵션(from·command·restrict·permitopen·cert-authority·expiry-time …)을 해석한다",
        "  · known_hosts: 호스트 패턴·마커(@revoked·@cert-authority)·키 충돌을 잰다",
        "  · 권한: 파일 mode 에서 그룹·다른 사용자 접근을 잰다 (소유자 uid 는 보지 않는다)",
        "  · 잠금: 비밀번호를 끄고 키를 확인하지 못하면 통과가 아니라 '보류(확인)' 로 둔다",
        "",
        f"규칙 {rule_count()}종 — 막음 {sc['block']} · 주의 {sc['warn']} · 참고 {sc['note']} · 확인 {sc['hold']}",
        f"  영역: {areas}",
        "점수 = 100 − 25×막음 − 8×주의. 막음이나 확인이 있으면 보류, 주의만 있으면 주의, 아니면 통과.",
        "",
        "무엇을 하지 않나",
        "  · 실제 서버에 접속하지 않는다 — sshd -T·sshd.socket·방화벽·fail2ban 상태는 이 도구가 모른다",
        "  · 비밀번호 강도·계정 잠금·키 소유자(uid)·접속 성공 여부·네트워크 경로는 판정하지 않는다",
        "  · 개인키 내용은 출력하지 않는다 (형식·암호 유무·cipher·bcrypt 라운드·comment 만)",
        "  · 상대 경로 Include 는 OpenSSH 라면 /etc/ssh(서버)·~/.ssh(클라이언트) 기준이지만, 오프라인 번들을 위해 포함한 파일의 폴더 기준으로 푼다",
        "  · sshd_config 의 주석은 줄 맨 앞 # 만 지원한다 (값 뒤 인라인 주석은 값의 일부로 본다 — OpenSSH 와 같다)",
        "  · 모르는 키·평가하지 못한 Match 는 통과로 바꾸지 않는다",
        "",
        "원본 2개(설계만, 코드 복사 0): DeerYang/server-security-init-skill (MIT) · tufantunc/ssh-mcp (MIT)",
    ])
