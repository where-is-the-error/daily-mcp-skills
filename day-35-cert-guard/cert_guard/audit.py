"""감사 — PEM·구조·유효기간·체인·신뢰·호스트·키·확장·정책을 재서 규칙으로 바꾼다."""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import rules as rules_mod
from .chain import ChainAnalysis, analyze_chain
from .crypto import MatchResult, dnsname_problem, match_hostname, normalize_host, public_key_problem, \
    wildcard_problem
from .pem import PemDocument, parse_pem
from .x509 import CURVES, WEAK_CURVES, Cert, parse_certificate

DAY = 86400.0


def parse_when(value: str | datetime | None) -> datetime:
    """검사 시각 — ISO 8601(끝 Z 허용) 또는 YYYY-MM-DD. 없으면 지금(UTC)."""
    if value is None or value == "":
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = value.strip()
    if len(text) == 10:
        text += "T00:00:00+00:00"
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"시각을 읽지 못했습니다: {value!r} (예: 2026-12-21T09:00:00Z)") from exc
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


@dataclass
class Finding:
    rule_id: str
    rule: rules_mod.Rule
    message: str
    cert_index: int | None = None

    @property
    def id(self) -> str:
        return self.rule_id

    @property
    def group(self) -> str:
        return self.rule.group

    @property
    def severity(self) -> str:
        return self.rule.severity

    @property
    def title(self) -> str:
        return self.rule.title

    @property
    def evidence(self) -> str:
        return self.message


@dataclass
class Audit:
    name: str
    raw: bytes
    doc: PemDocument
    certs: list[Cert] = field(default_factory=list)
    chain: ChainAnalysis | None = None
    findings: list[Finding] = field(default_factory=list)
    hostname: str | None = None
    at_time: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    roots: list[Cert] | None = None
    roots_label: str | None = None
    match: MatchResult | None = None
    parse_errors: list[str] = field(default_factory=list)
    source_path: str | None = None
    _seen: set[tuple[str, int | None]] = field(default_factory=set, repr=False)

    @property
    def score(self) -> int:
        total = 100
        for f in self.findings:
            total += rules_mod.WEIGHTS[f.severity]
        return max(0, total)

    def counts(self) -> dict[str, int]:
        out = {rules_mod.BLOCK: 0, rules_mod.WARN: 0, rules_mod.INFO: 0}
        for f in self.findings:
            out[f.severity] += 1
        return out

    @property
    def verdict(self) -> str:
        c = self.counts()
        if c[rules_mod.BLOCK]:
            return "hold"
        if c[rules_mod.WARN]:
            return "warn"
        return "pass"

    def by_group(self, group: str) -> list[Finding]:
        return [f for f in self.findings if f.group == group]

    def codes(self) -> list[str]:
        return [f.id for f in self.findings]

    def add(self, rule_id: str, message: str, cert_index: int | None = None) -> None:
        rule = rules_mod.BY_ID.get(rule_id)
        if rule is None:
            raise KeyError(f"규칙 카탈로그에 없는 id: {rule_id}")
        key = (rule_id, cert_index)
        if key in self._seen:
            return
        self._seen.add(key)
        self.findings.append(Finding(rule_id=rule_id, rule=rule, message=message, cert_index=cert_index))

    def active_cert(self) -> Cert | None:
        """호스트·확장 규칙을 적용할 '서버 인증서' — 리프, 없으면 0번(자체 서명 아닐 때)."""
        if not self.certs:
            return None
        if self.chain is not None and self.chain.leaf is not None:
            return self.certs[self.chain.leaf]
        first = self.certs[0]
        return None if first.self_issued else first

    def role_of(self, index: int) -> str:
        if self.chain is None:
            return "extra"
        return self.chain.role_of(index)


def _cert_tag(audit: Audit, index: int) -> str:
    c = audit.certs[index]
    cn = c.subj_cn or c.subject.text()
    role = {"leaf": "리프", "intermediate": "중간", "root": "루트", "duplicate": "중복",
            "extra": "여분", "ca": "CA"}.get(audit.role_of(index), audit.role_of(index))
    return f"{role} #{index + 1} {cn}"


def audit_bytes(data: bytes | str, *, name: str = "bundle", hostname: str | None = None,
                at_time: str | datetime | None = None, roots: list[Cert] | None = None,
                roots_label: str | None = None) -> Audit:
    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    moment = parse_when(at_time)
    doc = parse_pem(raw)
    audit = Audit(name=name, raw=raw, doc=doc, hostname=(hostname or "").strip() or None,
                  at_time=moment, roots=roots, roots_label=roots_label)
    _pem_rules(audit)
    _parse_certs(audit)
    if audit.certs:
        audit.chain = analyze_chain(audit.certs, roots)
        _chain_rules(audit)
        _trust_rules(audit)
        _cert_rules(audit)
        _host_rules(audit)
    return audit


def audit_text(text: str, **kwargs) -> Audit:
    return audit_bytes(text.encode("utf-8"), **{**kwargs, "name": kwargs.get("name", "(문자열)")})


def audit_file(path: str | Path, **kwargs) -> Audit:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(str(p))
    if p.is_dir():
        raise ValueError(f"{path} 는 폴더입니다 — 파일을 주세요")
    audit = audit_bytes(p.read_bytes(), **{**kwargs, "name": kwargs.get("name", p.name)})
    audit.source_path = str(p.resolve())
    return audit


# ---------------------------------------------------------------------- PEM
def _pem_rules(audit: Audit) -> None:
    doc = audit.doc
    for issue in doc.issues:
        if issue.code in rules_mod.BY_ID:
            audit.add(issue.code, issue.message)
    if doc.stats.has_bom:
        audit.add("pem-bom", "파일 첫 3바이트가 EF BB BF (UTF-8 BOM)")
    if doc.stats.der_input:
        audit.add("pem-der-input", f"PEM 울타리 없이 DER {len(audit.raw):,}B")
    if len(audit.raw) > 16384:
        audit.add("pem-size-over-16k", f"번들 {len(audit.raw):,}B (> 16,384B)")


def _parse_certs(audit: Audit) -> None:
    doc = audit.doc
    if doc.blocks:
        for block in doc.cert_blocks():
            if block.der is None:
                continue  # base64 오류·빈 블록은 _pem_rules 가 이미 잡았다
            try:
                cert = parse_certificate(block.der, len(audit.certs))
                audit.certs.append(cert)
            except Exception as exc:
                audit.parse_errors.append(f"블록 #{block.index + 1}: {exc}")
                audit.add("pem-unreadable-der",
                          f"블록 #{block.index + 1} ({len(block.der):,}B) — {exc}")
    elif doc.der_candidate is not None:
        try:
            audit.certs.append(parse_certificate(doc.der_candidate, 0))
        except Exception as exc:
            audit.parse_errors.append(str(exc))
            audit.add("pem-unreadable-der", f"DER — {exc}")
    if len(audit.certs) > 5:
        audit.add("pem-too-many-certs", f"인증서 {len(audit.certs)}개")


# ---------------------------------------------------------------------- 체인
def _chain_rules(audit: Audit) -> None:
    chain = audit.chain
    assert chain is not None
    certs = audit.certs

    for idx in chain.duplicates:
        audit.add("pem-duplicate-cert",
                  f"#{idx + 1} 이 #{next(i for i, c in enumerate(certs) if c.fingerprint_sha256 == certs[idx].fingerprint_sha256) + 1} 과 같은 인증서"
                  f" (지문 {certs[idx].fingerprint_sha256[:16]}…)")

    if chain.leaf is None:
        audit.add("chain-no-leaf", f"CA:true·자체 서명이 아닌 인증서가 없습니다 (인증서 {len(certs)}개)")
    else:
        if chain.leaf != 0:
            audit.add("chain-leaf-not-first",
                      f"리프는 #{chain.leaf + 1} 인데 첫 블록은 #{1} {certs[0].subj_cn or certs[0].subject.text()} 입니다")
        if chain.multiple_leaves:
            names = ", ".join(f"#{i + 1} {certs[i].subj_cn or ''}".strip() for i in chain.multiple_leaves)
            audit.add("chain-multiple-leaves", f"리프 말고도 CA:false 인증서가 있습니다: {names}")
        if chain.leaf in chain.self_signed_indices:
            audit.add("chain-self-signed-leaf",
                      f"#{chain.leaf + 1} {certs[chain.leaf].subj_cn or ''} 이 스스로 서명합니다")

    for idx in chain.self_signed_indices:
        if idx != chain.leaf:
            c = certs[idx]
            audit.add("chain-root-in-bundle",
                      f"#{idx + 1} {c.subj_cn or c.subject.text()} — 자체 서명 루트가 번들에 들어 있습니다",
                      idx)

    if chain.missing is not None:
        m = chain.missing
        aki = f" · AKI {m['aki'][:16]}…" if m.get("aki") else ""
        audit.add("chain-missing-intermediate",
                  f"'{m['from_subject']}' 의 발급자 '{m['issuer']}' 인증서를 번들·저장소에서 찾지 못했습니다{aki}")

    for idx in chain.signature_invalid:
        link = next((l for l in chain.links if l.child == idx), None)
        audit.add("chain-signature-invalid",
                  f"#{idx + 1} {certs[idx].subj_cn or ''} — {link.reason if link else '서명 불일치'}", idx)
    for idx in chain.uncheckable:
        link = next((l for l in chain.links if l.child == idx), None)
        audit.add("chain-signature-uncheckable",
                  f"#{idx + 1} {certs[idx].subj_cn or ''} — {link.reason if link else '검증 미지원'}", idx)
    if chain.loops:
        audit.add("chain-loop", "발급자를 따라가다 이미 지난 인증서로 돌아왔습니다")
    for link in chain.links:
        if link.aki_match is False:
            child = certs[link.child]
            audit.add("chain-aki-ski-mismatch",
                      f"#{link.child + 1} {child.subj_cn or ''} 의 AKI keyIdentifier 가 발급자 SKI 와 다릅니다",
                      link.child)

    for item in chain.constraints:
        idx = item["index"]
        c = certs[idx]
        who = f"#{idx + 1} {c.subj_cn or c.subject.text()}"
        kind = item["kind"]
        if kind == "bc-missing":
            audit.add("chain-ca-basic-constraints-missing", f"{who} — BasicConstraints 없음", idx)
        elif kind == "ca-false":
            audit.add("chain-ca-false-on-intermediate", f"{who} — BasicConstraints CA:false", idx)
        elif kind == "no-certsign":
            audit.add("chain-ca-no-certsign", f"{who} — KeyUsage 에 keyCertSign 없음", idx)
        elif kind == "ca-eku":
            audit.add("chain-ca-eku-restrict", f"{who} — EKU 에 serverAuth 없음", idx)
        elif kind == "pathlen":
            audit.add("chain-pathlen-exceeded",
                      f"{who} — pathLenConstraint {item['path_len']} 인데 아래에 CA {item['below']}개", idx)
    if chain.extra:
        names = ", ".join(f"#{i + 1} {certs[i].subj_cn or ''}".strip() for i in chain.extra)
        audit.add("chain-extra-cert", f"경로 밖 인증서: {names}")
    if len(chain.path) > 4:
        audit.add("chain-depth-over-4", f"리프에서 끝까지 {len(chain.path)}단계")


# ---------------------------------------------------------------------- 신뢰
def _nc_entry_matches(entry: str, host: str, *, excluded: bool = False) -> bool:
    entry = entry.strip().lower()
    if host.endswith("."):
        host = host[:-1]
    if entry.startswith("."):
        return host.endswith(entry) or (excluded and host == entry[1:])
    return host == entry


def _trust_rules(audit: Audit) -> None:
    chain = audit.chain
    certs = audit.certs
    roots = audit.roots
    if roots is None:
        audit.add("trust-unchecked", "신뢰 저장소(roots) 없이 번들과 체인만 판정했습니다")
        return
    if len(roots) == 0:
        audit.add("trust-no-roots", "신뢰 저장소에서 읽은 루트 인증서가 0개입니다")
        return
    leaf = chain.leaf
    if leaf is not None and leaf in chain.self_signed_indices and chain.trusted \
            and chain.anchor_kind == "store":
        audit.add("trust-leaf-is-root",
                  f"리프 #{leaf + 1} 의 지문이 신뢰 저장소에 그대로 있습니다", leaf)
    if chain.trusted and chain.anchor_kind == "store":
        anchor = roots[chain.anchor_root_index] if chain.anchor_root_index is not None else None
        if anchor is not None:
            if not anchor.self_issued:
                audit.add("trust-anchor-not-self-signed",
                          f"저장소에서 만난 {anchor.subj_cn or anchor.subject.text()} 가 자체 서명이 아닙니다")
            if not (anchor.not_before <= audit.at_time <= anchor.not_after):
                audit.add("trust-anchor-expired",
                          f"저장소 루트 {anchor.subj_cn or anchor.subject.text()} 유효기간 "
                          f"{anchor.not_before.date()}~{anchor.not_after.date()}, 검사 시각 {audit.at_time.date()}")
    elif chain.missing is None and leaf is not None:
        if chain.anchor_kind == "bundle-self-signed":
            who = chain.anchor_subject or ""
            audit.add("trust-untrusted-root",
                      f"체인이 자체 서명 '{who}' 에서 끝나는데 신뢰 저장소({audit.roots_label or 'roots'})에 없습니다")
        elif leaf not in chain.self_signed_indices:
            audit.add("trust-untrusted-root",
                      f"체인이 신뢰 저장소({audit.roots_label or 'roots'})의 루트에 닿지 못했습니다")

    # NameConstraints — 경로 위 CA 가 호스트를 허용하는지
    host = audit.hostname
    if host:
        host_norm = normalize_host(host)
        path_certs = [certs[i] for i in chain.path[1:]]
        if chain.anchor_kind == "store" and chain.anchor_root_index is not None:
            path_certs.append(roots[chain.anchor_root_index])
        for ca in path_certs:
            nc = ca.name_constraints
            if nc is None:
                continue
            if nc.permitted_dns:
                if not any(_nc_entry_matches(e, host_norm) for e in nc.permitted_dns):
                    audit.add("trust-name-constraints-permitted",
                              f"{ca.subj_cn or ca.subject.text()} 허용 {nc.permitted_dns} ≠ 호스트 {host_norm}")
            if nc.excluded_dns:
                if any(_nc_entry_matches(e, host_norm, excluded=True) for e in nc.excluded_dns):
                    audit.add("trust-name-constraints-excluded",
                              f"{ca.subj_cn or ca.subject.text()} 제외 {nc.excluded_dns} 에 {host_norm} 이 걸립니다")


# ---------------------------------------------------------------------- 인증서별
def _cert_rules(audit: Audit) -> None:
    chain = audit.chain
    active = audit.active_cert()
    active_index = active.index if active is not None else None
    for i, c in enumerate(audit.certs):
        tag = _cert_tag(audit, i)
        is_leaf = i == active_index and audit.role_of(i) in ("leaf", "extra", "ca")
        _parse_rules(audit, c, i, tag)
        _time_rules(audit, c, i, tag, is_leaf)
        _key_rules(audit, c, i, tag, is_leaf)
        _ext_rules(audit, c, i, tag, is_leaf)
    if active is not None:
        _policy_rules(audit, active, active.index, _cert_tag(audit, active.index))


def _parse_rules(audit: Audit, c: Cert, i: int, tag: str) -> None:
    if c.version == 1:
        audit.add("cert-version-v1", f"{tag} — v1", i)
    elif c.version == 2:
        audit.add("cert-version-v2", f"{tag} — v2", i)
    elif c.version not in (1, 2, 3):
        audit.add("cert-version-unknown", f"{tag} — 버전 {c.version}", i)
    if c.serial < 0:
        audit.add("cert-serial-negative", f"{tag} — serial {c.serial}", i)
    elif c.serial == 0:
        audit.add("cert-serial-zero", f"{tag} — serial 0", i)
    if len(c.serial_bytes) > 20:
        audit.add("cert-serial-over-20", f"{tag} — serial {len(c.serial_bytes)}옥텟", i)
    if c.sig_alg.oid != c.tbs_sig_alg.oid:
        audit.add("cert-sig-alg-mismatch",
                  f"{tag} — tbs {c.tbs_sig_alg.oid} / 바깥 {c.sig_alg.oid}", i)
    if not c.ext_structure_ok:
        audit.add("cert-structure-broken", f"{tag} — {c.ext_errors[0] if c.ext_errors else '구조'} ", i)
    for err in c.ext_errors:
        if err.startswith("알 수 없는 TBSCertificate") or err.startswith("Extensions") or err.startswith("알 수 없는 TBSCertificate 항목"):
            continue
        if "서명 BIT STRING" in err:
            continue
        audit.add("cert-ext-value-unparsed", f"{tag} — {err}", i)
        break
    counts: dict[str, int] = {}
    for e in c.extensions:
        counts[e.oid] = counts.get(e.oid, 0) + 1
    dups = [oid for oid, n in counts.items() if n > 1]
    if dups:
        audit.add("cert-ext-duplicate", f"{tag} — 확장 OID {', '.join(dups)} 가 중복", i)
    if c.unique_ids_present:
        audit.add("cert-unique-id-present", f"{tag} — uniqueID 있음", i)


def _time_rules(audit: Audit, c: Cert, i: int, tag: str, is_leaf: bool) -> None:
    at = audit.at_time
    if c.not_after < c.not_before:
        audit.add("time-validity-backwards",
                  f"{tag} — {c.not_before_raw} → {c.not_after_raw}", i)
        return
    days_left = (c.not_after - at).total_seconds() / DAY
    if days_left < 0:
        audit.add("time-expired", f"{tag} — notAfter {c.not_after.date()} · {-days_left:.1f}일 전 만료", i)
    elif at < c.not_before:
        days_wait = (c.not_before - at).total_seconds() / DAY
        audit.add("time-not-yet-valid", f"{tag} — notBefore {c.not_before.date()} · {days_wait:.1f}일 뒤 시작", i)
    elif is_leaf:
        if days_left <= 7:
            audit.add("time-expiry-within-7d", f"{tag} — {days_left:.1f}일 남음", i)
        elif days_left <= 30:
            audit.add("time-expiry-within-30d", f"{tag} — {days_left:.1f}일 남음", i)
    lifetime = (c.not_after - c.not_before).total_seconds() / DAY
    if is_leaf:
        if lifetime > 825:
            audit.add("time-lifetime-over-825", f"{tag} — 유효기간 {lifetime:.1f}일", i)
        if lifetime > 398:
            audit.add("time-lifetime-over-398", f"{tag} — 유효기간 {lifetime:.1f}일 (기준 398일)", i)
        if lifetime < 7:
            audit.add("time-lifetime-under-7d", f"{tag} — 유효기간 {lifetime:.1f}일", i)
        if lifetime <= 90:
            audit.add("time-leaf-lifetime-le90", f"{tag} — 유효기간 {lifetime:.1f}일", i)
        na = c.not_after
        if (na.hour, na.minute, na.second, na.microsecond) == (0, 0, 0, 0):
            audit.add("time-notafter-midnight-z", f"{tag} — notAfter {c.not_after_raw}", i)
    elif lifetime > 30 * 365.25:
        audit.add("time-ca-lifetime-over-30y", f"{tag} — 유효기간 {lifetime / 365.25:.1f}년", i)


def _key_rules(audit: Audit, c: Cert, i: int, tag: str, is_leaf: bool) -> None:
    spki = c.spki
    if spki.key_type == "RSA":
        bits = spki.bits or 0
        if bits < 2048:
            audit.add("key-rsa-too-small", f"{tag} — RSA {bits}비트", i)
        elif bits == 2048:
            audit.add("key-rsa-2048", f"{tag} — RSA 2048비트", i)
        if bits > 4096:
            audit.add("key-rsa-over-4096", f"{tag} — RSA {bits}비트", i)
        if spki.rsa_e is not None and spki.rsa_e < 65537:
            audit.add("key-rsa-small-exponent", f"{tag} — e={spki.rsa_e}", i)
    elif spki.key_type == "EC":
        if spki.curve_name is None:
            audit.add("key-ec-unknown-curve", f"{tag} — 곡선 OID {spki.curve_oid}", i)
        else:
            if spki.curve_name in WEAK_CURVES or (spki.bits or 0) < 256:
                audit.add("key-ec-weak-curve", f"{tag} — {spki.curve_name}", i)
            problem = public_key_problem(c)
            if problem == "off-curve":
                audit.add("key-ec-off-curve", f"{tag} — {spki.curve_name} 공개키 점이 곡선 위에 없습니다", i)
            elif problem == "point-encoding":
                audit.add("key-ec-unknown-curve", f"{tag} — EC 공개키 점 인코딩을 읽지 못함", i)
    elif spki.key_type == "DSA":
        audit.add("key-dsa", f"{tag} — DSA" + (f" {spki.bits}비트" if spki.bits else ""), i)
    elif spki.key_type == "Ed25519":
        audit.add("key-ed25519", f"{tag} — Ed25519", i)
    elif spki.key_type not in ("Ed448",):
        audit.add("key-unknown-alg", f"{tag} — {spki.alg_name}", i)

    alg = c.sig_alg
    if alg.kind in ("rsa-pkcs1", "rsa-pss", "ecdsa"):
        if alg.hash_name == "md5":
            audit.add("key-sig-md5", f"{tag} — {alg.name}", i)
        elif alg.hash_name == "sha1":
            if is_leaf:
                audit.add("key-sig-sha1", f"{tag} — {alg.name}", i)
            else:
                audit.add("key-sig-sha1-ca", f"{tag} — {alg.name}", i)
        elif alg.hash_name == "sha224":
            audit.add("key-sig-sha224", f"{tag} — {alg.name}", i)
    elif alg.kind in ("ed25519", "ed448", "dsa"):
        audit.add("key-sig-uncheckable-alg", f"{tag} — {alg.name}", i)
    elif alg.kind == "unknown":
        audit.add("key-sig-uncheckable-alg", f"{tag} — 서명 OID {alg.oid}", i)


def _is_http_url(url: str) -> bool:
    return url.strip().lower().startswith("http://")


def _ext_rules(audit: Audit, c: Cert, i: int, tag: str, is_leaf: bool) -> None:
    for e in c.extensions:
        if e.critical and not e.known:
            audit.add("ext-unknown-critical", f"{tag} — critical OID {e.oid}", i)
    nc = c.name_constraints
    if nc is not None:
        audit.add("ext-name-constraints", f"{tag} — permitted {nc.permitted_dns} · excluded {nc.excluded_dns}", i)
    if c.ext("NetscapeCertType") is not None:
        audit.add("ext-netscape-cert-type", f"{tag} — 2.16.840.1.113730.1.1", i)
    if c.ext("CTPoison") is not None:
        audit.add("ext-ct-poison", f"{tag} — 1.3.6.1.4.1.11129.2.4.3", i)

    if not is_leaf:
        if audit.role_of(i) == "intermediate":
            if c.ext("AKI") is None:
                audit.add("ext-aki-missing", f"{tag} — AKI 없음", i)
            if c.ext("SKI") is None:
                audit.add("ext-ski-missing", f"{tag} — SKI 없음", i)
        return

    bc = c.basic_constraints
    if bc is None:
        if c.version >= 3:
            audit.add("ext-basic-constraints-missing", f"{tag} — BasicConstraints 없음", i)
    else:
        if bc.ca:
            audit.add("ext-leaf-is-ca", f"{tag} — BasicConstraints CA:true", i)
        if bc.path_len is not None:
            audit.add("ext-leaf-pathlen", f"{tag} — pathLenConstraint {bc.path_len}", i)
    ku = c.key_usage
    if ku is None:
        audit.add("ext-keyusage-missing", f"{tag} — KeyUsage 없음", i)
    else:
        if "digitalSignature" not in ku:
            audit.add("ext-leaf-no-digsig", f"{tag} — KeyUsage {', '.join(ku) or '(없음)'}", i)
        if "keyCertSign" in ku:
            audit.add("ext-leaf-certsign", f"{tag} — KeyUsage 에 keyCertSign", i)
    eku = c.eku
    if eku is None:
        audit.add("ext-eku-missing", f"{tag} — EKU 없음", i)
    else:
        if "1.3.6.1.5.5.7.3.1" not in eku:
            audit.add("ext-eku-no-serverauth", f"{tag} — EKU {', '.join(eku) or '(없음)'}", i)
        if "2.5.29.37.0" in eku:
            audit.add("ext-eku-any", f"{tag} — EKU anyExtendedKeyUsage", i)
    if c.ext("AKI") is None:
        audit.add("ext-aki-missing", f"{tag} — AKI 없음", i)
    if c.ext("SKI") is None:
        audit.add("ext-ski-missing", f"{tag} — SKI 없음", i)
    aia = c.aia
    if aia is None or not aia.ca_issuers:
        audit.add("ext-aia-no-ca-issuers", f"{tag} — AIA caIssuers 없음", i)
    urls = []
    if aia is not None:
        urls.extend(aia.ocsp + aia.ca_issuers)
    urls.extend(c.crldp or [])
    http = [u for u in urls if _is_http_url(u)]
    if http:
        audit.add("ext-aia-http", f"{tag} — {http[0]}", i)
    ocsp = aia.ocsp if aia is not None else []
    crl = c.crldp or []
    if not ocsp and not crl:
        audit.add("ext-no-revocation-info", f"{tag} — OCSP·CRL 없음", i)
    sct = c.sct_count
    if sct is None:
        audit.add("ext-ct-sct-missing", f"{tag} — SCT 확장 없음", i)
    elif sct == 1:
        audit.add("ext-ct-sct-one", f"{tag} — SCT 1개", i)


def _policy_rules(audit: Audit, c: Cert, i: int, tag: str) -> None:
    if not c.subject.o:
        audit.add("policy-dv-cert", f"{tag} — 주체에 O 없음", i)
    policies = c.policies
    if policies is None or not policies:
        audit.add("policy-no-policies", f"{tag} — CertificatePolicies 없음", i)
    else:
        if "2.23.140.1.1" in policies:
            audit.add("policy-ev-policy", f"{tag} — 2.23.140.1.1", i)
        known = {"2.23.140.1.1", "2.23.140.1.2.1", "2.23.140.1.2.2", "2.23.140.1.2.3",
                 "2.5.29.32.0"}
        unknown = [p for p in policies if p not in known]
        if unknown:
            audit.add("policy-unknown-policy-oid", f"{tag} — {', '.join(unknown[:3])}", i)
    san_ext = c.ext("SAN")
    if san_ext is not None and san_ext.critical:
        audit.add("policy-san-critical", f"{tag} — SAN critical", i)
    tf = c.tls_feature
    if tf and 5 in tf:
        audit.add("policy-must-staple", f"{tag} — TLSFeature {tf}", i)


# ---------------------------------------------------------------------- 호스트
def _host_rules(audit: Audit) -> None:
    active = audit.active_cert()
    if active is None:
        return
    i = active.index
    tag = _cert_tag(audit, i)
    if not audit.hostname:
        audit.add("host-not-checked", f"{tag} — hostname 이 주어지지 않았습니다", i)
        audit.match = None
        return
    match = match_hostname(active, audit.hostname)
    audit.match = match
    if not active.has_san:
        audit.add("host-san-missing", f"{tag} — SubjectAltName 확장 없음", i)
    if not match.matched:
        san_list = ", ".join(active.dns_names[:4]) or "(없음)"
        audit.add("host-mismatch", f"{tag} — 요청 {match.hostname} · SAN {san_list}", i)
    elif match.kind == "cn-fallback":
        audit.add("host-cn-fallback", f"{tag} — CN {active.subj_cn} 으로만 맞춤", i)
    elif match.kind == "wildcard":
        audit.add("host-wildcard-match", f"{tag} — {match.used} → {match.hostname}", i)

    san = active.san
    if san is not None:
        for name in san.dns:
            wp = wildcard_problem(name)
            if wp == "partial":
                audit.add("host-wildcard-partial", f"{tag} — SAN {name}", i)
            elif wp == "multi":
                audit.add("host-wildcard-multi", f"{tag} — SAN {name}", i)
            elif wp == "broad":
                audit.add("host-wildcard-broad", f"{tag} — SAN {name}", i)
            elif wp == "labels":
                audit.add("host-dnsname-invalid", f"{tag} — SAN {name}", i)
            problem = dnsname_problem(name)
            if problem == "non-ascii":
                audit.add("host-dnsname-non-ascii", f"{tag} — SAN {name}", i)
            elif problem is not None and wp is None and problem != "non-ascii":
                audit.add("host-dnsname-invalid", f"{tag} — SAN {name} ({problem})", i)
        all_names = san.dns + san.ips + san.uris + san.emails
        if len(san.dns) != len(set(x.lower() for x in san.dns)) or len(san.ips) != len(set(san.ips)):
            audit.add("host-san-duplicate", f"{tag} — SAN 항목 {len(all_names)}개 중 중복", i)
        if len(all_names) > 100:
            audit.add("host-san-count-over-100", f"{tag} — SAN {len(all_names)}개", i)
        if san.ips:
            audit.add("host-san-ip-present", f"{tag} — IP {', '.join(san.ips[:4])}", i)
        cn = active.subj_cn
        if cn and san.dns:
            lowered = [normalize_host(x) for x in san.dns]
            if normalize_host(cn) not in lowered:
                audit.add("host-cn-not-in-san", f"{tag} — CN {cn} 이 SAN 에 없음", i)
