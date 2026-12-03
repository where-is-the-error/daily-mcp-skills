#!/usr/bin/env python3
"""공개 워크플로 실측 — 받아 둔 코퍼스를 규칙 62종으로 재고 숫자로 출력한다.

    python3 tools/corpus_probe.py --dir /tmp/corpus
    python3 tools/corpus_probe.py --dir /tmp/corpus --top 15 --json

여기서 나오는 숫자가 README 의 '실측'이고 릴스의 숫자다. 지어내지 않는다.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ci_guard import refs as refsmod  # noqa: E402
from ci_guard import rules as rulesmod  # noqa: E402
from ci_guard import shell as shellmod  # noqa: E402
from ci_guard.audit import audit_file  # noqa: E402


def probe(directory: Path) -> dict:
    files = sorted(f for f in directory.iterdir()
                   if f.is_file() and f.suffix in {".yml", ".yaml"})
    totals = Counter()
    severities = Counter()
    by_domain = Counter()
    parse_errors: list[tuple[str, str]] = []
    scores: list[int] = []
    verdicts = Counter()
    jobs = steps = uses = pinned = runs = 0
    injection_sites = 0
    tainted_sites = 0
    per_file = []

    for path in files:
        result = audit_file(path)
        wf = result.workflow
        scores.append(result.score)
        verdicts[result.verdict] += 1
        if wf.parse_error:
            parse_errors.append((path.name, wf.parse_error))
        stats = result.stats()
        jobs += stats["jobs"]
        steps += stats["steps"]
        uses += stats["uses"]
        pinned += stats["pinned"]
        runs += stats["runs"]
        for item in result.findings:
            totals[item.rule.id] += 1
            severities[item.severity] += 1
            by_domain[item.domain] += 1
        for _, step in wf.steps:
            if step.run:
                for site in shellmod.scan(step.run):
                    injection_sites += 1
                    if site.untrusted and site.quote != "single":
                        tainted_sites += 1
        per_file.append({"file": path.name, "score": result.score, "verdict": result.verdict,
                         "blocks": result.counts()["block"], "warns": result.counts()["warn"]})

    return {
        "dir": str(directory),
        "files": len(files),
        "parsed": len(files) - len(parse_errors),
        "parse_errors": parse_errors,
        "jobs": jobs,
        "steps": steps,
        "run_steps": runs,
        "uses": uses,
        "pinned": pinned,
        "actions": len(totals),
        "injection_sites": injection_sites,
        "untrusted_sites": tainted_sites,
        "severities": dict(severities),
        "by_domain": dict(by_domain),
        "verdicts": dict(verdicts),
        "score_mean": round(statistics.mean(scores), 1) if scores else 0,
        "score_median": statistics.median(scores) if scores else 0,
        "score_zero": sum(1 for s in scores if s == 0),
        "rules_fired": len(totals),
        "rules_total": len(rulesmod.CATALOG),
        "top_rules": totals.most_common(20),
        "worst_files": sorted(per_file, key=lambda r: (r["score"], -r["blocks"]))[:10],
        "pinned_ratio": round(pinned / uses, 3) if uses else 0,
        "permission_missing": totals.get("permissions-missing", 0),
    }


def render(report: dict, top: int = 12) -> str:
    lines = [
        f"코퍼스 {report['dir']}",
        f"파일 {report['files']}개 · 읽힘 {report['parsed']} · 읽기 실패 {len(report['parse_errors'])}",
        f"잡 {report['jobs']:,} · 단계 {report['steps']:,} · run {report['run_steps']:,} · "
        f"액션 {report['uses']:,} (SHA 고정 {report['pinned']:,} = {report['pinned_ratio']:.1%})",
        f"run 안의 표현식 {report['injection_sites']:,}곳 · 남의 값이 셸로 {report['untrusted_sites']:,}곳",
        f"판정 {report['verdicts']}",
        f"점수 평균 {report['score_mean']} · 중앙값 {report['score_median']} · 0점 {report['score_zero']}개",
        f"걸린 규칙 {report['rules_fired']}/{report['rules_total']}종 · "
        f"막음 {report['severities'].get('block', 0):,} · 주의 {report['severities'].get('warn', 0):,} · "
        f"참고 {report['severities'].get('info', 0):,}",
        "",
        "많이 걸린 규칙",
    ]
    for rule_id, count in report["top_rules"][:top]:
        title = rulesmod.BY_ID[rule_id].title if rule_id in rulesmod.BY_ID else ""
        lines.append(f"  {count:5,}  {rule_id:<24} {title}")
    if report["parse_errors"]:
        lines.append("")
        lines.append("읽지 못한 파일")
        for name, error in report["parse_errors"][:5]:
            lines.append(f"  {name}: {error}")
    lines.append("")
    lines.append("점수 낮은 파일")
    for row in report["worst_files"][:5]:
        lines.append(f"  {row['score']:3}  {row['verdict']}  {row['file']} (막음 {row['blocks']})")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", required=True)
    parser.add_argument("--top", type=int, default=12)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    directory = Path(args.dir)
    if not directory.is_dir():
        print(f"오류: {directory} 가 없습니다", file=sys.stderr)
        return 3
    report = probe(directory)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render(report, top=args.top))
    return 0


if __name__ == "__main__":
    sys.exit(main())
