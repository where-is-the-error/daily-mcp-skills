#!/usr/bin/env python3
"""공개 Dockerfile 코퍼스를 실제로 재 본다 — 저장소에는 파일을 넣지 않는다.

    python3 tools/fetch_corpus.py
    python3 tools/corpus_probe.py --corpus /workspace/.tmp-day19/corpus

내는 것: 파일 수·지시어·스테이지, 규칙별 걸림, 판정 분포, 베이스 이미지 통계, 걸린 시간.
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from collections import Counter
from pathlib import Path

from docker_guard.audit import audit_dockerfile
from docker_guard.dockerfile import parse_file
from docker_guard import rules as rulesmod


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", default="/workspace/.tmp-day19/corpus")
    parser.add_argument("--json", default="")
    args = parser.parse_args(argv)
    root = Path(args.corpus)
    files = sorted(p for p in root.rglob("Dockerfile*") if p.is_file()
                   and not p.name.endswith(".json"))
    print(f"파일 {len(files)}개 ({len({p.parts[len(root.parts)] for p in files})}개 저장소)")
    audits = []
    rule_counts: Counter[str] = Counter()
    verdicts: Counter[str] = Counter()
    scores: list[int] = []
    bases: Counter[str] = Counter()
    users: Counter[str] = Counter()
    stages: Counter[int] = Counter()
    instructions = 0
    started = time.perf_counter()
    errors = []
    for path in files:
        try:
            df = parse_file(path)
        except Exception as exc:
            errors.append((str(path), str(exc)))
            continue
        audit = audit_dockerfile(df)
        audits.append((path, audit, df))
        for finding in audit.findings:
            rule_counts[finding.rule.id] += 1
        verdicts[audit.verdict()] += 1
        scores.append(audit.score())
        stages[len(df.stages)] += 1
        instructions += len(df.instructions)
        for stage in df.stages:
            bases[stage.base.split("@")[0]] += 1
        users[df.stages[-1].user if df.stages else ""] += 1
    elapsed = time.perf_counter() - started
    print(f"읽지 못한 파일 {len(errors)} · 지시어 {instructions:,} · 스테이지 평균 "
          f"{statistics.mean(stages.elements()):.1f}")
    print(f"판정: " + " · ".join(f"{name} {count}" for name, count in verdicts.most_common()))
    print(f"점수 중앙값 {statistics.median(scores):.0f} · 최소 {min(scores)} · 최대 {max(scores)}")
    print(f"시간 {elapsed:.2f}초 ({elapsed / max(1, len(files)) * 1000:.1f}ms/파일)")
    print()
    print("규칙별 걸림 (상위 20)")
    for rule_id, count in rule_counts.most_common(20):
        rule = rulesmod.BY_ID[rule_id]
        print(f"  {count:>4}  {rule.severity:<5} {rule_id} — {rule.title}")
    print()
    print(f"걸린 규칙 종류 {len(rule_counts)}/{len(rulesmod.CATALOG)}")
    print()
    print("베이스 이미지 (상위 12)")
    for image, count in bases.most_common(12):
        print(f"  {count:>4}  {image}")
    root_user = users.get("", 0) + users.get("root", 0) + users.get("0", 0)
    print()
    print(f"마지막 스테이지 USER: root {root_user} / 전체 {len(audits)} "
          f"({root_user / max(1, len(audits)) * 100:.0f}%)")
    if errors:
        print()
        print("읽지 못한 파일")
        for path, message in errors[:5]:
            print(f"  {path}: {message}")
    if args.json:
        payload = {
            "files": len(files),
            "instructions": instructions,
            "verdicts": dict(verdicts),
            "score_median": statistics.median(scores),
            "rules": dict(rule_counts),
            "bases": dict(bases),
            "root_user": root_user,
            "elapsed_s": round(elapsed, 3),
        }
        Path(args.json).write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                                   encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
