"""규칙 — 웹폰트를 올리기 전에 물어야 할 것들. 일곱 영역, 73종.

| 영역 | 묻는 것 |
|---|---|
| `format` | 이 파일을 브라우저가 열 수 있나. 너무 크지 않나 |
| `coverage` | 이 사이트가 쓰는 글자를 정말 그릴 수 있나 |
| `glyph` | 글자가 있다는데 윤곽이 비어 있진 않나 |
| `metric` | 줄 상자·기준선이 잘리지 않나 |
| `weight` | CSS 가 부르는 무게·기울기가 실제로 있나 |
| `license` | 이 라이선스로 웹에 올려도 되나 |
| `css` | @font-face 가 파일과 같은 말을 하고 있나 |

심각도는 셋: **막음**(그대로 올리면 화면이 깨지거나 라이선스 위반) · **주의**(보이지만
품질이 떨어짐) · **참고**(알고 있으면 되는 것, 점수에서 빼지 않음).
"""

from __future__ import annotations

from dataclasses import dataclass

from . import text as text_mod
from .css import css_weight_label
from .face import CSS_WEIGHTS, WEIGHT_NAMES
from .site import Binding, Site
from .text import HANGUL_SYLLABLES

SEVERITY_LABEL = {"block": "막음", "warn": "주의", "note": "참고"}
SEVERITY_ORDER = {"block": 0, "warn": 1, "note": 2}
AREA_LABEL = {
    "format": "형식 — 이 파일을 브라우저가 열 수 있나",
    "coverage": "글자 — 이 사이트의 글자를 그릴 수 있나",
    "glyph": "글리프 — 글자가 있다는데 실제로 그려지나",
    "metric": "지표 — 줄 상자와 기준선이 잘리지 않나",
    "weight": "무게·기울기 — CSS 가 부르는 모양이 있나",
    "license": "라이선스 — 웹에 올려도 되나",
    "css": "CSS — @font-face 가 파일과 같은 말을 하나",
}

WEB_FORMATS = {"woff2", "woff", "truetype", "opentype"}
LEGACY_FORMATS = {"embedded-opentype", "svg"}
COMMON_UPM = {1000, 1024, 2048, 2000, 4096}


@dataclass(frozen=True)
class RuleSpec:
    id: str
    area: str
    severity: str
    title: str
    why: str
    fine_when: str
    fix: str


def _r(rule_id: str, area: str, severity: str, title: str, why: str, fine_when: str,
       fix: str) -> RuleSpec:
    return RuleSpec(rule_id, area, severity, title, why, fine_when, fix)


RULE_LIST = [
    # ---------------------------------------------------------------- 형식
    _r("fmt-unreadable", "format", "block", "폰트로 열 수 없다",
       "브라우저는 알 수 없는 용기를 받으면 폰트를 버리고 다음 후보로 넘어간다.",
       "파일이 TTF·OTF·WOFF·WOFF2 중 하나이고 표 디렉터리가 읽힌다.",
       "원본 파일을 다시 받거나, 쓰는 용기로 변환해 다시 올린다."),
    _r("fmt-missing-table", "format", "block", "필수 표가 없다",
       "head·hhea·hmtx·maxp·cmap 이 없으면 폰트로 성립하지 않는다.",
       "다섯 표가 모두 있다.",
       "서브셋 도구가 표를 지웠는지 확인하고, 원본에서 다시 만든다."),
    _r("fmt-damaged", "format", "block", "표가 파일 범위를 벗어난다",
       "잘린 다운로드나 깨진 변환은 조용히 일부 글자만 사라지게 만든다.",
       "모든 표의 offset+length 가 파일 안에 있다.",
       "파일을 다시 받고, CDN 이 잘라 보내지 않는지 확인한다."),
    _r("fmt-collection", "format", "warn", "컬렉션(TTC)이다",
       "브라우저의 @font-face 는 TTC 안의 한 폰트를 고르지 못한다.",
       "단일 폰트 파일(TTF/OTF/WOFF2)이다.",
       "컬렉션에서 필요한 한 벌만 꺼내 단일 파일로 만든다."),
    _r("fmt-legacy-format", "format", "block", "EOT/SVG 폰트를 가리킨다",
       "EOT 는 IE 전용, SVG 폰트는 최신 브라우저가 모두 제거했다.",
       "src 의 format 이 woff2/woff/truetype/opentype 뿐이다.",
       "EOT·SVG 항목을 지우고 WOFF2 를 첫 후보로 둔다."),
    _r("fmt-no-woff2", "format", "warn", "WOFF2 가 없다",
       "같은 글자를 WOFF2 는 TTF 의 1/3~1/2 크기로 보낸다. 모바일에서 차이가 크다.",
       "src 에 woff2 가 있다.",
       "woff2 로 변환해 첫 후보로 둔다(한글 폰트일수록 효과가 크다)."),
    _r("fmt-oversize", "format", "warn", "웹폰트 파일이 크다",
       "400KB 를 넘는 폰트는 느린 회선에서 첫 화면을 늦춘다.",
       "파일이 400KB 이하이거나, 쓰는 글자만 남긴 서브셋이다.",
       "쓰는 글자 기준으로 서브셋하고 WOFF2 로 변환한다."),
    _r("fmt-woff1-only", "format", "note", "WOFF1 만 있다",
       "WOFF1 은 WOFF2 보다 압축률이 낮다(브라우저 지원은 넓다).",
       "woff2 가 함께 있다.",
       "woff2 를 추가하고 woff1 은 폴백으로 남긴다."),
    _r("fmt-unknown-flavor", "format", "warn", "flavor 를 알아보지 못했다",
       "'true'·알 수 없는 sfntVersion 은 일부 브라우저가 거부한다.",
       "flavor 가 truetype/cff 다.",
       "표준 TTF/OTF 로 다시 저장한다."),

    # ---------------------------------------------------------------- 글자
    _r("cov-missing-text", "coverage", "block", "쓰는 글자를 폰트가 덮지 못한다",
       "cmap 에 없는 글자는 두부(□)가 되거나 다른 폰트로 튄다.",
       "사이트가 쓰는 문자를 모두 덮는다.",
       "그 글자가 든 완전한 폰트로 바꾸거나, 서브셋에 글자를 넣는다."),
    _r("cov-missing-digit", "coverage", "block", "숫자가 빠졌다",
       "가격·날짜·개수는 숫자 없이는 표시할 수 없다.",
       "0~9 가 모두 있다.",
       "숫자를 포함해 서브셋을 다시 만든다."),
    _r("cov-missing-hangul", "coverage", "block", "쓰는 한글이 빠졌다",
       "한글 음절 하나가 빠지면 그 단어만 다른 폰트로 보인다(줄이 흔들린다).",
       "쓰는 한글 음절을 모두 덮는다.",
       "한글을 포함한 서브셋으로 다시 만들거나, 전체 한글 폰트를 쓴다."),
    _r("cov-missing-space", "coverage", "block", "공백 글자가 없다",
       "U+0020 이 없으면 단어 사이가 붙는다.",
       "U+0020 이 있다.",
       "공백을 포함해 서브셋을 다시 만든다."),
    _r("cov-missing-punct", "coverage", "warn", "문장부호가 빠졌다",
       "가운뎃점·줄표·따옴표는 한국어 UI 에서 자주 쓰이고, 없으면 다른 폰트로 튄다.",
       "쓰는 문장부호를 모두 덮는다.",
       "쓰는 문장부호를 넣어 서브셋을 다시 만든다."),
    _r("cov-missing-currency", "coverage", "warn", "통화 기호가 빠졌다",
       "₩·$ 가 없으면 금액이 두부가 되거나 폰트가 섞인다.",
       "쓰는 통화 기호를 덮는다.",
       "통화 기호를 서브셋에 넣거나, 대체 기호 표기를 쓴다."),
    _r("cov-missing-arrow", "coverage", "note", "화살표가 빠졌다",
       "→ 는 링크·흐름 표시에 자주 쓰인다. 없으면 시스템 폰트가 그린다.",
       "쓰는 화살표를 덮는다.",
       "아이콘(SVG)으로 바꾸는 편이 더 안전하다."),
    _r("cov-missing-emoji", "coverage", "warn", "이모지를 이 폰트가 그리지 못한다",
       "본문 폰트는 이모지를 거의 갖지 않는다. 스택에 이모지 폰트가 없으면 두부가 된다.",
       "이모지가 없거나, 스택에 이모지 폰트(Apple Color Emoji·Noto Color Emoji)가 있다.",
       "font-family 스택 끝에 이모지 폰트를 넣는다."),
    _r("cov-private-use", "coverage", "note", "사설 영역(PUA) 글자를 쓴다",
       "아이콘 폰트의 PUA 글자는 그 폰트가 없으면 아무 뜻 없는 글자가 된다.",
       "PUA 글자를 쓰지 않거나, 그 아이콘 폰트를 함께 싣는다.",
       "아이콘은 SVG 로 바꾸는 편이 검색·접근성에 낫다."),
    _r("cov-jamo-required", "coverage", "warn", "조합형 자모가 필요하다",
       "브라우저는 정규화를 하지 않으므로, 자모로 저장된 글자는 자모 글리프를 그린다.",
       "글자가 NFC 이거나, 폰트가 자모를 덮는다.",
       "콘텐츠를 NFC 로 정규화하거나 자모 글리프가 있는 폰트를 쓴다."),
    _r("cov-notdef-mapped", "coverage", "block", "cmap 이 글자를 .notdef 로 보낸다",
       "매핑이 있어도 글리프 0 번이면 빈 네모가 나온다.",
       "매핑된 글자가 모두 1번 이상의 글리프로 간다.",
       "서브셋 도구가 남긴 빈 매핑을 지우고 다시 만든다."),
    _r("cov-hangul-partial", "coverage", "note", "한글 음절을 일부만 갖는다",
       "부분집합 폰트는 흔하고 정상이다. 다만 쓰는 글자가 늘면 다시 만들어야 한다.",
       "쓰는 한글을 모두 덮는다.",
       "글자 목록을 주기적으로 다시 뽑아 서브셋을 갱신한다."),
    _r("cov-latin-basic-missing", "coverage", "warn", "기본 라틴 문자가 빠졌다",
       "영문·숫자·기본 문장부호가 빠지면 섞인 문장에서 폰트가 바뀐다.",
       "A~Z·a~z·0~9·기본 문장부호가 있다.",
       "라틴 기본 범위를 넣어 서브셋을 다시 만든다."),
    _r("cov-vs16-required", "coverage", "note", "이모지 변형 선택자(VS16)를 쓴다",
       "VS16 은 '이모지로 그려라'라는 표시라 폰트에 없으면 무시된다(문제는 아님).",
       "VS16 이 없거나 폰트가 갖고 있다.",
       "그대로 두어도 되지만, 이모지 폴백을 확인한다."),
    _r("cov-system-fallback", "coverage", "note", "일부 글자는 시스템 폰트가 그린다",
       "폴백은 '없음'을 메우지만, 그 글자의 모양·굵기는 보장되지 않는다.",
       "첫 폰트가 쓰는 글자를 모두 덮는다.",
       "디자인이 중요한 글자는 폰트에 넣거나 이미지로 쓰지 않는다."),

    # ---------------------------------------------------------------- 글리프
    _r("gly-empty-glyph", "glyph", "block", "글자가 비어 있다",
       "cmap 이 가리키는 글리프의 윤곽이 없으면 화면에 아무것도 나오지 않는다(공백).",
       "매핑된 글리프에 윤곽이 있거나, 원래 빈 글자(공백·제로폭)다.",
       "서브셋 도구가 빈 글리프를 남겼는지 확인하고 다시 만든다."),
    _r("gly-zero-advance", "glyph", "warn", "글자 폭이 0 이다",
       "폭이 0 이면 다음 글자와 겹친다.",
       "매핑된 글자의 advanceWidth 가 0 보다 크다.",
       "폭을 고쳐 다시 저장한다(hmtx)."),
    _r("gly-not-checkable", "glyph", "note", "윤곽을 검사하지 못했다",
       "CFF 윤곽과 WOFF2 의 변형 glyf 는 이 도구가 풀지 않는다.",
       "TTF 의 glyf/loca 를 읽을 수 있다.",
       "빈 글리프가 의심되면 TTF 사본으로 한 번 검사한다."),
    _r("gly-digits-nontabular", "glyph", "note", "숫자 폭이 고르지 않다",
       "표·가격에서 숫자가 흔들린다(proportional figures).",
       "숫자 폭이 같거나(tabular), 숫자를 표에 쓰지 않는다.",
       "tabular figures(tnum)가 있는 폰트를 쓰거나 CSS font-feature-settings: 'tnum'."),
    _r("gly-unmapped-majority", "glyph", "note", "매핑되지 않은 글리프가 많다",
       "서브셋이 글자만 지우고 글리프를 남기면 파일만 커진다.",
       "글리프의 절반 이상이 cmap 에 매핑돼 있다.",
       "서브셋 도구의 '글리프 정리' 옵션을 켠다."),
    _r("gly-fixedpitch-lie", "glyph", "note", "고정폭이라고 적혀 있는데 폭이 다르다",
       "post.isFixedPitch 는 일부 편집기·터미널이 믿는 값이다.",
       "isFixedPitch=0 이거나 실제 폭이 모두 같다.",
       "post 표의 값을 실제와 맞춘다."),

    # ---------------------------------------------------------------- 지표
    _r("met-upm-unusual", "metric", "warn", "unitsPerEm 이 흔한 값이 아니다",
       "1000·2048 이 아닌 UPM 은 일부 렌더러에서 반올림 오차를 만든다.",
       "UPM 이 1000·1024·2000·2048·4096 중 하나다.",
       "폰트 제작 도구에서 표준 UPM 으로 다시 저장한다."),
    _r("met-win-clip", "metric", "warn", "Windows 에서 위쪽이 잘릴 수 있다",
       "Windows GDI 는 usWinAscent/Descent 로 줄 상자를 잡는다. typo 값이 더 크면 잘린다.",
       "sTypoAscender ≤ usWinAscent 이고 |sTypoDescender| ≤ usWinDescent.",
       "usWinAscent/Descent 를 typo 값 이상으로 올려 다시 저장한다."),
    _r("met-typo-zero", "metric", "warn", "타이포 상승값이 0 이다",
       "sTypoAscender=0 이면 줄 상자가 붕괴해 글자가 겹친다.",
       "sTypoAscender 가 0 보다 크다.",
       "OS/2 의 typo 지표를 채운다."),
    _r("met-linegap-huge", "metric", "note", "줄 간격이 크다",
       "lineGap 이 UPM 의 25% 를 넘으면 의도보다 줄이 벌어진다.",
       "lineGap ≤ 0.25 UPM 이거나, 디자인 의도다.",
       "CSS line-height 로 보정하거나 폰트 지표를 고친다(다른 사이트에 영향)."),
    _r("met-capheight-missing", "metric", "note", "대문자 높이가 없다",
       "capHeight 가 없으면 브라우저·CSS 는 추정값을 쓴다(first-baseline 정렬).",
       "OS/2 v2 이상에 sCapHeight 가 있다.",
       "폰트에 sCapHeight 를 채운다."),
    _r("met-xheight-missing", "metric", "note", "소문자 높이가 없다",
       "x-height 기반 정렬·보정(size-adjust)이 추정값이 된다.",
       "OS/2 v2 이상에 sxHeight 가 있다.",
       "폰트에 sxHeight 를 채운다."),
    _r("met-italic-angle-mismatch", "metric", "warn", "이탤릭인데 기울기가 0 이다",
       "italicAngle=0 인 이탤릭은 브라우저가 합성 기울임을 적용해 모양이 달라진다.",
       "이탤릭이 아니거나 italicAngle ≠ 0.",
       "post 표의 italicAngle 을 실제 기울기로 맞춘다."),
    _r("met-vmetrics-missing", "metric", "note", "세로쓰기 지표가 없다",
       "한글·CJK 를 세로로 쓸 때 vhea/vmtx 가 없으면 브라우저가 추정한다.",
       "세로쓰기를 하지 않거나 vhea/vmtx 가 있다.",
       "세로쓰기가 필요하면 vmtx 를 생성한다."),
    _r("met-bbox-zero", "metric", "note", "head 의 경계 상자가 비어 있다",
       "bbox 가 0 이면 일부 도구가 글자가 없다고 판단한다.",
       "bbox 가 실제 윤곽을 감싼다.",
       "폰트 도구로 bbox 를 다시 계산해 저장한다."),

    # ---------------------------------------------------------------- 무게
    _r("wt-css-vs-face", "weight", "block", "CSS 무게와 파일 무게가 다르다",
       "font-weight: 500 에 400 파일을 물리면 브라우저가 합성 굵기를 만든다(흐릿해진다).",
       "선언한 무게가 파일의 usWeightClass 와 같거나, 가변축이 그 무게를 덮는다.",
       "선언을 파일에 맞추거나, 그 무게의 파일을 넣는다."),
    _r("wt-no-bold", "weight", "warn", "굵은 글씨를 쓸 파일이 없다",
       "굵은 제목에 bold 파일이 없으면 브라우저가 획을 덧그린다(합성 볼드).",
       "굵은 태그·스타일이 없거나, bold face 가 있다.",
       "bold 파일을 추가하거나 제목을 500 대신 다른 방법으로 강조한다."),
    _r("wt-no-italic", "weight", "warn", "기울임을 쓸 파일이 없다",
       "이탤릭 파일이 없으면 브라우저가 기울여 그린다.",
       "이탤릭 태그·스타일이 없거나, italic face 가 있다.",
       "italic 파일을 추가하거나 <em> 대신 다른 강조를 쓴다."),
    _r("wt-weightclass-invalid", "weight", "warn", "usWeightClass 가 이상하다",
       "1~1000 밖의 값이나 50 단위가 아닌 값은 매칭에 실패하기 쉽다.",
       "100~900 사이 100 단위 값이다.",
       "가까운 표준 무게로 맞춘다."),
    _r("wt-name-mismatch", "weight", "note", "이름과 무게 값이 어긋난다",
       "'Bold' 라는 이름인데 weightClass 400 이면 도구마다 다르게 분류한다.",
       "subfamily 이름과 usWeightClass 가 같은 뜻이다.",
       "이름 또는 weightClass 를 맞춘다."),
    _r("wt-variable-out-of-range", "weight", "block", "가변축 범위 밖의 무게를 부른다",
       "wght 축이 400~700 인데 900 을 부르면 브라우저는 700 으로 자른다.",
       "부르는 무게가 축 범위 안이다.",
       "축 범위를 넓힌 파일을 쓰거나, 부르는 무게를 범위 안으로 조정한다."),
    _r("wt-variable-no-range", "weight", "warn", "가변 폰트를 단일 무게로 선언했다",
       "font-weight: 400 한 값이면 축은 400 에 고정된다.",
       "font-weight 에 범위(예: 100 900)를 썼다.",
       "font-weight: 100 900 처럼 범위로 선언한다."),
    _r("wt-duplicate-face", "weight", "warn", "같은 무게·기울기가 두 번 선언됐다",
       "@font-face 가 겹치면 뒤의 것이 이기고, 앞의 파일은 받지도 않는다.",
       "family·무게·기울기 조합이 유일하다.",
       "중복 선언을 지운다."),
    _r("wt-too-many-faces", "weight", "note", "한 패밀리에 파일이 너무 많다",
       "여섯 개를 넘으면 실제로 쓰는 무게보다 많은 파일을 받게 되기 쉽다.",
       "패밀리당 face 가 6개 이하다.",
       "쓰는 무게만 남긴다."),
    _r("wt-synthetic-oblique", "weight", "note", "oblique 를 선언했는데 파일은 italic 이다",
       "브라우저는 그래도 쓰지만, 이름과 실제가 다르면 유지보수에서 헷갈린다.",
       "style 이름이 파일과 같다.",
       "선언을 italic 으로 맞춘다."),

    # ---------------------------------------------------------------- 라이선스
    _r("lic-no-embedding", "license", "block", "임베드를 금지한 폰트다",
       "OS/2 fsType 의 '설치 가능한 임베드만'(0x0002)은 웹폰트로 올리는 것을 허락하지 않는다.",
       "fsType 이 0 이거나 편집·미리보기 허용 비트다.",
       "웹 사용이 허락된 폰트(OFL 등)로 바꾼다."),
    _r("lic-preview-print", "license", "warn", "미리보기·인쇄만 허락된 폰트다",
       "fsType 0x0004 는 화면 표시를 '미리보기'로 제한한다.",
       "fsType 에 0x0004 가 없다.",
       "라이선스를 확인하고, 웹 허용 폰트로 바꾼다."),
    _r("lic-editable", "license", "note", "편집 가능 임베드다",
       "fsType 0x0008 은 수정·재배포 조건이 붙는다.",
       "수정하지 않고 그대로 쓴다.",
       "폰트를 수정해 배포하지 않는다."),
    _r("lic-bitmap-only", "license", "warn", "비트맵만 임베드할 수 있다",
       "fsType 0x0100 은 윤곽을 임베드하지 못하게 한다.",
       "0x0100 이 없다.",
       "윤곽 임베드가 허락된 폰트를 쓴다."),
    _r("lic-no-license-text", "license", "note", "라이선스 문장이 파일에 없다",
       "name ID 13 이 없으면 조건을 파일만 보고는 알 수 없다.",
       "name ID 13 에 라이선스 문장이 있다.",
       "배포처의 라이선스를 저장소에 함께 적는다."),
    _r("lic-no-license-url", "license", "note", "라이선스 주소가 파일에 없다",
       "name ID 14 가 없으면 조건을 확인할 링크가 없다.",
       "name ID 14 가 있다.",
       "폰트 배포처의 라이선스 URL 을 README 에 적는다."),
    _r("lic-no-copyright", "license", "note", "저작권 표시가 없다",
       "name ID 0 이 없으면 출처를 추적하기 어렵다.",
       "name ID 0 이 있다.",
       "출처를 별도로 기록한다."),
    _r("lic-vendor-unknown", "license", "note", "제작자 ID 가 비어 있다",
       "achVendID 가 비면 어느 회사의 폰트인지 파일만으로 알 수 없다.",
       "achVendID 가 채워져 있다.",
       "출처를 README 에 적는다."),
    _r("lic-reserved-name", "license", "warn", "예약 폰트 이름(RFN)이 있다",
       "OFL 의 Reserved Font Name 은 수정본에 그 이름을 쓰지 못하게 한다.",
       "폰트를 수정해 배포하지 않는다.",
       "서브셋·수정 배포 시 이름을 바꾼다."),
    _r("lic-rights-reserved", "license", "note", "All rights reserved 문구가 있다",
       "이 문구만으로 웹 사용이 금지되는 것은 아니지만, 조건 확인이 필요하다.",
       "라이선스가 명확히 허락한다.",
       "배포처 라이선스 원문을 확인한다."),

    # ---------------------------------------------------------------- CSS
    _r("css-no-fontface", "css", "block", "@font-face 가 없다",
       "@font-face 없이 font-family 만 쓰면 그 이름은 시스템 폰트에서 찾는다.",
       "@font-face 가 하나 이상 있다.",
       "폰트를 self-host 하려면 @font-face 를 추가한다."),
    _r("css-src-missing", "css", "block", "src 의 파일을 쓸 수 없다",
       "경로가 틀리거나 원격이면 다운로드에 실패하고 다음 후보로 넘어간다.",
       "src 의 파일이 저장소 안에 있다.",
       "경로를 고치고, 원격 폰트는 self-host 로 바꾼다."),
    _r("css-src-no-format", "css", "note", "format() 힌트가 없다",
       "브라우저가 형식을 추측해야 해서, 틀리면 그 후보를 버린다.",
       "모든 url() 에 format() 이 있다.",
       "format('woff2') 처럼 적는다."),
    _r("css-src-order", "css", "note", "WOFF2 가 첫 후보가 아니다",
       "브라우저는 쓸 수 있는 첫 후보를 받는다. 순서가 곧 다운로드 크기다.",
       "woff2 가 첫 url() 이다.",
       "woff2 를 맨 앞에 둔다."),
    _r("css-local-first", "css", "note", "local() 을 먼저 부른다",
       "사용자 기기에 같은 이름의 다른 버전이 있으면 그게 쓰인다.",
       "local() 이 없거나 뒤에 있다.",
       "self-host 라면 local() 을 빼는 편이 예측 가능하다."),
    _r("css-no-display", "css", "warn", "font-display 가 없다",
       "없으면 브라우저마다 다르게(대개 block) 동작해 첫 화면이 비어 보인다.",
       "font-display 가 있다.",
       "font-display: swap 또는 optional 을 쓴다."),
    _r("css-display-block", "css", "warn", "font-display: block 이다",
       "block 은 최대 3초 동안 글자를 보이지 않게 한다.",
       "block 이 아니거나, 그 지연이 의도다.",
       "swap 을 쓰고 폴백 글꼴 지표를 맞춘다."),
    _r("css-range-narrow", "css", "block", "unicode-range 밖의 글자를 폰트가 갖고 있다",
       "브라우저는 unicode-range 밖 글자에는 이 파일을 부르지 않는다 — 다음 폰트가 그린다.",
       "폰트가 덮는 글자가 선언된 범위 안에 있다.",
       "선언된 범위를 실제 덮는 범위로 넓힌다(또는 범위를 지운다)."),
    _r("css-range-invalid", "css", "block", "unicode-range 문법이 틀렸다",
       "잘못된 값은 선언 전체를 무효로 만든다.",
       "모든 토큰이 U+XXXX[-YYYY] 형식이다.",
       "잘못된 토큰을 지운다."),
    _r("css-no-fallback", "css", "warn", "font-family 에 대체 폰트가 없다",
       "폰트 다운로드가 실패하면 브라우저 기본 폰트로 그린다(모양이 크게 달라진다).",
       "스택에 두 개 이상이거나 generic 폰트가 있다.",
       "font-family: 'X', system-ui, sans-serif 처럼 끝을 막는다."),
    _r("css-format-hint-wrong", "css", "note", "format() 힌트와 파일이 다르다",
       "힌트가 틀리면 브라우저가 그 후보를 건너뛴다.",
       "힌트가 실제 형식과 같다.",
       "확장자와 format() 을 맞춘다."),
    _r("css-weight-range-invalid", "css", "block", "font-weight 범위 문법이 틀렸다",
       "뒤집힌 범위·3개 이상 값은 선언을 무효로 만든다.",
       "단일 값이거나 오름차순 두 값이다.",
       "무게를 하나로 쓰거나 '100 900' 형식으로 쓴다."),
    _r("css-no-preload", "css", "note", "preload 힌트가 없다",
       "preload 가 없으면 CSS 를 다 읽은 뒤에야 폰트를 받기 시작한다.",
       "preload 를 쓰거나, 폰트가 작아 문제가 없다.",
       "첫 화면에 쓰는 폰트 하나만 <link rel=preload as=font crossorigin> 로 건다."),
    _r("css-remote-host", "css", "note", "폰트를 원격에서 받아온다",
       "원격 폰트는 그 호스트가 느리거나 막히면 화면이 늦어지고, 사용자 IP 가 그쪽에 남는다.",
       "self-host 이거나, 원격 제공이 의도다.",
       "self-host 로 옮긴다."),
]

RULES: dict[str, RuleSpec] = {spec.id: spec for spec in RULE_LIST}


@dataclass
class Finding:
    rule: str
    subject: str
    evidence: str

    @property
    def spec(self) -> RuleSpec:
        return RULES[self.rule]

    @property
    def severity(self) -> str:
        return self.spec.severity

    @property
    def area(self) -> str:
        return self.spec.area


def _add(findings: list[Finding], rule: str, subject: str, evidence: str) -> None:
    if rule not in RULES:
        raise KeyError(f"등록되지 않은 규칙: {rule}")
    findings.append(Finding(rule, subject, evidence))


# --------------------------------------------------------------------- 형식
def check_format(site: Site, findings: list[Finding]) -> None:
    for binding in site.bindings:
        subject = binding.rule.label() or "?"
        formats = binding.rule.formats
        if any(name in LEGACY_FORMATS for name in formats):
            _add(findings, "fmt-legacy-format", subject, f"format: {', '.join(formats)}")
        if formats and "woff2" not in formats:
            rule = "fmt-woff1-only" if "woff" in formats else "fmt-no-woff2"
            _add(findings, rule, subject, f"format: {', '.join(formats)}")
        if not binding.loaded:
            _add(findings, "fmt-unreadable", subject, binding.error or "열지 못했습니다")
            continue
        face = binding.face
        assert face is not None
        if face.container.damage:
            _add(findings, "fmt-damaged", subject, "; ".join(face.container.damage[:3]))
        missing = [problem for problem in face.problems
                   if problem.startswith("필수 표")]
        if missing:
            _add(findings, "fmt-missing-table", subject, ", ".join(missing))
        if face.format == "collection":
            _add(findings, "fmt-collection", subject, "TTC 컬렉션 파일")
        if face.size_bytes > 400 * 1024:
            _add(findings, "fmt-oversize", subject,
                 f"{face.size_bytes // 1024}KB (권장 400KB 이하)")
        if face.flavor.startswith("unknown") or face.flavor == "apple-truetype":
            _add(findings, "fmt-unknown-flavor", subject, f"flavor {face.flavor}")


# --------------------------------------------------------------------- 글자
def check_coverage(site: Site, findings: list[Finding]) -> None:
    if not site.profile.codepoints:
        return
    family = site.primary_family()
    if family is None:
        return
    coverage = site.coverage(family)
    subject = family
    if coverage.missing:
        _add(findings, "cov-missing-text", subject,
             f"{len(coverage.missing)}자 / {coverage.total}자 · {coverage.missing_text()}")
    for kind, rule in (("digit", "cov-missing-digit"), ("hangul", "cov-missing-hangul"),
                       ("punct", "cov-missing-punct"), ("currency", "cov-missing-currency"),
                       ("arrow", "cov-missing-arrow"), ("emoji", "cov-missing-emoji")):
        codes = coverage.groups.get(kind)
        if codes:
            _add(findings, rule, subject, f"{len(codes)}자 · {text_mod.sample(codes)}")
    if " " in site.text_source and not site.family_cover(family, 0x20):
        _add(findings, "cov-missing-space", subject, "U+0020 없음")
    if coverage.groups.get("private"):
        _add(findings, "cov-private-use", subject,
             f"{len(coverage.groups['private'])}자 · {text_mod.sample(coverage.groups['private'])}")
    if coverage.groups.get("jamo"):
        _add(findings, "cov-jamo-required", subject,
             f"{len(coverage.groups['jamo'])}자 · {text_mod.sample(coverage.groups['jamo'])}")
    if coverage.groups.get("variation"):
        _add(findings, "cov-vs16-required", subject,
             f"{len(coverage.groups['variation'])}자")
    for binding in site.bindings_of(family):
        face = binding.face
        if not face or not face.cmap:
            continue
        notdef = sorted(code for code in site.profile.codepoints
                        if face.cmap.mapping.get(code) == 0)
        if notdef:
            _add(findings, "cov-notdef-mapped", subject,
                 f"{len(notdef)}자 · {text_mod.sample(notdef)}")
        hangul = site.hangul_coverage(binding)
        if hangul is not None and 0 < hangul < 1:
            _add(findings, "cov-hangul-partial", subject,
                 f"한글 음절 {hangul * 100:.1f}% ({round(hangul * HANGUL_SYLLABLES):,}/11,172)")
    if site.profile.classes().get("letter", 0) and not coverage.groups.get("letter"):
        pass  # 라틴 문자는 첫 패밀리가 덮는다 — 아래 기본 범위 검사로 확인한다
    basic = [code for code in (list(range(0x41, 0x5B)) + list(range(0x61, 0x7B))
                               + [0x2E, 0x2C, 0x21, 0x3F])
             if code in site.profile.codepoints and not site.family_cover(family, code)]
    if basic:
        _add(findings, "cov-latin-basic-missing", subject,
             f"{len(basic)}자 · {text_mod.sample(basic)}")
    chain = site.chain_resolution()
    system = [code for code, owner in chain.items() if owner == "system"]
    if system and coverage.missing:
        _add(findings, "cov-system-fallback", subject,
             f"{len(system)}자가 시스템 폰트로 · {text_mod.sample(sorted(system))}")


# --------------------------------------------------------------------- 글리프
def check_glyphs(site: Site, findings: list[Finding]) -> None:
    for binding in site.bindings:
        face = binding.face
        if not face:
            continue
        subject = binding.rule.label()
        space = face.space
        if space is None or not space.available:
            _add(findings, "gly-not-checkable", subject,
                 space.reason if space else "윤곽 정보 없음")
        elif face.cmap:
            empty = []
            for code in sorted(site.profile.codepoints):
                gid = face.cmap.mapping.get(code)
                if not gid:
                    continue
                if space.is_empty(gid):
                    empty.append(code)
            if empty:
                _add(findings, "gly-empty-glyph", subject,
                     f"{len(empty)}자 · {text_mod.sample(empty)}")
        if face.cmap and face.advances:
            from .glyphs import advance_notes
            notes = advance_notes(face.advances, face.cmap.mapping)
            used_zero = [code for code in notes["zero_width_chars"]
                         if code in site.profile.codepoints]
            if used_zero:
                _add(findings, "gly-zero-advance", subject,
                     f"{len(used_zero)}자 · {text_mod.sample(used_zero)}")
            if not notes["digits_tabular"] and any(c.isdigit() for c in site.text_source):
                _add(findings, "gly-digits-nontabular", subject,
                     f"숫자 폭 {len(notes['digit_widths'])}종: {notes['digit_widths'][:6]}")
        if face.cmap and face.maxp and len(face.cmap.mapping) * 2 < face.maxp.num_glyphs:
            _add(findings, "gly-unmapped-majority", subject,
                 f"글리프 {face.maxp.num_glyphs}개 중 매핑 {len(face.cmap.mapping)}개")
        if face.post and face.post.is_fixed_pitch and face.advances:
            distinct = sorted({width for width in face.advances if width})
            if len(distinct) > 1:
                _add(findings, "gly-fixedpitch-lie", subject,
                     f"isFixedPitch=1 인데 폭 {len(distinct)}종")


# --------------------------------------------------------------------- 지표
def check_metrics(site: Site, findings: list[Finding]) -> None:
    for binding in site.bindings:
        face = binding.face
        if not face or not face.head or not face.hhea:
            continue
        subject = binding.rule.label()
        if face.upm and face.upm not in COMMON_UPM:
            _add(findings, "met-upm-unusual", subject, f"UPM {face.upm}")
        if face.os2:
            os2 = face.os2
            if os2.typo_ascender <= 0:
                _add(findings, "met-typo-zero", subject, f"sTypoAscender {os2.typo_ascender}")
            if os2.typo_ascender > os2.win_ascent or -os2.typo_descender > os2.win_descent:
                _add(findings, "met-win-clip", subject,
                     f"typo {os2.typo_ascender}/{-os2.typo_descender} vs "
                     f"win {os2.win_ascent}/{os2.win_descent}")
            if face.upm and os2.typo_line_gap > 0.25 * face.upm:
                _add(findings, "met-linegap-huge", subject,
                     f"lineGap {os2.typo_line_gap} ({os2.typo_line_gap / face.upm * 100:.0f}% UPM)")
            if os2.version >= 2 and not os2.cap_height:
                _add(findings, "met-capheight-missing", subject, f"OS/2 v{os2.version}")
            if os2.version >= 2 and not os2.x_height:
                _add(findings, "met-xheight-missing", subject, f"OS/2 v{os2.version}")
        if face.post and face.is_italic and abs(face.post.italic_angle) < 1e-6:
            _add(findings, "met-italic-angle-mismatch", subject, "italicAngle 0")
        has_hangul = bool(face.cmap and any(0xAC00 <= code <= 0xD7A3
                                            for code in face.cmap.mapping))
        if has_hangul and not (face.has("vhea") and face.has("vmtx")):
            _add(findings, "met-vmetrics-missing", subject, "vhea/vmtx 없음")
        if face.head and face.head.x_max == 0 and face.head.y_max == 0:
            _add(findings, "met-bbox-zero", subject,
                 f"bbox {face.head.bbox}")


# --------------------------------------------------------------------- 무게
def check_weights(site: Site, findings: list[Finding]) -> None:
    seen: dict[tuple[str, tuple[int, int] | None, str], Binding] = {}
    for binding in site.bindings:
        rule, face = binding.rule, binding.face
        subject = rule.label()
        if face is None:
            continue
        weight = face.weight_class
        if weight is not None and (weight not in CSS_WEIGHTS or weight % 50):
            _add(findings, "wt-weightclass-invalid", subject, f"usWeightClass {weight}")
        declared = rule.weight
        if declared and rule.weight_raw:
            low, high = declared
            if face.is_variable and face.wght_range:
                axis_low, axis_high = face.wght_range
                if low < axis_low or high > axis_high:
                    _add(findings, "wt-variable-out-of-range", subject,
                         f"CSS {css_weight_label(declared)} vs 축 {axis_low:g}~{axis_high:g}")
                if low == high:
                    _add(findings, "wt-variable-no-range", subject,
                         f"font-weight: {rule.weight_raw}")
            elif weight is not None and not (low <= weight <= high):
                _add(findings, "wt-css-vs-face", subject,
                     f"CSS {css_weight_label(declared)} vs 파일 {weight} "
                     f"({face.subfamily or '?'})")
        name = (face.subfamily or "").lower()
        if weight and "bold" in name and weight < 600:
            _add(findings, "wt-name-mismatch", subject,
                 f"이름 '{face.subfamily}' vs weightClass {weight}")
        if rule.style.startswith("oblique") and face.is_italic:
            _add(findings, "wt-synthetic-oblique", subject, "oblique 선언 + italic 파일")
        key = (rule.family.strip().lower(), rule.weight, rule.style,
               tuple(rule.unicode_ranges))
        if key in seen:
            _add(findings, "wt-duplicate-face", subject,
                 f"{rule.family} {css_weight_label(rule.weight)} {rule.style} 중복")
        else:
            seen[key] = binding
    for family in site.families():
        bindings = site.bindings_of(family)
        if len(bindings) > 6:
            _add(findings, "wt-too-many-faces", family, f"face {len(bindings)}개")
        if site.hints.needs_bold:
            has_bold = any(b.face and (b.face.is_bold or (b.face.weight_class or 0) >= 600
                                       or (b.face.is_variable and (b.face.wght_range or (0, 0))[1] >= 600))
                           for b in bindings)
            if not has_bold:
                _add(findings, "wt-no-bold", family,
                     f"굵은 태그 {site.hints.bold}곳인데 bold face 없음")
        if site.hints.needs_italic:
            has_italic = any(b.face and b.face.is_italic for b in bindings)
            if not has_italic:
                _add(findings, "wt-no-italic", family,
                     f"기울임 태그 {site.hints.italic}곳인데 italic face 없음")


# ------------------------------------------------------------------ 라이선스
def check_license(site: Site, findings: list[Finding]) -> None:
    for binding in site.bindings:
        face = binding.face
        if not face:
            continue
        subject = binding.rule.label()
        os2 = face.os2
        if os2 is None:
            _add(findings, "lic-no-copyright", subject, "OS/2 표 없음 — 라이선스 비트 없음")
        else:
            if os2.fs_type & 0x0002:
                _add(findings, "lic-no-embedding", subject,
                     f"fsType 0x{os2.fs_type:04X} — {', '.join(os2.fs_type_bits)}")
            if os2.fs_type & 0x0004:
                _add(findings, "lic-preview-print", subject,
                     f"fsType 0x{os2.fs_type:04X}")
            if os2.fs_type & 0x0008:
                _add(findings, "lic-editable", subject, f"fsType 0x{os2.fs_type:04X}")
            if os2.fs_type & 0x0100:
                _add(findings, "lic-bitmap-only", subject, f"fsType 0x{os2.fs_type:04X}")
            if os2.vendor_id.strip() in ("", "UKWN", "NONE", "N/A"):
                _add(findings, "lic-vendor-unknown", subject,
                     f"achVendID '{os2.vendor_id}'")
        names = face.names
        if names:
            if not names.get(13):
                _add(findings, "lic-no-license-text", subject, "name ID 13 없음")
            if not names.get(14):
                _add(findings, "lic-no-license-url", subject, "name ID 14 없음")
            if not names.get(0):
                _add(findings, "lic-no-copyright", subject, "name ID 0 없음")
            texts = " ".join(filter(None, [names.text(0), names.text(13)]))
            if "Reserved Font Name" in texts:
                _add(findings, "lic-reserved-name", subject, "name ID 0/13 에 Reserved Font Name")
            if "All rights reserved" in texts:
                _add(findings, "lic-rights-reserved", subject, "저작권 문장에 All rights reserved")


# ----------------------------------------------------------------------- CSS
def _normal_hint(name: str) -> str:
    lowered = (name or "").strip().lower()
    return {"ttf": "truetype", "otf": "opentype"}.get(lowered, lowered)


def check_css(site: Site, findings: list[Finding]) -> None:
    sheet = site.css
    if not sheet.faces:
        _add(findings, "css-no-fontface", site.css.path, "@font-face 0개")
    for binding in site.bindings:
        rule = binding.rule
        subject = rule.label() or sheet.path
        if binding.error:
            _add(findings, "css-src-missing", subject, binding.error)
        formats = rule.formats
        if any(source.kind == "url" for source in rule.sources) and not rule.sources[0].format:
            if not all(source.format for source in rule.sources if source.kind == "url"):
                _add(findings, "css-src-no-format", subject, rule.declarations.get("src", "")[:80])
        if formats and formats[0] != "woff2" and "woff2" in formats:
            _add(findings, "css-src-order", subject, ", ".join(formats))
        if rule.sources and rule.sources[0].kind == "local":
            _add(findings, "css-local-first", subject, f"local('{rule.sources[0].value}')")
        if not rule.display:
            _add(findings, "css-no-display", subject, "font-display 없음")
        elif rule.display == "block":
            _add(findings, "css-display-block", subject, "font-display: block")
        if rule.unicode_invalid:
            _add(findings, "css-range-invalid", subject, ", ".join(rule.unicode_invalid[:4]))
        if binding.face and rule.unicode_ranges:
            hidden = [code for code in sorted(site.profile.codepoints)
                      if binding.face.covers(code) and not rule.covers_codepoint(code)]
            if hidden:
                _add(findings, "css-range-narrow", subject,
                     f"{len(hidden)}자 · {text_mod.sample(hidden)}")
        if binding.face:
            for source in rule.sources:
                if source.kind != "url" or not source.format:
                    continue
                hint = _normal_hint(source.format)
                guess = _normal_hint(source.extension_format)
                if hint and guess and hint != guess:
                    _add(findings, "css-format-hint-wrong", subject,
                         f"{source.value.split('/')[-1]} + format('{source.format}')")
        if any(url.startswith(("http://", "https://", "//")) for url in rule.urls):
            _add(findings, "css-remote-host", subject, rule.urls[0][:60])
        if rule.weight_raw and rule.problems:
            for problem in rule.problems:
                if "font-weight" in problem:
                    _add(findings, "css-weight-range-invalid", subject, problem)
    if not site.preloaded:
        _add(findings, "css-no-preload", site.css.path, "rel=preload as=font 없음")
    needed = set(site.css.families()) or {name for stack in site.stacks for name in stack[:1]}
    for stack in site.stacks:
        for family in needed:
            if family in stack and len(stack) == 1:
                _add(findings, "css-no-fallback", family, "font-family: " + ", ".join(stack))
                break
    if not site.stacks:
        for family in site.families():
            _add(findings, "css-no-fallback", family, "font-family 스택을 찾지 못했습니다")


def evaluate(site: Site) -> list[Finding]:
    findings: list[Finding] = []
    check_format(site, findings)
    check_coverage(site, findings)
    check_glyphs(site, findings)
    check_metrics(site, findings)
    check_weights(site, findings)
    check_license(site, findings)
    check_css(site, findings)
    unique: list[Finding] = []
    seen: set[tuple[str, str, str]] = set()
    for finding in findings:
        key = (finding.rule, finding.subject, finding.evidence)
        if key in seen:
            continue
        seen.add(key)
        unique.append(finding)
    unique.sort(key=lambda finding: (SEVERITY_ORDER[finding.severity],
                                     finding.spec.area, finding.rule))
    return unique


def rule_catalog(area: str = "") -> list[RuleSpec]:
    specs = list(RULE_LIST)
    if area:
        specs = [spec for spec in specs if spec.area == area]
    return specs


def catalog_counts() -> dict[str, int]:
    counts: dict[str, int] = {}
    for spec in RULE_LIST:
        counts[spec.area] = counts.get(spec.area, 0) + 1
    return counts


def severity_counts(findings: list[Finding]) -> dict[str, int]:
    counts = {"block": 0, "warn": 0, "note": 0}
    for finding in findings:
        counts[finding.severity] += 1
    return counts
