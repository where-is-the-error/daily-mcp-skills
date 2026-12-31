"""규칙 엔진 — 존 하나를 읽고 Finding 목록을 낸다 (규칙 176종)."""

from __future__ import annotations

import base64
import ipaddress
import re
from datetime import datetime, timezone

from . import names
from .finding import Finding
from .rdata import CHECKED_TYPES, NAME_TYPES, parse_ttl_value
from .rule_defs import AREA_ORDER, RULES
from .zone import Record, Zone

# --------------------------------------------------------------------------- 정적 표

DNSSEC_ALGS = {
    1: "RSAMD5", 2: "DH", 3: "DSA", 5: "RSASHA1", 6: "DSA-NSEC3-SHA1", 7: "RSASHA1-NSEC3-SHA1",
    8: "RSASHA256", 10: "RSASHA512", 12: "ECC-GOST", 13: "ECDSAP256SHA256",
    14: "ECDSAP384SHA384", 15: "ED25519", 16: "ED448", 17: "SM2SM3", 23: "ECC-GOST12",
}
RSA_ALGS = {1, 5, 7, 8, 10}
DS_DIGEST_LENGTHS = {1: 40, 2: 64, 3: 64, 4: 96}  # SHA-1, SHA-256, GOST, SHA-384
CAA_TAGS = {"issue", "issuewild", "iodef", "issuemail", "contactemail", "contactphone"}
SRV_PROTOS = {"_tcp", "_udp", "_tls", "_sctp", "_quic"}
SPF_LOOKUP_MECHS = {"include", "a", "mx", "ptr", "exists"}
SPF_MECHS = {"all", "include", "a", "mx", "ptr", "ip4", "ip6", "exists"}
HOST_OWNER_TYPES = {"A", "AAAA", "MX", "NS", "PTR", "CNAME", "DNAME"}
HOST_RDATA_TYPES = {"NS", "MX", "SRV", "CNAME", "PTR"}
DNSSEC_ONLY_TYPES = {"RRSIG", "NSEC", "NSEC3"}
MAIL_HOST_TYPES = {"MX"}


# --------------------------------------------------------------------------- 도우미


def _ip(text: str):
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        return None


def _classify_addr(ip) -> list[str]:
    """주소 하나 → 걸리는 주소 규칙(첫 번째만)."""
    if isinstance(ip, ipaddress.IPv4Address):
        if ip.is_loopback:
            return ["addr-loopback"]
        if ip.is_link_local:
            return ["addr-linklocal"]
        if ip.is_multicast:
            return ["addr-multicast"]
        if ip.is_unspecified:
            return ["addr-unspecified"]
        if str(ip) == "255.255.255.255":
            return ["addr-broadcast"]
        if ip in ipaddress.ip_network("10.0.0.0/8") or ip in ipaddress.ip_network("172.16.0.0/12") \
                or ip in ipaddress.ip_network("192.168.0.0/16"):
            return ["addr-private"]
        if ip in ipaddress.ip_network("100.64.0.0/10"):
            return ["addr-cgnat"]
        return []
    # IPv6
    if getattr(ip, "ipv4_mapped", None) is not None:
        return ["addr-ipv6-mapped"]
    if ip.is_loopback:
        return ["addr-loopback"]
    if ip.is_link_local:
        return ["addr-linklocal"]
    if ip.is_multicast:
        return ["addr-multicast"]
    if ip.is_unspecified:
        return ["addr-unspecified"]
    if ip in ipaddress.ip_network("fc00::/7"):
        return ["addr-private"]
    return []


def _serial_date_shape_ok(serial: int) -> bool:
    """YYYYMMDDnn 모양이면 날짜가 성립하는지. 모양이 아니면 True(검사 대상 아님)."""
    text = str(serial)
    if len(text) != 10:
        return True
    year, month, day = int(text[0:4]), int(text[4:6]), int(text[6:8])
    if not (1970 <= year <= 2100):
        return False
    try:
        datetime(year, month, day)
    except ValueError:
        return False
    return True


_DATE14 = re.compile(r"^\d{14}$")


def _parse_sig_time(text: str) -> datetime | None:
    if not _DATE14.match(text):
        return None
    try:
        return datetime.strptime(text, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _b64_ok(text: str) -> bool:
    compact = "".join(text.split())
    if not compact or len(compact) % 4 != 0:
        return False
    try:
        base64.b64decode(compact, validate=True)
    except Exception:
        return False
    return True


def _rsa_bits(key_b64: str) -> int | None:
    """RFC 3110 RSA 공개키 base64 → 모듈러스 비트 수. 못 읽으면 None."""
    try:
        raw = base64.b64decode("".join(key_b64.split()))
    except Exception:
        return None
    if not raw:
        return None
    if raw[0] == 0:
        if len(raw) < 3:
            return None
        exp_len = int.from_bytes(raw[1:3], "big")
        offset = 3
    else:
        exp_len = raw[0]
        offset = 1
    modulus = raw[offset + exp_len:]
    if not modulus:
        return None
    return len(modulus) * 8


def _ipv4_like_prefix(target: str) -> bool:
    """해석된 이름이 IPv4 리터럴로 시작하나 — `203.0.113.1.example.com.` 꼴."""
    if target == ".":
        return False
    try:
        labels = names.labels_of(target)
    except names.NameError_:
        return False
    if len(labels) < 4:
        return False
    first = [lab.decode("latin-1") for lab in labels[:4]]
    if not all(x.isdigit() for x in first):
        return False
    if any(len(x) > 1 and x.startswith("0") for x in first):
        return False
    return all(0 <= int(x) <= 255 for x in first)


def _target_is_ip(target: str, raw: str = "") -> bool:
    return _looks_like_ip_raw(raw) or _ipv4_like_prefix(target)


def _looks_like_ip_raw(raw: str) -> bool:
    """마스터 파일 토큰이 IP 리터럴처럼 보이는지 (뒤 점 붙기 전 원문)."""
    if names.looks_like_ipv4(raw.rstrip(".")):
        return True
    if ":" in raw and not raw.startswith("_"):
        return True
    return False


# --------------------------------------------------------------------------- 린터


class Linter:
    def __init__(self, zone: Zone, now: datetime | None = None):
        self.zone = zone
        self.now = now or datetime.now(timezone.utc)
        if self.now.tzinfo is None:
            self.now = self.now.replace(tzinfo=timezone.utc)
        self.apex = zone.apex
        self.by_owner = zone.by_owner()
        self.by_owner_type = zone.by_owner_type()
        self.findings: list[Finding] = []

    # ---------------------------------------------------------------- 기록
    def add(self, rule: str, detail: str = "", rec: Record | None = None,
            line: int | None = None, owner: str | None = None) -> None:
        if rule not in RULES:  # pragma: no cover
            raise KeyError(rule)
        self.findings.append(Finding(
            rule=rule, file=self.zone.name, detail=detail,
            line=rec.line if rec is not None else line,
            owner=rec.owner if rec is not None else owner,
        ))

    def recs_at(self, owner: str) -> list[Record]:
        return self.by_owner.get(owner, [])

    def types_at(self, owner: str) -> set[str]:
        return {r.rtype for r in self.recs_at(owner)}

    def has_addr(self, owner: str) -> bool:
        for r in self.recs_at(owner):
            if r.rtype in ("A", "AAAA") and _ip(r.data.get("ip", "")) is not None:
                return True
        return False

    def is_cname(self, owner: str) -> bool:
        return "CNAME" in self.types_at(owner)

    # ---------------------------------------------------------------- 실행
    def run(self) -> list[Finding]:
        self.findings.extend(self.zone.issues)
        for rec in self.zone.records:
            self.check_record(rec)
        self.check_ttl_rrsets()
        self.check_soa()
        self.check_ns()
        self.check_delegation()
        self.check_cname()
        self.check_mail()
        self.check_dnssec()
        self.check_hygiene()
        return sorted(self.findings, key=lambda f: f.sort_key())

    # ---------------------------------------------------------------- 레코드 하나
    def check_record(self, rec: Record) -> None:
        # 이름
        for rule, detail in names.validate_name(rec.owner):
            self.add(rule, detail, rec)
        if any(c.isupper() for c in rec.owner_raw):
            self.add("name-uppercase", f"owner '{rec.owner_raw}'", rec)
        if self.apex != "." and not names.is_under(rec.owner, self.apex):
            self.add("name-out-of-zone", f"{rec.owner} ∉ {self.apex}", rec)
        if self._is_doubled(rec.owner):
            self.add("name-doubled-origin", f"'{rec.owner_raw}' → {rec.owner} (뒤 점 빠짐)", rec)
        if rec.rtype in HOST_OWNER_TYPES and names.has_underscore(rec.owner):
            self.add("name-underscore-as-host", rec.owner, rec)
        # RDATA 이름
        for raw_tok, resolved in self._rdata_names(rec):
            for rule, detail in names.validate_name(resolved):
                self.add(rule, detail, rec)
            if self._is_doubled(resolved):
                self.add("name-doubled-origin", f"'{raw_tok}' → {resolved} (뒤 점 빠짐)", rec)
            if rec.rtype in HOST_RDATA_TYPES and names.has_underscore(resolved):
                self.add("name-underscore-as-host", resolved, rec)
        # TTL
        ttl = rec.ttl
        if ttl is not None and not rec.ttl_assumed:
            if ttl == 0:
                self.add("ttl-zero", rec.rtype, rec)
            else:
                if ttl < 30:
                    self.add("ttl-too-low", f"TTL {ttl}", rec)
                if ttl > 604800:
                    self.add("ttl-too-high", f"TTL {ttl}", rec)
            if rec.ttl_inherited:
                self.add("ttl-implicit-inherit", f"TTL {ttl} (직전 값)", rec)
            if rec.ttl_raw and not rec.ttl_raw.isdigit():
                self.add("ttl-unit-format", f"TTL '{rec.ttl_raw}' → {ttl}", rec)
        # 타입·클래스 표기
        if rec.type_raw and rec.type_raw != rec.type_raw.upper():
            self.add("syntax-type-case", f"'{rec.type_raw}' → {rec.rtype}", rec)
        if rec.cls_raw and rec.cls_raw != rec.cls_raw.upper():
            self.add("syntax-class-case", f"'{rec.cls_raw}' → {rec.cls_raw.upper()}", rec)

        rt = rec.rtype
        if rt in ("A", "AAAA"):
            self.check_address(rec)
        elif rt == "MX":
            self.check_mx(rec)
        elif rt in ("TXT", "SPF"):
            self.check_txt(rec)
        elif rt == "CAA":
            self.check_caa(rec)
        elif rt == "SRV":
            self.check_srv(rec)
        elif rt == "PTR":
            self.check_ptr(rec)
        elif rt in ("DS", "CDS"):
            self.check_ds(rec)
        elif rt in ("DNSKEY", "CDNSKEY"):
            self.check_dnskey(rec)
        elif rt == "RRSIG":
            self.check_rrsig(rec)
        elif rt == "NSEC3PARAM":
            self.check_nsec3param(rec)
        elif rt == "DNAME":
            self.check_dname(rec)

    def _is_doubled(self, resolved: str) -> bool:
        """해석된 이름이 apex 를 두 번 붙인 꼴인가 — `www.example.com.example.com.`"""
        a = self.apex.rstrip(".").lower()
        if not a or resolved == ".":
            return False
        full = a + "."
        return resolved.lower().endswith(full + full)

    def _rdata_names(self, rec: Record) -> list[tuple[str, str]]:
        toks = rec.name_tokens
        d = rec.data
        pairs: list[tuple[str, str]] = []
        rt = rec.rtype
        if rt in NAME_TYPES and toks and d.get("target"):
            pairs.append((toks[0], d["target"]))
        elif rt == "MX" and len(toks) >= 2 and d.get("exchange"):
            pairs.append((toks[-1], d["exchange"]))
        elif rt == "SRV" and len(toks) >= 4 and d.get("target"):
            pairs.append((toks[-1], d["target"]))
        elif rt == "SOA" and len(toks) >= 2:
            if d.get("mname"):
                pairs.append((toks[0], d["mname"]))
            if d.get("rname"):
                pairs.append((toks[1], d["rname"]))
        elif rt == "RRSIG" and len(toks) >= 1 and d.get("signer"):
            pairs.append((toks[-1], d["signer"]))
        elif rt == "NSEC" and toks and d.get("next"):
            pairs.append((toks[0], d["next"]))
        return pairs

    # ---------------------------------------------------------------- 주소
    def check_address(self, rec: Record) -> None:
        text = rec.data.get("ip")
        if text is None:
            return
        if rec.rtype == "A":
            if ":" in text:
                if _ip(text) is not None:
                    self.add("addr-family-mismatch", f"A 에 IPv6 '{text}'", rec)
                else:
                    self.add("addr-ipv4-invalid", f"'{text}'", rec)
                return
            if not names.looks_like_ipv4(text):
                self.add("addr-ipv4-invalid", f"'{text}'", rec)
                return
            octets = text.split(".")
            if any(int(o) > 255 for o in octets):
                self.add("addr-ipv4-invalid", f"'{text}' (옥텟 > 255)", rec)
                return
            if any(len(o) > 1 and o.startswith("0") for o in octets):
                self.add("addr-ipv4-leading-zero", f"'{text}'", rec)
                return
            ip = ipaddress.IPv4Address(text)
            for rule in _classify_addr(ip):
                self.add(rule, str(ip), rec)
            return
        # AAAA
        if "." in text and ":" not in text:
            if _ip(text) is not None:
                self.add("addr-family-mismatch", f"AAAA 에 IPv4 '{text}'", rec)
            else:
                self.add("addr-ipv6-invalid", f"'{text}'", rec)
            return
        if "%" in text:
            self.add("addr-ipv6-invalid", f"'{text}' (스코프 id)", rec)
            return
        try:
            ip = ipaddress.IPv6Address(text)
        except ValueError:
            self.add("addr-ipv6-invalid", f"'{text}'", rec)
            return
        for rule in _classify_addr(ip):
            self.add(rule, str(ip), rec)
        canonical = str(ip)
        if text != canonical:
            self.add("addr-ipv6-noncanonical", f"'{text}' → '{canonical}'", rec)

    # ---------------------------------------------------------------- MX
    def check_mx(self, rec: Record) -> None:
        exchange = rec.data.get("exchange")
        if exchange is None:
            return
        if exchange == ".":
            if rec.data.get("pref", 0) != 0:
                self.add("mx-null-pref", f"preference {rec.data.get('pref')} (0 이어야 한다)", rec)
            same = [r for r in self.by_owner_type.get((rec.owner, "MX"), []) if r is not rec]
            if same:
                self.add("mx-null-mixed", "null MX 와 다른 MX 가 함께 있다", rec)
            return
        raw_tok = rec.name_tokens[-1] if rec.name_tokens else exchange
        if self.is_cname(exchange):
            self.add("mx-exchange-cname", f"{exchange} 는 CNAME", rec)
        if _target_is_ip(exchange, raw_tok):
            self.add("mx-exchange-ip", f"'{raw_tok}'", rec)
            return
        if names.is_under(exchange, self.apex) and not self.has_addr(exchange):
            self.add("mx-exchange-dangling", f"{exchange} 에 A/AAAA 없음", rec)

    # ---------------------------------------------------------------- TXT
    def check_txt(self, rec: Record) -> None:
        strings = rec.data.get("strings")
        if strings is None:
            return
        lengths = rec.data.get("lengths") or [len(s) for s in strings]
        for s, ln in zip(strings, lengths):
            if ln > 255:
                self.add("txt-string-too-long", f"{ln}옥텟: '{s[:30]}…'", rec)
        if strings and all(s == "" for s in strings):
            self.add("txt-empty-string", "-", rec)
        if rec.rtype == "SPF":
            self.add("mail-spf-type-deprecated", "타입 SPF(99)", rec)
        joined = "".join(strings)
        low = joined.lower()
        first = strings[0].lower() if strings else ""
        looks_spf = first.startswith("v=spf1")
        if looks_spf and first != "v=spf1" and not first.startswith("v=spf1 "):
            self.add("mail-spf-version-invalid", f"'{strings[0][:30]}'", rec)
        if not looks_spf and rec.rtype == "TXT":
            return
        if looks_spf and rec.owner != self.apex:
            self.add("mail-spf-not-apex", f"{rec.owner}", rec)
        self._check_spf_terms(rec, joined)

    def _check_spf_terms(self, rec: Record, joined: str) -> None:
        terms = joined.split()
        if not terms:
            return
        lookups = 0
        has_all = False
        modifiers: dict[str, int] = {}
        for term in terms[1:]:
            if "=" in term and term.split("=", 1)[0].lower() in ("redirect", "exp"):
                key = term.split("=", 1)[0].lower()
                modifiers[key] = modifiers.get(key, 0) + 1
                if key == "redirect":
                    lookups += 1
                continue
            if "=" in term and not term.startswith("+") and not term.startswith("-") \
                    and not term.startswith("~") and not term.startswith("?"):
                # 알 수 없는 수정자(name=value)는 RFC 7208 대로 무시
                continue
            qualifier = ""
            body = term
            if body[:1] in ("+", "-", "~", "?"):
                qualifier = body[0]
                body = body[1:]
            mech = body.split(":", 1)[0].split("/", 1)[0].lower()
            if mech not in SPF_MECHS:
                self.add("mail-spf-mechanism-unknown", f"'{term}'", rec)
                continue
            if mech == "all":
                has_all = True
                if qualifier in ("", "+"):
                    self.add("mail-spf-all-plus", f"'{term}'", rec)
            if mech in SPF_LOOKUP_MECHS:
                lookups += 1
            if mech == "ptr":
                self.add("mail-spf-ptr-deprecated", f"'{term}'", rec)
        for key, count in modifiers.items():
            if count > 1:
                self.add("mail-spf-modifier-duplicate", f"{key}= ×{count}", rec)
        if lookups > 10:
            self.add("mail-spf-lookups-over-10", f"조회 {lookups}회", rec)
        if not has_all and "redirect" not in modifiers:
            self.add("mail-spf-all-missing", "all 도 redirect 도 없다", rec)

    # ---------------------------------------------------------------- CAA
    def check_caa(self, rec: Record) -> None:
        d = rec.data
        if "flags" not in d:
            return
        flags = d["flags"]
        tag = d.get("tag", "")
        value = d.get("value", "")
        if flags not in (0, 128):
            self.add("caa-flags-invalid", f"flags {flags}", rec)
        known = tag.lower() in CAA_TAGS
        if not known:
            self.add("caa-tag-unknown", f"'{tag}'", rec)
            if flags & 128:
                self.add("caa-critical-unknown-tag", f"flags 128 · tag '{tag}'", rec)
        if tag != tag.lower():
            self.add("caa-tag-case", f"'{tag}' → '{tag.lower()}'", rec)
        if value == "":
            self.add("caa-value-empty", "-", rec)
        if rec.owner != self.apex:
            self.add("caa-nonapex", f"{rec.owner}", rec)
        if tag.lower() == "iodef" and value and not re.match(r"^(mailto:|https?://)", value, re.I):
            self.add("caa-iodef-scheme", f"'{value[:40]}'", rec)
        if not d.get("value_quoted", False):
            self.add("caa-value-unquoted", f"'{value[:30]}'", rec)

    # ---------------------------------------------------------------- SRV
    def check_srv(self, rec: Record) -> None:
        d = rec.data
        target = d.get("target")
        if target is None:
            return
        if rec.owner == self.apex:
            self.add("srv-at-apex", rec.owner, rec)
        else:
            labels = names.labels_of(rec.owner)
            apex_n = names.label_count(self.apex)
            rel = labels[:len(labels) - apex_n] if apex_n else labels
            ok = len(rel) >= 2 and rel[0].startswith(b"_") and rel[1].startswith(b"_")
            if not ok:
                self.add("srv-owner-format", f"{rec.owner} ( _service._proto.name 꼴이 아니다)", rec)
            else:
                proto = rel[1].decode("latin-1").lower()
                if proto not in SRV_PROTOS:
                    self.add("srv-proto-unknown", f"'{proto}'", rec)
        if target == ".":
            self.add("srv-target-root", "서비스 없음 표시", rec)
            return
        if self.is_cname(target):
            self.add("srv-target-cname", f"{target} 는 CNAME", rec)
        if names.is_under(target, self.apex) and not self.has_addr(target):
            self.add("srv-target-dangling", f"{target} 에 A/AAAA 없음", rec)

    # ---------------------------------------------------------------- PTR
    def check_ptr(self, rec: Record) -> None:
        target = rec.data.get("target")
        if target is None:
            return
        if not (rec.owner.endswith(".in-addr.arpa.") or rec.owner.endswith(".ip6.arpa.")):
            self.add("ptr-owner-not-arpa", rec.owner, rec)
        if rec.owner == self.apex:
            self.add("ptr-at-apex", rec.owner, rec)
        if self.is_cname(target):
            self.add("ptr-target-cname", f"{target} 는 CNAME", rec)
        if names.is_under(target, self.apex):
            if not self.recs_at(target):
                self.add("ptr-target-dangling", f"{target} 에 레코드 없음", rec)

    # ---------------------------------------------------------------- DNAME
    def check_dname(self, rec: Record) -> None:
        target = rec.data.get("target")
        if target is None:
            return
        if rec.owner == self.apex:
            self.add("dname-at-apex", rec.owner, rec)
        if self.is_cname(rec.owner):
            self.add("dname-cname-coexist", rec.owner, rec)
        if target == rec.owner or names.is_under(rec.owner, target):
            self.add("dname-target-self", f"{rec.owner} → {target}", rec)

    # ---------------------------------------------------------------- TTL RRset
    def check_ttl_rrsets(self) -> None:
        groups: dict[tuple, list[Record]] = {}
        for rec in self.zone.records:
            if rec.ttl is None:
                continue
            # RRSIG 는 덮는 타입마다 TTL 이 다를 수 있다(원래 RRset 의 TTL 을 따른다)
            extra = (rec.data.get("type_covered"),) if rec.rtype == "RRSIG" else ()
            groups.setdefault((rec.owner, rec.rtype, rec.cls) + extra, []).append(rec)
        for key, recs in groups.items():
            ttls = {r.ttl for r in recs}
            if len(ttls) > 1:
                first_diff = next(r for r in recs if r.ttl != recs[0].ttl)
                self.add("ttl-rrset-mixed", f"{key[0]} {key[1]}: TTL {sorted(ttls)}", first_diff)

    # ---------------------------------------------------------------- SOA
    def check_soa(self) -> None:
        soas = self.zone.of_type("SOA")
        if not soas:
            self.add("soa-missing", "SOA 없음", line=1)
            return
        if len(soas) > 1:
            self.add("soa-multiple", f"SOA {len(soas)}개", soas[1])
        if self.zone.records and self.zone.records[0].rtype != "SOA":
            self.add("soa-not-first", f"첫 레코드는 {self.zone.records[0].rtype}", soas[0])
        elif soas[0].line != self.zone.records[0].line:
            self.add("soa-not-first", "첫 레코드가 아니다", soas[0])
        for rec in soas:
            d = rec.data
            if rec.owner != self.apex:
                self.add("soa-not-apex", f"{rec.owner} ≠ {self.apex}", rec)
            mname = d.get("mname")
            rname = d.get("rname")
            if mname == ".":
                self.add("soa-mname-root", ".", rec)
            elif mname:
                if self.is_cname(mname):
                    self.add("soa-mname-cname", f"{mname} 는 CNAME", rec)
                elif names.is_under(mname, self.apex) and not self.has_addr(mname):
                    self.add("soa-mname-address-missing", f"{mname} 에 A/AAAA 없음", rec)
            if rname == ".":
                self.add("soa-rname-root", ".", rec)
            raw_names = rec.name_tokens
            if len(raw_names) >= 2 and "@" in raw_names[1]:
                self.add("soa-rname-at-sign", f"'{raw_names[1]}'", rec)
            serial = d.get("serial", 0)
            if serial == 0:
                self.add("soa-serial-zero", "0", rec)
            elif not _serial_date_shape_ok(serial):
                self.add("soa-serial-date-shape", f"serial {serial}", rec)
            refresh, retry, expire, minimum = (d.get("refresh", 0), d.get("retry", 0),
                                               d.get("expire", 0), d.get("minimum", 0))
            if refresh < retry:
                self.add("soa-refresh-lt-retry", f"refresh {refresh} < retry {retry}", rec)
            if expire <= retry:
                self.add("soa-expire-le-retry", f"expire {expire} ≤ retry {retry}", rec)
            if not (1200 <= refresh <= 43200):
                self.add("soa-refresh-range", f"refresh {refresh}", rec)
            if not (120 <= retry <= 3600):
                self.add("soa-retry-range", f"retry {retry}", rec)
            if not (604800 <= expire <= 2419200):
                self.add("soa-expire-range", f"expire {expire}", rec)
            if minimum == 0:
                self.add("soa-minimum-zero", "0", rec)
            if rec.ttl is not None and minimum > rec.ttl:
                self.add("soa-minimum-gt-ttl", f"minimum {minimum} > TTL {rec.ttl}", rec)

    # ---------------------------------------------------------------- NS
    def check_ns(self) -> None:
        apex_ns = self.by_owner_type.get((self.apex, "NS"), [])
        if not apex_ns:
            self.add("ns-apex-missing", f"{self.apex} 에 NS 없음", line=1, owner=self.apex)
        elif len(apex_ns) == 1:
            self.add("ns-apex-single", "apex NS 1개", apex_ns[0])
        for rec in self.zone.of_type("NS"):
            target = rec.data.get("target")
            if target is None:
                continue
            raw_tok = rec.name_tokens[0] if rec.name_tokens else target
            if target == ".":
                self.add("ns-target-root", ".", rec)
                continue
            if _target_is_ip(target, raw_tok):
                self.add("ns-target-ip", f"'{raw_tok}'", rec)
                continue
            if self.is_cname(target):
                self.add("ns-target-cname", f"{target} 는 CNAME", rec)
            if rec.owner == self.apex and names.is_under(target, self.apex) and not self.has_addr(target):
                self.add("ns-target-dangling", f"{target} 에 A/AAAA 없음", rec)

    # ---------------------------------------------------------------- 위임
    def check_delegation(self) -> None:
        cuts = sorted({r.owner for r in self.zone.of_type("NS")
                       if r.owner != self.apex and names.is_under(r.owner, self.apex)})
        if not cuts:
            return
        cut_set = set(cuts)
        # 레코드마다 가장 가까운 cut 조상을 찾아 배정한다 (cut 수 × 레코드 수 를 피한다)
        under: dict[str, list[Record]] = {c: [] for c in cuts}
        for rec in self.zone.records:
            ancs = names.ancestors_between(rec.owner, self.apex)
            for anc in ancs:
                if anc == rec.owner:
                    continue
                if anc in cut_set:
                    under[anc].append(rec)
                    break
        for cut in cuts:
            ns_recs = self.by_owner_type.get((cut, "NS"), [])
            if len(ns_recs) == 1:
                self.add("deleg-ns-single", f"{cut} 위임 NS 1개", ns_recs[0])
            # 중첩 cut — 이 cut 이 다른 cut 아래에 있나
            ancs = [a for a in names.ancestors_between(cut, self.apex) if a != cut and a in cut_set]
            if ancs:
                self.add("deleg-nested-cut", f"{ancs[0]} 아래 {cut} 에 NS", ns_recs[0])
                continue
            targets = {r.data.get("target") for r in ns_recs}
            for r in ns_recs:
                target = r.data.get("target")
                if target and names.is_strictly_under(target, cut):
                    if not self.has_addr(target):
                        self.add("deleg-glue-missing", f"{cut} → NS {target} 글루 없음", r)
            for rec in under[cut]:
                if rec.rtype in ("A", "AAAA") and rec.owner in targets:
                    continue  # 글루
                if rec.rtype == "NS":
                    # 더 아래의 cut 이면 그 cut 쪽에서 이미 nested-cut 으로 잡힌다
                    if rec.owner in cut_set:
                        continue
                    self.add("deleg-occluded-data", f"{cut} 아래 {rec.owner} NS", rec)
                elif rec.rtype in ("A", "AAAA"):
                    self.add("deleg-glue-unused", f"{rec.owner} 는 {cut} 의 NS 대상이 아니다", rec)
                else:
                    self.add("deleg-occluded-data", f"{cut} 아래 {rec.owner} {rec.rtype}", rec)
            for rec in self.recs_at(cut):
                if rec.rtype not in ("NS", "DS", "NSEC", "NSEC3", "RRSIG"):
                    self.add("deleg-occluded-data", f"{cut} {rec.rtype}", rec)

    # ---------------------------------------------------------------- CNAME
    def check_cname(self) -> None:
        cnames = self.zone.of_type("CNAME")
        target_of: dict[str, str] = {}
        for rec in cnames:
            target = rec.data.get("target")
            if target is None:
                continue
            target_of.setdefault(rec.owner, target)
            if rec.owner == self.apex:
                self.add("cname-at-apex", rec.owner, rec)
            others = [r for r in self.recs_at(rec.owner)
                      if r.rtype not in ("CNAME",) and r.rtype not in DNSSEC_ONLY_TYPES]
            if others:
                self.add("cname-coexist", f"{rec.owner} 에 {others[0].rtype} 도 있다", rec)
            if len(self.by_owner_type.get((rec.owner, "CNAME"), [])) > 1:
                self.add("cname-multiple", rec.owner, rec)
            raw_tok = rec.name_tokens[0] if rec.name_tokens else target
            if target == rec.owner:
                self.add("cname-self", f"{rec.owner} → {target}", rec)
            elif target == ".":
                self.add("cname-target-root", ".", rec)
            elif _target_is_ip(target, raw_tok):
                self.add("cname-target-ip", f"'{raw_tok}'", rec)
            elif names.is_under(target, self.apex):
                if self.is_cname(target):
                    self.add("cname-target-cname", f"{rec.owner} → {target}", rec)
                elif not self.recs_at(target):
                    self.add("cname-dangling", f"{rec.owner} → {target} (레코드 없음)", rec)
        # 순환·사슬 길이
        reported: set[str] = set()
        for start in target_of:
            seen: list[str] = []
            cur = start
            while cur in target_of:
                if cur in seen:
                    key = min(seen[seen.index(cur):])
                    if key not in reported:
                        reported.add(key)
                        rec = next(r for r in cnames if r.owner == cur)
                        self.add("cname-loop", " → ".join(seen[seen.index(cur):] + [cur]), rec)
                    break
                seen.append(cur)
                cur = target_of[cur]
            hops = len(seen)
            if hops > 3 and start not in reported:
                reported.add(start)
                rec = next(r for r in cnames if r.owner == start)
                self.add("cname-chain-long", f"{hops}칸: {' → '.join(seen)}", rec)

    # ---------------------------------------------------------------- 메일
    def check_mail(self) -> None:
        apex = self.apex
        apex_txts = [r for r in self.recs_at(apex) if r.rtype == "TXT"]
        spf_recs = [r for r in apex_txts
                    if r.data.get("strings") and "".join(r.data["strings"]).lower().startswith("v=spf1")]
        if len(spf_recs) > 1:
            self.add("mail-spf-multiple", f"apex SPF TXT {len(spf_recs)}개", spf_recs[1])
        dmarc_owner = "_dmarc." + apex if apex != "." else "_dmarc."
        dmarc_recs_at = self.recs_at(dmarc_owner)
        dmarc_cnames = [r for r in dmarc_recs_at if r.rtype == "CNAME"]
        for r in dmarc_cnames:
            self.add("mail-dmarc-cname", f"{dmarc_owner} CNAME", r)
        dmarc_txts = [r for r in dmarc_recs_at if r.rtype == "TXT"
                      and r.data.get("strings")
                      and "".join(r.data["strings"]).lower().startswith("v=dmarc1")]
        all_txts = [r for r in dmarc_recs_at if r.rtype == "TXT"]
        for r in all_txts:
            if r not in dmarc_txts:
                self.add("mail-dmarc-version-invalid",
                         f"'{(r.data.get('strings') or [''])[0][:30]}'", r)
        if len(dmarc_txts) > 1:
            self.add("mail-dmarc-multiple", f"{len(dmarc_txts)}개", dmarc_txts[1])
        for r in dmarc_txts:
            joined = "".join(r.data.get("strings") or [])
            tags: dict[str, str] = {}
            for part in joined.split(";"):
                part = part.strip()
                if "=" in part:
                    k, v = part.split("=", 1)
                    tags[k.strip().lower()] = v.strip()
            policy = tags.get("p")
            if policy is None or policy.lower() not in ("none", "quarantine", "reject"):
                self.add("mail-dmarc-policy-invalid", f"p={policy!r}", r)
            if "pct" in tags:
                pct = tags["pct"]
                if not pct.isdigit() or not (0 <= int(pct) <= 100):
                    self.add("mail-dmarc-pct-invalid", f"pct={pct}", r)
            if "rua" in tags:
                for uri in tags["rua"].split(","):
                    uri = uri.strip()
                    if not uri:
                        continue
                    if not re.match(r"^mailto:[^@\s]+@[^@\s]+", uri, re.I):
                        self.add("mail-dmarc-rua-invalid", f"'{uri[:40]}'", r)
        has_apex_mx = bool(self.by_owner_type.get((apex, "MX"), []))
        if has_apex_mx:
            if not spf_recs:
                self.add("mail-mx-without-spf", f"{apex} 에 MX 는 있고 SPF 없음", line=1, owner=apex)
            if not dmarc_txts:
                self.add("mail-mx-without-dmarc", f"MX 는 있고 {dmarc_owner} TXT 없음",
                         line=1, owner=apex)

    # ---------------------------------------------------------------- DNSSEC
    def check_ds(self, rec: Record) -> None:
        d = rec.data
        if "digest" not in d:
            return
        digest = d["digest"]
        dtype = d.get("digest_type", 0)
        expected = DS_DIGEST_LENGTHS.get(dtype)
        if expected is None:
            self.add("ds-digest-type-unknown", f"digest type {dtype}", rec)
        else:
            if len(digest) != expected:
                self.add("ds-digest-length", f"type {dtype}: {len(digest)}자 (기대 {expected})", rec)
            if dtype == 1:
                self.add("ds-digest-sha1", "SHA-1 digest", rec)
        if not re.fullmatch(r"[0-9a-fA-F]+", digest or ""):
            self.add("ds-digest-hex", f"'{digest[:30]}'", rec)
        elif any(c in "ABCDEF" for c in digest):
            self.add("ds-digest-uppercase", f"'{digest[:16]}…'", rec)
        alg = d.get("alg", 0)
        if alg not in DNSSEC_ALGS:
            self.add("ds-alg-unknown", f"algorithm {alg}", rec)
        if rec.rtype == "DS":
            if rec.owner == self.apex:
                self.add("ds-at-apex", f"{rec.owner} 의 DS", rec)
            elif not self.by_owner_type.get((rec.owner, "NS"), []):
                self.add("ds-without-delegation", f"{rec.owner} 에 NS 없음", rec)

    def check_dnskey(self, rec: Record) -> None:
        d = rec.data
        if "key" not in d:
            return
        flags, proto, alg, key = d["flags"], d["protocol"], d["alg"], d["key"]
        if not (flags & 256):
            self.add("dnskey-zone-flag-missing", f"flags {flags}", rec)
        if proto != 3:
            self.add("dnskey-protocol", f"protocol {proto}", rec)
        if alg not in DNSSEC_ALGS:
            self.add("dnskey-alg-unknown", f"algorithm {alg}", rec)
        if not _b64_ok(key):
            self.add("dnskey-key-base64", f"'{key[:24]}…'", rec)
        elif alg in RSA_ALGS:
            bits = _rsa_bits(key)
            if bits is not None and bits < 1024:
                self.add("dnskey-rsa-small", f"RSA {bits}비트", rec)
        if rec.owner != self.apex:
            self.add("dnskey-at-nonapex", rec.owner, rec)
        if flags & 128:
            self.add("dnskey-revoked", f"flags {flags}", rec)

    def check_rrsig(self, rec: Record) -> None:
        d = rec.data
        if "signature" not in d:
            return
        exp_txt, inc_txt = d["expiration"], d["inception"]
        exp = _parse_sig_time(exp_txt)
        inc = _parse_sig_time(inc_txt)
        if exp is None or inc is None:
            self.add("rrsig-time-format", f"expiration '{exp_txt}' · inception '{inc_txt}'", rec)
        else:
            if exp < self.now:
                self.add("rrsig-expired", f"expiration {exp_txt}", rec)
            if inc > self.now:
                self.add("rrsig-inception-future", f"inception {inc_txt}", rec)
            if exp <= inc:
                self.add("rrsig-window-invalid", f"{inc_txt} ~ {exp_txt}", rec)
            elif (exp - inc).days > 90:
                self.add("rrsig-validity-long", f"{(exp - inc).days}일", rec)
        labels = d.get("labels", 0)
        if labels > names.label_count(rec.owner):
            self.add("rrsig-labels", f"labels {labels} > {names.label_count(rec.owner)}", rec)
        signer = d.get("signer")
        if signer and signer != self.apex:
            self.add("rrsig-signer", f"signer {signer} ≠ {self.apex}", rec)
        if rec.ttl is not None and d.get("orig_ttl", 0) < rec.ttl:
            self.add("rrsig-orig-ttl", f"original TTL {d.get('orig_ttl')} < TTL {rec.ttl}", rec)
        if d.get("alg", 0) not in DNSSEC_ALGS:
            self.add("rrsig-alg-unknown", f"algorithm {d.get('alg')}", rec)
        if not _b64_ok(d.get("signature", "")):
            self.add("rrsig-sig-base64", f"'{(d.get('signature') or '')[:24]}…'", rec)

    def check_dnssec(self) -> None:
        rrsigs = self.zone.of_type("RRSIG")
        if rrsigs and not self.zone.of_type("DNSKEY"):
            self.add("rrsig-no-dnskey", f"RRSIG {len(rrsigs)}개 · DNSKEY 없음", rrsigs[0])

    def check_nsec3param(self, rec: Record) -> None:
        d = rec.data
        if "iterations" not in d:
            return
        if d["iterations"] > 100:
            self.add("nsec3param-iterations", f"iterations {d['iterations']}", rec)
        if d["flags"] not in (0, 1):
            self.add("nsec3param-flags", f"flags {d['flags']}", rec)
        salt = d.get("salt", "")
        if salt != "-" and not (re.fullmatch(r"[0-9a-fA-F]+", salt) and len(salt) % 2 == 0):
            self.add("nsec3param-salt", f"salt '{salt}'", rec)
        if d.get("hash_alg") != 1:
            self.add("nsec3param-hash-alg", f"hash algorithm {d.get('hash_alg')}", rec)
        if rec.owner != self.apex:
            self.add("nsec3param-at-nonapex", rec.owner, rec)

    # ---------------------------------------------------------------- 중복·미검사
    def check_hygiene(self) -> None:
        seen: dict[tuple[str, str, str], list[Record]] = {}
        for rec in self.zone.records:
            seen.setdefault((rec.owner, rec.rtype, rec.rdata_text), []).append(rec)
        for key, recs in seen.items():
            if len(recs) > 1:
                self.add("hygiene-dup-record", f"{key[0]} {key[1]} ×{len(recs)}", recs[1])
        unchecked: dict[str, int] = {}
        for rec in self.zone.records:
            if not rec.checked:
                unchecked[rec.rtype] = unchecked.get(rec.rtype, 0) + 1
        for rtype, count in sorted(unchecked.items()):
            self.add("hygiene-unchecked-type", f"{rtype} — {count}개", line=1)


def lint_zone(zone: Zone, now: datetime | None = None) -> list[Finding]:
    return Linter(zone, now=now).run()
