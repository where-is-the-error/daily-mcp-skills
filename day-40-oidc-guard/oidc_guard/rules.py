"""규칙 목록 — oidc-guard 가 재는 것 전부.

각 규칙은 `id · 영역 · 심각도 · 제목 · 할 일 · 근거` 를 갖는다.
심각도는 넷: **막음(block, −25)** · **주의(warn, −8)** · **참고(note, 0)** · **확인(hold, 0)**.
막음이나 확인이 하나라도 있으면 판정은 '보류', 주의만 있으면 '주의', 아니면 '통과'.
'확인(hold)' 은 이 도구가 판단할 수 없어 사람·실제 검증이 필요한 것입니다 — 통과로 바꾸지 않습니다.
"""

from __future__ import annotations

from dataclasses import dataclass

BLOCK, WARN, NOTE, HOLD = "block", "warn", "note", "hold"
PENALTY = {BLOCK: 25, WARN: 8, NOTE: 0, HOLD: 0}
LABEL_KO = {BLOCK: "막음", WARN: "주의", NOTE: "참고", HOLD: "확인"}

RFC7515 = "RFC 7515 (JWS)"
RFC7516 = "RFC 7516 (JWE)"
RFC7517 = "RFC 7517 (JWK)"
RFC7519 = "RFC 7519 (JWT)"
RFC8725 = "RFC 8725 (JWT BCP)"
RFC7518 = "RFC 7518 (JWA)"
OIDC = "OpenID Connect Core 1.0"
DISC = "OpenID Connect Discovery 1.0"
RFC8414 = "RFC 8414 (OAuth AS Metadata)"
RFC9700 = "RFC 9700 (OAuth 2.0 Security BCP)"
RFC9207 = "RFC 9207 (iss 파라미터)"
RFC9728 = "RFC 9728 (Protected Resource Metadata)"
RFC9068 = "RFC 9068 (JWT Access Tokens)"
MCP = "MCP Authorization spec"
SRC_MCP = "pipeworx-io/mcp-jwt — decode_jwt (keyless · decoded ≠ verified)"
SRC_SKILL = "NovaCode37/claude-security-skills jwt-inspector 스킬"

AREA_ORDER = ["parse", "header", "claims", "signature", "jwks", "discovery", "mcp", "policy"]
AREA_KO = {
    "parse": "문법·구조", "header": "헤더", "claims": "클레임", "signature": "서명·검증",
    "jwks": "JWKS 키", "discovery": "OIDC discovery", "mcp": "MCP 리소스 메타데이터",
    "policy": "검증 기준",
}


@dataclass(frozen=True)
class Rule:
    id: str
    area: str
    severity: str
    title: str
    hint: str
    basis: str

    def as_dict(self) -> dict:
        return {
            "id": self.id, "area": self.area, "severity": self.severity,
            "penalty": PENALTY[self.severity], "title": self.title,
            "hint": self.hint, "basis": self.basis,
        }


def _r(rule_id: str, area: str, severity: str, title: str, hint: str, basis: str) -> Rule:
    return Rule(rule_id, area, severity, title, hint, basis)


_ALL: list[Rule] = [
    # ------------------------------------------------------------- parse (13)
    _r("parse-empty", "parse", BLOCK, "토큰 문자열이 비어 있다",
       "Bearer 토큰 하나를 그대로 넣으세요 — 빈 문자열은 토큰이 아닙니다", SRC_MCP),
    _r("parse-token-format", "parse", BLOCK, "header.payload.signature 세 칸이 아니다",
       "JWT 는 점(`.`)으로 나뉜 세 칸입니다 — 잘린 토큰·따옴표·다른 형식이 아닌지 확인하세요", RFC7515),
    _r("parse-jwe-encrypted", "parse", HOLD, "JWE(암호화 토큰, 5칸)다 — 내용을 읽지 못했다",
       "암호화된 토큰은 복호화 키 없이 클레임을 볼 수 없습니다 — 복호화는 하지 않습니다", RFC7516),
    _r("parse-bearer-prefix", "parse", WARN, "`Bearer ` 접두사가 토큰에 붙어 있다",
       "토큰만 떼어 넣으세요 — 접두사가 있으면 디코딩이 실패하는 도구가 많습니다", SRC_MCP),
    _r("parse-whitespace", "parse", WARN, "토큰에 공백·줄바꿈이 섞여 있다",
       "토큰 한 줄을 그대로 복사하세요 — 줄바꿈·공백은 토큰의 일부가 아닙니다", RFC7515),
    _r("parse-non-ascii", "parse", WARN, "base64url 칸에 ASCII 가 아닌 문자가 있다",
       "토큰은 ASCII 만 씁니다 — 전각 문장부호·전각 점·깨진 복사본일 수 있습니다", RFC7515),
    _r("parse-b64url-invalid", "parse", BLOCK, "base64url 로 읽을 수 없다",
       "칸의 문자를 확인하세요 — base64url 은 `-`·`_` 만 쓰고 `+`·`/` 는 쓰지 않습니다", RFC7515),
    _r("parse-b64url-padding", "parse", WARN, "base64url 에 `=` 패딩이 붙어 있다",
       "JWS 는 패딩 없는 base64url 을 씁니다 — `=` 를 빼세요 (도구에 따라 다른 키로 해시합니다)", RFC7515),
    _r("parse-json-invalid", "parse", BLOCK, "header·payload JSON 을 읽지 못했다",
       "깨진 토큰이거나 JSON 이 아닙니다 — 원문을 다시 받으세요", RFC7519),
    _r("parse-json-duplicate-key", "parse", BLOCK, "같은 JSON 객체에 같은 키가 두 번 있다",
       "마지막 값이 이깁니다 — 검증기마다 첫 값·끝 값이 갈려 판정이 엇갈립니다(JWT 스머글링). 하나만 남기세요", RFC7519),
    _r("parse-json-not-object", "parse", BLOCK, "header·payload 가 JSON 객체가 아니다",
       "JWT 헤더·클레임은 `{…}` 객체여야 합니다", RFC7519),
    _r("parse-signature-empty", "parse", BLOCK, "signature 칸이 비어 있다 — 서명이 없다",
       "서명 없는 토큰은 누구나 위조할 수 있습니다 — 발급자가 서명하게 하세요", RFC8725),
    _r("parse-segment-too-large", "parse", WARN, "토큰 한 칸이 8KB 를 넘는다",
       "클레임이 너무 큽니다 — 헤더 크기 제한·쿠키 한도를 넘겨 요청이 거부될 수 있습니다", RFC8725),

    # ------------------------------------------------------------ header (21)
    _r("hdr-alg-missing", "header", BLOCK, "헤더에 `alg` 가 없다",
       "검증기가 어떤 알고리즘으로 확인할지 정할 수 없습니다 — `alg` 를 넣으세요", RFC7515),
    _r("hdr-alg-not-string", "header", BLOCK, "`alg` 가 문자열이 아니다",
       "`alg` 는 `RS256` 같은 문자열입니다 — 숫자·객체는 라이브러리가 다르게 읽습니다", RFC7515),
    _r("hdr-alg-none", "header", BLOCK, "`alg: none` — 서명 없는 토큰이다",
       "누구나 위조할 수 있습니다 — 서버가 `none` 을 받지 않게 하고, 비대칭 알고리즘으로 서명하세요", RFC8725),
    _r("hdr-alg-unknown", "header", WARN, "JWA 목록에 없는 `alg` 다",
       "오타이거나 사설 알고리즘입니다 — 표준 JWS 알고리즘(RS·PS·ES·EdDSA·HS)을 쓰세요", RFC7518),
    _r("hdr-alg-hs-symmetric", "header", WARN, "HS* 대칭키 서명 — 검증 키가 곧 서명 비밀이다",
       "검증하는 쪽이 비밀을 알면 서명도 만들 수 있습니다 — 공개 검증이 필요하면 RS256/ES256 으로", RFC8725),
    _r("hdr-alg-hs-with-asymmetric-jwks", "header", BLOCK, "HS* 인데 발급자 JWKS 는 비대칭 키뿐이다",
       "HS/RS 혼동 공격입니다 — 공개키를 HMAC 비밀로 읽게 만들면 누구나 서명할 수 있습니다. alg 를 고정하세요", RFC8725),
    _r("hdr-alg-key-mismatch", "header", WARN, "토큰 `alg` 가 JWKS 키의 `alg` 와 다르다",
       "고른 키가 다른 알고리즘용입니다 — 키의 `alg` 와 헤더 `alg` 를 맞추세요", RFC7517),
    _r("hdr-typ-missing", "header", NOTE, "헤더에 `typ` 이 없다",
       "`JWT`·`at+jwt` 를 넣으면 ID 토큰과 액세스 토큰을 구분할 수 있습니다", RFC9068),
    _r("hdr-typ-unexpected", "header", WARN, "`typ` 이 JWT·at+jwt 가 아니다",
       "`typ` 을 `JWT` 또는 액세스 토큰이면 `at+jwt` 로 두세요 — 다른 종류의 토큰을 받아들이지 않게", RFC8725),
    _r("hdr-typ-access-token", "header", NOTE, "`typ: at+jwt` — 액세스 토큰이다 (RFC 9068)",
       "ID 토큰으로 쓰지 않게 검증기에서 `typ` 을 확인하세요", RFC9068),
    _r("hdr-kid-missing", "header", WARN, "JWKS 키가 여럿인데 헤더에 `kid` 가 없다",
       "어느 키로 서명했는지 고를 수 없습니다 — 서명한 키의 `kid` 를 헤더에 넣으세요", RFC7515),
    _r("hdr-kid-not-string", "header", WARN, "`kid` 가 비어 있지 않은 문자열이 아니다",
       "`kid` 는 문자열입니다 — 숫자·빈 문자열이면 키 매칭이 어긋납니다", RFC7515),
    _r("hdr-kid-path-injection", "header", BLOCK, "`kid` 에 경로·URL 문자가 들어 있다",
       "`/`·`..`·`://`·`\\` 가 있으면 파일 경로·SSRF 로 키를 바꿔치기할 수 있습니다 — 불투명한 id 를 쓰세요", SRC_SKILL),
    _r("hdr-kid-not-in-jwks", "header", HOLD, "헤더 `kid` 에 맞는 키가 JWKS 에 없다",
       "키 회전 중이거나 다른 키 집합입니다 — 최신 JWKS 를 받아 다시 대조하세요", RFC7515),
    _r("hdr-jku-present", "header", BLOCK, "헤더 `jku` — 토큰이 키 URL 을 지정한다",
       "검증기가 공격자 고른 URL 에서 키를 가져올 수 있습니다 — `jku` 를 무시하고 신뢰한 JWKS 만 쓰세요", RFC8725),
    _r("hdr-x5u-present", "header", BLOCK, "헤더 `x5u` — 토큰이 인증서 URL 을 지정한다",
       "`x5u` 를 따라가면 공격자 키를 신뢰하게 됩니다 — 무시하세요", RFC8725),
    _r("hdr-jwk-embedded", "header", BLOCK, "헤더에 `jwk` — 토큰이 자기 공개키를 들고 온다",
       "자기 서명 토큰입니다 — 헤더의 `jwk` 는 절대 신뢰하지 마세요", RFC8725),
    _r("hdr-crit-present", "header", WARN, "헤더에 `crit` — 이해 못 하는 확장이 있을 수 있다",
       "`crit` 에 적힌 확장을 이해하지 못하면 토큰을 거부해야 합니다(RFC 7515 4.1.11)", RFC7515),
    _r("hdr-b64-false", "header", BLOCK, "`b64: false` — 페이로드가 base64url 이 아니다",
       "RFC 7797 미서명 페이로드는 `crit` 와 함께 다뤄야 합니다 — 일반 JWT 로 받지 마세요", RFC7515),
    _r("hdr-x5c-present", "header", NOTE, "헤더에 `x5c` 인증서 체인이 있다",
       "체인은 참고용입니다 — 계속 `kid` 로 JWKS 키를 고르세요", RFC7515),
    _r("hdr-cty-nested", "header", NOTE, "헤더 `cty` — 중첩 JWT 다",
       "안쪽 토큰을 따로 검증해야 합니다 — 한 번에 통과로 보지 마세요", RFC7519),

    # ------------------------------------------------------------ claims (34)
    _r("claim-exp-missing", "claims", BLOCK, "`exp` 가 없다 — 토큰이 끝나지 않는다",
       "`exp`(만료 시각)를 넣으세요 — 영원히 유효한 토큰은 유출되면 끝까지 살아 있습니다", RFC7519),
    _r("claim-exp-type", "claims", WARN, "`exp` 가 정수 초가 아니다",
       "NumericDate 는 정수 초입니다 — 문자열·실수면 라이브러리마다 다르게 읽습니다", RFC7519),
    _r("claim-exp-expired", "claims", BLOCK, "토큰이 만료됐다 (`exp` 지남)",
       "새 토큰을 받으세요 — 기준 시각(`now`)과 여유(leeway)를 확인하세요", RFC7519),
    _r("claim-exp-in-millis", "claims", WARN, "`exp` 가 밀리초(13자리)로 보인다",
       "NumericDate 는 초입니다 — 밀리초로 넣으면 만료 시각이 1000배로 읽힙니다", RFC7519),
    _r("claim-lifetime-long", "claims", WARN, "토큰 수명이 검증 기준(최대 수명)보다 길다",
       "액세스 토큰은 짧게(수 분~1시간), 길게 필요하면 refresh 로 갱신하세요", RFC9700),
    _r("claim-iat-missing", "claims", NOTE, "`iat` 가 없다",
       "발급 시각을 넣으면 수명·시계 어긋남을 잴 수 있습니다", RFC7519),
    _r("claim-iat-type", "claims", WARN, "`iat` 가 정수 초가 아니다",
       "NumericDate 는 정수 초입니다", RFC7519),
    _r("claim-iat-future", "claims", BLOCK, "`iat` 가 미래다 (시계 어긋남·위조)",
       "발급 시각이 지금보다 뒤입니다 — 서버 시계를 맞추거나 토큰을 의심하세요", RFC7519),
    _r("claim-iat-after-exp", "claims", BLOCK, "`iat` 가 `exp` 보다 뒤다",
       "발급 시각이 만료 시각보다 뒤인 토큰은 만들 수 없습니다 — 필드를 바꿔치기했을 수 있습니다", RFC7519),
    _r("claim-nbf-missing", "claims", NOTE, "`nbf` 가 없다",
       "`nbf`(이 시각 전에는 유효하지 않음)를 넣으면 미리 발급한 토큰을 막을 수 있습니다", RFC7519),
    _r("claim-nbf-type", "claims", WARN, "`nbf` 가 정수 초가 아니다",
       "NumericDate 는 정수 초입니다", RFC7519),
    _r("claim-nbf-future", "claims", BLOCK, "`nbf` 가 아직 되지 않았다",
       "이 토큰은 지금 유효하지 않습니다 — 기준 시각과 `nbf` 를 비교하세요", RFC7519),
    _r("claim-nbf-after-exp", "claims", BLOCK, "`nbf` 가 `exp` 보다 뒤다",
       "유효 구간이 비어 있습니다 — 필드를 확인하세요", RFC7519),
    _r("claim-iss-missing", "claims", BLOCK, "`iss` 가 없다 — 누가 발급했는지 알 수 없다",
       "발급자(`iss`)를 넣고, 검증기는 기대한 발급자와 정확히 비교하세요", OIDC),
    _r("claim-iss-type", "claims", WARN, "`iss` 가 문자열이 아니다",
       "`iss` 는 URL 문자열입니다", OIDC),
    _r("claim-iss-mismatch", "claims", BLOCK, "`iss` 가 기대한 발급자와 다르다",
       "발급자 문자열을 정확히 비교하세요(끝 슬래시·대소문자 포함) — 다른 IdP 토큰을 받으면 안 됩니다", OIDC),
    _r("claim-iss-not-https", "claims", WARN, "`iss` 가 https URL 이 아니다",
       "발급자는 https URL 이어야 합니다 (로컬 개발 제외)", OIDC),
    _r("claim-sub-missing", "claims", BLOCK, "`sub` 가 없다 — 누구의 토큰인지 알 수 없다",
       "`sub`(주체)를 넣으세요 — 사용자·클라이언트의 식별자입니다", RFC7519),
    _r("claim-sub-type", "claims", BLOCK, "`sub` 가 문자열이 아니다",
       "`sub` 는 문자열입니다 — 숫자 id 를 그대로 넣으면 비교가 어긋납니다", OIDC),
    _r("claim-sub-too-long", "claims", WARN, "`sub` 가 255자를 넘는다",
       "OIDC 는 `sub` 를 255 ASCII 자 이하로 제한합니다 — 짧은 불투명 id 를 쓰세요", OIDC),
    _r("claim-aud-missing", "claims", BLOCK, "`aud` 가 없다 — 이 토큰이 어디용인지 알 수 없다",
       "`aud`(대상)를 넣고, 검증기는 자기 audience 와 비교하세요", OIDC),
    _r("claim-aud-type", "claims", WARN, "`aud` 가 문자열·문자열 배열이 아니다",
       "`aud` 는 문자열 또는 문자열 배열입니다", RFC7519),
    _r("claim-aud-mismatch", "claims", BLOCK, "`aud` 가 기대한 대상과 겹치지 않는다",
       "다른 서비스용 토큰입니다 — 검증기는 자기 audience 만 받아들이세요", OIDC),
    _r("claim-aud-multi-no-azp", "claims", WARN, "`aud` 가 여럿인데 `azp` 가 없다",
       "대상이 둘 이상이면 `azp`(발급받은 클라이언트)를 넣어 어느 쪽이 요청자인지 표시하세요", OIDC),
    _r("claim-azp-mismatch", "claims", BLOCK, "`azp` 가 기대한 클라이언트와 다르다",
       "다른 클라이언트가 받은 토큰입니다 — `azp` 를 확인하세요", OIDC),
    _r("claim-nonce-missing", "claims", WARN, "요청에 nonce 를 보냈는데 ID 토큰에 없다",
       "nonce 를 넣고 ID 토큰의 nonce 와 비교하세요 — 재생(replay) 공격을 막습니다", OIDC),
    _r("claim-nonce-mismatch", "claims", BLOCK, "ID 토큰 `nonce` 가 요청한 값과 다르다",
       "다른 인증 요청의 토큰입니다 — 재생 공격일 수 있습니다", OIDC),
    _r("claim-jti-missing", "claims", NOTE, "`jti` 가 없다",
       "`jti`(토큰 id)를 넣으면 재생·폐기 목록을 만들 수 있습니다", RFC7519),
    _r("claim-auth-time-missing", "claims", WARN, "`max_age` 를 요청했는데 `auth_time` 이 없다",
       "인증이 얼마나 됐는지 알 수 없습니다 — `auth_time` 을 넣으세요", OIDC),
    _r("claim-auth-time-stale", "claims", BLOCK, "`auth_time` 이 `max_age` 보다 오래됐다",
       "재인증이 필요합니다 — `auth_time + max_age` 가 지금보다 과거입니다", OIDC),
    _r("claim-scope-missing", "claims", WARN, "액세스 토큰에 `scope` 가 없다",
       "`scope` 를 넣어 무엇을 할 수 있는지 토큰 자체에 적으세요", RFC9068),
    _r("claim-scope-type", "claims", WARN, "`scope` 가 문자열이 아니다",
       "`scope` 는 공백으로 나눈 문자열입니다 (배열이면 클라이언트마다 다르게 읽습니다)", RFC9068),
    _r("claim-email-unverified", "claims", WARN, "`email` 이 있는데 `email_verified` 가 true 가 아니다",
       "이메일을 신원으로 쓰지 마세요 — 검증된 이메일만 받으세요", OIDC),
    _r("claim-email-verified-type", "claims", WARN, "`email_verified` 가 불리언이 아니다",
       "문자열 `\"true\"` 는 참으로 읽히지 않는 언어가 있습니다 — 불리언으로 넣으세요", OIDC),
    _r("claim-groups-bloated", "claims", NOTE, "`groups` 가 200개를 넘는다",
       "토큰이 너무 커집니다 — 그룹은 필요한 것만 담거나 따로 조회하세요", RFC8725),
    _r("claim-time-out-of-range", "claims", WARN, "시각 클레임이 2000~2100년 밖이다",
       "초 단위(10자리)가 맞는지 확인하세요 — 밀리초·다른 단위를 잘못 넣었을 수 있습니다", RFC7519),

    # --------------------------------------------------------- signature (14)
    _r("sig-verify-ok", "signature", NOTE, "서명 검증을 통과했다",
       "이 키로는 서명이 맞습니다 — 클레임 검증도 따로 하세요 (서명이 맞다고 토큰이 유효한 건 아닙니다)", RFC7515),
    _r("sig-verify-failed", "signature", BLOCK, "서명 검증에 실패했다",
       "토큰이 변조됐거나 다른 키로 서명됐습니다 — 발급자·키 회전·alg 를 확인하세요", RFC7515),
    _r("sig-no-key", "signature", HOLD, "검증할 공개키가 없다 — 서명을 확인하지 못했다",
       "JWKS 를 불러오거나 kid 에 맞는 키를 넣으세요 — 확인하지 못한 토큰은 통과가 아닙니다", SRC_MCP),
    _r("sig-alg-not-allowed", "signature", BLOCK, "허용한 알고리즘 밖이다",
       "검증기가 허용 목록(예: RS256·ES256)으로 `alg` 를 고정해야 합니다", RFC8725),
    _r("sig-alg-unsupported", "signature", HOLD, "이 도구가 검증할 수 없는 알고리즘이다",
       "암호 라이브러리가 아는 RS·PS·ES·HS·EdDSA 만 검증합니다 — 나머지는 그 라이브러리로 확인하세요", RFC7518),
    _r("sig-key-rsa-small", "signature", BLOCK, "서명한 RSA 키가 2048비트 미만이다",
       "1024비트 RSA 는 깨집니다 — 2048비트 이상 키로 교체하세요", RFC7518),
    _r("sig-key-rsa-exponent-weak", "signature", WARN, "RSA 공개지수 `e` 가 65537 보다 작다",
       "`e=1`·`e=3` 같은 지수는 서명 위조에 취약합니다 — 65537(AQAB)을 쓰세요", RFC7518),
    _r("sig-key-ec-curve-weak", "signature", WARN, "EC 곡선이 P-256/384/521 이 아니다",
       "비표준 곡선(secp256k1 등)은 검증기 호환·검증이 약합니다 — NIST 곡선을 쓰세요", RFC7518),
    _r("sig-key-use-enc", "signature", WARN, "고른 JWKS 키가 `use: enc`(암호화용)다",
       "서명은 `use: sig` 키로 하세요 — 용도가 다른 키를 섞으면 검증기가 다르게 고릅니다", RFC7517),
    _r("sig-key-ops-no-verify", "signature", WARN, "고른 키의 `key_ops` 에 verify 가 없다",
       "`key_ops` 를 쓰면 서명 키에 `verify` 를 넣으세요", RFC7517),
    _r("sig-hmac-cracked", "signature", BLOCK, "HMAC 비밀키를 흔한 단어장에서 찾았다",
       "비밀이 뚫렸습니다 — 누구나 토큰을 만들 수 있습니다. 즉시 교체하고 비대칭 알고리즘으로", SRC_SKILL),
    _r("sig-hmac-no-secret", "signature", HOLD, "HS* 토큰인데 비밀키가 없어 서명을 확인하지 못했다",
       "HS* 는 검증 쪽이 비밀을 알아야 합니다 — 비밀을 주거나 비대칭 알고리즘으로", SRC_SKILL),
    _r("sig-hmac-not-in-wordlist", "signature", NOTE, "흔한 단어장에서는 비밀키가 나오지 않았다",
       "단어장에 없다고 강한 비밀은 아닙니다 — 긴 무작위 비밀(32바이트+)인지 따로 확인하세요", SRC_SKILL),
    _r("sig-multiple-candidate-keys", "signature", HOLD, "`kid` 없이 후보 키가 여럿이라 서명을 확인하지 못했다",
       "헤더에 `kid` 를 넣거나 검증기가 키 하나로 고정되게 하세요", RFC7515),

    # -------------------------------------------------------------- jwks (24)
    _r("jwks-empty", "jwks", BLOCK, "JWKS 에 키가 없다",
       "`keys` 배열이 비었습니다 — IdP 의 JWKS 를 다시 받으세요", RFC7517),
    _r("jwks-not-object", "jwks", BLOCK, "JWKS 가 JSON 객체가 아니다",
       "`{\"keys\":[…]}` 객체여야 합니다 — 다른 문서를 받았는지 확인하세요", RFC7517),
    _r("jwks-keys-not-array", "jwks", BLOCK, "JWKS `keys` 가 배열이 아니다",
       "`keys` 는 키 객체의 배열입니다", RFC7517),
    _r("jwks-key-not-object", "jwks", WARN, "JWKS 항목 중 객체가 아닌 것이 있다",
       "각 키는 `kty` 를 가진 객체여야 합니다", RFC7517),
    _r("jwks-kty-missing", "jwks", WARN, "키에 `kty` 가 없다",
       "`kty`(RSA·EC·OKP·oct)를 넣으세요 — 키 종류를 알아야 읽습니다", RFC7517),
    _r("jwks-kty-unknown", "jwks", WARN, "키 `kty` 가 RSA·EC·OKP·oct 가 아니다",
       "JWA 에 있는 키 종류만 쓰세요", RFC7518),
    _r("jwks-key-symmetric-public", "jwks", BLOCK, "공개 JWKS 에 대칭키(`kty: oct`)가 있다",
       "공개 JWKS 는 누구나 봅니다 — `k` 값을 본 사람은 누구나 HS 토큰을 서명할 수 있습니다. 공개 JWKS 에서 빼세요", RFC7517),
    _r("jwks-private-material", "jwks", BLOCK, "공개 JWKS 에 개인키 재료가 들어 있다",
       "`d`·`p`·`q`·`dp`·`dq`·`qi`·`oth` 같은 개인키 값은 절대 공개 JWKS 에 두지 마세요 — 즉시 그 키를 폐기하고 재발급하세요", RFC7517),
    _r("jwks-kid-missing", "jwks", WARN, "JWKS 키에 `kid` 가 없는 것이 있다",
       "`kid` 가 없으면 토큰 헤더의 `kid` 와 맞출 수 없습니다 — 특히 키가 여럿일 때", RFC7515),
    _r("jwks-kid-duplicate", "jwks", BLOCK, "JWKS 에 같은 `kid` 가 두 번 있다",
       "검증기가 어느 키를 고를지 달라집니다 — 같은 kid 를 쓰지 마세요", RFC7515),
    _r("jwks-kid-path-injection", "jwks", WARN, "JWKS `kid` 에 경로·URL 문자가 있다",
       "`kid` 는 불투명한 문자열이어야 합니다", SRC_SKILL),
    _r("jwks-key-params-missing", "jwks", WARN, "키 종류에 필요한 수학 값이 없거나 읽히지 않는다",
       "RSA 는 `n`·`e`, EC 는 `crv`·`x`·`y`, OKP 는 `crv`·`x` 가 필요합니다", RFC7518),
    _r("jwks-key-rsa-small", "jwks", BLOCK, "JWKS 에 2048비트 미만 RSA 키가 있다",
       "1024비트 RSA 키는 깨집니다 — 2048비트 이상으로 교체하세요", RFC7518),
    _r("jwks-key-ec-curve-weak", "jwks", WARN, "JWKS 에 P-256/384/521 이 아닌 EC 키가 있다",
       "NIST 곡선(P-256·P-384·P-521)을 쓰세요", RFC7518),
    _r("jwks-key-use-unknown", "jwks", WARN, "키 `use` 가 sig·enc 가 아니다",
       "공개 키 용도는 `sig` 또는 `enc` 입니다", RFC7518),
    _r("jwks-key-alg-unknown", "jwks", WARN, "키 `alg` 가 JWA 목록에 없다",
       "표준 JWS 알고리즘 이름을 쓰세요 — 모르는 이름은 검증기가 건너뜁니다", RFC7518),
    _r("jwks-key-alg-kty-mismatch", "jwks", BLOCK, "키 `alg` 와 `kty` 가 맞지 않는다",
       "예: `kty: EC` 인데 `alg: RS256` — 이 키로는 서명을 검증할 수 없습니다", RFC7518),
    _r("jwks-x5c-invalid", "jwks", WARN, "`x5c` 인증서를 읽지 못했다",
       "`x5c` 는 base64 DER 인증서 배열입니다 — 깨졌거나 다른 형식입니다", RFC7515),
    _r("jwks-x5c-expired", "jwks", BLOCK, "`x5c` 인증서가 만료됐다",
       "만료된 인증서를 붙인 키는 폐기·교체하세요", RFC7515),
    _r("jwks-x5c-not-yet-valid", "jwks", WARN, "`x5c` 인증서가 아직 유효 전이다",
       "서버 시계·인증서 유효기간을 확인하세요", RFC7515),
    _r("jwks-x5c-key-mismatch", "jwks", BLOCK, "`x5c` 인증서의 공개키가 JWK 와 다르다",
       "인증서와 JWK 의 키가 다릅니다 — 검증기가 어느 쪽을 믿을지 갈립니다. 한쪽을 고치세요", RFC7515),
    _r("jwks-no-sig-key", "jwks", BLOCK, "JWKS 에 서명용(`use: sig` 또는 종류 불명) 키가 없다",
       "모든 키가 `use: enc` 입니다 — 서명 검증용 키를 JWKS 에 넣으세요", RFC7515),
    _r("jwks-key-duplicate-material", "jwks", WARN, "JWKS 에 같은 키 재료(n/e·x/y)가 두 번 있다",
       "kid 만 다른 같은 키입니다 — 회전 중이면 오래된 것을 빼세요", RFC7515),
    _r("jwks-key-ops-unknown", "jwks", WARN, "키 `key_ops` 에 모르는 값이 있다",
       "sign·verify·encrypt·decrypt·wrapKey·unwrapKey·deriveKey·deriveBits 만 씁니다", RFC7517),

    # --------------------------------------------------------- discovery (50)
    _r("disc-not-object", "discovery", BLOCK, "discovery 문서가 JSON 객체가 아니다",
       "`/.well-known/openid-configuration` 이 JSON 문서를 주는지 확인하세요 — HTML 오류 페이지를 받았을 수 있습니다", DISC),
    _r("disc-issuer-missing", "discovery", BLOCK, "discovery 문서에 `issuer` 가 없다",
       "`issuer` 는 필수입니다 — OIDC Discovery 1.0 은 이 값이 조회 URL 과 같아야 한다고 요구합니다", DISC),
    _r("disc-issuer-not-url", "discovery", BLOCK, "`issuer` 가 URL 이 아니다",
       "`https://…` 절대 URL 이어야 합니다", DISC),
    _r("disc-issuer-not-https", "discovery", BLOCK, "`issuer` 가 https 가 아니다",
       "임베디드 예외(localhost)를 빼면 https 여야 합니다", DISC),
    _r("disc-issuer-localhost", "discovery", NOTE, "`issuer` 가 로컬 개발 주소다",
       "운영 설정에 로컬 주소가 들어가지 않게 하세요", DISC),
    _r("disc-issuer-mismatch-source", "discovery", BLOCK, "문서의 `issuer` 가 조회한 URL 과 다르다",
       "OIDC Discovery 1.0 4.3: issuer 는 조회 URL 에서 `/.well-known/openid-configuration` 을 뺀 값과 문자 그대로 같아야 합니다", DISC),
    _r("disc-issuer-trailing-slash", "discovery", WARN, "`issuer` 가 `/` 로 끝난다",
       "끝 슬래시 하나로 토큰 `iss` 와 안 맞는 일이 잦습니다 — IdP 가 정한 형태를 쓰고 검증 기준도 같은 문자열로", DISC),
    _r("disc-issuer-query-fragment", "discovery", WARN, "`issuer` 에 query·fragment 가 있다",
       "issuer 는 query·fragment 없는 URL 이어야 합니다", DISC),
    _r("disc-jwks-uri-missing", "discovery", BLOCK, "`jwks_uri` 가 없다",
       "서명 검증용 키를 찾을 수 없습니다 — `jwks_uri` 를 넣으세요", DISC),
    _r("disc-jwks-uri-not-https", "discovery", BLOCK, "`jwks_uri` 가 https 가 아니다",
       "키를 평문으로 받으면 중간자가 바꿔치기할 수 있습니다", DISC),
    _r("disc-jwks-uri-cross-origin", "discovery", WARN, "`jwks_uri` 가 issuer 와 다른 origin 이다",
       "CDN 등 의도한 것인지 확인하세요 — 의도가 아니면 issuer 와 같은 호스트로", DISC),
    _r("disc-authz-endpoint-missing", "discovery", BLOCK, "`authorization_endpoint` 가 없다",
       "인가 코드 흐름을 시작할 주소가 없습니다", DISC),
    _r("disc-authz-endpoint-not-https", "discovery", BLOCK, "`authorization_endpoint` 가 https 가 아니다",
       "인가 코드·토큰이 평문으로 흐릅니다", DISC),
    _r("disc-authz-endpoint-cross-origin", "discovery", NOTE, "`authorization_endpoint` 가 issuer 와 다른 origin 이다",
       "멀티 호스트 IdP 에서는 흔합니다 — 리디렉트 URI 검증을 IdP 에 맡기세요", DISC),
    _r("disc-token-endpoint-missing", "discovery", BLOCK, "`token_endpoint` 가 없다",
       "코드를 토큰으로 바꿀 주소가 없습니다", DISC),
    _r("disc-token-endpoint-not-https", "discovery", BLOCK, "`token_endpoint` 가 https 가 아니다",
       "토큰이 평문으로 오갑니다", DISC),
    _r("disc-userinfo-endpoint-not-https", "discovery", BLOCK, "`userinfo_endpoint` 가 https 가 아니다",
       "액세스 토큰을 평문으로 보내게 됩니다", DISC),
    _r("disc-other-endpoint-not-https", "discovery", WARN, "다른 endpoint 가 https 가 아니다",
       "introspection·revocation·registration·end_session·frontchannel 모두 https 여야 합니다", DISC),
    _r("disc-endpoint-relative", "discovery", WARN, "endpoint 가 절대 URL 이 아니다",
       "discovery 의 endpoint 는 모두 절대 URL 이어야 합니다", DISC),
    _r("disc-pkce-missing", "discovery", BLOCK, "`code_challenge_methods_supported` 가 없다 — PKCE 를 모른다",
       "OAuth 2.1·MCP 는 PKCE S256 을 요구합니다 — IdP 가 PKCE 를 지원하는지 문서에 적어야 합니다", RFC9700),
    _r("disc-pkce-no-s256", "discovery", BLOCK, "PKCE `S256` 이 없다",
       "`plain` 만 있으면 코드 가로채기에 약합니다 — S256 을 켜세요", RFC9700),
    _r("disc-pkce-plain", "discovery", WARN, "PKCE `plain` 도 허용한다",
       "`plain` 은 코드와 challenge 가 같습니다 — S256 만 허용하세요", RFC9700),
    _r("disc-pkce-foreign-values", "discovery", WARN, "`code_challenge_methods_supported` 에 S256/plain 아닌 값이 있다",
       "서명 알고리즘이름(RS256 등)을 잘못 넣은 경우가 있습니다 — `S256` 만 남기세요", RFC9700),
    _r("disc-response-code-missing", "discovery", BLOCK, "`response_types_supported` 에 `code` 가 없다",
       "인가 코드 흐름을 받을 수 없습니다 — `code` 를 넣으세요", OIDC),
    _r("disc-response-implicit", "discovery", BLOCK, "implicit 흐름(`token`·`id_token`)을 지원한다고 적혀 있다",
       "토큰이 프론트 채널 URL 에 실립니다 — `code` 만 남기세요 (MCP·OAuth 2.1 은 implicit 금지)", RFC9700),
    _r("disc-grant-types-missing", "discovery", WARN, "`grant_types_supported` 가 없다",
       "기본값은 `authorization_code` 와 `implicit` 입니다 — 문서에 `authorization_code` 만 적어 implicit 를 끄세요", DISC),
    _r("disc-grant-implicit", "discovery", BLOCK, "`grant_types_supported` 에 `implicit` 이 있다",
       "implicit grant 를 끄세요", RFC9700),
    _r("disc-grant-password", "discovery", WARN, "`grant_types_supported` 에 `password` 가 있다",
       "비밀번호 그랜트는 OAuth 2.1 에서 빠졌습니다 — 인가 코드 + PKCE 로", RFC9700),
    _r("disc-idtoken-alg-missing", "discovery", WARN, "`id_token_signing_alg_values_supported` 가 없다",
       "OIDC Discovery 필수 필드입니다 — 지원 서명 알고리즘을 적으세요", DISC),
    _r("disc-idtoken-alg-none", "discovery", BLOCK, "ID 토큰에 `none` 서명을 허용한다고 적혀 있다",
       "서명 없는 ID 토큰은 위조할 수 있습니다 — `none` 을 빼세요", RFC8725),
    _r("disc-idtoken-alg-hs", "discovery", WARN, "ID 토큰에 HS* 대칭 서명이 있다",
       "HS 는 클라이언트 비밀로 서명합니다 — 공개 클라이언트에는 쓸 수 없습니다. 비대칭(RS256/ES256)을 쓰세요", OIDC),
    _r("disc-idtoken-alg-unknown", "discovery", WARN, "ID 토큰 서명 목록에 JWA 밖의 알고리즘이 있다",
       "표준 JWS 알고리즘만 남기세요 — 모르는 이름은 검증기를 멈추게 합니다", RFC7518),
    _r("disc-subject-types-missing", "discovery", WARN, "`subject_types_supported` 가 없다",
       "OIDC Discovery 필수 필드입니다 — `public`·`pairwise` 를 적으세요", DISC),
    _r("disc-subject-public-only", "discovery", NOTE, "`subject_types_supported` 가 `public` 뿐이다",
       "여러 클라이언트가 같은 `sub` 를 받습니다 — 필요하면 `pairwise` 를 켜세요", OIDC),
    _r("disc-scopes-missing", "discovery", NOTE, "`scopes_supported` 가 없다",
       "지원 스코프를 적으면 클라이언트가 추측하지 않습니다", DISC),
    _r("disc-scopes-no-openid", "discovery", NOTE, "`scopes_supported` 에 `openid` 가 없다",
       "OIDC Discovery 1.0 은 `labels: [openid]`(OpenID Connect 1.0 을 지원하면 필수)를 요구합니다", DISC),
    _r("disc-scopes-no-offline", "discovery", NOTE, "`scopes_supported` 에 `offline_access` 가 없다",
       "리프레시 토큰이 필요하면 `offline_access` 를 문서에 넣으세요", DISC),
    _r("disc-claims-supported-missing", "discovery", NOTE, "`claims_supported` 가 없다",
       "지원 클레임을 적으면 클라이언트가 기대를 맞춥니다", DISC),
    _r("disc-token-auth-methods-missing", "discovery", NOTE, "`token_endpoint_auth_methods_supported` 가 없다",
       "기본값은 `client_secret_basic` 입니다 — 문서에 적으면 클라이언트가 추측하지 않습니다", DISC),
    _r("disc-token-auth-none", "discovery", NOTE, "토큰 endpoint 가 `none`(공개 클라이언트)을 허용한다",
       "PKCE S256 과 함께라면 정상입니다 — PKCE 없이 `none` 은 막았는지 확인하세요", RFC9700),
    _r("disc-token-auth-none-no-pkce", "discovery", BLOCK, "`none` 인증을 허용하는데 PKCE S256 이 없다",
       "공개 클라이언트의 인가 코드를 누구나 가로채 토큰으로 바꿀 수 있습니다 — S256 을 켜거나 비밀 인증을 요구하세요", RFC9700),
    _r("disc-token-auth-unknown", "discovery", WARN, "`token_endpoint_auth_methods_supported` 에 모르는 이름이 있다",
       "`client_secret_basic`·`client_secret_post`·`private_key_jwt`·`client_secret_jwt`·`none` 같은 이름만 씁니다", RFC8414),
    _r("disc-registration-endpoint-not-https", "discovery", BLOCK, "`registration_endpoint` 가 https 가 아니다",
       "클라이언트 비밀을 평문으로 주고받게 됩니다", RFC8414),
    _r("disc-registration-open", "discovery", NOTE, "동적 등록 endpoint 가 있다",
       "초기 액세스 토큰·레이트 리밋·허용 redirect URI 정책을 확인하세요 — 열린 등록은 남용되기 쉽습니다", RFC8414),
    _r("disc-iss-param-missing", "discovery", WARN, "`authorization_response_iss_parameter_supported` 가 true 가 아니다",
       "RFC 9207 `iss` 파라미터로 IdP 혼동(mix-up) 공격을 막습니다 — 지원하면 true 로 적으세요", RFC9207),
    _r("disc-introspection-not-https", "discovery", WARN, "`introspection_endpoint` 가 https 가 아니다",
       "토큰 introspection 도 https 여야 합니다", RFC8414),
    _r("disc-revocation-not-https", "discovery", WARN, "`revocation_endpoint` 가 https 가 아니다",
       "토큰 폐기도 https 여야 합니다", RFC8414),
    _r("disc-end-session-not-https", "discovery", WARN, "`end_session_endpoint` 가 https 가 아니다",
       "로그아웃도 https 여야 합니다", OIDC),
    _r("disc-frontchannel-not-https", "discovery", WARN, "`frontchannel_logout_uri` 가 https 가 아니다",
       "프론트채널 로그아웃은 https 여야 합니다", OIDC),
    _r("disc-dpop-supported", "discovery", NOTE, "DPoP(`dpop_signing_alg_values_supported`)를 지원한다",
       "DPoP 를 쓰면 유출된 액세스 토큰을 다른 클라이언트가 다시 쓸 수 없습니다 (RFC 9449)", RFC8414),
    _r("disc-mtls-bound", "discovery", NOTE, "`tls_client_certificate_bound_access_tokens: true` — mTLS 바인딩",
       "토큰이 클라이언트 인증서에 묶입니다 (RFC 8705)", RFC8414),

    # --------------------------------------------------------------- mcp (9)
    _r("mcp-pr-not-object", "mcp", BLOCK, "리소스 메타데이터가 JSON 객체가 아니다",
       "`/.well-known/oauth-protected-resource` 는 JSON 문서를 줘야 합니다", RFC9728),
    _r("mcp-pr-resource-missing", "mcp", BLOCK, "리소스 메타데이터에 `resource` 가 없다",
       "`resource` 는 필수입니다 — 이 메타데이터가 어느 MCP endpoint 것이지 적습니다", RFC9728),
    _r("mcp-pr-resource-not-https", "mcp", BLOCK, "`resource` 가 https 가 아니다",
       "리소스 식별자는 https URL 이어야 합니다", RFC9728),
    _r("mcp-pr-resource-mismatch", "mcp", BLOCK, "`resource` 가 기대한 MCP endpoint 와 다르다",
       "토큰의 `aud` 가 이 값과 비교됩니다 — endpoint URL 과 문자 그대로 같아야 합니다", RFC9728),
    _r("mcp-pr-auth-servers-missing", "mcp", BLOCK, "`authorization_servers` 가 없다",
       "클라이언트가 어느 IdP 로 로그인할지 알 수 없습니다 — issuer URL 을 적으세요", RFC9728),
    _r("mcp-pr-auth-server-not-https", "mcp", BLOCK, "`authorization_servers` 에 https 가 아닌 주소가 있다",
       "인가 서버는 https issuer 여야 합니다", RFC9728),
    _r("mcp-pr-auth-server-not-issuer", "mcp", WARN, "`authorization_servers` 가 discovery 의 issuer 와 맞지 않는다",
       "둘 중 하나가 틀립니다 — issuer 문자열을 똑같이 맞추세요", MCP),
    _r("mcp-pr-bearer-not-header", "mcp", WARN, "`bearer_methods_supported` 에 `header` 가 없다",
       "MCP 는 `Authorization: Bearer` 헤더를 씁니다 — `header` 를 넣으세요", RFC9728),
    _r("mcp-pr-scopes-missing", "mcp", NOTE, "리소스 메타데이터에 `scopes_supported` 가 없다",
       "필요한 스코프를 적으면 클라이언트가 최소 권한으로 요청합니다", RFC9728),

    # ------------------------------------------------------------- policy (12)
    _r("policy-expected-missing", "policy", HOLD, "검증 기준(issuer·audience)이 없다 — 기대값 없이 토큰을 통과시킬 수 없다",
       "set_expected 로 기대한 issuer·audience 를 주세요 — 토큰의 `iss` 를 토큰에서 읽어 기준으로 삼지 않습니다", SRC_MCP),
    _r("policy-issuer-missing", "policy", HOLD, "검증 기준에 `issuer` 가 없다",
       "`iss` 는 토큰 밖에서 정해야 합니다 — 기대한 발급자를 넣으세요 (토큰이 말하는 issuer 를 믿지 마세요)", OIDC),
    _r("policy-issuer-not-https", "policy", WARN, "검증 기준 `issuer` 가 https 가 아니다",
       "운영 발급자는 https 입니다 — localhost 개발 설정인지 확인하세요", OIDC),
    _r("policy-issuer-trailing-slash", "policy", WARN, "검증 기준 `issuer` 가 `/` 로 끝난다",
       "토큰 `iss` 와 정확히 같은지 확인하세요 — 슬래시 하나로 모두 거부될 수 있습니다", OIDC),
    _r("policy-audience-missing", "policy", HOLD, "검증 기준에 `audience` 가 없다",
       "내 서비스용 토큰인지 확인할 수 없습니다 — 기대한 audience 를 넣으세요", OIDC),
    _r("policy-allowed-algs-missing", "policy", NOTE, "허용 알고리즘 목록이 없다",
       "기본으로 `none`·HS* 를 막고 비대칭을 권합니다 — 허용 목록을 명시하세요", RFC8725),
    _r("policy-allowed-algs-weak", "policy", WARN, "허용 알고리즘에 `none`·HS* 가 있다",
       "검증기가 `alg` 를 고정해야 합니다 — `none` 은 절대, HS* 는 비밀이 공유될 때만", RFC8725),
    _r("policy-leeway-large", "policy", WARN, "시계 여유(`leeway`)가 300초를 넘는다",
       "만료된 토큰이 오래 살아남습니다 — 30~60초로 줄이세요", RFC7519),
    _r("policy-leeway-negative", "policy", WARN, "시계 여유가 음수다",
       "만료를 앞당겨 정상 토큰을 거부합니다 — 0 이상으로", RFC7519),
    _r("policy-max-lifetime-long", "policy", WARN, "최대 수명 기준이 24시간을 넘는다",
       "액세스 토큰은 짧게 — 기준을 1시간 안팎으로", RFC9700),
    _r("policy-now-missing", "policy", NOTE, "기준 시각(`now`)을 주지 않아 지금 시각을 썼다",
       "재현하려면 `now` 를 고정하세요", RFC7519),
    _r("policy-required-scope-missing", "policy", BLOCK, "액세스 토큰에 필요한 `scope` 가 없다",
       "필요한 스코프를 모두 가진 토큰만 받으세요", MCP),
]

RULES: dict[str, Rule] = {r.id: r for r in _ALL}


def catalog_lines(area: str | None = None) -> list[str]:
    lines: list[str] = []
    areas = [area] if area else AREA_ORDER
    for a in areas:
        items = [r for r in _ALL if r.area == a]
        if not items:
            continue
        counts = severity_counts(items)
        lines.append(f"── {a} · {AREA_KO[a]} ({len(items)}종 · 막음 {counts[BLOCK]} · 주의 {counts[WARN]} · "
                     f"참고 {counts[NOTE]} · 확인 {counts[HOLD]})")
        for r in items:
            lines.append(f"  [{r.severity:<5}] {r.id:<36} {r.title}")
    lines.append(f"합계: 규칙 {len(_ALL)}종 (막음 {sum(1 for r in _ALL if r.severity == BLOCK)} · "
                 f"주의 {sum(1 for r in _ALL if r.severity == WARN)} · 참고 {sum(1 for r in _ALL if r.severity == NOTE)} · "
                 f"확인 {sum(1 for r in _ALL if r.severity == HOLD)})")
    return lines


def severity_counts(rules) -> dict:
    counts = {BLOCK: 0, WARN: 0, NOTE: 0, HOLD: 0}
    for r in rules:
        counts[r.severity] += 1
    return counts


def area_counts(rules) -> dict:
    return {a: sum(1 for r in rules if r.area == a) for a in AREA_ORDER if any(r.area == a for r in rules)}
