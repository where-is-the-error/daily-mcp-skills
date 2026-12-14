"""규칙 카탈로그 — 무엇을, 왜, 어떻게 고치는지.

점수는 **막음 10 · 주의 3 · 참고 0** 만큼 뺀다. 참고는 읽을 거리이지 걸린 것이 아니다.
판정은 막음이 하나라도 있으면 `보류`, 주의만 있으면 `주의`, 둘 다 없으면 `통과`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

AREA_TITLE = {
    "spf": "SPF — 보내는 서버를 이 도메인으로 인정하는가",
    "dmarc": "DMARC — 인증이 실패했을 때 받는 쪽이 무엇을 하는가",
    "dkim": "DKIM — 서명이 가리키는 키가 살아 있는가",
    "mx": "MX — 이 도메인이 메일을 받을 수 있는가",
    "message": "메일 — 이 한 통이 어떤 모양인가",
    "address": "주소 — 받는 사람·보내는 사람 주소가 쓸 만한가",
    "lookalike": "변형 도메인 — 이 도메인을 사칭할 수 있는가",
    "alignment": "정렬 — 세 개의 도메인이 같은 곳을 가리키는가",
}

AREA_ORDER = list(AREA_TITLE)


@dataclass(frozen=True)
class Rule:
    rule: str
    area: str
    severity: str
    title: str
    why: str
    fix: str
    ok: str = ""


def _r(rule: str, area: str, severity: str, title: str, why: str, fix: str, ok: str = "") -> Rule:
    return Rule(rule, area, severity, title, why, fix, ok)


_RULES: tuple[Rule, ...] = (
    # ------------------------------------------------------------------ SPF
    _r("spf-missing", "spf", "block",
       "SPF 레코드가 없다",
       "받는 쪽은 이 도메인을 보낸 서버 목록으로 확인할 방법이 없어, From 도메인을 그대로 믿고 "
       "아무 서버나 통과시킨다. DMARC 의 SPF 정렬도 설 수 없다.",
       "`도메인 TXT` 에 `v=spf1 include:<메일을 보내는 서비스> -all` 한 줄을 넣는다. 보내는 곳이 "
       "하나도 없으면 `v=spf1 -all`.",
       "TXT 에 v=spf1 레코드가 정확히 한 개."),
    _r("spf-multiple", "spf", "block",
       "SPF 레코드가 두 개 이상이다 — 둘 다 무시된다",
       "RFC 7208 은 v=spf1 로 시작하는 TXT 가 둘 이상이면 PermError 로 정한다. 즉 내용이 아무리 "
       "좋아도 SPF 가 없는 것과 같고, DMARC 정렬도 실패한다.",
       "TXT 두 개를 하나로 합친다. 같은 이름에 검증용 TXT(예: `google-site-verification=`)가 "
       "섞여 있으면 그것과 SPF 를 각각 다른 TXT 로 두는 것은 괜찮다 — v=spf1 이 두 개인 것만 문제.",
       "v=spf1 로 시작하는 TXT 가 한 개."),
    _r("spf-syntax", "spf", "block",
       "SPF 문법을 읽을 수 없다",
       "모르는 메커니즘·잘못된 CIDR·잘못된 qualifier 는 받는 쪽에서 PermError 가 되고, 그 순간 "
       "SPF 판정 없이 DMARC 는 DKIM 한 갈래에만 기댄다.",
       "`send-guard spf <도메인>` 이 짚은 항을 고친다. `ip4:1.2.3.4/33`, `include :`, `~ all` "
       "처럼 띄어쓰기·범위를 확인.",
       "모든 항이 RFC 7208 문법에 맞는다."),
    _r("spf-all-missing", "spf", "block",
       "`all` 이 없다 — 아무 판정도 하지 않는다",
       "`all` 이 없으면 어떤 서버가 와도 기본값은 neutral 이다. 받는 쪽은 '모르겠다'로 읽고 "
       "DMARC 정렬 실패로 넘어간다.",
       "마지막 항에 `-all`(권장) 또는 `~all` 을 넣는다.",
       "마지막 항이 all."),
    _r("spf-all-neutral", "spf", "warn",
       "`?all` — 보내는 서버를 세지 않는다",
       "`?all` 은 '모르면 통과'다. 목록에 없는 서버도 neutral 로 남아 SPF 는 아무것도 막지 못한다.",
       "`?all` → `-all`. 테스트 중이면 `~all` 로 두되 DMARC 는 `p=none` 으로 두고 로그를 본다.",
       "마지막 항이 -all."),
    _r("spf-all-softfail", "spf", "warn",
       "`~all` — 틀린 서버도 스팸함까지 간다",
       "softfail 는 '아마 아닐 것'이다. 받는 쪽은 버리지 않고 스팸으로 넣거나 그대로 넣기도 한다. "
       "사칭을 막으려면 reject(-all)여야 한다.",
       "모든 발송 서버가 목록에 있고 2주 로그가 깨끗하면 `~all` → `-all`.",
       "마지막 항이 -all."),
    _r("spf-lookup-over", "spf", "block",
       "SPF 조회가 10번을 넘는다 — PermError",
       "include·a·mx·ptr·exists 는 DNS 조회로 센다. 합이 10 을 넘으면 받는 쪽은 PermError 로 "
       "정하고, 기록이 좋아도 SPF 는 없는 것과 같아진다.",
       "겹치는 include 를 지우고, 바꿀 수 없는 include 는 그 서비스의 netblock(ip4)으로 펴서 "
       "넣는다(flattening). 펴면 그 서비스가 IP 를 바꿀 때 직접 갱신해야 한다.",
       "조회 합계 10 이하."),
    _r("spf-void-lookups", "spf", "warn",
       "빈 응답 조회가 3번 이상이다",
       "없는 이름을 묻는 조회(void lookup)는 2번까지다. 3번이면 PermError. include 대상이 "
       "오타이거나 이미 사라진 서비스일 때 이렇게 된다.",
       "`send-guard spf` 가 짚은 include·a·mx 이름을 확인하고 없어진 것은 지운다.",
       "void 조회 2 이하."),
    _r("spf-include-missing", "spf", "block",
       "include 대상에 SPF 가 없다 — 그 자리에서 PermError",
       "`include:` 는 대상 도메인의 SPF 를 읽어 이어 붙인다. 대상에 v=spf1 이 없으면 PermError 로 "
       "끝나고 뒤의 항은 평가되지 않는다.",
       "include 이름의 오타를 고치거나, 그 서비스의 실제 SPF 도메인을 확인한다. `include:_spf."
       "example.com` 처럼 밑줄 이름을 자주 틀린다.",
       "모든 include 대상이 v=spf1 을 갖는다."),
    _r("spf-include-loop", "spf", "block",
       "include 가 서로를 부른다",
       "A 가 B 를, B 가 다시 A 를 include 하면 PermError 다. 복사·병합 과정에서 자주 생긴다.",
       "고리를 끊는다 — 둘 중 하나에서 상대 include 를 지운다.",
       "include 사슬에 반복이 없다."),
    _r("spf-ptr", "spf", "warn",
       "`ptr` 메커니즘을 쓴다",
       "RFC 7208 은 ptr 을 '쓰지 말 것'으로 적었다. 역방향 조회는 느리고, 큰 도메인에서는 조회 "
       "수가 10 을 넘기 쉽다.",
       "`ptr` 을 지우고 실제 발송 IP 를 `ip4:`/`ip6:` 로 적는다.",
       "ptr 없음."),
    _r("spf-redirect-ignored", "spf", "block",
       "`redirect=` 와 `all` 이 함께 있다 — redirect 는 무시된다",
       "`all` 이 먼저 나오면 그 뒤 redirect 는 평가되지 않는다. 다른 곳의 SPF 를 쓰려던 의도와 "
       "다르게 동작한다.",
       "`all` 을 지우고 `redirect=` 만 남기거나, redirect 를 지우고 항을 직접 적는다.",
       "redirect 와 all 중 하나만."),
    _r("spf-macro", "spf", "warn",
       "매크로(%{...})가 들어 있다",
       "매크로는 받는 쪽 구현에 따라 해석이 갈리고, 대부분의 검사 도구가 펴지 못한다. 디버깅이 "
       "어려운 PermError 의 원인이 된다.",
       "가능하면 고정값으로 바꾼다. 꼭 필요하면 `exp=` 설명문에 뜻을 적는다.",
       "매크로 없음."),
    _r("spf-dup-term", "spf", "info",
       "같은 항이 두 번 있다",
       "중복 항은 결과를 바꾸지 않지만 조회 수를 먹는다.",
       "중복을 지운다.",
       "중복 없음."),
    _r("spf-unknown-modifier", "spf", "info",
       "모르는 수정자(name=value)가 있다",
       "RFC 7208 은 모르는 수정자를 무시한다. 오타라면 의도한 설정이 사라진 것이다.",
       "`redirect=`·`exp=` 철자를 확인한다.",
       "아는 수정자만."),
    _r("spf-record-long", "spf", "warn",
       "SPF 레코드가 450자를 넘는다",
       "DNS TXT 한 문자열은 255옥텟, 레코드 평가 상한은 512옥텟이다. 길면 일부 서버가 잘라 읽어 "
       "문법 오류가 된다.",
       "ip4 를 합쳐 쓰고(`1.2.3.0/24`), 남는 항은 include 로 나눈다.",
       "450자 이하."),
    _r("spf-sender-fail", "spf", "block",
       "이 발송 IP 는 SPF 를 통과하지 못한다",
       "SPF 는 '이 IP 가 이 도메인의 발송 서버인가'를 답한다. 결과가 fail·softfail 이면 받는 "
       "쪽은 그 메일을 의심하고, DMARC 는 DKIM 이 살아야만 통과한다.",
       "발송 IP 를 SPF 에 넣거나, 실제로 그 IP 로 보내는 서비스의 include 를 넣는다.",
       "이 IP 가 pass."),

    # ---------------------------------------------------------------- DMARC
    _r("dmarc-missing", "dmarc", "block",
       "DMARC 레코드가 없다",
       "SPF·DKIM 이 실패했을 때 받는 쪽이 무엇을 할지 정한 것이 DMARC 다. 없으면 사칭 메일을 "
       "버릴 근거가 없어 스팸함·본문에 그대로 갈 수 있다.",
       "`_dmarc.<도메인> TXT` 에 `v=DMARC1; p=none; rua=mailto:dmarc@<도메인>` 으로 시작한다. "
       "2주 로그를 본 뒤 `p=quarantine`, `p=reject` 로 올린다.",
       "_dmarc TXT 가 한 개."),
    _r("dmarc-multiple", "dmarc", "block",
       "DMARC 레코드가 두 개 이상이다",
       "둘 이상이면 수신자는 정책 없음으로 처리한다. 일부 DNS 패널이 값을 합쳐 두면 생긴다.",
       "`_dmarc` 이름에 TXT 를 하나만 남긴다.",
       "_dmarc TXT 가 한 개."),
    _r("dmarc-syntax", "dmarc", "block",
       "DMARC 레코드를 읽을 수 없다",
       "`v=DMARC1` 이 첫 태그가 아니거나, 아는 값이 아닌 p 태그는 레코드 전체를 무효로 만든다.",
       "`v=DMARC1;` 로 시작하고 `p=none|quarantine|reject` 중 하나를 쓴다.",
       "문법 통과."),
    _r("dmarc-p-none", "dmarc", "block",
       "`p=none` — 보고만 하고 아무것도 막지 않는다",
       "none 은 '실패해도 그대로 전달'이다. 로그를 모으는 단계로는 맞지만, 이 상태로 두면 "
       "사칭 메일도 같은 경로로 도착한다.",
       "`rua` 로 2주 로그를 본 뒤 `p=quarantine`(스팸함) → `p=reject`(거부).",
       "p=quarantine 또는 reject."),
    _r("dmarc-p-quarantine", "dmarc", "warn",
       "`p=quarantine` — 거부가 아니라 스팸함",
       "quarantine 은 받는 쪽이 스팸함에 넣을 수 있다는 뜻이고, 실제로 넣을지는 수신자 정책이다. "
       "사칭을 확실히 막으려면 reject 다.",
       "정렬이 서는 것을 확인한 뒤 `p=reject` 로 올린다.",
       "p=reject."),
    _r("dmarc-pct", "dmarc", "warn",
       "`pct` 가 100 미만이다 — 일부만 정책이 적용된다",
       "`pct=20` 이면 20% 만 정책이 적용되고 80% 는 통과한 것처럼 다뤄진다.",
       "로그가 깨끗하면 `pct=100`(또는 pct 태그 삭제)으로 올린다.",
       "pct 없음 또는 100."),
    _r("dmarc-pct-rfc9989", "dmarc", "info",
       "RFC 9989 는 `pct` 태그를 없앴다",
       "2025 년 DMARC 개정은 pct 지원을 제거했다. 남아 있는 pct 는 최신 수신자에서 무시될 수 "
       "있으니, 부분 적용을 기대한 설정은 기대대로 동작하지 않는다.",
       "pct 에 기대지 말고 정책(p) 자체를 로그에 맞춰 올린다.",
       "pct 를 쓰지 않는다."),
    _r("dmarc-rua-missing", "dmarc", "warn",
       "`rua` 가 없다 — 실패한 메일이 보이지 않는다",
       "rua 가 없으면 어느 서버가 실패했는지 알 수 없어, p 를 올릴 근거도 없다.",
       "`rua=mailto:dmarc@<도메인>` 을 넣는다. 여러 개는 쉼표로.",
       "rua 한 개 이상."),
    _r("dmarc-rua-invalid", "dmarc", "block",
       "`rua` 주소가 mailto 가 아니다",
       "DMARC 보고 주소는 `mailto:` URI 다. http·주소만 적으면 레코드가 무효이거나 보고가 버려진다.",
       "`rua=mailto:dmarc@<도메인>` 형식으로 고친다.",
       "모든 rua 가 mailto."),
    _r("dmarc-rua-external", "dmarc", "block",
       "다른 도메인의 보고 주소를 허락 없이 쓴다",
       "`rua` 가 이 도메인 밖이면 그 도메인이 `_report._dmarc.<보고도메인>` TXT 로 허락해야 "
       "한다. 없으면 그 주소로 가는 보고는 버려진다.",
       "보고 도메인에 `_report._dmarc.<도메인> TXT \"v=DMARC1\"` 을 넣거나, 자기 도메인 주소로 "
       "바꾼다.",
       "외부 rua 가 허락되어 있다."),
    _r("dmarc-ruf", "dmarc", "info",
       "`ruf`(실패 원문 보고)를 켜 두었다",
       "ruf 는 메일 원문 일부를 돌려준다. 개인정보가 섞이고, 많은 수신자가 아예 보내지 않는다.",
       "필요할 때만 켠다. 기본은 rua 만.",
       "ruf 없음."),
    _r("dmarc-sp-none", "dmarc", "warn",
       "하위 도메인 정책 `sp=none` 이다",
       "`p=reject` 여도 `sp=none` 이면 하위 도메인(예: `event.example.com`)은 아무것도 막지 "
       "않는다. 사칭은 하위 도메인으로 자주 온다.",
       "`sp=reject` 로 올리거나 sp 를 지워 p 를 따르게 한다.",
       "sp 없음 또는 reject."),
    _r("dmarc-relaxed-alignment", "dmarc", "info",
       "정렬이 relaxed(기본)다",
       "relaxed 는 조직 도메인만 같으면 통과다(`mail.example.com` ↔ `example.com`). 같은 조직의 "
       "다른 하위 도메인이 보낸 메일도 이 도메인 것으로 인정된다.",
       "엄격히 하려면 `adkim=s; aspf=s`. 다만 ESP 가 반송 주소를 자기 하위 도메인으로 쓰면 "
       "정렬이 깨질 수 있으니 로그를 보고 정한다.",
       "adkim=s·aspf=s."),
    _r("dmarc-org-fallback", "dmarc", "info",
       "정책을 조직 도메인에서 물려받는다",
       "`_dmarc.<하위도메인>` 이 없으면 DMARC 는 조직 도메인의 레코드를 쓴다. 하위 도메인 전용 "
       "정책을 원하면 그 이름에 따로 넣어야 한다.",
       "하위 도메인마다 다른 정책이 필요할 때만 `_dmarc.<하위>` 를 추가한다.",
       "자기 이름에 레코드가 있다."),

    # ----------------------------------------------------------------- DKIM
    _r("dkim-selector-missing", "dkim", "block",
       "DKIM 셀렉터를 찾지 못했다",
       "DKIM 이 없으면 SPF 하나에만 기대게 되고, 반송 주소가 달라 SPF 정렬이 깨지는 순간 "
       "DMARC 도 함께 깨진다.",
       "발송 서비스의 DKIM 안내대로 `selector._domainkey.<도메인>` TXT 를 넣는다. 셀렉터 이름은 "
       "서비스마다 다르다(google, selector1, s1, k1 …).",
       "셀렉터 하나 이상이 공개키를 준다."),
    _r("dkim-key-revoked", "dkim", "block",
       "공개키가 비어 있다(p=) — 폐기된 키",
       "`p=` 가 비면 그 키로 서명된 메일은 모두 실패한다. 키 교체 중 빈 값이 남는 사고가 잦다.",
       "새 키를 발급해 p= 를 채우거나, 쓰지 않는 셀렉터면 TXT 를 지운다.",
       "p= 가 채워져 있다."),
    _r("dkim-key-weak", "dkim", "block",
       "RSA 키가 1024비트 미만이다",
       "1024비트 미만 키는 서명 위조 비용이 낮아 주요 수신자가 실패로 다룬다.",
       "2048비트 키로 교체한다. 발송 서비스 설정에서 키 길이를 고를 수 있다.",
       "RSA 2048비트 이상."),
    _r("dkim-key-1024", "dkim", "warn",
       "RSA 키가 1024비트다",
       "아직 통과하는 곳이 많지만 1024비트는 단계적으로 밀려나는 중이다.",
       "2048비트로 교체한다.",
       "2048비트 이상."),
    _r("dkim-key-type", "dkim", "info",
       "키 종류·크기를 기록한다",
       "ed25519 키는 짧고 빠르지만 아직 모든 수신자가 검증하지 못한다. rsa 와 함께 두는 것이 "
       "안전하다.",
       "rsa 2048 을 기본으로 두고, 서비스가 지원하면 ed25519 를 함께 둔다.",
       "rsa 와 ed25519 를 함께."),
    _r("dkim-testing", "dkim", "warn",
       "`t=y` — 테스트 모드로 표시되어 있다",
       "테스트 플래그가 있으면 수신자가 서명 실패를 무시할 수 있다. 실제 발송에서는 서명이 "
       "검증되지 않아도 통과한 것처럼 보인다.",
       "운영 셀렉터에서는 `t=y` 를 뺀다.",
       "t=y 없음."),
    _r("dkim-selector-cname", "dkim", "info",
       "셀렉터가 CNAME 으로 위임되어 있다",
       "ESP 가 자기 존에서 키를 돌리는 방식이다. 키 교체는 ESP 가 하므로 편하지만, ESP 가 "
       "셀렉터를 바꾸면 따라가야 한다.",
       "그대로 두어도 된다. 키 길이는 위임된 TXT 에서 확인한다.",
       "CNAME 이 가리키는 TXT 가 유효."),
    _r("dkim-record-syntax", "dkim", "block",
       "DKIM 레코드를 읽을 수 없다",
       "`v=DKIM1`·`k=`·`p=` 가 깨지면 서명 검증이 실패한다. base64 가 잘리면 특히 흔하다.",
       "TXT 값을 다시 붙여 넣는다. 255자씩 나뉘어 저장될 수 있으니 한 문자열로 합쳐야 한다.",
       "문법 통과."),
    _r("dkim-sig-domain-mismatch", "dkim", "block",
       "서명 도메인(d=)이 From 과 정렬되지 않는다",
       "DMARC 는 From 도메인과 같은 조직의 d= 서명만 인정한다. ESP 기본 도메인으로 서명하면 "
       "SPF 가 실패하는 순간 DMARC 도 실패한다.",
       "ESP 설정에서 서명 도메인을 내 도메인으로 바꾼다.",
       "d= 가 From 과 정렬."),
    _r("dkim-sig-sha1", "dkim", "warn",
       "서명 알고리즘이 rsa-sha1 이다",
       "sha1 서명은 폐기 수순이고 일부 수신자가 무시한다.",
       "rsa-sha256 으로 서명하도록 발송 설정을 바꾼다.",
       "a=rsa-sha256."),
    _r("dkim-sig-without-from", "dkim", "block",
       "서명 헤더(h=)에 From 이 없다",
       "From 을 서명하지 않으면 서명을 그대로 둔 채 From 만 바꿔 끼우는 재전송 공격이 가능하다.",
       "h= 에 from 이 들어가게 서명한다. 대부분 기본값이지만 오래된 라이브러리는 아니다.",
       "h= 에 from 포함."),

    # ------------------------------------------------------------------- MX
    _r("mx-missing", "mx", "block",
       "MX 도 A 도 없다 — 반송 메일을 받을 수 없다",
       "보낸 메일이 반송되면 Return-Path 도메인으로 돌아온다. 받을 곳이 없으면 반송은 사라지고, "
       "발송 평판은 '배달 불가'로 나빠진다.",
       "MX 를 만들거나, 보내기만 하는 도메인이면 `v=spf1 -all` 과 null MX(`0 .`)로 '받지 않음'을 "
       "분명히 적는다.",
       "MX 또는 A 가 있다."),
    _r("mx-null", "mx", "block",
       "null MX(`0 .`) — 이 도메인은 메일을 받지 않는다",
       "RFC 7505 의 선언이다. 이 도메인으로 보내는 메일은 즉시 반송된다. From 에 쓰는 도메인에 "
       "null MX 가 있으면 답장·반송이 모두 막힌다.",
       "메일을 받을 계획이면 진짜 MX 로 바꾼다. 보내기만 하는 도메인이면 From 이 아니라 별도 "
       "하위 도메인에서 보낸다.",
       "null MX 없음."),
    _r("mx-cname", "mx", "block",
       "MX 가 CNAME 을 가리킨다 — 금지되어 있다",
       "RFC 2181 은 MX 대상이 CNAME 이면 안 된다고 정한다. 일부 수신자는 이 도메인을 아예 받지 "
       "않는다.",
       "CNAME 을 지우고 A/AAAA 를 그 MX 이름에 직접 두거나, CNAME 이 가리키는 실제 호스트 이름을 "
       "MX 값으로 쓴다.",
       "모든 MX 대상이 A/AAAA 를 갖는다."),
    _r("mx-no-address", "mx", "block",
       "MX 호스트에 A/AAAA 가 없다",
       "MX 이름은 있는데 주소가 없으면 메일은 그 호스트에서 멈춘다. 임시 오류로 재시도되다 반송된다.",
       "MX 호스트 이름의 A/AAAA 를 확인한다. 오타이거나, 다른 지역의 호스트를 가리키는 경우가 많다.",
       "모든 MX 호스트가 주소를 갖는다."),
    _r("mx-single", "mx", "warn",
       "MX 가 하나뿐이다",
       "그 호스트가 죽으면 메일이 전부 지연·반송된다. 백업 MX 가 있으면 재시도 시간을 벌 수 있다.",
       "같은 서비스의 보조 MX 를 낮은 우선순위로 추가한다.",
       "MX 2개 이상."),
    _r("mx-implicit", "mx", "info",
       "MX 가 없어 A 레코드로 대신 받는다",
       "MX 가 없으면 RFC 5321 은 A 를 MX 처럼 쓴다(implicit MX). 동작은 하지만 우선순위·백업을 "
       "정할 수 없다.",
       "MX 를 명시한다.",
       "MX 있음."),
    _r("mx-free-provider", "mx", "info",
       "무료 메일 서비스가 받고 있다",
       "From 도메인을 무료 메일(MX 기준)로 두면 대량 발송 시 수신자가 개인 메일로 보고 평판을 "
       "낮게 잡는다.",
       "대량 발송은 별도 발송 도메인과 ESP 로 옮긴다.",
       "자체·업무용 MX."),
    _r("mx-same-preference", "mx", "info",
       "같은 우선순위 MX 가 여럿이다",
       "같은 값이면 수신자가 임의로 고른다. 서로 다른 사업자면 한쪽만 TLS 를 지원할 때 결과가 "
       "갈린다.",
       "의도한 것이면 그대로 둔다.",
       "우선순위가 구분됨."),

    # -------------------------------------------------------------- message
    _r("msg-from-missing", "message", "block",
       "From 헤더가 없다",
       "From 이 없으면 RFC 5322 위반이고, DMARC 정렬을 계산할 수 없어 대부분 버려진다.",
       "`From: 이름 <주소@도메인>` 을 넣는다.",
       "From 한 개."),
    _r("msg-from-multiple", "message", "block",
       "From 이 두 개 이상이다",
       "RFC 5322 는 From 을 한 개(또는 `Sender` 와 함께 여러 개)로 제한한다. DMARC 도 어느 "
       "도메인으로 정렬할지 정하지 못한다.",
       "대표 주소 하나만 From 에 두고 나머지는 Reply-To·Cc 로 옮긴다.",
       "From 한 개."),
    _r("msg-date-missing", "message", "warn",
       "Date 헤더가 없다",
       "없으면 수신 서버가 접수 시각으로 채우지만, 스팸 필터는 '헤더가 빠진 메일'로 감점한다.",
       "`Date: Mon, 14 Dec 2026 09:00:00 +0900` 형식으로 넣는다.",
       "Date 있음."),
    _r("msg-date-future", "message", "warn",
       "Date 가 미래다",
       "미래 시각은 시계 오류나 위조 신호로 읽혀 감점된다.",
       "발송 서버 시계(UTC 오프셋 포함)를 확인한다.",
       "Date 가 현재 근처."),
    _r("msg-message-id-missing", "message", "warn",
       "Message-ID 가 없다",
       "없으면 같은 메일이 여러 번 도착했을 때 묶이지 않고, 스레드도 끊긴다.",
       "`Message-ID: <고유값@보내는도메인>` 을 넣는다.",
       "Message-ID 있음."),
    _r("msg-message-id-mismatch", "message", "info",
       "Message-ID 의 도메인이 From 과 다르다",
       "금지는 아니지만 사칭 신호로 읽는 필터가 있다.",
       "가능하면 From 과 같은 도메인으로 만든다.",
       "Message-ID 도메인 = From 도메인."),
    _r("msg-subject-missing", "message", "warn",
       "제목이 비어 있다",
       "빈 제목은 스팸 신호이자, 받는 사람이 열 이유가 없는 메일이다.",
       "제목을 넣는다. 40자 안쪽이 읽기 좋다.",
       "제목 있음."),
    _r("msg-subject-long", "message", "info",
       "제목이 78자를 넘는다",
       "모바일에서 잘리고, 인코딩이 필요한 글자가 섞이면 더 길어진다.",
       "78자 이하로 줄인다.",
       "78자 이하."),
    _r("msg-subject-shout", "message", "info",
       "제목이 대문자·느낌표 위주다",
       "`!!!`, 전부 대문자, `[광고]` 반복은 스팸 필터의 고전 신호다.",
       "평범한 문장으로 바꾼다.",
       "평범한 제목."),
    _r("msg-no-plain-text", "message", "warn",
       "text/plain 대안이 없다 — HTML 만 있다",
       "HTML 만 있는 메일은 스팸 필터가 감점하고, 텍스트 메일을 선호하는 사용자에게는 빈 화면이 "
       "된다. multipart/alternative 로 둘 다 넣는다.",
       "같은 내용의 text/plain 파트를 넣는다.",
       "multipart/alternative 에 text/plain."),
    _r("msg-image-only", "message", "warn",
       "본문이 사실상 이미지뿐이다",
       "글자가 이미지 안에 있으면 필터가 읽지 못해 스팸으로 몰리고, 스크린리더에도 빈 메일이다.",
       "핵심 문장은 텍스트로 넣고 이미지는 보조로 쓴다.",
       "본문에 읽을 수 있는 글자 100자 이상."),
    _r("msg-link-mismatch", "message", "block",
       "링크 글자와 실제 주소가 다른 도메인이다",
       "`mochi.co.kr` 이라고 써 놓고 `mochi.co.kr.evil.example` 로 가는 링크는 피싱의 교과서적 "
       "모양이다. 정상 메일도 이렇게 만들면 필터와 사람 모두 의심한다.",
       "보이는 글자와 href 의 도메인을 같게 만든다. 추적 링크면 글자에 원래 도메인을 함께 적는다.",
       "모든 링크의 글자 도메인 = href 도메인."),
    _r("msg-punycode-link", "message", "warn",
       "링크에 punycode(xn--) 도메인이 있다",
       "비슷하게 생긴 다른 문자를 쓴 도메인은 눈으로 구분되지 않는다.",
       "내 도메인이면 원래 문자를 쓰고, 남의 도메인이면 링크하지 않는다.",
       "punycode 없음."),
    _r("msg-insecure-link", "message", "warn",
       "본문 링크가 http 다",
       "평문 링크는 중간에서 바꿔칠 수 있고, 클릭률·신뢰도 모두 떨어진다.",
       "https 로 바꾼다.",
       "모든 링크 https."),
    _r("msg-tracking-pixel", "message", "info",
       "1×1 추적 픽셀이 있다",
       "열람 추적은 흔하지만 이미지 차단 사용자에게는 빈 자리로 남는다.",
       "추적이 필요하면 본문 하단에 두고, 없어도 읽히게 만든다.",
       "추적 픽셀 없음."),
    _r("msg-list-unsubscribe-missing", "message", "block",
       "대량 메일인데 List-Unsubscribe 가 없다",
       "Gmail·Yahoo 는 2024년부터 대량 발송자에게 원클릭 수신거부를 요구한다. 없으면 스팸함 "
       "이동·거부가 늘고, 신고율이 오르면 도메인 평판이 깎인다.",
       "`List-Unsubscribe: <https://…/unsubscribe?id=…>, <mailto:…>` 와 "
       "`List-Unsubscribe-Post: List-Unsubscribe=One-Click` 을 넣는다.",
       "대량 메일에 두 헤더가 있다."),
    _r("msg-list-unsubscribe-no-oneclick", "message", "warn",
       "List-Unsubscribe 는 있는데 원클릭이 아니다",
       "https 주소가 없으면 메일 클라이언트의 원클릭 버튼이 뜨지 않는다. 사용자는 '스팸 신고'를 "
       "누르게 된다.",
       "`List-Unsubscribe` 에 https URL 을 넣고 `List-Unsubscribe-Post: List-Unsubscribe="
       "One-Click` 을 더한다.",
       "https + One-Click."),
    _r("msg-attachment-executable", "message", "block",
       "실행 파일이 첨부되어 있다",
       "exe·js·iso·scr·bat 첨부는 거의 모든 수신자가 차단하고, 도메인 평판을 크게 깎는다.",
       "링크로 바꾸고, 꼭 필요하면 zip 비밀번호와 함께 별도 안내를 쓴다.",
       "실행 파일 첨부 없음."),
    _r("msg-attachment-double-ext", "message", "warn",
       "확장자가 두 개인 첨부가 있다",
       "`invoice.pdf.exe` 는 실행 파일이다. Windows 가 확장자를 숨기면 pdf 로 보인다.",
       "첨부 이름에서 실행 확장자를 뺀다.",
       "이중 확장자 없음."),
    _r("msg-attachment-rtl", "message", "warn",
       "첨부 이름에 방향 뒤집기 문자가 있다",
       "RTL override 로 `exe.pdf` 를 `fdp.exe` 처럼 보이게 할 수 있다.",
       "파일 이름에서 U+202E 등을 뺀다.",
       "제어 문자 없음."),
    _r("msg-charset-missing", "message", "info",
       "text 파트에 charset 이 없다",
       "charset 이 없으면 수신자가 임의로 해석해 한글이 깨진다.",
       "`Content-Type: text/plain; charset=utf-8` 로 적는다.",
       "charset 있음."),
    _r("msg-return-path-missing", "message", "warn",
       "Return-Path(반송 주소)가 없다",
       "반송을 받을 곳이 없으면 배달 실패를 알 수 없고, SPF 정렬도 계산할 수 없다.",
       "발송할 때 envelope sender 를 `bounce@<도메인>` 처럼 정한다.",
       "Return-Path 있음."),
    _r("msg-reply-to-mismatch", "message", "info",
       "Reply-To 도메인이 From 과 다르다",
       "답장이 다른 곳으로 가는 것은 정상이지만(헬프데스크 등), 사칭 메일도 같은 수법을 쓴다.",
       "의도한 것이면 그대로 두고, 아니면 From 과 맞춘다.",
       "Reply-To 없음 또는 From 과 같은 조직."),

    # -------------------------------------------------------------- address
    _r("addr-syntax", "address", "block",
       "주소 형식이 틀렸다",
       "형식이 틀린 주소는 즉시 반송되고, 반송률은 발송 평판을 깎는다.",
       "`로컬@도메인` 형태로 고친다. 쉼표·공백·따옴표 위치를 확인한다.",
       "RFC 5322 문법 통과."),
    _r("addr-length", "address", "block",
       "주소가 너무 길다",
       "로컬 파트 64자, 전체 254자가 상한이다.",
       "짧은 주소로 바꾼다.",
       "로컬 64자·전체 254자 이하."),
    _r("addr-role", "address", "warn",
       "역할 주소로 보낸다(info@·noreply@ 등)",
       "역할 주소는 사람이 읽지 않고, noreply 는 답장을 받을 수 없다. 수신자가 스팸으로 신고하기 "
       "쉬운 형태이기도 하다.",
       "보내는 사람은 사람 이름이 있는 주소로, 받는 사람은 개인 주소로.",
       "개인 주소."),
    _r("addr-disposable", "address", "block",
       "일회용 메일 도메인이다",
       "일회용 주소는 반송·신고가 잦아 발송 평판을 깎는다.",
       "수신자에게 다른 주소를 받는다.",
       "일반 메일 도메인."),
    _r("addr-typo", "address", "warn",
       "자주 틀리는 도메인처럼 보인다",
       "`gmial.com`·`gamil.com` 같은 오타 도메인은 실제로 등록되어 있어 반송되지 않고 사라진다.",
       "`gmail.com` 등 의도한 도메인인지 확인한다.",
       "알려진 도메인."),
    _r("addr-idn", "address", "info",
       "국제화 도메인(punycode)이다",
       "한글 도메인은 xn-- 로 바뀌어 전달된다. 일부 오래된 시스템은 이를 처리하지 못한다.",
       "가능하면 ASCII 도메인도 함께 안내한다.",
       "ASCII 주소."),

    # ------------------------------------------------------------ lookalike
    _r("look-registered", "lookalike", "info",
       "변형 도메인이 등록되어 있다",
       "한 글자 빼기·바꾸기·다른 TLD 는 사칭의 기본 수법이다. 등록되어 있다고 모두 공격은 아니다.",
       "브랜드 보호가 필요하면 주요 변형을 직접 등록해 둔다.",
       "등록된 변형 없음."),
    _r("look-unprotected", "lookalike", "warn",
       "인증 없는 변형 도메인이 메일을 받는다",
       "MX 가 있고 DMARC 가 없거나 p=none 인 변형 도메인은 내 이름으로 사칭 메일을 보내는 데 "
       "쓰일 수 있다.",
       "브랜드·법무와 함께 변형 도메인을 등록하거나, DMARC 보고(rua)에서 그 도메인 발신을 "
       "추적한다.",
       "등록된 변형이 모두 DMARC reject."),
    _r("look-homoglyph", "lookalike", "warn",
       "다른 문자로 바꾼 변형이 등록되어 있다",
       "키릴 문자 `а` 와 라틴 `a` 처럼 눈으로 구분되지 않는 문자를 쓴 도메인은 피싱에 쓰인다.",
       "등록되어 있으면 신고하고, 내 메일에 그 주소를 링크하지 않는다.",
       "동형 문자 변형 없음."),
    _r("look-none", "lookalike", "info",
       "등록된 변형을 찾지 못했다",
       "이번에 만든 변형 목록 안에서만 그렇다. 모든 변형을 만들 수는 없다.",
       "필요하면 변형 목록(fuzzers)을 넓혀 다시 본다.",
       "—"),

    # ------------------------------------------------------------ alignment
    _r("align-spf-domain", "alignment", "block",
       "반송 주소 도메인이 From 과 정렬되지 않는다",
       "DMARC 는 SPF 의 'MAIL FROM(반송) 도메인'과 From 도메인을 비교한다. 둘이 다른 조직이면 "
       "SPF 가 통과해도 DMARC 는 실패다.",
       "ESP 의 반송 주소를 내 도메인의 하위 도메인으로 두거나(정렬), DKIM 서명 도메인을 내 "
       "도메인으로 둔다.",
       "반송 도메인이 From 과 같은 조직."),
    _r("align-dkim-domain", "alignment", "block",
       "DKIM 서명 도메인도 From 과 다르다",
       "SPF·DKIM 둘 다 정렬이 깨지면 DMARC 는 무조건 실패다. 이때 p=reject 면 메일이 거부된다.",
       "서명 도메인을 내 도메인으로 바꾼다. ESP 대부분 설정 한 줄이다.",
       "d= 가 From 과 같은 조직."),
    _r("align-freemail-from", "alignment", "block",
       "From 이 무료 메일 주소다",
       "gmail.com·naver.com 같은 도메인의 DMARC 는 내가 바꿀 수 없다. 그 도메인으로 대량 "
       "발송하면 정렬이 서지 않아 스팸으로 간다.",
       "내 도메인 주소로 보낸다. 무료 메일은 개인 용도로만.",
       "From 이 내 도메인."),
    _r("align-no-path", "alignment", "block",
       "인증 경로가 하나도 서지 않는다",
       "SPF 도 DKIM 도 이 메일을 인증하지 못하면 DMARC 는 실패하고, p 가 걸린 수신자에서는 "
       "거부된다.",
       "SPF 에 발송 서버를 넣고 DKIM 서명 도메인을 맞춘다.",
       "SPF 또는 DKIM 중 하나가 정렬."),
    _r("align-bounce-subdomain", "alignment", "info",
       "반송 주소가 하위 도메인이다",
       "ESP 가 `bounce.example.com` 처럼 하위 도메인을 쓰는 것은 정상이다. relaxed 정렬이면 "
       "같은 조직으로 인정된다.",
       "그대로 두어도 된다. adkim=s·aspf=s 로 바꾸면 깨질 수 있다.",
       "relaxed 정렬 또는 같은 이름."),
)

RULES: dict[str, Rule] = {rule.rule: rule for rule in _RULES}


def area_of(rule: str) -> str:
    return RULES[rule].area if rule in RULES else ""


def severity_of(rule: str) -> str:
    return RULES[rule].severity if rule in RULES else "info"


def decorate(finding: dict[str, Any]) -> dict[str, Any]:
    """걸린 것에 카탈로그의 이름·심각도·고치는 법을 붙인다."""
    rule = RULES.get(finding.get("rule", ""))
    out = dict(finding)
    if rule is not None:
        out.update({"severity": rule.severity, "area": rule.area, "title": rule.title,
                    "fix": rule.fix})
    else:
        out.setdefault("severity", "info")
    return out


def counts(findings: Iterable[Any]) -> dict[str, int]:
    total = {"block": 0, "warn": 0, "info": 0}
    for finding in findings:
        rule = finding.rule if hasattr(finding, "rule") else finding.get("rule", "")
        total[severity_of(rule)] = total.get(severity_of(rule), 0) + 1
    return total


def score(findings: Iterable[Any]) -> int:
    total = 0
    for finding in findings:
        rule = finding.rule if hasattr(finding, "rule") else finding.get("rule", "")
        total += WEIGHTS[severity_of(rule)]
    return max(0, 100 - total)


def verdict(findings: Iterable[Any]) -> str:
    severities = set()
    for finding in findings:
        rule = finding.rule if hasattr(finding, "rule") else finding.get("rule", "")
        severities.add(severity_of(rule))
    if "block" in severities:
        return "보류"
    if "warn" in severities:
        return "주의"
    return "통과"


from .model import WEIGHTS  # noqa: E402  (점수 가중치는 모델이 갖는다)


def catalog(area: str = "") -> list[Rule]:
    if not area:
        return list(_RULES)
    return [rule for rule in _RULES if rule.area == area]


def by_area() -> dict[str, list[Rule]]:
    out: dict[str, list[Rule]] = {area: [] for area in AREA_ORDER}
    for rule in _RULES:
        out[rule.area].append(rule)
    return out
