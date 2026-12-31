#!/usr/bin/env python3
"""독립 도구 대조 — 우리 파서·이름 검사를 dnspython 2.9 로 견준다.

    python3 tools/crosscheck.py --corpus /path/to/corpus --out work/crosscheck.json

무엇을 견주나
1. 레코드: 같은 파일을 dnspython `dns.zone.from_text` 와 우리 파서로 각각 읽어
   (owner · 타입 · RDATA) 다중집합을 맞춘다. RDATA 는 표기 차이만 정규화한다
   (IPv6 정본, base64 공백 제거, DS digest 공백 제거, NSEC/NSEC3 비트맵 정렬, TXT 를 바이트로).
   구조만 읽는 타입(HINFO·LOC·NAPTR·SVCB…)은 RDATA 대신 개수만 견준다.
2. TTL: 양쪽이 같은 레코드를 읽었을 때 TTL 이 같은지.
3. 이름: 우리가 막음(block)하는 이름(name-label-too-long·name-too-long·name-empty-label)을
   dnspython `dns.name.from_text` 도 거부하는지.
"""

from __future__ import annotations

import argparse
import collections
import ipaddress
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import dns.name  # noqa: E402
import dns.rdatatype  # noqa: E402
import dns.version  # noqa: E402
import dns.zone  # noqa: E402

from zone_guard import names  # noqa: E402
from zone_guard.rdata import CHECKED_TYPES  # noqa: E402
from zone_guard.types_data import TYPE_CODES  # noqa: E402
from zone_guard.zone import load_file  # noqa: E402

TYPE_BY_NUM = {v: k for k, v in TYPE_CODES.items()}
UNCHECKED = "unchecked"
NAME_BLOCK_RULES = ("name-label-too-long", "name-too-long", "name-empty-label")


def rtype_norm(rt: str) -> str:
    m = re.fullmatch(r"TYPE(\d+)", rt)
    if m:
        return TYPE_BY_NUM.get(int(m.group(1)), rt)
    return rt


def _txt_bytes_hex(text: str) -> str:
    """TXT RDATA 표기(따옴표 문자열들)를 바이트 hex 로 — 표기 차이를 없앤다."""
    out = bytearray()
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in ' \t"':
            i += 1
            continue
        if c == "\\" and i + 3 < n + 1 and text[i + 1:i + 4].isdigit():
            out.append(int(text[i + 1:i + 4]) & 0xFF)
            i += 4
            continue
        if c == "\\" and i + 1 < n:
            out.extend(text[i + 1].encode("utf-8"))
            i += 2
            continue
        out.extend(c.encode("utf-8"))
        i += 1
    return out.hex()


def norm_rdata(rtype: str, text: str) -> str:
    t = " ".join(str(text).split())
    if rtype == "A":
        return t
    if rtype == "AAAA":
        try:
            return str(ipaddress.ip_address(t))
        except ValueError:
            return t.lower()
    if rtype in ("DNSKEY", "CDNSKEY", "RRSIG"):
        return t.replace(" ", "").lower()
    if rtype in ("DS", "CDS"):
        parts = t.split()
        if len(parts) > 3:
            return (" ".join(parts[:3] + ["".join(parts[3:])])).lower()
        return t.lower()
    if rtype in ("NSEC", "NSEC3"):
        parts = t.split()
        head = 1 if rtype == "NSEC" else 5
        return " ".join(parts[:head] + sorted(parts[head:])).lower()
    if rtype in ("TXT", "SPF"):
        return _txt_bytes_hex(t)
    return t.lower()


def dns_parse(text: str, origins: list[str]):
    """dnspython 으로 읽는다 — origin 후보를 차례로 시도."""
    last = None
    for origin in origins:
        try:
            return dns.zone.from_text(text, origin=origin, relativize=False,
                                      check_origin=False, allow_include=False), origin, None
        except Exception as exc:  # noqa: BLE001
            last = exc
    return None, None, last


def owner_norm(owner: str) -> str:
    """owner 표기를 바이트로 정규화 — \\035 와 # 를 같은 이름으로 본다."""
    try:
        labels = names.labels_of(owner.lower())
    except names.NameError_:
        return owner.lower()
    return ".".join(lab.hex() for lab in labels)


def dns_records(dz) -> tuple[collections.Counter, dict]:
    counter: collections.Counter = collections.Counter()
    ttls: dict = {}
    for name, node in dz.nodes.items():
        owner = owner_norm(str(name).lower())
        for rds in node.rdatasets:
            rtype = rtype_norm(dns.rdatatype.to_text(rds.rdtype))
            for rd in rds:
                if rtype not in CHECKED_TYPES and rtype not in ("A", "AAAA"):
                    key = (owner, rtype, UNCHECKED)
                else:
                    key = (owner, rtype, norm_rdata(rtype, rd.to_text()))
                counter[key] += 1
                ttls[key] = rds.ttl
    return counter, ttls


def our_records(zone) -> tuple[collections.Counter, dict]:
    counter: collections.Counter = collections.Counter()
    ttls: dict = {}
    for r in zone.records:
        rt = rtype_norm(r.rtype)
        owner = owner_norm(r.owner)
        if rt not in CHECKED_TYPES and rt not in ("A", "AAAA"):
            key = (owner, rt, UNCHECKED)
        else:
            key = (owner, rt, norm_rdata(rt, r.rdata_text))
        counter[key] += 1
        ttls[key] = r.ttl
    return counter, ttls


def classify_error(exc: Exception) -> str:
    text = str(exc)
    if "unknown rdatatype" in text:
        return "unknown_rdatatype"
    if "non-origin SOA" in text:
        return "non_origin_soa"
    if isinstance(exc, dns.zone.NoNS if hasattr(dns.zone, "NoNS") else ()):  # pragma: no cover
        return "no_ns"
    if type(exc).__name__ == "CNAMEAndOtherData":
        return "cname_and_other"
    if type(exc).__name__ == "NoSOA":
        return "no_soa"
    if type(exc).__name__ == "NoNS":
        return "no_ns"
    if isinstance(exc, SyntaxError):
        return "syntax:" + text.split(":")[-1].strip()[:40]
    return type(exc).__name__


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-samples", type=int, default=12)
    args = ap.parse_args(argv)
    corpus = Path(args.corpus).expanduser().resolve()
    files = sorted(p for p in corpus.rglob("*") if p.is_file())

    both = agree = 0
    dns_total = matched = 0
    ttl_same = ttl_total = 0
    dns_fail: collections.Counter = collections.Counter()
    our_fail = 0
    disagreements: list[dict] = []
    records_ours_total = 0

    # 이름 대조
    names_checked = 0
    our_block = dns_reject = both_flag = our_only = dns_only = 0
    name_only_samples: list[str] = []

    for path in files:
        try:
            zone = load_file(path)
        except Exception:  # pragma: no cover
            our_fail += 1
            continue
        records_ours_total += len(zone.records)
        # 이름 대조 — 이 파일의 서로 다른 owner 이름마다 (dnspython 이 못 읽는 파일도 포함)
        for owner in sorted({r.owner for r in zone.records}):
            names_checked += 1
            issues = {rule for rule, _ in names.validate_name(owner)}
            ours = bool(issues & set(NAME_BLOCK_RULES))
            try:
                dns.name.from_text(owner).to_wire()
                theirs = False
            except Exception:  # noqa: BLE001
                theirs = True
            our_block += ours
            dns_reject += theirs
            if ours and theirs:
                both_flag += 1
            elif ours and not theirs:
                our_only += 1
                if len(name_only_samples) < 10:
                    name_only_samples.append(owner[:80])
            elif theirs and not ours:
                dns_only += 1
        text = path.read_text(encoding="utf-8", errors="replace")
        origins = [zone.apex] if zone.apex == zone.origin else [zone.apex, zone.origin]
        dz, used_origin, err = dns_parse(text, origins)
        if dz is None:
            dns_fail[classify_error(err)] += 1
            continue
        both += 1
        dset, dttl = dns_records(dz)
        oset, ottl = our_records(zone)
        dns_total += sum(dset.values())
        matched += sum((dset & oset).values())
        for key in set(dset) & set(oset):
            if key[2] == UNCHECKED:
                continue
            ttl_total += 1
            if dttl.get(key) == ottl.get(key):
                ttl_same += 1
        if dset == oset:
            agree += 1
        else:
            missing = dset - oset
            extra = oset - dset
            disagreements.append({
                "file": path.name, "missing": sum(missing.values()), "extra": sum(extra.values()),
                "missing_samples": [f"{k[0]} {k[1]} {k[2][:50]}" for k in list(missing)[:3]],
                "extra_samples": [f"{k[0]} {k[1]} {k[2][:50]}" for k in list(extra)[:3]],
            })


    # 타입표 대조
    dns_types = {n for n, _ in dns.rdatatype.RdataType.__members__.items()}
    our_types = set(TYPE_CODES)
    type_extra = sorted(our_types - dns_types)
    type_missing = sorted(dns_types - our_types)

    report = {
        "tool": "dnspython", "version": dns.version.version,
        "corpus": str(corpus), "files": len(files), "our_failures": our_fail,
        "dns_python_parsed": both,
        "dns_parse_failures": dict(dns_fail.most_common()),
        "dns_parse_failures_total": sum(dns_fail.values()),
        "our_records_total": records_ours_total,
        "records_in_dnspython_parsed_files": dns_total,
        "records_matched": matched,
        "record_match_pct": round(100.0 * matched / max(1, dns_total), 3),
        "files_exact_agree": agree,
        "file_agree_pct": round(100.0 * agree / max(1, both), 2),
        "files_disagree": len(disagreements),
        "ttl_checked": ttl_total, "ttl_same": ttl_same,
        "ttl_match_pct": round(100.0 * ttl_same / max(1, ttl_total), 2),
        "name_check": {
            "names": names_checked, "our_block": our_block, "dns_reject": dns_reject,
            "both": both_flag, "our_only": our_only, "dns_only": dns_only,
            "our_only_samples": name_only_samples,
        },
        "type_table": {"ours": len(our_types), "dnspython": len(dns_types),
                       "extra_in_ours": type_extra, "missing_in_ours": type_missing},
        "disagreement_samples": disagreements[: args.max_samples],
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in
                      ("dns_python_parsed", "records_in_dnspython_parsed_files", "records_matched",
                       "record_match_pct", "files_exact_agree", "file_agree_pct", "files_disagree",
                       "ttl_match_pct", "name_check", "type_table")},
                     ensure_ascii=False, indent=2))
    print("failures:", report["dns_parse_failures"])
    print("wrote", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
