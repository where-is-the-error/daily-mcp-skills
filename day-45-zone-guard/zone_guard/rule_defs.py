"""zone-guard 규칙 정의 — DNS 마스터 존 파일(RFC 1035)을 내보내기 전에 읽는 규칙들.

영역(area): file · syntax · name · ttl · soa · ns · deleg · cname · addr · mx ·
txt · caa · srv · ptr · dnssec · hygiene
심각도: block(막음) · warn(주의) · note(참고) · hold(확인 — 판정하지 않음)
"""

from __future__ import annotations

from dataclasses import dataclass

BLOCK, WARN, NOTE, HOLD = "block", "warn", "note", "hold"
SEVERITY_LABEL = {BLOCK: "막음", WARN: "주의", NOTE: "참고", HOLD: "확인"}
SEVERITY_ORDER = (BLOCK, WARN, NOTE, HOLD)

AREA_ORDER = [
    "file", "syntax", "name", "ttl", "soa", "ns", "deleg", "cname",
    "addr", "mx", "txt", "caa", "srv", "ptr", "dnssec", "hygiene",
]
AREA_TITLE = {
    "file": "파일·지시어",
    "syntax": "문법",
    "name": "이름",
    "ttl": "TTL",
    "soa": "SOA",
    "ns": "NS",
    "deleg": "위임·글루",
    "cname": "CNAME·DNAME",
    "addr": "A·AAAA 주소",
    "mx": "MX",
    "txt": "TXT·SPF·DMARC",
    "caa": "CAA",
    "srv": "SRV",
    "ptr": "PTR",
    "dnssec": "DNSSEC",
    "hygiene": "중복·기타",
}


@dataclass(frozen=True)
class Rule:
    id: str
    area: str
    severity: str
    title: str
    fixable: bool = False


def _r(rule_id: str, area: str, severity: str, title: str, fixable: bool = False) -> Rule:
    return Rule(rule_id, area, severity, title, fixable)


_RULE_LIST = [
    # ------------------------------------------------------------------ file
    _r("file-empty", "file", BLOCK, "레코드가 하나도 없다 (0바이트·주석만)"),
    _r("file-include-hold", "file", HOLD, "$INCLUDE 가 있다 — 따라가지 않는다(확인 필요)"),
    _r("file-generate-hold", "file", HOLD, "$GENERATE 가 있다 — 펼치지 않는다(확인 필요)"),
    _r("file-origin-not-absolute", "file", WARN, "$ORIGIN 값이 절대 이름이 아니다(뒤 점 없음)"),
    _r("file-origin-invalid", "file", BLOCK, "$ORIGIN 이름이 도메인 이름 문법이 아니다"),
    _r("file-origin-arg-count", "file", BLOCK, "$ORIGIN 인자 수가 1개가 아니다"),
    _r("file-ttl-arg-count", "file", BLOCK, "$TTL 인자 수가 1개가 아니다"),
    _r("file-ttl-invalid", "file", BLOCK, "$TTL 값이 TTL 형식이 아니다"),
    _r("file-directive-unknown", "file", BLOCK, "모르는 $ 지시어다"),
    _r("file-ttl-redefined", "file", NOTE, "$TTL 이 파일 중간에 바뀐다"),
    _r("file-origin-redefined", "file", NOTE, "$ORIGIN 이 파일 중간에 바뀐다"),
    _r("file-no-ttl-directive", "file", NOTE, "$TTL 지시어가 없다 — 레코드마다 TTL 이 있어야 한다"),
    _r("file-no-origin-directive", "file", NOTE, "$ORIGIN 지시어가 없어 origin 인자·추정에 기댄다"),
    # ------------------------------------------------------------------ syntax
    _r("syntax-unterminated-quote", "syntax", BLOCK, "따옴표 문자열이 줄 안에서 닫히지 않았다"),
    _r("syntax-paren-unbalanced", "syntax", BLOCK, "여는 괄호 ( 가 파일 끝까지 닫히지 않았다"),
    _r("syntax-paren-nested", "syntax", BLOCK, "괄호 안에 괄호를 또 열었다"),
    _r("syntax-stray-close-paren", "syntax", BLOCK, "여지없이 닫는 괄호 ) 가 나왔다"),
    _r("syntax-owner-missing", "syntax", BLOCK, "들여쓰기 레코드인데 물려받을 앞 owner 가 없다"),
    _r("syntax-owner-name-invalid", "syntax", BLOCK, "owner 이름을 해석할 수 없다"),
    _r("syntax-type-unknown", "syntax", BLOCK, "레코드 타입을 모른다"),
    _r("syntax-type-case", "syntax", NOTE, "타입 표기가 소문자다 (정본 대문자)", True),
    _r("syntax-class-unknown", "syntax", BLOCK, "클래스가 IN·CH·HS 가 아니다"),
    _r("syntax-class-case", "syntax", NOTE, "클래스 표기가 소문자다 (정본 IN)", True),
    _r("syntax-rdata-missing", "syntax", BLOCK, "RDATA 가 없다"),
    _r("syntax-rdata-arity", "syntax", BLOCK, "RDATA 필드 수가 이 타입과 다르다"),
    _r("syntax-number-invalid", "syntax", BLOCK, "RDATA 숫자가 정수가 아니거나 범위를 벗어났다"),
    _r("syntax-ttl-token", "syntax", BLOCK, "레코드 TTL 토큰이 TTL 형식이 아니다"),
    # ------------------------------------------------------------------ name
    _r("name-label-too-long", "name", BLOCK, "라벨이 63옥텟을 넘는다"),
    _r("name-too-long", "name", BLOCK, "이름 전체가 253자를 넘는다 (와이어 255옥텟)"),
    _r("name-label-illegal-char", "name", WARN, "라벨에 호스트 이름에 못 쓰는 문자가 있다 (RFC 1123 · DNS 자체는 허용)"),
    _r("name-label-hyphen-edge", "name", WARN, "라벨이 - 로 시작하거나 끝난다 (RFC 1123)"),
    _r("name-uppercase", "name", NOTE, "이름에 대문자가 있다 (DNS 는 대소문자를 구분하지 않는다)", True),
    _r("name-empty-label", "name", BLOCK, "빈 라벨이 있다 (a..b)"),
    _r("name-wildcard-not-leftmost", "name", WARN, "* 가 왼쪽 라벨이 아니다 — 리터럴 문자로 취급된다"),
    _r("name-doubled-origin", "name", BLOCK, "상대 이름에 origin 이 한 번 더 붙는다 (뒤 점 빠짐)"),
    _r("name-out-of-zone", "name", BLOCK, "owner 가 이 존(origin) 밖이다"),
    _r("name-underscore-as-host", "name", WARN, "호스트 이름 자리에 밑줄(_)이 있다"),
    # ------------------------------------------------------------------ ttl
    _r("ttl-missing-no-default", "ttl", WARN, "TTL 도 없고 $TTL 도 없다 — SOA minimum 에 기대게 된다"),
    _r("ttl-implicit-inherit", "ttl", NOTE, "TTL 을 안 적어 직전 레코드 TTL 을 물려받는다"),
    _r("ttl-rrset-mixed", "ttl", WARN, "같은 이름·타입(RRset) 안에서 TTL 이 다르다"),
    _r("ttl-zero", "ttl", WARN, "TTL 이 0이다 — 캐시하지 않는다"),
    _r("ttl-too-low", "ttl", WARN, "TTL 이 30초보다 짧다 (정책)"),
    _r("ttl-too-high", "ttl", WARN, "TTL 이 일주일(604800)보다 길다 (정책)"),
    _r("ttl-unit-format", "ttl", NOTE, "TTL 이 1h30m 같은 단위 표기다 (초 숫자로 정규화)", True),
    _r("ttl-overflow", "ttl", BLOCK, "TTL 이 2^31-1 을 넘는다"),
    # ------------------------------------------------------------------ soa
    _r("soa-missing", "soa", BLOCK, "SOA 레코드가 없다"),
    _r("soa-multiple", "soa", BLOCK, "SOA 레코드가 둘 이상이다"),
    _r("soa-not-apex", "soa", BLOCK, "SOA owner 가 존의 apex(origin)가 아니다"),
    _r("soa-not-first", "soa", WARN, "SOA 가 존의 첫 레코드가 아니다"),
    _r("soa-mname-root", "soa", BLOCK, "SOA MNAME 이 루트(.)다"),
    _r("soa-mname-address-missing", "soa", WARN, "존 안 SOA MNAME 에 A/AAAA 가 없다"),
    _r("soa-mname-cname", "soa", BLOCK, "SOA MNAME 이 CNAME 을 가리킨다"),
    _r("soa-rname-root", "soa", BLOCK, "SOA RNAME 이 루트(.)다"),
    _r("soa-rname-at-sign", "soa", BLOCK, "SOA RNAME 에 @ 가 있다 — 점 표기의 메일 주소여야 한다"),
    _r("soa-serial-zero", "soa", WARN, "SOA serial 이 0이다"),
    _r("soa-serial-date-shape", "soa", WARN, "SOA serial 이 YYYYMMDDnn 모양인데 날짜가 성립하지 않는다"),
    _r("soa-refresh-lt-retry", "soa", WARN, "SOA refresh 가 retry 보다 짧다 (RFC 1912: retry < refresh)"),
    _r("soa-expire-le-retry", "soa", BLOCK, "SOA expire 가 retry 이하다 — 재시도 전에 존이 만료된다"),
    _r("soa-refresh-range", "soa", WARN, "SOA refresh 가 1200~43200 밖이다 (RFC 1912)"),
    _r("soa-retry-range", "soa", WARN, "SOA retry 가 120~3600 밖이다 (RFC 1912)"),
    _r("soa-expire-range", "soa", WARN, "SOA expire 가 604800~2419200 밖이다 (RFC 1912)"),
    _r("soa-minimum-zero", "soa", WARN, "SOA minimum(음성 캐시 TTL)이 0이다"),
    _r("soa-minimum-gt-ttl", "soa", NOTE, "SOA minimum 이 SOA 레코드 TTL 보다 크다"),
    # ------------------------------------------------------------------ ns
    _r("ns-apex-missing", "ns", BLOCK, "apex 에 NS 레코드가 없다"),
    _r("ns-apex-single", "ns", WARN, "apex NS 가 하나뿐이다 (RFC 2182 는 둘 이상)"),
    _r("ns-target-root", "ns", BLOCK, "NS 대상이 루트(.)다"),
    _r("ns-target-ip", "ns", BLOCK, "NS 대상이 도메인 이름이 아니라 IP 리터럴이다"),
    _r("ns-target-cname", "ns", BLOCK, "NS 대상이 CNAME 이다 (RFC 2181)"),
    _r("ns-target-dangling", "ns", WARN, "존 안 NS 대상에 A/AAAA 가 없다"),
    # ------------------------------------------------------------------ deleg
    _r("deleg-ns-single", "deleg", WARN, "위임(delegation) NS 가 하나뿐이다"),
    _r("deleg-glue-missing", "deleg", BLOCK, "존 안(in-bailiwick) 위임 NS 대상의 글루 A/AAAA 가 없다"),
    _r("deleg-glue-unused", "deleg", NOTE, "zone cut 아래에 NS 가 가리키지 않는 주소 레코드(추가 글루)가 있다"),
    _r("deleg-occluded-data", "deleg", WARN, "zone cut 아래 데이터는 부모 존에서 가려진다(occluded)"),
    _r("deleg-nested-cut", "deleg", BLOCK, "zone cut 아래에 또 zone cut(NS) 이 있다"),
    # ------------------------------------------------------------------ cname
    _r("cname-at-apex", "cname", BLOCK, "apex 가 CNAME 이다 (RFC 1034 — SOA/NS 와 공존 불가)"),
    _r("cname-coexist", "cname", BLOCK, "CNAME 과 다른 타입이 같은 이름에 있다 (DNSSEC 제외)"),
    _r("cname-multiple", "cname", BLOCK, "같은 이름에 CNAME 이 둘 이상이다"),
    _r("cname-self", "cname", BLOCK, "CNAME 이 자기 자신을 가리킨다"),
    _r("cname-loop", "cname", BLOCK, "CNAME 사슬에 순환이 있다"),
    _r("cname-chain-long", "cname", WARN, "CNAME 사슬이 3칸을 넘는다"),
    _r("cname-dangling", "cname", WARN, "존 안 CNAME 대상에 아무 레코드도 없다"),
    _r("cname-target-cname", "cname", NOTE, "존 안 CNAME 대상이 다시 CNAME 이다 (사슬)"),
    _r("cname-target-root", "cname", BLOCK, "CNAME 대상이 루트(.)다"),
    _r("cname-target-ip", "cname", BLOCK, "CNAME 대상이 IP 리터럴이다"),
    _r("dname-at-apex", "cname", WARN, "apex 에 DNAME 이 있다 (NS/SOA 와 함께 서기 어렵다)"),
    _r("dname-cname-coexist", "cname", BLOCK, "같은 이름에 DNAME 과 CNAME 이 함께 있다 (RFC 6672)"),
    _r("dname-target-self", "cname", BLOCK, "DNAME 이 자기 자신·자기 조상으로 향한다"),
    # ------------------------------------------------------------------ addr
    _r("addr-ipv4-invalid", "addr", BLOCK, "A 레코드가 IPv4 주소 문법이 아니다"),
    _r("addr-ipv4-leading-zero", "addr", BLOCK, "IPv4 옥텟에 앞자리 0 이 있다 (8진수로 읽힐 수 있다)"),
    _r("addr-ipv6-invalid", "addr", BLOCK, "AAAA 레코드가 IPv6 주소 문법이 아니다"),
    _r("addr-family-mismatch", "addr", BLOCK, "A 에 IPv6, AAAA 에 IPv4 가 들어 있다"),
    _r("addr-ipv6-mapped", "addr", WARN, "AAAA 에 IPv4-mapped 주소(::ffff:a.b.c.d)다"),
    _r("addr-private", "addr", WARN, "사설 주소다 (RFC 1918 · ULA fc00::/7)"),
    _r("addr-loopback", "addr", WARN, "루프백 주소다 (127/8 · ::1)"),
    _r("addr-linklocal", "addr", WARN, "링크 로컬 주소다 (169.254/16 · fe80::/10)"),
    _r("addr-cgnat", "addr", WARN, "CGNAT 주소다 (100.64/10)"),
    _r("addr-unspecified", "addr", WARN, "미지정 주소다 (0.0.0.0 · ::)"),
    _r("addr-multicast", "addr", WARN, "멀티캐스트 주소다"),
    _r("addr-broadcast", "addr", WARN, "브로드캐스트 주소다 (255.255.255.255)"),
    _r("addr-ipv6-noncanonical", "addr", NOTE, "IPv6 표기가 정본(RFC 5952)이 아니다", True),
    # ------------------------------------------------------------------ mx
    _r("mx-null-pref", "mx", WARN, "null MX(.) 인데 preference 가 0 이 아니다 (RFC 7505)"),
    _r("mx-null-mixed", "mx", BLOCK, "null MX(.) 와 다른 MX 가 함께 있다 (RFC 7505)"),
    _r("mx-exchange-cname", "mx", BLOCK, "MX 대상이 CNAME 이다 (RFC 2181)"),
    _r("mx-exchange-ip", "mx", BLOCK, "MX 대상이 IP 리터럴이다"),
    _r("mx-exchange-dangling", "mx", WARN, "존 안 MX 대상에 A/AAAA 가 없다"),
    # ------------------------------------------------------------------ txt / mail
    _r("txt-string-too-long", "txt", BLOCK, "TXT 한 문자열이 255옥텟을 넘는다 (RFC 1035)"),
    _r("txt-empty-string", "txt", WARN, "TXT 레코드의 문자열이 전부 비어 있다"),
    _r("mail-spf-multiple", "txt", BLOCK, "apex 에 SPF(v=spf1) TXT 가 둘 이상이다 (RFC 7208)"),
    _r("mail-spf-not-apex", "txt", WARN, "v=spf1 TXT 가 apex 가 아닌 이름에 있다"),
    _r("mail-spf-type-deprecated", "txt", WARN, "타입 SPF(99) 레코드는 폐기됐다 (RFC 7208)"),
    _r("mail-spf-version-invalid", "txt", BLOCK, "SPF 버전 표기가 v=spf1 이 아니다"),
    _r("mail-spf-all-missing", "txt", WARN, "SPF 에 all 메커니즘이 없다"),
    _r("mail-spf-all-plus", "txt", BLOCK, "SPF 에 +all 이 있다 — 모든 발신자를 허용한다"),
    _r("mail-spf-lookups-over-10", "txt", BLOCK, "SPF DNS 조회가 10회를 넘는다 (RFC 7208 permerror)"),
    _r("mail-spf-mechanism-unknown", "txt", BLOCK, "SPF 에 모르는 메커니즘·구문이 있다"),
    _r("mail-spf-modifier-duplicate", "txt", WARN, "SPF 수정자(redirect=·exp=)가 두 번 이상이다"),
    _r("mail-spf-ptr-deprecated", "txt", WARN, "SPF 에 ptr 메커니즘이 있다 (RFC 7208 폐기)"),
    _r("mail-mx-without-spf", "txt", WARN, "MX 가 있는데 apex 에 SPF TXT 가 없다"),
    _r("mail-mx-without-dmarc", "txt", WARN, "MX 가 있는데 _dmarc TXT 가 없다"),
    _r("mail-dmarc-cname", "txt", BLOCK, "_dmarc 가 CNAME 이다 (DMARC 는 TXT 를 찾는다)"),
    _r("mail-dmarc-multiple", "txt", BLOCK, "_dmarc TXT 가 둘 이상이다"),
    _r("mail-dmarc-version-invalid", "txt", BLOCK, "_dmarc TXT 가 v=DMARC1 로 시작하지 않는다"),
    _r("mail-dmarc-policy-invalid", "txt", BLOCK, "DMARC p= 가 none/quarantine/reject 가 아니다"),
    _r("mail-dmarc-pct-invalid", "txt", WARN, "DMARC pct= 가 0~100 정수가 아니다"),
    _r("mail-dmarc-rua-invalid", "txt", WARN, "DMARC rua= 값이 mailto: 주소가 아니다"),
    # ------------------------------------------------------------------ caa
    _r("caa-flags-invalid", "caa", BLOCK, "CAA flags 가 0 또는 128 이 아니다 (RFC 8659)"),
    _r("caa-tag-unknown", "caa", WARN, "CAA tag 가 알려진 것(issue·issuewild·iodef·issuemail…)이 아니다"),
    _r("caa-tag-case", "caa", NOTE, "CAA tag 가 소문자가 아니다", True),
    _r("caa-value-empty", "caa", WARN, "CAA 값이 비어 있다"),
    _r("caa-nonapex", "caa", WARN, "apex 가 아닌 CAA 는 쓰이지 않는다 (RFC 8659)"),
    _r("caa-iodef-scheme", "caa", WARN, "CAA iodef 값이 mailto:·http(s): 로 시작하지 않는다"),
    _r("caa-critical-unknown-tag", "caa", BLOCK, "critical(128) CAA 인데 tag 를 모른다 — CA 가 발급을 거부한다"),
    _r("caa-value-unquoted", "caa", NOTE, "CAA 값을 따옴표 없이 썼다 (정본은 따옴표 표기)", True),
    # ------------------------------------------------------------------ srv
    _r("srv-owner-format", "srv", WARN, "SRV owner 가 _service._proto.name 꼴이 아니다 (RFC 2782)"),
    _r("srv-proto-unknown", "srv", WARN, "SRV proto 라벨이 _tcp·_udp·_tls·_sctp 등이 아니다"),
    _r("srv-target-cname", "srv", BLOCK, "SRV 대상이 CNAME 이다 (RFC 2782)"),
    _r("srv-target-dangling", "srv", WARN, "존 안 SRV 대상에 A/AAAA 가 없다"),
    _r("srv-at-apex", "srv", WARN, "SRV 가 apex 에 있다 — _service._proto.name 아래여야 한다"),
    _r("srv-target-root", "srv", NOTE, "SRV 대상이 루트(.) — 서비스 없음 표시 (RFC 2782)"),
    # ------------------------------------------------------------------ ptr
    _r("ptr-owner-not-arpa", "ptr", WARN, "PTR owner 가 .in-addr.arpa·.ip6.arpa 아래가 아니다"),
    _r("ptr-target-cname", "ptr", WARN, "PTR 대상이 CNAME 이다"),
    _r("ptr-target-dangling", "ptr", WARN, "존 안 PTR 대상에 레코드가 없다"),
    _r("ptr-at-apex", "ptr", WARN, "apex 에 PTR 이 있다"),
    # ------------------------------------------------------------------ dnssec
    _r("ds-digest-type-unknown", "dnssec", BLOCK, "DS digest type 이 알려진 값(1·2·3·4)이 아니다"),
    _r("ds-digest-length", "dnssec", BLOCK, "DS digest 길이가 그 타입과 다르다"),
    _r("ds-digest-sha1", "dnssec", WARN, "DS digest 가 SHA-1(1) 이다 (약함)"),
    _r("ds-digest-hex", "dnssec", BLOCK, "DS digest 가 16진수가 아니다"),
    _r("ds-digest-uppercase", "dnssec", NOTE, "DS digest 에 대문자 16진수가 있다", True),
    _r("ds-alg-unknown", "dnssec", WARN, "DS 알고리즘 번호가 알려진 DNSSEC 알고리즘이 아니다"),
    _r("ds-at-apex", "dnssec", WARN, "apex 의 DS 는 부모 존 소관이다"),
    _r("ds-without-delegation", "dnssec", BLOCK, "DS 가 있는데 그 이름에 위임 NS 가 없다"),
    _r("dnskey-zone-flag-missing", "dnssec", BLOCK, "DNSKEY flags 에 ZONE bit(256)이 없다"),
    _r("dnskey-protocol", "dnssec", BLOCK, "DNSKEY protocol 이 3 이 아니다 (RFC 4034)"),
    _r("dnskey-alg-unknown", "dnssec", WARN, "DNSKEY 알고리즘 번호가 알려진 DNSSEC 알고리즘이 아니다"),
    _r("dnskey-key-base64", "dnssec", BLOCK, "DNSKEY 공개키가 base64 가 아니다"),
    _r("dnskey-at-nonapex", "dnssec", BLOCK, "DNSKEY 가 apex 가 아닌 이름에 있다"),
    _r("dnskey-rsa-small", "dnssec", WARN, "RSA DNSKEY 가 1024비트보다 작다"),
    _r("dnskey-revoked", "dnssec", NOTE, "DNSKEY 에 REVOKE bit(128) 이 서 있다"),
    _r("rrsig-time-format", "dnssec", BLOCK, "RRSIG 시각이 YYYYMMDDHHmmSS 14자리가 아니다"),
    _r("rrsig-expired", "dnssec", WARN, "RRSIG 가 기준 시각에 이미 만료됐다"),
    _r("rrsig-inception-future", "dnssec", WARN, "RRSIG 유효 시작(inception)이 기준 시각보다 미래다"),
    _r("rrsig-window-invalid", "dnssec", BLOCK, "RRSIG expiration 이 inception 보다 뒤가 아니다"),
    _r("rrsig-validity-long", "dnssec", WARN, "RRSIG 유효 기간이 90일을 넘는다"),
    _r("rrsig-labels", "dnssec", BLOCK, "RRSIG labels 가 owner 라벨 수보다 크다"),
    _r("rrsig-signer", "dnssec", WARN, "RRSIG signer 가 이 존의 apex 가 아니다"),
    _r("rrsig-orig-ttl", "dnssec", WARN, "RRSIG original TTL 이 레코드 TTL 보다 작다"),
    _r("rrsig-alg-unknown", "dnssec", WARN, "RRSIG 알고리즘 번호가 알려진 값이 아니다"),
    _r("rrsig-sig-base64", "dnssec", BLOCK, "RRSIG 서명이 base64 가 아니다"),
    _r("rrsig-no-dnskey", "dnssec", WARN, "RRSIG 가 있는데 존에 DNSKEY 가 없다"),
    _r("nsec3param-iterations", "dnssec", WARN, "NSEC3PARAM iterations 가 100 을 넘는다 (RFC 9276)"),
    _r("nsec3param-flags", "dnssec", BLOCK, "NSEC3PARAM flags 가 0 또는 1 이 아니다"),
    _r("nsec3param-salt", "dnssec", BLOCK, "NSEC3PARAM salt 가 16진수가 아니거나 길이가 홀수다"),
    _r("nsec3param-hash-alg", "dnssec", WARN, "NSEC3PARAM hash algorithm 이 1(SHA-1) 이 아니다"),
    _r("nsec3param-at-nonapex", "dnssec", BLOCK, "NSEC3PARAM 이 apex 가 아닌 이름에 있다"),
    # ------------------------------------------------------------------ hygiene
    _r("hygiene-dup-record", "hygiene", WARN, "같은 owner·타입·RDATA 레코드가 겹친다", True),
    _r("hygiene-unchecked-type", "hygiene", NOTE, "이 타입은 구조만 읽고 규칙으로 판정하지 않는다"),
]

RULES: dict[str, Rule] = {rule.id: rule for rule in _RULE_LIST}

# 같은 id 가 두 번 있으면 여기서 걸린다
assert len(RULES) == len(_RULE_LIST), "중복 규칙 id"
for _rule in _RULE_LIST:
    assert _rule.area in AREA_ORDER, _rule
    assert _rule.severity in SEVERITY_ORDER, _rule

RULE_COUNT = len(RULES)


def counts_by_severity() -> dict[str, int]:
    out = {s: 0 for s in SEVERITY_ORDER}
    for rule in RULES.values():
        out[rule.severity] += 1
    return out


def counts_by_area() -> dict[str, int]:
    out = {a: 0 for a in AREA_ORDER}
    for rule in RULES.values():
        out[rule.area] += 1
    return out
