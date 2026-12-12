"""규칙 카탈로그와 판정 — 열 영역, 규칙 71종.

모든 규칙은 **증거**를 남긴다. '위험하다'가 아니라 '이 입력이 통과한다', '이 두 집합이
겹친다', '이 길이에서 0.3초가 걸린다'처럼 재현 가능한 문장으로 적는다. 규칙마다
`fine_when`(이럴 때는 괜찮다)을 붙여, 맥락을 아는 사람이 판정을 뒤집을 수 있게 한다.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from . import ast, textscan
from .charset import CharSet, category, dot
from .model import PatternUnit


@dataclass(frozen=True)
class Rule:
    id: str
    area: str
    severity: str          # block | warn | info
    title: str
    why: str
    fix: str
    fine_when: str = ""


@dataclass
class Finding:
    rule: str
    severity: str
    area: str
    pattern: str
    detail: str
    evidence: str = ""

    def as_dict(self) -> dict:
        return {"rule": self.rule, "severity": self.severity, "area": self.area,
                "pattern": self.pattern, "detail": self.detail, "evidence": self.evidence}


SEVERITY_WEIGHT = {"block": 6.0, "warn": 2.0, "info": 0.5}
SEVERITY_CAP = {"block": 45.0, "warn": 25.0, "info": 10.0}

AREAS = ("문법", "앵커", "문자부류", "반복", "캡처", "유니코드", "이스케이프", "의도", "비용", "고치기")


def _r(*rows) -> tuple[Rule, ...]:
    return tuple(Rule(*row) for row in rows)


RULES: tuple[Rule, ...] = _r(
    # ── 문법 ────────────────────────────────────────────────────────────────
    ("syntax-invalid", "문법", "block", "컴파일되지 않는다",
     "re.compile 이 예외를 낸다 — 이 패턴은 한 번도 매칭에 쓰인 적이 없다.",
     "오류 문구의 위치를 고치고 다시 컴파일한다.", "패턴을 문자열로만 보관하는 경우"),
    ("syntax-warning", "문법", "warn", "컴파일은 되지만 경고가 난다",
     "Python 이 지금은 받아 주지만 나중에 의미가 바뀌거나 오류가 될 문법이다(중첩 집합 등).",
     "경고 문구대로 고친다 — `[[]` → `[\\[]`.", "경고를 확인하고 그대로 두기로 한 경우"),
    ("syntax-empty-pattern", "문법", "warn", "빈 패턴 / 0글자만 매칭",
     "빈 문자열만 받는 패턴은 모든 입력에서 '찾았다'가 된다 — 검증이면 전부 실패, 추출이면 무한 루프.",
     "패턴을 채우거나, 검증이면 최소 길이를 따로 본다.", "의도적으로 빈 입력을 허용할 때"),
    ("syntax-atomic-version", "문법", "info", "3.11 이상 문법을 쓴다",
     "원자 그룹 `(?>…)` 이나 소유 양화 `++` 는 Python 3.11부터다 — 3.10 이하에서 컴파일되지 않는다.",
     "지원 버전을 pyproject 의 requires-python 에 적거나, 원자 그룹 없이 다시 쓴다.",
     "실행 환경이 3.11 이상으로 고정된 경우"),
    ("syntax-verbose-hash", "문법", "warn", "VERBOSE 에서 `#` 뒤가 주석",
     "re.VERBOSE 에서는 이스케이프하지 않은 `#` 뒤가 전부 주석이라 패턴 일부가 조용히 사라진다.",
     "`\\#` 로 이스케이프하거나 `[#]` 로 클래스에 넣는다.", "주석을 의도한 경우"),
    ("syntax-locale-str", "문법", "block", "str 패턴에 LOCALE",
     "re.LOCALE 은 bytes 패턴에만 쓸 수 있다 — str 과 함께 쓰면 TypeError.",
     "str 이면 유니코드 기본 동작을 쓰고 ASCII 가 필요하면 re.ASCII 를 쓴다.", "bytes 패턴"),
    ("syntax-global-flag-middle", "문법", "warn", "전역 플래그가 중간에 있다",
     "`(?i)` 는 3.11부터 패턴 맨 처음에만 올 수 있다 — 중간에 있으면 오류다.",
     "플래그를 패턴 앞으로 옮기거나 `(?i:…)` 부분 플래그로 바꾼다.", "3.10 이하에서만 도는 코드"),
    ("syntax-long-lookbehind", "문법", "warn", "lookbehind 폭이 넓다",
     "lookbehind 는 고정 폭이어야 하고, 폭이 넓으면 엔진이 뒤에서 그만큼 되짚는다.",
     "폭을 3글자 이하로 줄이거나 lookahead 로 뒤집는다.", "뒤 문맥을 꼭 봐야 할 때"),

    # ── 앵커 ────────────────────────────────────────────────────────────────
    ("anchor-dollar-newline", "앵커", "block", "`$` 는 끝의 개행을 통과시킨다",
     "Python 의 `$` 는 문자열 끝 **또는 끝의 `\\n` 바로 앞**에서 매칭된다 — `^[a-z]+$` 에 `abc\\n` 이 통과한다.",
     "끝을 `\\Z`(또는 `fullmatch`)로 바꾼다.", "입력에서 개행을 먼저 잘라 내는 경우"),
    ("anchor-prefix-passes", "앵커", "block", "앞부분만 맞아도 통과한다",
     "`re.match` 는 문자열 **앞에서 시작**만 본다 — 뒤에 무엇이 붙어도 상관없다.",
     "`re.fullmatch` 로 바꾸거나 `\\A(?:…)\\Z` 로 감싼다.", "접두사 검사가 목적인 경우"),
    ("anchor-end-only", "앵커", "info", "끝만 고정하고 시작은 안 고정",
     "`$`/`\\Z` 만 있으면 앞에 무엇이 붙어도 통과한다 — `xxabc` 가 `abc$` 에 걸린다.",
     "`\\A(?:…)\\Z` 로 양끝을 고정하거나 `fullmatch` 를 쓴다.", "문자열 끝에서만 찾으면 될 때"),
    ("anchor-multiline-caret", "앵커", "warn", "MULTILINE 의 `^` 는 줄마다",
     "re.MULTILINE 에서 `^`/`$` 는 모든 줄의 시작/끝이다 — 한 줄만 맞으면 통과한다.",
     "전체 검증이면 `\\A`/`\\Z` 를 쓴다.", "줄 단위 처리가 목적"),
    ("anchor-word-boundary", "앵커", "info", "`\\b` 는 경계가 아니라 '단어 문자' 경계",
     "`\\b` 는 앞뒤가 `\\w` 인지로만 판단한다 — 한글·숫자·밑줄이 붙으면 경계가 아니다.",
     "문서 경계를 원하면 `(?<![\\w])`/`(?![\\w])` 처럼 직접 적는다.", "단어 경계가 목적"),
    ("anchor-end-not-last", "앵커", "warn", "`$` 뒤에 더 있다",
     "`$` 뒤의 요소는 '끝'에서만 맞을 수 있어 사실상 도달 불가능하거나, 의도와 다르게 동작한다.",
     "`$` 를 패턴 끝으로 옮긴다.", "여러 줄 모드에서 줄 끝을 뜻할 때"),
    ("anchor-caret-in-class", "앵커", "info", "클래스 안의 `^`/`$` 는 글자",
     "`[^…]` 의 `^` 만 부정이고, 클래스 안의 다른 `^`/`$` 는 글자 그대로다.",
     "의도가 앵커라면 클래스 밖으로 뺀다.", "글자 `^`/`$` 를 찾을 때"),
    ("anchor-lookaround-only", "앵커", "info", "앵커가 lookaround 안에만 있다",
     "lookaround 는 폭이 0이라 바깥 패턴의 위치를 고정하지 않는다.",
     "전체 일치가 필요하면 바깥에 `\\A`/`\\Z` 를 둔다.", "조건 검사만 필요할 때"),

    # ── 문자부류 ─────────────────────────────────────────────────────────────
    ("charclass-dot-newline", "문자부류", "warn", "`.` 는 개행을 못 넘는다",
     "DOTALL 이 없으면 `.` 는 `\\n` 을 먹지 않는다 — 여러 줄 본문에서 조용히 실패한다.",
     "개행도 먹어야 하면 `re.DOTALL`, 아니면 `[\\s\\S]` 대신 명시적 클래스를 쓴다.",
     "입력에 개행이 없다고 확인된 경우"),
    ("charclass-negated-newline", "문자부류", "warn", "부정 클래스가 개행을 먹는다",
     "`[^\"']` 는 개행도 포함한다 — 한 줄만 원했는데 다음 줄까지 삼킨다.",
     "`[^\"'\\n]` 처럼 개행을 명시적으로 뺀다.", "여러 줄을 일부러 받을 때"),
    ("charclass-unicode-digit", "문자부류", "warn", "`\\d` 가 아라비아 숫자도 받는다",
     "Python 3 의 `\\d` 는 유니코드 Nd 전체다 — `٣`, `３` 이 숫자 검사를 통과한다.",
     "ASCII 만 원하면 `[0-9]` 또는 `re.ASCII` 를 쓴다.", "유니코드 숫자를 받아야 할 때"),
    ("charclass-unicode-word", "문자부류", "warn", "`\\w` 가 한글·악센트 글자를 받는다",
     "`\\w` 는 유니코드 글자·숫자·밑줄이다 — 아이디 검사에 쓰면 `가나다` 도 통과한다.",
     "ASCII 아이디면 `[A-Za-z0-9_]` + `re.ASCII`.", "유니코드 이름을 허용할 때"),
    ("charclass-unicode-space", "문자부류", "warn", "`\\s` 가 NBSP·전각 공백을 받는다",
     "`\\s` 는 U+00A0, U+3000 같은 공백도 포함한다 — trim·검증이 눈에 안 보이는 공백을 통과시킨다.",
     "`[ \\t\\n\\r\\f\\v]` 로 좁히거나 입력을 정규화한다.", "유니코드 공백을 정상 입력으로 볼 때"),
    ("charclass-ignorecase-fold", "문자부류", "warn", "IGNORECASE 가 다른 글자까지 받는다",
     "유니코드 케이스 폴딩은 1:1 이 아니다 — `k` 가 켈빈 기호 `K`(U+212A), `s` 가 `ſ`(U+017F)와 매칭된다.",
     "ASCII 만 원하면 `re.ASCII|re.IGNORECASE`.", "유니코드 대소문자 무시가 목적"),
    ("charclass-case-complement", "문자부류", "info", "대소문자 한쪽만 받는다",
     "`[A-Z]` 만 있으면 소문자 입력이 거절된다 — IGNORECASE 가 없으면 `abc` 는 통과하지 못한다.",
     "`[A-Za-z]` 로 넓히거나 `re.IGNORECASE` 를 쓴다.", "대문자만 허용하는 형식"),
    ("charclass-posix-class", "문자부류", "warn", "`[.alpha.]` 는 POSIX 문법이 아니다",
     "Python re 는 `[[:alpha:]]` 를 지원하지 않는다 — `[`, `:`, `a`, `l`, `p`, `h` 글자 집합으로 읽힌다.",
     "`[A-Za-z]` 나 `\\w`(re.ASCII) 로 적는다.", "다른 엔진용 패턴을 옮겨 온 경우"),
    ("charclass-crlf", "문자부류", "warn", "`\\n` 만 빼고 `\\r` 은 남긴다",
     "CRLF 입력에서 `[^\\n]` 은 `\\r` 을 값에 남긴다 — 파일·헤더 파싱이 한 글자씩 어긋난다.",
     "`[^\\r\\n]` 로 둘 다 뺀다.", "입력이 LF 만인 것이 확인된 경우"),
    ("charclass-redundant-ascii-word", "문자부류", "info", "`[a-zA-Z0-9_]` 는 `\\w`(ASCII)",
     "같은 집합을 길게 적었다 — 읽기 어렵고 빠뜨리기 쉽다.",
     "`re.ASCII` 와 함께 `\\w` 로 줄이거나 그대로 둔다.", "명시성을 위해 일부러 적은 경우"),

    # ── 반복 ────────────────────────────────────────────────────────────────
    ("backtrack-nested-repeat", "반복", "block", "반복 두 겹이 같은 글자를 먹는다",
     "`(a+)+` 처럼 안쪽 반복이 먹은 글자를 바깥 반복이 또 먹을 수 있으면 경우의 수가 지수로 는다.",
     "바깥 반복을 원자 그룹으로(`(?>a+)+`) 만들거나 반복 구조를 없앤다.", "안쪽·바깥이 서로 다른 글자만 먹을 때"),
    ("backtrack-ambiguous-alternation", "반복", "block", "반복 안 갈래가 같은 문자열을 받는다",
     "`(a|ab)+` 처럼 두 갈래가 같은 접두사를 받으면 엔진이 두 길을 다 시도한다.",
     "갈래를 결정적으로 만들거나(왼쪽을 더 길게), 원자 그룹을 쓴다.", "갈래가 서로 겹치지 않을 때"),
    ("backtrack-nullable-repeat", "반복", "warn", "반복 몸통이 빈 문자열을 받는다",
     "`(a*)*`, `(\\s?)*` 는 0글자를 계속 반복할 수 있어 엔진이 빈 반복을 시도한다.",
     "몸통이 최소 1글자를 먹게 만든다(`a+`), 또는 `(?:…)` 밖에서 ?를 뺀다.", "엔진이 빈 반복을 자동으로 끊는 것을 아는 경우"),
    ("backtrack-adjacent-repeat", "반복", "warn", "나란한 반복이 같은 글자를 나눠 먹는다",
     "`\\d+\\d+` 는 경계를 정하는 데 경우의 수가 곱해진다(다항).",
     "하나로 합친다(`\\d{2,}`).", "두 부분이 서로 다른 문자일 때"),
    ("backtrack-optional-chain", "반복", "warn", "선택이 줄줄이 붙었다",
     "`a?a?a?a?a?b` 는 시도 조합이 곱해진다 — 길어질수록 급격히 느려진다.",
     "`a{0,5}` 처럼 한 번에 적는다.", "선택이 4개 이하일 때"),
    ("backtrack-huge-bounded-repeat", "반복", "warn", "유한 반복 두 겹의 경우의 수가 크다",
     "`(a{1,1000}){1,1000}` 은 유한하지만 경우의 수가 10^6 이다.",
     "상한을 줄이거나 반복을 한 겹으로 만든다.", "상한이 작을 때"),
    ("backtrack-backref-repeat", "반복", "warn", "역참조가 반복 안에 있다",
     "`(\\w+)\\1+` 는 참조 길이를 미리 알 수 없어 백트래킹이 길어진다.",
     "역참조를 반복 밖으로 빼거나 고정 길이로 만든다.", "참조 길이가 고정일 때"),
    ("backtrack-dotstar-gap", "반복", "info", "`.*` 뒤의 리터럴 탐색",
     "`search` 에서 `.*x` 는 매 시작 위치마다 다시 훑는다 — 실패 입력에서 제곱으로 는다.",
     "시작 앵커를 두거나, 리터럴 앞에 문자 클래스를 좁힌다.", "입력이 짧거나 앵커가 있을 때"),
    ("backtrack-measured-timeout", "반복", "block", "측정: 입력이 제한 시간을 넘겼다",
     "자식 프로세스가 32글자 이하 입력에서 끝나지 않았다 — 실제로 폭발한다.",
     "원자 그룹·소유 양화로 바꾸거나 구조를 결정적으로 만든다.", "입력 길이 상한이 아주 작을 때"),
    ("backtrack-measured-exponential", "반복", "block", "측정: 지수적으로 느려진다",
     "입력을 두 배로 늘릴 때 시간이 4배 이상으로 뛴다.",
     "원자 그룹·소유 양화로 바꾸거나 구조를 결정적으로 만든다.", "입력이 항상 짧게 잘려 있을 때"),
    ("backtrack-measured-quadratic", "반복", "warn", "측정: 제곱으로 느려진다",
     "입력을 두 배로 늘릴 때 시간이 4배 안팎으로 는다 — 긴 입력에서 눈에 띈다.",
     "반복 경계를 정하거나 입력 길이를 제한한다.", "입력이 짧을 때"),
    ("backtrack-measured-superlinear", "반복", "info", "측정: 선형보다 빠르게 는다",
     "제곱은 아니지만 입력이 늘수록 선형보다 빠르게 느려진다.",
     "입력 길이 상한을 둔다.", "입력이 작을 때"),
    ("backtrack-no-length-cap", "반복", "info", "입력 길이 상한이 없다",
     "무한 반복이 있는 패턴을 사용자 입력에 그대로 건다 — 길이 상한이나 타임아웃이 없으면 한 요청이 스레드를 붙잡는다.",
     "매칭 전에 `len(text)` 를 제한한다(예: 4096자).", "입력이 이미 잘려 있을 때"),

    # ── 캡처 ────────────────────────────────────────────────────────────────
    ("group-capture-in-lookaround", "캡처", "info", "lookaround 안에서 캡처한다",
     "lookaround 는 조건만 보는 자리다 — 그 안의 캡처는 결과에 남지만 대개 쓰이지 않는다.",
     "`(?:…)` 로 바꿔 비용과 번호를 줄인다.", "조건 안 값이 필요할 때"),
    ("group-ref-unmatched-empty", "캡처", "warn", "안 잡힌 그룹의 역참조는 빈 문자열",
     "`(a)?\\1` 은 그룹이 없을 때 빈 문자열 참조로 **매칭에 성공**한다 — 검증이 헐거워진다.",
     "참조를 조건부로 만들거나(`(?(1)…|…)`) 그룹을 필수로 만든다.", "빈 값을 허용할 때"),
    ("group-backref-ignores-case", "캡처", "info", "IGNORECASE 에서 역참조도 대소문자를 무시한다",
     "`(?i)(\\w)\\1` 은 `aA` 도 통과한다 — 참조한 값과 '같은 글자'가 아니라 '같은 글자(대소문자 무시)'다.",
     "정확히 같은 값을 원하면 IGNORECASE 를 빼거나 비교를 따로 한다.", "대소문자 무시가 목적일 때"),
    ("group-many-unnamed", "캡처", "info", "이름 없는 그룹이 많다",
     "그룹이 10개를 넘으면 번호 참조가 깨지기 쉽다.",
     "`(?P<name>…)` 으로 이름을 붙인다.", "번호로만 쓰는 짧은 패턴"),
    ("group-unused-capture", "캡처", "info", "잡기만 하고 안 쓰는 그룹",
     "캡처 그룹은 결과에 담기고 비용이 든다 — 참조·추출에 안 쓰면 `(?:…)` 로 충분하다.",
     "`(?:…)` 로 바꾼다.", "나중에 결과에서 꺼내 쓸 때"),
    ("group-capture-in-repeat", "캡처", "warn", "반복 안 캡처는 마지막 값만 남는다",
     "`(\\w+\\s?)+` 의 그룹 1 은 반복이 끝난 뒤 **마지막 반복** 값이다 — 전부 모은다고 생각하면 틀린다.",
     "`findall` 로 모으거나 반복 밖에서 캡처한다.", "마지막 값만 필요할 때"),
    ("group-named-mixed", "캡처", "info", "이름 참조와 번호 참조를 섞었다",
     "같은 그룹을 두 방식으로 부르면 순서가 바뀔 때 조용히 어긋난다.",
     "한 방식으로 통일한다.", "짧은 패턴에서 번호가 더 읽기 쉬울 때"),

    # ── 유니코드 ─────────────────────────────────────────────────────────────
    ("unicode-nfd-mismatch", "유니코드", "warn", "자모로 분해된 입력을 못 받는다",
     "`가` 를 패턴에 적으면 NFD(자모 분리, macOS 파일명) 로 들어온 `가` 는 매칭되지 않는다.",
     "매칭 전에 `unicodedata.normalize('NFC', text)` 를 건다.", "입력이 항상 NFC 인 것이 확인된 경우"),
    ("unicode-combining-mark", "유니코드", "info", "결합 문자를 세지 않는다",
     "`\\w` 는 결합 문자(combining mark)를 포함하지 않는다 — `e`+`´` 가 두 글자로 보인다.",
     "정규화 후 판정하거나 길이를 코드포인트가 아니라 문자소로 센다.", "ASCII 만 다룰 때"),
    ("unicode-zero-width", "유니코드", "warn", "보이지 않는 글자가 통과한다",
     "U+200B(제로폭 공백), U+FEFF(BOM) 은 `\\S`·`.` 를 통과한다 — 아이디·파일명이 눈에 안 보이게 달라진다.",
     "검증 전에 제거하거나 허용 문자 목록으로 뒤집는다.", "내부 데이터를 그대로 다룰 때"),
    ("unicode-surrogate", "유니코드", "warn", "서로게이트 코드를 다룬다",
     "`\\ud800-\\udfff` 구간은 파이썬 str 에서 거의 오지 않는다 — 인코딩 오류를 만든다.",
     "구간을 지우고 실제 문자 범위를 쓴다.", "이진 데이터를 str 로 변환한 경우"),
    ("unicode-emoji-length", "유니코드", "info", "이모지·ZWJ 를 한 글자로 안 센다",
     "`len()`·`{n}` 은 코드포인트를 센다 — `👨‍👩‍👧` 는 5글자다.",
     "길이 제한은 문자소(grapheme) 단위로 따로 센다.", "이모지를 허용하지 않을 때"),
    ("unicode-casefold-turkish", "유니코드", "info", "터키어 i 를 구분하지 않는다",
     "IGNORECASE 는 `I`/`ı` 를 같은 글자로 보지 않는다 — 로케일별 규칙과 다르다.",
     "대소문자 구분 없이 비교할 값을 정규화해 둔다.", "터키어 입력이 없는 경우"),

    # ── 이스케이프 ───────────────────────────────────────────────────────────
    ("escape-double-escaped", "이스케이프", "warn", "`\\\\d` 는 글자 d 다",
     "문자열에서 `\\\\d` 로 적으면 정규식은 `\\d`(역슬래시+d)를 받는다 — 숫자가 아니라 `d` 를 찾는다.",
     "raw 문자열 `r\"\\d\"` 로 적는다.", "글자 `d` 를 찾을 때"),
    ("escape-unsupported", "이스케이프", "warn", "이 엔진에 없는 이스케이프",
     "`\\p{L}`, `\\R`, `\\h` 는 Python re 에 없다 — 글자 그대로 처리된다.",
     "유니코드 범주가 필요하면 `regex` 모듈이나 명시적 범위를 쓴다.", "다른 엔진용 패턴을 옮겨 온 경우"),
    ("escape-backspace-class", "이스케이프", "warn", "`[\\b]` 는 백스페이스",
     "클래스 안의 `\\b` 는 단어 경계가 아니라 U+0008 이다.",
     "단어 경계는 클래스 밖에 쓴다.", "백스페이스를 찾을 때"),
    ("escape-unescaped-dot", "이스케이프", "warn", "점을 이스케이프하지 않았다",
     "`\\d+.\\d+` 의 `.` 는 아무 글자나 받는다 — `1x2` 도 통과한다.",
     "`\\.` 로 바꾼다.", "아무 글자를 받아야 할 때"),
    ("escape-slash", "이스케이프", "info", "`\\/` 는 필요 없다",
     "Python re 에서 `/` 는 특별하지 않다 — JS 습관이 남은 흔적이다.",
     "`/` 로 적는다.", "JS 와 같은 문자열을 공유할 때"),
    ("escape-nonraw-literal", "이스케이프", "info", "raw 가 아닌 문자열에서 왔다",
     "`\"\\\\d\"` 같은 비-raw 문자열은 `\\d` 가 먼저 문자열 이스케이프로 해석된다 — `\\b` 는 백스페이스가 된다.",
     "`r\"...\"` 로 적는다.", "이미 두 번 이스케이프한 것을 의도한 경우"),
    ("escape-octal", "이스케이프", "info", "8진 이스케이프로 읽힌다",
     "`\\0` 뒤에 숫자가 붙으면 8진수로 읽힌다 — `\\08` 은 `\\0` + `8` 이다.",
     "널 문자는 `\\x00` 으로 적는다.", "8진수를 의도한 경우"),
    ("escape-anchor-char", "이스케이프", "info", "`\\^`·`\\$` 는 글자",
     "이스케이프한 앵커는 글자다 — 위치를 고정하려던 것이면 아무 효과가 없다.",
     "앵커로 쓰려면 이스케이프를 뺀다.", "글자 `^`/`$` 를 찾을 때"),

    # ── 의도 ────────────────────────────────────────────────────────────────
    ("intent-email", "의도", "warn", "직접 만든 이메일 정규식",
     "이메일 주소 문법은 생각보다 넓다(따옴표 로컬파트, IP 리터럴, IDN) — 정규식 하나로 검증하면 멀쩡한 주소를 거절한다.",
     "형식은 느슨하게(`[^@\\s]+@[^@\\s]+`) 보고, 실제 확인은 메일 발송으로 한다.", "내부 주소 형식만 검사할 때"),
    ("intent-url", "의도", "warn", "직접 만든 URL 정규식",
     "URL 정규식은 IPv6·userinfo·IDN·포트에서 새기 쉽다 — 실패하면 정상 링크를 버린다.",
     "`urllib.parse` 로 스킴·호스트를 나눠 확인한다.", "http(s) 만 받기로 한 경우"),
    ("intent-phone", "의도", "info", "전화번호 형식이 하나뿐이다",
     "국가번호·하이픈·공백 변형을 한 패턴으로 잡으면 실제 입력의 절반을 놓친다.",
     "숫자만 남긴 뒤 길이로 판정한다.", "한 국가·한 형식만 받을 때"),
    ("intent-html-strip", "의도", "warn", "정규식으로 HTML 을 지운다",
     "`<[^>]+>` 는 따옴표 안의 `>` 나 주석·스크립트에서 깨진다 — 살균(sanitize)이 아니다.",
     "HTML 파서로 지우고, 출력은 이스케이프한다.", "태그처럼 보이는 문자열을 지울 뿐일 때"),
    ("intent-password", "의도", "info", "비밀번호를 정규식으로 검사한다",
     "길이·조합 규칙은 lookahead 여러 개보다 `len()` 과 문자 종류 세기로 확인하는 편이 명확하다.",
     "길이는 len, 종류는 any() 로 본다.", "한 줄 검사로 끝내야 할 때"),
    ("intent-empty-passes", "의도", "warn", "검증인데 빈 문자열이 통과한다",
     "fullmatch 검증에서 패턴이 빈 문자열을 받으면 필수 입력이 비어도 통과한다.",
     "`+` 로 바꾸거나 호출 전에 빈 값을 막는다.", "빈 값을 허용할 때"),
    ("intent-trim-by-regex", "의도", "info", "공백 제거를 정규식으로 한다",
     "`^\\s*|\\s*$` 는 유니코드 공백을 지우지만 줄바꿈까지 지운다 — `strip()` 과 다르다.",
     "`str.strip()` 을 쓴다.", "여러 줄을 일부러 합칠 때"),
    ("intent-no-timeout", "의도", "info", "매칭에 시간 제한이 없다",
     "정규식 엔진은 중간에 멈추지 않는다 — 위험한 패턴 하나가 프로세스를 붙잡는다.",
     "입력 길이 상한 + 별도 프로세스/스레드 타임아웃을 둔다.", "입력이 신뢰된 데이터일 때"),

    # ── 비용 ────────────────────────────────────────────────────────────────
    ("cost-compile-slow", "비용", "info", "컴파일이 느리다",
     "`re.compile` 이 5ms 를 넘으면 요청마다 컴파일할 때 눈에 띈다.",
     "모듈 로드 시 한 번만 컴파일해 둔다.", "한 번만 쓰는 스크립트"),
    ("cost-long-pattern", "비용", "info", "패턴이 길다",
     "500자를 넘는 패턴은 읽기도 고치기도 어렵다 — 대개 조각으로 나눌 수 있다.",
     "여러 패턴으로 나누거나 이름 있는 조각으로 조립한다.", "자동 생성된 패턴"),
    ("cost-many-alternatives", "비용", "info", "갈래가 많다",
     "갈래 40개 이상은 한 글자씩 비교한다 — 사전(Aho–Corasick) 쪽이 빠르다.",
     "고정 문자열 목록이면 사전 매칭으로 바꾼다.", "갈래가 적을 때"),
    ("cost-unicode-class", "비용", "info", "유니코드 클래스가 넓다",
     "`\\w`/`\\d` 는 유니코드 표를 본다 — ASCII 만 다루면 `re.ASCII` 가 더 빠르고 분명하다.",
     "`re.ASCII` 를 붙인다.", "유니코드 입력을 다룰 때"),

    # ── 고치기 ───────────────────────────────────────────────────────────────
    ("fix-available", "고치기", "info", "자동으로 고칠 수 있다",
     "같은 매칭을 유지하면서 안전하게 바꿀 수 있는 후보가 있다.",
     "`fix` 로 제안을 보고 샘플 검증 결과를 확인한다.", "직접 쓰는 편이 읽기 좋을 때"),
    ("fix-changes-matches", "고치기", "warn", "고치면 매칭이 달라진다",
     "제안한 수정이 샘플 입력에서 원래와 다른 결과를 낸다 — 그대로 적용하면 동작이 바뀐다.",
     "수정을 적용하지 말고 손으로 다시 쓴다.", "바뀐 동작이 의도한 것일 때"),
    ("fix-needs-311", "고치기", "info", "수정에 3.11 문법이 필요하다",
     "원자 그룹·소유 양화는 3.11부터다.",
     "지원 버전을 확인하고 적용한다.", "3.10 이하를 지원해야 할 때"),
)

RULES_BY_ID: dict[str, Rule] = {rule.id: rule for rule in RULES}


def catalog(area: str | None = None, severity: str | None = None) -> list[Rule]:
    out = []
    for rule in RULES:
        if area and rule.area != area:
            continue
        if severity and rule.severity != severity:
            continue
        out.append(rule)
    return out


def counts() -> dict[str, dict[str, int]]:
    table: dict[str, dict[str, int]] = {}
    for rule in RULES:
        row = table.setdefault(rule.area, {"block": 0, "warn": 0, "info": 0, "total": 0})
        row[rule.severity] += 1
        row["total"] += 1
    return table


# ── 판정 ────────────────────────────────────────────────────────────────────
ASCII = CharSet.of((0, 0x7F))
PROBES = {
    "trailing_newline": "\n",
    "crlf": "\r\n",
    "arabic_digit": "٣",
    "fullwidth_digit": "３",
    "nbsp": "\u00a0",
    "ideographic_space": "\u3000",
    "kelvin": "\u212a",
    "long_s": "\u017f",
    "zero_width": "\u200b",
    "combining": "e\u0301",
    "emoji": "👨‍👩‍👧",
}


def _matched(unit: PatternUnit, text: str) -> bool | None:
    try:
        compiled = re.compile(unit.pattern, unit.flags)
    except (re.error, ValueError):
        return None
    try:
        if unit.where in ("fullmatch", "match"):
            return compiled.fullmatch(text) is not None if unit.where == "fullmatch" \
                else compiled.match(text) is not None
        if unit.where in ("sub",):
            return compiled.sub("", text) != text
        if unit.where in ("findall", "search", "split"):
            return bool(compiled.search(text))
        return bool(compiled.search(text))
    except Exception:  # noqa: BLE001 - 매칭 중 오류는 판정 불가
        return None


def _is_dot(cs: CharSet) -> bool:
    return cs == dot(False) or cs == dot(True) or cs.is_everything()


def _look_bodies(root: ast.Node) -> set:
    found = set()
    for node in ast.walk(root):
        if isinstance(node, ast.Look):
            for sub in ast.walk(node.body):
                if isinstance(sub, ast.Anchor):
                    found.add(sub)
    return found


def _lit_sets(parsed: ast.Parsed) -> list[CharSet]:
    return [node.cs for node in ast.walk(parsed.root) if isinstance(node, ast.Lit)]


def _text(unit: PatternUnit) -> dict:
    verbose = bool(unit.flags & re.VERBOSE)
    return {
        "tokens": textscan.tokens(unit.pattern, ignore_space=verbose),
        "escapes": textscan.escapes(unit.pattern),
        "dots": textscan.unescaped_dots(unit.pattern, verbose),
        "dollar_end": textscan.ends_with_dollar(unit.pattern, verbose),
        "globals": textscan.inline_global_flags(unit.pattern),
    }


def evaluate(parsed: ast.Parsed, unit: PatternUnit, risk_candidates: list | None = None,
             measured=None) -> list[Finding]:
    """패턴 하나를 열 영역으로 판정한다. `measured` 는 measure.Curve."""
    out: list[Finding] = []

    def add(rule_id: str, detail: str, evidence: str = "") -> None:
        rule = RULES_BY_ID[rule_id]
        out.append(Finding(rule=rule_id, severity=rule.severity, area=rule.area,
                           pattern=unit.name, detail=detail, evidence=evidence))

    if parsed.error:
        add("syntax-invalid", parsed.error)
        if unit.flags & re.LOCALE:
            add("syntax-locale-str", "re.LOCALE + str 패턴")
        if any(position > 0 for position, _letters in textscan.inline_global_flags(unit.pattern)):
            add("syntax-global-flag-middle", "전역 플래그가 패턴 중간에 있다")
        for bad in ("\\p", "\\R", "\\h", "\\H", "\\e"):
            if bad in parsed.pattern:
                add("escape-unsupported", f"`{bad}` 는 Python re 에 없다")
        return out
    for message in parsed.warnings:
        add("syntax-warning", message)

    text = _text(unit)
    root = parsed.root
    if ast.can_be_empty_only(root) or not unit.pattern:
        add("syntax-empty-pattern", "패턴이 0글자만 받는다")
    if ast.has_atomic(root):
        add("syntax-atomic-version", "원자 그룹/소유 양화 사용")
    if unit.flags & re.VERBOSE and any(t.kind == "comment" for t in text["tokens"]):
        add("syntax-verbose-hash", "VERBOSE 에서 주석으로 잘린 구간이 있다")
    if unit.flags & re.LOCALE:
        add("syntax-locale-str", "re.LOCALE + str 패턴")
    for position, letters in text["globals"]:
        if position > 0:
            add("syntax-global-flag-middle", f"위치 {position}: `(?{letters})`")
    for node in ast.walk(root):
        if isinstance(node, ast.Look) and node.direction < 0:
            width = ast.max_len(node.body)
            if width is None or width > 100:
                add("syntax-long-lookbehind", f"lookbehind 폭 {width}")

    # 앵커 ──────────────────────────────────────────────────────────────────
    start_anchored, end_anchored = ast.top_level_anchored(root)
    anchor_kinds = ast.anchors(root)
    if text["dollar_end"]:
        probe = (ast.example(root) + "\n")
        if _matched(unit, probe) is not False:
            add("anchor-dollar-newline", "`$` 로 끝난다 — 끝의 개행이 통과할 수 있다",
                f"`{probe!r}` 로 확인")
    if unit.where == "match" and not (start_anchored and end_anchored):
        add("anchor-prefix-passes", "re.match 는 접두사만 본다",
            f"where={unit.where}, 끝 앵커={'있음' if end_anchored else '없음'}")
    if end_anchored and not start_anchored and unit.where in ("search", "match"):
        add("anchor-end-only", "끝만 고정돼 있다")
    if unit.flags & re.MULTILINE and anchor_kinds:
        add("anchor-multiline-caret", "MULTILINE 의 ^/$ 는 줄 단위")
    if "word" in anchor_kinds:
        add("anchor-word-boundary", "`\\b` 는 유니코드 단어 문자 기준")
    for token in text["tokens"]:
        if token.kind != "class":
            continue
        inner = token.text[1:]
        if inner.startswith("^"):
            inner = inner[1:]
        if "^" in inner or "$" in inner:
            add("anchor-caret-in-class", f"`{token.text}` 안의 ^/$ 는 글자")
    visible = [token for token in text["tokens"] if token.kind != "comment"]
    for position, token in enumerate(visible):
        if token.kind == "anchor" and token.text == "$" and position < len(visible) - 1:
            add("anchor-end-not-last", "`$` 뒤에 요소가 더 있다")
            break
    inner_anchors = [a for node in ast.walk(root) if isinstance(node, ast.Look)
                     for a in ast.anchors(node.body)]
    outer_anchors = [node.kind for node in ast.walk(root)
                     if isinstance(node, ast.Anchor) and node not in _look_bodies(root)]
    if inner_anchors and not outer_anchors:
        add("anchor-lookaround-only", "앵커가 lookaround 안에만 있다")

    # 문자부류 ──────────────────────────────────────────────────────────────
    all_sets = _lit_sets(parsed)
    sets = all_sets
    narrow = [cs for cs in sets if cs.size() <= 200_000]
    dot_set = dot(False)
    if any(_is_dot(cs) for cs in all_sets) and not (unit.flags & re.DOTALL):
        add("charclass-dot-newline", "`.` 가 개행을 먹지 않는다")
    for cs in sets:
        if cs.contains(ord("\n")) and cs.size() > 1000 and cs != dot_set:
            add("charclass-negated-newline", "부정 클래스가 개행을 포함한다")
            break
    nonascii_digit = category("digit", False) - category("digit", True)
    for cs in narrow:
        extra = cs & nonascii_digit
        if extra.is_empty():
            continue
        sample = extra.sample() or "٣"
        add("charclass-unicode-digit", "`\\d` 가 아라비아 숫자도 받는다",
            f"`{sample}`(U+{ord(sample):04X}) 가 숫자로 통과")
        break
    nonascii_word = category("word", False) - ASCII
    for cs in narrow:
        extra = cs & nonascii_word
        if extra.is_empty():
            continue
        sample = ((extra & CharSet.of((0xAC00, 0xD7A3))).sample()
                  or (extra & CharSet.of((0xC0, 0xFF))).sample() or extra.sample() or "가")
        add("charclass-unicode-word", "`\\w` 가 한글·악센트 글자도 받는다",
            f"`{sample}` 가 단어 문자로 통과")
        break
    exotic_space = CharSet.of((0xA0, 0xA0), (0x2000, 0x200A), (0x3000, 0x3000))
    for cs in narrow:
        extra = cs & exotic_space
        if extra.is_empty():
            continue
        sample = extra.sample() or "\u00a0"
        add("charclass-unicode-space", "`\\s` 가 NBSP·전각 공백도 받는다",
            f"`{sample!r}`(U+{ord(sample):04X}) 가 공백으로 통과")
        break
    if unit.flags & re.IGNORECASE and not (unit.flags & re.ASCII):
        hits = [name for name in ("kelvin", "long_s") if _matched(unit, PROBES[name])]
        if hits:
            add("charclass-ignorecase-fold", f"IGNORECASE 가 {', '.join(hits)} 를 받는다",
                "`" + "`, `".join(PROBES[h] for h in hits) + "` 통과")
    upper = CharSet.of((0x41, 0x5A))
    lower = CharSet.of((0x61, 0x7A))
    if any(not (cs & upper).is_empty() and (cs & lower).is_empty() for cs in sets) \
            and not (unit.flags & re.IGNORECASE):
        add("charclass-case-complement", "`[A-Z]` 만 있고 소문자는 빠졌다")
    if "[[: " in unit.pattern or "[[:alpha:]]" in unit.pattern or "[[:digit:]]" in unit.pattern:
        add("charclass-posix-class", "POSIX 클래스 표기를 썼다")
    if any(cs.contains(ord("\r")) and not cs.contains(ord("\n")) and not _is_dot(cs)
           for cs in sets):
        add("charclass-crlf", "`\n` 만 제외하고 `\r` 은 값에 남긴다")
    if any(cs == CharSet.text("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ_abcdefghijklmnopqrstuvwxyz")
           for cs in sets):
        add("charclass-redundant-ascii-word", "`[a-zA-Z0-9_]` 는 `\\w`(ASCII) 와 같다")

    # 반복 ──────────────────────────────────────────────────────────────────
    for candidate in (risk_candidates or []):
        rule_map = {
            "nested-repeat": "backtrack-nested-repeat",
            "ambiguous-alternation": "backtrack-ambiguous-alternation",
            "nullable-repeat": "backtrack-nullable-repeat",
            "adjacent-repeat": "backtrack-adjacent-repeat",
            "optional-chain": "backtrack-optional-chain",
            "huge-bounded-repeat": "backtrack-huge-bounded-repeat",
            "backref-repeat": "backtrack-backref-repeat",
            "dotstar-gap": "backtrack-dotstar-gap",
        }
        rule_id = rule_map.get(candidate.kind)
        if rule_id:
            add(rule_id, f"{candidate.label} — {candidate.note}",
                f"겹친 문자 `{candidate.loop.sample() or '?'}`")
    if measured is not None:
        mapping = {
            "timeout": "backtrack-measured-timeout",
            "exponential": "backtrack-measured-exponential",
            "quadratic": "backtrack-measured-quadratic",
            "superlinear": "backtrack-measured-superlinear",
        }
        rule_id = mapping.get(measured.cls)
        if rule_id:
            run = measured.worst()
            evidence = f"{len(measured.witness)}글자 · {run.seconds * 1000:.1f}ms" if run and run.seconds \
                else f"{len(measured.witness)}글자에서 중단"
            add(rule_id, f"측정 곡선 {measured.cls} (기울기 {measured.slope:.1f})", evidence)
    slow = measured is not None and measured.cls in ("timeout", "exponential", "quadratic")
    if (risk_candidates or slow) \
            and any(isinstance(node, ast.Rep) and node.max is None for node in ast.walk(root)):
        if unit.where in ("search", "match", "fullmatch"):
            add("backtrack-no-length-cap", "무한 반복 + 입력 길이 상한 없음")
            add("intent-no-timeout", "매칭 시간 제한 없음")

    # 캡처 ──────────────────────────────────────────────────────────────────
    groups = {node.index for node in ast.walk(root) if isinstance(node, ast.Group) and node.index}
    for node in ast.walk(root):
        if isinstance(node, ast.Look):
            if any(isinstance(sub, ast.Group) and sub.index for sub in ast.walk(node.body)):
                add("group-capture-in-lookaround", "lookaround 안에 캡처 그룹이 있다")
                break
    for node in ast.walk(root):
        if isinstance(node, ast.Rep):
            if any(isinstance(sub, ast.Group) and sub.index
                   for sub in ast.walk(node.body)):
                add("group-capture-in-repeat", "반복 안에서 캡처한다 — 마지막 값만 남는다")
                break
    for node in ast.walk(root):
        if isinstance(node, ast.Backref) and node.index is not None:
            if _inside_optional(root, node):
                add("group-ref-unmatched-empty", "선택 그룹을 참조한다 — 비면 빈 문자열로 통과")
    if (unit.flags & re.IGNORECASE) and any(isinstance(n, ast.Backref) for n in ast.walk(root)):
        add("group-backref-ignores-case", "역참조가 대소문자를 무시한다")
    if len(groups) >= 10 and not any(isinstance(n, ast.Group) and n.name for n in ast.walk(root)):
        add("group-many-unnamed", f"이름 없는 그룹 {len(groups)}개")
    references = any(isinstance(n, ast.Backref) for n in ast.walk(root))
    if len(groups) > 0 and not references and unit.where != "sub":
        add("group-unused-capture", f"잡기 그룹 {len(groups)}개, 참조 없음")
    named = {n.name for n in ast.walk(root) if isinstance(n, ast.Group) and n.name}
    numbered = any(isinstance(n, ast.Backref) and n.index is not None for n in ast.walk(root))
    if named and numbered:
        add("group-named-mixed", "이름 참조와 번호 참조를 섞었다")

    # 유니코드 ──────────────────────────────────────────────────────────────
    hangul = [cs for cs in sets if not (cs & CharSet.of((0xAC00, 0xD7A3))).is_empty()]
    if hangul:
        composed = ast.example(root)
        decomposed = unicodedata.normalize("NFD", composed)
        if _matched(unit, composed) and not _matched(unit, decomposed):
            add("unicode-nfd-mismatch", "NFC 는 통과, NFD 는 실패", f"`{decomposed!r}` 거절")
    if any(not (cs & CharSet.of((0x0300, 0x036F))).is_empty() for cs in narrow) or \
            any(not (cs & CharSet.of((0xAC00, 0xD7A3))).is_empty() for cs in narrow):
        add("unicode-combining-mark", "결합 문자·자모를 따로 세지 않는다")
    if _matched(unit, PROBES["zero_width"]):
        add("unicode-zero-width", "제로폭 문자가 통과한다", "`\\u200b` 통과")
    if any(not (cs & CharSet.of((0xD800, 0xDFFF))).is_empty() and cs.size() < 1_000_000
           for cs in sets):
        add("unicode-surrogate", "서로게이트 구간을 명시적으로 받는다")
    if _matched(unit, PROBES["emoji"]) and ("{" in unit.pattern or "[" in unit.pattern):
        add("unicode-emoji-length", "길이 제한이 코드포인트 기준이다", "`👨‍👩‍👧` 통과")
    if unit.flags & re.IGNORECASE and re.search("[iIıİ]", unit.pattern, re.ASCII):
        add("unicode-casefold-turkish", "i/I 대소문자 규칙이 로케일과 다르다")

    # 이스케이프 ─────────────────────────────────────────────────────────────
    escapes = text["escapes"]
    if re.search(r"\\\\[dwsbAZ]", unit.pattern):
        add("escape-double-escaped", "`\\\\d` 는 글자 d 를 찾는다")
    for bad in ("\\p", "\\R", "\\h", "\\H", "\\e", "\\<", "\\>"):
        if bad in escapes:
            add("escape-unsupported", f"`{bad}` 는 Python re 에 없다")
    if any(t.kind == "class" and "\\b" in t.text for t in text["tokens"]):
        add("escape-backspace-class", "클래스 안 `\\b` 는 백스페이스")
    if text["dots"] and re.search(r"\\[dw]\S{0,3}\.", unit.pattern):
        add("escape-unescaped-dot", "숫자·단어 문자 뒤의 `.` 가 이스케이프되지 않았다")
    if "\\/" in escapes:
        add("escape-slash", "`\\/`")
    if unit.note.startswith("non-raw"):
        add("escape-nonraw-literal", unit.note)
    if re.search(r"\\0[0-9]", unit.pattern):
        add("escape-octal", "`\\0` 뒤에 숫자")
    if "\\^" in escapes or "\\$" in escapes:
        add("escape-anchor-char", "이스케이프한 앵커")

    # 의도 ──────────────────────────────────────────────────────────────────
    strict_tld = re.search(r"\[A-Za-z\]\{2,\}|\[a-zA-Z\]\{2,\}|\[a-z\]\{2,\}", unit.pattern)
    if "@" in unit.pattern and strict_tld and any(cs.intersect(CharSet.text("@")).size() for cs in sets):
        add("intent-email", "직접 만든 이메일 정규식(엄격한 TLD)")
    if "://" in unit.pattern or "www." in unit.pattern:
        add("intent-url", "URL 정규식")
    if "-" in unit.pattern and len(re.findall(r"\\d", unit.pattern)) >= 2:
        add("intent-phone", "전화번호 형식")
    if re.search(r"<\[\^?>\]\+>|<[^>]*\\S[^>]*>", unit.pattern) or "<[^>]+>" in unit.pattern:
        add("intent-html-strip", "태그 제거용 패턴")
    if re.search(r"\(\?=\.\{?\d*,?\d*\}?.*[A-Z]", unit.pattern) or "password" in unit.name.lower():
        add("intent-password", "비밀번호 규칙")
    if unit.where == "fullmatch" and ast.nullable(root):
        add("intent-empty-passes", "fullmatch 인데 빈 문자열 통과")
    if re.search(r"\^\\s\*\|\\s\*\\$|\\s\*\\Z|\^\\s\*", unit.pattern):
        add("intent-trim-by-regex", "정규식으로 trim")

    # 비용 ──────────────────────────────────────────────────────────────────
    compile_time = _compile_seconds(unit)
    if compile_time is not None and compile_time > 0.005:
        add("cost-compile-slow", f"컴파일 {compile_time * 1000:.1f}ms")
    if len(unit.pattern) > 500:
        add("cost-long-pattern", f"{len(unit.pattern)}자")
    for node in ast.walk(root):
        if isinstance(node, ast.Alt) and len(node.branches) >= 40:
            add("cost-many-alternatives", f"갈래 {len(node.branches)}개")
    if unit.flags & re.ASCII:
        pass
    elif any(not (cs & ~ASCII).is_empty() and cs.issubset(category("word", False))
             for cs in sets):
        add("cost-unicode-class", "`\\w`/`\\d` 가 유니코드 표를 본다")

    return out


def _compile_seconds(unit: PatternUnit) -> float | None:
    import time

    try:
        start = time.perf_counter()
        re.compile(unit.pattern, unit.flags)
        return time.perf_counter() - start
    except (re.error, ValueError):  # pragma: no cover
        return None


def _inside_optional(root: ast.Node, target: ast.Backref) -> bool:
    """target 이 참조하는 그룹이 `?`/`*` 안에 있는가 (근사: 그룹 번호가 조건부면 경고)."""
    for node in ast.walk(root):
        if isinstance(node, ast.Rep) and node.min == 0:
            for sub in ast.walk(node.body):
                if isinstance(sub, ast.Group) and sub.index and target.index == sub.index:
                    return True
    return False


def score(findings: list[Finding]) -> int:
    """고유 규칙 수로 감점한다 — 같은 규칙이 패턴 20개에 걸려도 '고칠 곳'은 하나다."""
    by_severity: dict[str, set[str]] = {"block": set(), "warn": set(), "info": set()}
    for finding in findings:
        by_severity.setdefault(finding.severity, set()).add(finding.rule)
    penalty = 0.0
    for severity, weight in SEVERITY_WEIGHT.items():
        count = len(by_severity.get(severity, ()))
        penalty += min(count * weight, SEVERITY_CAP[severity])
    return max(0, round(100 - penalty))


def verdict(findings: list[Finding], parsed_errors: int = 0, unreadable: int = 0,
            measured_block: bool = False) -> str:
    if parsed_errors:
        return "보류"
    if measured_block:
        return "보류"
    if any(f.severity == "block" for f in findings):
        return "보류"
    if unreadable:
        return "보류"
    if any(f.severity == "warn" for f in findings):
        return "주의"
    return "통과"
