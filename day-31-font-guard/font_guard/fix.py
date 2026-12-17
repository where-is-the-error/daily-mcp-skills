"""고치기 — CSS 로 고칠 수 있는 것과, 파일을 바꿔야 하는 것을 나눈다.

CSS 만 고쳐서 되는 일(무게 선언·순서·unicode-range·font-display·폴백)은 여기서 **실제로
고친 CSS 파일**을 쓴다. 폰트 파일에 글자가 없거나 라이선스가 막는 일은 CSS 로 못 고치므로,
`plan` 이 그 사실을 '파일을 바꿔야 함'으로 표시한다 — 고칠 수 없는 것을 고친 척하지 않는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import css as css_mod
from . import rules as rules_mod
from .audit import Audit
from .css import FaceRule, Src
from .site import Site

FIXABLE_BY_CSS = {
    "css-src-missing",
    "css-no-display", "css-display-block", "css-src-order", "css-src-no-format",
    "css-local-first", "css-range-narrow", "css-range-invalid", "css-no-fallback",
    "css-format-hint-wrong", "css-weight-range-invalid",
    "wt-css-vs-face", "wt-variable-no-range", "wt-duplicate-face", "wt-too-many-faces",
    "wt-synthetic-oblique", "fmt-legacy-format", "fmt-no-woff2", "fmt-woff1-only",
}
FIXABLE_BY_FONT = {
    "cov-missing-text", "cov-missing-digit", "cov-missing-hangul", "cov-missing-space",
    "cov-missing-punct", "cov-missing-currency", "cov-missing-arrow", "cov-missing-emoji",
    "cov-notdef-mapped", "cov-latin-basic-missing", "cov-latin-basic-missing",
    "gly-empty-glyph", "gly-zero-advance", "gly-digits-nontabular", "gly-unmapped-majority",
    "gly-fixedpitch-lie", "met-upm-unusual", "met-win-clip", "met-typo-zero",
    "met-italic-angle-mismatch", "met-bbox-zero", "met-vmetrics-missing", "lic-no-embedding", "lic-preview-print",
    "lic-bitmap-only", "wt-no-bold", "wt-no-italic", "wt-variable-out-of-range",
    "fmt-unreadable", "fmt-missing-table", "fmt-damaged", "fmt-collection",
    "fmt-unknown-flavor", "fmt-oversize",
}
FIXABLE_BY_HTML = {"css-no-preload"}
FIXABLE_BY_CONTENT = {
    "cov-jamo-required", "cov-private-use", "cov-vs16-required", "cov-hangul-partial",
    "cov-system-fallback",
}


@dataclass
class Step:
    rule: str
    action: str
    how: str
    subjects: list[str] = field(default_factory=list)

    def line(self) -> str:
        return f"[{self.rule}] {HOW_LABEL[self.how]} — {self.action}"


HOW_LABEL = {"css": "CSS", "font": "폰트 파일", "content": "콘텐츠", "html": "HTML",
             "license": "라이선스"}


def classify(rule: str) -> str:
    if rule in FIXABLE_BY_CSS:
        return "css"
    if rule in FIXABLE_BY_HTML:
        return "html"
    if rule in FIXABLE_BY_FONT:
        return "font"
    if rule in FIXABLE_BY_CONTENT:
        return "content"
    return "license"


def plan(audit: Audit) -> list[Step]:
    grouped: dict[str, Step] = {}
    for finding in audit.findings:
        spec = finding.spec
        step = grouped.get(finding.rule)
        if step is None:
            step = Step(finding.rule, spec.fix, classify(finding.rule))
            grouped[finding.rule] = step
        if finding.subject not in step.subjects:
            step.subjects.append(finding.subject)
    order = {"css": 0, "html": 1, "font": 2, "content": 3, "license": 4}
    return sorted(grouped.values(), key=lambda step: (order[step.how], step.rule))


# ------------------------------------------------------------------ CSS 쓰기
def _format_name(source: Src, fallback: str = "") -> str:
    """확장자를 먼저 믿는다 — format() 힌트가 틀렸을 때 파일 쪽이 사실이다."""
    name = source.extension_format or source.format_guess or fallback
    mapping = {"ttf": "truetype", "otf": "opentype", ".ttf": "truetype", ".otf": "opentype"}
    name = mapping.get(name, name)
    return name if name in ("woff2", "woff", "truetype", "opentype") else ""


def _ordered_sources(rule: FaceRule) -> list[Src]:
    usable = [source for source in rule.sources
              if source.kind == "url" and _format_name(source) in ("woff2", "woff", "truetype", "opentype")]
    priority = {"woff2": 0, "woff": 1, "truetype": 2, "opentype": 2}
    return sorted(usable, key=lambda source: priority.get(_format_name(source), 9))


def _weight_value(rule: FaceRule) -> str:
    from .face import WEIGHT_NAMES

    binding_face = None
    if rule.weight and rule.weight[0] == rule.weight[1]:
        return str(rule.weight[0])
    return f"{rule.weight[0]} {rule.weight[1]}" if rule.weight else "400"


def _face_weight(rule: FaceRule, face) -> str:
    if face is None:
        return _weight_value(rule)
    axis = face.wght_range
    if axis:
        return f"{int(round(axis[0]))} {int(round(axis[1]))}"
    return str(face.weight_class or (rule.weight[0] if rule.weight else 400))


def _face_style(rule: FaceRule, face) -> str:
    if face is not None:
        if face.is_italic:
            return "italic"
        return "normal"
    return rule.style if rule.style in ("normal", "italic", "oblique") else "normal"


def _unicode_range(rule: FaceRule, binding_face, site: Site) -> str:
    if not rule.unicode_ranges:
        return ""
    ranges = list(rule.unicode_ranges)
    if binding_face:
        for code in sorted(site.profile.codepoints):
            if binding_face.covers(code) and not any(start <= code <= end for start, end in ranges):
                ranges.append((code, code))
    merged: list[tuple[int, int]] = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return ", ".join(f"U+{start:X}" if start == end else f"U+{start:X}-{end:X}"
                     for start, end in merged)


FALLBACK = "system-ui, -apple-system, 'Apple SD Gothic Neo', 'Malgun Gothic', sans-serif"


def _strip_fontface(text: str) -> str:
    out, cursor = [], 0
    for start, end in css_mod.fontface_spans(text):
        out.append(text[cursor:start])
        cursor = end
    out.append(text[cursor:])
    return "".join(out)


def _add_fallbacks(text: str, site: Site, changes: list[str]) -> str:
    for stack in site.stacks:
        if len(stack) != 1:
            continue
        family = stack[0]
        pattern = re.compile(r"font-family\s*:\s*[\"']?" + re.escape(family) + r"[\"']?\s*;",
                             re.IGNORECASE)
        text, count = pattern.subn(f"font-family: '{family}', {FALLBACK};", text)
        if count:
            changes.append(f"font-family '{family}' → '{family}', {FALLBACK.split(',')[0]} …")
    return text


def build_css(site: Site, display: str = "swap") -> tuple[str, list[str]]:
    changes: list[str] = []
    blocks: list[str] = []
    bindings = {binding.rule.index: binding for binding in site.bindings}
    seen: set[tuple] = set()
    for rule in site.css.faces:
        binding = bindings.get(rule.index)
        face = binding.face if binding else None
        key = (rule.family.strip().lower(), rule.weight, rule.style, tuple(rule.unicode_ranges))
        if key in seen:
            changes.append(f"{rule.label()}: 같은 무게·기울기·범위의 중복 선언을 뺐습니다")
            continue
        sources = _ordered_sources(rule)
        if not sources:
            changes.append(f"{rule.label()}: 쓸 수 있는 src 가 없어 블록을 뺐습니다")
            continue
        seen.add(key)
        src_parts = []
        for source in sources:
            fmt = _format_name(source)
            src_parts.append(f"url('{source.value}')" + (f" format('{fmt}')" if fmt else ""))
            if source.format and fmt and source.format.lower() != fmt:
                changes.append(f"{rule.label()}: format('{source.format}') → format('{fmt}')")
        dropped = [source for source in rule.sources
                   if source.kind == "url" and source not in sources]
        if dropped:
            changes.append(f"{rule.label()}: 쓸 수 없는 src {len(dropped)}개를 뺐습니다")
        if any(source.kind == "local" for source in rule.sources):
            changes.append(f"{rule.label()}: local() 을 뺐습니다")
        weight = _face_weight(rule, face)
        if rule.weight_raw and weight != rule.weight_raw:
            changes.append(f"{rule.label()}: font-weight {rule.weight_raw} → {weight}")
        style = _face_style(rule, face)
        if style != rule.style:
            changes.append(f"{rule.label()}: font-style {rule.style} → {style}")
        if display != (rule.display or ""):
            changes.append(f"{rule.label()}: font-display {rule.display or '없음'} → {display}")
        range_text = _unicode_range(rule, face, site)
        if rule.unicode_raw and range_text and range_text.replace(" ", "") != rule.unicode_raw.replace(" ", ""):
            changes.append(f"{rule.label()}: unicode-range 를 실제 덮는 범위로 넓혔습니다")
        if rule.unicode_invalid:
            changes.append(f"{rule.label()}: 잘못된 unicode-range {len(rule.unicode_invalid)}개를 뺐습니다")
        lines = ["@font-face {",
                 f"  font-family: '{rule.family}';",
                 f"  font-style: {style};",
                 f"  font-weight: {weight};",
                 f"  font-display: {display};",
                 f"  src: {', '.join(src_parts)};"]
        if range_text:
            lines.append(f"  unicode-range: {range_text};")
        lines.append("}")
        blocks.append("\n".join(lines))
    rest = _add_fallbacks(_strip_fontface(site.css.text), site, changes)
    parts = ["/* font-guard 가 다시 쓴 CSS — 원본을 덮어쓰지 않고 새 파일로 저장했습니다. */",
             "/* 남은 문제 중 글자·라이선스 문제는 CSS 로 고칠 수 없습니다(fix_plan 참고). */",
             "",
             "\n\n".join(blocks)]
    if rest.strip():
        parts += ["", "/* 원본의 나머지 규칙 */", rest.strip()]
    if not site.preloaded:
        parts += ["", "/* 첫 화면 폰트는 HTML <head> 에서 미리 받으세요:",
                  "   <link rel=\"preload\" href=\"fonts/hanul-sans-400.woff2\" as=\"font\" "
                  "type=\"font/woff2\" crossorigin> */"]
    return "\n".join(parts) + "\n", changes


def required_chars(site: Site) -> str:
    codes = sorted(site.profile.codepoints)
    chars = "".join(chr(code) for code in codes)
    return (f"# {site.primary_family() or 'unknown'} — 쓰는 글자 {len(codes)}자\n"
            f"{chars}\n")


def write_css(site: Site, out_path: str | Path, display: str = "swap") -> tuple[Path, list[str]]:
    text, changes = build_css(site, display=display)
    target = Path(out_path)
    if target.exists() and target.resolve() == Path(site.css.path).resolve():
        raise ValueError("원본 CSS 를 덮어쓸 수 없습니다 — 다른 경로를 주세요")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target, changes


def write_required_chars(site: Site, out_path: str | Path) -> Path:
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(required_chars(site), encoding="utf-8")
    return target


def plan_text(audit: Audit) -> str:
    steps = plan(audit)
    if not steps:
        return "고칠 것이 없습니다."
    lines = [f"고칠 것 {len(steps)}종 (CSS {sum(1 for s in steps if s.how == 'css')} · "
             f"파일 {sum(1 for s in steps if s.how == 'font')} · "
             f"콘텐츠 {sum(1 for s in steps if s.how == 'content')} · "
             f"라이선스 {sum(1 for s in steps if s.how == 'license')})"]
    for index, step in enumerate(steps, start=1):
        lines.append(f"{index}. {step.line()}")
        if step.subjects:
            lines.append("    대상: " + ", ".join(step.subjects[:4]))
    return "\n".join(lines)
