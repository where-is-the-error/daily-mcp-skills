#!/usr/bin/env python3
"""예제 before → after — 20개 조작 스펙을 예산 안의 표면으로 바꾼다.

    python3 tools/demo.py

examples/bloated.json (일부러 나쁜 스펙) 과 examples/clean.json (내보내도 되는 스펙)을
검사하고, 나쁜 스펙의 전략별 비용과 고른 계획의 툴 정의 머리말을 출력한다.
결과는 tools/demo-output.txt · tools/demo-output.json 에 남는다.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tool_budget import check, plan, report, spec  # noqa: E402


def main() -> int:
    lines: list[str] = []
    payload: dict = {"before": {}, "after": {}, "clean": {}}

    bloated = spec.load((ROOT / "examples" / "bloated.json").read_text(encoding="utf-8"), source="bloated")
    before_result = check.run(bloated)
    lines.append(f"① examples/bloated.json — 조작 {len(bloated.operations)}개")
    lines.append(f"   점수 {before_result.score}/100 · 판정 {before_result.verdict} · "
                 f"규칙 {len({f.rule for f in before_result.findings})}종 걸림 · 건수 {len(before_result.findings)}")
    lines.append(f"   결론: {before_result.argues}")
    lines.append("")

    before_plan = check.surface(bloated)
    payload["before"] = plan.summary(before_plan)
    lines.append(f"② 전부 툴로 만들면 — 툴 {before_plan.cost.tools}개 · {before_plan.cost.tokens:,}토큰 "
                 f"({before_plan.cost.chars:,}자)")
    for strategy in ("grouped", "hybrid", "meta"):
        chosen = plan.build(strategy, bloated, k=8)
        lines.append(f"   {strategy:<8} 툴 {chosen.cost.tools:>3} · {chosen.cost.tokens:>6,}토큰 · "
                     f"덮은 조작 {chosen.covered} · 타입 남은 조작 {plan.typed_operations(chosen)}")
        payload[strategy] = plan.summary(chosen)
    lines.append("")

    auto_plan = plan.auto(bloated, k=8)
    lines.append(f"③ auto → {auto_plan.strategy} · 툴 {auto_plan.cost.tools}개 · {auto_plan.cost.tokens:,}토큰 "
                 f"· 예산 안 {'예' if not (auto_plan.over_tools or auto_plan.over_tokens) else '아니오'}")
    for note in auto_plan.notes:
        lines.append(f"   · {note}")
    diff = plan.compare(before_plan, auto_plan)
    lines.append(f"   툴 {diff['before']['tools']} → {diff['after']['tools']} · "
                 f"토큰 {diff['before']['tokens']:,} → {diff['after']['tokens']:,} "
                 f"({diff['ratio_tokens']:.1f}배 가벼움) · 잃은 조작 {len(diff['lost_operations'])}개")
    payload["auto"] = {"strategy": auto_plan.strategy, "summary": plan.summary(auto_plan), "compare": diff}
    lines.append("")

    manifest = json.loads(plan.manifest(auto_plan))
    lines.append(f"④ tool_manifest — 툴 정의 {len(manifest)}개, 첫 툴:")
    lines.append("   " + json.dumps(manifest[0], ensure_ascii=False)[:300])
    payload["manifest_head"] = manifest[:2]

    clean = spec.load((ROOT / "examples" / "clean.json").read_text(encoding="utf-8"), source="clean")
    clean_result = check.run(clean)
    payload["clean"] = {"score": clean_result.score, "verdict": clean_result.verdict,
                        "findings": len(clean_result.findings)}
    lines.append("")
    lines.append(f"⑤ examples/clean.json — 조작 {len(clean.operations)}개 · 점수 {clean_result.score}/100 "
                 f"· 판정 {clean_result.verdict} · 걸린 규칙 {len(clean_result.findings)}종")
    lines.append("   " + ("거짓 양성 0 — 내보내도 되는 스펙에는 아무 말도 하지 않는다." if clean_result.score == 100
                          else "주의: 깨끗한 스펙에 경고가 걸렸다"))

    gh_path = ROOT / "tools" / ".cache" / "api.github.com.json"
    if gh_path.exists():
        gh = spec.load(gh_path.read_text(encoding="utf-8"), source="github-rest")
        gh_all = plan.plan_all(gh)
        gh_auto = plan.auto(gh)
        gh_diff = plan.compare(gh_all, gh_auto)
        lines.append("")
        lines.append(f"⑥ 실제 스펙 — GitHub REST (tools/corpus_probe.py 로 받은 파일)")
        lines.append(f"   전부 툴로: {gh_all.cost.tools:,}개 · {gh_all.cost.tokens:,}토큰 "
                     f"— 200,000토큰 창의 {gh_all.cost.share_of_window * 100:.1f}%")
        lines.append(f"   auto({gh_auto.strategy}): 툴 {gh_auto.cost.tools}개 · {gh_auto.cost.tokens:,}토큰 "
                     f"({gh_diff['ratio_tokens']:.1f}배 가벼움) · 덮은 조작 {gh_auto.covered:,} · "
                     f"타입 남은 조작 {plan.typed_operations(gh_auto)}")
        payload["github"] = {"all": plan.summary(gh_all), "auto": plan.summary(gh_auto),
                             "compare": gh_diff}

    text = "\n".join(lines)
    print(text)
    (ROOT / "tools" / "demo-output.txt").write_text(text + "\n", encoding="utf-8")
    (ROOT / "tools" / "demo-output.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                                                     encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
