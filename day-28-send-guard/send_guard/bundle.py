"""묶음 하나 — 도메인·메일·주소를 한 번에 검사한다.

`domain.json` 이 도메인의 레코드(또는 저장된 실측)를, `emails/` 가 보낼 메일을 갖는다.
검사는 **읽기만** 한다. 메일을 보내지 않고, DNS 존을 고치지 않는다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import address as A, alignment as AL, dkim as D, dmarc as DM, lookalike as L, message as M
from . import mx as X, rules, spf as S
from .dns import FixtureResolver, Resolver, load_records, normalize
from .model import Finding, Report, sort_findings


class BundleError(ValueError):
    pass


@dataclass
class Bundle:
    root: Path
    domain: str
    selectors: list[str] = field(default_factory=list)
    messages: list[Path] = field(default_factory=list)
    recipients: list[str] = field(default_factory=list)
    records: dict[str, dict[str, Any]] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)
    lookalike: dict[str, Any] = field(default_factory=dict)

    def resolver(self, kind: str = "fixture", *, sender_ip: str = "") -> Resolver:
        if kind == "live":
            from .dns import LiveResolver

            return LiveResolver()
        return FixtureResolver(self.records, self.meta)

    def to_dict(self) -> dict[str, Any]:
        return {
            "domain": self.domain,
            "selectors": self.selectors,
            "messages": [str(path.relative_to(self.root)) for path in self.messages],
            "recipients": self.recipients,
            "records": len(self.records),
            "lookalike": self.lookalike,
            "fetched_at": self.meta.get("fetched_at"),
        }


def load(path: str | Path) -> Bundle:
    root = Path(path)
    if root.is_dir():
        candidate = root / "domain.json"
        if not candidate.exists():
            raise BundleError(f"{root} 에 domain.json 이 없습니다")
        root, path = root, candidate
    else:
        root = root.parent
    with Path(path).open(encoding="utf-8") as handle:
        payload = json.load(handle)
    domain = payload.get("domain", "")
    if not domain:
        raise BundleError("domain.json 에 `domain` 이 없습니다")
    records = payload.get("records", {})
    messages = []
    for item in payload.get("messages", []):
        target = (root / item).resolve()
        if not target.exists():
            raise BundleError(f"메일 파일이 없습니다: {item}")
        messages.append(target)
    nested = payload.get("lookalike") or {}
    return Bundle(
        root=root,
        domain=normalize(domain),
        selectors=list(payload.get("dkim_selectors", [])),
        messages=messages,
        recipients=list(payload.get("recipients", [])),
        records=records,
        meta={key: value for key, value in payload.items()
              if key not in {"domain", "records", "messages", "recipients", "dkim_selectors",
                             "lookalike"}},
        lookalike=nested,
    )


@dataclass
class Audit:
    bundle: Bundle
    parts: dict[str, Report] = field(default_factory=dict)
    messages: dict[str, M.ParsedMessage] = field(default_factory=dict)
    resolver: Resolver | None = None

    # -- 걸린 것 모으기 -----------------------------------------------------
    def findings(self) -> list[Finding]:
        out: list[Finding] = []
        for report in self.parts.values():
            out.extend(report.findings)
        return sort_findings(out)

    @property
    def score(self) -> int:
        return rules.score(self.findings())

    @property
    def verdict(self) -> str:
        return rules.verdict(self.findings())

    def counts(self) -> dict[str, int]:
        return rules.counts(self.findings())

    def area(self, name: str) -> list[Finding]:
        return [finding for finding in self.findings() if finding.area == name]

    def to_dict(self) -> dict[str, Any]:
        return {
            "bundle": self.bundle.to_dict(),
            "score": self.score,
            "verdict": self.verdict,
            "counts": self.counts(),
            "findings": [rules.decorate(finding.to_dict()) for finding in self.findings()],
            "parts": {name: report.to_dict() for name, report in self.parts.items()},
            "resolver": self.resolver.summary() if self.resolver else {},
            "limits": LIMITS,
        }


LIMITS = [
    "DKIM 서명을 검증하지 않는다 — 공개키의 상태만 본다(본문 정규화는 받는 쪽 일).",
    "받는 쪽 평판·콘텐츠 필터 점수는 모른다.",
    "SMTP 로 메일함 존재를 확인하지 않는다(주소 문법·도메인 목록만).",
    "조직 도메인은 접미사 목록 근사로 계산한다 — Public Suffix List 전체가 아니다.",
    "ptr 메커니즘은 세기만 하고 역방향 조회를 하지 않는다.",
    "이 도구는 아무것도 보내지 않고 아무 레코드도 바꾸지 않는다.",
]


def audit(bundle: Bundle, resolver: Resolver | None = None, sender_ip: str = "",
          lookalike: bool | None = None) -> Audit:
    resolver = resolver or bundle.resolver()
    result = Audit(bundle=bundle, resolver=resolver)
    domain = bundle.domain

    result.parts["spf"] = S.audit(domain, resolver, sender_ip=sender_ip)
    result.parts["dmarc"] = DM.audit(domain, resolver)
    result.parts["mx"] = X.audit(domain, resolver)

    # 메일을 먼저 읽어 서명을 모은다 — DKIM 검사가 셀렉터를 그쪽에서 얻는다.
    parsed: dict[str, M.ParsedMessage] = {}
    for path in bundle.messages:
        parsed[path.name] = M.load(path)
    result.messages = parsed
    signatures = [D.parse_signature(raw) for message in parsed.values()
                  for raw in message.signatures()]
    from_domains = sorted({M.audit(message).facts.get("from_domain", "")
                           for message in parsed.values()} - {""})
    primary_from = domain if domain in from_domains or not from_domains else from_domains[0]
    result.parts["dkim"] = D.audit(domain, resolver, bundle.selectors, signatures,
                                   from_domain=primary_from)

    # 다른 From 도메인은 그 도메인의 SPF·DMARC 만 따로 본다(정렬 판단에 필요).
    extra: dict[str, dict[str, Report]] = {}
    for other in from_domains:
        if other == domain:
            continue
        extra[other] = {"spf": S.audit(other, resolver), "dmarc": DM.audit(other, resolver)}
        result.parts[f"from:{other}:spf"] = extra[other]["spf"]
        result.parts[f"from:{other}:dmarc"] = extra[other]["dmarc"]

    tags = result.parts["dmarc"].facts.get("tags", {})
    aspf = tags.get("aspf", "r") if tags.get("aspf") in ("r", "s") else "r"
    adkim = tags.get("adkim", "r") if tags.get("adkim") in ("r", "s") else "r"
    bulk_flag = bundle.meta.get("bulk")
    for name, message in parsed.items():
        report = M.audit(message, bulk=bulk_flag if isinstance(bulk_flag, bool) else None)
        result.parts[f"message:{name}"] = report
        sigs = [D.parse_signature(raw) for raw in message.signatures()]
        align = AL.audit(message, sigs, aspf=aspf, adkim=adkim)
        align.subject = name
        result.parts[f"alignment:{name}"] = align

    for index, value in enumerate(bundle.recipients):
        result.parts[f"address:{value or index}"] = A.audit(value, resolver)

    want_lookalike = bundle.lookalike.get("enabled", False) if lookalike is None else lookalike
    if want_lookalike:
        result.parts["lookalike"] = L.audit(
            domain, resolver,
            fuzzers=bundle.lookalike.get("fuzzers"),
            max_probe=int(bundle.lookalike.get("max_probe", 40)),
        )
    return result


def compare(before: Audit, after: Audit) -> dict[str, Any]:
    def key(finding: Finding) -> tuple[str, str]:
        return finding.rule, finding.subject

    old = {key(finding): finding for finding in before.findings()}
    new = {key(finding): finding for finding in after.findings()}
    resolved = [old[item] for item in old if item not in new]
    introduced = [new[item] for item in new if item not in old]
    kept = [new[item] for item in new if item in old]
    return {
        "before": {"score": before.score, "verdict": before.verdict,
                   "counts": before.counts()},
        "after": {"score": after.score, "verdict": after.verdict, "counts": after.counts()},
        "resolved": [rules.decorate(finding.to_dict()) for finding in sort_findings(resolved)],
        "introduced": [rules.decorate(finding.to_dict()) for finding in sort_findings(introduced)],
        "kept": [rules.decorate(finding.to_dict()) for finding in sort_findings(kept)],
    }
