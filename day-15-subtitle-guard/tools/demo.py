#!/usr/bin/env python3
"""README·릴스에 적은 숫자를 그대로 다시 뽑는다 (네트워크 없이).

    python3 tools/demo.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from subtitle_guard import profiles  # noqa: E402
from subtitle_guard.audit import audit  # noqa: E402
from subtitle_guard.compare import compare  # noqa: E402
from subtitle_guard.fix import plan  # noqa: E402
from subtitle_guard.parse import parse_file, parse_scenes  # noqa: E402

EXAMPLE = ROOT / "examples" / "shorts" / "raw.srt"
SCENES = ROOT / "examples" / "shorts" / "scenes.json"
CORPUS = ROOT / "tools" / "corpus-stats.json"


def line(title: str) -> None:
    print()
    print(title)
    print("-" * len(title))


def main() -> int:
    raw = parse_file(EXAMPLE)
    scenes = parse_scenes(SCENES)

    line("① 같은 파일, 세 가지 기준")
    for profile in (profiles.FILM, profiles.VERTICAL, profiles.SHORTS):
        report = audit(raw, profile)
        counts = report.counts()
        print(f"  {profile.key:<9} {report.score:>3}/100 {report.verdict:<3} "
              f"막음 {counts['block']:>2} · 주의 {counts['warn']:>2} · 참고 {counts['info']:>2} "
              f"· 최대 {report.stats.cps_max:>5.1f}/초 · 최장 줄 {report.stats.line_units_max:>4.0f}")

    line("② 고치기 전 → 후 (쇼츠 기준)")
    fixed_input = raw
    before = audit(fixed_input, profiles.SHORTS)
    plan_ = plan(fixed_input, profiles.SHORTS)
    comparison = compare(fixed_input, plan_.fixed, profiles.SHORTS)
    print(f"  바꾼 것 {len(plan_.changes)}건 — " + (" · ".join(plan_.summary()) or "없음"))
    print(comparison.text("examples/shorts/raw.srt"))
    print()
    print(f"  전: {before.score}/100 {before.verdict} · 글자 {before.stats.units_total:.0f}단위"
          f" · 줄 최대 {before.stats.line_units_max:.0f}단위")
    after = audit(plan_.fixed, profiles.SHORTS)
    print(f"  후: {after.score}/100 {after.verdict} · 글자 {after.stats.units_total:.0f}단위"
          f" · 줄 최대 {after.stats.line_units_max:.0f}단위")

    line("②b 장면 표를 주면 (같은 파일, 같은 기준)")
    with_scenes = raw.__class__(**{**raw.__dict__, "scenes": scenes})
    scene_before = audit(with_scenes, profiles.SHORTS)
    scene_after = audit(plan(with_scenes, profiles.SHORTS).fixed, profiles.SHORTS)
    print(f"  점수 {scene_before.score} → {scene_after.score} · "
          f"scene-cross {len([f for f in scene_after.findings if f.rule_id == 'scene-cross'])}곳 "
          f"(장면 5개, 12.8초)")

    line("③ 남은 위반 (고칠 수 없는 것)")
    for finding in after.findings:
        print(f"  [{finding.severity}] #{finding.cue} {finding.rule_id}: {finding.message}")
    if not after.findings:
        print("  없음")

    if CORPUS.exists():
        summary = json.loads(CORPUS.read_text(encoding="utf-8"))["summary"]
        line("④ 공개 자막 실측 (tools/corpus-stats.json)")
        print(f"  큐 단위 {summary['cue_level_files']}편 · {summary['measured_cues']:,}큐"
              f" · {summary['span_hours']}시간")
        print(f"    초당 초과 {summary['cps_over_pct']}% · 1.6배 초과 {summary['cps_severe_pct']}%"
              f" · 0.5초 미만 {summary['under_500ms_pct']}%")
        print(f"    점수 {summary['score_before']} → {summary['score_after']}"
              f" · 막음 있던 파일 {summary['files_with_block']}편 → {summary['files_with_block_after']}편")
        korean = summary["korean"]
        print(f"  한국어 자동 자막 {korean['files']}편 · {korean['cues']:,}큐"
              f" · 초당 초과 {korean['cps_over_pct']}%"
              f" · 점수 {korean['score_before']} → {korean['score_after']}"
              f" · 막음 {korean['files_with_block']}편 → {korean['files_with_block_after']}편")
        print(f"  판정 보류(단어 단위) {summary['malformed_files']}편"
              f" · 사라진 어절 {summary['lost_words_total']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
