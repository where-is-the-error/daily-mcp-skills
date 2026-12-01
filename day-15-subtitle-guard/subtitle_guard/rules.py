"""규칙 47종 — 파일 · 시간 · 읽기 · 줄 · 글자 · 장면.

모든 규칙은 `fine_when`(문제가 아닌 때)을 함께 적는다. 규칙은 '무엇이 문제인지'만 말하고,
글자를 고치는 일은 `fix.py` 가 따로 한다 — 재는 쪽과 고치는 쪽을 섞지 않는다.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Callable, Iterable, Iterator, Sequence

from . import text as textmod
from .models import Cue, Subtitle
from .profiles import Profile

BLOCK = "block"
WARN = "warn"
INFO = "info"
SEVERITY_LABEL = {BLOCK: "막음", WARN: "주의", INFO: "참고"}
SEVERITY_ORDER = {BLOCK: 0, WARN: 1, INFO: 2}


@dataclass(frozen=True)
class Finding:
    rule_id: str
    severity: str
    cue: int
    message: str
    detail: str = ""

    def as_row(self) -> str:
        where = f"#{self.cue}" if self.cue else "파일"
        return f"{SEVERITY_LABEL[self.severity]} · {where} · {self.message}"


@dataclass(frozen=True)
class RuleInfo:
    id: str
    title: str
    severity: str
    group: str
    checks: str
    fine_when: str
    profiles: tuple[str, ...] = ("film", "vertical", "shorts")


@dataclass
class Context:
    subtitle: Subtitle
    profile: Profile
    children: bool = False
    media_ms: int | None = None
    limit: float = field(init=False)

    def __post_init__(self) -> None:
        self.limit = self.profile.limit(self.children)

    def cues(self) -> Iterator[tuple[int, Cue]]:
        for index, cue in enumerate(self.subtitle.cues, start=1):
            yield index, cue


RULES: dict[str, RuleInfo] = {}
_CHECKS: dict[str, Callable[[Context], Iterable[Finding]]] = {}


def rule(rule_id: str, title: str, severity: str, group: str, checks: str, fine_when: str,
         profiles: Sequence[str] = ("film", "vertical", "shorts")):
    def register(fn: Callable[[Context], Iterable[Finding]]):
        RULES[rule_id] = RuleInfo(rule_id, title, severity, group, checks, fine_when, tuple(profiles))
        _CHECKS[rule_id] = fn
        return fn
    return register


def _find(rule_id: str, cue: int, message: str, detail: str = "") -> Finding:
    return Finding(rule_id, RULES[rule_id].severity, cue, message, detail)


# ------------------------------------------------------------------ 파일
@rule("encoding-legacy", "UTF-8 이 아닌 인코딩", WARN, "파일",
      "BOM 없는 UTF-8 이 아닌 파일(CP949·CP932 등)",
      "플랫폼이 그 인코딩을 그대로 받아 주는 것이 확인된 경우. 대부분은 깨져 보인다.")
def encoding_legacy(ctx: Context) -> Iterable[Finding]:
    if ctx.subtitle.encoding in ("utf-8", "utf-8-sig"):
        return
    yield _find("encoding-legacy", 0, f"{ctx.subtitle.encoding} 로 읽힘",
                ctx.subtitle.encoding_note or "UTF-8 로 다시 쓰는 편이 안전")


@rule("parse-guess", "읽으면서 짐작한 것", INFO, "파일",
      "파서가 문법을 벗어난 부분을 어떻게 처리했는지",
      "원본 도구가 같은 방식으로 읽는 경우. 값은 고치지 않는다.")
def parse_guess(ctx: Context) -> Iterable[Finding]:
    if not ctx.subtitle.warnings:
        return
    grouped: dict[str, list[str]] = {}
    for warning in ctx.subtitle.warnings:
        grouped.setdefault(warning.code, []).append(warning.detail)
    for code, details in grouped.items():
        yield _find("parse-guess", 0, f"{code} × {len(details)}", "; ".join(details[:2]))


@rule("cue-empty", "텍스트가 없는 큐", BLOCK, "파일",
      "글자가 비어 있는 큐", "자막을 지우는 표시로 빈 큐를 일부러 넣는 도구도 있다 — 그 경우만.")
def cue_empty(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        if cue.blank:
            yield _find("cue-empty", index, f"{cue.start}ms 에 빈 큐", "지우면 시간이 비어 버린다")


@rule("cue-repeat-text", "같은 말이 연달아", WARN, "파일",
      "앞 큐와 글자가 같은 큐", "말을 강조하려고 일부러 두 번 띄우는 연출")
def cue_repeat(ctx: Context) -> Iterable[Finding]:
    previous: Cue | None = None
    for index, cue in ctx.cues():
        if previous is not None and cue.text.strip() and cue.text.strip() == previous.text.strip():
            yield _find("cue-repeat-text", index, "앞 큐와 같은 글자", cue.text.strip()[:40])
        previous = cue


@rule("index-mismatch", "큐 번호가 1..N 이 아님", INFO, "파일",
      "비어 있거나·중복되었거나·순서가 뒤섞인 원본 번호", "번호를 쓰지 않는 도구가 만든 파일")
def index_mismatch(ctx: Context) -> Iterable[Finding]:
    numbers = [cue.source_index for cue in ctx.subtitle.cues]
    if all(number is None for number in numbers):
        return
    expected = list(range(1, len(numbers) + 1))
    if numbers != expected:
        yield _find("index-mismatch", 0, "번호가 1..N 과 다름", f"예: {numbers[:6]}")


@rule("tag-markup", "글자에 남은 태그", WARN, "파일",
      "`<i>` · `<c.…>` 같은 표시", "그 태그를 해석하는 플레이어로만 재생하는 경우. SRT 로 나가면 글자로 보인다.")
def tag_markup(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        tags = textmod.find_markup(cue.text)
        if tags:
            yield _find("tag-markup", index, f"태그 {len(tags)}개", ", ".join(sorted(set(tags))[:4]))


@rule("position-tag", "위치를 지정한 자막", INFO, "파일",
      "`{\\an8}` 처럼 화면 위치를 정한 태그", "SRT 로 내보내지 않고 원본 형식 그대로 쓰는 경우")
def position_tag(ctx: Context) -> Iterable[Finding]:
    pattern = re.compile(r"\\an\d|\\pos\(|\\move\(")
    for index, cue in ctx.cues():
        if pattern.search(cue.text):
            yield _find("position-tag", index, "위치 태그가 있음", "SRT 로 바꾸면 위치가 사라진다")


# ------------------------------------------------------------------ 시간
@rule("cue-zero", "길이가 0 이하인 큐", BLOCK, "시간",
      "끝이 시작보다 빠르거나 같은 큐", "없음 — 어떤 플레이어에서도 보이지 않는다")
def cue_zero(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        if cue.end <= cue.start:
            yield _find("cue-zero", index, f"{cue.duration}ms", "끝을 다시 잡아야 한다")


@rule("cue-very-short", "0.5초도 안 보이는 큐", WARN, "시간",
      "길이가 500ms 미만인 큐", "짧은 감탄사·효과음이라도 0.5초 아래면 읽히지 않는다")
def cue_very_short(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        if 0 < cue.duration < 500:
            yield _find("cue-very-short", index, f"{cue.duration}ms", cue.text[:30])


@rule("duration-under-min", "기준보다 짧은 큐", WARN, "시간",
      "프로필의 최소 길이보다 짧은 큐", "짧은 큐가 리듬인 연출(예: 한 단어 강조)이고 읽을 글자가 적은 경우")
def duration_under_min(ctx: Context) -> Iterable[Finding]:
    minimum = ctx.profile.min_ms
    for index, cue in ctx.cues():
        if 0 < cue.duration < minimum and not ctx.children:
            yield _find("duration-under-min", index, f"{cue.duration}ms < {minimum}ms", cue.text[:30])


@rule("duration-over-max", "기준보다 긴 큐", WARN, "시간",
      "프로필의 최대 길이보다 긴 큐", "자막이 화면을 오래 덮어도 되는 경우(예: 노래 가사)")
def duration_over_max(ctx: Context) -> Iterable[Finding]:
    maximum = ctx.profile.max_ms
    for index, cue in ctx.cues():
        if cue.duration > maximum:
            yield _find("duration-over-max", index, f"{cue.duration}ms > {maximum}ms", cue.text[:30])


@rule("overlap", "앞 큐와 겹침", BLOCK, "시간",
      "앞 큐가 끝나기 전에 시작하는 큐", "두 줄로 동시에 보이는 것을 의도한 이중 자막")
def overlap(ctx: Context) -> Iterable[Finding]:
    ordered = sorted(ctx.subtitle.cues, key=lambda cue: cue.start)
    for previous, cue in zip(ordered, ordered[1:]):
        if cue.start < previous.end:
            yield _find("overlap", _cue_number(ctx, cue), f"{previous.end - cue.start}ms 겹침",
                        f"앞 큐 끝 {previous.end} > 이 큐 시작 {cue.start}")


@rule("gap-under-min", "큐 사이 간격이 너무 좁음", WARN, "시간",
      "두 큐 사이 간격이 프로필 최소 간격보다 짧은 경우",
      "한 문장이 두 큐로 나뉜 경우(0ms 로 붙어 있고 앞 큐가 문장부호로 끝나지 않으면 이어진 말로 본다)")
def gap_under_min(ctx: Context) -> Iterable[Finding]:
    minimum = ctx.profile.min_gap_ms
    ordered = sorted(ctx.subtitle.cues, key=lambda cue: cue.start)
    for previous, cue in zip(ordered, ordered[1:]):
        gap = cue.start - previous.end
        if gap == 0 and not textmod.has_final_punctuation(previous.text):
            continue
        if 0 <= gap < minimum:
            yield _find("gap-under-min", _cue_number(ctx, cue), f"{gap}ms < {minimum}ms", "")


@rule("gap-long", "3초 넘게 비는 자리", INFO, "시간",
      "앞 큐가 끝나고 3초 넘게 자막이 없는 구간", "말이 없는 장면")
def gap_long(ctx: Context) -> Iterable[Finding]:
    ordered = sorted(ctx.subtitle.cues, key=lambda cue: cue.start)
    for previous, cue in zip(ordered, ordered[1:]):
        gap = cue.start - previous.end
        if gap >= 3000:
            yield _find("gap-long", _cue_number(ctx, cue), f"{gap / 1000:.1f}s 비었음", "")


@rule("out-of-order", "시간이 뒤로 가는 큐", BLOCK, "시간",
      "앞 큐보다 먼저 시작하는 큐", "없음 — 플레이어가 순서대로 읽지 않는다")
def out_of_order(ctx: Context) -> Iterable[Finding]:
    previous_start = -1
    for index, cue in ctx.cues():
        if cue.start < previous_start:
            yield _find("out-of-order", index, f"{cue.start}ms", "정렬이 필요하다")
        previous_start = max(previous_start, cue.start)


@rule("beyond-media", "영상보다 긴 자막", WARN, "시간",
      "영상 길이를 넘어가는 큐", "영상 길이를 잘못 알려 준 경우")
def beyond_media(ctx: Context) -> Iterable[Finding]:
    if not ctx.media_ms:
        return
    for index, cue in ctx.cues():
        if cue.end > ctx.media_ms + 500:
            yield _find("beyond-media", index, f"{cue.end}ms > 영상 {ctx.media_ms}ms", cue.text[:30])


@rule("tail-empty", "영상 끝이 비어 있음", INFO, "시간",
      "마지막 큐가 영상 끝보다 5초 이상 먼저 끝나는 경우", "엔딩 크레딧·아웃트로")
def tail_empty(ctx: Context) -> Iterable[Finding]:
    if not ctx.media_ms or not ctx.subtitle.cues:
        return
    tail = ctx.media_ms - ctx.subtitle.end_ms
    if tail >= 5000:
        yield _find("tail-empty", 0, f"마지막 {tail / 1000:.1f}s 에 자막 없음", "")


@rule("first-cue-late", "첫 자막이 늦게 뜸", INFO, "시간",
      "첫 큐가 10초 뒤에 시작", "인트로·로고 구간")
def first_cue_late(ctx: Context) -> Iterable[Finding]:
    if ctx.subtitle.cues:
        first = min(cue.start for cue in ctx.subtitle.cues)
        if first >= 10000:
            yield _find("first-cue-late", 0, f"{first / 1000:.1f}s 에서 시작", "")


# ------------------------------------------------------------------ 읽기
@rule("cps-severe", "읽기 속도를 크게 넘김", BLOCK, "읽기",
      "프로필 상한의 1.6배를 넘는 큐", "없음 — 글자를 줄이거나 시간을 늘려야 한다")
def cps_severe(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        if cue.duration <= 0 or cue.blank:
            continue
        limit = ctx.profile.limit_for(cue.text, ctx.children)
        value = textmod.cps(textmod.measure_units(cue.text), cue.duration)
        if value > limit * ctx.profile.severe_factor:
            yield _find("cps-severe", index, f"{value:.1f}단위/초 (상한 {limit:g}의 {value / limit:.1f}배)",
                        f"{textmod.measure_units(cue.text):.1f}단위 / {cue.duration}ms")


@rule("cps-over", "읽기 속도 초과", WARN, "읽기",
      "프로필 상한을 넘지만 1.6배 안쪽인 큐", "넘는 큐가 파일 전체의 5% 미만이고 짧은 감탄사일 때")
def cps_over(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        if cue.duration <= 0 or cue.blank:
            continue
        limit = ctx.profile.limit_for(cue.text, ctx.children)
        value = textmod.cps(textmod.measure_units(cue.text), cue.duration)
        if limit < value <= limit * ctx.profile.severe_factor:
            yield _find("cps-over", index, f"{value:.1f}단위/초 (상한 {limit:g})",
                        f"{textmod.measure_units(cue.text):.1f}단위 / {cue.duration}ms")


@rule("reading-deficit", "전체 시간이 모자람", WARN, "읽기",
      "모든 글자를 상한 속도로 읽는 데 필요한 시간 vs 실제로 자막이 떠 있는 시간의 합",
      "자막을 겹쳐 보여 주는 경우(두 큐가 동시에 떠 있으면 시간이 겹친다)")
def reading_deficit(ctx: Context) -> Iterable[Finding]:
    total_units = sum(textmod.measure_units(cue.text) for cue in ctx.subtitle.cues)
    total_time = sum(max(0, cue.duration) for cue in ctx.subtitle.cues)
    if total_units <= 0 or total_time <= 0:
        return
    required = textmod.needed_ms(total_units, ctx.limit)
    if required > total_time * 1.05:
        yield _find("reading-deficit", 0,
                    f"필요 {required / 1000:.1f}s · 실제 {total_time / 1000:.1f}s",
                    f"{required - total_time:.0f}ms 부족 — 글자를 줄이거나 큐를 늘려야 한다")


@rule("cue-long-text", "한 큐에 너무 많은 글자", WARN, "읽기",
      "프로필의 줄 수 × 줄 길이보다 많은 글자를 담은 큐", "한 문장을 끝까지 보여 줘야 하는 경우")
def cue_long_text(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        capacity = ctx.profile.line_for(cue.text) * ctx.profile.max_lines
        count = textmod.measure_units(cue.text)
        if count > capacity:
            yield _find("cue-long-text", index, f"{count:.1f}단위 > {capacity:g}단위", cue.text[:40])


@rule("cue-short-text", "짧은 글자가 오래 떠 있음", INFO, "읽기",
      "4단위 이하의 글자가 3초 넘게 보이는 큐", "말이 느린 구간이나 강조")
def cue_short_text(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        count = textmod.units(cue.text)
        if 0 < count <= 4 and cue.duration >= 3000:
            yield _find("cue-short-text", index, f"{count:.1f}단위 / {cue.duration}ms", cue.text[:30])


@rule("wpm-over", "영문 자막이 너무 빠름", INFO, "읽기",
      "한글이 없고 분당 단어가 180을 넘는 큐 (BBC 권장 160~180wpm)", "고유명사·숫자가 많은 큐")
def wpm_over(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        if cue.duration <= 0 or textmod.syllables(cue.text):
            continue
        word_list = textmod.words(cue.text)
        if not word_list:
            continue
        value = textmod.wpm(len(word_list), cue.duration)
        if value > 180:
            yield _find("wpm-over", index, f"{value:.0f}wpm", cue.text[:40])


# ------------------------------------------------------------------ 줄
@rule("line-count-over", "줄 수 초과", WARN, "줄",
      "프로필의 최대 줄 수보다 많은 큐", "세로 영상에서 BBC 가 허용하는 3줄까지 쓰는 경우(vertical 프로필)")
def line_count_over(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        if len(cue.lines) > ctx.profile.max_lines:
            yield _find("line-count-over", index, f"{len(cue.lines)}줄 > {ctx.profile.max_lines}줄", cue.text[:40])


@rule("line-over", "한 줄이 너무 김", WARN, "줄",
      "한 줄의 단위가 프로필의 줄 길이를 넘는 줄", "한 낱말이 줄 길이보다 길 때(자를 수 없다)")
def line_over(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        for line in cue.lines:
            limit = ctx.profile.line_for(line)
            count = textmod.measure_units(line)
            if count > limit:
                yield _find("line-over", index, f"{count:.1f}단위 > {limit:g}단위", line[:44])


@rule("line-unbalanced", "두 줄 길이가 크게 다름", INFO, "줄",
      "한 줄이 다른 줄의 40% 도 안 되는 경우", "짧은 대답이 붙은 줄, 화자 표시가 붙은 줄")
def line_unbalanced(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        sizes = [textmod.units(line) for line in cue.lines if line.strip()]
        if len(sizes) < 2:
            continue
        small, large = min(sizes), max(sizes)
        if large >= 6 and small > 0 and small < large * 0.4:
            yield _find("line-unbalanced", index, f"{small:.1f} vs {large:.1f}단위", cue.text[:40])


@rule("line-single-char", "한두 글자만 남은 줄", WARN, "줄",
      "줄 하나가 한글 1~2자", "의도한 강조(예: '네')")
def line_single_char(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        if len([line for line in cue.lines if line.strip()]) < 2:
            continue
        for line in cue.lines:
            if textmod.josa_or_ending_fragment(line):
                yield _find("line-single-char", index, f"'{line.strip()}'", "어절 중간에서 끊겼을 수 있다")


@rule("line-starts-punct", "줄이 문장부호로 시작", WARN, "줄",
      "줄 첫 글자가 `,` `.` `?` `!` `)` 등", "따옴표가 앞 줄에서 열린 경우")
def line_starts_punct(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        for line in cue.lines[1:]:
            stripped = line.lstrip()
            if stripped and stripped[0] in ",.?!:;)]}」』":
                yield _find("line-starts-punct", index, f"'{stripped[:20]}'", "앞 줄 끝으로 옮겨야 한다")


@rule("line-break-number", "숫자와 단위가 갈라짐", INFO, "줄",
      "줄 끝이 숫자이고 다음 줄이 단위 글자로 시작", "줄바꿈이 불가피한 좁은 화면")
def line_break_number(ctx: Context) -> Iterable[Finding]:
    unit_start = re.compile(r"^(kg|km|cm|mm|ml|GB|MB|TB|원|명|개|시간|분|초|%|℃)")
    for index, cue in ctx.cues():
        for first, second in zip(cue.lines, cue.lines[1:]):
            if re.search(r"\d$", first.strip()) and unit_start.match(second.strip()):
                yield _find("line-break-number", index, f"'{first.strip()[-6:]}' / '{second.strip()[:6]}'", "")


@rule("line-trailing-space", "줄 끝 공백", INFO, "줄",
      "줄 끝이나 줄 앞에 공백", "없음 — 플레이어마다 다르게 보인다")
def line_spaces(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        for line in cue.lines:
            if line != line.strip() and line.strip():
                yield _find("line-trailing-space", index, "앞뒤 공백", repr(line[:30]))


@rule("line-blank-inner", "큐 안의 빈 줄", WARN, "줄",
      "큐 안에 빈 줄이 섞여 있는 경우", "없음 — SRT 에서는 큐가 끊긴다")
def line_blank_inner(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        if any(not line.strip() for line in cue.lines) and not cue.blank:
            yield _find("line-blank-inner", index, "빈 줄이 큐 안에 있음", "")


# ------------------------------------------------------------------ 글자
@rule("double-space", "두 칸 공백", INFO, "글자",
      "글자 사이에 공백이 두 칸 이상", "정렬을 맞추려고 공백을 쓴 자막")
def double_space(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        if "  " in cue.text:
            yield _find("double-space", index, "공백 2칸 이상", cue.text[:40])


@rule("no-final-punct", "문장 끝 문장부호 없음", INFO, "글자",
      "문장이 끝났는데 `.` `?` `!` 가 없는 큐", "세로 영상·숏폼처럼 문장부호를 일부러 빼는 경우(shorts·vertical 프로필)",
      profiles=("film",))
def no_final_punct(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        body = cue.text.strip()
        if body and textmod.syllables(body) >= 6 and not textmod.has_final_punctuation(body):
            yield _find("no-final-punct", index, body[-16:], "")


@rule("ellipsis-ascii", "말줄임표를 점 3개로", INFO, "글자",
      "`...` 또는 `..` 를 쓴 경우", "원본 도구가 `...` 를 그대로 쓰는 경우")
def ellipsis_ascii(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        if re.search(r"\.{2,}(?!\.{3,})", cue.text) or "..." in cue.text:
            yield _find("ellipsis-ascii", index, "`...` → `…`", "")


@rule("punctuation-run", "문장부호가 겹침", WARN, "글자",
      "`!!` `??` `….` 처럼 문장부호가 연달아 붙은 경우", "연출로 일부러 두 번 쓴 경우")
def punctuation_run(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        if re.search(r"[!?]{2,}|…\.|\.…|,{2,}", cue.text):
            yield _find("punctuation-run", index, cue.text[:40], "")


@rule("speaker-label", "화자 표시 방식이 섞임", INFO, "글자",
      "`[이름]` 과 `이름:` 를 한 파일에서 같이 쓰는 경우", "화자마다 다른 표기를 쓰는 것이 의도인 경우")
def speaker_label(ctx: Context) -> Iterable[Finding]:
    brackets = colon = 0
    first: Cue | None = None
    for index, cue in ctx.cues():
        head = cue.text.strip()
        if head.startswith("[") and "]" in head[:12]:
            brackets += 1
        elif re.match(r"^[가-힣A-Za-z]{1,8}\s*:", head):
            colon += 1
        if brackets and colon and first is None:
            first = cue
    if brackets and colon and first is not None:
        yield _find("speaker-label", _cue_number(ctx, first),
                    f"[이름] {brackets}개 · 이름: {colon}개", "")


@rule("paren-sound", "효과음·괄호 표기", INFO, "글자",
      "`(웃음)` 처럼 소리를 괄호로 적은 경우", "청각장애인용 자막(SDH)이면 표준 표기")
def paren_sound(ctx: Context) -> Iterable[Finding]:
    pattern = re.compile(r"\([가-힣]{1,6}\)")
    for index, cue in ctx.cues():
        if pattern.search(cue.text):
            yield _find("paren-sound", index, cue.text[:40], "")


@rule("allcaps-latin", "영어 대문자만", INFO, "글자",
      "영단어가 전부 대문자(4자 이상)", "고유명사·약어")
def allcaps_latin(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        if re.search(r"\b[A-Z]{4,}\b", cue.text):
            yield _find("allcaps-latin", index, cue.text[:40], "")


@rule("mixed-script", "한글 자막에 한자·일본어", INFO, "글자",
      "한글 자막에 한자나 가나가 섞인 경우", "고유명사·인용")
def mixed_script(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        if textmod.syllables(cue.text) and re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", cue.text):
            yield _find("mixed-script", index, cue.text[:40], "")


@rule("emoji", "이모지", INFO, "글자",
      "자막에 이모지가 들어간 경우", "숏폼에서 일부러 쓰는 경우")
def emoji(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        if any(ord(ch) >= 0x1F300 or 0x2600 <= ord(ch) <= 0x27BF for ch in cue.text):
            yield _find("emoji", index, cue.text[:40], "")


@rule("unit-spacing", "숫자와 단위 붙임이 섞임", WARN, "글자",
      "`3kg` 과 `3 kg` 를 한 파일에서 같이 쓰는 경우", "단위가 문장 안에서 다르게 읽히는 경우")
def unit_spacing(ctx: Context) -> Iterable[Finding]:
    joined = re.compile(r"\d(?:kg|km|cm|mm|ml|GB|MB|TB|W|V|Hz|%)")
    spaced = re.compile(r"\d\s(?:kg|km|cm|mm|ml|GB|MB|TB|W|V|Hz|%)")
    first: Cue | None = None
    has_joined = has_spaced = False
    for cue in ctx.subtitle.cues:
        if joined.search(cue.text):
            has_joined = True
        if spaced.search(cue.text):
            has_spaced = True
        if has_joined and has_spaced and first is None:
            first = cue
    if has_joined and has_spaced and first is not None:
        yield _find("unit-spacing", _cue_number(ctx, first), "`3kg` ↔ `3 kg`", "")


@rule("space-before-punct", "문장부호 앞 공백", INFO, "글자",
      "`,` `.` `?` 앞에 공백", "영문 조판 습관이 섞인 경우")
def space_before_punct(ctx: Context) -> Iterable[Finding]:
    for index, cue in ctx.cues():
        if re.search(r"\s[,.;:?!]", cue.text):
            yield _find("space-before-punct", index, cue.text[:40], "")


# ------------------------------------------------------------------ 장면
@rule("scene-cross", "장면이 바뀌는데 자막이 남음", WARN, "장면",
      "장면 경계를 가로지르는 큐", "장면이 바뀌어도 같은 말이 이어지는 경우")
def scene_cross(ctx: Context) -> Iterable[Finding]:
    if not ctx.subtitle.scenes:
        return
    for index, cue in ctx.cues():
        for scene in ctx.subtitle.scenes:
            if cue.start < scene.start < cue.end:
                yield _find("scene-cross", index, f"{scene.start}ms 장면 경계를 가로지름",
                            (scene.name or scene.text)[:30])


@rule("scene-text-duplicate", "화면 문구와 자막이 같은 말", INFO, "장면",
      "큐 글자가 같은 장면의 화면 문구와 사실상 같은 경우", "화면 문구를 소리로도 읽어 주는 경우")
def scene_text_duplicate(ctx: Context) -> Iterable[Finding]:
    if not ctx.subtitle.scenes:
        return
    for index, cue in ctx.cues():
        body = re.sub(r"[\s.,!?…]", "", cue.text)
        if not body:
            continue
        for scene in ctx.subtitle.scenes:
            other = re.sub(r"[\s.,!?…]", "", scene.text)
            if other and (body == other or (len(other) >= 6 and other in body)):
                if cue.start < scene.end and cue.end > scene.start:
                    yield _find("scene-text-duplicate", index, cue.text[:30], scene.text[:30])
                    break


def _cue_number(ctx: Context, target: Cue) -> int:
    for index, cue in ctx.cues():
        if cue is target:
            return index
    return 0


def all_findings(ctx: Context) -> list[Finding]:
    findings: list[Finding] = []
    for rule_id, check in _CHECKS.items():
        info = RULES[rule_id]
        if ctx.profile.key not in info.profiles:
            continue
        findings.extend(check(ctx))
    findings.sort(key=lambda item: (item.cue, SEVERITY_ORDER[item.severity], item.rule_id))
    return findings


def catalog() -> list[RuleInfo]:
    order = {"파일": 0, "시간": 1, "읽기": 2, "줄": 3, "글자": 4, "장면": 5}
    return sorted(RULES.values(), key=lambda info: (order[info.group], info.id))
