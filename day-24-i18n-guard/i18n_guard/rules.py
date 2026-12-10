"""규칙 목록 — 왜 이게 배포를 막는지, 무엇을 고쳐야 하는지."""

from __future__ import annotations

from dataclasses import dataclass

AREAS = ["커버리지", "상태", "구조", "복수형", "용어", "길이", "형식", "일관성"]


@dataclass(frozen=True)
class Rule:
    id: str
    area: str
    severity: str
    title: str
    why: str
    fix: str = ""


_RULES = [
    # 커버리지
    Rule("missing-key", "커버리지", "block", "이 로케일에 키가 없음",
         "키가 없으면 앱은 키 이름이나 소스 언어를 그대로 보여 준다.",
         "소스 문장을 넣고 '미번역'으로 표시한 뒤 번역가에게 넘긴다."),
    Rule("empty-translation", "커버리지", "block", "번역이 빈 문자열",
         "빈 문자열은 화면에서 빈칸이 되고, 일부 라이브러리는 소스로 되돌리지 않는다.",
         "번역을 채우거나 키를 미번역 상태로 되돌린다."),
    Rule("whitespace-translation", "커버리지", "block", "공백만 있는 번역",
         "공백만 있으면 빈 문자열과 같지만 검사에서 번역된 것처럼 보인다.",
         "번역을 채우거나 키를 미번역 상태로 되돌린다."),
    Rule("untranslated-ratio", "커버리지", "warn", "로케일 번역률이 낮음",
         "번역률이 낮으면 그 언어 사용자는 앱의 상당 부분을 다른 언어로 본다.",
         "미번역 목록을 뽑아 번역 작업을 잡는다."),
    Rule("orphan-key", "커버리지", "warn", "소스에 없는 키",
         "코드에서 사라진 키가 번역 파일에 남아 있으면 다음 추출에서 되살아나거나 혼동을 만든다.",
         "코드에서 쓰는지 확인하고, 아니면 지운다."),
    Rule("source-missing", "커버리지", "block", "소스 언어에 키가 없음",
         "소스가 없으면 다른 언어의 원문을 알 수 없고 검사도 할 수 없다.",
         "소스 카탈로그에 키를 추가한다."),
    Rule("source-empty", "커버리지", "block", "소스 문장이 빔",
         "원문이 비면 번역할 내용이 없다.",
         "원문을 채운다."),
    Rule("messages-empty", "커버리지", "block", "메시지를 하나도 읽지 못함",
         "경로·형식이 틀렸거나 파일이 비었다.",
         "카탈로그 경로와 형식을 확인한다."),
    Rule("key-empty", "커버리지", "info", "키가 빈 문자열",
         "빈 키는 화면에서 찾을 수 없고 덮어쓰기 사고가 난다.",
         "키를 확인하고 의도한 문자열인지 본다."),
    # 상태
    Rule("state-new", "상태", "block", "String Catalog 상태가 new",
         "Xcode 는 new 상태를 '아직 번역 없음'으로 보고 소스 언어를 출하한다. 번역률 100%와 별개다.",
         "번역을 넣고 상태를 translated 로 바꾼다."),
    Rule("state-needs-review", "상태", "warn", "String Catalog 상태가 needs_review",
         "번역은 출하되지만 검토가 끝나지 않았다는 표시다.",
         "검토 후 translated 로 바꾼다."),
    Rule("state-stale", "상태", "info", "코드에서 사라진 문자열(stale)",
         "Xcode 가 코드에서 찾지 못한 키다. 지금 출하되지 않을 수 있다.",
         "코드에서 쓰는지 확인하고 정리한다."),
    Rule("po-fuzzy", "상태", "block", "gettext fuzzy 번역",
         "fuzzy 는 기본적으로 컴파일에서 빠져 소스 문장이 출하된다.",
         "검토하고 fuzzy 표시를 뗀다."),
    Rule("po-untranslated", "상태", "block", "gettext 미번역(msgstr 빈 값)",
         "msgstr 이 비면 gettext 는 msgid 를 그대로 쓴다.",
         "번역을 채운다."),
    Rule("po-obsolete", "상태", "info", "gettext obsolete 항목",
         "obsolete 는 출하되지 않지만 파일에 남아 다음 번역에서 혼동을 만든다.",
         "필요 없으면 지운다."),
    Rule("po-header-plural-mismatch", "상태", "warn", "Plural-Forms 헤더와 실제 형식 개수가 다름",
         "nplurals 보다 항목의 msgstr[n] 이 많거나 적으면 런타임이 없는 형식을 찾는다.",
         "헤더와 항목을 같은 개수로 맞춘다."),
    Rule("po-malformed", "상태", "warn", "po 파일에 읽지 못한 줄",
         "형식이 깨진 줄은 번역이 통째로 빠질 수 있다.",
         "msgfmt --check 로 형식을 확인한다."),
    # 구조
    Rule("placeholder-missing", "구조", "block", "자리표시자가 사라짐",
         "값이 들어갈 자리가 없으면 이름·개수가 빠진 문장이 나가거나 런타임 오류가 난다.",
         "원문의 자리표시자를 그대로 두고 문장만 번역한다."),
    Rule("placeholder-extra", "구조", "block", "번역문에만 있는 자리표시자",
         "없는 인자를 넣으면 포맷 오류가 나거나 글자 그대로 보인다.",
         "원문에 없는 자리표시자를 지운다."),
    Rule("placeholder-type", "구조", "block", "자리표시자 타입이 다름",
         "%s ↔ %d, %@ ↔ %lld 처럼 타입이 바뀌면 런타임에서 깨진다.",
         "원문과 같은 타입·폭을 쓴다."),
    Rule("placeholder-count", "구조", "block", "자리표시자 개수가 다름",
         "개수가 다르면 같은 인자를 두 번 쓰거나 하나를 빠뜨린 것이다.",
         "원문과 개수를 맞춘다."),
    Rule("placeholder-name", "구조", "block", "이름 있는 자리표시자가 바뀜",
         "%(name)s 같은 이름은 코드가 붙이는 키라 번역하면 안 된다.",
         "이름을 원문 그대로 둔다."),
    Rule("placeholder-index", "구조", "warn", "위치 지정이 순서 지정으로 바뀜",
         "언어에 따라 어순을 바꾸려면 %1$s 같은 위치 지정이 필요하다.",
         "위치 지정을 유지한다."),
    Rule("icu-syntax", "구조", "block", "ICU 구문 오류",
         "중괄호·범주가 깨지면 메시지 전체가 포맷 오류로 나간다.",
         "구문을 고친다."),
    Rule("icu-arg-missing", "구조", "block", "ICU 인자가 사라짐",
         "인자가 없으면 값이 빠진 문장이 나간다.",
         "인자를 원문과 같게 둔다."),
    Rule("icu-arg-extra", "구조", "block", "번역문에만 있는 ICU 인자",
         "없는 인자는 포맷 오류를 낸다.",
         "인자를 지운다."),
    Rule("icu-arg-type", "구조", "block", "ICU 인자 타입이 바뀜",
         "plural ↔ select 처럼 타입이 바뀌면 값이 엉뚱하게 나온다.",
         "원문과 같은 타입을 쓴다."),
    Rule("icu-select-keys", "구조", "block", "select 선택지가 바뀜",
         "선택지는 코드가 넘기는 값이라 번역하면 안 된다.",
         "선택지 키를 원문 그대로 둔다."),
    Rule("icu-plural-exact", "구조", "warn", "정확값(=0, =1) 범주가 사라짐",
         "정확값 범주가 없으면 other 로 떨어져 다른 문장이 나간다.",
         "필요한 정확값 범주를 되살린다."),
    Rule("icu-broken", "구조", "block", "ICU 구조를 읽을 수 없음",
         "번역문이 ICU 형식이 아니면 포맷 오류가 난다.",
         "구문을 고친다."),
    Rule("html-missing", "구조", "block", "HTML/리치 텍스트 태그가 사라짐",
         "태그가 없으면 굵게·링크가 깨지고, 여는 태그만 남으면 화면이 망가진다.",
         "태그를 원문과 같게 둔다."),
    Rule("html-extra", "구조", "block", "번역문에만 있는 태그",
         "번역에 태그를 더하면 렌더러가 오류를 내거나 레이아웃이 깨진다.",
         "태그를 지운다."),
    Rule("html-unbalanced", "구조", "block", "태그 짝이 맞지 않음",
         "닫히지 않은 태그는 화면 전체를 삼킨다.",
         "여는 태그와 닫는 태그를 맞춘다."),
    Rule("url-missing", "구조", "block", "URL 이 사라짐",
         "링크가 없으면 사용자가 갈 곳을 잃는다.",
         "URL 을 원문 그대로 둔다."),
    Rule("email-missing", "구조", "block", "이메일 주소가 사라짐",
         "연락처가 빠지면 문의가 끊긴다.",
         "주소를 원문 그대로 둔다."),
    Rule("newline-count", "구조", "info", "줄바꿈 개수가 다름",
         "줄 수가 바뀌면 카드·버튼 레이아웃이 밀린다.",
         "줄바꿈을 맞춘다."),
    Rule("leading-space", "구조", "warn", "앞 공백이 사라짐",
         "문장을 이어 붙이는 자리에서 단어가 붙는다.",
         "앞 공백을 살린다."),
    Rule("trailing-space", "구조", "warn", "끝 공백이 사라짐",
         "뒤에 오는 단위·기호가 붙는다.",
         "끝 공백을 살린다."),
    Rule("control-char", "구조", "block", "보이지 않는 제어 문자",
         "ZWSP·BOM 같은 글자는 검색·비교를 깨고 눈에 띄지 않는다.",
         "문자를 지운다."),
    Rule("ellipsis-style", "구조", "info", "말줄임표 모양이 다름",
         "… 와 ... 는 폭이 달라 버튼이 밀릴 수 있다.",
         "프로젝트 규칙에 맞춘다."),
    Rule("punctuation-end", "구조", "info", "끝 콜론이 다름",
         "콜론은 UI 라벨의 구조를 만든다. 언어에 따라 빠지면 뜻이 달라진다.",
         "콜론을 맞춘다."),
    Rule("untranslated-identical", "구조", "info", "번역이 원문과 같음",
         "브랜드명처럼 맞는 경우도 있지만, 번역을 빠뜨린 경우가 많다.",
         "의도한 것인지 확인한다."),
    # 복수형
    Rule("plural-missing-other", "복수형", "block", "복수형에 other 가 없음",
         "ICU 는 어떤 수에도 맞는 other 가 없으면 포맷 오류를 낸다.",
         "other 범주를 반드시 넣는다."),
    Rule("plural-missing-category", "복수형", "warn", "이 언어에 필요한 복수형 범주가 빠짐",
         "러시아어 few, 아랍어 two 처럼 그 언어가 실제로 쓰는 범주가 없으면 other 로 떨어진다.",
         "빠진 범주를 번역한다."),
    Rule("plural-extra-category", "복수형", "info", "이 언어에 쓰지 않는 복수형 범주",
         "해당 언어의 정수 개수에 쓰지 않는 범주다. 해가 되지는 않는다.",
         "지워도 되고 두어도 된다."),
    Rule("plural-forms-short", "복수형", "block", "gettext 복수형 개수가 모자람",
         "이 언어가 쓰는 범주 수보다 msgstr[n] 이 적으면 없는 형식이 소스로 떨어진다.",
         "필요한 개수만큼 msgstr[n] 을 채운다."),
    Rule("plural-form-empty", "복수형", "block", "복수형 형식 하나가 빔",
         "그 개수에서만 소스 문장이 나간다.",
         "빈 형식을 채운다."),
    Rule("plural-flat-target", "복수형", "warn", "원문은 복수형인데 번역은 단수",
         "복수형 구조가 사라지면 숫자에 따라 문장이 틀린다.",
         "복수형 구조를 유지한다."),
    Rule("plural-invented", "복수형", "info", "원문은 단수인데 번역에 복수형이 생김",
         "없던 변수·범주가 생기면 포맷 오류가 날 수 있다.",
         "원문 구조를 확인한다."),
    Rule("plural-unknown-category", "복수형", "warn", "모르는 복수형 범주",
         "zero/one/two/few/many/other 밖의 키는 ICU 가 오류로 본다.",
         "범주 이름을 고친다."),
    Rule("plural-unknown-locale", "복수형", "info", "CLDR 표에 없는 언어",
         "이 언어의 복수형 규칙을 모르면 범주 검사를 건너뛴다.",
         "--source/로케일 코드를 확인하거나 CLDR 표를 늘린다."),
    # 용어
    Rule("glossary-missing", "용어", "warn", "용어집의 역어를 쓰지 않음",
         "같은 개념이 화면마다 다르게 번역되면 사용자가 다른 기능으로 오해한다.",
         "용어집의 역어를 쓴다."),
    Rule("glossary-do-not-translate", "용어", "block", "번역하면 안 되는 용어가 바뀜",
         "제품·브랜드명을 번역하면 검색·법적 표기가 어긋난다.",
         "원문 표기를 그대로 둔다."),
    Rule("glossary-forbidden", "용어", "block", "금지된 역어를 씀",
         "프로젝트가 금지한 표현이다.",
         "허용된 역어로 바꾼다."),
    # 길이
    Rule("length-over-budget", "길이", "warn", "UI 길이 예산을 넘음",
         "버튼·탭에서 글자가 잘리거나 줄이 밀린다.",
         "짧은 역어를 쓰거나 예산을 늘린다."),
    Rule("length-over-budget-block", "길이", "block", "중요 UI 길이 예산을 크게 넘음",
         "잘리면 기능을 쓸 수 없는 자리다.",
         "역어를 줄이거나 레이아웃을 바꾼다."),
    # 형식
    Rule("bom", "형식", "info", "파일 앞 BOM",
         "BOM 은 첫 키 이름에 붙어 키를 못 찾게 만들 수 있다.",
         "BOM 없이 저장한다."),
    Rule("crlf", "형식", "info", "CRLF 줄바꿈",
         "도구에 따라 diff 가 전부 바뀐 것처럼 보인다.",
         "LF 로 저장한다."),
    Rule("encoding-fallback", "형식", "warn", "UTF-8 이 아닌 인코딩",
         "번역 플랫폼이 UTF-8 만 받으면 글자가 깨진다.",
         "UTF-8 로 저장한다."),
    Rule("duplicate-key", "형식", "block", "같은 키가 두 번 정의됨",
         "뒤 값이 앞 값을 덮어써 번역이 사라진다.",
         "하나만 남긴다."),
    Rule("parse-error", "형식", "block", "파일을 읽지 못함",
         "이 파일의 번역은 검사할 수 없고, 앱에 따라 로드가 실패한다.",
         "형식을 고친다."),
    # 일관성
    Rule("inconsistent-translation", "일관성", "warn", "같은 원문을 다르게 번역",
         "같은 문장이 화면마다 다르면 사용자가 다른 동작으로 본다.",
         "하나로 통일한다."),
    Rule("identical-across-locales", "일관성", "info", "여러 언어가 같은 번역",
         "번역을 복사한 흔적일 수 있다.",
         "각 언어를 확인한다."),
    Rule("locale-fallback", "일관성", "warn", "언어 코드가 이상함",
         "zh_CN 같은 코드가 앱의 로케일 해석과 어긋날 수 있다.",
         "프로젝트의 로케일 표기로 맞춘다."),
]

RULES = {rule.id: rule for rule in _RULES}


def severity(rule: str) -> str:
    return RULES[rule].severity if rule in RULES else "warn"


def rule(rule_id: str) -> Rule | None:
    return RULES.get(rule_id)


def by_area(area: str = "") -> list[Rule]:
    return [r for r in _RULES if not area or r.area == area]


def stats() -> dict:
    out = {"total": len(_RULES)}
    for rule_item in _RULES:
        out[rule_item.severity] = out.get(rule_item.severity, 0) + 1
    for area in AREAS:
        out[area] = sum(1 for r in _RULES if r.area == area)
    return out
