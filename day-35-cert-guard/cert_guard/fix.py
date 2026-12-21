"""고치기 — 순서·중복·루트·개인키를 걷어낸 '보낼 체인' 을 새 파일에 쓰고 다시 잰다.

인증서 내용(SAN·유효기간·키)은 바꾸지 않는다. 바꿀 수 있는 것은 '무엇을 어떤 순서로
보내는가' 뿐이다. 리프가 자체 서명이거나 체인을 읽지 못하면 고치지 않고 거부한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import audit as audit_mod
from . import rules as rules_mod
from .pem import encode_pem
from .x509 import Cert


@dataclass
class FixResult:
    out_path: str
    before_score: int
    after_score: int
    before_verdict: str
    after_verdict: str
    kept: int
    dropped: list[str] = field(default_factory=list)
    resolved: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    remaining: list[str] = field(default_factory=list)
    preserved: bool = False
    after: audit_mod.Audit | None = None
    out_bytes: int = 0


def _label(audit: audit_mod.Audit, index: int) -> str:
    c = audit.certs[index]
    return f"#{index + 1} {c.subj_cn or c.subject.text()}"


def fixed_bundle_bytes(audit: audit_mod.Audit) -> tuple[bytes, list[str], list[int]]:
    """(새 PEM 바이트, 버린 것 설명, 남긴 번들 인덱스)."""
    if audit.chain is None or not audit.certs:
        raise ValueError("읽을 수 있는 인증서가 없습니다")
    chain = audit.chain
    if chain.leaf is None:
        raise ValueError("서버(리프) 인증서를 찾지 못해 보낼 체인을 고를 수 없습니다")
    if chain.leaf in chain.self_signed_indices:
        raise ValueError("리프가 자체 서명 인증서입니다 — 고칠 수 있는 체인이 아닙니다(재발급 필요)")
    if chain.missing is not None and chain.anchor_kind is None:
        # 발급자를 전혀 못 찾아도 번들 안에서 아는 만큼(리프+연결된 중간)은 남길 수 있다.
        pass
    kept: list[int] = []
    dropped: list[str] = []
    for idx in chain.path:
        if idx in chain.self_signed_indices:
            dropped.append(f"{_label(audit, idx)} — 루트(자체 서명)는 보내지 않습니다")
            continue
        kept.append(idx)
    for idx in chain.duplicates:
        dropped.append(f"{_label(audit, idx)} — 중복 인증서")
    for idx in chain.extra:
        dropped.append(f"{_label(audit, idx)} — 체인 경로 밖 인증서")
    for block in audit.doc.blocks:
        if block.is_private_key:
            dropped.append(f"{block.label} 블록 — 개인키는 번들에 넣지 않습니다(따로 안전하게 보관)")
        elif not block.is_certificate and block.der is not None:
            dropped.append(f"{block.label} 블록 — 인증서가 아님")
    if audit.doc.stats.trailing_text:
        dropped.append(f"블록 밖 글자 {audit.doc.stats.trailing_bytes:,}B")
    if audit.doc.stats.leading_text:
        dropped.append("첫 블록 앞 글자")
    if not kept:
        raise ValueError("남길 인증서가 없습니다")
    text = "".join(encode_pem(audit.certs[i].der) for i in kept)
    return text.encode("utf-8"), dropped, kept


def _ids(audit: audit_mod.Audit) -> list[str]:
    seen: list[str] = []
    for code in audit.codes():
        if code not in seen:
            seen.append(code)
    return seen


def write_fixed_bundle(audit: audit_mod.Audit, out_path: str | Path, *,
                       hostname: str | None = None, at_time=None,
                       roots: list[Cert] | None = None,
                       roots_label: str | None = None) -> FixResult:
    out = Path(out_path)
    if audit.source_path and out.exists() and out.resolve() == Path(audit.source_path):
        raise ValueError("원본 파일에 덮어쓰지 않습니다 — 새 경로를 주세요")
    if out.is_dir():
        raise ValueError(f"{out} 는 폴더입니다")
    if out.exists():
        raise FileExistsError(f"이미 있는 파일입니다: {out}")
    data, dropped, kept = fixed_bundle_bytes(audit)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    after = audit_mod.audit_file(out, hostname=hostname, at_time=at_time, roots=roots,
                                 roots_label=roots_label)
    before_ids = _ids(audit)
    after_ids = _ids(after)
    resolved = [i for i in before_ids if i not in after_ids]
    added = [i for i in after_ids if i not in before_ids]
    remaining = after_ids
    before_fps = {c.fingerprint_sha256 for c in audit.certs}
    kept_fps = {audit.certs[i].fingerprint_sha256 for i in kept}
    preserved = all(fp in before_fps for fp in kept_fps) and len(kept_fps) == len(kept)
    return FixResult(
        out_path=str(out), before_score=audit.score, after_score=after.score,
        before_verdict=audit.verdict, after_verdict=after.verdict, kept=len(kept),
        dropped=dropped, resolved=resolved, added=added, remaining=remaining,
        preserved=preserved, after=after, out_bytes=len(data),
    )


def compare_audits(before: audit_mod.Audit, after: audit_mod.Audit) -> dict:
    b_ids, a_ids = _ids(before), _ids(after)
    return {
        "before_score": before.score, "after_score": after.score,
        "before_verdict": before.verdict, "after_verdict": after.verdict,
        "resolved": [i for i in b_ids if i not in a_ids],
        "remaining": a_ids,
        "added": [i for i in a_ids if i not in b_ids],
        "before_count": len(before.certs), "after_count": len(after.certs),
        "leaf_fingerprint_preserved": bool(
            before.chain and after.chain and before.chain.leaf is not None and after.chain.leaf is not None
            and before.certs[before.chain.leaf].fingerprint_sha256
            == after.certs[after.chain.leaf].fingerprint_sha256),
    }


def fix_actions(audit: audit_mod.Audit) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """(자동으로 고칠 수 있는 것, 사람이 판단할 것) — (규칙 id, 할 일) 목록."""
    auto_ids = {
        "pem-crlf", "pem-no-trailing-newline", "pem-bom", "pem-trailing-garbage", "pem-leading-text",
        "private-key-in-bundle", "pem-unexpected-label", "pem-duplicate-cert", "pem-too-many-certs",
        "chain-leaf-not-first", "chain-root-in-bundle", "chain-extra-cert", "chain-multiple-leaves",
    }
    auto: list[tuple[str, str]] = []
    manual: list[tuple[str, str]] = []
    for f in audit.findings:
        entry = (f.id, f.rule.advice)
        if f.id in auto_ids:
            if f.id not in [x[0] for x in auto]:
                auto.append(entry)
        else:
            if f.id not in [x[0] for x in manual]:
                manual.append(entry)
    return auto, manual
