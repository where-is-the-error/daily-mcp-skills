#!/usr/bin/env python3
"""공개 존 파일 코퍼스 실측 — 파일 수·레코드·판정·규칙별 걸림을 센다.

    python3 tools/corpus_probe.py --corpus /path/to/corpus --out work/corpus-report.json

코퍼스 구성(저장소에 넣지 않는다 — 저장소마다 라이선스가 다르다):
  corpus/root.zone            IANA root zone (https://www.internic.net/domain/root.zone, 2026-12-31 받음)
  corpus/knot/*.zone          CZ-NIC/knot 저장소의 테스트 존 (GPL-3.0 — 읽기만)
  corpus/nsd/*.zone           NLnetLabs/nsd tpkg 테스트 존 (BSD-3-Clause — 읽기만)
  corpus/dnspython/*          rthalley/dnspython tests/example* (ISC)
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from zone_guard.audit import audit_zone  # noqa: E402
from zone_guard.lint import lint_zone  # noqa: E402
from zone_guard.rule_defs import BLOCK, HOLD, NOTE, RULES, WARN  # noqa: E402
from zone_guard.zone import load_file  # noqa: E402


def collect_groups(corpus: Path) -> dict[str, list[Path]]:
    groups: dict[str, list[Path]] = {}
    for entry in sorted(corpus.iterdir()):
        if entry.is_dir():
            files = sorted(p for p in entry.rglob("*") if p.is_file() and p.stat().st_size >= 0)
            if files:
                groups[entry.name] = files
        elif entry.is_file():
            groups["root"] = sorted(p for p in corpus.iterdir()
                                    if p.is_file() and p.name == "root.zone") or [entry]
    return groups


def probe_group(files: list[Path]) -> dict:
    t0 = time.perf_counter()
    sev: Counter = Counter()
    rules: Counter = Counter()
    verdicts: Counter = Counter()
    crashes = 0
    records = 0
    syntax_bad = 0
    per_file: list[dict] = []
    for p in files:
        try:
            zone = load_file(p)
            findings = lint_zone(zone)
            result = audit_zone(zone)
        except Exception as exc:  # pragma: no cover
            crashes += 1
            per_file.append({"file": p.name, "error": repr(exc)})
            continue
        records += len(zone.records)
        counts = {BLOCK: 0, WARN: 0, NOTE: 0, HOLD: 0}
        for f in findings:
            sev[f.severity] += 1
            rules[f.rule] += 1
            counts[f.severity] += 1
        verdicts[result.verdict] += 1
        has_syntax = any(f.rule.startswith("syntax-") and f.severity == BLOCK for f in findings)
        if has_syntax:
            syntax_bad += 1
        per_file.append({
            "file": p.name, "records": len(zone.records), "origin": zone.origin,
            "blocks": counts[BLOCK], "warns": counts[WARN], "notes": counts[NOTE],
            "holds": counts[HOLD], "verdict": result.verdict, "score": result.score,
            "syntax_block": has_syntax, "rules": sorted({f.rule for f in findings}),
        })
    ms = time.perf_counter() - t0
    return {
        "files": len(files),
        "records": records,
        "crashes": crashes,
        "files_with_syntax_block": syntax_bad,
        "severity": {s: sev[s] for s in (BLOCK, WARN, NOTE, HOLD)},
        "rules_hit": len(rules),
        "top_rules": rules.most_common(24),
        "verdicts": dict(verdicts),
        "ms_total": round(ms * 1000, 1),
        "ms_per_file": round(ms * 1000 / max(1, len(files)), 2),
        "files_with_block": sum(1 for x in per_file if x.get("blocks", 0) > 0),
        "per_file": per_file,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    corpus = Path(args.corpus).expanduser().resolve()
    groups = collect_groups(corpus)
    report: dict = {"corpus": str(corpus), "groups": {}}
    for name, files in groups.items():
        g = probe_group(files)
        report["groups"][name] = g
        print(f"== {name}: files {g['files']} · records {g['records']:,} · "
              f"sev {g['severity']} · verdicts {g['verdicts']} · "
              f"ms/file {g['ms_per_file']} · syntax-block files {g['files_with_syntax_block']}")
        print("   top rules:", g["top_rules"][:8])
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
