"""사람이 읽는 보고서 — 모든 보고서 끝에 이 도구가 판정하지 않는 것을 붙인다."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from . import fix as fix_mod
from . import rules as rules_mod
from .audit import Audit
from .extensions import EKU_OIDS, KU_KO, POLICY_NAMES
from .x509 import Cert

VERDICT_KO = {"pass": "통과", "warn": "주의", "hold": "보류"}
SEVERITY_KO = {"block": "막음", "warn": "주의", "info": "참고"}
SEVERITY_MARK = {"block": "■", "warn": "▲", "info": "·"}
ROLE_KO = {"leaf": "리프", "intermediate": "중간", "root": "루트", "duplicate": "중복",
           "extra": "여분", "ca": "CA"}

LIMITS = (
    "한계: 인증서 파일 안의 값만 봅니다. 브라우저·클라이언트가 실제로 이 체인을 받아들이는지는 "
    "기기·버전·루트 저장소·정책에 따라 달라지고, 폐기(OCSP/CRL) 상태·서버의 TLS 설정·키 교환·HSTS 는 "
    "확인하지 않습니다. 신뢰는 지정한 루트 저장소만으로 판정하며, 와일드카드의 공개 접미사(PSL) 규칙은 "
    "'두 라벨 이상' 만 확인하는 근사입니다. Ed25519·DSA·Ed448 서명 검증과 외부 타임스탬프는 하지 않습니다. "
    "읽지 못한 것은 통과가 아닙니다."
)

AREA_KO = {
    "pem": "PEM·번들", "parse": "구조", "time": "유효기간", "chain": "체인", "trust": "신뢰 경로",
    "host": "호스트 이름", "key": "키·서명", "ext": "확장", "policy": "정책",
}


def summary(audit: Audit) -> str:
    c = audit.counts()
    return (f"점수 {audit.score}/100 · 판정 {VERDICT_KO[audit.verdict]} "
            f"(막음 {c['block']} · 주의 {c['warn']} · 참고 {c['info']})")


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def header(audit: Audit) -> str:
    parts = [audit.name, f"{len(audit.raw):,}B"]
    if audit.certs:
        roles: dict[str, int] = {}
        if audit.chain is not None:
            for i in range(len(audit.certs)):
                r = audit.chain.role_of(i)
                roles[r] = roles.get(r, 0) + 1
        role_txt = " · ".join(f"{ROLE_KO.get(r, r)} {n}" for r, n in roles.items() if n)
        parts.append(f"인증서 {len(audit.certs)}개" + (f" ({role_txt})" if role_txt else ""))
    else:
        parts.append("인증서 0개")
    if audit.hostname:
        parts.append(f"호스트 {audit.hostname}")
    parts.append(_iso(audit.at_time))
    if audit.roots is not None:
        parts.append(f"신뢰 저장소 {audit.roots_label or 'roots'} {len(audit.roots)}개")
    return " · ".join(parts)


def group_table(audit: Audit) -> str:
    rows = [f"{'영역':<14}{'막음':>5}{'주의':>5}{'참고':>5}"]
    for group in rules_mod.GROUPS:
        fs = audit.by_group(group)
        rows.append(f"{AREA_KO[group]:<14}"
                    f"{sum(1 for x in fs if x.severity == 'block'):>5}"
                    f"{sum(1 for x in fs if x.severity == 'warn'):>5}"
                    f"{sum(1 for x in fs if x.severity == 'info'):>5}")
    return "\n".join(rows)


def findings(audit: Audit, groups: list[str] | None = None, limit: int = 6,
             severity: str | None = None) -> str:
    order = {"block": 0, "warn": 1, "info": 2}
    chosen = [f for f in audit.findings
              if (not groups or f.group in groups) and (not severity or f.severity == severity)]
    chosen.sort(key=lambda f: (order[f.severity], rules_mod.GROUPS.index(f.group), f.id,
                               f.cert_index if f.cert_index is not None else -1))
    if not chosen:
        return "걸린 것이 없습니다."
    lines: list[str] = []
    per_group: dict[str, int] = {}
    current = None
    for f in chosen:
        if groups is None and f.group != current:
            current = f.group
            lines.append("")
            lines.append(f"[{AREA_KO[f.group]}]")
        per_group[f.group] = per_group.get(f.group, 0) + 1
        if per_group[f.group] > limit:
            continue
        lines.append(f"{SEVERITY_MARK[f.severity]} [{f.id}] {f.rule.title}")
        if f.evidence:
            lines.append(f"    측정 {f.evidence}")
        lines.append(f"    할 일 {f.rule.advice}")
    hidden = sum(max(0, c - limit) for c in per_group.values())
    if hidden:
        lines.append(f"... {hidden}건 더 (limit 을 올리면 보입니다)")
    return "\n".join(lines).strip("\n")


# ---------------------------------------------------------------------- 영역별
def pem_text(audit: Audit) -> str:
    st = audit.doc.stats
    labels: dict[str, int] = {}
    for b in audit.doc.blocks:
        labels[b.label] = labels.get(b.label, 0) + 1
    label_txt = " · ".join(f"{k} {v}" for k, v in labels.items()) or "(블록 없음)"
    lines = [
        f"크기 {len(audit.raw):,}B · 블록 {len(audit.doc.blocks)}개 ({label_txt})",
        f"줄바꿈 CRLF {st.crlf_lines} · LF {st.lf_lines} · CR {st.cr_only_lines}"
        + (" · BOM 있음" if st.has_bom else "")
        + ("" if st.ends_with_newline else " · 끝 줄바꿈 없음"),
        f"블록 앞 글자 {'있음' if st.leading_text else '없음'} · 뒤 글자 "
        f"{st.trailing_bytes}B · 최대 줄 {st.max_line_len}자",
        "인증서 DER 해석 " + (f"{len(audit.certs)}/{len(audit.doc.cert_blocks())} 성공"
                          if audit.doc.cert_blocks() else ("DER 1개" if st.der_input else "0개")),
    ]
    if audit.parse_errors:
        lines.append("읽지 못한 블록: " + "; ".join(audit.parse_errors[:3]))
    return "\n".join(lines)


def cert_line(audit: Audit, i: int) -> str:
    c = audit.certs[i]
    role = ROLE_KO.get(audit.role_of(i), audit.role_of(i))
    return f"#{i + 1} [{role}] {c.subj_cn or c.subject.text()}"


def chain_text(audit: Audit) -> str:
    chain = audit.chain
    if chain is None or not audit.certs:
        return "인증서가 없어 체인을 볼 수 없습니다."
    lines: list[str] = []
    for i, c in enumerate(audit.certs):
        lines.append(f"{cert_line(audit, i)} · 발급자 {c.issuer.cn or c.issuer.text()}")
    lines.append("")
    if chain.leaf is None:
        lines.append("리프(CA:false) 인증서를 찾지 못했습니다.")
    else:
        lines.append("경로: " + " → ".join(f"#{i + 1}" for i in chain.path)
                     + (f" → [저장소] {chain.anchor_subject}" if chain.anchor_kind == "store" and chain.anchor_subject
                        else f" ({chain.anchor_kind})" if chain.anchor_kind else ""))
    for link in chain.links:
        who = f"#{link.child + 1} → " + (f"#{link.issuer + 1}" if link.issuer is not None else "[저장소]")
        aki = {True: "AKI 일치", False: "AKI 다름", None: "AKI 비교 없음"}[link.aki_match]
        lines.append(f"  {who} · {link.reason} · {aki}")
    if chain.missing:
        m = chain.missing
        lines.append(f"끊김: '{m['from_subject']}' 의 발급자 '{m['issuer']}' 를 찾지 못함"
                     + (f" (AKI {m['aki'][:16]}…)" if m.get("aki") else ""))
    if chain.trusted:
        lines.append(f"신뢰: O — 루트 {chain.anchor_subject} ({chain.anchor_fp[:16]}…)" if chain.anchor_fp
                     else f"신뢰: O — 루트 {chain.anchor_subject}")
    else:
        lines.append("신뢰: X" + (f" — {chain.anchor_kind}" if chain.anchor_kind else " — 체인이 루트에 닿지 못함"))
    if chain.extra:
        lines.append("경로 밖: " + ", ".join(f"#{i + 1}" for i in chain.extra))
    if chain.duplicates:
        lines.append("중복: " + ", ".join(f"#{i + 1}" for i in chain.duplicates))
    lines.append(f"체인 길이 {len(chain.path)} · 제약 위반 {len(chain.constraints)}건")
    return "\n".join(lines)


def trust_text(audit: Audit) -> str:
    chain = audit.chain
    if audit.roots is None:
        return "신뢰 저장소 없음 — trust 인자로 루트 파일·certifi·system 을 주세요."
    lines = [f"신뢰 저장소 {audit.roots_label or 'roots'} · 루트 {len(audit.roots)}개"]
    if chain is not None:
        lines.append("판정 " + ("신뢰 O" if chain.trusted else "신뢰 X")
                     + (f" · 앵커 {chain.anchor_subject} ({chain.anchor_kind})" if chain.anchor_subject else ""))
        if chain.missing:
            lines.append(f"끊김: {chain.missing['issuer']} 발급자 없음")
        if chain.anchor_kind == "store" and chain.anchor_root_index is not None:
            anchor = audit.roots[chain.anchor_root_index]
            ok = anchor.not_before <= audit.at_time <= anchor.not_after
            lines.append(f"앵커 지문 {anchor.fp256()}")
            lines.append(f"앵커 유효기간 {anchor.not_before.date()} ~ {anchor.not_after.date()} "
                         + ("(검사 시각 안)" if ok else "(검사 시각 밖)"))
        if audit.hostname:
            constrained = []
            for i in chain.path[1:]:
                nc = audit.certs[i].name_constraints
                if nc is not None:
                    constrained.append(f"#{i + 1} permitted={nc.permitted_dns} excluded={nc.excluded_dns}")
            if chain.anchor_kind == "store" and chain.anchor_root_index is not None:
                nc = audit.roots[chain.anchor_root_index].name_constraints
                if nc is not None:
                    constrained.append(f"루트 permitted={nc.permitted_dns} excluded={nc.excluded_dns}")
            lines.append("NameConstraints: " + ("; ".join(constrained) if constrained else "없음"))
    return "\n".join(lines)


def host_text(audit: Audit) -> str:
    active = audit.active_cert()
    if active is None:
        return "리프 인증서가 없어 호스트 이름을 볼 수 없습니다."
    tag = cert_line(audit, active.index)
    san = active.san
    lines = [f"서버 인증서 {tag}", f"CN {active.subj_cn or '(없음)'}"]
    if san is None:
        lines.append("SAN 없음")
    else:
        lines.append(f"SAN dNSName {len(san.dns)} · IP {len(san.ips)} · URI {len(san.uris)} · email {len(san.emails)}")
        for name in san.dns[:12]:
            lines.append(f"  DNS {name}")
        if len(san.dns) > 12:
            lines.append(f"  ... {len(san.dns) - 12}개 더")
        for ip in san.ips[:6]:
            lines.append(f"  IP  {ip}")
    if not audit.hostname:
        lines.append("호스트 이름이 주어지지 않았습니다 (hostname 인자).")
    elif audit.match is not None:
        m = audit.match
        kind = {"exact": "정확 일치", "wildcard": "와일드카드 일치", "ip": "IP 일치",
                "cn-fallback": "CN 으로만 일치", "none": "불일치"}.get(m.kind, m.kind)
        lines.append(f"요청 {m.hostname} → {kind}" + (f" ({m.used})" if m.used else ""))
    return "\n".join(lines)


def expiry_text(audit: Audit) -> str:
    if not audit.certs:
        return "인증서가 없습니다."
    at = audit.at_time
    lines = [f"검사 시각 {_iso(at)}"]
    for i, c in enumerate(audit.certs):
        role = ROLE_KO.get(audit.role_of(i), audit.role_of(i))
        days_left = (c.not_after - at).total_seconds() / 86400.0
        lifetime = (c.not_after - c.not_before).total_seconds() / 86400.0
        state = "만료" if days_left < 0 else ("시작 전" if at < c.not_before else f"{days_left:.1f}일 남음")
        lines.append(f"  #{i + 1} [{role}] {c.subj_cn or c.subject.text()}: "
                     f"{c.not_before.date()} → {c.not_after.date()} · {state} · 유효기간 {lifetime:.1f}일")
    return "\n".join(lines)


def key_text(audit: Audit) -> str:
    if not audit.certs:
        return "인증서가 없습니다."
    lines = []
    for i, c in enumerate(audit.certs):
        s = c.spki
        if s.key_type == "RSA":
            key = f"RSA {s.bits}비트 (e={s.rsa_e})"
        elif s.key_type == "EC":
            key = f"EC {s.curve_name or s.curve_oid} · {s.bits or '?'}비트"
        else:
            key = f"{s.key_type} {s.bits or '?'}비트"
        lines.append(f"  #{i + 1} {key} · 서명 {c.sig_alg.name}")
    chain = audit.chain
    if chain is not None:
        for link in chain.links:
            lines.append(f"  서명 확인 #{link.child + 1} ← "
                         + (f"#{link.issuer + 1}" if link.issuer is not None else "[저장소]")
                         + f": {link.reason}")
    return "\n".join(lines)


def _eku_text(eku: list[str] | None) -> str:
    if eku is None:
        return "(없음)"
    return ", ".join(EKU_OIDS.get(o, o) for o in eku) or "(빈 목록)"


def _ku_text(ku: list[str] | None) -> str:
    if ku is None:
        return "(없음)"
    return ", ".join(KU_KO.get(k, k) for k in ku) or "(빈 비트열)"


def ext_text(audit: Audit) -> str:
    if not audit.certs:
        return "인증서가 없습니다."
    lines: list[str] = []
    for i, c in enumerate(audit.certs):
        role = ROLE_KO.get(audit.role_of(i), audit.role_of(i))
        bc = c.basic_constraints
        bc_txt = "(없음)" if bc is None else f"CA:{'true' if bc.ca else 'false'}" + \
            (f" · pathLen {bc.path_len}" if bc.path_len is not None else "")
        san = c.san
        lines.append(f"#{i + 1} [{role}] {c.subj_cn or c.subject.text()}")
        lines.append(f"   BasicConstraints {bc_txt}")
        lines.append(f"   KeyUsage {_ku_text(c.key_usage)}")
        lines.append(f"   EKU {_eku_text(c.eku)}")
        if san is not None:
            lines.append(f"   SAN dNSName {len(san.dns)} · IP {len(san.ips)} · URI {len(san.uris)}")
        else:
            lines.append("   SAN (없음)")
        lines.append(f"   SKI {c.ski[:16] + '…' if c.ski else '(없음)'} · "
                     f"AKI {((c.aki or {}).get('key_id') or '(없음)')[:16]}"
                     + ("…" if (c.aki or {}).get("key_id") else ""))
        aia = c.aia
        lines.append("   AIA " + (f"OCSP {len(aia.ocsp)} · caIssuers {len(aia.ca_issuers)}" if aia else "(없음)"))
        lines.append(f"   CRL {len(c.crldp or [])} · TLSFeature {c.tls_feature or '(없음)'}"
                     + f" · SCT {c.sct_count if c.sct_count is not None else '(없음)'}")
        if c.policies is not None:
            lines.append("   Policies " + ", ".join(
                f"{p}({POLICY_NAMES.get(p, 'CA')})" for p in c.policies[:6]))
        nc = c.name_constraints
        if nc is not None:
            lines.append(f"   NameConstraints permitted {nc.permitted_dns} · excluded {nc.excluded_dns}")
        critical = [f"{e.name or e.oid}{'(모름)' if not e.known else ''}" for e in c.extensions if e.critical]
        lines.append("   critical " + (", ".join(critical) if critical else "(없음)"))
        lines.append("   확장 " + ", ".join((e.name or e.oid) + ("!" if e.critical else "")
                                           for e in c.extensions))
    return "\n".join(lines)


def cert_detail(audit: Audit, index: int) -> str:
    if not (1 <= index <= len(audit.certs)):
        raise ValueError(f"그런 인증서가 없습니다: #{index} (1~{len(audit.certs)})")
    i = index - 1
    c: Cert = audit.certs[i]
    lines = [
        cert_line(audit, i),
        f"주체 {c.subject.text()}",
        f"발급자 {c.issuer.text()}",
        f"버전 v{c.version} · serial {hex(c.serial)} ({len(c.serial_bytes)}옥텟)",
        f"유효기간 {c.not_before_raw} → {c.not_after_raw} ({c.not_before.isoformat()} ~ {c.not_after.isoformat()})",
        f"지문 SHA-256 {c.fp256()}",
        f"지문 SHA-1   {':'.join(c.fingerprint_sha1.upper()[j:j + 2] for j in range(0, 40, 2))}",
        f"공개키 {c.spki.key_type} {c.spki.bits or '?'}비트"
        + (f" · {c.spki.curve_name}" if c.spki.curve_name else "")
        + f" · 서명 {c.sig_alg.name}",
        f"확장 {len(c.extensions)}개 · " + ", ".join(e.name or e.oid for e in c.extensions),
    ]
    if c.ext_errors:
        lines.append("해석 오류: " + "; ".join(c.ext_errors))
    mine = [f for f in audit.findings if f.cert_index == i]
    if mine:
        lines.append("이 인증서의 걸림: " + ", ".join(f"{f.severity}:{f.id}" for f in mine))
    return "\n".join(lines)


def fix_actions_text(audit: Audit) -> str:
    auto, manual = fix_mod.fix_actions(audit)
    lines: list[str] = ["[자동] 번들을 다시 쓰면 없어지는 것"]
    if auto:
        for rid, advice in auto:
            rule = rules_mod.BY_ID[rid]
            lines.append(f"  - [{rid}] {rule.title} → {advice}")
    else:
        lines.append("  (없음)")
    lines.append("")
    lines.append("[사람] 인증서를 다시 받거나 설정을 판단해야 하는 것")
    if manual:
        for rid, advice in manual:
            rule = rules_mod.BY_ID[rid]
            lines.append(f"  - [{rid}] {rule.title} → {advice}")
    else:
        lines.append("  (없음)")
    return "\n".join(lines)


def fix_result_text(res: fix_mod.FixResult) -> str:
    lines = [
        f"새 파일 {res.out_path} · {res.out_bytes:,}B · 인증서 {res.kept}개",
        f"점수 {res.before_score} → {res.after_score} · 판정 "
        f"{VERDICT_KO[res.before_verdict]} → {VERDICT_KO[res.after_verdict]}",
        f"해결 {len(res.resolved)}개" + (f" ({', '.join(res.resolved)})" if res.resolved else ""),
        f"남은 규칙 {len(res.remaining)}개" + (f" ({', '.join(res.remaining)})" if res.remaining else ""),
        f"새로 생김 {len(res.added)}개" + (f" ({', '.join(res.added)})" if res.added else ""),
        f"체인 지문 보존: {'O' if res.preserved else 'X'} (인증서 값은 그대로)",
    ]
    if res.dropped:
        lines.append("버린 것:")
        for d in res.dropped:
            lines.append(f"  - {d}")
    return "\n".join(lines)


def compare_text(result: dict) -> str:
    lines = [
        f"before {result['before_score']}/100 {VERDICT_KO[result['before_verdict']]} "
        f"(인증서 {result['before_count']}개) → after {result['after_score']}/100 "
        f"{VERDICT_KO[result['after_verdict']]} (인증서 {result['after_count']}개)",
        f"해결 {len(result['resolved'])}개" + (f" ({', '.join(result['resolved'])})" if result["resolved"] else ""),
        f"남음 {len(result['remaining'])}개" + (f" ({', '.join(result['remaining'])})" if result["remaining"] else ""),
        f"새로 생김 {len(result['added'])}개" + (f" ({', '.join(result['added'])})" if result["added"] else ""),
        f"리프 지문 보존: {'O' if result['leaf_fingerprint_preserved'] else 'X'}",
    ]
    return "\n".join(lines)


def to_json(audit: Audit) -> str:
    chain = audit.chain
    data = {
        "name": audit.name,
        "bytes": len(audit.raw),
        "score": audit.score,
        "verdict": audit.verdict,
        "counts": audit.counts(),
        "hostname": audit.hostname,
        "at_time": _iso(audit.at_time),
        "roots_label": audit.roots_label,
        "roots_count": len(audit.roots) if audit.roots is not None else None,
        "certs": [
            {
                "index": i + 1,
                "role": audit.role_of(i),
                "subject": c.subject.text(),
                "issuer": c.issuer.text(),
                "serial": hex(c.serial),
                "version": c.version,
                "not_before": _iso(c.not_before),
                "not_after": _iso(c.not_after),
                "days_left": round((c.not_after - audit.at_time).total_seconds() / 86400.0, 2),
                "fingerprint_sha256": c.fingerprint_sha256,
                "key_type": c.spki.key_type,
                "key_bits": c.spki.bits,
                "curve": c.spki.curve_name,
                "sig_alg": c.sig_alg.name,
                "san_dns": c.dns_names,
                "san_ip": c.san.ips if c.san else [],
            }
            for i, c in enumerate(audit.certs)
        ],
        "chain": None if chain is None else {
            "leaf": None if chain.leaf is None else chain.leaf + 1,
            "path": [x + 1 for x in chain.path],
            "trusted": chain.trusted,
            "anchor_kind": chain.anchor_kind,
            "anchor_subject": chain.anchor_subject,
            "anchor_fp": chain.anchor_fp,
            "missing": chain.missing,
            "loops": chain.loops,
            "extra": [x + 1 for x in chain.extra],
            "duplicates": [x + 1 for x in chain.duplicates],
            "links": [
                {"child": l.child + 1, "issuer": None if l.issuer is None else l.issuer + 1,
                 "source": l.source, "signature_ok": l.signature_ok, "aki_match": l.aki_match,
                 "reason": l.reason}
                for l in chain.links
            ],
        },
        "match": None if audit.match is None else {
            "hostname": audit.match.hostname, "matched": audit.match.matched, "kind": audit.match.kind,
            "used": audit.match.used,
        },
        "findings": [
            {"id": f.id, "group": f.group, "severity": f.severity, "title": f.rule.title,
             "message": f.message, "cert_index": None if f.cert_index is None else f.cert_index + 1}
            for f in audit.findings
        ],
        "parse_errors": audit.parse_errors,
        "limits": LIMITS,
    }
    return json.dumps(data, ensure_ascii=False, indent=2)


def overview_text(rules_mod_ref=None) -> str:
    c = rules_mod.summary_counts()
    return (
        "cert-guard — TLS 인증서 체인을 붙이기 전에 '브라우저가 정말 받아들이는지' 재는 MCP.\n"
        f"규칙 {len(rules_mod.RULES)}종({len(rules_mod.GROUPS)}영역: 막음 {c['block']}·주의 {c['warn']}·참고 {c['info']}) · "
        "툴 20개 · ASN.1 DER·X.509·확장·서명(RSA·ECDSA) 검증을 직접 구현(런타임 의존성 mcp 뿐).\n"
        "점수: 막음 -25 · 주의 -8 · 참고 0 · 판정: 막음이 있으면 보류, 주의만 있으면 주의.\n"
        "본 체인의 순서·중복·루트·개인키를 걷어내고 새 파일에 쓰며 원본은 건드리지 않습니다. "
        "신뢰 경로는 지정한 루트 저장소(certifi·system·파일)만으로 판정합니다.\n"
        "한계: " + LIMITS.replace("한계: ", "")
    )
