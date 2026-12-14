#!/usr/bin/env python3
"""실측 — 공개 도메인 레코드, 실제 메일, 그리고 다른 구현과의 대조.

    python tools/measure.py --fetch          # 실제 DNS 로 코퍼스를 갱신(tools/corpus/*.json)
    python tools/measure.py                  # 저장된 코퍼스로 같은 계산(네트워크 없음)
    python tools/measure.py --live           # 실제 DNS 로 바로
    python tools/measure.py --messages 120   # 실제 메일 코퍼스(없으면 내려받는다)

대조 상대:
- 레코드: dnspython 의 DoH(dns.query.https) — 내 DoH 파서와 같은 이름·타입을 비교
- SPF: pyspf(RFC 7208 구현) — 같은 IP 의 판정과 한도 초과(PermError) 여부
- DMARC: checkdmarc — 정책 p 와 레코드 유무
- 메일: mail-parser — 제목·보낸이·본문 파트·첨부 수
"""

from __future__ import annotations

import argparse
import email.utils
import json
import random
import subprocess
import sys
import tarfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from send_guard import dmarc as DM, mx as X, spf as S  # noqa: E402
from send_guard import message as M  # noqa: E402
from send_guard.dns import FixtureResolver, LiveResolver, Mx  # noqa: E402

CORPUS = ROOT / "tools" / "corpus"
DOMAIN_CORPUS = CORPUS / "domains-2026-12-14.json"
WORK = ROOT / "work"
TEST_IP = "198.51.100.9"

DOMAINS = [
    "google.com", "gmail.com", "naver.com", "daum.net", "kakao.com", "hanmail.net",
    "nate.com", "github.com", "gitlab.com", "microsoft.com", "apple.com", "amazon.com",
    "paypal.com", "netflix.com", "salesforce.com", "shopify.com", "stripe.com", "slack.com",
    "zoom.us", "notion.so", "figma.com", "openai.com", "anthropic.com", "cloudflare.com",
    "nytimes.com", "bbc.co.uk", "x.com", "instagram.com", "facebook.com", "linkedin.com",
    "reddit.com", "wikipedia.org", "mozilla.org", "python.org", "nodejs.org",
    "rust-lang.org", "go.dev", "docker.com", "kubernetes.io", "hashicorp.com", "mongodb.com",
    "redis.io", "postgresql.org", "mysql.com", "oracle.com", "ibm.com", "intel.com",
    "nvidia.com", "samsung.com", "coupang.com", "toss.im", "line.me", "yahoo.com",
    "outlook.com", "protonmail.com", "sendgrid.net", "mailchimp.com", "substack.com",
    "medium.com", "vercel.com", "supabase.com", "linear.app",
]

MAIL_CORPUS_URL = "https://spamassassin.apache.org/old/publiccorpus/20030228_easy_ham.tar.bz2"


# ------------------------------------------------------------------ 레코드


def _serialize_mx(value: Any) -> Any:
    if isinstance(value, list) and value and isinstance(value[0], Mx):
        return [str(item) for item in value]
    return value


def fetch_corpus(domains: list[str]) -> dict[str, Any]:
    resolver = LiveResolver()
    for domain in domains:
        S.audit(domain, resolver)
        DM.audit(domain, resolver)
        X.audit(domain, resolver)
        print(f"  · {domain} — 지금까지 조회 {resolver.queries}", file=sys.stderr)
    records: dict[str, dict[str, Any]] = {}
    for (name, rr), value in resolver.cache.items():
        records.setdefault(name, {})[rr] = _serialize_mx(value)
    CORPUS.mkdir(parents=True, exist_ok=True)
    payload = {
        "fetched_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "source": resolver.url,
        "queries": resolver.queries,
        "domains": domains,
        "records": records,
    }
    DOMAIN_CORPUS.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n",
                             encoding="utf-8")
    print(f"코퍼스 저장: {DOMAIN_CORPUS} · 이름 {len(records)}개 · 조회 {resolver.queries}회")
    return payload


def load_corpus() -> dict[str, Any]:
    return json.loads(DOMAIN_CORPUS.read_text(encoding="utf-8"))


def domain_resolver(corpus: dict[str, Any]) -> FixtureResolver:
    return FixtureResolver(corpus["records"], {"fetched_at": corpus.get("fetched_at")})


# ------------------------------------------------------------------ 대조


def compare_records(corpus: dict[str, Any], domains: list[str], sample: int = 30) -> dict[str, Any]:
    """내 DoH 파서 vs dnspython DoH — 같은 이름·타입의 RRset."""
    import dns.message
    import dns.query
    import dns.rdatatype

    resolver = domain_resolver(corpus)
    rng = random.Random(72028)
    records = corpus["records"]
    probes = [(domain, rr) for domain in domains for rr in ("TXT", "MX", "A")
              if rr in records.get(domain, {})]
    rng.shuffle(probes)
    checked = diffs = 0
    examples: list[str] = []
    for name, rr in probes[:sample]:
        query = dns.message.make_query(name, rr)
        try:
            response = dns.query.https(query, "https://cloudflare-dns.com/dns-query", timeout=8)
        except Exception as exc:  # 네트워크 — 이 항목은 세지 않는다
            examples.append(f"{name} {rr}: dnspython 실패 {exc}")
            continue
        theirs: list[str] = []
        if rr == "TXT":
            for item in response.answer:
                if int(item.rdtype) != 16:
                    continue
                for record in item:
                    theirs.append("".join(part.decode("utf-8", "replace")
                                          for part in record.strings))
            mine = sorted(resolver.txt(name))
        elif rr == "MX":
            for item in response.answer:
                if int(item.rdtype) != 15:
                    continue
                for record in item:
                    theirs.append(f"{record.preference} {str(record.exchange).rstrip('.')}")
            mine = sorted(str(item) for item in resolver.mx(name))
        else:
            for item in response.answer:
                if int(item.rdtype) != 1:
                    continue
                for record in item:
                    theirs.append(str(record))
            mine = sorted(resolver.a(name))
        theirs = sorted(theirs)
        checked += 1
        if theirs != mine:
            diffs += 1
            examples.append(f"{name} {rr}: 내 {mine[:2]} vs dnspython {theirs[:2]}")
    return {"checked": checked, "diffs": diffs, "examples": examples[:5]}


def compare_spf(corpus: dict[str, Any], domains: list[str]) -> dict[str, Any]:
    """pyspf 와 판정·"레코드가 성립하는가" 비교."""
    import spf as pyspf

    resolver = domain_resolver(corpus)
    rows = []
    result_compared = result_agree = 0
    structural_compared = structural_agree = 0
    unverifiable: list[str] = []
    for domain in domains:
        report = S.audit(domain, resolver)
        facts = report.facts
        record = facts.get("record", "")
        mine_bad = bool(
            facts.get("lookups", 0) > S.TERM_LIMIT
            or facts.get("voids", 0) > S.VOID_LIMIT
            or facts.get("missing_includes")
            or facts.get("loops")
            or len(facts.get("records", [])) > 1
            or any(f.rule == "spf-syntax" for f in report.findings)
        )
        failure = ""
        try:
            query = pyspf.query(i=TEST_IP, s=f"test@{domain}", h=domain, timeout=8)
            result, _code, text = query.check()
        except Exception as exc:
            result, text = "error", str(exc)
        theirs_bad = result in ("permerror", "temperror")
        if "%" in record:
            unverifiable.append(f"{domain}: 매크로({result})")
        else:
            structural_compared += 1
            if mine_bad == theirs_bad:
                structural_agree += 1
            else:
                failure = f"성립 mine_bad={mine_bad} vs pyspf={result}"
        if not mine_bad and not theirs_bad and result in (
                "pass", "fail", "softfail", "neutral", "none"):
            parsed = S.parse(record) if record else None
            mine = S.evaluate(parsed, TEST_IP, sender="", helo=domain, resolver=resolver,
                              domain=domain).result if parsed is not None else "none"
            result_compared += 1
            if mine == result:
                result_agree += 1
            else:
                failure = f"판정 {mine} vs {result}"
        rows.append({"domain": domain, "mine_bad": mine_bad, "pyspf": result,
                     "mismatch": failure, "lookups": facts.get("lookups", 0),
                     "voids": facts.get("voids", 0)})
    return {"domains": len(rows),
            "result_compared": result_compared, "result_agree": result_agree,
            "structural_compared": structural_compared, "structural_agree": structural_agree,
            "unverifiable": unverifiable,
            "mismatches": [row for row in rows if row["mismatch"]][:5],
            "mine_bad_rows": [row["domain"] for row in rows if row["mine_bad"]][:12]}


def compare_dmarc(corpus: dict[str, Any], domains: list[str]) -> dict[str, Any]:
    import checkdmarc

    resolver = domain_resolver(corpus)
    present_agree = policy_agree = compared = 0
    diffs: list[str] = []
    for domain in domains:
        report = DM.audit(domain, resolver)
        mine_record = report.facts.get("record")
        mine_p = report.facts.get("tags", {}).get("p", "")
        try:
            theirs = checkdmarc.check_dmarc(domain, timeout=8)
        except Exception:
            continue
        their_record = (theirs or {}).get("record")
        tags = (theirs or {}).get("tags") or {}
        their_p = ((tags.get("p") or {}).get("value") or "")
        present_agree += int(bool(mine_record) == bool(their_record))
        if mine_record and their_record:
            compared += 1
            if mine_p == their_p:
                policy_agree += 1
            else:
                diffs.append(f"{domain}: p={mine_p} vs {their_p}")
    return {"domains": len(domains), "presence_agree": present_agree,
            "policy_compared": compared, "policy_agree": policy_agree, "diffs": diffs[:5]}


# ------------------------------------------------------------------ 메일


def mail_corpus(count: int) -> list[Path]:
    target = WORK / "corpus-mail"
    if not any(target.glob("*/[0-9]*")):
        target.mkdir(parents=True, exist_ok=True)
        archive = WORK / "easy_ham.tar.bz2"
        if not archive.exists():
            print("메일 코퍼스 내려받기…", file=sys.stderr)
            urllib.request.urlretrieve(MAIL_CORPUS_URL, archive)
        with tarfile.open(archive) as tar:
            tar.extractall(target, filter="data")
    files = sorted(path for path in target.rglob("*") if path.is_file() and path.stat().st_size)
    rng = random.Random(2812)
    rng.shuffle(files)
    return files[:count]


def addressed_same(mine: list[str], theirs: list[str]) -> bool:
    if not mine or not theirs:
        return False
    return mine[0].strip().lower() == theirs[0].strip().lower()


def measure_messages(paths: list[Path]) -> dict[str, Any]:
    from mailparser import parse_from_bytes

    compared = 0
    agree = {"subject": 0, "from": 0, "text": 0, "attachments": 0}
    diffs: list[str] = []
    rules: dict[str, int] = {}
    blocks = warns = 0
    for path in paths:
        parsed = M.load(path)
        report = M.audit(parsed)
        for finding in report.findings:
            rules[finding.rule] = rules.get(finding.rule, 0) + 1
        blocks += sum(1 for f in report.findings if f.rule in _block_rules())
        warns += sum(1 for f in report.findings if f.rule in _warn_rules())
        try:
            theirs = parse_from_bytes(path.read_bytes())
        except Exception as exc:
            diffs.append(f"{path.name}: mail-parser 실패 {exc}")
            continue
        compared += 1
        if (parsed.header("subject") or "").strip() == (theirs.subject or "").strip():
            agree["subject"] += 1
        else:
            diffs.append(f"{path.name}: 제목 {parsed.header('subject')!r} vs {theirs.subject!r}")
        mine_from = parsed.header("from") or ""
        addresses = [address for _name, address in email.utils.getaddresses([mine_from])]
        theirs_addresses = [address for _name, address in (theirs.from_ or [])]
        if addresses and addressed_same(addresses, theirs_addresses):
            agree["from"] += 1
        if bool(parsed.text().strip()) == bool((theirs.text_plain or [""])[0].strip()):
            agree["text"] += 1
        if len(parsed.attachments()) == len(theirs.attachments):
            agree["attachments"] += 1
    return {"messages": compared, "agree": agree, "diffs": diffs[:6],
            "rules": dict(sorted(rules.items(), key=lambda item: -item[1])),
            "block_findings": blocks, "warn_findings": warns}


def _rule_ids(severity: str) -> set[str]:
    from send_guard import rules

    return {rule.rule for rule in rules.catalog() if rule.severity == severity}


_BLOCK_CACHE: set[str] | None = None
_WARN_CACHE: set[str] | None = None


def _block_rules() -> set[str]:
    global _BLOCK_CACHE
    if _BLOCK_CACHE is None:
        _BLOCK_CACHE = _rule_ids("block")
    return _BLOCK_CACHE


def _warn_rules() -> set[str]:
    global _WARN_CACHE
    if _WARN_CACHE is None:
        _WARN_CACHE = _rule_ids("warn")
    return _WARN_CACHE


# --------------------------------------------------------------- 변형 도메인


def measure_lookalike(corpus: dict[str, Any], domains: list[str],
                      live: bool = False) -> dict[str, Any]:
    from send_guard import lookalike as L

    resolver = LiveResolver() if live else domain_resolver(corpus)
    out = {}
    for domain in domains:
        report = L.audit(domain, resolver, max_probe=40)
        out[domain] = {"permutations": report.facts["permutations"],
                       "registered": len(report.facts["registered"]),
                       "unprotected": len(report.facts["unprotected"])}
    return out


# -------------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fetch", action="store_true", help="실제 DNS 로 코퍼스 갱신")
    parser.add_argument("--live", action="store_true", help="저장 대신 실제 DNS 로 계산")
    parser.add_argument("--domains", type=int, default=len(DOMAINS))
    parser.add_argument("--messages", type=int, default=120)
    parser.add_argument("--lookalike", default="naver.com,github.com")
    parser.add_argument("--lookalike-offline", action="store_true",
                        help="저장된 레코드로 계산(변형 도메인은 대개 0으로 나온다)")
    parser.add_argument("--out", default=str(WORK / "measure-report.json"))
    args = parser.parse_args(argv)

    WORK.mkdir(exist_ok=True)
    domains = DOMAINS[: args.domains]
    if args.fetch:
        corpus = fetch_corpus(domains)
    elif args.live:
        resolver = LiveResolver()
        corpus = {"records": {}, "fetched_at": None}
        for domain in domains:
            S.audit(domain, resolver)
            DM.audit(domain, resolver)
            X.audit(domain, resolver)
        records: dict[str, dict[str, Any]] = {}
        for (name, rr), value in resolver.cache.items():
            records.setdefault(name, {})[rr] = _serialize_mx(value)
        corpus["records"] = records
    else:
        corpus = load_corpus()

    print(f"도메인 {len(domains)}개 · 코퍼스 {corpus.get('fetched_at') or '방금 조회'}")
    report: dict[str, Any] = {
        "domains": len(domains),
        "fetched_at": corpus.get("fetched_at"),
        "records": compare_records(corpus, domains),
        "spf": compare_spf(corpus, domains),
        "dmarc": compare_dmarc(corpus, domains),
    }
    print("레코드 대조:", report["records"])
    print("SPF 대조:", {k: v for k, v in report["spf"].items() if k != "limit_rows"})
    print("DMARC 대조:", report["dmarc"])

    paths = mail_corpus(args.messages)
    report["messages"] = measure_messages(paths)
    print("메일:", {k: report["messages"][k] for k in ("messages", "agree", "block_findings",
                                                       "warn_findings")})

    lookalike_domains = [item.strip() for item in args.lookalike.split(",") if item.strip()]
    report["lookalike"] = measure_lookalike(corpus, lookalike_domains,
                                            live=not args.lookalike_offline)
    print("변형:", report["lookalike"])

    Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                              encoding="utf-8")
    print(f"보고서: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
