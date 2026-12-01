"""고치기 — 기본은 dry run. 모든 변경을 `action · cue · before → after` 로 남긴다.

지키는 선:
· 글자를 새로 쓰지 않는다. 줄바꿈·공백·말줄임표 말고는 건드리지 않고, 건드린 것은 전부 기록한다.
· 시간은 '있는 시간' 안에서 다시 배분한다. 큐를 늘리면 그만큼 다음 큐가 밀릴 수 있으므로
  늘린 양과 밀린 양을 둘 다 기록한다.
· 판정하지 않는 것은 고치지 않는다 — 번역, 말의 의미, 목소리와의 동기화.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Iterable, Sequence

from . import emit, text as textmod
from .models import Cue, Subtitle
from .profiles import Profile


@dataclass(frozen=True)
class Change:
    action: str
    cue: int
    before: str
    after: str
    reason: str


@dataclass
class FixPlan:
    fixed: Subtitle
    changes: list[Change] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def summary(self) -> list[str]:
        counts: dict[str, int] = {}
        for change in self.changes:
            counts[change.action] = counts.get(change.action, 0) + 1
        return [f"{action} × {count}" for action, count in sorted(counts.items())]


def _capacity(profile: Profile, text: str = "") -> float:
    from .text import measure_units

    return profile.line_for(text or "가") * profile.max_lines


def _rewrite(cue: Cue, lines: tuple[str, ...]) -> Cue:
    return Cue(start=cue.start, end=cue.end, lines=lines, source_index=cue.source_index,
               settings=cue.settings, identifier=cue.identifier, line_no=cue.line_no)


def _normalize_text(cue: Cue, changes: list[Change], number: int) -> Cue:
    original = list(cue.lines)
    lines: list[str] = []
    for line in cue.lines:
        cleaned = " ".join(line.split())
        cleaned = cleaned.replace("...", "…")
        if cleaned:
            lines.append(cleaned)
    while lines and not lines[-1]:
        lines.pop()
    if lines == [line.strip() for line in original if line.strip()] and original == lines:
        return cue
    if tuple(lines) != cue.lines:
        changes.append(Change("text-normalize", number, " / ".join(original), " / ".join(lines),
                              "공백 정리 · 빈 줄 제거 · `...` → `…`"))
        return _rewrite(cue, tuple(lines))
    return cue


def _merge(cues: list[Cue], profile: Profile, changes: list[Change], notes: list[str]) -> list[Cue]:
    """간격이 최소 간격보다 좁고, 합쳐도 한 큐 용량 안이면 붙인다."""
    merged: list[Cue] = []
    for cue in cues:
        if not merged:
            merged.append(cue)
            continue
        previous = merged[-1]
        gap = cue.start - previous.end
        combined_units = textmod.measure_units(previous.text) + textmod.measure_units(cue.text)
        combined_duration = cue.end - previous.start
        text = f"{previous.text} {cue.text}".strip()
        lines = textmod.reflow(text, profile.line_for(text), profile.max_lines)
        fits = (combined_units <= _capacity(profile, text) * 0.9
                and len(lines) <= profile.max_lines
                and all(textmod.measure_units(line) <= profile.line_for(line) for line in lines))
        if (0 <= gap < profile.min_gap_ms and fits
                and combined_duration <= profile.max_ms
                and combined_units > 0
                and not textmod.has_final_punctuation(previous.text)
                and not textmod.has_final_punctuation(cue.text)
                and cue.duration >= 300 and previous.duration >= 300):
            merged[-1] = _rewrite(previous, lines).with_time(end=cue.end)
            changes.append(Change("merge", len(merged), f"{previous.text} + {cue.text}",
                                  " / ".join(lines), f"간격 {gap}ms — 붙여서 한 큐로"))
        else:
            merged.append(cue)
    if len(merged) != len(cues):
        notes.append(f"간격이 좁아 붙인 큐 {len(cues) - len(merged)}개")
    return merged


def _fix_zero(cues: list[Cue], profile: Profile, changes: list[Change]) -> list[Cue]:
    out: list[Cue] = []
    for index, cue in enumerate(cues, start=1):
        if cue.end > cue.start:
            out.append(cue)
            continue
        limit = profile.limit_for(cue.text)
        needed = max(profile.min_ms, textmod.needed_ms(textmod.measure_units(cue.text), limit))
        end = cue.start + min(needed, profile.max_ms)
        out.append(cue.with_time(end=end))
        changes.append(Change("fix-zero", index, f"{cue.start}~{cue.end}", f"{cue.start}~{end}",
                              "길이가 0 이하"))
    return out


def _fix_overlap(cues: list[Cue], profile: Profile, changes: list[Change]) -> list[Cue]:
    out: list[Cue] = []
    for index, cue in enumerate(cues, start=1):
        if out and cue.start < out[-1].end:
            previous = out[-1]
            limit = max(previous.start, cue.start - profile.min_gap_ms)
            new_end = min(previous.end, limit)
            if new_end > previous.start:
                out[-1] = previous.with_time(end=new_end)
                changes.append(Change("trim-overlap", index - 1, f"{previous.start}~{previous.end}",
                                      f"{previous.start}~{new_end}",
                                      f"다음 큐 시작 {cue.start} 에 맞춰 끝을 당김"))
            else:
                # 앞 큐를 줄일 수 없으면 이 큐를 뒤로 민다
                shifted = cue.with_time(start=previous.end + profile.min_gap_ms,
                                        end=cue.end + (previous.end + profile.min_gap_ms - cue.start))
                out.append(shifted)
                changes.append(Change("shift", index, f"{cue.start}~{cue.end}",
                                      f"{shifted.start}~{shifted.end}", "겹침을 피하려고 뒤로 밂"))
                continue
        out.append(cue)
    return out


def _split_long(cues: list[Cue], profile: Profile, changes: list[Change]) -> list[Cue]:
    out: list[Cue] = []
    for index, cue in enumerate(cues, start=1):
        capacity = _capacity(profile, cue.text)
        count = textmod.measure_units(cue.text)
        if count <= capacity or cue.duration <= 0:
            out.append(cue)
            continue
        parts = min(6, max(2, math.ceil(count / capacity)))
        chunks = textmod.split_into(cue.text, parts)
        chunks = [chunk for chunk in chunks if chunk.strip()]
        if len(chunks) < 2:
            out.append(cue)
            continue
        weights = [max(1.0, textmod.measure_units(chunk)) for chunk in chunks]
        total_weight = sum(weights)
        cursor = cue.start
        for position, chunk in enumerate(chunks):
            share = int(round(cue.duration * weights[position] / total_weight))
            end = cursor + max(300, share)
            if position == len(chunks) - 1:
                end = cue.end
            lines = textmod.reflow(chunk, profile.line_for(chunk), profile.max_lines)
            out.append(Cue(start=cursor, end=min(end, cue.end), lines=lines, line_no=cue.line_no))
            cursor = end
        changes.append(Change("split", index, cue.text, " | ".join(chunks),
                              f"{count:.1f}단위 > 한 큐 {capacity:g}단위 — {len(chunks)}개로 나눔"))
    return out



CHAIN_GAP_MS = 300


def _cps_over(cue: Cue, limit: float) -> float:
    if cue.duration <= 0:
        return float("inf")
    return textmod.cps(textmod.measure_units(cue.text), cue.duration)


def _chain_penalty(cues: list[Cue], profile: Profile) -> float:
    total = 0.0
    for cue in cues:
        limit = profile.limit_for(cue.text)
        value = _cps_over(cue, limit)
        if value > limit * 1.6:
            total += 10
        elif value > limit:
            total += 1
    return total


def _rebalance(cues: list[Cue], profile: Profile, changes: list[Change]) -> list[Cue]:
    """말이 이어지는 구간 안에서 시간을 글자 수에 맞춰 다시 나눈다.

    큐와 큐 사이가 거의 붙어 있으면(300ms 이하) 한 사람이 계속 말하는 구간으로 보고,
    그 구간의 시작과 끝은 그대로 둔 채 안쪽 경계만 옮긴다. 늘어난 위반이 있으면 되돌린다.
    """
    if len(cues) < 2:
        return cues
    out: list[Cue] = []
    chain: list[Cue] = [cues[0]]
    for cue in cues[1:]:
        if cue.start - chain[-1].end <= CHAIN_GAP_MS:
            chain.append(cue)
        else:
            out.extend(_rebalance_chain(chain, profile, changes))
            chain = [cue]
    out.extend(_rebalance_chain(chain, profile, changes))
    return out


def _allocate(weights: list[float], span: int, floors: list[int], cap: int) -> list[int]:
    """글자 수에 비례해 시간을 나누되, 큐마다 최소 시간은 지킨다 (물 채우기)."""
    count = len(weights)
    values: list[float | None] = [None] * count
    active = list(range(count))
    remaining = float(span)
    while active and remaining > 0:
        total_weight = sum(weights[index] for index in active)
        if total_weight <= 0:
            break
        snapped = False
        for index in list(active):
            share = remaining * weights[index] / total_weight
            if share < floors[index]:
                values[index] = float(floors[index])
                remaining -= floors[index]
                active.remove(index)
                snapped = True
            elif share > cap:
                values[index] = float(cap)
                remaining -= cap
                active.remove(index)
                snapped = True
        if not snapped:
            for index in active:
                values[index] = remaining * weights[index] / total_weight
            break
    for index in range(count):
        if values[index] is None:
            values[index] = max(1.0, remaining / max(1, len([v for v in values if v is None])))
    rounded = [int(round(value)) for value in values]  # type: ignore[arg-type]
    drift = span - sum(rounded)
    if rounded:
        rounded[-1] = max(1, rounded[-1] + drift)
    return rounded


def _rebalance_chain(chain: list[Cue], profile: Profile, changes: list[Change]) -> list[Cue]:
    if len(chain) < 2:
        return chain
    span = chain[-1].end - chain[0].start
    if span < len(chain) * 250:
        return chain
    weights = [max(0.5, textmod.measure_units(cue.text)) for cue in chain]
    before_penalty = _chain_penalty(chain, profile)
    if before_penalty == 0:
        return chain
    floors = [max(250, min(profile.min_ms,
                           textmod.needed_ms(weight, profile.limit_for(cue.text))))
              for weight, cue in zip(weights, chain)]
    wanted = _allocate(weights, span, floors, profile.max_ms)
    drifts = [0] * len(chain)
    rebuilt: list[Cue] = []
    cursor = chain[0].start
    for index, cue in enumerate(chain):
        end = chain[-1].end if index == len(chain) - 1 else cursor + wanted[index]
        rebuilt.append(cue.with_time(start=cursor, end=end))
        drifts[index] = cursor - cue.start
        cursor = end
    if any(cue.end <= cue.start or cue.duration > profile.max_ms for cue in rebuilt):
        return chain
    after_penalty = _chain_penalty(rebuilt, profile)
    if after_penalty >= before_penalty:
        return chain
    moved = sum(1 for drift in drifts[1:] if abs(drift) >= 10)
    if moved:
        changes.append(Change("rebalance", 0,
                              f"구간 {chain[0].start}~{chain[-1].end}",
                              f"안쪽 경계 {moved}곳 이동",
                              f"이어진 말 {len(chain)}개 — 글자 수에 맞춰 시간을 다시 나눔 "
                              f"(위반 {int(before_penalty)} → {int(after_penalty)})"))
    return rebuilt


def _extend_short(cues: list[Cue], profile: Profile, changes: list[Change], cap_ms: int | None = None) -> list[Cue]:
    out = list(cues)
    for index, cue in enumerate(out):
        if cue.duration <= 0:
            continue
        limit = profile.limit_for(cue.text)
        needed = max(profile.min_ms, textmod.needed_ms(textmod.measure_units(cue.text), limit))
        if cue.duration >= needed:
            continue
        next_start = out[index + 1].start if index + 1 < len(out) else None
        room = profile.max_ms - cue.duration
        if next_start is not None:
            room = min(room, max(0, next_start - profile.min_gap_ms - cue.end))
        elif cap_ms is not None:
            room = min(room, max(0, cap_ms - cue.end))
        grow = min(needed - cue.duration, room)
        if grow <= 0:
            continue
        end = cue.end + grow
        out[index] = cue.with_time(end=end)
        changes.append(Change("extend", index + 1, f"{cue.start}~{cue.end}", f"{cue.start}~{end}",
                              f"{cue.duration}ms → {end - cue.start}ms (필요 {needed}ms)"))
    return out


def _reflow(cues: list[Cue], profile: Profile, changes: list[Change]) -> list[Cue]:
    out: list[Cue] = []
    for index, cue in enumerate(cues, start=1):
        current = tuple(line for line in cue.lines if line.strip())
        if not current:
            out.append(cue)
            continue
        if any(textmod.measure_units(line) > profile.line_for(line) for line in current) or len(current) > profile.max_lines:
            lines = textmod.reflow(cue.text, profile.line_for(cue.text), profile.max_lines)
            if lines and lines != current:
                out.append(_rewrite(cue, lines))
                changes.append(Change("reflow", index, " / ".join(current), " / ".join(lines),
                                      f"줄 {profile.line_for(cue.text):g}단위 · {profile.max_lines}줄에 맞춤"))
                continue
        out.append(cue)
    return out


def plan(subtitle: Subtitle, profile: Profile, *, strip_markup: bool = False) -> FixPlan:
    changes: list[Change] = []
    notes: list[str] = []

    cues = [cue for cue in subtitle.cues]
    normalized: list[Cue] = []
    for index, cue in enumerate(cues, start=1):
        cleaned = _normalize_text(cue, changes, index)
        if cleaned.blank:
            changes.append(Change("drop-empty", index, cue.text, "(없음)", "글자가 없는 큐"))
            continue
        normalized.append(cleaned)

    ordered = sorted(normalized, key=lambda cue: (cue.start, cue.end))
    if [cue.start for cue in ordered] != [cue.start for cue in normalized]:
        changes.append(Change("sort", 0, "원래 순서", "시작 시간 순", "시간이 뒤로 가는 큐가 있었음"))

    cues = _merge(ordered, profile, changes, notes)
    cues = _fix_zero(cues, profile, changes)
    cues = _split_long(cues, profile, changes)
    cues = _fix_overlap(cues, profile, changes)
    cues = _rebalance(cues, profile, changes)
    cues = _extend_short(cues, profile, changes, cap_ms=subtitle.end_ms)
    cues = _reflow(cues, profile, changes)

    if strip_markup:
        stripped: list[Cue] = []
        for index, cue in enumerate(cues, start=1):
            clean_lines = tuple(textmod.strip_markup(line) for line in cue.lines)
            if clean_lines != cue.lines:
                changes.append(Change("strip-markup", index, " / ".join(cue.lines),
                                      " / ".join(clean_lines), "태그를 걷어냄"))
                stripped.append(_rewrite(cue, clean_lines))
            else:
                stripped.append(cue)
        cues = stripped

    cues = [Cue(start=cue.start, end=cue.end, lines=cue.lines, source_index=None)
            for cue in cues]
    fixed = Subtitle(cues=tuple(cues), format="srt", encoding="utf-8",
                     newline="\n", bom=False, warnings=subtitle.warnings,
                     name=subtitle.name, scenes=subtitle.scenes)

    lost = lost_words(subtitle, fixed)
    if lost:
        notes.append(f"사라진 어절 {len(lost)}개: {', '.join(lost[:8])}")
    return FixPlan(fixed=fixed, changes=changes, notes=notes)


def lost_words(before: Subtitle, after: Subtitle) -> list[str]:
    """고친 뒤에 없어진 어절 — 순서는 달라졌을 수 있으므로 사라진 것만 본다."""
    from collections import Counter

    old = Counter(token for cue in before.cues for line in cue.lines for token in textmod.words(line))
    new = Counter(token for cue in after.cues for line in cue.lines for token in textmod.words(line))
    missing = old - new
    return [token for token, count in missing.items() for _ in range(count)]


def changes_text(plan_: FixPlan) -> str:
    if not plan_.changes:
        return "고칠 것이 없습니다 — 판정은 audit 로 따로 보세요."
    lines = [f"바꿀 것 {len(plan_.changes)}건 (" + " · ".join(plan_.summary()) + ")"]
    for change in plan_.changes:
        where = f"#{change.cue}" if change.cue else "파일"
        lines.append(f"  [{change.action}] {where} {change.before[:46]} → {change.after[:46]}"
                     + (f"  ({change.reason})" if change.reason else ""))
    for note in plan_.notes:
        lines.append(f"  · {note}")
    lines.append("")
    lines.append("dry run — 아직 아무것도 쓰지 않았습니다. apply=true 로 저장하세요.")
    return "\n".join(lines)


def apply(plan_: FixPlan, out_path: str) -> str:
    path = emit.write(plan_.fixed, out_path, "srt")
    return str(path)


def changes_csv(plan_: FixPlan) -> str:
    import csv
    import io

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["action", "cue", "before", "after", "reason"])
    for change in plan_.changes:
        writer.writerow([change.action, change.cue, change.before, change.after, change.reason])
    return buffer.getvalue()
