"""SPF — 보내는 서버를 이 도메인으로 인정하는가.

문법(RFC 7208 §4.6)과 조회 예산(10 조회 · 2 void)을 **세어서** 본다.
"레코드가 있다"와 "그 레코드가 이 IP 를 통과시킨다"는 다른 이야기라, 둘을 따로 낸다.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from typing import Any

from .dns import Mx, Resolver, normalize
from .model import Report

QUALIFIERS = {"+": "pass", "-": "fail", "~": "softfail", "?": "neutral"}
COUNTED = {"include", "a", "mx", "ptr", "exists"}
KNOWN_MODIFIERS = {"redirect", "exp"}
TERM_LIMIT = 10
VOID_LIMIT = 2
MAX_OCTETS = 450
MODIFIER_NAME = re.compile(r"^[a-z][a-z0-9_.-]*$")


class SpfError(ValueError):
    """받는 쪽이 PermError 로 읽을 레코드."""


@dataclass
class Term:
    qualifier: str
    mechanism: str
    value: str = ""
    cidr: int | None = None
    cidr6: int | None = None
    raw: str = ""

    @property
    def action(self) -> str:
        return QUALIFIERS[self.qualifier]

    def __str__(self) -> str:
        return self.raw


@dataclass
class Parsed:
    raw: str
    terms: list[Term] = field(default_factory=list)
    modifiers: dict[str, str] = field(default_factory=dict)
    unknown_modifiers: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def all_term(self) -> Term | None:
        return next((term for term in self.terms if term.mechanism == "all"), None)

    @property
    def ptr_terms(self) -> list[Term]:
        return [term for term in self.terms if term.mechanism == "ptr"]

    @property
    def ip_terms(self) -> list[Term]:
        return [term for term in self.terms if term.mechanism in ("ip4", "ip6")]

    def __len__(self) -> int:
        return len(self.terms)


def parse(record: str) -> Parsed:
    """레코드 한 줄을 항으로 나눈다. 읽을 수 없으면 SpfError."""
    parsed = Parsed(raw=" ".join(record.split()))
    tokens = parsed.raw.split()
    if not tokens:
        raise SpfError("레코드가 비어 있다")
    if tokens[0].lower() != "v=spf1":
        raise SpfError(f"`{tokens[0]}` 로 시작한다 — v=spf1 이어야 한다")
    seen: set[str] = set()
    for token in tokens[1:]:
        if token in seen:
            parsed.errors.append(f"중복 항 `{token}`")
            continue
        seen.add(token)
        try:
            term = _term(token)
        except SpfError as exc:
            parsed.errors.append(str(exc))
            continue
        if isinstance(term, tuple):  # 수정자
            name, value = term
            if name in KNOWN_MODIFIERS:
                parsed.modifiers[name] = value
            else:
                parsed.unknown_modifiers.append(token)
            continue
        parsed.terms.append(term)
    if "redirect" in parsed.modifiers and parsed.all_term is not None:
        parsed.errors.append("`redirect=` 와 `all` 이 함께 있다 — `all` 뒤의 redirect 는 무시된다")
    return parsed


def _term(token: str) -> Term | tuple[str, str]:
    if "=" in token and not token.split(":", 1)[0].endswith("/"):
        name, value = token.split("=", 1)
        if not MODIFIER_NAME.match(name):
            raise SpfError(f"수정자 이름이 이상하다: `{token}`")
        return name, value
    qualifier = "+"
    text = token
    if text[0] in QUALIFIERS:
        qualifier, text = text[0], text[1:]
    head, colon, rest = text.partition(":")
    mechanism = head.split("/", 1)[0].lower()
    head_cidr = head.split("/", 1)[1] if "/" in head else ""

    def cidr_of(spec: str) -> tuple[int | None, int | None]:
        if not spec:
            return None, None
        if "//" in spec:
            first, _, second = spec.partition("//")
        else:
            first, _, second = spec.partition("/")
        try:
            return int(first), (int(second) if second else None)
        except ValueError as exc:
            raise SpfError(f"CIDR 이 숫자가 아니다: `{token}`") from exc

    if mechanism == "all":
        if colon or head_cidr:
            raise SpfError(f"`all` 에 값이 붙었다: `{token}`")
        return Term(qualifier, "all", "", raw=token)
    if mechanism in ("ip4", "ip6"):
        if head_cidr or not rest:
            raise SpfError(f"`{mechanism}` 는 `{mechanism}:주소/길이` 형식이다: `{token}`")
        address, slash, length = rest.partition("/")
        try:
            parsed_ip = ipaddress.ip_address(address)
        except ValueError as exc:
            raise SpfError(f"IP 가 아니다: `{token}`") from exc
        top = 32 if mechanism == "ip4" else 128
        if (mechanism == "ip4") != (parsed_ip.version == 4):
            raise SpfError(f"`{mechanism}` 에 다른 버전 주소: `{token}`")
        bits = top
        if slash:
            try:
                bits = int(length)
            except ValueError as exc:
                raise SpfError(f"CIDR 이 숫자가 아니다: `{token}`") from exc
            if not 0 <= bits <= top:
                raise SpfError(f"CIDR /{bits} 이 범위 밖이다(0~{top}): `{token}`")
        return Term(qualifier, mechanism, str(parsed_ip), bits, raw=token)
    if mechanism in ("include", "exists"):
        if head_cidr:
            raise SpfError(f"`{mechanism}` 에 CIDR 이 붙었다: `{token}`")
        if not rest:
            raise SpfError(f"`{mechanism}:` 뒤에 도메인이 없다: `{token}`")
        return Term(qualifier, mechanism, normalize(rest), raw=token)
    if mechanism in ("a", "mx", "ptr"):
        domain = rest
        spec = ""
        if rest:
            domain, slash, spec = rest.partition("/")
            spec = slash + spec if slash else ""
        elif head_cidr:
            spec = head_cidr
            if not spec:
                raise SpfError(f"`{mechanism}/` 뒤에 길이가 없다: `{token}`")
        first, second = cidr_of(spec.lstrip("/"))
        if first is not None and not 0 <= first <= 32:
            raise SpfError(f"CIDR /{first} 이 범위 밖이다: `{token}`")
        if second is not None and not 0 <= second <= 128:
            raise SpfError(f"IPv6 CIDR /{second} 이 범위 밖이다: `{token}`")
        return Term(qualifier, mechanism, normalize(domain) if domain else "", first, second,
                    raw=token)
    raise SpfError(f"모르는 메커니즘 `{mechanism}`: `{token}`")


@dataclass
class Node:
    """include 사슬 한 칸 — 어디서 몇 번을 썼는지."""

    domain: str
    lookups: int = 0
    voids: int = 0
    depth: int = 0
    children: list["Node"] = field(default_factory=list)
    missing: bool = False
    error: str = ""
    kind: str = "include"

    def line(self) -> str:
        mark = "SPF 없음" if self.missing else (self.error or f"{self.lookups}회")
        return f"{'  ' * self.depth}{self.kind}:{self.domain} ({mark})"


@dataclass
class Budget:
    lookups: int = 0
    voids: int = 0
    nodes: list[Node] = field(default_factory=list)
    trace: list[str] = field(default_factory=list)
    loops: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    @property
    def over(self) -> bool:
        return self.lookups > TERM_LIMIT

    @property
    def void_over(self) -> bool:
        return self.voids > VOID_LIMIT

    def node_lines(self) -> list[str]:
        out: list[str] = []

        def walk(items: list[Node]) -> None:
            for node in items:
                out.append(node.line())
                walk(node.children)

        walk(self.nodes)
        return out


def walk(parsed: Parsed, domain: str, resolver: Resolver,
         *, stack: tuple[str, ...] = (), depth: int = 0) -> Budget:
    """레코드 전체의 조회 예산(RFC 7208 §4.6.4)을 include 를 따라 내려가며 센다."""
    budget = Budget()
    origin = normalize(domain)
    _walk(parsed, origin, resolver, budget, (origin,), depth)
    return budget


def _walk(parsed: Parsed, domain: str, resolver: Resolver, budget: Budget,
          stack: tuple[str, ...], depth: int) -> None:
    for term in parsed.terms:
        if term.mechanism not in COUNTED:
            continue
        budget.lookups += 1
        target = term.value or domain
        if term.mechanism == "include":
            node = Node(domain=target, depth=depth)
            budget.nodes.append(node)
            if target in stack:
                budget.loops.append(" → ".join(stack + (target,)))
                node.error = "고리"
                continue
            sub_raw = resolver.spf_records(target)
            if not sub_raw:
                budget.missing.append(target)
                node.missing = True
                continue
            if len(sub_raw) > 1:
                node.error = "SPF 레코드 2개"
                continue
            try:
                sub = parse(sub_raw[0])
            except SpfError as exc:
                node.error = str(exc)
                continue
            before, voids_before = budget.lookups, budget.voids
            _walk(sub, target, resolver, budget, stack + (target,), depth + 1)
            node.lookups = budget.lookups - before
            node.voids = budget.voids - voids_before
        elif term.mechanism == "a":
            if not resolver.addresses(target):
                budget.voids += 1
                budget.trace.append(f"a:{target} 빈 응답")
        elif term.mechanism == "mx":
            hosts = resolver.mx(target)
            if not hosts:
                budget.voids += 1
                budget.trace.append(f"mx:{target} 빈 응답")
            for host in hosts:
                if not resolver.addresses(host.host):
                    budget.voids += 1
                    budget.trace.append(f"mx:{host.host} 주소 없음")
        elif term.mechanism == "exists":
            if "%" in target:
                continue
            if not resolver.a(target):
                budget.voids += 1
                budget.trace.append(f"exists:{target} 빈 응답")
        elif term.mechanism == "ptr":
            budget.trace.append("ptr — 역방향 조회는 읽지 않는다")
    if "redirect" in parsed.modifiers and parsed.all_term is None:
        target = parsed.modifiers["redirect"]
        budget.lookups += 1
        node = Node(domain=target, depth=depth, kind="redirect")
        budget.nodes.append(node)
        if target in stack:
            budget.loops.append(" → ".join(stack + (target,)))
            node.error = "고리"
            return
        sub_raw = resolver.spf_records(target)
        if not sub_raw:
            budget.missing.append(target)
            node.missing = True
            return
        if len(sub_raw) > 1:
            node.error = "SPF 레코드 2개"
            return
        try:
            sub = parse(sub_raw[0])
        except SpfError as exc:
            node.error = str(exc)
            return
        before, voids_before = budget.lookups, budget.voids
        _walk(sub, target, resolver, budget, stack + (target,), depth + 1)
        node.lookups = budget.lookups - before
        node.voids = budget.voids - voids_before


@dataclass
class EvalResult:
    result: str
    term: str = ""
    path: list[str] = field(default_factory=list)
    reason: str = ""


def evaluate(parsed: Parsed, ip: str, *, sender: str, helo: str, resolver: Resolver,
             domain: str, stack: tuple[str, ...] = ()) -> EvalResult:
    """이 IP 로 보낸 메일을 이 레코드가 어떻게 판정하는가(RFC 7208 §4)."""
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return EvalResult("permerror", reason=f"IP 를 읽을 수 없다: {ip}")
    for term in parsed.terms:
        matched, note = _match(term, address, resolver=resolver, domain=domain)
        if not matched:
            continue
        if term.mechanism == "include":
            sub = parse(resolver.spf_records(term.value)[0])
            inner = evaluate(sub, ip, sender=sender, helo=helo, resolver=resolver,
                             domain=term.value, stack=stack + (term.value,))
            if inner.result == "pass":
                return EvalResult("pass", term.raw, [term.value] + inner.path,
                                  "include 안에서 통과")
            if inner.result == "permerror":
                return EvalResult("permerror", term.raw, [term.value], inner.reason)
            continue
        if term.mechanism == "all":
            if term.action == "neutral":
                return EvalResult("neutral", term.raw, [], "`?all` — 판정하지 않는다")
            return EvalResult(term.action, term.raw, [], note or term.action)
        return EvalResult(term.action, term.raw, [], note or term.action)
    if "redirect" in parsed.modifiers:
        target = parsed.modifiers["redirect"]
        sub_raw = resolver.spf_records(target)
        if not sub_raw:
            return EvalResult("permerror", f"redirect={target}", [], "redirect 대상에 SPF 없음")
        if len(sub_raw) > 1:
            return EvalResult("permerror", f"redirect={target}", [], "redirect 대상 SPF 2개")
        inner = evaluate(parse(sub_raw[0]), ip, sender=sender, helo=helo, resolver=resolver,
                         domain=target, stack=stack + (target,))
        return EvalResult(inner.result, f"redirect={target}", [target] + inner.path, inner.reason)
    return EvalResult("none", reason="어느 항도 맞지 않고 all 도 없다")


def _match(term: Term, address: ipaddress._BaseAddress, *, resolver: Resolver,
           domain: str) -> tuple[bool, str]:
    name = term.mechanism
    target = term.value or domain
    if name == "all":
        return True, ""
    if name == "ip4":
        hit = address.version == 4 and _in_network(term.value, address, term.cidr or 32)
        return hit, f"ip4 {term.value}/{term.cidr or 32}"
    if name == "ip6":
        hit = address.version == 6 and _in_network(term.value, address, term.cidr or 128)
        return hit, f"ip6 {term.value}/{term.cidr or 128}"
    if name == "include":
        return bool(resolver.spf_records(target)), ""
    if name == "a":
        length = (term.cidr or 32) if address.version == 4 else (term.cidr6 or 128)
        hit = any(_in_network(value, address, length) for value in resolver.addresses(target))
        return hit, f"a:{target}"
    if name == "mx":
        length = (term.cidr or 32) if address.version == 4 else (term.cidr6 or 128)
        hosts: list[Mx] = resolver.mx(target)
        addresses = [value for host in hosts for value in resolver.addresses(host.host)]
        hit = any(_in_network(value, address, length) for value in addresses)
        return hit, f"mx:{target}"
    if name == "ptr":
        return False, "ptr — 역방향 조회는 읽지 않는다"
    if name == "exists":
        if "%" in target:
            return False, "매크로는 펴지 않는다"
        return bool(resolver.a(target)), f"exists:{target}"
    return False, ""


def _in_network(value: str, address: ipaddress._BaseAddress, length: int) -> bool:
    try:
        network = ipaddress.ip_network(f"{value}/{length}", strict=False)
    except ValueError:
        return False
    if network.version != address.version:
        return False
    return address in network


# --------------------------------------------------------------------- 검사


def audit(domain: str, resolver: Resolver, sender_ip: str = "",
          include_trace: bool = True) -> Report:
    domain = normalize(domain)
    report = Report(subject=domain, kind="spf")
    records = resolver.spf_records(domain)
    report.facts["records"] = records
    if not records:
        report.add("spf-missing", f"{domain} 의 TXT 에 v=spf1 레코드가 없다",
                   "TXT: " + (", ".join(resolver.txt(domain)) or "없음"))
        return report
    if len(records) > 1:
        report.add("spf-multiple", f"v=spf1 레코드가 {len(records)}개다 — 받는 쪽은 PermError",
                   " / ".join(records))
    raw = records[0]
    octets = len(raw.encode("utf-8"))
    report.facts.update({"record": raw, "octets": octets})
    if octets > MAX_OCTETS:
        report.add("spf-record-long", f"레코드가 {octets}옥텟이다", f"상한 {MAX_OCTETS}옥텟")
    try:
        parsed = parse(raw)
    except SpfError as exc:
        report.add("spf-syntax", str(exc), raw)
        return report
    report.facts.update({
        "terms": [term.raw for term in parsed.terms],
        "lookup_terms": sum(1 for term in parsed.terms if term.mechanism in COUNTED),
        "ip_terms": len(parsed.ip_terms),
        "modifiers": dict(parsed.modifiers),
    })
    for error in parsed.errors:
        report.add(_error_rule(error), error, raw)
    if any("%" in term.raw for term in parsed.terms) or any(
            "%" in value for value in parsed.modifiers.values()):
        report.add("spf-macro", "매크로(%{...})가 들어 있다", raw)
    if parsed.unknown_modifiers:
        report.add("spf-unknown-modifier",
                   "모르는 수정자: " + ", ".join(parsed.unknown_modifiers), raw)
    if parsed.ptr_terms:
        report.add("spf-ptr", "`ptr` 메커니즘을 쓴다 — RFC 7208 이 쓰지 말라고 적었다",
                   ", ".join(term.raw for term in parsed.ptr_terms))
    if parsed.all_term is None and "redirect" not in parsed.modifiers:
        report.add("spf-all-missing", "`all` 도 `redirect=` 도 없다 — 어떤 서버도 판정되지 않는다",
                   raw)
    elif parsed.all_term is not None:
        action = parsed.all_term.action
        if action == "neutral":
            report.add("spf-all-neutral", "`?all` — 목록에 없는 서버도 neutral 로 남는다",
                       parsed.all_term.raw)
        elif action == "softfail":
            report.add("spf-all-softfail", "`~all` — 틀린 서버도 버려지지 않는다",
                       parsed.all_term.raw)

    budget = walk(parsed, domain, resolver)
    report.facts.update({"lookups": budget.lookups, "voids": budget.voids,
                         "missing_includes": budget.missing, "loops": budget.loops})
    if include_trace:
        report.facts["include_trace"] = budget.node_lines()
    if budget.over:
        report.add("spf-lookup-over",
                   f"조회 합계 {budget.lookups}회 — 상한 {TERM_LIMIT} 를 넘어 PermError",
                   " · ".join(budget.trace) if budget.trace else f"조회 항 {budget.lookups}개")
    if budget.void_over:
        report.add("spf-void-lookups", f"빈 응답 조회 {budget.voids}회 — 상한 {VOID_LIMIT}",
                   " · ".join(budget.trace[:6]))
    for target in budget.missing:
        report.add("spf-include-missing", f"include:{target} 에 SPF 레코드가 없다 — PermError",
                   f"{target} TXT: " + (", ".join(resolver.txt(target)) or "없음"))
    for loop in budget.loops:
        report.add("spf-include-loop", f"include 고리: {loop}", loop)
    if sender_ip:
        result = evaluate(parsed, sender_ip, sender=sender_ip, helo="", resolver=resolver,
                          domain=domain)
        report.facts["eval"] = {"ip": sender_ip, "result": result.result, "term": result.term,
                                "reason": result.reason, "path": result.path}
        if result.result != "pass":
            report.add("spf-sender-fail", f"{sender_ip} → {result.result} "
                       f"({result.term or '기본값'})", result.reason)
    return report


def _error_rule(message: str) -> str:
    if "redirect" in message:
        return "spf-redirect-ignored"
    if "중복" in message:
        return "spf-dup-term"
    if "수정자" in message:
        return "spf-unknown-modifier"
    return "spf-syntax"


def summary(report: Report) -> str:
    facts = report.facts
    if "record" not in facts:
        return "SPF 없음"
    return (f"조회 {facts.get('lookups', 0)}/{TERM_LIMIT} · void {facts.get('voids', 0)}"
            f"/{VOID_LIMIT} · IP 항 {facts.get('ip_terms', 0)}개")
