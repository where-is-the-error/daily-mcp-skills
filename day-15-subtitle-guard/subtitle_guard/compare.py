"""고치기 전과 후를 같은 저울로 다시 잰다 — 좋아진 것과 나빠진 것을 같이 적는다."""

from __future__ import annotations

from dataclasses import dataclass

from .audit import audit as run_audit
from .fix import lost_words
from .models import Subtitle
from .profiles import Profile


@dataclass
class Comparison:
    before: "audit_module.Report"
    after: "audit_module.Report"
    resolved: dict[str, int]
    introduced: dict[str, int]
    lost: list[str]
    added: list[str]

    def text(self, name: str = "") -> str:
        before, after = self.before, self.after
        counts_before, counts_after = before.counts(), after.counts()
        lines = [
            f"전 → 후 ({name or '자막'}) · 기준 {before.profile.key}",
            f"점수 {before.score} → {after.score} · 판정 {before.verdict} → {after.verdict}",
            f"막음 {counts_before['block']} → {counts_after['block']}"
            f" · 주의 {counts_before['warn']} → {counts_after['warn']}"
            f" · 참고 {counts_before['info']} → {counts_after['info']}",
            f"큐 {before.stats.cues} → {after.stats.cues}"
            f" · 최대 {before.stats.cps_max:.1f} → {after.stats.cps_max:.1f} 단위/초"
            f" · 최장 줄 {before.stats.line_units_max:.0f} → {after.stats.line_units_max:.0f}단위",
        ]
        if self.resolved:
            lines.append("")
            lines.append("없어진 위반")
            for rule_id, count in self.resolved.items():
                lines.append(f"  · {rule_id} −{count}")
        if self.introduced:
            lines.append("")
            lines.append("새로 생긴 위반")
            for rule_id, count in self.introduced.items():
                lines.append(f"  · {rule_id} +{count}")
        lines.append("")
        if self.lost:
            lines.append(f"사라진 어절 {len(self.lost)}개 — {', '.join(self.lost[:10])}")
        else:
            lines.append("사라진 어절 0 — 글자는 그대로, 시간과 줄만 바뀜")
        if self.added:
            lines.append(f"새로 생긴 어절 {len(self.added)}개 — {', '.join(self.added[:10])}")
        return "\n".join(lines)


def compare(before: Subtitle, after: Subtitle, profile: Profile, *, children: bool = False,
            media_ms: int | None = None) -> Comparison:
    report_before = run_audit(before, profile, children=children, media_ms=media_ms)
    report_after = run_audit(after, profile, children=children, media_ms=media_ms)
    rules_before = report_before.rule_counts()
    rules_after = report_after.rule_counts()
    resolved = {rule: rules_before[rule] - rules_after.get(rule, 0)
                for rule in rules_before if rules_before[rule] - rules_after.get(rule, 0) > 0}
    introduced = {rule: rules_after[rule] - rules_before.get(rule, 0)
                  for rule in rules_after if rules_after[rule] - rules_before.get(rule, 0) > 0}
    lost = lost_words(before, after)
    added = lost_words(after, before)
    return Comparison(before=report_before, after=report_after,
                      resolved=dict(sorted(resolved.items(), key=lambda item: -item[1])),
                      introduced=dict(sorted(introduced.items(), key=lambda item: -item[1])),
                      lost=lost, added=added)
