"""The rule book — what makes a QR code fail before it is printed or posted.

Each rule is a small predicate over an ``Audit`` (reader measurements + payload +
camera probe) with its severity (block / warn / info), a plain-Korean title,
when the rule is fine, and what to do about it. The guard never turns an unknown
into a pass: if geometry could not be read, ``no-symbol`` holds the verdict.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

BLOCK, WARN, INFO = "block", "warn", "info"
SCORE_PENALTY = {BLOCK: 25, WARN: 8, INFO: 0}


@dataclass(frozen=True)
class Rule:
    id: str
    group: str
    severity: str
    title: str
    fine_when: str
    advice: str
    check: Callable[[object], bool]


RULES: list[Rule] = []
_BY_ID: dict[str, Rule] = {}


def rule(id: str, group: str, severity: str, title: str, fine_when: str, advice: str):
    def deco(fn):
        r = Rule(id, group, severity, title, fine_when, advice, fn)
        RULES.append(r)
        _BY_ID[id] = r
        return fn
    return deco


def _found(a) -> bool:
    return bool(a.reader.geometry.found)


def _fmt(a):
    return a.reader.format


def _con(a):
    return a.reader.contrast


def _dec(a):
    return a.reader.decode


def _probe_trial(a, condition: str):
    if a.probe is None or not a.probe.tested:
        return None
    return a.probe.trial(condition)


# ------------------------------------------------------------------ geometry

@rule("no-symbol", "geometry", BLOCK, "QR 기호를 찾지 못했다",
      "이미지에서 격자 사각형을 찾고 21~177 모듈 격자로 읽혔을 때",
      "여백·기울어짐·흐림을 줄이거나 원본 PNG 를 다시 넣으세요. 찾지 못한 것은 통과가 아닙니다.")
def _no_symbol(a):
    return not _found(a)


@rule("finder-damaged", "geometry", BLOCK, "찾기 패턴(모서리 7×7)이 깨졌다",
      "세 모서리 찾기 패턴 일치율이 모두 90% 이상",
      "모서리 세 곳(왼쪽 위·오른쪽 위·왼쪽 아래)이 온전한 원본으로 다시 만드세요.")
def _finder_damaged(a):
    return _found(a) and min(a.reader.geometry.finder or [1.0]) < 0.90


@rule("finder-worn", "geometry", WARN, "찾기 패턴 일부가 어긋난다",
      "세 찾기 패턴 일치율이 모두 100%",
      "로고·스티커로 모서리를 가리지 않았는지 보고, 가리려면 Q/H 정정으로 다시 만드세요.")
def _finder_worn(a):
    return _found(a) and 0.90 <= min(a.reader.geometry.finder or [1.0]) < 1.0


@rule("timing-broken", "geometry", WARN, "타이밍 패턴(6행·6열 줄무늬)이 어긋난다",
      "타이밍 패턴 일치율 90% 이상",
      "격자 한가운데의 흑백 교대 줄이 유지되도록 원본에서 다시 출력하세요.")
def _timing_broken(a):
    return _found(a) and (a.reader.geometry.timing or 0.0) < 0.90


@rule("alignment-broken", "geometry", WARN, "정렬 패턴(버전 2 이상)이 어긋난다",
      "정렬 패턴 일치율 90% 이상 (버전 1은 해당 없음)",
      "작은 정사각형 무늬가 깨졌습니다. 해상도·인쇄를 높여 다시 만드세요.")
def _alignment_broken(a):
    al = a.reader.geometry.alignment
    return _found(a) and al is not None and al < 0.90


@rule("version-too-dense", "geometry", WARN, "모듈 수가 많다 (버전 15 이상)",
      "버전 14 이하 (한 변 73 모듈 이하)",
      "주소를 줄이거나( 추적 파라미터 제거) 짧은 URL 로 바꾸면 모듈이 커집니다.")
def _version_dense(a):
    return _found(a) and (a.reader.geometry.version or 0) >= 15


@rule("grid-tilted", "geometry", INFO, "기울어진 사각형으로 읽었다",
      "정면·축과 나란한 사각형",
      "정면 정렬 이미지가 아니어도 읽혔습니다. 실제 인쇄물 사진일 수 있습니다.")
def _grid_tilted(a):
    return _found(a) and a.reader.geometry.rotated_deg is not None and abs(a.reader.geometry.rotated_deg) > 1.0


@rule("soft-modules", "geometry", WARN, "모듈 경계가 흐릿하다",
      "모듈 안쪽 밝기 번짐(softness) 0.12 이하",
      "비정수 배율로 줄이거나 재압축한 이미지입니다. 정수 배율 원본에서 다시 출력하세요.")
def _soft_modules(a):
    return _found(a) and (a.reader.geometry.softness or 0.0) > 0.12


@rule("cropped-symbol", "geometry", BLOCK, "기호가 이미지 가장자리에 잘려 붙어 있다",
      "네 변 모두 기호 바깥 여백이 1 모듈 이상",
      "여백(조용한 칸)을 4 모듈 이상으로 다시 만드세요.")
def _cropped(a):
    return _found(a) and bool(a.reader.geometry.cropped)


@rule("dark-module-off", "geometry", WARN, "고정 어두운 모듈이 안 어둡다",
      "오른쪽 아래 고정 모듈(8열, 아래에서 8번째)이 어두울 때",
      "규격상 항상 검은 모듈입니다. 흰색·반전 색으로 바꾸지 말고 원본으로 다시 만드세요.")
def _dark_module_off(a):
    return _found(a) and _fmt(a) is not None and not _fmt(a).dark_module


@rule("data-balance-off", "geometry", WARN, "데이터 영역의 흑백 비율이 한쪽으로 쏠렸다",
      "데이터 영역 검은 모듈 비율 35~65%",
      "마스크가 잘못 적용됐거나 손상됐을 수 있습니다. 원본 생성기에서 다시 만드세요.")
def _balance_off(a):
    ratio = a.reader.geometry.data_dark_ratio
    return _found(a) and ratio is not None and not (0.35 <= ratio <= 0.65)


# --------------------------------------------------------------------- quiet

@rule("quiet-zone-missing", "quiet", BLOCK, "조용한 칸(여백)이 없다",
      "네 변 모두 4 모듈 이상의 조용한 칸",
      "기호 둘레에 최소 4 모듈 흰 여백을 두세요. 잘라 붙이면 카메라가 기호를 못 찾습니다.")
def _quiet_missing(a):
    q = a.reader.geometry.quiet_modules
    return _found(a) and q is not None and min(q.values()) < 1.0


@rule("quiet-zone-short", "quiet", BLOCK, "조용한 칸이 4 모듈보다 좁다",
      "네 변 모두 4 모듈 이상의 조용한 칸",
      "규격은 4 모듈입니다. 4 모듈 이상으로 여백을 다시 넣으세요.")
def _quiet_short(a):
    q = a.reader.geometry.quiet_modules
    return _found(a) and q is not None and 1.0 <= min(q.values()) < 3.6


@rule("quiet-zone-uneven", "quiet", WARN, "조용한 칸이 네 변에서 고르지 않다",
      "네 변의 조용한 칸 차이가 2 모듈 미만",
      "기호를 가운데에 두고 네 변 여백을 같게 맞추세요.")
def _quiet_uneven(a):
    q = a.reader.geometry.quiet_modules
    return _found(a) and q is not None and min(q.values()) >= 3.6 and (max(q.values()) - min(q.values())) >= 2.0


@rule("transparent-background", "quiet", WARN, "배경이 투명하다",
      "불투명한 흰 배경",
      "투명 PNG 는 어두운 화면·검은 옷에서 보이지 않습니다. 흰 배경으로 합쳐 저장하세요.")
def _transparent(a):
    return _found(a) and _con(a) is not None and _con(a).transparent_background


# -------------------------------------------------------------------- format

@rule("format-unreadable", "format", BLOCK, "형식 정보(15비트)를 읽지 못했다",
      "형식 정보 두 복사본 중 하나라도 BCH 오류 정정 3비트 이내로 읽힐 때",
      "모서리 옆 형식 띠가 가리지 않았는지 보고, Q/H 정정으로 다시 만드세요.")
def _format_unreadable(a):
    f = _fmt(a)
    return _found(a) and (f is None or f.usage == "none")


@rule("format-brute-recovered", "format", WARN, "형식 정보 없이 32가지 조합으로 겨우 읽었다",
      "형식 정보를 그대로 읽었을 때",
      "형식 띠가 손상됐습니다. 인쇄본을 다시 만드세요.")
def _format_brute(a):
    f = _fmt(a)
    return _found(a) and f is not None and f.usage == "brute-force"


@rule("format-copies-differ", "format", WARN, "형식 정보 두 복사본이 서로 다르다",
      "두 복사본이 같은 정정 수준·마스크를 가리킬 때",
      "한쪽 형식 띠가 손상됐습니다. 다시 출력하세요.")
def _format_differ(a):
    f = _fmt(a)
    return _found(a) and f is not None and f.level is not None and not f.copies_agree


@rule("format-bch-corrected", "format", INFO, "형식 정보에 비트 오류가 있어 정정해 읽었다",
      "형식 정보 오류 0비트",
      "복구됐지만 형식 띠에 흠이 있다는 뜻입니다. 인쇄 상태를 확인하세요.")
def _format_bch(a):
    f = _fmt(a)
    return _found(a) and f is not None and f.bch_corrected


@rule("ecc-l", "format", WARN, "오류 정정이 L(7%)뿐이다",
      "정정 수준 Q(25%) 이상, 인쇄·스티커는 H(30%)",
      "같은 내용으로 Q 또는 H 로 다시 만들면 오염·로고·각도에 버팁니다.")
def _ecc_l(a):
    f = _fmt(a)
    return _found(a) and f is not None and f.level == "L"


@rule("ecc-m", "format", INFO, "오류 정정이 M(15%)이다",
      "정정 수준 Q(25%) 이상 권장",
      "인쇄하거나 작게 붙일 거라면 Q/H 가 안전합니다.")
def _ecc_m(a):
    f = _fmt(a)
    return _found(a) and f is not None and f.level == "M"


@rule("version-info-bad", "format", WARN, "버전 정보(버전 7 이상)가 어긋난다",
      "버전 6 이하이거나 두 버전 정보 블록이 격자 크기와 일치",
      "버전 정보 블록이 손상됐습니다. 다시 만드세요.")
def _version_bad(a):
    f = _fmt(a)
    return _found(a) and f is not None and f.version_info_ok is False


@rule("payload-near-capacity", "format", INFO, "데이터가 정원에 거의 찼다",
      "데이터 정원의 92% 미만 사용",
      "여유가 적으면 마스크·여백이 조금만 틀어져도 읽힙니다. 정정 수준을 올리거나 내용을 줄이세요.")
def _near_capacity(a):
    return _found(a) and _dec(a).used_capacity >= 0.92


# ------------------------------------------------------------------ contrast

@rule("low-contrast", "contrast", BLOCK, "명암비가 3:1 미만이다",
      "전경/배경 명암비 4.5:1 이상 (최소 3:1)",
      "진한 검정 모듈과 흰 배경으로 바꾸세요. 회색·파스텔은 카메라에서 묻힙니다.")
def _low_contrast(a):
    c = _con(a)
    return _found(a) and c is not None and c.ratio < 3.0


@rule("contrast-thin", "contrast", WARN, "명암비가 3:1~4.5:1 로 얇다",
      "전경/배경 명암비 4.5:1 이상",
      "모듈·배경을 더 진하게. 컬러보다 검정-흰색이 안전합니다.")
def _contrast_thin(a):
    c = _con(a)
    return _found(a) and c is not None and 3.0 <= c.ratio < 4.5


@rule("inverted-code", "contrast", WARN, "밝은 모듈에 어두운 배경(반전)이다",
      "어두운 모듈 · 밝은 배경",
      "일부 스캐너·구형 카메라는 반전 코드를 못 읽습니다. 검정 모듈·흰 배경으로 다시 만드세요.")
def _inverted(a):
    c = _con(a)
    return _found(a) and c is not None and c.inverted


@rule("colored-modules", "contrast", WARN, "모듈이 유색이다",
      "무채색(검정) 모듈 — 채도 0.35 이하",
      "인쇄 잉크·조명에 따라 명암이 뒤집힐 수 있습니다. 검정에 가깝게 바꾸세요.")
def _colored_modules(a):
    c = _con(a)
    return _found(a) and c is not None and c.dark_saturation > 0.35


@rule("colored-background", "contrast", WARN, "배경이 유색이다",
      "흰색 배경 — 채도 0.20 이하",
      "흰 배경이 스캐너의 기본 전제입니다. 유색 배경은 대비를 낮춥니다.")
def _colored_background(a):
    c = _con(a)
    return _found(a) and c is not None and c.light_saturation > 0.20


# --------------------------------------------------------------------- print

@rule("module-under-3px", "print", BLOCK, "모듈이 3픽셀 미만이다",
      "디지털용도 모듈 5픽셀 이상, 인쇄용은 300DPI 기준 0.5mm(약 6px) 이상",
      "모듈 배율을 키워 다시 저장하세요. 화면에서도 작은 코드는 흐려집니다.")
def _module_under_3(a):
    mp = a.reader.geometry.module_px
    return _found(a) and mp is not None and mp < 3.0


@rule("module-under-5px", "print", WARN, "모듈이 5픽셀 미만이다",
      "모듈 5픽셀 이상",
      "인쇄하면 모듈이 0.5mm 보다 작아질 수 있습니다. 배율을 키우세요.")
def _module_under_5(a):
    mp = a.reader.geometry.module_px
    return _found(a) and mp is not None and 3.0 <= mp < 5.0


# ------------------------------------------------------------------- payload

@rule("payload-too-long", "payload", WARN, "내용이 800바이트 이상으로 길다",
      "800바이트 미만",
      "내용을 줄이거나 짧은 주소로 바꾸세요. 길수록 버전·모듈이 많아집니다.")
def _payload_long(a):
    return a.payload is not None and a.payload.byte_len >= 800


@rule("payload-control-chars", "payload", WARN, "제어 문자가 들어 있다",
      "출력 가능한 문자와 줄바꿈만",
      "보이지 않는 문자가 들어가면 일부 앱이 내용을 자릅니다. 지우세요.")
def _control_chars(a):
    return a.payload is not None and a.payload.control_chars


@rule("plain-text-payload", "payload", INFO, "주소·구조화 데이터가 아닌 일반 글자다",
      "URL·WiFi·연락처 등 구조화된 내용",
      "스캔하면 글자만 보입니다. 의도한 것이 맞는지 확인하세요.")
def _plain_text(a):
    return a.payload is not None and a.payload.kind == "text"


@rule("malformed-url", "payload", BLOCK, "주소 형식이 깨졌다",
      "스킴과 호스트가 있는 올바른 URL",
      "스캔하면 열리지 않습니다. 주소를 고쳐 다시 만드세요.")
def _malformed_url(a):
    return a.payload is not None and "malformed-url" in a.payload.url_risks


@rule("url-http", "payload", WARN, "https 가 아니라 http 주소다",
      "https:// 주소",
      "전송 구간이 암호화되지 않습니다. https 로 바꾸거나 리다이렉트를 확인하세요.")
def _url_http(a):
    return a.payload is not None and "http" in a.payload.url_risks


@rule("url-shortener", "payload", WARN, "단축 주소다 — 최종 목적지가 숨는다",
      "최종 주소를 그대로 적은 URL",
      "인쇄물이면 최종 주소로 바꾸거나, 목적지를 함께 적어 두세요(피싱 오인 방지).")
def _url_shortener(a):
    return a.payload is not None and "shortener" in a.payload.url_risks


@rule("url-ip-literal", "payload", WARN, "호스트가 IP 주소다",
      "도메인 이름 호스트",
      "IP 주소는 옮기거나 만료되면 끊기고 사칭에 쓰입니다. 도메인으로 바꾸세요.")
def _url_ip(a):
    return a.payload is not None and "ip-literal" in a.payload.url_risks


@rule("url-local-host", "payload", WARN, "내부 주소(localhost·.local)다",
      "외부에서 열 수 있는 도메인",
      "남의 폰에서는 열리지 않습니다. 공개 주소인지 확인하세요.")
def _url_local(a):
    return a.payload is not None and "local-host" in a.payload.url_risks


@rule("url-userinfo", "payload", BLOCK, "주소에 아이디·비밀번호가 들어 있다",
      "user:pass@ 가 없는 URL",
      "누구나 스캔해 자격증명을 읽을 수 있습니다. 주소에서 빼고 다시 만드세요.")
def _url_userinfo(a):
    return a.payload is not None and "userinfo" in a.payload.url_risks


@rule("url-punycode", "payload", WARN, "호스트에 퓨니코드(xn--)가 있다",
      "일반 도메인 이름",
      "비슷한 글자로 사칭하는 주소일 수 있습니다. 실제 도메인을 확인하세요.")
def _url_punycode(a):
    return a.payload is not None and "punycode" in a.payload.url_risks


@rule("url-mixed-script", "payload", BLOCK, "호스트에 서로 다른 문자권이 섞였다",
      "한 가지 문자권(라틴 또는 한글 등)으로 된 호스트",
      "키릴·그리스 글자로 라틴을 흉내 낸 동형이의어 사칭일 수 있습니다. 주소를 다시 확인하세요.")
def _url_mixed(a):
    return a.payload is not None and "mixed-script" in a.payload.url_risks


@rule("url-unicode-host", "payload", WARN, "호스트가 라틴이 아닌 유니코드 도메인이다",
      "라틴 문자 도메인 (또는 확인된 한글 도메인)",
      "일부 구형 스캐너가 열지 못할 수 있습니다. 열린다면 무시해도 됩니다.")
def _url_unicode(a):
    return a.payload is not None and "unicode-host" in a.payload.url_risks


@rule("url-nonstandard-port", "payload", WARN, "기본 포트가 아닌 포트가 붙어 있다",
      "80(http)·443(https) 또는 포트 없음",
      "방화벽·네트워크에 따라 막힐 수 있습니다. 기본 포트로 바꾸세요.")
def _url_port(a):
    return a.payload is not None and "nonstandard-port" in a.payload.url_risks


@rule("url-long", "payload", WARN, "주소가 300자 이상으로 길다",
      "300자 미만",
      "추적 파라미터를 지우거나 단축하면 모듈이 커집니다. 단축하면 목적지는 함께 적으세요.")
def _url_long(a):
    return a.payload is not None and "long-url" in a.payload.url_risks


@rule("url-tracking-params", "payload", INFO, "추적 파라미터(utm·gclid 등)가 붙어 있다",
      "추적 파라미터 없는 주소",
      "인쇄물 주소에 추적 파라미터는 보기에도 길고 지저분합니다. 지워도 같은 페이지면 지우세요.")
def _url_tracking(a):
    return a.payload is not None and "tracking-params" in a.payload.url_risks


@rule("exposure-contact-in-url", "payload", WARN, "주소 안에 이메일·전화번호가 보인다",
      "주소 경로·쿼리에 연락처가 없는 URL",
      "공개된 QR 은 누구나 읽습니다. 연락처가 들어가면 스팸에 쓰일 수 있습니다.")
def _contact_url(a):
    return a.payload is not None and "contact-in-url" in a.payload.exposures


# ------------------------------------------------------------------ exposure

@rule("exposure-otp-secret", "exposure", BLOCK, "2차 인증 비밀(otpauth)이 들어 있다",
      "otpauth:// 가 아닌 내용",
      "이 코드를 찍으면 누구나 인증 코드를 만들 수 있습니다. 즉시 삭제·재발급하세요.")
def _otp(a):
    return a.payload is not None and "otp-secret" in a.payload.exposures


@rule("exposure-wifi-password", "exposure", WARN, "WiFi 비밀번호가 그대로 담겨 있다",
      "비밀번호는 스캔한 사람 누구나 볼 수 있다는 걸 알고 쓰는 것",
      "공개 게시물·인쇄물에는 손님용 네트워크로 분리하세요. 내부 WiFi 는 게시하지 마세요.")
def _wifi_pw(a):
    return a.payload is not None and "wifi-password" in a.payload.exposures


@rule("exposure-wifi-wep", "exposure", WARN, "WiFi 인증이 WEP 이다",
      "WPA2 이상",
      "WEP 는 수 초 만에 뚫립니다. 공유기를 WPA2/WPA3 로 바꾸세요.")
def _wifi_wep(a):
    return a.payload is not None and "wifi-wep" in a.payload.exposures


@rule("exposure-wifi-open", "exposure", INFO, "비밀번호 없는 열린 WiFi 다",
      "비밀번호는 있지만 공개용으로 분리된 WiFi",
      "누구나 접속할 수 있습니다. 손님용으로 의도한 것이 맞는지 확인하세요.")
def _wifi_open(a):
    return a.payload is not None and "wifi-open" in a.payload.exposures


@rule("exposure-wifi-enterprise", "exposure", INFO, "기업용 WiFi(WPA2-EAP)다",
      "개인용 WPA2/WPA3 또는 손님용 분리",
      "계정 정보·인증서가 필요해 일반 폰에서는 연결되지 않을 수 있습니다.")
def _wifi_eap(a):
    return a.payload is not None and "wifi-enterprise" in a.payload.exposures


@rule("exposure-personal-contact", "exposure", WARN, "이름·전화·이메일 같은 개인 연락처가 들어 있다",
      "연락처는 공개를 의도한 명함·홍보용만",
      "누구나 읽어 저장할 수 있습니다. 공개 게시물이면 직통 번호·개인 이메일을 빼세요.")
def _personal(a):
    return a.payload is not None and "personal-contact" in a.payload.exposures


@rule("exposure-email-address", "exposure", WARN, "이메일 주소가 담겨 있다",
      "공개용 대표 이메일만",
      "스팸·피싱 수집에 쓰입니다. 공개용 별칭 주소인지 확인하세요.")
def _email(a):
    return a.payload is not None and "email-address" in a.payload.exposures and "personal-contact" not in a.payload.exposures


@rule("exposure-phone-number", "exposure", WARN, "전화번호가 담겨 있다",
      "공개용 대표 번호만",
      "스팸 문자·전화에 쓰입니다. 공개를 의도한 번호인지 확인하세요.")
def _phone(a):
    return a.payload is not None and "phone-number" in a.payload.exposures and "personal-contact" not in a.payload.exposures


@rule("exposure-geo-position", "exposure", WARN, "좌표(geo:)가 담겨 있다",
      "공개 장소의 좌표만",
      "집·사무실 좌표는 공개하지 마세요. 모임 장소만 적으세요.")
def _geo(a):
    return a.payload is not None and "geo-position" in a.payload.exposures


# -------------------------------------------------------------- decode/probe

@rule("no-decoder-reads", "decode", BLOCK, "어떤 디코더도 내용을 읽지 못했다",
      "이 패키지 또는 OpenCV·zxing 이 같은 내용을 읽을 때",
      "내용을 확인할 수 없습니다. 원본 파일로 다시 만드세요.")
def _no_decoder(a):
    d = _dec(a)
    return not any(t is not None for t in (d.text, d.opencv_text, d.zxing_text, d.zbar_text))


@rule("own-decode-failed", "decode", WARN, "격자 판독으로는 읽지 못했지만 다른 디코더가 읽었다",
      "격자 판독(오류 정정 포함)으로 읽힐 때",
      "격자·마스크가 손상됐거나 사진이라 정렬이 어긋났습니다. Q/H 로 다시 만드세요.")
def _own_failed(a):
    d = _dec(a)
    return _found(a) and not d.own_ok and any(t is not None for t in (d.text, d.opencv_text, d.zxing_text, d.zbar_text))


@rule("rs-corrected", "decode", WARN, "오류 정정으로 일부 코드워드를 고쳐 읽었다",
      "정정 0개 — 격자가 원본 그대로일 때",
      "인쇄·촬영면에 오염이 있다는 뜻입니다. 여유를 두려면 정정 수준을 올리세요.")
def _rs_corrected(a):
    return _found(a) and _dec(a).corrected > 0


@rule("decoders-disagree", "decode", BLOCK, "디코더마다 읽은 내용이 다르다",
      "모든 디코더가 같은 내용을 읽을 때",
      "내용이 손상됐습니다. 원본 파일로 다시 만드세요.")
def _disagree(a):
    return _dec(a).decoders_agree is False


@rule("probe-fail-clean", "probe", WARN, "모듈을 4픽셀 이하로 줄이면 못 읽는다",
      "모듈 4픽셀 이하로 줄여도 하나 이상의 디코더가 읽을 때",
      "모듈 배율을 키우거나 더 짧은 내용으로 다시 만드세요.")
def _probe_clean(a):
    p = a.probe
    return bool(p is not None and p.tested and (p.min_module_px_clean is None or p.min_module_px_clean > 4))


@rule("probe-fail-blur", "probe", WARN, "흐리게(초점 흐림) 촬영하면 못 읽는다",
      "4픽셀/모듈에서 가우시안 흐림에도 하나 이상의 디코더가 읽을 때",
      "Q/H 정정·더 큰 모듈로 다시 만드세요.")
def _probe_blur(a):
    t = _probe_trial(a, "blur@4px")
    return bool(t is not None and not t.any_ok)


@rule("probe-fail-jpeg", "probe", WARN, "JPEG 품질 40 으로 압축하면 못 읽는다",
      "JPEG 품질 40 에서도 하나 이상의 디코더가 읽을 때",
      "SNS 업로드가 JPEG 로 재압축됩니다. 모듈을 키우고 Q/H 로 다시 만드세요.")
def _probe_jpeg(a):
    t = _probe_trial(a, "jpeg40@4px")
    return bool(t is not None and not t.any_ok)


@rule("probe-fail-tilt", "probe", WARN, "12도 기울이면 못 읽는다",
      "12도 기울여도 하나 이상의 디코더가 읽을 때",
      "인쇄물을 비스듬히 찍습니다. 정정 수준을 올리세요.")
def _probe_tilt(a):
    t = _probe_trial(a, "tilt12@4px")
    return bool(t is not None and not t.any_ok)


@rule("probe-fail-washed", "probe", WARN, "대비를 절반으로 낮추면 못 읽는다",
      "대비 45% 로 낮춰도 하나 이상의 디코더가 읽을 때",
      "조명이 어둡거나 반사광이 있는 환경을 생각해 명암비를 높이세요.")
def _probe_washed(a):
    t = _probe_trial(a, "washed@4px")
    return bool(t is not None and not t.any_ok)


BY_ID = _BY_ID
GROUPS = ("geometry", "quiet", "format", "contrast", "print", "payload", "exposure", "decode", "probe")


def catalog() -> list[Rule]:
    return list(RULES)


def by_group(group: str | None = None) -> list[Rule]:
    if group is None:
        return list(RULES)
    return [r for r in RULES if r.group == group]
