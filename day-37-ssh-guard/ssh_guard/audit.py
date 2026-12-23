"""규칙 엔진 — 묶음 하나를 재서 점수·판정·걸린 규칙을 낸다."""

from __future__ import annotations

import base64
import hashlib
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path

from . import bundle as bundle_mod
from . import crypto as crypto_mod
from . import keys as keys_mod
from . import sshconfig as client_mod
from . import sshd as sshd_mod
from .rules import BLOCK, HOLD, LABEL_KO, NOTE, PENALTY, RULES, WARN

UINT64_MAX = 0xFFFFFFFFFFFFFFFF
SEVERITY_ORDER = {BLOCK: 0, HOLD: 1, WARN: 2, NOTE: 3}


@dataclass
class Finding:
    rule: str
    detail: str
    file: str | None
    line: int | None
    severity: str
    title: str
    hint: str

    def as_dict(self) -> dict:
        return {
            "rule": self.rule, "severity": self.severity, "title": self.title,
            "detail": self.detail, "file": self.file, "line": self.line, "hint": self.hint,
        }


@dataclass
class AuditResult:
    findings: list[Finding] = field(default_factory=list)
    score: int = 100
    verdict: str = "pass"      # pass | warn | hold
    counts: dict = field(default_factory=dict)
    area_counts: dict = field(default_factory=dict)

    @property
    def rules_hit(self) -> set[str]:
        return {f.rule for f in self.findings}

    @property
    def blocks(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == BLOCK]

    @property
    def warns(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == WARN]

    @property
    def notes(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == NOTE]

    @property
    def holds(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == HOLD]

    def verdict_ko(self) -> str:
        return {"pass": "통과", "warn": "주의", "hold": "보류"}[self.verdict]

    def summary_line(self) -> str:
        c = self.counts
        return (f"점수 {self.score}/100 · 판정 {self.verdict_ko()} "
                f"(막음 {c.get(BLOCK, 0)} · 주의 {c.get(WARN, 0)} · 참고 {c.get(NOTE, 0)} · 확인 {c.get(HOLD, 0)})")

    def as_dict(self) -> dict:
        return {
            "score": self.score,
            "verdict": self.verdict,
            "verdict_ko": self.verdict_ko(),
            "counts": dict(self.counts),
            "area_counts": dict(self.area_counts),
            "rules_hit": sorted(self.rules_hit),
            "findings": [f.as_dict() for f in self.findings],
        }


class _Collector:
    def __init__(self) -> None:
        self.items: list[Finding] = []
        self._seen: set[tuple] = set()

    def add(self, rule_id: str, detail: str, file: str | None = None, line: int | None = None) -> None:
        rule = RULES[rule_id]
        key = (rule_id, detail, file, line)
        if key in self._seen:
            return
        self._seen.add(key)
        self.items.append(Finding(rule_id, detail, file, line, rule.severity, rule.title, rule.hint))


def _mode_str(mode: int) -> str:
    return f"{mode:04o}"


# ================================================================== sshd
def _check_sshd(b: bundle_mod.Bundle, c: _Collector) -> None:
    doc = b.sshd
    if doc is None:
        return
    name = doc.name
    if doc.empty:
        c.add("parse-empty", f"{name} 이 비어 있다 — 기본값으로 동작한다", name)
    for issue in doc.issues:
        c.add(issue.code, issue.message, issue.file, issue.line)
    eff = sshd_mod.effective_sshd(doc, bundle_mod.sshd_context(b.ctx))
    for kept, dup in eff.duplicates:
        c.add("parse-duplicate-keyword",
              f"{dup.keyword} — {kept.file}:{kept.line} 의 값이 이기고 {dup.file}:{dup.line} 는 무시된다",
              dup.file, dup.line)
    for block in eff.unevaluated:
        c.add("parse-match-unevaluated", f"Match {block.label()} — 맥락이 없어 적용하지 않았다",
              block.file, block.line)

    for entry in doc.deprecated:
        c.add("sshd-deprecated-directive", f"{entry.original} — 폐기·개명된 지시어", entry.file, entry.line)
    for entry in doc.protocol1:
        c.add("sshd-protocol-1", f"Protocol {entry.value}", entry.file, entry.line)

    def src(keyword: str) -> tuple[str | None, int | None]:
        ev = eff[keyword]
        return ev.file, ev.line

    f, ln = src("permitrootlogin")
    if eff.text("permitrootlogin").strip().lower() == "yes":
        c.add("sshd-permit-root-yes", f"PermitRootLogin {eff.text('permitrootlogin')}", f, ln)

    if eff.boolean("passwordauthentication"):
        f, ln = src("passwordauthentication")
        c.add("sshd-password-auth-yes", f"PasswordAuthentication {eff.text('passwordauthentication')}", f, ln)
    if eff.boolean("kbdinteractiveauthentication"):
        f, ln = src("kbdinteractiveauthentication")
        c.add("sshd-kbdint-yes", f"KbdInteractiveAuthentication {eff.text('kbdinteractiveauthentication')}", f, ln)
    if eff.boolean("permitemptypasswords"):
        f, ln = src("permitemptypasswords")
        c.add("sshd-empty-passwords", f"PermitEmptyPasswords {eff.text('permitemptypasswords')}", f, ln)
    if not eff.boolean("pubkeyauthentication"):
        f, ln = src("pubkeyauthentication")
        c.add("sshd-pubkey-disabled", f"PubkeyAuthentication {eff.text('pubkeyauthentication')}", f, ln)
    if eff.boolean("hostbasedauthentication"):
        f, ln = src("hostbasedauthentication")
        c.add("sshd-hostbased-enabled", f"HostbasedAuthentication {eff.text('hostbasedauthentication')}", f, ln)
    if eff.boolean("gssapiauthentication"):
        f, ln = src("gssapiauthentication")
        c.add("sshd-gssapi-enabled", f"GSSAPIAuthentication {eff.text('gssapiauthentication')}", f, ln)

    methods = eff.text("authenticationmethods")
    for group in methods.split():
        if "password" in [m.strip().lower() for m in group.split(",")]:
            f, ln = src("authenticationmethods")
            c.add("sshd-authmethods-password", f"AuthenticationMethods {methods}", f, ln)
            break

    try:
        max_tries = int(eff.text("maxauthtries"))
    except ValueError:
        max_tries = 6
    if max_tries > 4:
        f, ln = src("maxauthtries")
        c.add("sshd-max-auth-tries", f"MaxAuthTries {max_tries}", f, ln)

    grace_text = eff.text("logingracetime")
    try:
        grace = sshd_mod.parse_time(grace_text)
    except ValueError:
        grace = 120
    f, ln = src("logingracetime")
    if grace == 0:
        c.add("sshd-login-grace-unlimited", f"LoginGraceTime {grace_text} (무제한)", f, ln)
    elif grace > 60:
        c.add("sshd-login-grace-long", f"LoginGraceTime {grace_text} ({grace}초)", f, ln)

    try:
        max_sessions = int(eff.text("maxsessions"))
    except ValueError:
        max_sessions = 10
    if max_sessions > 10:
        f, ln = src("maxsessions")
        c.add("sshd-max-sessions-high", f"MaxSessions {max_sessions}", f, ln)

    allow_users = eff.list("allowusers")
    allow_groups = eff.list("allowgroups")
    if not allow_users and not allow_groups:
        c.add("sshd-allow-users-missing", "AllowUsers·AllowGroups 가 모두 비어 있다")
    for value, keyword in [(u, "allowusers") for u in allow_users] + [(g, "allowgroups") for g in allow_groups]:
        f, ln = src(keyword)
        for token in value.replace(",", " ").split():
            if token == "root":
                c.add("sshd-allow-users-root", f"{keyword} root", f, ln)
            if "*" in token or "?" in token:
                c.add("sshd-allow-users-wildcard", f"{keyword} {token}", f, ln)

    if eff.boolean("permituserenvironment"):
        f, ln = src("permituserenvironment")
        c.add("sshd-permit-user-environment", f"PermitUserEnvironment {eff.text('permituserenvironment')}", f, ln)
    if not eff.boolean("ignorerhosts"):
        f, ln = src("ignorerhosts")
        c.add("sshd-ignore-rhosts-no", f"IgnoreRhosts {eff.text('ignorerhosts')}", f, ln)
    if not eff.boolean("strictmodes"):
        f, ln = src("strictmodes")
        c.add("sshd-strict-modes-no", f"StrictModes {eff.text('strictmodes')}", f, ln)
    if not eff.boolean("usepam"):
        f, ln = src("usepam")
        c.add("sshd-usepam-no", f"UsePAM {eff.text('usepam')}", f, ln)
    for path_value in eff.list("authorizedkeysfile"):
        if ".." in path_value.split("/") or (path_value.startswith("/") and "/.ssh/" not in path_value):
            f, ln = src("authorizedkeysfile")
            c.add("sshd-akfile-outside-ssh", f"AuthorizedKeysFile {path_value}", f, ln)
    if eff.boolean("x11forwarding"):
        f, ln = src("x11forwarding")
        c.add("sshd-x11-forwarding", f"X11Forwarding {eff.text('x11forwarding')}", f, ln)
    tcp_fwd = eff.text("allowtcpforwarding").strip().lower()
    if tcp_fwd in ("yes", "all", "both"):
        f, ln = src("allowtcpforwarding")
        c.add("sshd-allow-tcp-forwarding", f"AllowTcpForwarding {tcp_fwd}", f, ln)
    gp = eff.text("gatewayports").strip().lower()
    if gp in ("yes", "clientspecified"):
        f, ln = src("gatewayports")
        c.add("sshd-gateway-ports", f"GatewayPorts {gp}", f, ln)
    if eff.text("permittunnel").strip().lower() not in ("no", "none"):
        f, ln = src("permittunnel")
        c.add("sshd-permit-tunnel", f"PermitTunnel {eff.text('permittunnel')}", f, ln)
    if eff.boolean("allowagentforwarding"):
        f, ln = src("allowagentforwarding")
        c.add("sshd-agent-forwarding", f"AllowAgentForwarding {eff.text('allowagentforwarding')}", f, ln)
    if eff.boolean("usedns"):
        f, ln = src("usedns")
        c.add("sshd-usedns-yes", f"UseDNS {eff.text('usedns')}", f, ln)
    try:
        alive = sshd_mod.parse_time(eff.text("clientaliveinterval"))
    except ValueError:
        alive = 0
    if alive == 0:
        f, ln = src("clientaliveinterval")
        c.add("sshd-clientalive-zero", f"ClientAliveInterval {eff.text('clientaliveinterval')}", f, ln)
    if eff.text("loglevel").strip().upper() in ("QUIET", "FATAL", "ERROR"):
        f, ln = src("loglevel")
        c.add("sshd-loglevel-low", f"LogLevel {eff.text('loglevel')}", f, ln)
    if eff.text("banner").strip().lower() in ("none", ""):
        f, ln = src("banner")
        c.add("sshd-banner-missing", "Banner none", f, ln)

    ports = eff.list("port")
    if "22" not in ports:
        f, ln = src("port")
        c.add("sshd-port-nonstandard", f"Port {' '.join(ports)}", f, ln)

    listens = eff.list("listenaddress")
    if any(a in ("0.0.0.0", "::", "*", "") for a in listens):
        f, ln = src("listenaddress")
        c.add("sshd-listen-wildcard", f"ListenAddress {' '.join(listens)}", f, ln)

    subsystems = eff.list("subsystem")
    if not any(s.split() and s.split()[0].lower() == "sftp" for s in subsystems):
        f, ln = src("subsystem")
        c.add("sshd-subsystem-sftp-missing", "Subsystem sftp 없음", f, ln)

    # ---------------------------------------------------------- sshd crypto
    for keyword, weak_fn, weak_rule in [
        ("kexalgorithms", crypto_mod.weak_kex_detail, "crypto-kex-weak"),
        ("ciphers", crypto_mod.weak_cipher_detail, "crypto-ciphers-weak"),
        ("macs", crypto_mod.weak_mac_detail, "crypto-macs-weak"),
    ]:
        ev = eff[keyword]
        if ev.default:
            continue
        tokens = crypto_mod.split_list(ev.text)
        weak = weak_fn(tokens)
        if weak:
            c.add(weak_rule, ", ".join(f"{t}({why})" for t, why in weak), ev.file, ev.line)
        if len(tokens) == 1:
            c.add("crypto-single-algorithm", f"{keyword} 항목 1개: {tokens[0]}", ev.file, ev.line)

    kex_ev = eff["kexalgorithms"]
    if not kex_ev.default:
        tokens = crypto_mod.split_list(kex_ev.text)
        if tokens and not any(crypto_mod.kex_modern(t) for t in tokens):
            c.add("crypto-kex-no-modern", f"KexAlgorithms {' '.join(tokens)}", kex_ev.file, kex_ev.line)
    ciphers_ev = eff["ciphers"]
    if not ciphers_ev.default:
        tokens = crypto_mod.split_list(ciphers_ev.text)
        if tokens and not any(crypto_mod.cipher_aead(t) for t in tokens):
            c.add("crypto-ciphers-no-aead", f"Ciphers {' '.join(tokens)}", ciphers_ev.file, ciphers_ev.line)
    macs_ev = eff["macs"]
    if not macs_ev.default:
        tokens = crypto_mod.split_list(macs_ev.text)
        if tokens and not any(crypto_mod.mac_etm(t) for t in tokens):
            c.add("crypto-macs-no-etm", f"MACs {' '.join(tokens)}", macs_ev.file, macs_ev.line)

    hostkey_ev = eff["hostkey"]
    kinds = [crypto_mod.hostkey_path_kind(p) for p in hostkey_ev.values]
    for path_value, kind in zip(hostkey_ev.values, kinds):
        if kind == "dsa":
            c.add("crypto-hostkey-dsa", f"HostKey {path_value}", hostkey_ev.file, hostkey_ev.line)
    if "ed25519" not in kinds:
        c.add("crypto-hostkey-no-ed25519", f"HostKey {' '.join(hostkey_ev.values)}",
              hostkey_ev.file, hostkey_ev.line)
    if kinds and all(kind == "rsa" for kind in kinds):
        c.add("crypto-hostkey-rsa-only", f"HostKey {' '.join(hostkey_ev.values)}",
              hostkey_ev.file, hostkey_ev.line)

    pub_ev = eff["pubkeyacceptedalgorithms"]
    if not pub_ev.default:
        bad = [t for t in crypto_mod.split_list(pub_ev.text)
               if crypto_mod.rsa_sha1_token(t) or crypto_mod.dss_token(t)]
        if bad:
            c.add("crypto-pubkey-ssh-rsa", ", ".join(bad), pub_ev.file, pub_ev.line)
    hb_ev = eff["hostbasedacceptedalgorithms"]
    if not hb_ev.default:
        bad = [t for t in crypto_mod.split_list(hb_ev.text)
               if crypto_mod.rsa_sha1_token(t) or crypto_mod.dss_token(t)]
        if bad:
            c.add("crypto-hostbased-ssh-rsa", ", ".join(bad), hb_ev.file, hb_ev.line)
    ca_ev = eff["casignaturealgorithms"]
    if not ca_ev.default:
        bad = [t for t in crypto_mod.split_list(ca_ev.text)
               if crypto_mod.rsa_sha1_token(t) or crypto_mod.dss_token(t)]
        if bad:
            c.add("crypto-casignature-ssh-rsa", ", ".join(bad), ca_ev.file, ca_ev.line)

    if b.sshd_mode is not None and b.sshd_mode & 0o022:
        c.add("perm-config-writable", f"{name} 권한 {_mode_str(b.sshd_mode)} — 그룹·다른 사용자가 쓸 수 있다", name)


# ================================================================== ssh_config
def _resolve_identity_path(value: str, doc_dir: Path | None, ctx: dict) -> Path:
    text = value
    home = ctx.get("home") or str(Path.home())
    if text.startswith("~/"):
        return Path(home) / text[2:]
    path = Path(text)
    if path.is_absolute():
        return path
    if doc_dir is not None:
        return doc_dir / path
    return path


def _check_client(b: bundle_mod.Bundle, c: _Collector) -> None:
    doc = b.ssh_config
    if doc is None:
        return
    name = doc.name
    if doc.empty:
        c.add("parse-empty", f"{name} 이 비어 있다 — 기본값으로 동작한다", name)
    for issue in doc.issues:
        code = "client-bad-port" if issue.code == "parse-invalid-port" else issue.code
        c.add(code, issue.message, issue.file, issue.line)

    alias = bundle_mod.client_alias(b.ctx)
    eff = client_mod.effective_client(doc, alias, bundle_mod.client_context(b.ctx))
    for kept, dup in eff.duplicates:
        c.add("parse-duplicate-keyword",
              f"{dup.keyword} — {kept.file}:{kept.line} 의 값이 이기고 {dup.file}:{dup.line} 는 무시된다",
              dup.file, dup.line)
    for block in eff.unevaluated:
        c.add("parse-match-unevaluated", f"Match {block.label()} — 맥락이 없어 적용하지 않았다",
              block.file, block.line)

    if eff.star_first:
        block = doc.host_blocks[0]
        c.add("client-star-first", "Host * 가 첫 Host 블록 — 뒤 Host 들의 같은 설정이 무시된다",
              block.file, block.line)
    if not eff.alias_found:
        c.add("client-alias-not-found", f"별칭 {alias} 에 맞는 Host 블록이 없다")

    def add(rule: str, detail: str, keyword: str) -> None:
        ev = eff[keyword]
        c.add(rule, detail, ev.file, ev.line)

    strict = eff.text("stricthostkeychecking").strip().lower()
    if strict in ("no", "off"):
        add("client-strict-hostkey-no", f"StrictHostKeyChecking {strict}", "stricthostkeychecking")
    elif strict == "accept-new":
        add("client-strict-hostkey-accept-new", "StrictHostKeyChecking accept-new", "stricthostkeychecking")

    for kh in eff.list("userknownhostsfile"):
        if kh.strip() in ("/dev/null", "none"):
            add("client-knownhosts-devnull", f"UserKnownHostsFile {kh}", "userknownhostsfile")
            break

    if eff.boolean("forwardagent"):
        add("client-forward-agent", f"ForwardAgent {eff.text('forwardagent')}", "forwardagent")
    if eff.boolean("forwardx11") or eff.boolean("forwardx11trusted"):
        add("client-forward-x11", f"ForwardX11 {eff.text('forwardx11')} · ForwardX11Trusted {eff.text('forwardx11trusted')}", "forwardx11")
    if eff.text("proxycommand").strip().lower() not in ("none", ""):
        add("client-proxycommand", f"ProxyCommand {eff.text('proxycommand')}", "proxycommand")
    if eff.text("user").strip().lower() == "root":
        add("client-user-root", "User root", "user")

    identities = [v for v in eff.list("identityfile") if v.strip().lower() != "none"]
    if identities:
        if not eff.boolean("identitiesonly"):
            add("client-identitiesonly-missing",
                f"IdentitiesOnly {eff.text('identitiesonly')} · IdentityFile {len(identities)}개", "identitiesonly")
        doc_dir = Path(b.ssh_config_path).parent if b.ssh_config_path else None
        for raw in identities:
            expanded = client_mod.expand_tokens(raw, alias, eff.values, b.ctx)
            if raw.strip().endswith(".pub"):
                add("client-identity-pub", f"IdentityFile {raw}", "identityfile")
            path = _resolve_identity_path(expanded, doc_dir, b.ctx)
            if not path.exists() or not path.is_file():
                add("client-identity-missing", f"IdentityFile {raw} → {path} 없음", "identityfile")
                continue
            mode = stat.S_IMODE(path.stat().st_mode)
            if mode & 0o077:
                add("client-identity-perms", f"IdentityFile {raw} 권한 {_mode_str(mode)}", "identityfile")
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if keys_mod.looks_like_private_key(text):
                info = keys_mod.parse_private_key_text(text)
                if not info.encrypted:
                    add("client-identity-unencrypted", f"IdentityFile {raw} — 암호 없는 개인키", "identityfile")

    try:
        alive = sshd_mod.parse_time(eff.text("serveraliveinterval"))
    except ValueError:
        alive = 0
    if alive == 0:
        add("client-serveralive-zero", f"ServerAliveInterval {eff.text('serveraliveinterval')}", "serveraliveinterval")
    if eff.text("controlmaster").strip().lower() not in ("no", "none", ""):
        add("client-controlmaster", f"ControlMaster {eff.text('controlmaster')}", "controlmaster")

    # ------------------------------------------------------- 클라이언트 알고리즘
    for keyword, weak_fn, weak_rule in [
        ("kexalgorithms", crypto_mod.weak_kex_detail, "crypto-client-kex-weak"),
        ("ciphers", crypto_mod.weak_cipher_detail, "crypto-client-ciphers-weak"),
        ("macs", crypto_mod.weak_mac_detail, "crypto-client-macs-weak"),
    ]:
        ev = eff[keyword]
        if ev.default:
            continue
        tokens = crypto_mod.split_list(ev.text)
        weak = weak_fn(tokens)
        if weak:
            c.add(weak_rule, ", ".join(f"{t}({why})" for t, why in weak), ev.file, ev.line)
        if len(tokens) == 1:
            c.add("crypto-client-single-algorithm", f"{keyword} 항목 1개: {tokens[0]}", ev.file, ev.line)
    for keyword, rule in [("hostkeyalgorithms", "crypto-client-hostkey-weak"),
                          ("pubkeyacceptedalgorithms", "crypto-client-pubkey-ssh-rsa")]:
        ev = eff[keyword]
        if ev.default:
            continue
        bad = [t for t in crypto_mod.split_list(ev.text)
               if crypto_mod.rsa_sha1_token(t) or crypto_mod.dss_token(t)]
        if bad:
            c.add(rule, ", ".join(bad), ev.file, ev.line)

    if b.ssh_config_mode is not None and b.ssh_config_mode & 0o022:
        c.add("perm-config-writable", f"{name} 권한 {_mode_str(b.ssh_config_mode)} — 그룹·다른 사용자가 쓸 수 있다", name)


def _cipher_weak(cipher: str) -> bool:
    low = cipher.lower()
    return "cbc" in low or "3des" in low or low.startswith("des")


# ================================================================== 키
def _key_type_checks(c: _Collector, pub: keys_mod.PublicKey, file: str | None, line: int | None,
                     *, prefix: str = "key", ak: bool = False) -> None:
    """공개키 하나의 형식·크기·인증서 검사. prefix 'key' 또는 'ak'."""
    kt = pub.key_type
    low = kt.lower()
    if low.startswith("ssh-dss"):
        c.add("ak-weak-key-dss" if ak else "key-dss", f"{kt} {pub.bits}비트 {pub.fingerprint}", file, line)
    elif low.startswith("ssh-rsa") and not pub.is_cert:
        if pub.bits < 2048:
            c.add("ak-rsa-small" if ak else "key-rsa-small", f"RSA {pub.bits}비트 {pub.fingerprint}", file, line)
        elif pub.bits == 2048:
            c.add("ak-rsa-2048" if ak else "key-rsa-2048", f"RSA 2048비트 {pub.fingerprint}", file, line)
    elif low.startswith("ecdsa-sha2-") and not pub.is_cert:
        if not ak:
            c.add("key-ecdsa-nist", f"{kt} {pub.bits}비트 {pub.fingerprint}", file, line)
    elif low.startswith("sk-"):
        if not ak:
            c.add("key-fido", f"{kt} {pub.bits}비트 app={pub.application}", file, line)


def _cert_checks(c: _Collector, pub: keys_mod.PublicKey, file: str | None, line: int | None,
                 now: int) -> None:
    if not pub.cert:
        return
    cert = pub.cert
    if cert.valid_before != UINT64_MAX and cert.valid_before < now:
        c.add("key-cert-expired", f"valid_before {cert.valid_before} < now {now} ({cert.key_id})", file, line)
    if cert.valid_after > now:
        c.add("key-cert-not-yet-valid", f"valid_after {cert.valid_after} > now {now} ({cert.key_id})", file, line)
    if cert.valid_before == UINT64_MAX:
        c.add("key-cert-unbounded", f"{cert.key_id} — valid_before forever", file, line)
    if any("*" in p or "?" in p for p in cert.principals):
        c.add("key-cert-wildcard-principals", f"principals {cert.principals}", file, line)
    sig_type = cert.signature_key_type.lower()
    ca_weak = (sig_type.startswith("ssh-dss") or
               (sig_type.startswith("ssh-rsa") and cert.signature_key_bits < 2048))
    if ca_weak:
        c.add("key-cert-ca-weak", f"CA {cert.signature_key_type} {cert.signature_key_bits}비트", file, line)


def _check_keys(b: bundle_mod.Bundle, c: _Collector) -> None:
    now = bundle_mod.now_ts(b.ctx)
    for item in b.keys:
        name = item.name
        if item.kind == "private":
            info = item.private
            if info is None:
                continue
            for issue in info.issues:
                c.add("key-invalid-format", f"{name}: {issue}", name)
            if info.legacy_pem:
                c.add("key-private-legacy-pem", f"{name} — {info.format}", name)
            if not info.encrypted:
                c.add("key-private-unencrypted", f"{name} — {info.describe()}", name)
            elif info.cipher and _cipher_weak(info.cipher):
                c.add("key-private-cipher-weak", f"{name} cipher {info.cipher}", name)
            if info.kdf_rounds is not None and info.kdf_rounds < 16:
                c.add("key-private-kdf-rounds", f"{name} bcrypt {info.kdf_rounds} 라운드", name)
            if info.comment and "@" in info.comment and " " not in info.comment:
                c.add("key-private-comment-default", f"{name} comment {info.comment!r}", name)
            if item.mode is not None and item.mode & 0o077:
                c.add("key-private-perms", f"{name} 권한 {_mode_str(item.mode)}", name)
            if item.dir_mode is not None:
                _dir_checks(c, name, item.dir_mode)
            if info.key_type:
                low = info.key_type.lower()
                if low.startswith("ssh-dss"):
                    c.add("key-dss", f"{name} {info.key_type} {info.bits}비트", name)
                elif low.startswith("ssh-rsa") and info.bits:
                    if info.bits < 2048:
                        c.add("key-rsa-small", f"{name} RSA {info.bits}비트", name)
                    elif info.bits == 2048:
                        c.add("key-rsa-2048", f"{name} RSA 2048비트", name)
                elif low.startswith("ecdsa-sha2-"):
                    c.add("key-ecdsa-nist", f"{name} {info.key_type} {info.bits}비트", name)
            if item.public is not None and item.public.is_cert:
                _cert_checks(c, item.public, name, None, now)
            if item.pair_mismatch:
                code, detail = item.pair_mismatch
                c.add("key-pair-mismatch", f"{name}: {detail}", name)
        elif item.kind == "public" and item.public is not None:
            pub = item.public
            _key_type_checks(c, pub, name, None)
            _cert_checks(c, pub, name, None, now)
            if item.mode is not None and item.mode & 0o022:
                c.add("perm-public-key-writable", f"{name} 권한 {_mode_str(item.mode)}", name)
        elif item.kind == "unknown" and item.parse_error:
            code, detail = item.parse_error
            c.add(code, f"{name}: {detail}", name)


def _dir_checks(c: _Collector, name: str, dir_mode: int) -> None:
    if dir_mode & 0o022:
        c.add("perm-ssh-dir-writable", f".ssh 디렉터리 권한 {_mode_str(dir_mode)}", name)
    elif dir_mode & 0o077:
        c.add("perm-ssh-dir-loose", f".ssh 디렉터리 권한 {_mode_str(dir_mode)}", name)


# ================================================================== authorized_keys
def _check_authorized_keys(b: bundle_mod.Bundle, c: _Collector) -> None:
    now = bundle_mod.now_ts(b.ctx)
    context_user = str(b.ctx.get("user") or "")
    for item in b.authorized_keys:
        name = item.name
        parse = item.parse
        for code, message, line in parse.issues:
            c.add(code, message, name, line)
        if not parse.entries:
            c.add("ak-empty-file", f"{name} — 키가 없다", name)
        if item.mode is not None and item.mode & 0o022:
            c.add("perm-authorized-keys-writable", f"{name} 권한 {_mode_str(item.mode)}", name)
        if item.dir_mode is not None:
            _dir_checks(c, name, item.dir_mode)
        fingerprints: dict[str, int] = {}
        raw_lines = item.text.splitlines()
        for entry in parse.entries:
            key = entry.key
            fp = key.fingerprint
            if fp in fingerprints:
                c.add("ak-duplicate-key", f"{name} {fp} — {fingerprints[fp]}번 줄과 중복", name, entry.line)
            else:
                fingerprints[fp] = entry.line
            # 키 약함
            if key.key_type.lower().startswith("ssh-dss"):
                c.add("ak-weak-key-dss", f"{key.key_type} {key.bits}비트 {fp}", name, entry.line)
            elif key.key_type.lower().startswith("ssh-rsa") and not key.is_cert:
                if key.bits < 2048:
                    c.add("ak-rsa-small", f"RSA {key.bits}비트 {fp}", name, entry.line)
                elif key.bits == 2048:
                    c.add("ak-rsa-2048", f"RSA 2048비트 {fp}", name, entry.line)
            if entry.line - 1 < len(raw_lines) and len(raw_lines[entry.line - 1]) > 8192:
                c.add("ak-line-too-long", f"{len(raw_lines[entry.line - 1])}자 줄 — sshd 가 자를 수 있다", name, entry.line)
            opts = entry.options
            if not opts:
                if context_user == "root":
                    c.add("ak-root-unrestricted", f"root 키 {fp} — 옵션 없음", name, entry.line)
                else:
                    c.add("ak-unrestricted-key", f"{fp} — 옵션 없음", name, entry.line)
                continue
            if "from" in opts:
                value = str(opts["from"])
                patterns = [p.strip() for p in value.split(",")]
                if any(p in ("*", "0.0.0.0/0", "::/0", "any") or p.endswith("*") or "?" in p for p in patterns):
                    c.add("ak-from-wildcard", f"from=\"{value}\"", name, entry.line)
            if not any(opt in opts for opt in ("restrict", "no-port-forwarding", "permitopen")):
                c.add("ak-port-forwarding-open", f"{fp} — 옵션 {entry.option_text}", name, entry.line)
            if not any(opt in opts for opt in ("restrict", "no-agent-forwarding")):
                c.add("ak-agent-forwarding-open", f"{fp} — 옵션 {entry.option_text}", name, entry.line)
            if "permitopen" in opts and str(opts["permitopen"]).strip().lower() in ("any", "*"):
                c.add("ak-permitopen-any", f"permitopen=\"{opts['permitopen']}\"", name, entry.line)
            if "permitlisten" in opts and str(opts["permitlisten"]).strip().lower() in ("any", "*", "*:*"):
                c.add("ak-permitlisten-any", f"permitlisten=\"{opts['permitlisten']}\"", name, entry.line)
            if "cert-authority" in opts:
                c.add("ak-cert-authority", f"{fp} — cert-authority", name, entry.line)
            if "expiry-time" in opts:
                expiry = str(opts["expiry-time"])
                if _expiry_past(expiry, now):
                    c.add("ak-expired-option", f"expiry-time=\"{expiry}\"", name, entry.line)
            if "environment" in opts:
                c.add("ak-environment-option", f"environment=\"{opts['environment']}\"", name, entry.line)
            if "tunnel" in opts:
                c.add("ak-tunnel-option", f"tunnel=\"{opts['tunnel']}\"", name, entry.line)


def _expiry_past(value: str, now: int) -> bool:
    text = value.strip().replace("-", "").replace("Z", "")
    formats = [(14, "%Y%m%d%H%M%S"), (12, "%Y%m%d%H%M"), (8, "%Y%m%d")]
    from datetime import datetime, timezone
    for size, fmt in formats:
        if len(text) == size:
            try:
                dt = datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
            except ValueError:
                return False
            return int(dt.timestamp()) < now
    return False


# ================================================================== known_hosts
def _check_known_hosts(b: bundle_mod.Bundle, c: _Collector) -> None:
    for item in b.known_hosts:
        name = item.name
        parse = item.parse
        for code, message, line in parse.issues:
            c.add(code, message, name, line)
        if not parse.entries:
            c.add("kh-empty", f"{name} — 항목이 없다", name)
        if item.mode is not None and item.mode & 0o022:
            c.add("perm-known-hosts-writable", f"{name} 권한 {_mode_str(item.mode)}", name)
        lookup = str(b.ctx.get("host") or b.ctx.get("alias") or "")
        if lookup and parse.entries:
            has_hashed = any(e.hashed for e in parse.entries)
            matched = any(keys_mod.host_in_entry(lookup, e) for e in parse.entries if not e.hashed)
            if not matched and not has_hashed:
                c.add("kh-host-missing", f"{name} 에 {lookup} 항목이 없다", name)
        seen: dict[tuple[str, str], str] = {}
        for entry in parse.entries:
            key = entry.key
            for marker in entry.markers:
                if marker == "@revoked":
                    c.add("kh-revoked", f"{key.fingerprint} @revoked", name, entry.line)
                elif marker == "@cert-authority":
                    c.add("kh-cert-authority", f"{key.fingerprint} @cert-authority", name, entry.line)
            low = key.key_type.lower()
            if low.startswith("ssh-dss"):
                c.add("kh-weak-key", f"{key.key_type} {key.bits}비트 {key.fingerprint}", name, entry.line)
            elif low.startswith("ssh-rsa") and not key.is_cert:
                if key.bits < 2048:
                    c.add("kh-weak-key", f"RSA {key.bits}비트 {key.fingerprint}", name, entry.line)
                elif key.bits == 2048:
                    c.add("kh-rsa-2048", f"RSA 2048비트 {key.fingerprint}", name, entry.line)
            for host in entry.hosts:
                if not entry.hashed and ("*" in host or "?" in host):
                    c.add("kh-wildcard-host", f"{host} — 와일드카드 호스트", name, entry.line)
                slot = (host.lower(), key.key_type)
                if slot in seen and seen[slot] != key.fingerprint:
                    c.add("kh-conflict", f"{host} {key.key_type}: {seen[slot]} ≠ {key.fingerprint}", name, entry.line)
                else:
                    seen[slot] = key.fingerprint


# ================================================================== 잠금
def _check_lockout(b: bundle_mod.Bundle, c: _Collector) -> None:
    doc = b.sshd
    if doc is None:
        return
    eff = sshd_mod.effective_sshd(doc, bundle_mod.sshd_context(b.ctx))
    pubkey = eff.boolean("pubkeyauthentication")
    password = eff.boolean("passwordauthentication")
    kbdint = eff.boolean("kbdinteractiveauthentication")
    root_login = eff.text("permitrootlogin").strip().lower()
    ak_entries = sum(len(item.parse.entries) for item in b.authorized_keys)
    ak_loaded = bool(b.authorized_keys)

    if not pubkey and not password and not kbdint:
        c.add("lockout-no-auth-method", "PubkeyAuthentication·PasswordAuthentication·KbdInteractiveAuthentication 모두 no")
    if not password and not kbdint and pubkey:
        if not ak_loaded:
            c.add("lockout-password-off-no-key",
                  "비밀번호 인증이 꺼져 있는데 authorized_keys 가 함께 오지 않았다 — 키 설치 여부를 확인할 수 없다")
        elif ak_entries == 0:
            c.add("lockout-no-auth-method", "비밀번호 인증이 꺼져 있고 authorized_keys 가 비어 있다 — 로그인할 수 없다")

    allow_users = [t for v in eff.list("allowusers") for t in v.replace(",", " ").split()]
    allow_groups = [t for v in eff.list("allowgroups") for t in v.replace(",", " ").split()]
    if root_login == "no" and allow_users and all(u == "root" for u in allow_users) and not allow_groups:
        c.add("lockout-allowusers-only-root", f"AllowUsers {' '.join(allow_users)} · PermitRootLogin no")
    user = b.ctx.get("user")
    if user and allow_users and not allow_groups:
        if not any(sshd_mod.pattern_list_match(str(user), spec) for spec in allow_users):
            c.add("lockout-allowusers-excludes-user", f"user {user} ∉ AllowUsers {' '.join(allow_users)}")
    if user and allow_groups and not allow_users:
        groups = b.ctx.get("groups")
        if groups is not None and not any(sshd_mod.pattern_list_match(str(g), spec)
                                          for g in groups for spec in allow_groups):
            c.add("lockout-allowusers-excludes-user", f"user {user} 그룹 {groups} ∉ AllowGroups {' '.join(allow_groups)}")
    deny_users = [t for v in eff.list("denyusers") for t in v.replace(",", " ").split()]
    if user and deny_users and any(sshd_mod.pattern_list_match(str(user), spec) for spec in deny_users):
        c.add("lockout-denyusers-user", f"user {user} ∈ DenyUsers {' '.join(deny_users)}")

    if password and not pubkey:
        c.add("lockout-password-only", "PasswordAuthentication yes · PubkeyAuthentication no")

    port_ev = eff["port"]
    if not port_ev.default and "22" not in eff.list("port"):
        c.add("lockout-port-socket", f"Port {' '.join(eff.list('port'))} — ssh.socket·방화벽 확인 필요",
              port_ev.file, port_ev.line)


# ================================================================== 공개 API
def audit_bundle(b: bundle_mod.Bundle) -> AuditResult:
    c = _Collector()
    _check_sshd(b, c)
    _check_client(b, c)
    _check_keys(b, c)
    _check_authorized_keys(b, c)
    _check_known_hosts(b, c)
    _check_lockout(b, c)
    findings = sorted(c.items, key=lambda f: (SEVERITY_ORDER[f.severity], f.rule, f.file or "", f.line or 0))
    counts = {BLOCK: 0, HOLD: 0, WARN: 0, NOTE: 0}
    area_counts: dict[str, int] = {}
    for f in findings:
        counts[f.severity] += 1
        area = RULES[f.rule].area
        area_counts[area] = area_counts.get(area, 0) + 1
    score = max(0, 100 - PENALTY[BLOCK] * counts[BLOCK] - PENALTY[WARN] * counts[WARN])
    if counts[BLOCK] or counts[HOLD]:
        verdict = "hold"
    elif counts[WARN]:
        verdict = "warn"
    else:
        verdict = "pass"
    return AuditResult(findings, score, verdict, counts, area_counts)
