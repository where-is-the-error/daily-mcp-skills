"""DMARC — 인증이 실패했을 때 받는 쪽이 무엇을 하는가.

레코드가 있는지가 아니라, **실패한 메일이 거부되는지**를 본다.
`p=none` 은 레코드가 있어도 아무것도 막지 않고, `pct=20` 은 80% 를 그냥 보낸다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .dns import Resolver, normalize
from .model import Report

POLICIES = {"none", "quarantine", "reject"}
ALIGNMENTS = {"r", "s"}

# 자주 쓰는 두 단계 접미사. 전체 Public Suffix List 가 아니라 근사다(README 한계).
MULTI_SUFFIXES = {
    "co.kr", "or.kr", "ne.kr", "go.kr", "ac.kr", "re.kr", "pe.kr", "kr", "co.jp", "ne.jp",
    "or.jp", "ac.jp", "go.jp", "co.uk", "org.uk", "ac.uk", "gov.uk", "com.au", "net.au",
    "org.au", "co.nz", "com.cn", "net.cn", "org.cn", "com.tw", "com.br", "com.mx", "co.in",
    "co.za", "com.sg", "com.hk", "com.tr", "co.id", "co.th", "com.vn", "com.my",
}


def org_domain(domain: str) -> str:
    labels = normalize(domain).split(".")
    if len(labels) <= 2:
        return ".".join(labels)
    last_two = ".".join(labels[-2:])
    if last_two in MULTI_SUFFIXES:
        return ".".join(labels[-3:])
    return last_two


@dataclass
class Dmarc:
    raw: str
    tags: dict[str, str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return not self.errors

    @property
    def policy(self) -> str:
        return self.tags.get("p", "")

    @property
    def subdomain_policy(self) -> str:
        return self.tags.get("sp") or self.policy

    @property
    def pct(self) -> int:
        try:
            return int(self.tags.get("pct", "100"))
        except ValueError:
            return -1

    @property
    def rua(self) -> list[str]:
        return [part.strip() for part in self.tags.get("rua", "").split(",") if part.strip()]

    def alignment(self, which: str) -> str:
        value = self.tags.get(which, "r")
        return value if value in ALIGNMENTS else "r"


def parse(record: str) -> Dmarc:
    raw = " ".join(record.split())
    dmarc = Dmarc(raw=raw)
    parts = [part.strip() for part in raw.split(";") if part.strip()]
    if not parts or not parts[0].lower().startswith("v="):
        dmarc.errors.append("첫 태그가 `v=DMARC1` 이 아니다")
        return dmarc
    for part in parts:
        if "=" not in part:
            dmarc.errors.append(f"태그에 `=` 가 없다: `{part}`")
            continue
        name, value = part.split("=", 1)
        name, value = name.strip().lower(), value.strip()
        if name in dmarc.tags:
            dmarc.errors.append(f"같은 태그가 두 번: `{name}`")
            continue
        dmarc.tags[name] = value
    if dmarc.tags.get("v", "").upper() != "DMARC1":
        dmarc.errors.append(f"`v={dmarc.tags.get('v', '')}` — v=DMARC1 이어야 한다")
    policy = dmarc.tags.get("p")
    if policy is None:
        dmarc.errors.append("`p` 태그가 없다 — 정책이 없는 레코드는 무효")
    elif policy.lower() not in POLICIES:
        dmarc.errors.append(f"`p={policy}` — none·quarantine·reject 중 하나여야 한다")
    sp = dmarc.tags.get("sp")
    if sp is not None and sp.lower() not in POLICIES:
        dmarc.errors.append(f"`sp={sp}` — 알 수 없는 값")
    if "pct" in dmarc.tags:
        try:
            value = int(dmarc.tags["pct"])
            if not 0 <= value <= 100:
                dmarc.errors.append(f"`pct={dmarc.tags['pct']}` — 0~100")
        except ValueError:
            dmarc.errors.append(f"`pct={dmarc.tags['pct']}` — 숫자가 아니다")
    for which in ("adkim", "aspf"):
        if which in dmarc.tags and dmarc.tags[which].lower() not in ALIGNMENTS:
            dmarc.errors.append(f"`{which}={dmarc.tags[which]}` — r 또는 s")
    for name in dmarc.tags:
        if name not in {"v", "p", "sp", "pct", "rua", "ruf", "adkim", "aspf", "fo", "rf", "ri",
                        "np", "t", "psd"}:
            dmarc.warnings.append(f"모르는 태그 `{name}` — 무시된다")
    return dmarc


def records(domain: str, resolver: Resolver) -> list[str]:
    return resolver.txt(f"_dmarc.{normalize(domain)}")


@dataclass
class Inherited:
    source: str
    raw: str
    dmarc: Dmarc
    is_subdomain: bool


def find(domain: str, resolver: Resolver) -> tuple[Inherited | None, list[str], list[str]]:
    """자기 이름 → 조직 도메인 순서로 찾는다. (찾은 것, 자기 이름 레코드들, 탐색 경로)"""
    domain = normalize(domain)
    trail: list[str] = []
    own = records(domain, resolver)
    trail.append(f"_dmarc.{domain}")
    if own:
        parsed = parse(own[0])
        return Inherited(domain, own[0], parsed, False), own, trail
    org = org_domain(domain)
    if org != domain:
        inherited = records(org, resolver)
        trail.append(f"_dmarc.{org}")
        if inherited:
            parsed = parse(inherited[0])
            return Inherited(org, inherited[0], parsed, True), [], trail
    return None, [], trail


def alignment_ok(from_domain: str, auth_domain: str, mode: str) -> bool:
    """DMARC 정렬 — relaxed 는 조직 도메인이 같으면, strict 는 이름이 같아야 한다."""
    source, auth = normalize(from_domain), normalize(auth_domain)
    if not source or not auth:
        return False
    if mode == "s":
        return source == auth
    return org_domain(source) == org_domain(auth)


def external_authorized(report_domain: str, for_domain: str, resolver: Resolver) -> bool:
    """`rua` 가 다른 도메인이면 그 도메인이 `_report._dmarc` 로 허락해야 한다."""
    name = f"{normalize(for_domain)}._report._dmarc.{normalize(report_domain)}"
    return any(value.lower().startswith("v=dmarc1") for value in resolver.txt(name))


def rua_address(uri: str) -> str:
    if uri.lower().startswith("mailto:"):
        return uri[7:].split("!", 1)[0].strip()
    return ""


def audit(domain: str, resolver: Resolver) -> Report:
    domain = normalize(domain)
    report = Report(subject=domain, kind="dmarc")
    own = records(domain, resolver)
    report.facts["records"] = own
    if len(own) > 1:
        report.add("dmarc-multiple", f"_dmarc TXT 가 {len(own)}개다 — 수신자는 정책 없음으로 읽는다",
                   " / ".join(own))
    found, _own, trail = find(domain, resolver)
    report.facts["trail"] = trail
    if found is None:
        report.add("dmarc-missing", f"_dmarc.{domain} TXT 도 조직 도메인에도 DMARC 가 없다",
                   "확인: " + " → ".join(trail))
        return report
    dmarc = found.dmarc
    report.facts.update({"record": found.raw, "source": found.source,
                         "inherited": found.is_subdomain, "tags": dict(dmarc.tags),
                         "p": dmarc.tags.get("p", ""), "sp": dmarc.subdomain_policy,
                         "pct": dmarc.pct, "rua": dmarc.rua})
    if found.is_subdomain:
        report.add("dmarc-org-fallback",
                   f"자기 이름 레코드가 없어 {found.source} 의 정책을 물려받는다",
                   f"_dmarc.{domain} 없음 → {found.raw}")
    for error in dmarc.errors:
        report.add("dmarc-syntax", error, found.raw)
    if not dmarc.valid:
        return report
    if dmarc.warnings:
        report.facts["tag_warnings"] = list(dmarc.warnings)
    policy = dmarc.policy.lower()
    if policy == "none":
        report.add("dmarc-p-none", "`p=none` — 실패해도 그대로 전달된다", found.raw)
    elif policy == "quarantine":
        report.add("dmarc-p-quarantine", "`p=quarantine` — 거부가 아니라 스팸함이다", found.raw)
    pct = dmarc.pct
    if pct == 0:
        report.add("dmarc-pct", "`pct=0` — 정책이 한 통도 적용되지 않는다", found.raw)
    elif 0 < pct < 100:
        report.add("dmarc-pct", f"`pct={pct}` — {100 - pct}% 는 정책이 적용되지 않는다", found.raw)
    if "pct" in dmarc.tags:
        report.add("dmarc-pct-rfc9989", "RFC 9989 는 pct 태그를 없앴다 — 최신 수신자는 무시한다",
                   found.raw)
    sp = dmarc.tags.get("sp")
    if sp is not None and sp.lower() == "none" and policy != "none":
        report.add("dmarc-sp-none", "`sp=none` — 하위 도메인은 아무것도 막지 않는다", found.raw)
    if not dmarc.rua:
        report.add("dmarc-rua-missing", "`rua` 가 없다 — 어느 서버가 실패했는지 보이지 않는다",
                   found.raw)
    for uri in dmarc.rua:
        address = rua_address(uri)
        if not address or "@" not in address:
            report.add("dmarc-rua-invalid", f"`rua={uri}` — mailto 주소가 아니다", found.raw)
            continue
        report_domain = address.rsplit("@", 1)[1]
        if org_domain(report_domain) != org_domain(found.source):
            if not external_authorized(report_domain, found.source, resolver):
                report.add("dmarc-rua-external",
                           f"`rua` 가 {report_domain} 인데 `_report._dmarc` 허락이 없다 — 보고가 버려진다",
                           f"{found.source}._report._dmarc.{report_domain} TXT 없음")
            else:
                report.facts.setdefault("rua_external", []).append(report_domain)
    if dmarc.tags.get("ruf"):
        report.add("dmarc-ruf", "`ruf`(실패 원문 보고)를 켜 두었다 — 개인정보가 섞인다",
                   dmarc.tags["ruf"])
    if dmarc.alignment("adkim") == "r" and dmarc.alignment("aspf") == "r":
        report.add("dmarc-relaxed-alignment", "정렬이 relaxed(기본)다 — 같은 조직의 하위 도메인도 인정",
                   f"adkim={dmarc.alignment('adkim')} aspf={dmarc.alignment('aspf')}")
    return report


def effective(dmarc: Dmarc, *, from_domain: str, record_domain: str) -> str:
    """이 From 도메인에 실제로 적용되는 정책."""
    if normalize(from_domain) == normalize(record_domain):
        return dmarc.policy.lower()
    if org_domain(from_domain) == org_domain(record_domain):
        return dmarc.subdomain_policy.lower()
    return ""


def summary(report: Report) -> str:
    facts = report.facts
    if "record" not in facts:
        return "DMARC 없음"
    tags = facts.get("tags", {})
    return (f"p={tags.get('p', '?')} · sp={facts.get('sp', '?')} · pct={facts.get('pct', 100)} · "
            f"rua {len(facts.get('rua', []))}개")
