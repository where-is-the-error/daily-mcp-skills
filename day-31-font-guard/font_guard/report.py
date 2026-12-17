"""화면에 쓰는 문장 — 같은 사실을 짧게, 그러나 근거는 지우지 않고.

형식은 지난 편들과 같다: 점수·판정 먼저, 그다음 영역별로 ■(막음) ▲(주의) ·(참고) 목록,
각 항목에 **증거**(숫자·글자·파일 이름)를 붙인다. 마지막 줄에는 이 도구가 **판정하지 않는
것**을 적는다 — 읽는 사람이 빈칸을 '통과'로 오해하지 않도록.
"""

from __future__ import annotations

from . import rules as rules_mod
from . import text as text_mod
from .audit import Audit, severity_words
from .rules import AREA_LABEL, SEVERITY_LABEL
from .site import Site

MARK = {"block": "■", "warn": "▲", "note": "·"}

LIMITS = (
    "판정하지 않음: 화면에 그려진 모양(디자인 품질), 브라우저별 합성 볼드의 정도, "
    "서브셋 도구가 만든 글리프 순서, CFF 윤곽의 빈 글리프, 라이선스 원문의 법적 해석."
)


def _headline(audit: Audit) -> str:
    summary = audit.summary()
    return (f"점수 {audit.score}/100 · 판정 {audit.verdict_label} "
            f"({severity_words(audit.counts)})")


def _face_line(site: Site) -> str:
    family = site.primary_family() or "(패밀리 없음)"
    coverage = site.coverage(site.primary_family())
    loaded = sum(1 for binding in site.bindings if binding.loaded)
    return (f"{family} · 파일 {len(site.bindings)}개(읽음 {loaded}) · "
            f"쓰는 글자 {coverage.total}자 · 덮음 {coverage.ratio * 100:.1f}%"
            + (f" · 빠짐 {len(coverage.missing)}자" if coverage.missing else ""))


def audit_report(audit: Audit, per_area: int = 6) -> str:
    site = audit.site
    lines = [_headline(audit), _face_line(site), ""]
    if audit.findings:
        for area, items in audit.of_area().items():
            lines.append(f"{AREA_LABEL[area]} — {len(items)}건")
            for finding in items[:per_area]:
                spec = finding.spec
                mark = MARK[finding.severity]
                lines.append(f"{mark} [{finding.rule}] {finding.subject}: {spec.title}")
                lines.append(f"    증거 {finding.evidence}")
            rest = len(items) - per_area
            if rest > 0:
                lines.append(f"  …외 {rest}건")
            lines.append("")
    else:
        lines.append("막음·주의·참고 0건 — 이 사이트는 폰트가 준비됐습니다.")
        lines.append("")
    lines.append(LIMITS)
    return "\n".join(lines).rstrip()


def font_report(face, text: str = "") -> str:
    """파일 하나만 볼 때 — 사이트 없이도 말할 수 있는 것."""
    lines = [
        f"{face.full_name or face.path}",
        f"{face.format} · {face.flavor} · {face.size_bytes / 1024:.1f}KB · "
        f"UPM {face.upm or '?'} · 글리프 {face.maxp.num_glyphs if face.maxp else '?'}",
        f"패밀리 '{face.family or '?'}' · 스타일 '{face.subfamily or '?'}' · "
        f"무게 {face.weight_class or '?'} · {'가변' if face.is_variable else '정적'}",
        f"cmap {face.cmap.label if face.cmap else '없음'} · 매핑 {len(face.cmap.mapping) if face.cmap else 0}자",
    ]
    if face.os2:
        lines.append(f"fsType 0x{face.os2.fs_type:04X}"
                     + (f" — {', '.join(face.os2.fs_type_bits)}" if face.os2.fs_type_bits else " — 제한 없음"))
    if face.cmap and text:
        profile = text_mod.profile_text(text_mod.load_text(text))
        missing = [code for code in sorted(profile.codepoints) if not face.covers(code)]
        ratio = 1 - len(missing) / max(1, profile.unique)
        lines.append(f"이 글 {profile.unique}자 중 덮음 {ratio * 100:.1f}%"
                     + (f" · 빠짐 {text_mod.sample(missing)}" if missing else " · 빠짐 없음"))
    if face.problems:
        lines.append("읽기 문제: " + "; ".join(face.problems))
    lines.append(LIMITS)
    return "\n".join(lines)


def coverage_report(site: Site, limit: int = 10) -> str:
    family = site.primary_family()
    if not family:
        return "패밀리가 없습니다 — CSS 를 먼저 읽으세요."
    coverage = site.coverage(family)
    lines = [f"{family} — 쓰는 글자 {coverage.total}자 · 덮음 {coverage.ratio * 100:.1f}%"]
    if not coverage.missing:
        lines.append("빠진 글자 없음")
    else:
        groups = sorted(coverage.groups.items(), key=lambda item: -len(item[1]))
        for kind, codes in groups:
            lines.append(f"{kind}: {len(codes)}자 · {text_mod.sample(codes, limit)}")
            for code in codes[:3]:
                lines.append(f"    {text_mod.describe_code(code)}")
    chain = site.chain_resolution()
    owners = {}
    for code, owner in chain.items():
        owners.setdefault(owner, 0)
        owners[owner] += 1
    if owners:
        lines.append("그리는 폰트: " + " · ".join(f"{name} {count}자"
                                                for name, count in sorted(owners.items(),
                                                                          key=lambda i: -i[1])))
    return "\n".join(lines)


def license_report(site: Site) -> str:
    lines = []
    for binding in site.bindings:
        face = binding.face
        if not face:
            lines.append(f"{binding.rule.label()}: 열지 못함 — {binding.error}")
            continue
        os2 = face.os2
        bits = f"0x{os2.fs_type:04X}" if os2 else "없음"
        lines.append(f"{binding.rule.label()} — fsType {bits}"
                     + (f" ({', '.join(os2.fs_type_bits)})" if os2 and os2.fs_type_bits else ""))
        if face.names:
            for name_id, label in ((0, "저작권"), (13, "라이선스"), (14, "라이선스 URL"),
                                   (8, "제조사"), (9, "디자이너")):
                detail = face.names.detail(name_id)
                if detail:
                    lines.append(f"    {label}: {detail['text'][:120]} [{detail['language']}]")
                else:
                    lines.append(f"    {label}: 없음")
    if not lines:
        lines.append("읽은 폰트가 없습니다.")
    lines.append("법적 해석은 하지 않습니다 — 라이선스 원문을 확인하세요.")
    return "\n".join(lines)


def metrics_report(site: Site) -> str:
    lines = []
    for binding in site.bindings:
        face = binding.face
        if not face:
            continue
        lines.append(f"{binding.rule.label()} — {face.full_name or ''}")
        if face.head:
            lines.append(f"    UPM {face.head.units_per_em} · bbox {face.head.bbox} · "
                         f"indexToLocFormat {face.head.index_to_loc_format}")
        if face.hhea:
            lines.append(f"    hhea asc {face.hhea.ascender} / desc {face.hhea.descender} / "
                         f"gap {face.hhea.line_gap}")
        if face.os2:
            os2 = face.os2
            lines.append(f"    typo {os2.typo_ascender}/{os2.typo_descender}/{os2.typo_line_gap} · "
                         f"win {os2.win_ascent}/{os2.win_descent} · "
                         f"cap {os2.cap_height} x {os2.x_height}")
        if face.post:
            lines.append(f"    italicAngle {face.post.italic_angle:g} · "
                         f"isFixedPitch {int(face.post.is_fixed_pitch)}")
    return "\n".join(lines) or "읽은 폰트가 없습니다."


def weight_report(site: Site) -> str:
    lines = []
    for binding in site.bindings:
        rule, face = binding.rule, binding.face
        if not face:
            continue
        axis = face.wght_range
        lines.append(f"{rule.label()} — CSS {rule.raw_weight if hasattr(rule, 'raw_weight') else rule.weight_raw or '?'}"
                     f" / 파일 {face.weight_class or '?'}"
                     + (f" / 축 {axis[0]:g}~{axis[1]:g}" if axis else "")
                     + (f" / {face.subfamily or ''}"))
        lines.append(f"    기울기: CSS {rule.style} · 파일 {'italic' if face.is_italic else 'normal'}"
                     f" (italicAngle {face.post.italic_angle:g})" if face.post else "")
    if site.hints.bold or site.hints.italic:
        lines.append(f"페이지 신호: 굵은 태그 {site.hints.bold}곳 · 기울임 태그 {site.hints.italic}곳")
    return "\n".join(line for line in lines if line) or "읽은 폰트가 없습니다."


def glyph_report(site: Site) -> str:
    lines = []
    for binding in site.bindings:
        face = binding.face
        if not face:
            continue
        space = face.space
        state = ("검사 가능" if space and space.available
                 else f"검사 못 함 ({space.reason if space else '정보 없음'})")
        lines.append(f"{binding.rule.label()} — {state}")
        if space and space.available:
            lines.append(f"    글리프 {space.num_glyphs}개 중 빈 글리프 {len(space.empty)}개")
        if face.cmap and face.advances:
            from .glyphs import advance_notes
            notes = advance_notes(face.advances, face.cmap.mapping)
            lines.append(f"    폭 0 글자 {len(notes['zero_width_chars'])}개 · "
                         f"숫자 폭 {notes['digit_widths'][:6]}"
                         f"{' (고정폭)' if notes['digits_tabular'] else ''}")
    return "\n".join(lines) or "읽은 폰트가 없습니다."


def site_report(site: Site) -> str:
    lines = [f"CSS {site.css.path}", f"기준 폴더 {site.base_dir}",
             f"쓰는 글자 {site.profile.unique}자(공백·제어 제외) · 전체 {site.profile.total_chars}자",
             "무리: " + " · ".join(f"{name} {count}" for name, count in site.profile.classes().items())]
    if site.families():
        lines.append("패밀리: " + ", ".join(site.families()))
    for stack in site.stacks[:3]:
        lines.append("스택: " + " → ".join(stack))
    for binding in site.bindings:
        face = binding.face
        lines.append(f"  {binding.rule.label()} ← {face.path if face else binding.error}")
    if site.problems:
        lines.append("CSS 문제: " + "; ".join(site.problems[:5]))
    return "\n".join(lines)


def table_report(audit: Audit) -> str:
    """영역 × 심각도 작은 표 — 릴스·README 에 그대로 쓰기 좋게."""
    rows = ["영역 | 막음 | 주의 | 참고 | 합"]
    for area in AREA_LABEL:
        items = [finding for finding in audit.findings if finding.area == area]
        if not items:
            continue
        block = sum(1 for item in items if item.severity == "block")
        warn = sum(1 for item in items if item.severity == "warn")
        note = sum(1 for item in items if item.severity == "note")
        rows.append(f"{area} | {block} | {warn} | {note} | {len(items)}")
    return "\n".join(rows)
