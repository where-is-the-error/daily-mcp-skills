"""MX — 이 도메인이 메일을 받을 수 있는가.

From 에 쓰는 도메인이 답장·반송을 받지 못하면, 보낸 메일의 실패가 보이지 않는다.
null MX(`0 .`)는 "받지 않음"의 선언이고, CNAME 을 가리키는 MX 는 금지다.
"""

from __future__ import annotations

from .dns import Mx, Resolver, normalize
from .model import Report

FREE_MAIL = (
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com",
    "hanmail.net", "daum.net", "naver.com", "kakao.com", "nate.com", "qq.com", "163.com",
    "yandex.ru", "protonmail.ch", "icloud.com", "me.com", "lycos.com", "aol.com",
)


def is_freemail(domain: str) -> bool:
    """사람이 개인 용도로 쓰는 무료 메일 도메인인가 — MX 호스트가 아니라 도메인으로 판단."""
    return normalize(domain) in FREE_MAIL


def audit(domain: str, resolver: Resolver) -> Report:
    domain = normalize(domain)
    report = Report(subject=domain, kind="mx")
    hosts = resolver.mx(domain)
    report.facts["mx"] = [str(host) for host in hosts]
    if not hosts:
        if resolver.addresses(domain):
            report.add("mx-implicit", "MX 가 없어 A 레코드로 메일을 받는다(implicit MX)",
                       ", ".join(resolver.addresses(domain)))
        else:
            report.add("mx-missing", f"{domain} 에 MX 도 A 도 없다 — 반송·답장을 받을 수 없다",
                       "MX: 없음 · A: 없음")
            return report
    null = [host for host in hosts if host.host == "."]
    if null:
        report.add("mx-null", "null MX(`0 .`) — 이 도메인은 메일을 받지 않는다고 선언했다",
                   ", ".join(str(host) for host in hosts))
        return report
    if len(hosts) == 1:
        report.add("mx-single", "MX 가 하나뿐이다 — 그 호스트가 죽으면 메일이 멈춘다",
                   str(hosts[0]))
    preferences = [host.preference for host in hosts]
    if len(preferences) > 1 and len(set(preferences)) < len(preferences):
        same = sorted({pref for pref in preferences if preferences.count(pref) > 1})
        report.add("mx-same-preference", f"같은 우선순위 MX 가 있다: {same}",
                   ", ".join(str(host) for host in hosts))
    for host in hosts:
        cname = resolver.cname(host.host)
        if cname:
            report.add("mx-cname", f"MX {host.host} 가 CNAME({cname}) 을 가리킨다 — RFC 2181 금지",
                       str(host))
        if not resolver.addresses(host.host):
            report.add("mx-no-address", f"MX {host.host} 에 A/AAAA 가 없다",
                       f"{host.host} A: 없음 · AAAA: 없음")
    if is_freemail(domain):
        report.add("mx-free-provider",
                   f"{domain} 은 무료 메일 도메인이다 — 대량 발송에는 평판이 낮다",
                   ", ".join(str(host) for host in hosts) or "MX 없음")
    return report


def summary(report: Report) -> str:
    return ", ".join(report.facts.get("mx", [])) or "MX 없음"


def backup(hosts: list[Mx]) -> list[Mx]:
    return sorted(hosts, key=lambda host: host.preference)[1:]
