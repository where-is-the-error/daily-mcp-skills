"""정렬 — 세 개의 도메인이 같은 곳을 가리키는가.

DMARC 는 `From` 헤더 도메인을 기준으로, SPF 의 **반송 도메인**과 DKIM 의 **서명 도메인**이
같은 조직인지 본다. 셋이 다르면 SPF·DKIM 이 각각 통과해도 DMARC 는 실패한다.
"""

from __future__ import annotations

import email.utils

from .dkim import Signature
from .dmarc import alignment_ok, org_domain
from .message import ParsedMessage
from .model import Report
from .mx import is_freemail

def domains(message: ParsedMessage) -> dict[str, str]:
    out: dict[str, str] = {}
    from_header = message.one("from")
    if from_header:
        _name, address = email.utils.parseaddr(from_header)
        if "@" in address:
            out["from"] = address.rsplit("@", 1)[-1].lower()
    return_path = message.one("return-path")
    if return_path:
        _name, address = email.utils.parseaddr(return_path)
        if "@" in address:
            out["envelope"] = address.rsplit("@", 1)[-1].lower()
    sender = message.one("sender")
    if sender:
        _name, address = email.utils.parseaddr(sender)
        if "@" in address:
            out["sender"] = address.rsplit("@", 1)[-1].lower()
    return out


def audit(message: ParsedMessage, signatures: list[Signature],
          aspf: str = "r", adkim: str = "r") -> Report:
    names = domains(message)
    report = Report(subject=names.get("from", message.path), kind="alignment")
    source = names.get("from", "")
    report.facts.update({"from": source, "envelope": names.get("envelope", ""),
                         "aspf": aspf, "adkim": adkim})
    if not source:
        return report
    if is_freemail(source):
        report.add("align-freemail-from", f"From 이 무료 메일 도메인이다: {source}",
                   message.one("from"))
    envelope = names.get("envelope", "")
    spf_aligned = bool(envelope) and alignment_ok(source, envelope, aspf)
    if envelope and not spf_aligned:
        report.add("align-spf-domain",
                   f"반송 도메인 {envelope} 이 From {source} 과 정렬되지 않는다",
                   f"Return-Path: {message.one('return-path')}")
    elif envelope and envelope != source:
        report.add("align-bounce-subdomain",
                   f"반송 도메인 {envelope} 이 From 의 하위 도메인이다", envelope)
    aligned_signatures = [sig for sig in signatures if sig.domain and
                          alignment_ok(source, sig.domain, adkim)]
    report.facts["signatures"] = [sig.domain for sig in signatures]
    report.facts["aligned"] = [sig.domain for sig in aligned_signatures]
    if signatures and not aligned_signatures:
        report.add("align-dkim-domain",
                   "서명 도메인이 From 과 하나도 정렬되지 않는다: "
                   + ", ".join(sorted({sig.domain for sig in signatures})),
                   " · ".join(f"d={sig.domain} s={sig.selector}" for sig in signatures))
    if not spf_aligned and not aligned_signatures:
        report.add("align-no-path",
                   "이 메일을 인증하는 경로가 하나도 서지 않는다(SPF 정렬 없음 · DKIM 정렬 없음)",
                   f"From {source} · 반송 {envelope or '없음'} · "
                   f"서명 {', '.join(sig.domain for sig in signatures) or '없음'}")
    return report


def summary(report: Report) -> str:
    facts = report.facts
    return (f"From {facts.get('from', '?')} · 반송 {facts.get('envelope', '?')} · "
            f"정렬된 서명 {len(facts.get('aligned', []))}/{len(facts.get('signatures', []))}")
